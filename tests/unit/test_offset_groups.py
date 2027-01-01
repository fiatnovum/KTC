# Unit tests for Phase 5B: offset groups, offset axes masking, and computed global_offset
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase, CommandError, GCodeCommand
from klippy.extras.kmb_toolchanger import KambiumToolchanger
from klippy.extras.kmb_tool import KambiumTool
from klippy.extras.kmb_tools_calibrate import KambiumToolsCalibrate, Position


class TestOffsetGroupsAndMigration(KambiumTestCase):
    """Test suite for offset_group arbitration, offset_axes masking, and migration."""

    def _build_platforms(
        self,
        *,
        head_group: str = "head",
        head_axes: str = "XYZ",
        bed_group: str = "bed",
        bed_axes: str = "Z",
        legacy_global_offset: list[float] | None = None,
        with_nested_under_head: bool = False,
    ):
        raw_config = {
            "kmb": {
                "default_toolchanger": "head_tc",
                "propagate_state": "True",
            },
            "kmb_toolchanger head_tc": {
                "init_mode": "ON_START",
                "init_order": "INDEPENDENT",
                "offset_group": head_group,
                "offset_axes": head_axes,
                "prevent_toolchange_on_reboot_attached": "False",
            },
            "kmb_tool t0": {
                "tool_number": "0",
                "toolchanger": "head_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": "",
                "tool_deselect_gcode": "",
            },
            "kmb_toolchanger bed_tc": {
                "init_mode": "ON_START",
                "init_order": "INDEPENDENT",
                "offset_group": bed_group,
                "offset_axes": bed_axes,
                "prevent_toolchange_on_reboot_attached": "False",
            },
            "kmb_tool plate_pei": {
                "tool_number": "10",
                "toolchanger": "bed_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": "",
                "tool_deselect_gcode": "",
            },
        }
        if with_nested_under_head:
            raw_config["kmb_toolchanger sub_tc"] = {
                "parent_tool": "t0",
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

        kambium._kambium_persistent.save_value(
            "kmb_toolchanger_head_tc", {"selected_tool": "tool_none"}, "State", True
        )
        kambium._kambium_persistent.save_value(
            "kmb_toolchanger_bed_tc", {"selected_tool": "tool_none"}, "State", True
        )
        if legacy_global_offset is not None:
            kambium._kambium_persistent.save_value(
                "kmb", {"global_offset": legacy_global_offset}, "State", True
            )

        head_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger head_tc"))
        self.harness.printer.add_object("kmb_toolchanger head_tc", head_tc)
        t0 = KambiumTool(self.harness.get_config_wrapper("kmb_tool t0"))
        self.harness.printer.add_object("kmb_tool t0", t0)

        bed_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger bed_tc"))
        self.harness.printer.add_object("kmb_toolchanger bed_tc", bed_tc)
        plate_pei = KambiumTool(self.harness.get_config_wrapper("kmb_tool plate_pei"))
        self.harness.printer.add_object("kmb_tool plate_pei", plate_pei)

        sub_tc = None
        sub_0 = None
        if with_nested_under_head:
            sub_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger sub_tc"))
            self.harness.printer.add_object("kmb_toolchanger sub_tc", sub_tc)
            sub_0 = KambiumTool(self.harness.get_config_wrapper("kmb_tool sub_0"))
            self.harness.printer.add_object("kmb_tool sub_0", sub_0)

        self.harness.connect_and_ready()
        return kambium, head_tc, bed_tc, t0, plate_pei, sub_tc, sub_0

    def test_different_offset_groups_sum_with_axes_masking(self) -> None:
        """bed (group: bed, axes: Z, +0.12) + head (group: head, axes: XYZ, [1.0, -0.5, -0.25]) -> [1.0, -0.5, -0.13]."""
        kambium, head_tc, bed_tc, t0, plate_pei, _, _ = self._build_platforms()

        t0.set_offset([1.0, -0.5, -0.25])
        plate_pei.set_offset([99.0, -42.0, 0.12])  # XY must be masked out by bed_tc offset_axes: Z

        # Tool itself is blind to bed_tc's offset_axes mask
        self.assertEqual(plate_pei.effective_offset, [99.0, -42.0, 0.12])
        self.assertEqual(kambium.global_offset, [0.0, 0.0, 0.0])

        t0.select(final_selected=True)
        self.assertEqual(kambium.global_offset, [1.0, -0.5, -0.25])

        plate_pei.select(final_selected=True)
        self.assertEqual(bed_tc.effective_offset, [0.0, 0.0, 0.12])
        self.assertEqual(kambium.global_offset, [1.0, -0.5, -0.13])

        # Verify status hierarchy exposure
        kmb_status = kambium.get_status()
        self.assertEqual(kmb_status["global_offset"], [1.0, -0.5, -0.13])
        self.assertEqual(kmb_status["offset_groups"]["head"]["offset"], [1.0, -0.5, -0.25])
        self.assertEqual(kmb_status["offset_groups"]["bed"]["offset"], [0.0, 0.0, 0.12])

        plate_status = plate_pei.get_status()
        self.assertEqual(plate_status["offset"], [99.0, -42.0, 0.12])
        self.assertEqual(plate_status["effective_offset"], [99.0, -42.0, 0.12])
        self.assertNotIn("platform_offset", plate_status)
        self.assertNotIn("global_offset", plate_status)
        self.assertNotIn("offset_group", plate_status)
        self.assertNotIn("offset_axes", plate_status)
        self.assertNotIn("root_toolchanger", plate_status)

        bed_status = bed_tc.get_status()
        self.assertEqual(bed_status["effective_offset"], [0.0, 0.0, 0.12])
        self.assertEqual(bed_status["offset_group"], "bed")
        self.assertEqual(bed_status["offset_axes"], "Z")

        # Deselecting bedplate removes its contribution
        plate_pei.deselect()
        self.assertEqual(kambium.global_offset, [1.0, -0.5, -0.25])

    def test_same_offset_group_is_mutually_exclusive(self) -> None:
        """Within the same offset_group, only the most recently activated platform contributes."""
        kambium, head_tc, bed_tc, t0, plate_pei, _, _ = self._build_platforms(
            head_group="shared",
            head_axes="XYZ",
            bed_group="shared",
            bed_axes="XYZ",
        )

        t0.set_offset([1.0, 2.0, 3.0])
        plate_pei.set_offset([10.0, 20.0, 30.0])

        t0.select(final_selected=True)
        self.assertEqual(kambium.global_offset, [1.0, 2.0, 3.0])

        plate_pei.select(final_selected=True)
        self.assertEqual(kambium.global_offset, [10.0, 20.0, 30.0])

        # Re-activating head_tc makes head_tc win again
        head_tc.active_tool = kambium.TOOL_NONE
        head_tc.active_tool = t0
        self.assertEqual(kambium.global_offset, [1.0, 2.0, 3.0])

    def test_nested_chain_bubbles_bottom_up_with_nested_mask(self) -> None:
        """Offsets bubble bottom-up; any toolchanger (including nested) can apply offset_axes."""
        kambium, head_tc, bed_tc, t0, plate_pei, sub_tc, sub_0 = self._build_platforms(
            with_nested_under_head=True,
        )

        head_tc.set_offset([0.5, 0.0, 0.0])
        t0.set_offset([1.0, 2.0, 0.0])
        sub_tc.set_offset([0.0, 0.5, 0.0])
        sub_0.set_offset([0.2, 0.0, -0.1])

        t0.select()
        sub_0.select(final_selected=True)
        # Unmasked bottom-up chain
        self.assertEqual(sub_0.effective_offset, [0.2, 0.0, -0.1])
        self.assertEqual(sub_tc.effective_offset, [0.2, 0.5, -0.1])
        self.assertEqual(t0.effective_offset, [1.2, 2.5, -0.1])
        self.assertEqual(head_tc.effective_offset, [1.7, 2.5, -0.1])
        self.assertEqual(kambium.global_offset, [1.7, 2.5, -0.1])

        # Applying offset_axes mask on the nested toolchanger masks before bubbling up
        sub_tc.offset_axes = "Z"
        self.assertEqual(sub_tc.effective_offset, [0.0, 0.0, -0.1])
        self.assertEqual(t0.effective_offset, [1.0, 2.0, -0.1])
        self.assertEqual(head_tc.effective_offset, [1.5, 2.0, -0.1])
        self.assertEqual(kambium.global_offset, [1.5, 2.0, -0.1])

    def test_legacy_global_offset_migrates_once_into_default_toolchanger(self) -> None:
        """Persisted kmb.global_offset migrates once into default_toolchanger.offset with warning."""
        kambium, head_tc, bed_tc, t0, plate_pei, _, _ = self._build_platforms(
            legacy_global_offset=[0.5, -0.25, 0.1],
        )

        self.assertEqual(head_tc.offset, [0.5, -0.25, 0.1])
        self.assertNotIn("global_offset", kambium.persistent_state)

        # Calling migration again is a no-op
        kambium._migrate_legacy_global_offset()
        self.assertEqual(head_tc.offset, [0.5, -0.25, 0.1])

    def test_init_global_offset_rejected(self) -> None:
        """init_global_offset is removed and raises a clear config error."""
        self.harness.file_config.sections["kmb"] = {
            "init_global_offset": "0.1, 0.2, 0.3",
        }
        with self.assertRaises(Exception) as ctx:
            self.harness.load_kambium_stack(num_tools=0)
        self.assertIn("init_global_offset", str(ctx.exception))

    def test_unselected_root_toolchanger_base_offset_contributes(self) -> None:
        """A root toolchanger with a non-zero base offset contributes even with no tool selected."""
        kambium, head_tc, bed_tc, t0, plate_pei, _, _ = self._build_platforms()
        head_tc.set_offset([1.5, -0.5, 0.25])
        bed_tc.set_offset([9.0, 9.0, 0.1])  # offset_axes: Z -> [0.0, 0.0, 0.1]

        # Neither platform has a selected tool, yet both non-zero masked base offsets contribute
        self.assertEqual(kambium.global_offset, [1.5, -0.5, 0.35])

        # Within the same group, a toolchanger with a selected tool wins over one with only a base offset
        head_tc.offset_group = "shared"
        bed_tc.offset_group = "shared"
        self.assertEqual(kambium.global_offset, [1.5, -0.5, 0.25])
        plate_pei.set_offset([0.0, 0.0, 0.2])
        plate_pei.select(final_selected=True)
        self.assertEqual(kambium.global_offset, [0.0, 0.0, 0.3])

    def test_tools_calibrate_rejects_tool_global(self) -> None:
        """TOOL=global is removed in kmb_tools_calibrate."""
        kambium, head_tc, bed_tc, t0, plate_pei, _, _ = self._build_platforms()
        cal = KambiumToolsCalibrate.__new__(KambiumToolsCalibrate)
        cal.kambium = kambium
        cal.sensor_location = Position(0.0, 0.0, 0.0)
        cal.last_result = Position(1.0, 2.0, 3.0)
        cal.last_probed_axes = (True, True, True)

        gcmd = GCodeCommand(
            "KMB_TOOL_CALIBRATE_OFFSET",
            {"TOOL": "global"},
            self.harness.printer.gcode,
        )
        with self.assertRaises(CommandError) as ctx:
            cal.save_tool_offset(gcmd)
        self.assertIn("TOOL=global", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
