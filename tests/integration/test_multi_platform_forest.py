# Integration tests for multi-platform forest (multiple root toolchangers)
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase
from klippy.extras.kmb_toolchanger import KambiumToolchanger
from klippy.extras.kmb_tool import KambiumTool
from klippy.extras.kmb_heater import HeaterStateType


class TestMultiPlatformForest(KambiumTestCase):
    """Test suite for Phase 5A multi-platform forest and platform-scoped lifecycle."""

    def _build_forest(
        self,
        *,
        bed_restore_flag: str | None = None,
        head_init_mode: str = "ON_START",
        bed_init_mode: str = "ON_START",
        head_persisted: str | None = None,
        bed_persisted: str | None = None,
        with_nested_under_head: bool = False,
        with_head_heater: bool = False,
    ):
        bed_cfg = {
            "init_mode": bed_init_mode,
            "init_order": "INDEPENDENT",
            "prevent_toolchange_on_reboot_attached": "False",
        }
        if bed_restore_flag is not None:
            bed_cfg["restore_active_tool_on_boot"] = bed_restore_flag

        raw_config = {
            "kmb": {
                "default_toolchanger": "head_tc",
                "propagate_state": "True",
            },
            "kmb_toolchanger head_tc": {
                "init_mode": head_init_mode,
                "init_order": "INDEPENDENT",
                "prevent_toolchange_on_reboot_attached": "False",
            },
            "kmb_tool t0": {
                "tool_number": "0",
                "toolchanger": "head_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": "",
                "tool_deselect_gcode": "",
            },
            "kmb_tool t1": {
                "tool_number": "1",
                "toolchanger": "head_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": "",
                "tool_deselect_gcode": "",
            },
            "kmb_toolchanger bed_tc": bed_cfg,
            "kmb_tool plate_a": {
                "tool_number": "10",
                "toolchanger": "bed_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": "",
                "tool_deselect_gcode": "",
            },
            "kmb_tool plate_b": {
                "tool_number": "11",
                "toolchanger": "bed_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": "",
                "tool_deselect_gcode": "",
            },
        }
        if with_head_heater:
            raw_config["kmb_tool t0"]["heater"] = "extruder"
            raw_config["extruder"] = {"sensor_type": "EPCOS 100K B57560G104F"}
            self.harness.printer.heaters.add_heater("extruder")
        if with_nested_under_head:
            raw_config["kmb_toolchanger sub_tc"] = {
                "parent_tool": "t1",
                "init_mode": "ON_START",
                "init_order": "AFTER_PARENT_INITIALIZATION",
                "prevent_toolchange_on_reboot_attached": "False",
            }
            raw_config["kmb_tool sub_0"] = {
                "tool_number": "2",
                "toolchanger": "sub_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": "",
                "tool_deselect_gcode": "",
            }

        self.harness.file_config.sections.update(raw_config)
        kambium = self.harness.load_kambium_stack(num_tools=0)

        # Seed persistent state before connect if requested
        if head_persisted is not None:
            kambium._kambium_persistent.save_value(
                "kmb_toolchanger_head_tc", {"selected_tool": head_persisted}, "State", True
            )
        if bed_persisted is not None:
            kambium._kambium_persistent.save_value(
                "kmb_toolchanger_bed_tc", {"selected_tool": bed_persisted}, "State", True
            )

        head_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger head_tc"))
        self.harness.printer.add_object("kmb_toolchanger head_tc", head_tc)
        t0 = KambiumTool(self.harness.get_config_wrapper("kmb_tool t0"))
        self.harness.printer.add_object("kmb_tool t0", t0)
        t1 = KambiumTool(self.harness.get_config_wrapper("kmb_tool t1"))
        self.harness.printer.add_object("kmb_tool t1", t1)

        bed_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger bed_tc"))
        self.harness.printer.add_object("kmb_toolchanger bed_tc", bed_tc)
        plate_a = KambiumTool(self.harness.get_config_wrapper("kmb_tool plate_a"))
        self.harness.printer.add_object("kmb_tool plate_a", plate_a)
        plate_b = KambiumTool(self.harness.get_config_wrapper("kmb_tool plate_b"))
        self.harness.printer.add_object("kmb_tool plate_b", plate_b)

        sub_tc = None
        sub_0 = None
        if with_nested_under_head:
            sub_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger sub_tc"))
            self.harness.printer.add_object("kmb_toolchanger sub_tc", sub_tc)
            sub_0 = KambiumTool(self.harness.get_config_wrapper("kmb_tool sub_0"))
            self.harness.printer.add_object("kmb_tool sub_0", sub_0)

        self.harness.connect_and_ready()
        return kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, sub_tc, sub_0

    def test_multiple_roots_configure_and_initialize_all_platforms(self) -> None:
        """All root toolchangers are allowed, configured, and initialized on start."""
        kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, sub_tc, sub_0 = self._build_forest(
            with_nested_under_head=True,
        )

        self.assertIsNone(head_tc.parent_tool)
        self.assertIsNone(bed_tc.parent_tool)
        self.assertEqual(kambium.get_root_toolchangers(), [head_tc, bed_tc])

        st = kambium.StateType
        self.assertGreaterEqual(head_tc.state, st.READY)
        self.assertGreaterEqual(bed_tc.state, st.READY)
        self.assertGreaterEqual(sub_tc.state, st.READY)
        self.assertGreaterEqual(t0.state, st.CONFIGURED)
        self.assertGreaterEqual(plate_a.state, st.CONFIGURED)
        self.assertGreaterEqual(sub_0.state, st.CONFIGURED)

        # No None key leaked into _tools_having_tc
        self.assertNotIn(None, kambium._tools_having_tc)
        self.assertEqual(kambium._tools_having_tc[t1], sub_tc)

        # Status exposes root_toolchangers
        self.assertEqual(kambium.get_status()["root_toolchangers"], ["head_tc", "bed_tc"])

    def test_chain_traversal_helpers(self) -> None:
        """get_root_toolchanger() and get_tool_chain() resolve accurately across forest."""
        kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, sub_tc, sub_0 = self._build_forest(
            with_nested_under_head=True,
        )

        self.assertEqual(head_tc.get_root_toolchanger(), head_tc)
        self.assertEqual(bed_tc.get_root_toolchanger(), bed_tc)
        self.assertEqual(sub_tc.get_root_toolchanger(), head_tc)

        self.assertEqual(head_tc.get_tool_chain(), [])
        self.assertEqual(bed_tc.get_tool_chain(), [])
        self.assertEqual(sub_tc.get_tool_chain(), [t1])

        self.assertEqual(t0.get_root_toolchanger(), head_tc)
        self.assertEqual(t0.get_tool_chain(), [t0])
        self.assertEqual(sub_0.get_root_toolchanger(), head_tc)
        self.assertEqual(sub_0.get_tool_chain(), [t1, sub_0])
        self.assertEqual(plate_a.get_root_toolchanger(), bed_tc)
        self.assertEqual(plate_a.get_tool_chain(), [plate_a])

        self.assertIsNone(kambium.TOOL_NONE.get_root_toolchanger())
        self.assertEqual(kambium.TOOL_NONE.get_tool_chain(), [])

        self.assertEqual(sub_0.get_status()["tool_chain"], ["t1", "sub_0"])
        self.assertNotIn("root_toolchanger", sub_0.get_status())
        self.assertNotIn("root_toolchanger", plate_a.get_status())
        self.assertEqual(sub_tc.get_status()["root_toolchanger"], "head_tc")
        self.assertEqual(bed_tc.get_status()["root_toolchanger"], "bed_tc")

    def test_boot_restore_flag_defaults_and_active_tool_isolation(self) -> None:
        """restore_active_tool_on_boot defaults True only for primary platform."""
        kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, _, _ = self._build_forest(
            head_persisted="t0",
            bed_persisted="plate_a",
        )

        self.assertTrue(head_tc.restore_active_tool_on_boot)
        self.assertFalse(bed_tc.restore_active_tool_on_boot)

        # Primary tool restored as kmb.active_tool; secondary stays local to bed_tc
        self.assertEqual(kambium.active_tool, t0)
        self.assertEqual(head_tc.selected_tool, t0)
        self.assertEqual(head_tc.active_tool, t0)
        self.assertEqual(bed_tc.selected_tool, plate_a)
        self.assertEqual(bed_tc.active_tool, plate_a)

    def test_select_and_deselect_scoped_to_root_platform(self) -> None:
        """Selecting a tool on bed_tc does not deselect head_tc's tool or put its heater in standby."""
        kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, _, _ = self._build_forest(
            head_persisted="tool_none",
            bed_persisted="tool_none",
            with_head_heater=True,
        )

        t0.set_heaters(heater_active_temp=200.0, heater_standby_temp=150.0)
        t0.select(final_selected=True)
        self.assertEqual(kambium.active_tool, t0)
        self.assertEqual(t0.extruder.state, HeaterStateType.ACTIVE)

        # Select plate_a on secondary platform
        plate_a.select(final_selected=True)
        self.assertEqual(bed_tc.selected_tool, plate_a)
        self.assertEqual(bed_tc.active_tool, plate_a)
        # Primary platform untouched
        self.assertEqual(kambium.active_tool, t0)
        self.assertEqual(head_tc.selected_tool, t0)
        self.assertEqual(t0.state, kambium.StateType.ACTIVE)
        self.assertEqual(t0.extruder.state, HeaterStateType.ACTIVE)

        # Switching plate_a -> plate_b only deselects plate_a
        plate_b.select(final_selected=True)
        self.assertEqual(plate_a.state, kambium.StateType.READY)
        self.assertEqual(bed_tc.selected_tool, plate_b)
        self.assertEqual(bed_tc.active_tool, plate_b)
        self.assertEqual(kambium.active_tool, t0)
        self.assertEqual(head_tc.selected_tool, t0)

        # Deselecting plate_b does not clear kmb.active_tool
        plate_b.deselect()
        self.assertEqual(bed_tc.selected_tool, kambium.TOOL_NONE)
        self.assertEqual(bed_tc.active_tool, kambium.TOOL_NONE)
        self.assertEqual(kambium.active_tool, t0)

    def test_traverse_and_deselect_all_covers_all_roots(self) -> None:
        """traverse_tools_from_deepest() and KMB_DESELECT_ALL cover all root platforms."""
        kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, _, _ = self._build_forest(
            head_persisted="tool_none",
            bed_persisted="tool_none",
        )

        visited = []
        kambium.traverse_tools_from_deepest(lambda tool: visited.append(tool.name))
        self.assertEqual(set(visited), {"t0", "t1", "plate_a", "plate_b"})

        t0.select(final_selected=True)
        plate_a.select(final_selected=True)

        self.harness.run_gcode("KMB_DESELECT_ALL")
        self.assertEqual(kambium.active_tool, kambium.TOOL_NONE)
        self.assertEqual(head_tc.selected_tool, kambium.TOOL_NONE)
        self.assertEqual(bed_tc.selected_tool, kambium.TOOL_NONE)
        self.assertEqual(bed_tc.active_tool, kambium.TOOL_NONE)

    def test_deselect_all_scoped_to_toolchanger(self) -> None:
        """KMB_DESELECT_ALL TOOLCHANGER=<name> only deselects that platform."""
        kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, _, _ = self._build_forest(
            head_persisted="tool_none",
            bed_persisted="tool_none",
        )

        t0.select(final_selected=True)
        plate_a.select(final_selected=True)

        # Deselect only secondary root platform
        self.harness.run_gcode("KMB_DESELECT_ALL TOOLCHANGER=bed_tc")
        self.assertEqual(bed_tc.selected_tool, kambium.TOOL_NONE)
        self.assertEqual(bed_tc.active_tool, kambium.TOOL_NONE)
        self.assertEqual(head_tc.selected_tool, t0)
        self.assertEqual(kambium.active_tool, t0)

        # Re-select plate_a, then deselect only primary root platform
        plate_a.select(final_selected=True)
        self.harness.run_gcode("KMB_DESELECT_ALL TOOLCHANGER=head_tc")
        self.assertEqual(head_tc.selected_tool, kambium.TOOL_NONE)
        self.assertEqual(kambium.active_tool, kambium.TOOL_NONE)
        self.assertEqual(bed_tc.selected_tool, plate_a)
        self.assertEqual(bed_tc.active_tool, plate_a)

    def test_deselect_all_scoped_by_tool_in_multi_platform_forest(self) -> None:
        """KMB_DESELECT_ALL TOOL=<name> targets only that tool (and its children)."""
        kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, _, _ = self._build_forest(
            head_persisted="tool_none",
            bed_persisted="tool_none",
        )

        t0.select(final_selected=True)
        plate_a.select(final_selected=True)

        # KMB_DESELECT_ALL TOOL=plate_a leaves head_tc untouched
        self.harness.run_gcode("KMB_DESELECT_ALL TOOL=plate_a")
        self.assertEqual(bed_tc.selected_tool, kambium.TOOL_NONE)
        self.assertEqual(bed_tc.active_tool, kambium.TOOL_NONE)
        self.assertEqual(head_tc.selected_tool, t0)
        self.assertEqual(kambium.active_tool, t0)

        # Does not fail if head_tc is in UNKNOWN state while deselecting bed_tc
        plate_a.select(final_selected=True)
        head_tc.selected_tool = kambium.TOOL_UNKNOWN
        head_tc.state = kambium.StateType.SELECTED
        kambium.active_tool = kambium.TOOL_UNKNOWN
        self.harness.run_gcode("KMB_DESELECT_ALL TOOLCHANGER=bed_tc")
        self.assertEqual(bed_tc.selected_tool, kambium.TOOL_NONE)

    def test_safety_mount_dismount_unlock_guard_kmb_active_tool(self) -> None:
        """Safety events on secondary platform never overwrite kmb.active_tool."""
        kambium, head_tc, bed_tc, t0, t1, plate_a, plate_b, _, _ = self._build_forest(
            head_persisted="tool_none",
            bed_persisted="tool_none",
        )

        t0.select(final_selected=True)
        self.assertEqual(kambium.active_tool, t0)
        plate_a.state = kambium.StateType.READY

        # Manual mount on bed_tc
        bed_tc.safety.handle_sensor_change(10.0, True, tool=plate_a)
        self.assertEqual(bed_tc.selected_tool, plate_a)
        self.assertEqual(bed_tc.active_tool, plate_a)
        self.assertEqual(kambium.active_tool, t0)

        # Unlock on bed_tc while plate_a attached
        bed_tc.state = kambium.StateType.ERROR
        bed_tc.safety.unlock()
        self.assertEqual(bed_tc.state, kambium.StateType.ENGAGED)
        self.assertEqual(kambium.active_tool, t0)

        # Manual dismount on bed_tc
        bed_tc.safety.handle_sensor_change(20.0, False, tool=plate_a)
        self.assertEqual(bed_tc.selected_tool, kambium.TOOL_NONE)
        self.assertEqual(bed_tc.active_tool, kambium.TOOL_NONE)
        self.assertEqual(kambium.active_tool, t0)

        # Unlock on empty bed_tc
        bed_tc.state = kambium.StateType.ERROR
        bed_tc.safety.unlock()
        self.assertEqual(bed_tc.state, kambium.StateType.READY)
        self.assertEqual(kambium.active_tool, t0)


if __name__ == "__main__":
    unittest.main()
