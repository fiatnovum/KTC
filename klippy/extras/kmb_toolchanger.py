# Kambium - Klipper Tool Changer code
# Toollock and general Tool support
#
# Copyright (C) 2024  Andrei Ignat <andrei@ignat.se>
# Copyright (C) 2026 Asher Edwards <asher@fiatnovum.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
#

# from enum import unique
import typing
from enum import unique

# Ensure sibling kmb_*.py modules resolve when loaded from klippy/plugins/
if __package__:
    import os as _os, sys as _sys
    _pkg = _sys.modules.get(__package__)
    _dir = _os.path.dirname(_os.path.realpath(__file__))
    if _pkg is not None and hasattr(_pkg, "__path__") and _dir not in _pkg.__path__:
        _pkg.__path__.append(_dir)

from .kmb_base import KambiumConstantsClass, KambiumBaseChangerClass, KambiumConfigurableEnum # pylint: disable=relative-beyond-top-level
from .kmb_safety import KambiumSafety # pylint: disable=relative-beyond-top-level

# Only import these modules in Dev environment. Consult Dev_doc.md for more info.
if typing.TYPE_CHECKING:
    try:
        from klippy import configfile
        from klippy.extras import gcode_macro as klippy_gcode_macro
    except (ImportError, ValueError):
        from ...klipper.klippy import configfile
        from ...klipper.klippy.extras import gcode_macro as klippy_gcode_macro
    from . import kmb_tool

@typing.final
class KambiumToolchanger(KambiumBaseChangerClass, KambiumConstantsClass):
    """Class initialized for each toolchanger.
    At least one toolchanger will be initialized for each printer.
    A "default_toolchanger" will be initialized if no toolchanger
    is specified in the config."""

    def __init__(self, config: 'configfile.ConfigWrapper'):
        # Most of the function is inherited from the base class.
        super().__init__(config)

        self.safety = KambiumSafety(self, config)

        # When is the toolchanger initialized in relation to printer start and homing.
        self.init_mode = self.InitModeType.get_value_from_configuration(
            config, "init_mode", self.InitModeType.MANUAL)        # type: ignore

        # And in relation to the parent tool.
        self.init_order = self.InitOrderType.get_value_from_configuration(
            config, "init_order", self.InitOrderType.INDEPENDENT)

        # Controls whether restoring a mounted tool at boot sets kmb.active_tool.
        # Defaults to True only for the primary/default platform, False for secondary root platforms.
        self.restore_active_tool_on_boot: typing.Optional[bool] = config.getboolean(
            "restore_active_tool_on_boot", None
        )

        # Offset arbitration and axis masking (applies at any toolchanger level).
        # Platforms in the same offset_group at the top level are mutually exclusive
        # (most recently activated wins); different groups sum per axis.
        self.offset_group: str = str(config.get("offset_group", "default")).strip() or "default"
        raw_offset_axes: str = str(config.get("offset_axes", "XYZ")).upper()
        self.offset_axes: str = "".join(
            axis for axis in ("X", "Y", "Z") if axis in raw_offset_axes
        )
        self._activation_seq: int = 0

        self._selected_tool = self.TOOL_UNKNOWN  # The currently active tool. Default is unknown.
        self._active_tool = self.TOOL_UNKNOWN  # Leaf active tool tracked per root platform.

        # Load the parent tool if it is defined.
        parent_tool_name = config.get("parent_tool", None)  # type: ignore
        if parent_tool_name is not None and parent_tool_name != "":
            self.parent_tool = typing.cast('kmb_tool.KambiumTool',
                                           self.printer.load_object(    # type: ignore
                config, "kmb_tool " + parent_tool_name))  # type: ignore
            if self.parent_tool is None:
                raise config.error(
                    "parent_tool %s not found for kmb_toolchanger %s."
                    % (parent_tool_name, self.name)
                )

    @property
    def selected_tool(self):
        return self._selected_tool

    @selected_tool.setter
    def selected_tool(self, value: 'kmb_tool.KambiumTool'):
        if self._selected_tool == value:
            return
        self._selected_tool = value
        self.persistent_state_set("selected_tool", value.name)
        if self.parent_tool is None:
            if value == self.TOOL_NONE:
                self.active_tool = self.TOOL_NONE
            elif (
                value not in self.INVALID_TOOLS
                and (
                    self._active_tool in self.INVALID_TOOLS
                    or self._active_tool.toolchanger == self
                )
            ):
                self.active_tool = value

    @property
    def active_tool(self):
        return self._active_tool

    @active_tool.setter
    def active_tool(self, value: 'kmb_tool.KambiumTool'):
        if self._active_tool == value:
            return
        self._active_tool = value
        self.persistent_state_set("active_tool", value.name)
        if value not in self.INVALID_TOOLS and self._kambium is not None:
            self._activation_seq = self._kambium.next_activation_seq()

    def register_tool(self, tool: 'kmb_tool.KambiumTool'):
        """Register a tool with this toolchanger."""
        self.tools[tool.name] = tool

    def configure_inherited_params(self):
        super().configure_inherited_params()
        if self.restore_active_tool_on_boot is None:
            self.restore_active_tool_on_boot = self.is_primary_platform()
        self.safety.configure_inherited_params()
        self.state = self.StateType.CONFIGURED  # pylint: disable=attribute-defined-outside-init # pylint bug

    def initialize(self):
        """Initialize the tool lock."""
        # Sanity check. If the parent tool is not defined,
        # the init_order should be set to independent.
        if (self.init_order != self.InitOrderType.INDEPENDENT and
            self.parent_tool is None
            ):
            raise Exception(
                "Toolchanger %s has no parent tool " % self.name
                + "defined but init_order is set to AFTER_PARENT."
            )

        # If tool is anything but configured, log it.
        if self.state != self.StateType.CONFIGURED:
            self.log.debug("Initializing toolchanger %s from state %s." % (self.name, self.state))
        self.state = self.StateType.INITIALIZING

        # Order check. If dependent on parent.
        if (self.init_order == self.InitOrderType.AFTER_PARENT_INITIALIZATION or
            self.init_order == self.InitOrderType.AFTER_PARENT_SELECTED):
            # Initialize parent if not already.
            if self.parent_tool.toolchanger.state < self.StateType.INITIALIZED:
                self.parent_tool.toolchanger.initialize()
            # Select parent if not already and needed.
            if self.init_order == self.InitOrderType.AFTER_PARENT_SELECTED:
                self.parent_tool.select()

        # Restore the active tool from the persistent variables.
        selected_tool_name = str.lower(self.persistent_state.get(
            "selected_tool", self.TOOL_UNKNOWN.name
        ))

        # Set the active tool to the tool with the name from the persistent variables.
        # If not found in the tools that are loaded for this changer, set it to TOOL_UNKNOWN.
        if selected_tool_name == self.TOOL_NONE.name.lower():
            self.selected_tool = self.TOOL_NONE
        else:
            matched_tool = None
            for t_name, t_obj in self.tools.items():
                if t_name.lower() == selected_tool_name:
                    matched_tool = t_obj
                    break
            self.selected_tool = matched_tool if matched_tool is not None else self.TOOL_UNKNOWN

        if self.selected_tool not in self.INVALID_TOOLS:
            root_tc = self.get_root_toolchanger()
            if root_tc is not None:
                root_tc.active_tool = self.selected_tool
            if self.restore_active_tool_on_boot and self._kambium:
                self._kambium.active_tool = self.selected_tool
        elif self.selected_tool == self.TOOL_NONE and self.parent_tool is None:
            self.active_tool = self.TOOL_NONE
            if self.restore_active_tool_on_boot and self._kambium:
                self._kambium.active_tool = self.TOOL_NONE

        if (self.selected_tool == self.TOOL_UNKNOWN and
            selected_tool_name != self.TOOL_UNKNOWN.name
            ):
            self.log.always(
                "Initial tool %s not found for kmb_toolchanger %s. Using tool %s."
                % (selected_tool_name, self.name, self.selected_tool.name)
            )

        # Run the init gcode template if it is defined.
        if self._init_gcode != "":
            self.log.trace(f"Initalizing kmb_toolchanger {self.name}.")
            self.run_gcode_template("_init_gcode")
            if self.state == self.StateType.ERROR:
                raise self.config.error(
                    f"kmb_toolchanger {self.name}: init_gcode failed. "
                    "Check the logs for more information."
                )
            elif self.state in (self.StateType.INITIALIZING, self.StateType.CONFIGURED):
                if self._kambium.propagate_state:
                    self.state = self.StateType.READY
                else:
                    raise self.config.error(
                        ("kmb_toolchanger %s: init_gcode did not " % self.name)
                        + "change the state. Use for example "
                        + "'KMB_SET_STATE TOOLCHANGER={myself.name} STATE=READY' to "
                        + "change the state to READY."
                    )
        else:
            self.state = self.StateType.READY

        # Set the tool as engaged if a tool was restored.
        if self.selected_tool not in self.INVALID_TOOLS:
            self.selected_tool.state = self.StateType.ENGAGED

    def engage(self, disregard_engaged=False):
        '''Engage the lock on the tool so it can be removed.'''
        try:
            if self.state < self.StateType.INITIALIZING:
                raise Exception(
                    "Status is: %s. Can't engage %s." % (self.state, self.name)
                )

            if self._engage_gcode == "":
                self.state = self.StateType.ENGAGED
                return

            if not disregard_engaged and self.state >= self.StateType.ENGAGED:
                self.log.always(
                    "kmb_toolchanger %s is already engaged with tool %s."
                    % (self.name, self.selected_tool.name)
                    + " DISREGARD_ENGAGED is not set. No action taken."
                )
                return

            self.state = self.StateType.ENGAGING

            self.run_gcode_template("_engage_gcode")

            if self.state == self.StateType.ERROR:
                raise self.config.error(
                    "engage_gcode failed. Check the logs for more information."
                )
            elif self.state in (self.StateType.ENGAGING, self.StateType.INITIALIZING):
                if self._kambium.propagate_state:
                    self.state = self.StateType.ENGAGED
                else:
                    raise self.config.error(
                        ("engage_gcode did not change the state. Use for example "
                        + "'KMB_SET_STATE TOOLCHANGER={myself.name} STATE=ENGAGED' to "
                        + "change the state to ENGAGED. Or ERROR if it failed.")
                    )

            self.log.track_changer_engage(self)
            self.log.trace(f"kmb_toolchanger.engage(): Setting state to {self.state}.")
        except Exception as e:
            self.state = self.StateType.ERROR
            # self._kambium.state = self.StateType.ERROR
            raise self.printer.command_error(
                "Engage failed for kmb_toolchanger %s with error: %s" 
                % (self.name, e)) from e

    def disengage(self, disregard_disengaged=True):
        """Disengage the lock on the tool so it can be removed."""
        try:
            if self.state < self.StateType.INITIALIZING:
                raise Exception(
                    "Status is: %s. Can't disengage %s." % (self.state, self.name)
                )

            if self._disengage_gcode == "":
                self.state = self.StateType.READY
                return

            if not disregard_disengaged and self.state == self.StateType.READY:
                self.log.always(
                    "kmb_toolchanger %s is already disengaged with tool %s."
                    % (self.name, self.selected_tool.name)
                    + " DISREGARD_DISENGAGED is not set. No action taken."
                )
                return

            self.state = self.StateType.DISENGAGING

            self.run_gcode_template("_disengage_gcode")

            if self.state == self.StateType.ERROR:
                raise self.config.error(
                    "disengage_gcode failed. Check the logs for more information."
                )
            elif self.state in (self.StateType.DISENGAGING, self.StateType.INITIALIZING):
                if self._kambium.propagate_state:
                    self.state = self.StateType.READY
                else:
                    raise self.config.error(
                        ("disengage_gcode did not "
                        + "change the state. Use for example "
                        + "'KMB_SET_STATE TOOLCHANGER={myself.name} STATE=READY' to "
                        + "change the state to READY. Or ERROR if it failed.")
                    )

            self.log.track_changer_disengage(self)
            self.log.trace("kmb_toolchanger.engage(): Setting state to %s." % self.state)
        except Exception as e:
            self.state = self.StateType.ERROR
            # self._kambium.state = self.StateType.ERROR
            raise self.printer.command_error(
                "Disengage failed for kmb_toolchanger %s with error: %s" %
                (self.name, e))

    @KambiumBaseChangerClass.state.setter
    def state(self, value):
        super(KambiumBaseChangerClass, type(self)).state.fset(self, value)  # type: ignore

        if self._state == self.StateType.ERROR and self.log is not None:
            self.log.always("Kambium Toolchanger %s is now in error state." % self.name)

    @property
    def effective_offset(self) -> list[float]:
        """Bottom-up effective offset: (tc.offset + selected_tool.effective_offset)
        masked to this toolchanger's offset_axes. Returns masked tc.offset if no tool is selected."""
        local = self.offset if self.offset is not None else [0.0, 0.0, 0.0]
        if self.selected_tool in self.INVALID_TOOLS:
            raw = [float(local[i]) for i in range(3)]
        else:
            child = self.selected_tool.effective_offset
            raw = [float(local[i]) + float(child[i]) for i in range(3)]
        axes_upper = (self.offset_axes or "XYZ").upper()
        axis_names = ("X", "Y", "Z")
        return [
            round(raw[i], 6) if axis_names[i] in axes_upper else 0.0
            for i in range(3)
        ]

    def get_status(self, eventtime=None):   # pylint: disable=unused-argument
        selected_tool_name = self.selected_tool.name if getattr(self, "selected_tool", None) is not None else ""
        selected_tool_number = self.selected_tool.number if getattr(self, "selected_tool", None) is not None else None
        active_tool_name = self.active_tool.name if getattr(self, "active_tool", None) is not None else ""
        active_tool_number = self.active_tool.number if getattr(self, "active_tool", None) is not None else None
        root_tc = self.get_root_toolchanger()
        local_offset = list(self.offset) if self.offset is not None else [0.0, 0.0, 0.0]
        status = {
            "name": self.name,
            "selected_tool": selected_tool_name,
            "selected_tool_n": selected_tool_number,
            "active_tool": active_tool_name,
            "active_tool_n": active_tool_number,
            "root_toolchanger": root_tc.name if root_tc is not None else self.name,
            "restore_active_tool_on_boot": bool(self.restore_active_tool_on_boot),
            "offset": local_offset,
            "effective_offset": self.effective_offset,
            "offset_group": self.offset_group,
            "offset_axes": self.offset_axes,
            "state": self.state,
            "init_mode": self.init_mode,
            "safety_enabled": self.safety.enabled if getattr(self, "safety", None) is not None else False,
            "tool_present": self.safety.query_tool_present() if getattr(self, "safety", None) is not None else None,
            "tools": list(self.tools) if getattr(self, "tools", None) is not None else [],
            "params_available": str(self.params.keys()),
            **self.params,
        }
        return status

    @unique
    class InitModeType(str, KambiumConfigurableEnum):
        """Constants for the initialization mode of the toolchanger.
        Inherits from str so it can be JSON serializable."""
        MANUAL = "manual"
        ON_START = "on_start"
        ON_FIRST_USE = "on_first_use"

    @unique
    class InitOrderType(str, KambiumConfigurableEnum):
        """Constants for the initialization order of the toolchanger."""
        INDEPENDENT  = "independent"
        AFTER_PARENT_SELECTED = "after_parent_selected"
        AFTER_PARENT_INITIALIZATION = "after_parent_initialization"

def load_config_prefix(config):
    """Load the toolchanger object with the given config.
    This is called by Klipper to initialize the toolchanger object."""

    return KambiumToolchanger(config)
