# Kambium - Tool Changer for Klipper
# Tool module, for each tool.
#
# Copyright (C) 2024 Andrei Ignat <andrei@ignat.se>
# Copyright (C) 2026 Asher Edwards <asher@fiatnovum.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import typing, operator

# Ensure sibling kmb_*.py modules resolve when loaded from klippy/plugins/
if __package__:
    import os as _os, sys as _sys
    _pkg = _sys.modules.get(__package__)
    _dir = _os.path.dirname(_os.path.realpath(__file__))
    if _pkg is not None and hasattr(_pkg, "__path__") and _dir not in _pkg.__path__:
        _pkg.__path__.append(_dir)

from .kmb_base import (     # pylint: disable=relative-beyond-top-level
    KambiumBaseToolClass,
    KambiumConstantsClass,
    KambiumBaseChangerClass,
)
from .kmb_heater import HeaterStateType, KambiumHeaterSettings, KambiumToolExtruder   # pylint: disable=relative-beyond-top-level
from .kmb_safety import KambiumSwitchSensor   # pylint: disable=relative-beyond-top-level

# Only import these modules in Dev environment. Consult Dev_doc.md for more info.
if typing.TYPE_CHECKING:
    try:
        from klippy import configfile
        from klippy.extras import gcode_macro as klippy_gcode_macro
    except (ImportError, ValueError):
        from ...klipper.klippy import configfile
        from ...klipper.klippy.extras import gcode_macro as klippy_gcode_macro
    from . import kmb_toolchanger

class KambiumTool(KambiumBaseToolClass, KambiumConstantsClass):
    """Class for a single tool in the toolchanger"""

    def __init__(self, config: "configfile.ConfigWrapper"):
        super().__init__(config)
        self.extruder = KambiumToolExtruder(self)
        ##### Name #####
        self.name = config.get_name().split(" ", 1)[1]
        if self.name == self.TOOL_NONE.name or self.name == self.TOOL_UNKNOWN.name:
            raise config.error(
                "Name of section '%s' is not well formated. Name is reserved for internal use."
                % (config.get_name())
            )

        ##### Tool Number #####
        # Will be added to the kmb.tools_by_number dict in kambium._config_tools()
        self.number = config.getint("tool_number", None)  # type: ignore

        ##### Toolchanger #####
        # If none, then the default toolchanger will be set in kambium._config_default_toolchanger()
        toolchanger_name = config.get("toolchanger", None)  # type: ignore # None is default.
        if toolchanger_name is not None:
            self.toolchanger = typing.cast(  # type: ignore
                "kmb_toolchanger.KambiumToolchanger",
                self.printer.load_object(config, "kmb_toolchanger " + toolchanger_name),
            )

        ##### Probe Offset Sync #####
        # Opt-in binding: when True, this tool's chain offset is supplied to Klipper's [probe].
        self.sync_probe_offsets: bool = bool(
            config.getboolean("sync_probe_offsets", False)
        )
        # Optional constant trigger offset (e.g. retracted-to-trigger distance for deployable probes).
        # Accepts a single float (Z) or 3 comma-separated floats (X, Y, Z) in Kambium's frame.
        raw_trigger_offset = config.get("probe_trigger_offset", None)
        if raw_trigger_offset is None or str(raw_trigger_offset).strip() == "":
            self.probe_trigger_offset: list[float] = [0.0, 0.0, 0.0]
        else:
            try:
                parts = [
                    float(x)
                    for x in str(raw_trigger_offset).replace(" ", "").split(",")
                    if x != ""
                ]
                if len(parts) == 1:
                    self.probe_trigger_offset = [0.0, 0.0, parts[0]]
                elif len(parts) == 3:
                    self.probe_trigger_offset = parts
                else:
                    raise ValueError(
                        "probe_trigger_offset must be a single float (Z) or 3 comma-separated floats (X, Y, Z)."
                    )
            except Exception as e:
                raise config.error(
                    f"Invalid probe_trigger_offset for {config.get_name()}: {e}"
                ) from e

        # Extended tool safety sensors (per-toolhead)
        # Must register with buttons during __init__ before MCU connects and builds config
        if self.tool_present_pin:
            self.tool_present_sensor = KambiumSwitchSensor(
                self.printer,
                config,
                self.tool_present_pin,
                callback=self._handle_tool_present_change,
            )
        if self.dock_pin:
            self.dock_sensor = KambiumSwitchSensor(
                self.printer,
                config,
                self.dock_pin,
            )

    def _handle_tool_present_change(self, eventtime, state):
        tc = getattr(self, "toolchanger", None)
        tc_safety = getattr(tc, "safety", None) if tc else None
        if tc_safety:
            tc_safety.handle_sensor_change(eventtime, state, tool=self)

    @property
    def toolchanger(self) -> "kmb_toolchanger.KambiumToolchanger":
        return self._toolchanger

    @toolchanger.setter
    def toolchanger(self, value):
        if value is not None and not isinstance(value, KambiumBaseChangerClass):
            raise ValueError("Toolchanger must be a KambiumToolchanger object.")
        self._toolchanger = value  # type: ignore

    @KambiumBaseToolClass.state.setter
    def state(self, value):
        super(KambiumTool, type(self)).state.fset(self, value) # type: ignore

    def configure_inherited_params(self):
        # If this is TOOL_NONE or TOOL_UNKNOWN.
        if self.config is None:
            return

        super().configure_inherited_params()

        self.extruder.active_to_standby_delay = self._heater_active_to_standby_delay_in_config
        self.extruder.standby_to_powerdown_delay = self._heater_standby_to_powerdown_delay_in_config
        # Settings for any heaters.
        if self._heaters_config is not None:
            heaters = self._heaters_config.replace(" ", "").split(",")
            for heater_string in heaters:
                if heater_string == "":
                    continue
                heater_settings = KambiumHeaterSettings.from_string(heater_string)
                self.extruder.heaters.append(heater_settings)
                # Initialize the heater if first time used.
                self._kambium.register_heater(self.config, heater_settings.name)

        # Extended tool safety sensors fallback
        if self.tool_present_pin and self.tool_present_sensor is None:
            self.tool_present_sensor = KambiumSwitchSensor(
                self.printer,
                self.config,
                self.tool_present_pin,
                callback=self._handle_tool_present_change,
            )
        if self.dock_pin and self.dock_sensor is None:
            self.dock_sensor = KambiumSwitchSensor(
                self.printer,
                self.config,
                self.dock_pin,
            )

        self.state = self.StateType.CONFIGURED

    def cmd_SelectTool(self, gcmd): # pylint: disable=invalid-name, unused-argument
        self.log.trace("Kambium Tool " + str(self.number) + " Selected.")
        self.run_with_profile(self.select, final_selected=True)

    def select(self, final_selected=False):
        try:
            self.log.info("Kambium Tool %s Selecting." % self.name)
            root_tc = self.get_root_toolchanger()
            is_primary = self.toolchanger.is_primary_platform() if self.toolchanger else True
            if is_primary:
                at = self._kambium.active_tool
            else:
                at = root_tc.active_tool if root_tc is not None else self.TOOL_UNKNOWN

            # Check if homed
            self._kambium.confirm_ready_for_toolchange(self)

            # None of this is needed if this is not the final tool.
            if final_selected:
                # If already selected as final tool then do nothing.
                if self == at:
                    return

                if at == self.TOOL_UNKNOWN:
                    msg = ("Unknown tool already mounted."
                        + "Can't automatically deselect unknown tool"
                        + " before selecting new tool.")
                    self.log.always(msg)
                    raise self.printer.command_error(msg)

                # If the new tool to be selected has any heaters prepare warmup before
                # actual tool change so all moves will be done while heating up.
                if len(self.extruder.heaters) > 0:
                    self.set_heaters(heater_state=HeaterStateType.ACTIVE)

                # Put all other active heaters in standby only on the primary platform
                # or when selecting a tool that has heaters.
                if is_primary or len(self.extruder.heaters) > 0:
                    for heater in ( heater for heater in self._kambium.all_heaters.values()
                                    if heater.state == HeaterStateType.ACTIVE
                                    and heater.name not in self.extruder.heater_names()):
                        heater.state = HeaterStateType.STANDBY

                # If another tool is selected on the same root platform, deselect it first.
                # Tools on other root platforms are left untouched.
                if at not in self.INVALID_TOOLS and at.get_root_toolchanger() == root_tc:
                    # If the new tool is on the same toolchanger as the current tool.
                    if self.toolchanger == at.toolchanger:
                        at.deselect()
                    # If on different toolchanger within the same root platform:
                    else:
                        # First deselect all tools recursively.
                        # Only if force_deselect_when_parent_deselects is True for the tool.
                        tools = self._get_list_from_tool_traversal_conditional(
                            at, "force_deselect_when_parent_deselects", True)
                        for t in tools:
                            t.deselect()
                            # Check if the tool to be deselected is on the same toolchanger.
                            # Then don't deselect beyond that tool.
                            if t.toolchanger == self.toolchanger:
                                break
                        # Then select the new tools recursively in reverse order
                        # by getting the list of tools not already selected.
                        tools = self._get_list_from_tool_traversal_conditional(
                            self, "state", self.StateType.SELECTED, operator.ne)
                        for t in reversed(tools):
                            t.select()

            # If already selected then do nothing.
            if self.state == self.StateType.SELECTED or self.state == self.StateType.ACTIVE:
                return

            # Now we asume tool has been dropped if needed be.
            # Log the time it takes for tool mount.
            self.log.track_tool_selecting_start(self)

            # Run the gcode for pickup inside a scoped offset frame so errors restore cleanly.
            if self.toolchanger and getattr(self.toolchanger, "safety", None):
                self.toolchanger.safety.begin_toolchange()
            explicit_offset_applied = False
            try:
                self.state = self.StateType.SELECTING
                if self._kambium.propagate_state and self.toolchanger:
                    self.toolchanger.state = self.toolchanger.StateType.CHANGING
                if self._kambium.offset_transform.installed and self.apply_tool_offset:
                    pending = (self.toolchanger, self) if self.toolchanger else None
                    with self._kambium.offset_transform.scoped_frame(pending_selection=pending) as frame:
                        self.run_gcode_template("_tool_select_gcode")
                        explicit_offset_applied = bool(frame.get("explicit_apply", False))
                        if explicit_offset_applied:
                            final_offset = self._kambium.offset_transform.active_offset
                            frame["offset"] = final_offset
                else:
                    self.run_gcode_template("_tool_select_gcode")
                # Check that the gcode has changed the state.
            except Exception as e:
                raise self.printer.command_error("Failed to run tool_select_gcode: " + str(e)) from e
            if self.state == self.StateType.ERROR:
                raise self.config.error(
                    ("tool_select_gcode changed the state to ERROR while running.")
                )
            elif self.state == self.StateType.SELECTING:
                if self._kambium.propagate_state:
                    self.state = self.StateType.SELECTED
                else:
                    raise self.config.error(
                        ("tool_select_gcode has not changed the state while running "
                        + "code in tool_select_gcode. Use for example "
                        + "'KMB_SET_STATE TOOL={myself.name} STATE=SELECTED' to "
                        + "indicate it is selected successfully. Or ERROR if it failed.")
                    )

            # Extended Tool Safety: Verify tool pickup
            if self.toolchanger and getattr(self.toolchanger, "safety", None):
                self.toolchanger.safety.verify_tool_pickup(self)
                self.toolchanger.safety.set_mounted_by_machine(True)

            if self.state == self.StateType.SELECTED and self._kambium.propagate_state:
                if self.toolchanger:
                    self.toolchanger.selected_tool = self
                    self.toolchanger.state = self.toolchanger.StateType.ENGAGED

            if final_selected and self.state == self.StateType.SELECTED:
                # Restore fan if has a fan.
                self._kambium.tool_fan_speed_set(self, self._kambium.saved_fan_speed)

                if root_tc is not None:
                    root_tc.active_tool = self
                if is_primary:
                    self._kambium.active_tool = self
                self.log.track_tool_selected_start(self)
                self.state = self.StateType.ACTIVE

            # Apply default offset frame if the macro did not explicitly override it.
            if (
                self._kambium.offset_transform.installed
                and self.apply_tool_offset
                and not explicit_offset_applied
            ):
                self._kambium.sync_tool_offset()

        except Exception as e:
            self.log.always("Kambium Tool %s failed to select: %s" % (self.name, str(e)))
            self.state = self.StateType.ERROR
            if self._kambium.propagate_state and self.toolchanger:
                self.toolchanger.state = self.toolchanger.StateType.ERROR
            raise e from e
        finally:
            self.log.track_tool_selecting_end(self)
            if self.toolchanger and getattr(self.toolchanger, "safety", None):
                self.toolchanger.safety.end_toolchange()

    def deselect(self):    # pylint: disable=arguments-differ
        self.state = self.StateType.DESELECTING
        if self._kambium.propagate_state and self.toolchanger:
            self.toolchanger.state = self.toolchanger.StateType.CHANGING
        if self.toolchanger and getattr(self.toolchanger, "safety", None):
            self.toolchanger.safety.begin_toolchange()
            self.toolchanger.safety.set_mounted_by_machine(False)
        try:
            # Check if homed
            self._kambium.confirm_ready_for_toolchange(self)

            self.log.track_tool_selected_end(self)
            self.log.track_tool_deselecting_start(self)

            self.extruder.state = HeaterStateType.STANDBY

            # Turn off fan if has a fan.
            self._kambium.tool_fan_speed_set(self, 0)

            # Check if toolchanger is not topmost and
            # parent tool must be selected on deselect and
            # parent tool is not selected.
            if (
                self.toolchanger.parent_tool is not None and
                self.parent_must_be_selected_on_deselect and
                self.toolchanger.parent_tool.state != self.StateType.SELECTED
                ):
                tools_to_select = self._get_list_from_tool_traversal_conditional(
                    self, "parent_must_be_selected_on_deselect", True)
                for t in reversed(tools_to_select):
                    t.select()

            explicit_offset_applied = False
            try:
                if self._kambium.offset_transform.installed and self.apply_tool_offset:
                    pending = (self.toolchanger, self.TOOL_NONE) if self.toolchanger else None
                    with self._kambium.offset_transform.scoped_frame(pending_selection=pending) as frame:
                        self.run_gcode_template("_tool_deselect_gcode")
                        explicit_offset_applied = bool(frame.get("explicit_apply", False))
                        if explicit_offset_applied:
                            frame["offset"] = self._kambium.offset_transform.active_offset
                else:
                    self.run_gcode_template("_tool_deselect_gcode")
            except Exception as e:
                raise self.printer.command_error("Failed to run tool_deselect_gcode: " + str(e)) from e
            # Check that the gcode did not set ERROR; auto-complete when propagate_state is True.
            if self.state == self.StateType.ERROR:
                raise self.config.error(
                    ("tool_deselect_gcode has changed the state to ERROR while running.")
                )
            elif self.state == self.StateType.DESELECTING:
                if self._kambium.propagate_state:
                    self.state = self.StateType.READY
                else:
                    raise self.config.error(
                        ("tool_deselect_gcode has not changed the state while running "
                        + "code in tool_deselect_gcode. Use for example "
                        + "'KMB_SET_STATE TOOL={myself.name} STATE=READY' to "
                        + "indicate it is deselected successfully. Or ERROR if it failed.")
                    )

            root_tc = self.get_root_toolchanger()
            is_primary = self.toolchanger.is_primary_platform() if self.toolchanger else True
            if is_primary:
                self._kambium.active_tool = self.TOOL_NONE  # Dropoff successfull
            if root_tc is not None and root_tc.active_tool == self:
                root_tc.active_tool = self.TOOL_NONE
            if self.toolchanger:
                self.toolchanger.selected_tool = self.toolchanger.TOOL_NONE
            self.log.track_tool_deselecting_end(
                self
            )  # Log the time it takes for tool change.

            # Extended Tool Safety: Verify tool dropoff
            if self.toolchanger and getattr(self.toolchanger, "safety", None):
                self.toolchanger.safety.verify_tool_dropoff(self)

            if self._kambium.propagate_state and self.toolchanger:
                self.toolchanger.state = self.toolchanger.StateType.READY

            if (
                self._kambium.offset_transform.installed
                and self.apply_tool_offset
                and not explicit_offset_applied
            ):
                self._kambium.sync_tool_offset()
        except Exception as e:
            self.log.always("Kambium Tool %s failed to deselect: %s" % (self.name, str(e)))
            self.state = self.StateType.ERROR
            if self._kambium.propagate_state and self.toolchanger:
                self.toolchanger.state = self.toolchanger.StateType.ERROR
            raise e from e
        finally:
            if self.toolchanger and getattr(self.toolchanger, "safety", None):
                self.toolchanger.safety.end_toolchange()

    def _get_list_from_tool_traversal_conditional(
        self, start_tool: KambiumBaseToolClass, param: str,
        value, condition = operator.eq) -> typing.List[KambiumTool]:
        return_list = []

        if start_tool in (
            self.TOOL_NONE,
            self.TOOL_UNKNOWN,
            self._kambium,
            None
        ):
            return return_list

        if condition(getattr(start_tool, param), value):
            return_list.append(start_tool)

        upper_tool = start_tool.toolchanger.parent_tool

        if upper_tool is not None:
            return_list += self._get_list_from_tool_traversal_conditional(
                upper_tool, param, value, condition)

        return return_list

    def set_heaters(self, **kwargs) -> None:
        if len(self.extruder.heaters) < 1:
            self.log.debug(
                "set_heater: Kambium Tool %s has no heaters! Nothing to do." % self.name
            )
            return None

        self.log.trace(f"set_heater: Kambium Tool {self.name} heater is at begining " +
                       f"{self.extruder.state}. {self.extruder.active_temp}*C, " +
                       f"{self.extruder.standby_temp}*C")

        changing_timer = False
        ex = self.extruder

        if self in self.INVALID_TOOLS:
            self.log.always("Kambium Tool %s is not a valid tool to set heaters for." % self.name)
            return

        for i in kwargs:    # pylint: disable=consider-using-dict-items
            if i == "heater_active_temp":
                ex.active_temp = kwargs[i]
            elif i == "heater_standby_temp":
                ex.standby_temp = kwargs[i]
            elif i == "heater_active_to_standby_delay":
                ex.active_to_standby_delay = kwargs[i]
                changing_timer = True
            elif i == "heater_standby_to_powerdown_delay":
                ex.standby_to_powerdown_delay = kwargs[i]
                changing_timer = True
        if "heater_state" in kwargs:
            chng_state = HeaterStateType.parse_heater_state(kwargs["heater_state"])
            ex.state = chng_state

        # If already in standby and timers are counting down,
        # i.e. have not triggered since set in standby,
        # then reset the ones counting down.
        if ex.state == HeaterStateType.STANDBY and changing_timer:
            self.log.trace("ex.state == HeaterStateType.STANDBY and changing_timer.")
            for hs in ex.heaters:
                ht = self._kambium.all_heaters[hs.name]
                if ht.timer_heater_standby_to_powerdown_delay.counting_down:
                    ht.timer_heater_standby_to_powerdown_delay.set_timer(
                        ex.standby_to_powerdown_delay)
                if ht.timer_heater_active_to_standby_delay.counting_down:
                    ht.timer_heater_active_to_standby_delay.set_timer(
                        ex.active_to_standby_delay)

    @property
    def effective_offset(self) -> list[float]:
        """Bottom-up effective offset: this tool's local offset plus its child toolchanger's
        effective offset (if any). Blind to parent masks, groups, and roots."""
        local = self.offset if self.offset is not None else [0.0, 0.0, 0.0]
        total = [float(local[i]) for i in range(3)]
        if self._kambium is not None:
            child_tc = self._kambium._tools_having_tc.get(self)
            if child_tc is not None:
                child_eff = child_tc.effective_offset
                for i in range(3):
                    total[i] += float(child_eff[i])
        return [round(v, 6) for v in total]

    def get_status(self, eventtime=None):  # pylint: disable=unused-argument
        local_offset = list(self.offset) if self.offset is not None else [0.0, 0.0, 0.0]
        toolchanger_name = self.toolchanger.name if getattr(self, "toolchanger", None) is not None else ""
        status = {
            "name": self.name,
            "number": self.number,
            "state": self.state,
            "toolchanger": toolchanger_name,
            "tool_chain": [t.name for t in self.get_tool_chain()],
            "fans": self.fans,
            "offset": local_offset,
            "effective_offset": self.effective_offset,
            "sync_probe_offsets": bool(self.sync_probe_offsets),
            "probe_trigger_offset": list(self.probe_trigger_offset),
            "heater_names": [heater.name for heater in self.extruder.heaters],
            "heater_state": self.extruder.state,
            "heater_active_temp": self.extruder.active_temp,
            "heater_standby_temp": self.extruder.standby_temp,
            "heater_active_to_standby_delay": self.extruder.active_to_standby_delay,
            "standby_to_powerdown_delay": self.extruder.standby_to_powerdown_delay,
            "tool_present": self.tool_present_sensor.is_triggered() if self.tool_present_sensor is not None else None,
            "docked": self.dock_sensor.is_triggered() if self.dock_sensor is not None else None,
            "params_available": str(self.params.keys()),
            **self.params,
        }
        return status

    ###########################################
    # Dataclassess for KambiumTool
    ###########################################
def load_config_prefix(config):
    return KambiumTool(config)
