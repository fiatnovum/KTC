# Kambium - Tool Changer for Klipper
# Extended Tool Safety module
#
# This file is part of the Kambium extension for the Klipper firmware.
#
# Copyright (C) 2024 Andrei Ignat <andrei@ignat.se>
# Copyright (C) 2026 Asher Edwards <asher@fiatnovum.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
#
from __future__ import annotations
import logging
import typing

if typing.TYPE_CHECKING:
    try:
        from klippy import configfile
        from klippy.extras import gcode_macro as klippy_gcode_macro
    except (ImportError, ValueError):
        from ...klipper.klippy import configfile
        from ...klipper.klippy.extras import gcode_macro as klippy_gcode_macro
    from . import kmb, kmb_log, kmb_tool, kmb_toolchanger, kmb_base


class KambiumSwitchSensor:
    """Encapsulates a physical microswitch / optical sensor pin using Klipper's buttons."""

    def __init__(
        self,
        printer,
        config: "configfile.ConfigWrapper",
        pin_name: str,
        callback=None,
    ):
        self.printer = printer
        self.config = config
        self.pin_name = pin_name.strip() if pin_name else ""
        self.callback = callback
        self.state: bool = False
        self.event_count: int = 0
        self.last_eventtime: float = 0.0

        if self.pin_name:
            self._setup_sensor()

    def _setup_sensor(self):
        try:
            ppins = self.printer.lookup_object("pins")
            clean_pin = self.pin_name.replace("^", "").replace("!", "").replace("~", "").strip()
            ppins.allow_multi_use_pin(clean_pin)
        except Exception:
            pass

        buttons = self.printer.load_object(self.config, "buttons")
        buttons.register_buttons([self.pin_name], self._handle_button_event)

    def _handle_button_event(self, eventtime, state):
        self.state = bool(state)
        self.event_count += 1
        self.last_eventtime = eventtime
        logging.debug(
            "KambiumSwitchSensor [%s] event #%d: state=%s",
            self.pin_name,
            self.event_count,
            self.state,
        )
        if self.callback:
            self.callback(eventtime, self.state)

    def query(self) -> bool:
        return self.state

    def is_triggered(self) -> bool:
        return self.state

    def format_diagnostics(self) -> str:
        return f"(pin: {self.pin_name}, state: {self.state}, events: {self.event_count})"

    def format_status(self) -> str:
        trig = "TRIGGERED" if self.is_triggered() else "OPEN"
        return f"{trig} {self.format_diagnostics()}"


class KambiumSafety:
    """Safety controller attached to a KambiumToolchanger."""

    def __init__(self, toolchanger: "kmb_toolchanger.KambiumToolchanger", config: "configfile.ConfigWrapper"):
        self.toolchanger = toolchanger
        self.printer = toolchanger.printer
        self.config = config

        self.enabled: bool = True
        self.carriage_sensor: typing.Optional[KambiumSwitchSensor] = None
        self._last_drop_eventtime: float = 0.0
        self._last_mount_eventtime: float = 0.0
        self._last_dismount_eventtime: float = 0.0
        self._mounted_by_machine: bool = False
        self._in_toolchange: bool = False
        self._reboot_timer = None
        self._pending_reboot_msg: typing.Optional[str] = None
        self._pending_reboot_template: typing.Optional[str] = None
        self._pending_reboot_tool: typing.Optional[typing.Any] = None
        self._drop_timer = None
        self._pending_drop_tool: typing.Optional[typing.Any] = None
        self._pending_drop_reason: typing.Optional[str] = None
        self._wait_drop_detected_at: typing.Optional[float] = None
        self._reboot_check_timer = None

        # Register carriage sensor during __init__ before MCU connects and builds config
        pin = getattr(self.toolchanger, "tool_present_pin", None) or self.config.get("tool_present_pin", None)
        if pin:
            self.carriage_sensor = KambiumSwitchSensor(
                self.printer,
                self.config,
                pin,
                callback=self.handle_sensor_change,
            )

    def _cancel_pending_drop(self):
        if self._drop_timer is not None:
            reactor = self.printer.get_reactor()
            reactor.update_timer(self._drop_timer, reactor.NEVER)
            self._drop_timer = None
            self._pending_drop_tool = None
            self._pending_drop_reason = None

    def begin_toolchange(self):
        self._in_toolchange = True
        self._cancel_pending_drop()
        if self._reboot_check_timer is not None:
            reactor = self.printer.get_reactor()
            reactor.update_timer(self._reboot_check_timer, reactor.NEVER)
            self._reboot_check_timer = None

    def end_toolchange(self):
        self._in_toolchange = False

    def set_mounted_by_machine(self, value: bool):
        self._mounted_by_machine = bool(value)

    def configure_inherited_params(self):
        """Called during configure_inherited_params phase after all objects are loaded."""
        if self.carriage_sensor is None:
            pin = getattr(self.toolchanger, "tool_present_pin", None) or self.config.get("tool_present_pin", None)
            if pin:
                self.carriage_sensor = KambiumSwitchSensor(
                    self.printer,
                    self.config,
                    pin,
                    callback=self.handle_sensor_change,
                )

    def _param_owner(
        self,
        tool: typing.Optional["kmb_tool.KambiumTool"] = None,
    ):
        """Returns the configured object whose inherited parameters apply (tool or toolchanger)."""
        if tool is not None and tool not in self.toolchanger.INVALID_TOOLS:
            return tool
        return self.toolchanger

    def _iter_tools(self) -> list["kmb_tool.KambiumTool"]:
        """Returns all tools belonging to this toolchanger."""
        if self.toolchanger.tools:
            return list(self.toolchanger.tools.values())
        kambium = getattr(self.toolchanger, "_kambium", None)
        if kambium is not None:
            return [
                t for t in kambium.all_tools.values()
                if t not in self.toolchanger.INVALID_TOOLS
                and getattr(t, "toolchanger", None) == self.toolchanger
            ]
        return []

    def is_in_transition(
        self,
        target_tool: typing.Optional["kmb_tool.KambiumTool"] = None,
    ) -> bool:
        """Returns True if the toolchanger, kambium, or any relevant tool is mid-transition."""
        st = self.toolchanger.StateType
        transition_states = (
            st.NOT_CONFIGURED,
            st.CONFIGURING,
            st.UNINITIALIZED,
            st.INITIALIZING,
            st.CHANGING,
            st.ENGAGING,
            st.DISENGAGING,
            st.SELECTING,
            st.DESELECTING,
        )
        active_states = (st.CHANGING, st.SELECTING, st.DESELECTING)

        if self.toolchanger.state in transition_states:
            return True

        if (
            target_tool is not None
            and target_tool not in self.toolchanger.INVALID_TOOLS
            and target_tool.state in transition_states
        ):
            return True

        return any(t.state in active_states for t in self._iter_tools())

    def reset_wait_drop_watch(self):
        """Resets debounce state used while monitoring for drops during a heater wait."""
        self._wait_drop_detected_at = None

    def should_watch_drop_during_wait(
        self,
        tool: typing.Optional["kmb_tool.KambiumTool"] = None,
    ) -> bool:
        """Returns True if a temperature wait should monitor for an unexpected tool drop."""
        return (
            self.enabled
            and self._in_toolchange
            and self.query_tool_present(tool) is True
        )

    def check_drop_during_wait(
        self,
        tool: typing.Optional["kmb_tool.KambiumTool"],
        curtime: float,
        heater_name: typing.Optional[str] = None,
    ) -> typing.Optional[float]:
        """Monitors for an unexpected tool drop while waiting for a heater.

        Returns a recommended shorter pause duration (seconds) while debouncing
        a detected absence, or None for normal polling. If the drop persists
        past event_delay, executes the tool drop handler and raises command_error.
        """
        if not self.enabled:
            self._wait_drop_detected_at = None
            return None

        is_present = self.query_tool_present(tool)
        if is_present is True:
            self._wait_drop_detected_at = None
            return None

        if is_present is False:
            drop_delay = float(self._param_owner(tool).event_delay)
            if self._wait_drop_detected_at is None:
                self._wait_drop_detected_at = curtime
            elapsed = curtime - self._wait_drop_detected_at
            if elapsed >= drop_delay:
                self._wait_drop_detected_at = None
                self._execute_tool_drop(curtime, tool, "while waiting for heater")
                tool_name = (
                    tool.name
                    if tool is not None and tool not in self.toolchanger.INVALID_TOOLS
                    else "unknown"
                )
                heater_detail = f" for heater {heater_name}" if heater_name else ""
                raise self.printer.command_error(
                    f"Kambium SAFETY: Aborting temperature wait{heater_detail} "
                    f"due to tool drop on '{tool_name}'."
                )
            remaining = drop_delay - elapsed
            return max(0.05, min(0.1, remaining))

        return None

    def _is_printer_moving(self, eventtime: float) -> bool:
        # Check idle_timeout (standard Klipper printing check as in filament_switch_sensor)
        try:
            idle_timeout = self.printer.lookup_object("idle_timeout", None)
            if idle_timeout is not None and idle_timeout.get_status(eventtime).get("state", "") == "Printing":
                return True
        except Exception:
            pass

        # Check print_stats (if printing from SD / virtual_sdcard)
        try:
            print_stats = self.printer.lookup_object("print_stats", None)
            if print_stats is not None and print_stats.get_status(eventtime).get("state", "") == "printing":
                return True
        except Exception:
            pass

        return False

    def _is_primary_platform(self) -> bool:
        """Returns True if this safety controller's toolchanger belongs to the primary platform."""
        return self.toolchanger.is_primary_platform()

    def _set_kambium_active_tool(self, tool):
        """Updates kmb.active_tool only when this toolchanger is on the primary platform.
        Always updates the root platform's own active_tool tracker and syncs offset transform."""
        root_tc = self.toolchanger.get_root_toolchanger()
        if root_tc is not None and tool is not None:
            root_tc.active_tool = tool
        if self._is_primary_platform() and self.toolchanger._kambium:
            self.toolchanger._kambium.active_tool = tool
        if self.toolchanger._kambium is not None:
            self.toolchanger._kambium.sync_tool_offset()

    def handle_sensor_change(
        self,
        eventtime: float,
        state: bool,
        tool: typing.Optional["kmb_tool.KambiumTool"] = None,
    ):
        """Real-time callback from switch pin change."""
        if not self.enabled or self._in_toolchange:
            return

        tc_state = self.toolchanger.state
        active_tool = self.toolchanger.selected_tool
        if (
            (active_tool in self.toolchanger.INVALID_TOOLS or active_tool is None)
            and self._is_primary_platform()
            and self.toolchanger._kambium
        ):
            active_tool = self.toolchanger._kambium.active_tool

        target_tool = tool if tool is not None else active_tool

        # Suppress automatic reactions during intentional tool transitions or unconfigured states
        if self.is_in_transition(target_tool):
            return

        # --- SENSOR STATE: UNTRIGGERED (False) -> Tool Detached / Dismounted / Dropped ---
        if not state:
            # Check if this detachment should be treated as an unexpected DROP:
            # 1. The machine had mounted the tool and it came detached, OR
            # 2. The printer was moving around and the tool was on the toolhead
            is_machine_mounted = getattr(self, "_mounted_by_machine", False)
            is_moving = self._is_printer_moving(eventtime)

            if is_machine_mounted or is_moving:
                # If event came from a specific tool, only process if it is the currently attached tool
                if tool is not None and active_tool is not None and tool != active_tool:
                    return

                tool_obj = active_tool if active_tool and active_tool not in self.toolchanger.INVALID_TOOLS else tool
                reason = "during motion" if is_moving else "while mounted by machine"

                delay = float(self._param_owner(tool_obj).event_delay)
                if delay > 0.0:
                    if self._drop_timer is None:
                        self._pending_drop_tool = tool_obj
                        self._pending_drop_reason = reason
                        reactor = self.printer.get_reactor()
                        self._drop_timer = reactor.register_timer(
                            self._handle_drop_timer,
                            reactor.monotonic() + delay,
                        )
                    return

                self._execute_tool_drop(eventtime, tool_obj, reason)

            else:
                # Manual dismount while idle / stationary
                self._cancel_pending_drop()
                if eventtime - self._last_dismount_eventtime < 1.0:
                    return
                self._last_dismount_eventtime = eventtime

                tool_obj = active_tool if active_tool and active_tool not in self.toolchanger.INVALID_TOOLS else tool
                tool_name = tool_obj.name if tool_obj and tool_obj not in self.toolchanger.INVALID_TOOLS else "unknown"

                self.toolchanger.selected_tool = self.toolchanger.TOOL_NONE
                self._set_kambium_active_tool(self.toolchanger.TOOL_NONE)

                if self.toolchanger.state not in (
                    self.toolchanger.StateType.ERROR,
                    self.toolchanger.StateType.CONFIGURED,
                ):
                    self.toolchanger.state = self.toolchanger.StateType.READY
                if tool_obj and tool_obj not in self.toolchanger.INVALID_TOOLS:
                    if tool_obj.state not in (
                        self.toolchanger.StateType.ERROR,
                        self.toolchanger.StateType.DROPPED,
                        self.toolchanger.StateType.CONFIGURED,
                    ):
                        tool_obj.state = self.toolchanger.StateType.READY

                self._mounted_by_machine = False

                if tc_state == self.toolchanger.StateType.ERROR:
                    msg = (
                        f"Kambium SAFETY: Tool '{tool_name}' manually dismounted from '{self.toolchanger.name}'. "
                        "Safety lock remains active: run KMB_SAFETY_UNLOCK to resume."
                    )
                else:
                    msg = f"Kambium SAFETY: Tool '{tool_name}' manually dismounted from '{self.toolchanger.name}'."
                if self.toolchanger.log:
                    self.toolchanger.log.info(msg)
                else:
                    self.printer.lookup_object("gcode").respond_info(msg)

                self._run_gcode_callback(
                    "_on_tool_dismount_gcode",
                    tool=tool_obj,
                )

        # --- SENSOR STATE: TRIGGERED (True) -> Tool Attached / Mounted / Reconnected ---
        else:
            if self._drop_timer is not None:
                self._cancel_pending_drop()
                if self.toolchanger.log:
                    self.toolchanger.log.debug(
                        f"Kambium SAFETY: Tool presence reasserted within debounce window ({self.toolchanger.name}); transient drop cancelled."
                    )
                if getattr(self, "_mounted_by_machine", False) or tc_state == self.toolchanger.StateType.ENGAGED:
                    return

            if getattr(self, "_mounted_by_machine", False) and tc_state == self.toolchanger.StateType.ENGAGED:
                return

            if eventtime - self._last_mount_eventtime < 1.0:
                return
            self._last_mount_eventtime = eventtime

            tool_obj = tool
            if (tool_obj is None or tool_obj in self.toolchanger.INVALID_TOOLS):
                if active_tool and active_tool not in self.toolchanger.INVALID_TOOLS:
                    tool_obj = active_tool
                else:
                    tool_obj = self.get_physically_attached_tool()

            tool_name = (
                tool_obj.name
                if tool_obj and tool_obj not in self.toolchanger.INVALID_TOOLS
                else "unknown"
            )

            # Manual attachment or reconnection
            self._mounted_by_machine = False

            if tc_state == self.toolchanger.StateType.ERROR:
                # Tool reconnected after error / tool drop
                if tool_obj and tool_obj not in self.toolchanger.INVALID_TOOLS:
                    self.toolchanger.selected_tool = tool_obj
                    self._set_kambium_active_tool(tool_obj)
                    tool_obj.state = self.toolchanger.StateType.ERROR

                msg = (
                    f"Kambium SAFETY: Tool '{tool_name}' sensor indicates tool re-connected on '{self.toolchanger.name}'. "
                    "Safety lock remains active: run KMB_SAFETY_UNLOCK to resume."
                )
                if self.toolchanger.log:
                    self.toolchanger.log.always(msg)
                else:
                    self.printer.lookup_object("gcode").respond_info(msg)

                self._run_gcode_callback(
                    "_on_tool_mount_gcode",
                    tool=tool_obj,
                )

            else:
                # Manual mount onto carriage
                if tool_obj and tool_obj not in self.toolchanger.INVALID_TOOLS:
                    self.toolchanger.selected_tool = tool_obj
                    self._set_kambium_active_tool(tool_obj)
                    tool_obj.state = self.toolchanger.StateType.ENGAGED
                    self.toolchanger.state = self.toolchanger.StateType.ENGAGED

                msg = f"Kambium SAFETY: Tool '{tool_name}' manually mounted on '{self.toolchanger.name}'."
                if self.toolchanger.log:
                    self.toolchanger.log.info(msg)
                else:
                    self.printer.lookup_object("gcode").respond_info(msg)

                self._run_gcode_callback(
                    "_on_tool_mount_gcode",
                    tool=tool_obj,
                )

    def get_physically_attached_tool(self) -> typing.Optional["kmb_tool.KambiumTool"]:
        """Scans all tools on this toolchanger to find which tool's present sensor is triggered."""
        for tool in self._iter_tools():
            sensor = getattr(tool, "tool_present_sensor", None)
            if sensor is not None and sensor.is_triggered():
                return tool
        return None

    def query_tool_present(self, tool: typing.Optional["kmb_tool.KambiumTool"] = None) -> typing.Optional[bool]:
        """Unified sensor resolution:
        1. Checks tool-specific sensor (if defined on tool).
        2. Checks toolchanger carriage sensor (if defined).
        3. If tool is unspecified/unknown, checks if ANY tool sensor on this toolchanger is triggered.
        4. If sensors exist on tools but none are triggered, returns False.
        5. Returns None if no sensor is configured anywhere.
        """
        # If a specific tool is provided and valid, check tool sensor and/or carriage sensor
        if tool is not None and tool not in self.toolchanger.INVALID_TOOLS:
            tool_sensor = getattr(tool, "tool_present_sensor", None)
            if tool_sensor is not None and self.carriage_sensor is not None:
                return tool_sensor.is_triggered() or self.carriage_sensor.is_triggered()
            if tool_sensor is not None:
                return tool_sensor.is_triggered()
            if self.carriage_sensor is not None:
                return self.carriage_sensor.is_triggered()
            return None

        # Tool is unspecified or in INVALID_TOOLS (e.g. reboot check or unlock)
        if self.carriage_sensor is not None and self.carriage_sensor.is_triggered():
            return True

        # Check all configured tool sensors on this toolchanger
        tool_sensors = [
            t.tool_present_sensor
            for t in self._iter_tools()
            if getattr(t, "tool_present_sensor", None) is not None
        ]
        if tool_sensors:
            return any(s.is_triggered() for s in tool_sensors)

        if self.carriage_sensor is not None:
            return self.carriage_sensor.is_triggered()

        return None

    def has_sensor(self, tool: typing.Optional["kmb_tool.KambiumTool"] = None) -> bool:
        """Returns True if any physical sensor is available for this toolchanger or tool."""
        if tool is not None and tool not in self.toolchanger.INVALID_TOOLS:
            return (
                getattr(tool, "tool_present_sensor", None) is not None
                or self.carriage_sensor is not None
            )
        return (
            self.carriage_sensor is not None
            or any(getattr(t, "tool_present_sensor", None) is not None for t in self._iter_tools())
        )

    def verify_tool_pickup(self, tool: "kmb_tool.KambiumTool"):
        """Called after tool_select_gcode to verify tool is physically mounted."""
        if not self.enabled or not getattr(self.toolchanger, "verify_tool_pickup", True):
            return

        if not self.has_sensor(tool):
            return

        # Ensure all queued movements from tool_select_gcode have physically completed
        toolhead = self.printer.lookup_object("toolhead", None)
        if toolhead is not None:
            toolhead.wait_moves()

        # Wait up to 1.5 seconds for sensor event to be received across MCU/CAN bus
        reactor = self.printer.get_reactor()
        end_time = reactor.monotonic() + 1.5
        is_present = self.query_tool_present(tool)
        while is_present is not True and reactor.monotonic() < end_time:
            reactor.pause(reactor.monotonic() + 0.05)
            is_present = self.query_tool_present(tool)

        if is_present is not True:
            sensor = getattr(tool, "tool_present_sensor", None) or self.carriage_sensor
            if sensor:
                diag = (
                    f" {sensor.format_diagnostics()}. "
                    "Invert pin logic with '!' in pin name if reversed (e.g. '!pin')"
                )
            else:
                diag = ""
            msg = (
                f"Kambium SAFETY ERROR: Pickup verification failed for tool '{tool.name}' "
                f"on toolchanger '{self.toolchanger.name}'. Switch indicates tool is not attached{diag}."
            )
            if self.toolchanger.log:
                self.toolchanger.log.always(msg)
            else:
                self.printer.lookup_object("gcode").respond_info(msg)
            self.toolchanger.state = self.toolchanger.StateType.ERROR
            tool.state = tool.StateType.ERROR
            self._run_gcode_callback(
                "_on_tool_change_error_gcode",
                tool=tool,
            )
            raise self.printer.command_error(msg)

    def verify_tool_dropoff(self, tool: "kmb_tool.KambiumTool"):
        """Called after tool_deselect_gcode to verify tool is physically detached."""
        if not self.enabled or not getattr(self.toolchanger, "verify_tool_dropoff", True):
            return

        if not self.has_sensor(tool) and getattr(tool, "dock_sensor", None) is None:
            return

        # Ensure all queued movements from tool_deselect_gcode have physically completed
        toolhead = self.printer.lookup_object("toolhead", None)
        if toolhead is not None:
            toolhead.wait_moves()

        # Wait up to 1.5 seconds for sensor events to settle
        reactor = self.printer.get_reactor()
        end_time = reactor.monotonic() + 1.5
        while reactor.monotonic() < end_time:
            is_present = self.query_tool_present(tool)
            dock_sensor = getattr(tool, "dock_sensor", None)
            dock_ok = dock_sensor.is_triggered() if dock_sensor is not None else None
            # Success when tool is no longer on carriage and dock sensor (if present) confirms parked
            if is_present is False and (dock_ok is True or dock_ok is None):
                return
            reactor.pause(reactor.monotonic() + 0.05)

        is_present = self.query_tool_present(tool)
        dock_sensor = getattr(tool, "dock_sensor", None)
        dock_ok = dock_sensor.is_triggered() if dock_sensor is not None else None

        if is_present is True or dock_ok is False:
            if is_present is True:
                sensor = getattr(tool, "tool_present_sensor", None) or self.carriage_sensor
                if sensor:
                    diag = (
                        f" (pin: {sensor.pin_name}, state: {sensor.state}, events: {sensor.event_count}). "
                        "Invert pin logic with '!' in pin name if reversed (e.g. '!pin')"
                    )
                else:
                    diag = ""
                detail = f"Switch indicates tool is still attached{diag}"
            else:
                dock_sensor = getattr(tool, "dock_sensor", None)
                diag = f" {dock_sensor.format_diagnostics()}" if dock_sensor else ""
                detail = f"Dock sensor indicates tool not seated in dock{diag}"
            msg = (
                f"Kambium SAFETY ERROR: Dropoff verification failed for tool '{tool.name}' "
                f"on toolchanger '{self.toolchanger.name}'. {detail}."
            )
            if self.toolchanger.log:
                self.toolchanger.log.always(msg)
            else:
                self.printer.lookup_object("gcode").respond_info(msg)
            self.toolchanger.state = self.toolchanger.StateType.ERROR
            tool.state = tool.StateType.ERROR
            self._run_gcode_callback(
                "_on_tool_change_error_gcode",
                tool=tool,
            )
            raise self.printer.command_error(msg)

    def _resolve_tool_from_state_or_sensor(self) -> typing.Tuple[typing.Optional["kmb_tool.KambiumTool"], typing.Optional[bool]]:
        """Resolves tool identity from toolchanger state, persistent state, or active physical sensor.
        Returns a tuple of (resolved_tool, is_present)."""
        tool = self.toolchanger.selected_tool
        if tool in self.toolchanger.INVALID_TOOLS or tool is None:
            persisted_name = str.lower(
                self.toolchanger.persistent_state.get(
                    "selected_tool", self.toolchanger.TOOL_UNKNOWN.name
                )
            )
            if persisted_name not in (
                self.toolchanger.TOOL_NONE.name.lower(),
                self.toolchanger.TOOL_UNKNOWN.name.lower(),
            ):
                matched = None
                for t_obj in self._iter_tools():
                    if t_obj.name.lower() == persisted_name:
                        matched = t_obj
                        break
                if matched:
                    tool = matched
                    self.toolchanger.selected_tool = tool
            elif persisted_name == self.toolchanger.TOOL_NONE.name.lower():
                self.toolchanger.selected_tool = self.toolchanger.TOOL_NONE

        if (
            (tool in self.toolchanger.INVALID_TOOLS or tool is None)
            and self._is_primary_platform()
            and self.toolchanger._kambium
        ):
            tool = self.toolchanger._kambium.active_tool

        is_present = self.query_tool_present(tool)

        if is_present is True and (tool in self.toolchanger.INVALID_TOOLS or tool is None):
            detected_tool = self.get_physically_attached_tool()
            if detected_tool:
                tool = detected_tool
                self.toolchanger.selected_tool = tool
        elif is_present is False:
            detected_tool = self.get_physically_attached_tool()
            if detected_tool is not None and detected_tool != tool:
                tool = detected_tool
                is_present = True
                self.toolchanger.selected_tool = tool

        return tool, is_present

    def schedule_reboot_check(self, delay: float = 0.1):
        """Schedules check_reboot_state via a reactor timer so klippy:ready never calls reactor.pause."""
        if not self.enabled or not getattr(self.toolchanger, "prevent_toolchange_on_reboot_attached", True):
            return
        reactor = self.printer.get_reactor()
        if self._reboot_check_timer is not None:
            reactor.update_timer(self._reboot_check_timer, reactor.NEVER)
        self._reboot_check_timer = reactor.register_timer(
            self._handle_reboot_check_timer,
            reactor.monotonic() + delay,
        )

    def _handle_reboot_check_timer(self, eventtime):
        self._reboot_check_timer = None
        if self._in_toolchange or self._mounted_by_machine or self.is_in_transition():
            return self.printer.get_reactor().NEVER
        self.check_reboot_state()
        return self.printer.get_reactor().NEVER

    def check_reboot_state(self):
        """Checks whether a tool is physically sensed or tracked as attached on reboot and enters ERROR state."""
        if not self.enabled or not getattr(self.toolchanger, "prevent_toolchange_on_reboot_attached", True):
            return

        tool, is_present = self._resolve_tool_from_state_or_sensor()

        # Determine if tool is attached:
        # 1. Physical sensor confirms tool is present (is_present is True)
        # 2. No physical sensor exists (is_present is None), fall back to persistent software state
        is_attached = False
        if is_present is True:
            is_attached = True
        elif is_present is None:
            if tool is not None and tool not in self.toolchanger.INVALID_TOOLS:
                is_attached = True

        param_owner = self._param_owner(tool)
        delay = float(param_owner.on_reboot_tool_attached_delay)

        if is_attached:
            tool_name = (
                tool.name
                if tool and tool not in self.toolchanger.INVALID_TOOLS
                else "unknown"
            )
            detection_source = "physically detected" if is_present is True else "software state indicates tool"
            msg = (
                f"Kambium SAFETY WARNING: Tool '{tool_name}' {detection_source} attached on reboot on '{self.toolchanger.name}'! "
                "Toolchanger locked in ERROR state to prevent unexpected tool changes. "
                "Run KMB_SAFETY_UNLOCK to proceed."
            )
            if self.toolchanger.log:
                self.toolchanger.log.always(msg)
            else:
                self.printer.lookup_object("gcode").respond_info(msg)

            self.toolchanger.state = self.toolchanger.StateType.ERROR
            if tool and tool not in self.toolchanger.INVALID_TOOLS:
                tool.state = tool.StateType.ERROR
                root_tc = self.toolchanger.get_root_toolchanger()
                if root_tc is not None:
                    root_tc.active_tool = tool
                if (
                    self.toolchanger.restore_active_tool_on_boot
                    and self._is_primary_platform()
                    and self.toolchanger._kambium
                ):
                    self.toolchanger._kambium.active_tool = tool
            if self.toolchanger._kambium is not None:
                self.toolchanger._kambium.sync_tool_offset()

            self._schedule_reboot_action(msg, "_on_reboot_tool_attached_gcode", tool, delay)
        elif is_present is False and tool not in self.toolchanger.INVALID_TOOLS and tool is not None:
            # Active tool was tracked in persistent state, but physically NOT attached on reboot!
            msg = (
                f"Kambium SAFETY WARNING: Software state indicates Tool '{tool.name}' was active, "
                f"but physical sensor indicates tool is NOT attached on '{self.toolchanger.name}'! "
                "Toolchanger locked in ERROR state. Re-attach tool and run KMB_SAFETY_UNLOCK to proceed."
            )
            if self.toolchanger.log:
                self.toolchanger.log.always(msg)
            else:
                self.printer.lookup_object("gcode").respond_info(msg)

            self.toolchanger.state = self.toolchanger.StateType.ERROR
            tool.state = tool.StateType.ERROR
            root_tc = self.toolchanger.get_root_toolchanger()
            if root_tc is not None:
                root_tc.active_tool = tool
            if (
                self.toolchanger.restore_active_tool_on_boot
                and self._is_primary_platform()
                and self.toolchanger._kambium
            ):
                self.toolchanger._kambium.active_tool = tool
            self._schedule_reboot_action(msg, "_on_tool_change_error_gcode", tool, delay)

    def _schedule_reboot_action(
        self,
        msg: str,
        template_attr: str,
        tool: typing.Optional["kmb_tool.KambiumTool"],
        delay: float,
    ):
        if delay <= 0:
            if self.toolchanger.log:
                self.toolchanger.log.always(msg)
            else:
                self.printer.lookup_object("gcode").respond_info(msg)
            self._run_gcode_callback(template_attr, tool=tool)
            return

        reactor = self.printer.get_reactor()
        if self._reboot_timer is not None:
            reactor.update_timer(self._reboot_timer, reactor.NEVER)
            self._reboot_timer = None

        self._pending_reboot_msg = msg
        self._pending_reboot_template = template_attr
        self._pending_reboot_tool = tool

        self._reboot_timer = reactor.register_timer(
            self._handle_reboot_attached_timer,
            reactor.monotonic() + delay,
        )

    def _handle_reboot_attached_timer(self, eventtime):
        self._reboot_timer = None
        if self.toolchanger.state == self.toolchanger.StateType.ERROR:
            if self._pending_reboot_msg:
                if self.toolchanger.log:
                    self.toolchanger.log.always(self._pending_reboot_msg)
                else:
                    self.printer.lookup_object("gcode").respond_info(self._pending_reboot_msg)
            if self._pending_reboot_template:
                self._run_gcode_callback(
                    self._pending_reboot_template,
                    tool=self._pending_reboot_tool,
                )
        self._pending_reboot_msg = None
        self._pending_reboot_template = None
        self._pending_reboot_tool = None
        return self.printer.get_reactor().NEVER

    def _handle_drop_timer(self, eventtime: float):
        self._drop_timer = None
        tool_obj = self._pending_drop_tool
        reason = self._pending_drop_reason
        self._pending_drop_tool = None
        self._pending_drop_reason = None

        if not self.enabled or self._in_toolchange:
            return self.printer.get_reactor().NEVER

        # Confirm if tool is genuinely absent; if physical sensor is now triggered, drop was transient
        if self.query_tool_present(tool_obj) is True:
            return self.printer.get_reactor().NEVER

        self._execute_tool_drop(eventtime, tool_obj, reason or "after debounce delay")
        return self.printer.get_reactor().NEVER

    def _execute_tool_drop(self, eventtime: float, tool_obj: typing.Any, reason: str):
        if eventtime - self._last_drop_eventtime < 1.0:
            return
        self._last_drop_eventtime = eventtime

        tool_name = (
            tool_obj.name
            if tool_obj and tool_obj not in self.toolchanger.INVALID_TOOLS
            else "unknown"
        )

        if tool_obj and tool_obj not in self.toolchanger.INVALID_TOOLS:
            tool_obj.state = self.toolchanger.StateType.DROPPED

        self.toolchanger.state = self.toolchanger.StateType.ERROR
        self._mounted_by_machine = False

        msg = (
            f"Kambium SAFETY ALERT: Tool drop detected on toolchanger '{self.toolchanger.name}' ({reason})! "
            f"Active tool '{tool_name}' detached unexpectedly."
        )
        if self.toolchanger.log:
            self.toolchanger.log.always(msg)
        else:
            self.printer.lookup_object("gcode").respond_info(msg)

        self._run_gcode_callback(
            "_on_tool_drop_gcode",
            tool=tool_obj,
        )

    def unlock(self):
        """Clears ERROR state and synchronizes tool state based on sensor query or prior state."""
        self._cancel_pending_drop()
        if self._reboot_check_timer is not None:
            reactor = self.printer.get_reactor()
            reactor.update_timer(self._reboot_check_timer, reactor.NEVER)
            self._reboot_check_timer = None
        if self._reboot_timer is not None:
            reactor = self.printer.get_reactor()
            reactor.update_timer(self._reboot_timer, reactor.NEVER)
            self._reboot_timer = None
            self._pending_reboot_msg = None
            self._pending_reboot_template = None
            self._pending_reboot_tool = None

        # Give reactor a brief moment to process any pending async button state events
        reactor = self.printer.get_reactor()
        reactor.pause(reactor.monotonic() + 0.05)

        tool, is_present = self._resolve_tool_from_state_or_sensor()

        # Determine if tool is attached:
        # True: physical sensor says attached
        # False: physical sensor says NOT attached
        # None: no physical sensor; fall back to software state (selected_tool)
        tool_attached = (is_present is True) or (
            is_present is None
            and self.toolchanger.selected_tool not in self.toolchanger.INVALID_TOOLS
        )

        if tool_attached:
            if self.toolchanger.selected_tool not in self.toolchanger.INVALID_TOOLS:
                self.toolchanger.selected_tool.state = self.toolchanger.StateType.ENGAGED
                self.toolchanger.state = self.toolchanger.StateType.ENGAGED
                self._set_kambium_active_tool(self.toolchanger.selected_tool)
                msg = (
                    f"Kambium SAFETY: Unlocked '{self.toolchanger.name}'. "
                    f"Tool '{self.toolchanger.selected_tool.name}' is attached (ENGAGED). "
                    "Normal deselect will run on subsequent toolchange."
                )
            else:
                self.toolchanger.state = self.toolchanger.StateType.ENGAGED
                msg = (
                    f"Kambium SAFETY: Unlocked '{self.toolchanger.name}'. "
                    "Tool attached but identity unknown. Use KMB_SET_ACTIVE_TOOL to specify tool if desired."
                )
        else:
            # Sensor confirms no tool attached, or no sensor is configured and software state was TOOL_NONE
            self.toolchanger.selected_tool = self.toolchanger.TOOL_NONE
            self.toolchanger.state = self.toolchanger.StateType.READY
            self._set_kambium_active_tool(self.toolchanger.TOOL_NONE)
            msg = (
                f"Kambium SAFETY: Unlocked '{self.toolchanger.name}'. "
                "Carriage empty (TOOL_NONE, READY). Ready for tool selection."
            )

        self._mounted_by_machine = False

        # Reset ERROR state on tools belonging to this toolchanger
        for t in self.toolchanger.tools.values():
            if tool_attached and t == self.toolchanger.selected_tool:
                t.state = self.toolchanger.StateType.ENGAGED
            elif t.state in (
                self.toolchanger.StateType.ERROR,
                self.toolchanger.StateType.DROPPED,
            ):
                t.state = self.toolchanger.StateType.READY

        if self.toolchanger.log:
            self.toolchanger.log.info(msg)
        else:
            self.printer.lookup_object("gcode").respond_info(msg)

    def format_status(self, tool: typing.Optional["kmb_tool.KambiumTool"] = None) -> str:
        """Formats a human-readable safety status report for KMB_DEBUG_SAFETY."""
        tc = self.toolchanger
        is_present = self.query_tool_present(tool)
        if self.carriage_sensor:
            carriage_status = self.carriage_sensor.format_status()
        else:
            carriage_status = "NOT_CONFIGURED"

        tool_reports = []
        for t in self._iter_tools():
            th_sensor = getattr(t, "tool_present_sensor", None)
            dk_sensor = getattr(t, "dock_sensor", None)
            if th_sensor:
                tool_reports.append(
                    f"// Toolhead Sensor ({t.name}): {th_sensor.format_status()}"
                )
            else:
                tool_reports.append(f"// Toolhead Sensor ({t.name}): NOT_CONFIGURED")

            if dk_sensor:
                tool_reports.append(
                    f"// Dock Sensor ({t.name}): {dk_sensor.format_status()}"
                )

        if not tool_reports:
            tool_reports.append("// Toolhead Sensor: NOT_CONFIGURED")
            tool_reports.append("// Dock Sensor: NOT_CONFIGURED")

        active_name = (
            tool.name if tool and tool not in tc.INVALID_TOOLS
            else tc.selected_tool.name if getattr(tc, "selected_tool", None) and tc.selected_tool not in tc.INVALID_TOOLS
            else "None"
        )

        event_delay = float(self._param_owner(tool).event_delay)

        msg_lines = [
            f"// --- Kambium SAFETY STATUS ({tc.name}) ---",
            f"// Safety Enabled: {self.enabled}",
            f"// Toolchanger State: {tc.state}",
            f"// Active / Selected Tool: {active_name}",
            f"// Tool Present: {is_present}",
            f"// Carriage Sensor: {carriage_status}",
            f"// Event Delay: {event_delay:.3f}s",
        ] + tool_reports
        return "\n".join(msg_lines)

    def _run_gcode_callback(self, template_attr: str, tool: typing.Optional["kmb_tool.KambiumTool"] = None):
        if not template_attr:
            return
        owner = self._param_owner(tool)
        if not owner.has_gcode_template(template_attr):
            return
        try:
            is_valid_tool = tool is not None and tool not in self.toolchanger.INVALID_TOOLS
            myself = tool if is_valid_tool else self.toolchanger
            owner.run_gcode_template(
                template_attr=template_attr,
                myself=myself,
                toolchanger=self.toolchanger,
            )
        except Exception as e:
            msg = f"Kambium SAFETY: Error running safety callback: {e}"
            if self.toolchanger.log:
                self.toolchanger.log.always(msg)
            else:
                self.printer.lookup_object("gcode").respond_info(msg)


def _resolve_target_toolchanger(kambium: "kmb.Kambium", gcmd):
    tc_name = gcmd.get("TOOLCHANGER", None)
    if tc_name:
        tc = kambium.get_toolchanger_by_name(tc_name)
        if not tc:
            raise gcmd.error(f"Toolchanger {tc_name} not found")
        return tc
    return kambium.default_toolchanger


def _resolve_target_toolchangers(kambium: "kmb.Kambium", gcmd):
    tc_name = gcmd.get("TOOLCHANGER", None)
    if tc_name:
        tc = kambium.get_toolchanger_by_name(tc_name)
        if not tc:
            raise gcmd.error(f"Toolchanger {tc_name} not found")
        return [tc]
    return list(kambium.all_toolchangers.values())


def register_commands(kambium: "kmb.Kambium"):
    """Register KMB_SAFETY_* G-code commands on the printer's gcode dispatcher."""
    gcode = kambium.gcode
    printer = kambium.printer

    cmd_unlock_help = (
        "[TOOLCHANGER=<name>]\n"
        + "Unlock safety lockout, evaluate sensors or prior state, and synchronize tool status."
    )

    def cmd_KMB_SAFETY_UNLOCK(gcmd):
        try:
            tc = _resolve_target_toolchanger(kambium, gcmd)
            if not tc or not getattr(tc, "safety", None):
                raise gcmd.error("No valid toolchanger or safety module found.")
            tc.safety.unlock()
        except Exception as e:
            raise printer.command_error(
                f"Error unlocking safety with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    cmd_enable_help = (
        "[TOOLCHANGER=<name>]\n"
        + "Enable extended tool safety monitoring."
    )

    def cmd_KMB_SAFETY_ENABLE(gcmd):
        try:
            for tc in _resolve_target_toolchangers(kambium, gcmd):
                if getattr(tc, "safety", None):
                    tc.safety.enabled = True
                    gcmd.respond_info(f"Kambium SAFETY: Monitoring enabled for toolchanger '{tc.name}'.")
        except Exception as e:
            raise printer.command_error(
                f"Error enabling safety with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    cmd_disable_help = (
        "[TOOLCHANGER=<name>]\n"
        + "Disable extended tool safety monitoring."
    )

    def cmd_KMB_SAFETY_DISABLE(gcmd):
        try:
            for tc in _resolve_target_toolchangers(kambium, gcmd):
                if getattr(tc, "safety", None):
                    tc.safety.enabled = False
                    gcmd.respond_info(f"Kambium SAFETY: Monitoring disabled for toolchanger '{tc.name}'.")
        except Exception as e:
            raise printer.command_error(
                f"Error disabling safety with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    cmd_debug_safety_help = (
        "[TOOLCHANGER=<name>] [TOOL=<name> | T=<index>]\n"
        + "Query extended tool safety status and switch trigger states."
    )

    def cmd_KMB_DEBUG_SAFETY(gcmd):
        try:
            tc = _resolve_target_toolchanger(kambium, gcmd)
            tool = kambium.get_tool_from_gcmd(gcmd, allow_invalid_active_tool=True, explicit=True)
            if tool is None and tc:
                if tc.selected_tool not in tc.INVALID_TOOLS and tc.selected_tool is not None:
                    tool = tc.selected_tool
                elif (
                    tc.is_primary_platform()
                    and kambium.active_tool not in kambium.INVALID_TOOLS
                    and kambium.active_tool is not None
                ):
                    tool = kambium.active_tool

            if not tc or not getattr(tc, "safety", None):
                raise gcmd.error("No valid toolchanger or safety module found.")

            gcmd.respond_info(tc.safety.format_status(tool=tool))
        except Exception as e:
            raise printer.command_error(
                f"Error querying safety with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    handlers = [
        ("KMB_SAFETY_UNLOCK", cmd_KMB_SAFETY_UNLOCK, cmd_unlock_help),
        ("KMB_SAFETY_ENABLE", cmd_KMB_SAFETY_ENABLE, cmd_enable_help),
        ("KMB_SAFETY_DISABLE", cmd_KMB_SAFETY_DISABLE, cmd_disable_help),
        ("KMB_DEBUG_SAFETY", cmd_KMB_DEBUG_SAFETY, cmd_debug_safety_help),
    ]
    for cmd, func, desc in handlers:
        gcode.register_command(cmd, func, desc=desc)
