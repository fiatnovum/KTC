# Unit tests for kmb.py
#
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase
from klippy.extras.kmb import Kambium
from klippy.extras.kmb_heater import HeaterStateType


class TestKambium(KambiumTestCase):
    """Test suite for main Kambium orchestrator, G-code commands, and offsets."""

    def setUp(self) -> None:
        super().setUp()
        self.kambium: Kambium = self.harness.load_kambium_stack(num_tools=3, has_heaters=True, has_fans=False)
        self.harness.connect_and_ready()
        self.tool0 = self.kambium.all_tools_by_number[0]
        self.tool1 = self.kambium.all_tools_by_number[1]
        self.tool2 = self.kambium.all_tools_by_number[2]

        # Reset tools to unmounted state
        self.kambium.active_tool = self.kambium.TOOL_NONE
        self.kambium.default_toolchanger.selected_tool = self.kambium.TOOL_NONE

    def test_initial_state_and_tool_registry(self) -> None:
        """Verify all tools, toolchangers, and heaters are registered properly."""
        self.assertEqual(len(self.kambium.all_tools_by_number), 3)
        self.assertIn("0", self.kambium.all_tools)
        self.assertIn("1", self.kambium.all_tools)
        self.assertIn("2", self.kambium.all_tools)
        self.assertEqual(self.kambium.state, self.kambium.StateType.READY)

    def test_derived_kmb_state_precedence_and_local_states(self) -> None:
        """Verify kmb.state aggregates bubbling states and treats others as local."""
        tc = self.kambium.default_toolchanger
        st = self.kambium.StateType

        # Local states report READY at top level
        for local_state in (
            st.CONFIGURING,
            st.CONFIGURED,
            st.INITIALIZING,
            st.INITIALIZED,
            st.READY,
            st.CHANGING,
            st.ENGAGING,
            st.DISENGAGING,
            st.ENGAGED,
            st.ACTIVE,
        ):
            tc.state = local_state
            self.assertEqual(self.kambium.state, st.READY)

        # Bubbling states propagate to top level
        tc.state = st.UNINITIALIZED
        self.assertEqual(self.kambium.state, st.UNINITIALIZED)
        tc.state = st.NOT_CONFIGURED
        self.assertEqual(self.kambium.state, st.NOT_CONFIGURED)
        tc.state = st.ERROR
        self.assertEqual(self.kambium.state, st.ERROR)

        # Setting kmb.state directly fails when propagate_state is True
        with self.assertRaises(Exception):
            self.harness.run_gcode("KMB_SET_STATE STATE=READY")

        # Empty toolchangers reports UNINITIALIZED
        saved_tcs = self.kambium.all_toolchangers
        self.kambium.all_toolchangers = {}
        try:
            self.assertEqual(self.kambium.state, st.UNINITIALIZED)
        finally:
            self.kambium.all_toolchangers = saved_tcs

        # With propagate_state=False, kmb.state is manual
        self.kambium.propagate_state = False
        self.harness.run_gcode("KMB_SET_STATE STATE=CONFIGURED")
        self.assertEqual(self.kambium.state, st.CONFIGURED)

    def test_tool_and_tc_state_setters_do_not_propagate(self) -> None:
        """Verify property setters do not mutate parent toolchanger or active_tool."""
        tc = self.kambium.default_toolchanger
        st = self.kambium.StateType
        tc.state = st.READY
        tc.selected_tool = self.kambium.TOOL_NONE
        self.kambium.active_tool = self.kambium.TOOL_NONE

        self.tool0.state = st.SELECTED
        self.assertEqual(tc.state, st.READY)
        self.assertEqual(tc.selected_tool, self.kambium.TOOL_NONE)

        self.tool0.state = st.ACTIVE
        self.assertEqual(tc.state, st.READY)
        self.assertEqual(self.kambium.active_tool, self.kambium.TOOL_NONE)

        tc.state = st.ERROR
        self.assertEqual(self.kambium.state, st.ERROR)

    def test_global_offset_is_computed_read_only(self) -> None:
        """Verify kmb.global_offset is a computed read-only property and KMB_GLOBAL_OFFSET_SAVE is removed."""
        with self.assertRaises(AttributeError):
            self.kambium.global_offset = [1.0, 2.0, 3.0]  # type: ignore[misc]

        self.assertNotIn("KMB_GLOBAL_OFFSET_SAVE", self.harness.printer.gcode.commands)

        # Updating toolchanger base offset via KMB_TOOL_OFFSET_SAVE
        self.harness.run_gcode(
            f"KMB_TOOL_OFFSET_SAVE TOOLCHANGER={self.kambium.default_toolchanger.name} X=1.5 Y=-2.0 Z=0.25"
        )
        self.assertEqual(self.kambium.default_toolchanger.offset, [1.5, -2.0, 0.25])
        self.harness.run_gcode(
            f"KMB_TOOL_OFFSET_SAVE TOOLCHANGER={self.kambium.default_toolchanger.name} X_ADJUST=0.5 Z_ADJUST=-0.1"
        )
        self.assertEqual(self.kambium.default_toolchanger.offset, [2.0, -2.0, 0.15])

        # Active tool contributes tc.offset + tool.offset to computed global_offset
        self.tool0.set_offset([0.5, 0.25, -0.15])
        self.tool0.select(final_selected=True)
        self.assertEqual(self.kambium.global_offset, [2.5, -1.75, 0.0])

    def test_tool_offset_save(self) -> None:
        """Verify setting and adjusting tool specific offsets via KMB_TOOL_OFFSET_SAVE."""
        self.harness.run_gcode("KMB_TOOL_OFFSET_SAVE TOOL=0 X=10.0 Y=20.0 Z=0.5")
        self.assertEqual(self.tool0.offset, [10.0, 20.0, 0.5])

        self.harness.run_gcode("KMB_TOOL_OFFSET_SAVE TOOL=0 X_ADJUST=-2.0")
        self.assertEqual(self.tool0.offset, [8.0, 20.0, 0.5])

    def test_tool_offset_save_rejects_invalid_tool(self) -> None:
        """Verify KMB_TOOL_OFFSET_SAVE raises a clean G-code error for TOOL=tool_none."""
        with self.assertRaisesRegex(Exception, "Cannot save offset for invalid tool"):
            self.harness.run_gcode("KMB_TOOL_OFFSET_SAVE TOOL=tool_none X=1.0")

    def test_tool_set_temperature_command(self) -> None:
        """Verify setting active and standby temperatures via KMB_TOOL_SET_TEMPERATURE."""
        self.harness.run_gcode("KMB_TOOL_SET_TEMPERATURE TOOL=0 STDB_TMP=150 ACTV_TMP=215")
        self.assertEqual(self.tool0.extruder.active_temp, 215.0)
        self.assertEqual(self.tool0.extruder.standby_temp, 150.0)

        # Verify float values are accepted
        self.harness.run_gcode("KMB_TOOL_SET_TEMPERATURE TOOL=0 STDB_TMP=150.5 ACTV_TMP=215.0")
        self.assertEqual(self.tool0.extruder.active_temp, 215.0)
        self.assertEqual(self.tool0.extruder.standby_temp, 150.5)

    def test_temperature_wait_with_tolerance(self) -> None:
        """Verify KMB_TEMPERATURE_WAIT_WITH_TOLERANCE accepts int and float tolerance."""
        heater = self.harness.printer.heaters.lookup_heater("extruder")
        heater.set_temp(200.0)
        # Integer tolerance
        self.harness.run_gcode("KMB_TEMPERATURE_WAIT_WITH_TOLERANCE TOOL=0 TOLERANCE=2")
        # Float tolerance
        self.harness.run_gcode("KMB_TEMPERATURE_WAIT_WITH_TOLERANCE TOOL=0 TOLERANCE=1.5")

    def test_heaters_pause_and_resume(self) -> None:
        """Verify pausing and resuming heaters via KMB_HEATERS_PAUSE and KMB_HEATERS_RESUME."""
        heater_obj = self.kambium.all_heaters["extruder"]
        heater_obj.heater_active_temp = 200.0
        heater_obj.state = HeaterStateType.ACTIVE
        self.assertEqual(heater_obj.state, HeaterStateType.ACTIVE)

        # Pause heaters
        self.harness.run_gcode("KMB_HEATERS_PAUSE")
        self.assertEqual(heater_obj.state, HeaterStateType.OFF)
        self.harness.advance_time(0.2)
        heater = self.harness.printer.heaters.lookup_heater("extruder")
        self.assertEqual(heater.target_temp, 0.0)

        # Resume heaters
        self.harness.run_gcode("KMB_HEATERS_RESUME")
        self.assertEqual(heater_obj.state, HeaterStateType.ACTIVE)
        self.assertEqual(heater.target_temp, 200.0)

    def test_tool_map_number_command(self) -> None:
        """Verify remapping tool numbers via KMB_TOOL_MAP_NR."""
        # Remap T99 to tool 0
        self.harness.run_gcode("KMB_TOOL_MAP_NR TOOL=0 SET=99")
        self.assertEqual(self.kambium.all_tools_by_number[99], self.tool0)

    def test_deselect_all_command(self) -> None:
        """Verify deselecting all mounted tools via KMB_DESELECT_ALL."""
        self.tool0.select(final_selected=True)
        self.assertEqual(self.kambium.default_toolchanger.selected_tool, self.tool0)

        self.harness.run_gcode("KMB_DESELECT_ALL")
        self.assertEqual(self.kambium.default_toolchanger.selected_tool, self.kambium.TOOL_NONE)
        self.assertEqual(self.kambium.active_tool, self.kambium.TOOL_NONE)

    def test_deselect_all_by_tool_number_name_and_toolchanger(self) -> None:
        """Verify KMB_DESELECT_ALL supports T=, TOOL=, and TOOLCHANGER= scopes."""
        tc = self.kambium.default_toolchanger

        # Deselect by T=<index>
        self.tool0.select(final_selected=True)
        self.harness.run_gcode("KMB_DESELECT_ALL T=0")
        self.assertEqual(tc.selected_tool, self.kambium.TOOL_NONE)
        self.assertEqual(self.kambium.active_tool, self.kambium.TOOL_NONE)

        # Deselect by TOOL=<name>
        self.tool0.select(final_selected=True)
        self.harness.run_gcode(f"KMB_DESELECT_ALL TOOL={self.tool0.name}")
        self.assertEqual(tc.selected_tool, self.kambium.TOOL_NONE)

        # Deselect by TOOLCHANGER=<name>
        self.tool0.select(final_selected=True)
        self.harness.run_gcode(f"KMB_DESELECT_ALL TOOLCHANGER={tc.name}")
        self.assertEqual(tc.selected_tool, self.kambium.TOOL_NONE)

        # Calling KMB_DESELECT_ALL T=0 when already deselected is a clean no-op
        self.harness.run_gcode("KMB_DESELECT_ALL T=0")
        self.assertEqual(tc.selected_tool, self.kambium.TOOL_NONE)

    def test_deselect_all_rejects_conflicting_params(self) -> None:
        """Verify KMB_DESELECT_ALL errors if both TOOL/T and TOOLCHANGER are specified."""
        with self.assertRaises(Exception):
            self.harness.run_gcode(
                f"KMB_DESELECT_ALL T=0 TOOLCHANGER={self.kambium.default_toolchanger.name}"
            )

    def test_kmb_t_command_uses_cmd_select_tool(self) -> None:
        """Verify KMB_T# registers cmd_SelectTool and passes final_selected=True."""
        from unittest.mock import patch

        with patch.object(self.tool0, "select") as mock_select:
            self.harness.run_gcode("KMB_T0")
            mock_select.assert_called_once_with(final_selected=True)

    def test_get_toolchanger_from_gcmd_defaults_to_default_toolchanger(self) -> None:
        """Verify omitting TOOLCHANGER= returns default_toolchanger instead of indexing dict with 0."""
        self.harness.run_gcode("KMB_TOOLCHANGER_SET_SELECTED_TOOL TOOL=0")
        self.assertEqual(self.kambium.default_toolchanger.selected_tool, self.tool0)

    def test_set_active_tool_none_clears_selected_and_offset(self) -> None:
        """Verify KMB_SET_ACTIVE_TOOL TOOL=tool_none clears toolchanger selection and offsets."""
        tc = self.kambium.default_toolchanger
        self.tool0.set_offset([1.0, -2.0, 0.5])
        self.harness.run_gcode(f"KMB_SET_ACTIVE_TOOL TOOL={self.tool0.name}")
        self.assertEqual(self.kambium.active_tool, self.tool0)
        self.assertEqual(tc.selected_tool, self.tool0)
        self.assertEqual(tc.active_tool, self.tool0)
        self.assertEqual(self.kambium.global_offset, [1.0, -2.0, 0.5])

        self.harness.run_gcode("KMB_SET_ACTIVE_TOOL TOOL=tool_none")
        self.assertEqual(self.kambium.active_tool, self.kambium.TOOL_NONE)
        self.assertEqual(tc.selected_tool, self.kambium.TOOL_NONE)
        self.assertEqual(tc.active_tool, self.kambium.TOOL_NONE)
        self.assertEqual(self.kambium.global_offset, [0.0, 0.0, 0.0])

    def test_set_active_tool_none_when_kmb_active_already_none(self) -> None:
        """Verify KMB_SET_ACTIVE_TOOL TOOL=tool_none clears stale default_toolchanger selection."""
        tc = self.kambium.default_toolchanger
        tc.selected_tool = self.tool0
        tc.active_tool = self.tool0
        self.kambium._active_tool = self.kambium.TOOL_NONE

        self.harness.run_gcode("KMB_SET_ACTIVE_TOOL TOOL=tool_none")
        self.assertEqual(self.kambium.active_tool, self.kambium.TOOL_NONE)
        self.assertEqual(tc.selected_tool, self.kambium.TOOL_NONE)
        self.assertEqual(tc.active_tool, self.kambium.TOOL_NONE)

    def test_set_active_tool_unknown_clears_selected_and_active(self) -> None:
        """Verify KMB_SET_ACTIVE_TOOL TOOL=tool_unknown updates toolchanger selected/active tool."""
        tc = self.kambium.default_toolchanger
        self.harness.run_gcode(f"KMB_SET_ACTIVE_TOOL TOOL={self.tool0.name}")
        self.harness.run_gcode("KMB_SET_ACTIVE_TOOL TOOL=tool_unknown")
        self.assertEqual(self.kambium.active_tool, self.kambium.TOOL_UNKNOWN)
        self.assertEqual(tc.selected_tool, self.kambium.TOOL_UNKNOWN)
        self.assertEqual(tc.active_tool, self.kambium.TOOL_UNKNOWN)


if __name__ == "__main__":
    unittest.main()
