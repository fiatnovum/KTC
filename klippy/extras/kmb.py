# Kambium - Tool Changer for Klipper
# Toollock and general Tool support
#
# Copyright (C) 2024 Andrei Ignat <andrei@ignat.se>
# Copyright (C) 2026 Asher Edwards <asher@fiatnovum.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
#
from __future__ import annotations
import typing

# Ensure sibling kmb_*.py modules resolve when loaded from klippy/plugins/
if __package__:
    import os as _os, sys as _sys
    _pkg = _sys.modules.get(__package__)
    _dir = _os.path.dirname(_os.path.realpath(__file__))
    if _pkg is not None and hasattr(_pkg, "__path__") and _dir not in _pkg.__path__:
        _pkg.__path__.append(_dir)

# from .kmb_base import * # pylint: disable=relative-beyond-top-level, wildcard-import
from .kmb_base import (
    KambiumConstantsClass,
    KambiumBaseClass,
    KambiumBaseToolClass,
)
from .kmb_heater import HeaterStateType
from . import kmb_safety
from . import kmb_offset

# Only import these modules in Dev environment. Consult Dev_doc.md for more info.
if typing.TYPE_CHECKING:
    try:
        from klippy import configfile, gcode
        from klippy.extras import (
            heaters as klippy_heaters,
            fan_generic as klippy_fan_generic,
        )
    except (ImportError, ValueError):
        from ...klipper.klippy import configfile, gcode
        from ...klipper.klippy.extras import (
            heaters as klippy_heaters,
            fan_generic as klippy_fan_generic,
        )
    from . import kmb_log, kmb_persisting, kmb_toolchanger, kmb_tool, kmb_heater, kmb_tools_calibrate

# Constants for the restore_axis_on_toolchange variable.
XYZ_TO_INDEX: dict[str, int] = {"x": 0, "X": 0, "y": 1, "Y": 1, "z": 2, "Z": 2}
INDEX_TO_XYZ: dict[int, str] = {0: "X", 1: "Y", 2: "Z"}
DEFAULT_WAIT_FOR_TEMPERATURE_TOLERANCE = 1  # Default tolerance in degC.
# Don't wait for temperatures below this because they might be ambient.
LOWEST_ALLOWED_TEMPERATURE_TO_WAIT_FOR = 40
_OFFSET_HELP = (
    "\n[X: X position] or [X_ADJUST: X adjust]\n"
    + "[Y: Y position] or [Y_ADJUST: Y adjust]\n"
    + "[Z: Z position] or [Z_ADJUST: Z adjust]\n"
)

_TOOL_HELP = "\n [TOOL: Tool name] or [T: Tool number]"


class Kambium(KambiumBaseClass, KambiumConstantsClass):

    def __init__(self, config: "configfile.ConfigWrapper"):
        super().__init__(config)

        #: If True, will propagate the state of the tool to the toolchanger.
        self.propagate_state = typing.cast(
            bool, config.getboolean("propagate_state", True))  # type: ignore
        #: If True, will run with cProfile and log the stats to kmb.log.
        self.debug_with_profile = typing.cast(
            bool, config.getboolean("debug_with_profile", False))  # type: ignore

        ############################
        # Load the persistent variables object
        self._kambium_persistent = typing.cast(
            "kmb_persisting.KambiumPersisting",
            self.printer.load_object(config, "kmb_persisting"),
        )

        self.saved_fan_speed = (
            0  # Saved partcooling fan speed when deselecting a tool with a fan.
        )

        self.all_tools: dict[str, "kmb_tool.KambiumTool"] = {}
        self.all_tools_by_number: dict[int, "kmb_tool.KambiumTool"] = {}
        self._registered_toolnumbers: list[int] = []
        self.all_toolchangers: dict[str, "kmb_toolchanger.KambiumToolchanger"] = {}
        self._tools_having_tc: typing.Dict[
            "kmb_tool.KambiumTool", "kmb_toolchanger.KambiumToolchanger"
        ] = {}
        self.all_heaters: dict[str, "kmb_heater.KambiumHeater"] = {}

        self._active_tool = self.TOOL_UNKNOWN  # The currently active tool.

        # Gets the name here and connects to a toolchanger object later
        # when all objects are loaded.
        self.default_toolchanger_name: str = config.get("default_toolchanger", "")  # type: ignore
        self.default_toolchanger: "kmb_toolchanger.KambiumToolchanger" = None  # type: ignore

        self._heaters_paused = {}
        self._saved_position = [None, None, None]
        self._activation_seq: int = 0
        self.offset_transform = kmb_offset.KambiumOffsetTransform(self.printer, self)
        self.probe_offset_tool: typing.Optional["kmb_tool.KambiumTool"] = None
        self._probe_object: typing.Any = None
        self._orig_probe_get_offsets: typing.Any = None

        self.tools_calibrate: typing.Optional["kmb_tools_calibrate.KambiumToolsCalibrate"] = None

        # Register events
        self.printer.register_event_handler("klippy:connect", self._handle_connect)
        self.printer.register_event_handler("klippy:ready", self._handle_ready)
        # self.printer.register_event_handler("klippy:disconnect", self.handle_disconnect)

    def _handle_connect(self):
        """This method is called when all objects are loaded, initialized and configured."""
        # Reference the log object here to avoid circular imports.
        self.log = typing.cast(  # pylint: disable=attribute-defined-outside-init
            "kmb_log.KambiumLog", self.printer.lookup_object("kmb_log")
        )

        try:
            self.tools_calibrate = typing.cast(
                "kmb_tools_calibrate.KambiumToolsCalibrate",
                self.printer.lookup_object("kmb_tools_calibrate", None),
            )
        except Exception:
            self.tools_calibrate = None

        ############################
        # Configure default toolchanger and tools
        self.run_with_profile(self._config_default_toolchanger)
        self.run_with_profile(self._config_tools)

        ############################
        # Configure inherited parameters
        self.run_with_profile(self.configure_inherited_params)
        for root_tc in self.get_root_toolchangers():
            self.run_with_profile(
                self._recursive_configure_inherited_attributes, root_tc)

        self._migrate_legacy_global_offset()

        # Control that all tools and toolchangers are configured.
        if self._state < self.StateType.CONFIGURED:
            raise ValueError("Kambium did not configure properly.")
        for tc in self.all_toolchangers.values():
            if tc.state < tc.StateType.CONFIGURED:
                raise ValueError("Toolchanger %s did not configure properly." % tc.name)
        for tool in self.all_tools.values():
            if tool.state < tool.StateType.CONFIGURED:
                raise ValueError("Tool %s did not configure properly." % tool.name)

        # Register commands
        handlers = [
            "KMB_DESELECT_ALL",
            "KMB_TEMPERATURE_WAIT_WITH_TOLERANCE",
            "KMB_SET_AND_SAVE_PARTFAN_SPEED",
            "KMB_TOOL_SET_TEMPERATURE",
            "KMB_TOOL_OFFSET_SAVE",
            "KMB_SET_STATE",
            "KMB_TOOLCHANGER_SET_SELECTED_TOOL",
            "KMB_SET_ACTIVE_TOOL",
            "KMB_TOOLCHANGER_ENGAGE",
            "KMB_TOOLCHANGER_DISENGAGE",
            "KMB_HEATERS_PAUSE",
            "KMB_HEATERS_RESUME",
            "KMB_TOOLCHANGER_INITIALIZE",
            "KMB_TOOLS_DISPLAY",
            "KMB_TOOL_MAP_NR",
            "KMB_DEBUG_HEATERS",
            "KMB_DEBUG_TOOLS",
        ]
        for cmd in handlers:
            func = getattr(self, "cmd_" + cmd)
            desc = getattr(self, "cmd_" + cmd + "_help", None)
            self.gcode.register_command(cmd, func, desc=desc)
        kmb_safety.register_commands(self)
        kmb_offset.register_commands(self)

    def _handle_ready(self):
        """This method is called when the printer is ready to print."""
        # Initialize all toolchangers that have init_mode == ON_START across all root platforms.
        for root_tc in self.get_root_toolchangers():
            self._recursive_initialize_toolchangers(
                root_tc,
                root_tc.__class__.InitModeType.ON_START,
            )
        self._register_tool_gcode_commands()

        # Install internal move_transform after bed_mesh / skew_correction have registered,
        # and sync the restored active offset (even if a tool triggered a reboot-attached ERROR).
        if self.uses_internal_tool_offset():
            self.offset_transform.install()
            self.sync_tool_offset()

        # Bind calibrated probe tool offset to Klipper's [probe] object if configured.
        if self.probe_offset_tool is not None:
            self.install_probe_offset_sync()

        # Check extended tool safety on reboot across all toolchangers
        for tc in self.all_toolchangers.values():
            if getattr(tc, "safety", None):
                tc.safety.schedule_reboot_check()

    def _config_default_toolchanger(self):
        """Set the default toolchanger and validate it."""
        # If a default toolchanger name is specified, validate it and set it as default.
        if not self.default_toolchanger_name.strip() == "":
            self.default_toolchanger = typing.cast(
                "kmb_toolchanger.KambiumToolchanger",
                self.printer.lookup_object(
                    "kmb_toolchanger " + self.default_toolchanger_name, None
                ),  # type: ignore
            )
            # Handle different errors if the default toolchanger is not found.
            if self.default_toolchanger is None:
                if len(self.all_toolchangers) == 0:
                    raise self.config.error(
                        "No toolchangers found. Can't set default toolchanger to %s."
                        % self.default_toolchanger_name
                    )
                else:
                    raise self.config.error(
                        (
                            "default_toolchanger %s in section [kmb] is not a valid"
                            % self.default_toolchanger_name
                        )
                        + (
                            " toolchanger. Toolchangers found: %s."
                            % str(self.all_toolchangers.keys())
                        )
                    )
        # If no default toolchanger specified and no toolchangers, create a default toolchanger.
        elif len(self.printer.lookup_objects("kmb_toolchanger")) == 0:
            self.log.trace("No toolchangers defined. Creating default toolchanger.")
            # The toolchanger init will add itself to the list of toolchangers.
            self.default_toolchanger = self.printer.load_object(
                self.config, "kmb_toolchanger default_toolchanger"
            )

        # If only one toolchanger and no default toolchanger is specified, set it as default.
        elif (len(self.printer.lookup_objects("kmb_toolchanger")) ==
              1 and self.default_toolchanger is None):
            self.log.trace("Only one toolchanger defined. Setting it as default.")
            self.default_toolchanger = next(
                iter(dict(self.printer.lookup_objects("kmb_toolchanger")).values())
            )

            # Check if the now default toolchanger has a parent tool. If so raise error.
            if self.default_toolchanger.parent_tool is not None:
                raise self.config.error(
                    "Only toolchanger %s can't have a parent tool."
                    % self.default_toolchanger.name
                )
        elif (len(self.printer.lookup_objects("kmb_toolchanger")) >
              1 and self.default_toolchanger is None):
            raise self.config.error(
                "More than one toolchanger defined but no default toolchanger set."
                + "Please set default_toolchanger in the [kmb] section of your printer.cfg file."
            )
        else:
            raise self.config.error(
                "Unknow logic error. Can't set default toolchanger to %s."
                % self.default_toolchanger_name
            )

        if self.default_toolchanger.parent_tool is not None:
            raise self.config.error(
                "The default toolchanger %s can't have a parent tool."
                % self.default_toolchanger.name
            )

        # Add all toolchangers to the list of all toolchangers.
        # Multiple root toolchangers (parent_tool is None) are allowed; each
        # represents an independent motion platform.
        tc: "kmb_toolchanger.KambiumToolchanger"
        for tc in dict(self.printer.lookup_objects("kmb_toolchanger")).values():
            self.all_toolchangers[tc.name] = tc

    def _config_tools(self):
        """
        Add all tools to the list of all tools and validate them.
        - All objects are loaded and initialized at this point.
        - All inherited parameters are configured at this point.
        - All toolchangers are configured at this point.
        """
        tool: "kmb_tool.KambiumTool"
        # For each tool that is defined in the config file:
        for name, tool in self.printer.lookup_objects("kmb_tool"):
            if name.startswith("kmb_toolchanger"):
                continue
            if tool.toolchanger is None:
                tool.toolchanger = self.default_toolchanger
            tool.toolchanger.register_tool(tool)
            self.all_tools[tool.name] = tool

            if tool.number is not None:
                if tool.number not in self.all_tools_by_number:
                    self.all_tools_by_number[tool.number] = tool
                else:
                    raise self.config.error(
                        "Tool number %d is already used by tool %s."
                        % (tool.number, self.all_tools_by_number[tool.number].name)
                    )

            if getattr(tool, "sync_probe_offsets", False):
                if self.probe_offset_tool is not None:
                    raise self.config.error(
                        "Only one tool may enable sync_probe_offsets "
                        "(already set on '%s', also set on '%s')."
                        % (self.probe_offset_tool.name, tool.name)
                    )
                self.probe_offset_tool = tool

        for tc in self.all_toolchangers.values():
            if tc.parent_tool is not None:
                self._tools_having_tc[tc.parent_tool] = tc

        for tool in (self.TOOL_NONE, self.TOOL_UNKNOWN):
            self.all_tools[tool.name] = tool

    def _register_tool_gcode_commands(self):
        """Register Gcode commands for all tools having a number."""
        new_toolnumbers: list[int] = []
        for tool in self.all_tools.values():
            if tool.number is not None and tool.number > self.TOOL_NONE_N:
                new_toolnumbers.append(tool.number)
                if tool.number not in self._registered_toolnumbers:
                    self._registered_toolnumbers.append(tool.number)
                    self.gcode.register_command(
                        "KMB_T" + str(tool.number),
                        tool.cmd_SelectTool,
                        False,
                        "Select tool " + tool.name + " with number " + str(tool.number),
                    )
        # Get all toolnumbers from self._registered_toolnumbers that are not in new_toolnumbers.
        # This removes all tools that have been removed since reading the config file.
        for toolnumber in (
            x for x in self._registered_toolnumbers if x not in new_toolnumbers
        ):
            self.gcode.register_command("KMB_T" + str(toolnumber), None)

    def _recursive_configure_inherited_attributes(
        self, tc: "kmb_toolchanger.KambiumToolchanger"
    ):
        """Recursively configure inherited parameters for all toolchangers and tools."""
        tc.configure_inherited_params()
        for tool in (
            tool for tool in tc.tools.values() if tool.toolchanger is not None
        ):
            tool.configure_inherited_params()
            # If this tool is a parent for a toolchanger
            if tool in self._tools_having_tc:
                # Run this method for the toolchanger that has this tool as a parent.
                self._recursive_configure_inherited_attributes(
                    self._tools_having_tc[tool]
                )

    def _recursive_initialize_toolchangers(
        self,
        tc: "kmb_toolchanger.KambiumToolchanger",
        init_mode: "kmb_toolchanger.KambiumToolchanger.InitModeType"
    ):
        """Initialize all toolchangers that have init_mode == ON_START
        and have a parent tool that has been initialized."""
        if tc.init_mode == init_mode:
            tc.initialize()

        # Check if any toolchangers exist on next level and run this method for them.
        for tool in (
            tool for tool in tc.tools.values() if tool in self._tools_having_tc
        ):
            self._recursive_initialize_toolchangers(
                self._tools_having_tc[tool], init_mode
            )

    def configure_inherited_params(self):
        super().configure_inherited_params()
        KambiumBaseClass.state.fset(self, self.StateType.CONFIGURED)  # type: ignore

    def _migrate_legacy_global_offset(self):
        """Migrate legacy persisted kmb.global_offset once into default_toolchanger.offset."""
        legacy_state = dict(self.persistent_state)
        if "global_offset" not in legacy_state:
            return
        legacy_offset = legacy_state.pop("global_offset")
        if (
            isinstance(legacy_offset, (list, tuple))
            and len(legacy_offset) == 3
            and any(float(v) != 0.0 for v in legacy_offset)
            and self.default_toolchanger is not None
        ):
            current = self.default_toolchanger.offset or [0.0, 0.0, 0.0]
            migrated = [round(float(current[i]) + float(legacy_offset[i]), 6) for i in range(3)]
            self.default_toolchanger.set_offset(migrated)
            self.log.always(
                f"Kambium WARNING: Migrated legacy persisted global_offset {list(legacy_offset)} "
                f"into toolchanger '{self.default_toolchanger.name}' offset ({migrated}). "
                "global_offset is now a computed read-only property."
            )
        else:
            self.log.always(
                f"Kambium WARNING: Removed deprecated persisted global_offset ({legacy_offset}). "
                "global_offset is now a computed read-only property."
            )
        self._ensure_persistent()
        self._kambium_persistent.save_value(
            self._get_type_for_persistent_state(), legacy_state, "State", True
        )

    def next_activation_seq(self) -> int:
        self._activation_seq += 1
        return self._activation_seq

    @staticmethod
    def mask_offset_to_axes(offset: list[float], axes: str) -> list[float]:
        """Mask an [x, y, z] offset list to the axes listed in axes (e.g. 'XYZ', 'Z')."""
        axes_upper = (axes or "XYZ").upper()
        return [
            float(offset[i]) if INDEX_TO_XYZ[i] in axes_upper else 0.0
            for i in range(3)
        ]

    def get_effective_offset(
        self, node: typing.Optional[KambiumBaseClass]
    ) -> list[float]:
        """Return the bottom-up effective offset for a tool or toolchanger."""
        if node is None or node in self.INVALID_TOOLS:
            return [0.0, 0.0, 0.0]
        return list(node.effective_offset)

    def get_chain_offset_for_tool(
        self, tool: typing.Optional[KambiumBaseToolClass]
    ) -> list[float]:
        """Compute the full chain offset from root toolchanger down to tool,
        applying each toolchanger's offset_axes mask along the way.
        Independent of which tool is currently selected."""
        if tool is None or tool in self.INVALID_TOOLS:
            return [0.0, 0.0, 0.0]
        total = [0.0, 0.0, 0.0]
        node: typing.Optional[KambiumBaseToolClass] = tool
        visited: set[int] = set()
        while node is not None and node not in self.INVALID_TOOLS:
            if id(node) in visited:
                raise ValueError(f"Cycle detected in tool hierarchy at '{node.name}'.")
            visited.add(id(node))
            node_off = node.offset if node.offset is not None else [0.0, 0.0, 0.0]
            total = [total[i] + float(node_off[i]) for i in range(3)]
            tc = node.toolchanger
            if tc is None:
                break
            tc_off = tc.offset if tc.offset is not None else [0.0, 0.0, 0.0]
            total = [total[i] + float(tc_off[i]) for i in range(3)]
            total = self.mask_offset_to_axes(total, getattr(tc, "offset_axes", "XYZ"))
            node = tc.parent_tool
        return [round(v, 6) + 0.0 for v in total]

    @staticmethod
    def kambium_offset_to_probe_offsets(
        offset: list[float],
    ) -> tuple[float, float, float]:
        """Map a Kambium reference offset [kx, ky, kz] into Klipper [probe]
        (x_offset, y_offset, z_offset) convention:
          x_offset = -kx   (probe_x - nozzle_x)
          y_offset = -ky   (probe_y - nozzle_y)
          z_offset = +kz   (bed-to-nozzle distance when probe triggers)
        """
        return (
            round(-float(offset[0]), 6) + 0.0,
            round(-float(offset[1]), 6) + 0.0,
            round(float(offset[2]), 6) + 0.0,
        )

    def get_synced_probe_offsets(self) -> tuple[float, float, float]:
        """Return the configured probe tool's offsets in Klipper [probe] convention."""
        if self.probe_offset_tool is None:
            if callable(self._orig_probe_get_offsets):
                return tuple(self._orig_probe_get_offsets())  # type: ignore
            return (0.0, 0.0, 0.0)
        chain_offset = self.get_chain_offset_for_tool(self.probe_offset_tool)
        trig = getattr(self.probe_offset_tool, "probe_trigger_offset", None)
        if trig:
            chain_offset = [
                round(float(chain_offset[i]) + float(trig[i]), 6) + 0.0
                for i in range(3)
            ]
        return self.kambium_offset_to_probe_offsets(chain_offset)

    def sync_probe_offsets(self):
        """Push synced probe offsets onto the wrapped Klipper [probe] object's attributes."""
        probe = self._probe_object
        if probe is None or self.probe_offset_tool is None:
            return
        ox, oy, oz = self.get_synced_probe_offsets()
        targets = [probe]
        probe_offsets_helper = getattr(probe, "probe_offsets", None)
        if probe_offsets_helper is not None:
            targets.append(probe_offsets_helper)
        for target in targets:
            for attr, val in (("x_offset", ox), ("y_offset", oy), ("z_offset", oz)):
                if hasattr(target, attr):
                    try:
                        setattr(target, attr, val)
                    except AttributeError:
                        pass

    def install_probe_offset_sync(self) -> bool:
        """Wrap Klipper's [probe] get_offsets() so it supplies the calibrated probe
        tool's offset dynamically at runtime."""
        if self.probe_offset_tool is None:
            return False
        probe = self.printer.lookup_object("probe", None)
        if probe is None:
            if self.log is not None:
                self.log.always(
                    f"Kambium WARNING: sync_probe_offsets is enabled on tool "
                    f"'{self.probe_offset_tool.name}', but no [probe] object was found."
                )
            return False
        if self._probe_object is not probe:
            self._probe_object = probe
            self._orig_probe_get_offsets = getattr(probe, "get_offsets", None)
            probe.get_offsets = self.get_synced_probe_offsets
        self.sync_probe_offsets()
        if self.log is not None:
            ox, oy, oz = self.get_synced_probe_offsets()
            self.log.info(
                f"Kambium: Syncing [probe] offsets from tool '{self.probe_offset_tool.name}' "
                f"-> ({ox}, {oy}, {oz})"
            )
        return True

    def get_active_offset_groups(self) -> dict[str, dict[str, typing.Any]]:
        """Arbitrate active root toolchangers by offset_group.

        Within the same offset_group, only the most recently activated root
        toolchanger with a selected tool contributes; if none has a selected tool,
        a root toolchanger with a non-zero effective_offset (e.g. base offset)
        still contributes. Across different groups, contributions sum per axis.
        """
        winners: dict[str, "kmb_toolchanger.KambiumToolchanger"] = {}
        for root_tc in self.get_root_toolchangers():
            has_tool = root_tc.selected_tool not in self.INVALID_TOOLS
            eff = root_tc.effective_offset
            has_offset = any(float(v) != 0.0 for v in eff)
            if not has_tool and not has_offset:
                continue
            group = root_tc.offset_group
            prev = winners.get(group)
            if prev is None:
                winners[group] = root_tc
            else:
                prev_has_tool = prev.selected_tool not in self.INVALID_TOOLS
                if has_tool and not prev_has_tool:
                    winners[group] = root_tc
                elif has_tool == prev_has_tool and root_tc._activation_seq > prev._activation_seq:
                    winners[group] = root_tc

        result: dict[str, dict[str, typing.Any]] = {}
        for group, root_tc in winners.items():
            result[group] = {
                "toolchanger": root_tc.name,
                "active_tool": root_tc.active_tool.name,
                "offset_axes": root_tc.offset_axes,
                "offset": root_tc.effective_offset,
            }
        return result

    @property
    def global_offset(self) -> list[float]:
        """Computed read-only final arbitrated [x, y, z] offset across all active offset_groups."""
        total = [0.0, 0.0, 0.0]
        for group_info in self.get_active_offset_groups().values():
            group_offset = group_info["offset"]
            for i in range(3):
                total[i] += float(group_offset[i])
        return [round(v, 6) for v in total]

    def uses_internal_tool_offset(self) -> bool:
        """Return True if apply_tool_offset is enabled on kmb, any toolchanger, or any tool."""
        if getattr(self, "apply_tool_offset", False):
            return True
        for tc in self.all_toolchangers.values():
            if getattr(tc, "apply_tool_offset", False):
                return True
        for tool in self.all_tools.values():
            if tool not in self.INVALID_TOOLS and getattr(tool, "apply_tool_offset", False):
                return True
        return False

    def sync_tool_offset(self):
        """Sync the internal move_transform offset with kmb.global_offset when enabled."""
        if self.offset_transform.installed:
            self.offset_transform.sync_from_kambium()

    @property
    def active_tool(self) -> KambiumBaseToolClass:
        return self._active_tool

    @active_tool.setter
    def active_tool(self, value: typing.Union[str, KambiumBaseToolClass]):
        if isinstance(value, KambiumBaseClass):
            tool = value
        elif isinstance(value, str):
            tool = self.all_tools.get(value, None)
            if tool is None:
                raise ValueError("active_tool: tool name not found: %s." % str(value))

        elif isinstance(value, int):  # If value is an int for backwayds compatibility.
            tool = self.all_tools_by_number.get(value, None)
            if tool is None:
                raise ValueError("active_tool: tool number not found: %s." % str(value))
        else:
            raise TypeError(
                "active_tool must be a KambiumTool, a string representing the tool name"
                + " or an int representing the current tool number."
            )

        self._active_tool = tool

        # Set the active tool in the toolchanger if not TOOL_NONE or TOOL_UNKNOWN.
        if self._active_tool.toolchanger is not None:
            if self._active_tool.toolchanger.selected_tool != tool:
                self._active_tool.toolchanger.selected_tool = tool  # type: ignore # subclassing
            root_tc = self._active_tool.get_root_toolchanger()
            if root_tc is not None and root_tc == self.default_toolchanger:
                root_tc.active_tool = tool

        self.log.trace("kmb.active_tool set to: " + tool.name)

        # Not used for now. Maybe later.
        # self.persistent_state_set("active_tool", tool.name)

    @property
    def active_tool_n(self) -> int:
        return self._active_tool.number

    @property
    def state(self):
        if not self.propagate_state:
            return self._state
        if not self.all_toolchangers:
            return self.StateType.UNINITIALIZED
        tc_states = [tc.state for tc in self.all_toolchangers.values()]
        for bubbling_state in (
            self.StateType.ERROR,
            self.StateType.NOT_CONFIGURED,
            self.StateType.UNINITIALIZED,
        ):
            if bubbling_state in tc_states:
                return bubbling_state
        return self.StateType.READY

    @state.setter
    def state(self, value):
        if self.propagate_state:
            raise ValueError(
                "Kambium top-level state is derived from toolchangers when "
                "propagate_state is True and cannot be set directly. "
                "Set state on a TOOL or TOOLCHANGER instead, or set "
                "propagate_state: False."
            )
        super(Kambium, type(self)).state.fset(self, value)  # type: ignore
        if self._state == self.StateType.ERROR and self.log is not None:
            self.log.always(f"Kambium {self.name} is in ERROR state.")

    cmd_KMB_TOOLCHANGER_SET_SELECTED_TOOL_help = (
        "TOOL=<name> | T=<index> [TOOLCHANGER=<value>]\n"
        + "Set the selected tool in the toolchanger."
    )

    def cmd_KMB_TOOLCHANGER_SET_SELECTED_TOOL(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        try:
            tool = self.get_tool_from_gcmd(gcmd)
            toolchanger = self.get_toolchanger_from_gcmd(gcmd)
            if tool.name not in toolchanger.tools and tool not in self.INVALID_TOOLS:
                raise self.printer.command_error(
                    "Tool %s not found in toolchanger %s." % (tool.name, toolchanger.name)
                )
            toolchanger.selected_tool = tool
        except Exception as e:
            raise self.printer.command_error(
                f"Error setting selected tool with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    cmd_KMB_TOOLCHANGER_INITIALIZE_help = (
        "[TOOLCHANGER=<value>]\n"
        + "Initialize the toolchanger before use or when in ERROR state."
    )

    def cmd_KMB_TOOLCHANGER_INITIALIZE(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        self.get_toolchanger_from_gcmd(gcmd).initialize()

    cmd_KMB_TOOLCHANGER_ENGAGE_help = (
        "[TOOLCHANGER=<name>] [DISREGARD_ENGAGED=<0|1>]\n"
        + "Engage the toolchanger, lock in place.\n"
    )

    def cmd_KMB_TOOLCHANGER_ENGAGE(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        try:
            de = self.parse_bool(gcmd.get("DISREGARD_ENGAGED", "False"))
            self.get_toolchanger_from_gcmd(gcmd).engage(disregard_engaged=de)
        except Exception as e:
            raise self.printer.command_error(
                f"Error engaging toolchanger with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    cmd_KMB_TOOLCHANGER_DISENGAGE_help = (
        "[TOOLCHANGER=<name>] [DISREGARD_DISENGAGED=<0|1>]\n"
        + "Disengage the toolchanger, unlock from place."
    )

    def cmd_KMB_TOOLCHANGER_DISENGAGE(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        try:
            de = self.parse_bool(gcmd.get("DISREGARD_DISENGAGED", "False"))
            self.get_toolchanger_from_gcmd(gcmd).disengage(de)
        except Exception as e:
            raise self.printer.command_error(
                f"Error disengaging toolchanger with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    cmd_KMB_SET_STATE_help = (
        "[TOOLCHANGER=<name> | TOOL=<name> | T=<index>]\n"
        + "[STATE=<ERROR | DROPPED | NOT_CONFIGURED | CONFIGURING | CONFIGURED | "
        + "UNINITIALIZED | INITIALIZING | INITIALIZED | READY | CHANGING | "
        + "ENGAGING | SELECTING | DISENGAGING | DESELECTING | ENGAGED | "
        + "SELECTED | ACTIVE>]\n"
        + "Set the state of the Kambium Tool, Toolchanger or Kambium "
        + "itself if no tool or toolchanger.\n STATE= Defaut is ERROR."
    )

    def cmd_KMB_SET_STATE(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        try:
            value = typing.cast(str, gcmd.get("STATE", "")).upper()
            tool = self.get_tool_from_gcmd(gcmd, False, True)
            toolchanger = self.get_toolchanger_from_gcmd(gcmd, True)

            if value and value not in self.StateType.__members__:  # type: ignore
                raise self.printer.command_error(
                    f"KMB_SET_STATE: Invalid STATE: {value}."
                    + f" Valid states are: {self.StateType.__members__}")

            if tool:
                if not value:
                    self.gcode.respond_info(
                        f"Tool {tool.name} state is: {tool.state}."
                    )
                else:
                    tool.state = value
            elif toolchanger:
                if not value:
                    self.gcode.respond_info(
                        f"Toolchanger {toolchanger.name} state is: {toolchanger.state}."
                    )
                else:
                    toolchanger.state = value
            else:
                if not value:
                    self.gcode.respond_info(
                        f"Kambium state is: {self.state}."
                    )
                else:
                    self.state = value
        except Exception as e:
            value = ""
            raise self.printer.command_error(
                f"Error setting state with command {gcmd.get_commandline()}: {str(e)}"
                ) from e

    cmd_KMB_SET_ACTIVE_TOOL_help = (
        "TOOL=<name> | T=<index>\n Set the active tool.\n"
    )

    def cmd_KMB_SET_ACTIVE_TOOL(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        prev_tool = self.active_tool
        tool = self.get_tool_from_gcmd(gcmd)
        self.active_tool = tool
        if tool in self.INVALID_TOOLS:
            if prev_tool not in self.INVALID_TOOLS and prev_tool.toolchanger is not None:
                prev_tc = prev_tool.toolchanger
                if prev_tc.selected_tool == prev_tool:
                    prev_tc.selected_tool = tool
                root_tc = prev_tool.get_root_toolchanger()
                if root_tc is not None and (
                    root_tc == self.default_toolchanger
                    or root_tc.active_tool == prev_tool
                ):
                    root_tc.active_tool = tool
            elif self.default_toolchanger is not None:
                self.default_toolchanger.selected_tool = tool
                self.default_toolchanger.active_tool = tool
        self.sync_tool_offset()
        self._run_on_set_active_tool_gcode(tool)

    def _run_on_set_active_tool_gcode(self, tool: "kmb_tool.KambiumTool"):
        is_valid_tool = tool and tool not in self.INVALID_TOOLS
        if is_valid_tool and tool.has_gcode_template("_on_set_active_tool_gcode"):
            target = tool
        elif self.has_gcode_template("_on_set_active_tool_gcode"):
            target = self
        else:
            return
        myself = tool if is_valid_tool else self
        toolchanger = getattr(tool, "toolchanger", None) if tool else None
        try:
            target.run_gcode_template(
                template_attr="_on_set_active_tool_gcode",
                myself=myself,
                toolchanger=toolchanger,
            )
        except Exception as e:
            raise self.printer.command_error(
                f"Failed to run on_set_active_tool_gcode: {e}"
            ) from e

    cmd_KMB_DESELECT_ALL_help = (
        "[TOOL=<name> | T=<index> | TOOLCHANGER=<name>]\n"
        + "Recursively deselect all tools, or only tools within the specified tool or toolchanger scope."
    )

    def cmd_KMB_DESELECT_ALL(
        self, gcmd=None
    ):  # pylint: disable=invalid-name
        tool = None
        toolchanger = None
        if gcmd is not None:
            tool = self.get_tool_from_gcmd(gcmd, explicit=True)
            toolchanger = self.get_toolchanger_from_gcmd(gcmd, explicit=True)
            if tool is not None and toolchanger is not None:
                raise gcmd.error(
                    "Can't use both TOOL/T and TOOLCHANGER parameter at the same time."
                )
        self.run_with_profile(
            self.deselect_all_tools, tool=tool, toolchanger=toolchanger
        )

    def _collect_toolchanger_subtree(
        self, toolchanger: "kmb_toolchanger.KambiumToolchanger"
    ) -> list["kmb_toolchanger.KambiumToolchanger"]:
        subtree = [toolchanger]
        for tool in toolchanger.tools.values():
            if tool in self._tools_having_tc:
                subtree.extend(
                    self._collect_toolchanger_subtree(self._tools_having_tc[tool])
                )
        return subtree

    def deselect_all_tools(
        self,
        tool: typing.Optional["kmb_tool.KambiumTool"] = None,
        toolchanger: typing.Optional["kmb_toolchanger.KambiumToolchanger"] = None,
    ):
        deselectable_states = (
            self.StateType.SELECTED,
            self.StateType.ACTIVE,
            self.StateType.ENGAGED,
        )

        if tool is not None and toolchanger is not None:
            raise self.printer.command_error(
                "Can't specify both tool and toolchanger to deselect_all_tools."
            )

        if tool is not None:
            if tool in self.INVALID_TOOLS:
                raise self.printer.command_error(
                    f"Tool {tool.name} can't be deselected."
                )
            if tool in self._tools_having_tc:
                self.deselect_all_tools(toolchanger=self._tools_having_tc[tool])
            if tool.state not in deselectable_states:
                self.log.info(
                    f"Tool {tool.name} is in state {tool.state} and not selected."
                )
                return
            try:
                tool.deselect()
            except Exception as e:
                raise Exception(f"Failed to deselect tool {tool.name}: {e}") from e
            return

        if toolchanger is None:
            if self.active_tool == self.TOOL_UNKNOWN:
                raise self.printer.command_error(
                    "Unknown tool is active and can't be deselected."
                )
            target_tcs = list(self.all_toolchangers.values())
        else:
            if (
                toolchanger.is_primary_platform()
                and self.active_tool == self.TOOL_UNKNOWN
            ):
                raise self.printer.command_error(
                    "Unknown tool is active and can't be deselected."
                )
            target_tcs = self._collect_toolchanger_subtree(toolchanger)

        for tc in target_tcs:
            if (
                tc.selected_tool == self.TOOL_UNKNOWN
                and tc.state == self.StateType.SELECTED
            ):
                raise self.printer.command_error(
                    f"Toolchanger {tc.name} has unknown tool selected "
                    + "and can't be deselected."
                )

        if toolchanger is None and self.active_tool != self.TOOL_NONE:
            self.active_tool.deselect()

        try:
            # Traverse tools and deselect them from the deepest towards the top.
            def deselect(t: "kmb_tool.KambiumTool"):
                if (
                    t not in self.INVALID_TOOLS
                    and t.state in deselectable_states
                ):
                    t.deselect()

            self.traverse_tools_from_deepest(deselect, toolchanger=toolchanger)
        except Exception as e:
            raise Exception("Failed to deselect all tools: %s" % str(e)) from e

    cmd_KMB_SET_AND_SAVE_PARTFAN_SPEED_help = (
        "[TOOL=<name> | T=<index>] [S=<value>]\n"
        + "Save the fan speed to be recovered at ToolChange."
    )

    def cmd_KMB_SET_AND_SAVE_PARTFAN_SPEED(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        try:
            tool = self.get_tool_from_gcmd(gcmd)
            fanspeed = typing.cast(float, gcmd.get_float("S", 1.0, 0.0, 255.0))
            self.set_and_save_fan_speed(tool, fanspeed)
        except Exception as e:
            raise gcmd.error(
                f"Failed to set and save fan speed with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    def set_and_save_fan_speed(self, tool: kmb_tool.KambiumTool, fanspeed: float):
        if fanspeed > 1:
            fanspeed = fanspeed / 255.0

        self.log.trace(
            f"set_and_save_fan_speed: T{tool.name}: Saving fan speed: {fanspeed}."
        )

        self.saved_fan_speed = fanspeed
        self.tool_fan_speed_set(tool, fanspeed)

    cmd_KMB_TEMPERATURE_WAIT_WITH_TOLERANCE_help = (
        "[TOOL=<name> | T=<index>] [TOLERANCE=<0-9>]\n"
        + "Waits for current tool temperature, or a specified.\n"
        + "TOOL= Tool name or T= Tool number or HEATER= Coma separated list of heater names.\n"
        + "TOLERANCE= Tolerance in degC. Defaults to 1*C."
    )

    def cmd_KMB_TEMPERATURE_WAIT_WITH_TOLERANCE(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        """Waits for current tool temperature, or a specified tool or heater's temperature.
        This command can be used without any additional parameters.
        Without parameters it waits for bed and current heaters.
        Only one of either P or H may be used.

        TOOL= Tool name.
        T= Tool number.
        HEATER= Coma separated list of heater names.
        TOLERANCE=nnn Tolerance in degC. Defaults to 1*C.
        Wait will wait until heater is between set temperature +/- tolerance."""
        heater_names = []
        tolerance = gcmd.get_float(
            "TOLERANCE", DEFAULT_WAIT_FOR_TEMPERATURE_TOLERANCE, minval=0.0, maxval=9.0
        )
        var_heater = typing.cast(str, gcmd.get("HEATER", None))
        tool = self.get_tool_from_gcmd(gcmd, explicit=True)

        if var_heater and tool:
            raise gcmd.error(
                "Can't use both TOOL and HEATER parameter at the same time."
            )

        available_heaters = typing.cast(
            "klippy_heaters.PrinterHeaters", self.printer.lookup_object("heaters")
        ).available_heaters

        # If neither tool or heaters are given, also wait for bed.
        if not tool and not var_heater:
            if "heater_bed" in available_heaters:
                heater_names.append("heater_bed")

        # If heater names are specified
        if var_heater:
            var_heater = var_heater.replace(" ", "").split(",")
            lcase_heater_names_dict = {
                heater.lower(): heater for heater in available_heaters
            }
            for name in var_heater:
                if name.lower() not in lcase_heater_names_dict:
                    raise gcmd.error(
                        "Heater name %s is not a valid heater name." % name
                    )
                heater_names.append(lcase_heater_names_dict[name.lower()])
        # If tool name is specified or neither tool or heater is specified.
        else:
            # Get a valid active tool if no tool is specified.
            if not tool:
                tool = self.get_tool_from_gcmd(gcmd)
            heater_names += [tool_heater.name for tool_heater in tool.extruder.heaters]

        self.log.trace(
            f"cmd_KMB_TEMPERATURE_WAIT_WITH_TOLERANCE: Heater names: {heater_names}."
        )

        for name in heater_names:
            self._temperature_wait_with_tolerance(name, tolerance, tool=tool)

    def _is_safety_error_active(
        self, tool: typing.Optional["kmb_tool.KambiumTool"] = None
    ) -> bool:
        """Returns True if Kambium, the given tool, or its toolchanger is in ERROR state."""
        if self.state == self.StateType.ERROR:
            return True
        if tool is not None and tool not in self.INVALID_TOOLS:
            if tool.state in (self.StateType.ERROR, self.StateType.DROPPED):
                return True
            tc = getattr(tool, "toolchanger", None)
            if tc is not None and tc.state == tc.StateType.ERROR:
                return True
        else:
            for tc in self.all_toolchangers.values():
                if tc.state == tc.StateType.ERROR:
                    return True
        return False

    def _temperature_wait_with_tolerance(
        self,
        heater_name,
        tolerance,
        tool: typing.Optional["kmb_tool.KambiumTool"] = None,
    ):  # pylint: disable=invalid-name
        reactor = self.printer.get_reactor()
        heater_obj = self.printer.lookup_object(heater_name)
        curtime = reactor.monotonic()
        target_temp = float(heater_obj.get_status(curtime)["target"])

        if target_temp <= LOWEST_ALLOWED_TEMPERATURE_TO_WAIT_FOR:
            return

        if self._is_safety_error_active(tool):
            raise self.printer.command_error(
                f"Kambium SAFETY: Aborting temperature wait for heater {heater_name} "
                "because toolchanger is in ERROR state."
            )

        tc = getattr(tool, "toolchanger", None) if (tool is not None and tool not in self.INVALID_TOOLS) else None
        safety = getattr(tc, "safety", None) if tc is not None else None
        watch_drop_during_wait = (
            safety is not None and safety.should_watch_drop_during_wait(tool)
        )
        if watch_drop_during_wait and safety is not None:
            safety.reset_wait_drop_watch()

        self.log.info(
            f"Waiting for heater {heater_name} to reach {target_temp}"
            + f" with a tolerance of {tolerance}."
        )

        try:
            while True:
                curtime = reactor.monotonic()

                # Check if a safety error occurred (e.g. from KambiumSafety callback/timer)
                if self._is_safety_error_active(tool):
                    raise self.printer.command_error(
                        f"Kambium SAFETY: Aborting temperature wait for heater {heater_name} "
                        "due to safety ERROR state."
                    )

                # Check if Klipper shut down
                is_shutdown = getattr(self.printer, "is_shutdown", None)
                if callable(is_shutdown) and is_shutdown():
                    raise self.printer.command_error(
                        f"Aborting temperature wait for heater {heater_name} due to printer shutdown."
                    )

                # If waiting inside a toolchange after the tool was already physically attached,
                # monitor for unexpected tool drop instead of waiting until heating completes.
                pause_duration = 0.25
                if watch_drop_during_wait and safety is not None:
                    next_pause = safety.check_drop_during_wait(
                        tool, curtime, heater_name=heater_name
                    )
                    if next_pause is not None:
                        pause_duration = next_pause

                status = heater_obj.get_status(curtime)
                target_temp = float(status["target"])
                if target_temp <= LOWEST_ALLOWED_TEMPERATURE_TO_WAIT_FOR:
                    self.log.info(
                        f"Wait for heater {heater_name} ended because target temperature was lowered to {target_temp}."
                    )
                    return

                if hasattr(heater_obj, "get_temp"):
                    current_temp, _ = heater_obj.get_temp(curtime)
                else:
                    current_temp = float(status["temperature"])

                min_temp = target_temp - tolerance
                max_temp = target_temp + tolerance
                if min_temp <= current_temp <= max_temp:
                    break

                reactor.pause(curtime + pause_duration)
        finally:
            if watch_drop_during_wait and safety is not None:
                safety.reset_wait_drop_watch()

        self.log.info("Wait for heater " + heater_name + " complete.")

    cmd_KMB_TOOL_SET_TEMPERATURE_help = (
        "[TOOL=<name> | T=<index>] [ACTV_TMP=<temperature>] [STDB_TMP=<temperature>]"
        + "[CHNG_STATE=<0|1|2>|<OFF|STANDBY|ACTIVE>] [STDB_TIMEOUT=<seconds>]"
        + "[SHTDWN_TIMEOUT=<seconds>]\n"
        + "Waits for all temperatures, or a specified (TOOL) tool or"
        + "(HEATER) heater's temperature within (TOLERANCE) tolerance."
    )

    def cmd_KMB_TOOL_SET_TEMPERATURE(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        """
        [TOOL=<name> | T=<index>] [ACTV_TMP=<temperature>] [STDB_TMP=<temperature>]
        [CHNG_STATE=<0|1|2>|<OFF|STANDBY|ACTIVE>] [STDB_TIMEOUT=<seconds>]
        [SHTDWN_TIMEOUT=<seconds>]
        Set tool temperature.
        TOOL= Tool number, optional. If this parameter is not provided, the current tool is used.
        STDB_TMP= Standby temperature(s), optional
        ACTV_TMP= Active temperature(s), optional
        CHNG_STATE = Change Heater State, optional:
            0/OFF = off
            1/STANDBY = standby temperature(s)
            2/ACTIVE = active temperature(s).
        STDB_TIMEOUT = Time in seconds to wait between changing heater
            state to standby and setting heater target temperature to standby
            temperature when standby temperature is lower than tool temperature.
            Use for example 0 to change immediately to standby temperature.
        SHTDWN_TIMEOUT = Time in seconds to wait from docking tool to shutting
        off the heater, optional.
            Use for example 86400 to wait 24h if you want to disable shutdown timer.
        """
        try:
            tool = self.get_tool_from_gcmd(gcmd)

            stdb_tmp = gcmd.get_float("STDB_TMP", None, minval=0.0)
            actv_tmp = gcmd.get_float("ACTV_TMP", None, minval=0.0)
            chng_state = typing.cast(str, gcmd.get("CHNG_STATE", None))
            stdb_timeout = gcmd.get_float("STDB_TIMEOUT", None, minval=0)
            shtdwn_timeout = gcmd.get_float("SHTDWN_TIMEOUT", None, minval=0)

            self.log.trace(
                f"cmd_KMB_TOOL_SET_TEMPERATURE: T{tool.name}: stdb_tmp:{stdb_tmp}, "
                + f"actv_tmp:{actv_tmp}, chng_state:{chng_state}, "
                + f"stdb_timeout:{stdb_timeout}, shtdwn_timeout:{shtdwn_timeout}."
            )

            if len(self.all_tools[tool.name].extruder.heaters) < 1:
                self.log.debug(f"T{tool.name} has no heaters! Nothing to do.")
                return

            set_heater_cmd = {}

            if stdb_tmp is not None:
                set_heater_cmd["heater_standby_temp"] = float(stdb_tmp)
            if actv_tmp is not None:
                set_heater_cmd["heater_active_temp"] = float(actv_tmp)
            if stdb_timeout is not None:
                set_heater_cmd["heater_active_to_standby_delay"] = max(stdb_timeout, 0.1)
            if shtdwn_timeout is not None:
                set_heater_cmd["heater_standby_to_powerdown_delay"] = max(shtdwn_timeout, 0.1)
            if chng_state is not None:
                set_heater_cmd["heater_state"] = HeaterStateType.parse_heater_state(
                    chng_state
                )

            if len(set_heater_cmd) > 0:
                tool.set_heaters(**set_heater_cmd)
            else:
                # Print out the current temperature settings.
                ext = tool.extruder
                msg = (
                    f"{tool.name} is {ext.state}:\n"
                    + f"Active temperature: {ext.active_temp}\n"
                    + f"Standby temperature: {ext.standby_temp}\n"
                    + f"Active to Standby timer: {ext.active_to_standby_delay} seconds\n"
                    + f"Standby to Off timer: {ext.standby_to_powerdown_delay} seconds\n"
                )

                if ext.state == HeaterStateType.STANDBY:
                    first_heater_object = self.all_heaters[ext.heaters[0].name]
                    to_standby_timer = (
                        first_heater_object.timer_heater_active_to_standby_delay
                    )
                    to_standby_timer_wake = to_standby_timer.get_status()["next_wake"]
                    if to_standby_timer_wake:
                        msg += (
                            "\n Will go to standby temperature in "
                            + f"{to_standby_timer_wake} seconds."
                        )

                    to_powerdown_timer = (
                        first_heater_object.timer_heater_standby_to_powerdown_delay
                    )
                    to_powerdown_timer_wake = to_powerdown_timer.get_status()[
                        "next_wake"
                    ]
                    if to_powerdown_timer_wake:
                        msg += (
                            "\n Will power down in "
                            + f"{to_powerdown_timer_wake} seconds."
                        )
                gcmd.respond_info(msg)
        except ValueError as e:
            raise gcmd.error(
                "KMB_TOOL_SET_TEMPERATURE: Error: %s" % str(e)
            ) from e.with_traceback(e.__traceback__)

    cmd_KMB_HEATERS_PAUSE_help = (
        "Turns off all heaters and saves changes made to be resumed by "
        + "KMB_HEATERS_RESUME."
    )

    def cmd_KMB_HEATERS_PAUSE(
        self, gcmd
    ):  # pylint: disable=invalid-name, unused-argument
        self.set_all_tool_heaters_off()

    def set_all_tool_heaters_off(self):
        self._heaters_paused = {}
        try:
            for heater in self.all_heaters.values():
                if heater.state > HeaterStateType.OFF:
                    self._heaters_paused[heater.name] = (
                        heater.state
                    )
                    heater.state = HeaterStateType.OFF
        except Exception as e:
            raise Exception(
                f"Failing to turn off all heaters: {str(e)}"
            ) from e

    cmd_KMB_HEATERS_RESUME_help = (
        "Resumes all heaters previously turned off by KMB_HEATERS_PAUSE."
    )

    def cmd_KMB_HEATERS_RESUME(
        self, gcmd
    ):  # pylint: disable=invalid-name, unused-argument
        self.resume_all_tool_heaters()

    def resume_all_tool_heaters(self):
        try:
            for (
                heater_name,
                state,
            ) in self._heaters_paused.items():
                self.all_heaters[heater_name].state = state
        except Exception as e:
            raise Exception(
                f"Failing to resume all heaters: {str(e)}"
            ) from e

    def offset_from_gcmd(self, gcmd: "gcode.GCodeCommand", offset: list) -> list[float]:
        result = list(offset)
        for axis in ("X", "Y", "Z"):
            pos = gcmd.get_float(axis, None)
            adjust = gcmd.get_float(axis + "_ADJUST", None)
            if pos is not None:
                result[XYZ_TO_INDEX[axis]] = pos
            elif adjust is not None:
                result[XYZ_TO_INDEX[axis]] += adjust
        return result

    cmd_KMB_TOOL_OFFSET_SAVE_help = (
        "Set and save a tool or toolchanger local offset."
        + _TOOL_HELP + " [TOOLCHANGER: Toolchanger name]" + _OFFSET_HELP
        + " [APPLY=<0|1>]"
    )

    def cmd_KMB_TOOL_OFFSET_SAVE(
        self, gcmd: "gcode.GCodeCommand"
    ):  # pylint: disable=invalid-name
        tc = self.get_toolchanger_from_gcmd(gcmd, explicit=True)
        tool = self.get_tool_from_gcmd(gcmd, explicit=True)
        apply_param = gcmd.get("APPLY", None)
        should_apply = apply_param is not None and self.parse_bool(str(apply_param))

        if tool is None and tc is not None:
            base_offset = tc.offset if tc.offset is not None else [0.0, 0.0, 0.0]
            tc.set_offset(self.offset_from_gcmd(gcmd, base_offset))
            self.sync_probe_offsets()
            self.log.always(f"Toolchanger {tc.name} offset set to: {tc.offset}")
            if should_apply:
                if not self.offset_transform.installed:
                    self.log.always(
                        "Cannot apply offset: apply_tool_offset is not enabled."
                    )
                elif tc.selected_tool in self.INVALID_TOOLS:
                    self.offset_transform.set_active_offset(tc.effective_offset)
                    self.log.always(
                        f"Applied offset: {self.offset_transform.active_offset}"
                    )
                else:
                    self.sync_tool_offset()
                    self.log.always(
                        f"Applied offset: {self.offset_transform.active_offset}"
                    )
            return

        if tool is None:
            tool = self.get_tool_from_gcmd(gcmd)
        if tool in self.INVALID_TOOLS:
            raise gcmd.error(
                f"Cannot save offset for invalid tool '{getattr(tool, 'name', tool)}'."
            )
        base_offset = tool.offset if tool.offset is not None else [0.0, 0.0, 0.0]
        tool.set_offset(self.offset_from_gcmd(gcmd, base_offset))
        self.sync_probe_offsets()
        self.log.always(f"Tool {tool.name} offset set to: {tool.offset}")
        if should_apply:
            if not self.offset_transform.installed:
                self.log.always(
                    "Cannot apply offset: apply_tool_offset is not enabled."
                )
            else:
                self.sync_tool_offset()
                self.log.always(
                    f"Applied offset: {self.offset_transform.active_offset}"
                )

    ###########################################
    # TOOL REMAPING                           #
    ###########################################

    def _tool_map_to_human_string(self):
        msg = "Kambium Tools registered:"

        for tool in self.all_tools.values():
            if tool.number is None:
                toolnr = ""
            else:
                toolnr = str(tool.number)
            msg += f"\n(KMB_T{toolnr}"
            msg += " " * (2 - len(toolnr))
            msg += f") {tool.name}"

        return msg

    cmd_KMB_TOOLS_DISPLAY_help = (
        "Display the current mapping of tools to KMB_T# numbers."
    )

    def cmd_KMB_TOOLS_DISPLAY(
        self, gcmd
    ):  # pylint: disable=invalid-name, unused-argument
        self.log.always(self._tool_map_to_human_string())

    cmd_KMB_TOOL_MAP_NR_help = (
        "Remap a tool to another one."
        + "This is not persistent and will be lost on restart."
        + " [TOOL: Tool name] or [T: Tool number]"
        + " [SET: Tool number]"
    )

    def cmd_KMB_TOOL_MAP_NR(self, gcmd: "gcode.GCodeCommand"):  # pylint: disable=invalid-name
        try:
            overwite = self.parse_bool(gcmd.get("OVERWRITE", "0"))
            tool = self.get_tool_from_gcmd(gcmd, False, True)
            set_tool = gcmd.get_int("SET", minval=0)

            if set_tool in self.all_tools_by_number:
                if not overwite:
                    raise gcmd.error(
                        f"Tool number {set_tool} is already used by tool"
                        + f" {self.all_tools_by_number[set_tool].name}."
                        + " Use OVERWRITE=1 to overwrite."
                    )
                else:
                    self.all_tools_by_number[set_tool].number = None

            self.all_tools_by_number.pop(tool.number, None)
            self.all_tools_by_number[set_tool] = tool
            tool.number = set_tool
        except Exception as e:
            raise gcmd.error(
                f"Erorr remapping tool with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    def get_status(self, eventtime=None):  # pylint: disable=unused-argument
        active_tool_name = self.active_tool.name if getattr(self, "active_tool", None) is not None else ""
        active_tool_number = self.active_tool.number if getattr(self, "active_tool", None) is not None else None
        tool_none_name = self.TOOL_NONE.name if getattr(self, "TOOL_NONE", None) is not None else ""
        tool_unknown_name = self.TOOL_UNKNOWN.name if getattr(self, "TOOL_UNKNOWN", None) is not None else ""
        offset_groups = self.get_active_offset_groups() if getattr(self, "all_toolchangers", None) else {}
        global_offset = [0.0, 0.0, 0.0]
        for group_info in offset_groups.values():
            for i in range(3):
                global_offset[i] += float(group_info["offset"][i])
        global_offset = [round(v, 6) for v in global_offset]
        status = {
            "global_offset": global_offset,
            "apply_tool_offset": bool(self.uses_internal_tool_offset()),
            "applied_offset": self.offset_transform.active_offset,
            "offset_groups": offset_groups,
            "probe_offset_tool": self.probe_offset_tool.name if self.probe_offset_tool is not None else "",
            "synced_probe_offsets": list(self.get_synced_probe_offsets()) if self.probe_offset_tool is not None else None,
            "active_tool": active_tool_name,  # Active tool name for GCode compatibility.
            "active_tool_n": active_tool_number,  # Active tool number for GCode compatibility.
            "saved_fan_speed": self.saved_fan_speed,
            "state": self.state,
            "tools": list(self.all_tools.keys()) if getattr(self, "all_tools", None) is not None else [],
            "toolchangers": list(self.all_toolchangers.keys()) if getattr(self, "all_toolchangers", None) is not None else [],
            "root_toolchangers": [tc.name for tc in self.get_root_toolchangers()],
            "TOOL_NONE": tool_none_name,
            "TOOL_UNKNOWN": tool_unknown_name,
            "params_available": str(self.params.keys()),
            **self.params,
        }
        return status

    def confirm_ready_for_toolchange(self, tool: KambiumBaseToolClass):
        def _printer_is_homed_for_toolchange(required_axes: str = ""):
            # If no axes are required, then return True.
            if required_axes == "":
                return True

            curtime = self.printer.get_reactor().monotonic()
            toolhead = self.printer.lookup_object("toolhead")
            homed = toolhead.get_status(curtime)["homed_axes"].upper()

            if all(axis in homed for axis in tuple(required_axes)):
                return True

            return False

        if tool in self.INVALID_TOOLS:
            raise self.printer.command_error("Tool is TOOL_NONE or TOOL_UNKNOWN")
        if tool.toolchanger.state == tool.toolchanger.StateType.ERROR:
            raise self.printer.command_error(
                f"Toolchanger '{tool.toolchanger.name}' is in ERROR state. "
                "Run KMB_SAFETY_UNLOCK or inspect hardware before toolchanging."
            )
        if self.state == self.StateType.ERROR:
            raise self.printer.command_error(
                "Kambium is in ERROR state. "
                "Run KMB_SAFETY_UNLOCK or inspect hardware before toolchanging."
            )
        if tool.state == tool.StateType.ERROR:
            raise self.printer.command_error(
                f"Tool '{tool.name}' is in ERROR state. "
                "Run KMB_SAFETY_UNLOCK or inspect hardware before toolchanging."
            )
        if tool.state == tool.StateType.DROPPED:
            raise self.printer.command_error(
                f"Tool '{tool.name}' is in DROPPED state. "
                "Run KMB_SAFETY_UNLOCK or inspect hardware before toolchanging."
            )
        if not _printer_is_homed_for_toolchange(tool.requires_axis_homed):
            raise self.printer.command_error(
                f"Printer is not homed for toolchange: "
                f"Required axis '{tool.requires_axis_homed}' not homed for kmb_tool '{tool.name}'."
            )

    def register_heater(self, config: "configfile.ConfigWrapper", heater_name: str):
        """Ensure a kmb_heater object is loaded and registered in all_heaters."""
        if heater_name not in self.all_heaters:
            self.all_heaters[heater_name] = self.printer.load_object(
                config, "kmb_heater " + heater_name
            )
        return self.all_heaters[heater_name]

    def get_tool_by_name(self, tool_name: str) -> typing.Optional["kmb_tool.KambiumTool"]:
        """Looks up a tool by name case-insensitively."""
        if not tool_name:
            return None
        tool = self.all_tools.get(tool_name, None)
        if tool is not None:
            return tool
        tool_name_lower = tool_name.lower()
        for name, obj in self.all_tools.items():
            if name.lower() == tool_name_lower:
                return obj
        return None

    def get_toolchanger_by_name(self, tc_name: str) -> typing.Optional["kmb_toolchanger.KambiumToolchanger"]:
        """Looks up a toolchanger by name case-insensitively."""
        if not tc_name:
            return None
        tc = self.all_toolchangers.get(tc_name, None)
        if tc is not None:
            return tc
        tc_name_lower = tc_name.lower()
        for name, obj in self.all_toolchangers.items():
            if name.lower() == tc_name_lower:
                return obj
        return None

    def get_tool_from_gcmd(
        self, gcmd: "gcode.GCodeCommand", allow_invalid_active_tool: bool = True,
    explicit: bool = False) -> "kmb_tool.KambiumTool":
        """Returns the tool object specified in the gcode command or
        the active tool if none is specified and explicit is not True.
        If explicit is True, None is returned if no tool is specified in the gcode command."""
        tool_name: str = gcmd.get("TOOL", None)  # type: ignore
        tool_nr: int = gcmd.get_int("T", self.TOOL_NUMBERLESS_N)  # type: ignore
        if tool_name:
            tool = self.get_tool_by_name(tool_name)
            if not tool:
                raise gcmd.error("Tool %s not found" % (tool_name))
        elif tool_nr != self.TOOL_NUMBERLESS_N:
            if tool_nr not in self.all_tools_by_number:
                raise gcmd.error("T%d not found" % (tool_nr))
            tool = self.all_tools_by_number[tool_nr]
        elif explicit:
            return None # type: ignore
        else:
            if self.active_tool in self.INVALID_TOOLS:
                raise gcmd.error("No tool specified and no active tool")
            tool = self.active_tool
        if not allow_invalid_active_tool and tool in self.INVALID_TOOLS:
            raise gcmd.error(f"Tool {tool.name} not allowed.")
        return tool  # type: ignore

    def get_toolchanger_from_gcmd(
        self, gcmd: "gcode.GCodeCommand", explicit = False
    ) -> "kmb_toolchanger.KambiumToolchanger":
        """Returns the toolchanger object specified in the gcode command.
        If none are specified it will either return None if explicit is True or
        the default toolchanger if only one toolchanger is available and
        explicit is False, default."""
        toolchanger_name = typing.cast(str, gcmd.get("TOOLCHANGER", None))
        if toolchanger_name:
            toolchanger = self.printer.lookup_object(
                "kmb_toolchanger " + toolchanger_name, None
            )
            if not toolchanger:
                toolchanger = self.get_toolchanger_by_name(toolchanger_name)
            if not toolchanger:
                raise gcmd.error("Toolchanger %s not found" % (toolchanger_name))
        elif explicit:
            return None # type: ignore
        else:
            if len(self.all_toolchangers) > 1:
                raise gcmd.error(
                    "No toolchanger specified and more than one available."
                    + f" Available toolchangers: {self.all_toolchangers.keys()}"
                    )
            toolchanger = self.default_toolchanger
        return toolchanger

    def get_root_toolchangers(self) -> list["kmb_toolchanger.KambiumToolchanger"]:
        """Return all root toolchangers (parent_tool is None), with default_toolchanger first."""
        roots = [
            tc for tc in self.all_toolchangers.values()
            if tc.parent_tool is None
        ]
        if self.default_toolchanger in roots:
            roots.remove(self.default_toolchanger)
            roots.insert(0, self.default_toolchanger)
        return roots

    def traverse_tools_from_deepest(
        self,
        func,
        toolchanger: typing.Optional["kmb_toolchanger.KambiumToolchanger"] = None,
    ):
        def _get_nested_tools(self: Kambium, toolchanger: "kmb_toolchanger.KambiumToolchanger"):
            nested_tools = []
            for tool in toolchanger.tools.values():
                if tool in self._tools_having_tc:
                    nested_tools.append(
                        _get_nested_tools(self, self._tools_having_tc[tool])
                    )
                nested_tools.append(tool)
            return nested_tools

        def _recursive_traverse_tools(self: Kambium, item, func):
            if isinstance(item, list):
                for i in item:
                    _recursive_traverse_tools(self, i, func)
            else:
                func(item)

        roots = [toolchanger] if toolchanger is not None else self.get_root_toolchangers()
        for root_tc in roots:
            nested_tools = _get_nested_tools(self, root_tc)
            _recursive_traverse_tools(self, nested_tools, func)

    @staticmethod
    def tool_fan_speed_set(tool: "kmb_tool.KambiumTool", speed: float):
        '''If the tool has fans, set the speed of the fans.'''
        if tool.fans:
            for fan in tool.fans:
                generic_fan = typing.cast(
                    "klippy_fan_generic.PrinterFanGeneric",
                    tool.printer.lookup_object("fan_generic " + fan[0], None),
                )
                if generic_fan:
                    generic_fan.fan.set_speed_from_command(speed * float(fan[1]))
                else:
                    tool.log.always(
                        f"set_and_save_fan_speed: T{tool.name}: "
                        + f"Fan 'fan_generic {fan[0]}' not found. Can't set speed."
                    )
            return

    ###########################################
    # DEBUGGING                               #
    ###########################################
    def cmd_KMB_DEBUG_HEATERS(
        self, gcmd
    ):  # pylint: disable=invalid-name, unused-argument
        self.log.always("Kambium Debugging Heaters:")
        for heater in self.all_heaters.values():
            self.log.always(
                f"{heater.name}: {heater.state}\n"
                + f"- Active temp: {heater.heater_active_temp}\n"
                + f"- Standby temp: {heater.standby_temp}\n"
                + f"- Active to Standby delay: {heater.active_to_standby_delay}\n"
                + f"- Standby to Powerdown delay: {heater.standby_to_powerdown_delay}\n"
                + "- Timer Active to Standby counting: "
                + f"{heater.timer_heater_active_to_standby_delay.counting_down}\n"
                + "- Timer Active to Standby duration: "
                + f"{heater.timer_heater_active_to_standby_delay.duration}\n"
                + "- Timer Standby to Powerdown counting: "
                + f"{heater.timer_heater_standby_to_powerdown_delay.counting_down}\n"
                + "- Timer Standby to Powerdown duration: "
                + f"{heater.timer_heater_standby_to_powerdown_delay.duration}"
            )

    cmd_KMB_DEBUG_TOOLS_help = "Debugging tools."
    def cmd_KMB_DEBUG_TOOLS(
        self, gcmd
    ):  # pylint: disable=invalid-name, unused-argument
        self.log.always("Kambium Debugging Tools:")
        for tool in self.all_tools.values():
            if tool in self.INVALID_TOOLS:
                continue
            active_time = self.log.tool_stats[tool.name].start_time_heater_active
            standby_time = self.log.tool_stats[tool.name].start_time_heater_standby
            selected_time = self.log.tool_stats[tool.name].start_time_selected
            time_selecting = self.log.tool_stats[tool.name].start_time_spent_selecting
            time_deselecting = self.log.tool_stats[
                tool.name
            ].start_time_spent_deselecting

            self.log.always(
                f"KMB_TOOL {tool.name} (T{tool.number}):\n"
                + f"- state: {tool.state}\n"
                + f"- extruder state: {tool.extruder.state}\n"
                + f"- Active time: {self.log.seconds_to_human_string(active_time)}\n"
                + f"- Standby time: {self.log.seconds_to_human_string(standby_time)}\n"
                + f"- Selected time: {self.log.seconds_to_human_string(selected_time)}\n"
                + f"- Time spent selecting: {self.log.seconds_to_human_string(time_selecting)}\n"
                + f"- Time spent deselecting: \
                    {self.log.seconds_to_human_string(time_deselecting)}\n"
            )

def load_config(config):
    return Kambium(config)
