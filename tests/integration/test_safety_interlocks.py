# Integration tests for toolchanger safety interlocks and failure recovery
#
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase
from klippy.extras.kmb_safety import KambiumSwitchSensor


class TestSafetyInterlocks(KambiumTestCase):
    """End-to-end integration test of safety switches, fault detection, and recovery."""

    def setUp(self) -> None:
        super().setUp()
        self.kambium = self.harness.load_kambium_stack(num_tools=2, has_heaters=False)
        self.harness.connect_and_ready()
        self.tc = self.kambium.default_toolchanger
        self.tool0 = self.kambium.all_tools_by_number[0]
        self.tool1 = self.kambium.all_tools_by_number[1]

        # Reset tools to unmounted state
        self.kambium.active_tool = self.kambium.TOOL_NONE
        self.tc.selected_tool = self.kambium.TOOL_NONE

        # Configure physical carriage sensor on toolchanger
        cfg = self.harness.get_config_wrapper("kmb_toolchanger toolchanger")
        self.carriage_sensor = KambiumSwitchSensor(
            self.harness.printer,
            cfg,
            "gpio_carriage",
            callback=self.tc.safety._handle_sensor_change,
        )
        self.tc.safety.carriage_sensor = self.carriage_sensor

    def test_pickup_sensor_interlock(self) -> None:
        """Verify toolchange fails if sensor does not confirm tool pickup."""
        # Sensor remains un-triggered (drop or missing tool)
        self.carriage_sensor._handle_button_event(self.harness.printer.reactor.monotonic(), 0)

        # Attempt to select Tool 0 -> Should abort with safety error
        with self.assertRaises(Exception) as ctx:
            self.tool0.select(final_selected=True)
        self.assertIn("Pickup verification failed", str(ctx.exception))

        # Toolchanger enters ERROR state
        self.assertEqual(self.tc.state, self.tc.StateType.ERROR)

        # Recovery via safety unlock
        self.harness.run_gcode("KMB_SAFETY_UNLOCK")
        self.assertEqual(self.tc.state, self.tc.StateType.READY)

    def test_successful_toolchange_with_sensor(self) -> None:
        """Verify normal toolchange when physical sensors properly report state transitions."""
        # 1. Start unmounted -> sensor reports 0
        self.carriage_sensor._handle_button_event(self.harness.printer.reactor.monotonic(), 0)

        # Tool pickup -> switch triggers
        self.carriage_sensor._handle_button_event(self.harness.printer.reactor.monotonic(), 1)
        self.tool0.select(final_selected=True)
        self.assertEqual(self.tc.selected_tool, self.tool0)
        self.assertEqual(self.tc.state, self.tc.StateType.ENGAGED)

        # Tool dropoff -> switch releases
        self.carriage_sensor._handle_button_event(self.harness.printer.reactor.monotonic(), 0)
        self.tool0.deselect()
        self.assertEqual(self.tc.selected_tool, self.kambium.TOOL_NONE)
        self.assertEqual(self.tc.state, self.tc.StateType.READY)


class TestTemperatureWaitSafetyInterlocks(KambiumTestCase):
    """Tests that KMB_TEMPERATURE_WAIT_WITH_TOLERANCE aborts immediately on tool drop / safety ERROR."""

    def setUp(self) -> None:
        super().setUp()
        self.kambium = self.harness.load_kambium_stack(num_tools=2, has_heaters=True)
        self.harness.connect_and_ready()
        self.tc = self.kambium.default_toolchanger
        self.tool0 = self.kambium.all_tools_by_number[0]
        self.heater = self.harness.printer.heaters.lookup_heater("extruder")

        cfg = self.harness.get_config_wrapper("kmb_toolchanger toolchanger")
        self.carriage_sensor = KambiumSwitchSensor(
            self.harness.printer,
            cfg,
            "gpio_carriage",
            callback=self.tc.safety._handle_sensor_change,
        )
        self.tc.safety.carriage_sensor = self.carriage_sensor

    def test_temperature_wait_aborts_on_safety_error(self) -> None:
        """If a tool drop occurs while waiting for heater, wait aborts before temp is reached."""
        # Engage tool 0 as mounted by machine
        self.carriage_sensor.state = True
        self.tc.selected_tool = self.tool0
        self.kambium.active_tool = self.tool0
        self.tc.state = self.tc.StateType.ENGAGED
        self.tool0.state = self.tool0.StateType.ENGAGED
        self.tc.safety.set_mounted_by_machine(True)

        # Heater is set to 200C but still cold (20C)
        self.heater.target_temp = 200.0
        self.heater.current_temp = 20.0

        # Schedule a physical switch drop shortly after the wait starts
        reactor = self.harness.printer.reactor
        def trigger_drop(eventtime: float) -> float:
            self.carriage_sensor._handle_button_event(eventtime, 0)
            return reactor.NEVER
        reactor.register_timer(trigger_drop, reactor.monotonic() + 0.1)

        # Temperature wait must abort due to safety error rather than hang waiting for 200C
        with self.assertRaises(Exception) as ctx:
            self.harness.run_gcode("KMB_TEMPERATURE_WAIT_WITH_TOLERANCE TOOL=0 TOLERANCE=2")
        self.assertIn("ERROR", str(ctx.exception))
        self.assertEqual(self.tc.state, self.tc.StateType.ERROR)
        self.assertEqual(self.tool0.state, self.tool0.StateType.DROPPED)
        # Heater never reached target
        self.assertLess(self.heater.current_temp, 100.0)

    def test_temperature_wait_aborts_on_drop_during_toolchange(self) -> None:
        """If tool was already attached when wait started inside toolchange, drop triggers failsafe immediately."""
        self.carriage_sensor.state = True
        self.tc.safety.begin_toolchange()
        self.tc.state = self.tc.StateType.CHANGING
        self.tool0.state = self.tool0.StateType.SELECTING

        self.heater.target_temp = 200.0
        self.heater.current_temp = 20.0

        reactor = self.harness.printer.reactor
        def trigger_drop(eventtime: float) -> float:
            self.carriage_sensor._handle_button_event(eventtime, 0)
            return reactor.NEVER
        reactor.register_timer(trigger_drop, reactor.monotonic() + 0.1)

        with self.assertRaises(Exception) as ctx:
            self.harness.run_gcode("KMB_TEMPERATURE_WAIT_WITH_TOLERANCE TOOL=0 TOLERANCE=2")
        self.assertIn("tool drop", str(ctx.exception).lower())
        self.assertEqual(self.tc.state, self.tc.StateType.ERROR)
        self.assertEqual(self.tool0.state, self.tool0.StateType.DROPPED)
        self.tc.safety.end_toolchange()

    def test_temperature_wait_allows_open_switch_when_preheating_before_pickup(self) -> None:
        """If switch was NOT attached when wait started inside toolchange, do not falsely trigger drop."""
        self.carriage_sensor.state = False
        self.tc.safety.begin_toolchange()
        self.tool0.state = self.tool0.StateType.SELECTING
        self.tc.state = self.tc.StateType.CHANGING

        self.heater.target_temp = 200.0
        self.heater.current_temp = 20.0

        reactor = self.harness.printer.reactor
        def finish_heating(eventtime: float) -> float:
            self.heater.current_temp = 200.0
            return reactor.NEVER
        reactor.register_timer(finish_heating, reactor.monotonic() + 0.5)

        self.harness.run_gcode("KMB_TEMPERATURE_WAIT_WITH_TOLERANCE TOOL=0 TOLERANCE=2")
        self.assertEqual(self.tc.state, self.tc.StateType.CHANGING)
        self.tc.safety.end_toolchange()


if __name__ == "__main__":
    unittest.main()
