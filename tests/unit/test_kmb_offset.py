# Unit tests for Phase 5C: internal gcode_move transform and phase-scoped macro hooks
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase
from klippy.extras.kmb_toolchanger import KambiumToolchanger
from klippy.extras.kmb_tool import KambiumTool
from klippy.extras.kmb_offset import KambiumOffsetTransform


class _FakeTransform:
    """Minimal Klipper move_transform stand-in (like bed_mesh / toolhead)."""

    def __init__(self, initial_pos=None):
        self.last_move = None
        self.pos = list(initial_pos or [0.0, 0.0, 0.0, 0.0])

    def move(self, newpos, speed):
        self.last_move = (list(newpos), speed)
        self.pos = list(newpos)

    def get_position(self):
        return list(self.pos)


class _FakeGCodeMove:
    """Minimal Klipper gcode_move stand-in supporting set_move_transform chaining."""

    def __init__(self, existing_transform):
        self.move_transform = existing_transform
        self.reset_count = 0

    def set_move_transform(self, transform, force=False):
        if self.move_transform is not None and not force:
            raise RuntimeError("G-Code move transform already specified")
        old = self.move_transform
        self.move_transform = transform
        return old

    def reset_last_position(self):
        self.reset_count += 1


class TestKambiumOffsetTransform(KambiumTestCase):
    """Test suite for KambiumOffsetTransform and KMB_DISABLE_OFFSET / KMB_TOOL_OFFSET_APPLY."""

    def _build_with_offset(
        self,
        *,
        apply_tool_offset: bool = True,
        head_persisted: str = "tool_none",
        select_gcode: str = "",
        deselect_gcode: str = "",
        with_bed: bool = False,
    ):
        prev_transform = _FakeTransform([10.0, 20.0, 5.0, 0.0])
        gmove = _FakeGCodeMove(prev_transform)
        self.harness.printer.objects["gcode_move"] = gmove

        raw_config = {
            "kmb": {
                "default_toolchanger": "head_tc",
                "propagate_state": "True",
                "apply_tool_offset": "True" if apply_tool_offset else "False",
            },
            "kmb_toolchanger head_tc": {
                "init_mode": "ON_START",
                "init_order": "INDEPENDENT",
                "offset_group": "head",
                "offset_axes": "XYZ",
                "prevent_toolchange_on_reboot_attached": "False",
            },
            "kmb_tool t0": {
                "tool_number": "0",
                "toolchanger": "head_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": select_gcode,
                "tool_deselect_gcode": deselect_gcode,
            },
            "kmb_tool t1": {
                "tool_number": "1",
                "toolchanger": "head_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": select_gcode,
                "tool_deselect_gcode": deselect_gcode,
            },
        }
        if with_bed:
            raw_config["kmb_toolchanger bed_tc"] = {
                "init_mode": "ON_START",
                "init_order": "INDEPENDENT",
                "offset_group": "bed",
                "offset_axes": "Z",
                "prevent_toolchange_on_reboot_attached": "False",
            }
            raw_config["kmb_tool plate_pei"] = {
                "tool_number": "10",
                "toolchanger": "bed_tc",
                "requires_axis_homed": "",
                "tool_select_gcode": "",
                "tool_deselect_gcode": "",
            }

        self.harness.file_config.sections.update(raw_config)
        kambium = self.harness.load_kambium_stack(num_tools=0)
        kambium._kambium_persistent.save_value(
            "kmb_toolchanger_head_tc", {"selected_tool": head_persisted}, "State", True
        )

        head_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger head_tc"))
        self.harness.printer.add_object("kmb_toolchanger head_tc", head_tc)
        t0 = KambiumTool(self.harness.get_config_wrapper("kmb_tool t0"))
        self.harness.printer.add_object("kmb_tool t0", t0)
        t1 = KambiumTool(self.harness.get_config_wrapper("kmb_tool t1"))
        self.harness.printer.add_object("kmb_tool t1", t1)

        bed_tc = None
        plate_pei = None
        if with_bed:
            kambium._kambium_persistent.save_value(
                "kmb_toolchanger_bed_tc", {"selected_tool": "tool_none"}, "State", True
            )
            bed_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger bed_tc"))
            self.harness.printer.add_object("kmb_toolchanger bed_tc", bed_tc)
            plate_pei = KambiumTool(self.harness.get_config_wrapper("kmb_tool plate_pei"))
            self.harness.printer.add_object("kmb_tool plate_pei", plate_pei)

        self.harness.connect_and_ready()
        return kambium, gmove, prev_transform, head_tc, t0, t1, bed_tc, plate_pei

    def test_default_disabled_does_not_install_transform(self) -> None:
        """With apply_tool_offset: False, move_transform is not wrapped and commands are not registered."""
        kambium, gmove, prev_transform, head_tc, t0, t1, _, _ = self._build_with_offset(
            apply_tool_offset=False,
        )
        self.assertFalse(kambium.offset_transform.installed)
        self.assertIs(gmove.move_transform, prev_transform)
        self.assertNotIn("KMB_DISABLE_OFFSET", self.harness.printer.gcode.commands)
        self.assertNotIn("KMB_TOOL_OFFSET_APPLY", self.harness.printer.gcode.commands)

    def test_transform_wraps_existing_transform_and_resets_last_position(self) -> None:
        """move() applies offset before next_transform; get_position() reverses it after."""
        kambium, gmove, prev_transform, head_tc, t0, t1, _, _ = self._build_with_offset()
        self.assertTrue(kambium.offset_transform.installed)
        self.assertIs(gmove.move_transform, kambium.offset_transform)
        self.assertIs(kambium.offset_transform.next_transform, prev_transform)

        t0.set_offset([1.0, -2.0, 0.5])
        before_resets = gmove.reset_count
        t0.select(final_selected=True)

        self.assertEqual(kambium.offset_transform.active_offset, [1.0, -2.0, 0.5])
        self.assertEqual(gmove.reset_count, before_resets + 1)

        # G-code move (10, 20, 5) -> physical (11, 18, 5.5)
        kambium.offset_transform.move([10.0, 20.0, 5.0, 3.0], 100.0)
        self.assertEqual(prev_transform.last_move, ([11.0, 18.0, 5.5, 3.0], 100.0))
        # get_position() reverses back to (10, 20, 5)
        self.assertEqual(kambium.offset_transform.get_position(), [10.0, 20.0, 5.0, 3.0])

        # Status exposes apply_tool_offset and applied_offset
        status = kambium.get_status()
        self.assertTrue(status["apply_tool_offset"])
        self.assertEqual(status["applied_offset"], [1.0, -2.0, 0.5])

    def test_disable_and_apply_commands_with_axes_and_scopes(self) -> None:
        """KMB_DISABLE_OFFSET and KMB_TOOL_OFFSET_APPLY support axes and group/tc/tool/global scopes."""
        kambium, gmove, prev_transform, head_tc, t0, t1, bed_tc, plate_pei = self._build_with_offset(
            with_bed=True,
        )
        t0.set_offset([1.0, -0.5, -0.25])
        plate_pei.set_offset([0.0, 0.0, 0.12])
        t0.select(final_selected=True)
        plate_pei.select(final_selected=True)

        self.assertEqual(kambium.offset_transform.active_offset, [1.0, -0.5, -0.13])

        # Disable only XY
        self.harness.run_gcode("KMB_DISABLE_OFFSET AXIS=XY")
        self.assertEqual(kambium.offset_transform.active_offset, [0.0, 0.0, -0.13])

        # Re-apply global on all axes
        self.harness.run_gcode("KMB_TOOL_OFFSET_APPLY GLOBAL=1")
        self.assertEqual(kambium.offset_transform.active_offset, [1.0, -0.5, -0.13])

        # Disable only the bed group's Z contribution
        self.harness.run_gcode("KMB_DISABLE_OFFSET GROUP=bed AXIS=Z")
        self.assertEqual(kambium.offset_transform.active_offset, [1.0, -0.5, -0.25])

        # Apply only bed group Z
        self.harness.run_gcode("KMB_TOOL_OFFSET_APPLY GROUP=bed AXIS=Z")
        self.assertEqual(kambium.offset_transform.active_offset, [1.0, -0.5, 0.12])

        # Apply specific toolchanger
        self.harness.run_gcode("KMB_TOOL_OFFSET_APPLY TOOLCHANGER=head_tc")
        self.assertEqual(kambium.offset_transform.active_offset, [1.0, -0.5, -0.25])

        # Disable all
        self.harness.run_gcode("KMB_DISABLE_OFFSET")
        self.assertEqual(kambium.offset_transform.active_offset, [0.0, 0.0, 0.0])

    def test_scoped_frame_restores_on_error(self) -> None:
        """scoped_frame restores previous offset via try/finally if an error happens mid-macro."""
        kambium, gmove, prev_transform, head_tc, t0, t1, _, _ = self._build_with_offset()
        kambium.offset_transform.set_active_offset([2.0, 3.0, 0.4])

        with self.assertRaises(RuntimeError):
            with kambium.offset_transform.scoped_frame([0.0, 0.0, 0.0]):
                self.assertEqual(kambium.offset_transform.active_offset, [0.0, 0.0, 0.0])
                raise RuntimeError("boom mid-macro")

        self.assertEqual(kambium.offset_transform.active_offset, [2.0, 3.0, 0.4])

    def test_explicit_macro_apply_is_preserved_after_select(self) -> None:
        """If tool_select_gcode calls KMB_DISABLE_OFFSET/APPLY, select() keeps that explicit frame."""
        kambium, gmove, prev_transform, head_tc, t0, t1, _, _ = self._build_with_offset(
            select_gcode="KMB_DISABLE_OFFSET AXIS=Z",
        )
        t0.set_offset([1.0, 2.0, 0.5])
        kambium.offset_transform.set_active_offset([9.0, 8.0, 7.0])
        t0.select(final_selected=True)
        # Only Z was disabled by the macro; XY remained untouched because explicit_apply was True
        self.assertEqual(kambium.offset_transform.active_offset, [9.0, 8.0, 0.0])

    def test_unmounted_toolchanger_effective_offset_and_save_apply_flag(self) -> None:
        """tc.effective_offset returns masked tc.offset when nothing is mounted; APPLY=1 applies saved offset."""
        kambium, gmove, prev_transform, head_tc, t0, t1, bed_tc, plate_pei = self._build_with_offset(
            with_bed=True,
        )
        # Nothing mounted on bed_tc (offset_axes: Z) -> effective_offset returns masked tc.offset
        self.harness.run_gcode("KMB_TOOL_OFFSET_SAVE TOOLCHANGER=bed_tc X=5.0 Y=3.0 Z=0.25")
        self.assertEqual(bed_tc.effective_offset, [0.0, 0.0, 0.25])
        # Without APPLY=1, active_offset is unchanged
        self.assertEqual(kambium.offset_transform.active_offset, [0.0, 0.0, 0.0])

        # KMB_TOOL_OFFSET_APPLY TOOLCHANGER=<tc> applies masked tc.offset even with no tool mounted
        self.harness.run_gcode("KMB_TOOL_OFFSET_APPLY TOOLCHANGER=bed_tc")
        self.assertEqual(kambium.offset_transform.active_offset, [0.0, 0.0, 0.25])

        # KMB_TOOL_OFFSET_SAVE with APPLY=1 updates and applies immediately
        self.harness.run_gcode("KMB_TOOL_OFFSET_SAVE TOOLCHANGER=head_tc X=1.5 Y=-2.0 Z=0.4 APPLY=1")
        self.assertEqual(head_tc.effective_offset, [1.5, -2.0, 0.4])
        self.assertEqual(kambium.offset_transform.active_offset, [1.5, -2.0, 0.4])

        # When a tool is mounted, tool save with APPLY=1 syncs full global_offset
        # (including unmounted bed_tc's masked base Z=0.25)
        t0.select(final_selected=True)
        self.harness.run_gcode("KMB_TOOL_OFFSET_SAVE TOOL=t0 X=0.5 Y=0.5 Z=0.1 APPLY=1")
        self.assertEqual(kambium.global_offset, [2.0, -1.5, 0.75])
        self.assertEqual(kambium.offset_transform.active_offset, [2.0, -1.5, 0.75])

    def test_live_global_offset_during_select_and_deselect_macros(self) -> None:
        """KMB_TOOL_OFFSET_APPLY inside tool_select_gcode / tool_deselect_gcode sees the live pending selection."""
        kambium, gmove, prev_transform, head_tc, t0, t1, bed_tc, plate_pei = self._build_with_offset(
            with_bed=True,
            select_gcode=(
                "KMB_DISABLE_OFFSET AXIS=XY\n"
                "KMB_TOOL_OFFSET_APPLY AXIS=Z\n"
                "KMB_TOOL_OFFSET_APPLY"
            ),
            deselect_gcode="KMB_DISABLE_OFFSET AXIS=XY\nKMB_TOOL_OFFSET_APPLY",
        )
        plate_pei.set_offset([0.0, 0.0, 0.12])
        plate_pei.select(final_selected=True)
        t0.set_offset([1.0, -0.5, -0.25])

        # During select, preview_global_offset and scoped commands (GROUP/TOOLCHANGER)
        # include t0 even before selected_tool is committed
        prev_selected = head_tc.selected_tool
        with kambium.offset_transform.scoped_frame(pending_selection=(head_tc, t0)):
            self.assertEqual(kambium.offset_transform.preview_global_offset(), [1.0, -0.5, -0.13])
            self.harness.run_gcode("KMB_TOOL_OFFSET_APPLY GROUP=head")
            self.assertEqual(kambium.offset_transform.active_offset, [1.0, -0.5, -0.25])
            self.harness.run_gcode("KMB_TOOL_OFFSET_APPLY TOOLCHANGER=head_tc AXIS=Z")
            self.assertEqual(kambium.offset_transform.active_offset, [1.0, -0.5, -0.25])
            self.assertIs(head_tc.selected_tool, prev_selected)

        # Full select macro applies live global offset (t0 + bed)
        t0.select(final_selected=True)
        self.assertEqual(kambium.global_offset, [1.0, -0.5, -0.13])
        self.assertEqual(kambium.offset_transform.active_offset, [1.0, -0.5, -0.13])

        # Full deselect macro applies live global offset without t0 (bed only)
        t0.deselect()
        self.assertEqual(kambium.global_offset, [0.0, 0.0, 0.12])
        self.assertEqual(kambium.offset_transform.active_offset, [0.0, 0.0, 0.12])

    def test_debug_offsets_command_reports_all_and_filtered(self) -> None:
        """KMB_DEBUG_OFFSETS reports global, applied, group, toolchanger, and tool offsets."""
        kambium, gmove, prev_transform, head_tc, t0, t1, bed_tc, plate_pei = self._build_with_offset(
            with_bed=True
        )
        t0.set_offset([1.25, -0.5, 0.3])
        plate_pei.set_offset([0.0, 0.0, -0.1])
        t0.select(final_selected=True)
        plate_pei.select(final_selected=True)

        self.harness.printer.gcode.responses.clear()
        self.harness.run_gcode("KMB_DEBUG_OFFSETS")
        output = "\n".join(self.harness.printer.gcode.responses)
        self.assertIn("Kambium OFFSET STATUS", output)
        self.assertIn("X=1.250000 Y=-0.500000 Z=0.200000", output)
        self.assertIn("INSTALLED", output)
        self.assertIn("Active Offset Groups:", output)
        self.assertIn("head_tc", output)
        self.assertIn("bed_tc", output)
        self.assertIn("t0 (T0", output)
        self.assertIn("t1 (T1", output)

        # Filtered by TOOLCHANGER
        self.harness.printer.gcode.responses.clear()
        self.harness.run_gcode("KMB_DEBUG_OFFSETS TOOLCHANGER=head_tc")
        tc_output = "\n".join(self.harness.printer.gcode.responses)
        self.assertIn("head_tc", tc_output)
        self.assertNotIn("bed_tc", tc_output)

        # Filtered by TOOL
        self.harness.printer.gcode.responses.clear()
        self.harness.run_gcode("KMB_DEBUG_OFFSETS TOOL=t0")
        tool_output = "\n".join(self.harness.printer.gcode.responses)
        self.assertIn("Tool t0 (T0, tc=head_tc):", tool_output)
        self.assertIn("local:     X=1.250000 Y=-0.500000 Z=0.300000", tool_output)
        self.assertNotIn("t1 (T1", tool_output)

    def test_debug_offsets_available_when_apply_tool_offset_disabled(self) -> None:
        """KMB_DEBUG_OFFSETS is registered even when apply_tool_offset is False."""
        kambium, gmove, prev_transform, head_tc, t0, t1, bed_tc, plate_pei = self._build_with_offset(
            apply_tool_offset=False
        )
        t0.set_offset([0.5, -0.25, 0.1])
        t0.select(final_selected=True)

        self.harness.printer.gcode.responses.clear()
        self.harness.run_gcode("KMB_DEBUG_OFFSETS")
        output = "\n".join(self.harness.printer.gcode.responses)
        self.assertIn("DISABLED (apply_tool_offset: False)", output)
        self.assertIn("X=0.500000 Y=-0.250000 Z=0.100000", output)


if __name__ == "__main__":
    unittest.main()
