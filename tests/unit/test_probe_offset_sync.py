# Unit tests for Phase 5D: Kambium-to-[probe] offset sync
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase
from klippy.extras.kmb_toolchanger import KambiumToolchanger
from klippy.extras.kmb_tool import KambiumTool


class _FakeProbeOffsetsHelper:
    """Minimal stand-in for newer Klipper ProbeOffsetsHelper."""

    def __init__(self, x_offset=0.0, y_offset=0.0, z_offset=0.0):
        self.x_offset = x_offset
        self.y_offset = y_offset
        self.z_offset = z_offset


class _FakeProbe:
    """Minimal Klipper [probe] stand-in."""

    def __init__(self, x_offset=1.0, y_offset=2.0, z_offset=3.0, with_helper=False):
        self.x_offset = x_offset
        self.y_offset = y_offset
        self.z_offset = z_offset
        self.probe_offsets = (
            _FakeProbeOffsetsHelper(x_offset, y_offset, z_offset)
            if with_helper
            else None
        )

    def get_offsets(self):
        return (self.x_offset, self.y_offset, self.z_offset)


class TestProbeOffsetSync(KambiumTestCase):
    """Test suite for opt-in sync_probe_offsets binding to Klipper [probe]."""

    def _build_printer(
        self,
        *,
        sync_on_probe: bool = True,
        with_probe_obj: bool = True,
        with_helper: bool = False,
        nested: bool = False,
        extra_config: dict | None = None,
    ):
        probe = _FakeProbe(1.0, 2.0, 3.0, with_helper=with_helper) if with_probe_obj else None
        if probe is not None:
            self.harness.printer.objects["probe"] = probe

        raw_config = {
            "kmb": {
                "default_toolchanger": "tc0",
                "propagate_state": "True",
            },
            "kmb_toolchanger tc0": {
                "init_mode": "ON_START",
                "init_order": "INDEPENDENT",
                "offset_group": "head",
                "offset_axes": "XYZ",
                "prevent_toolchange_on_reboot_attached": "False",
            },
            "kmb_tool t0": {
                "tool_number": "0",
                "toolchanger": "tc0",
                "requires_axis_homed": "",
            },
            "kmb_tool probe_tool": {
                "tool_number": "1",
                "toolchanger": "tc0",
                "requires_axis_homed": "",
                "sync_probe_offsets": "True" if sync_on_probe else "False",
            },
        }
        if nested:
            raw_config["kmb_toolchanger sub_tc"] = {
                "parent_tool": "t0",
                "init_mode": "ON_START",
                "init_order": "INDEPENDENT",
                "offset_axes": "Z",
                "prevent_toolchange_on_reboot_attached": "False",
            }
            raw_config["kmb_tool probe_tool"]["toolchanger"] = "sub_tc"
        if extra_config:
            raw_config.update(extra_config)

        self.harness.file_config.sections.update(raw_config)
        kmb = self.harness.load_kambium_stack(num_tools=0)
        kmb._kambium_persistent.save_value(
            "kmb_toolchanger_tc0", {"selected_tool": "tool_none"}, "State", True
        )
        tc0 = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger tc0"))
        self.harness.printer.add_object("kmb_toolchanger tc0", tc0)
        t0 = KambiumTool(self.harness.get_config_wrapper("kmb_tool t0"))
        self.harness.printer.add_object("kmb_tool t0", t0)
        if nested:
            kmb._kambium_persistent.save_value(
                "kmb_toolchanger_sub_tc", {"selected_tool": "tool_none"}, "State", True
            )
            sub_tc = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger sub_tc"))
            self.harness.printer.add_object("kmb_toolchanger sub_tc", sub_tc)
        probe_tool = KambiumTool(self.harness.get_config_wrapper("kmb_tool probe_tool"))
        self.harness.printer.add_object("kmb_tool probe_tool", probe_tool)

        self.harness.connect_and_ready()
        return kmb, probe

    def test_disabled_by_default_does_not_wrap_probe(self):
        kmb, probe = self._build_printer(sync_on_probe=False)
        self.assertIsNone(kmb.probe_offset_tool)
        self.assertEqual(probe.get_offsets(), (1.0, 2.0, 3.0))
        status = kmb.get_status()
        self.assertEqual(status["probe_offset_tool"], "")
        self.assertIsNone(status["synced_probe_offsets"])
        self.assertFalse(kmb.all_tools["probe_tool"].get_status()["sync_probe_offsets"])

    def test_sign_mapping_and_zero_normalization(self):
        kmb, _ = self._build_printer(sync_on_probe=True)
        # Positive Kambium X/Y -> negative Klipper X/Y; Z preserves sign.
        self.assertEqual(
            kmb.kambium_offset_to_probe_offsets([20.0, -10.5, 4.25]),
            (-20.0, 10.5, 4.25),
        )
        # Ensure -0.0 is normalized to +0.0.
        ox, oy, oz = kmb.kambium_offset_to_probe_offsets([0.0, 0.0, 0.0])
        self.assertEqual((ox, oy, oz), (0.0, 0.0, 0.0))
        self.assertEqual(str(ox), "0.0")
        self.assertEqual(str(oy), "0.0")

    def test_syncs_chain_offset_even_when_probe_not_selected(self):
        kmb, probe = self._build_printer(sync_on_probe=True, with_helper=True)
        tc0 = kmb.all_toolchangers["tc0"]
        probe_tool = kmb.all_tools["probe_tool"]

        # Simulate user BLTouch example: tc0 Z=29.542708, probe Z=10.837292
        tc0.set_offset([1.0, -2.0, 29.542708])
        probe_tool.set_offset([19.0, 12.0, 10.837292])
        kmb.sync_probe_offsets()

        # Probe tool is NOT selected on tc0, yet its full chain offset is synced.
        self.assertEqual(tc0.selected_tool, kmb.TOOL_NONE)
        expected = (-20.0, -10.0, 40.38)
        self.assertEqual(probe.get_offsets(), expected)
        self.assertEqual((probe.x_offset, probe.y_offset, probe.z_offset), expected)
        self.assertEqual(
            (probe.probe_offsets.x_offset, probe.probe_offsets.y_offset, probe.probe_offsets.z_offset),
            expected,
        )

        status = kmb.get_status()
        self.assertEqual(status["probe_offset_tool"], "probe_tool")
        self.assertEqual(status["synced_probe_offsets"], list(expected))
        self.assertTrue(probe_tool.get_status()["sync_probe_offsets"])

    def test_live_update_via_kmb_tool_offset_save(self):
        kmb, probe = self._build_printer(sync_on_probe=True)
        self.harness.run_gcode("KMB_TOOL_OFFSET_SAVE TOOL=probe_tool X=15.0 Y=-5.0 Z=2.5")
        self.assertEqual(probe.get_offsets(), (-15.0, 5.0, 2.5))
        self.assertEqual((probe.x_offset, probe.y_offset, probe.z_offset), (-15.0, 5.0, 2.5))

        self.harness.run_gcode("KMB_TOOL_OFFSET_SAVE TOOLCHANGER=tc0 X=1.0 Y=1.0 Z=10.0")
        self.assertEqual(probe.get_offsets(), (-16.0, 4.0, 12.5))
        self.assertEqual((probe.x_offset, probe.y_offset, probe.z_offset), (-16.0, 4.0, 12.5))

    def test_nested_chain_respects_offset_axes_mask(self):
        kmb, probe = self._build_printer(sync_on_probe=True, nested=True)
        kmb.all_toolchangers["tc0"].set_offset([1.0, 2.0, 3.0])
        kmb.all_tools["t0"].set_offset([4.0, 5.0, 6.0])
        kmb.all_toolchangers["sub_tc"].set_offset([100.0, 200.0, 10.0])  # axes=Z
        kmb.all_tools["probe_tool"].set_offset([50.0, 60.0, 2.5])
        kmb.sync_probe_offsets()

        # sub_tc masks (sub_tc + probe_tool) to Z only -> [0, 0, 12.5]
        # + t0 [4, 5, 6] + tc0 [1, 2, 3] = [5, 7, 21.5]
        # Klipper [probe] offsets = (-5.0, -7.0, 21.5)
        self.assertEqual(probe.get_offsets(), (-5.0, -7.0, 21.5))

    def test_missing_probe_object_warns_without_crashing(self):
        kmb, probe = self._build_printer(sync_on_probe=True, with_probe_obj=False)
        self.assertIsNone(probe)
        self.assertIsNotNone(kmb.probe_offset_tool)
        self.assertIsNone(kmb._probe_object)
        # Still computes offsets cleanly for status/macro inspection.
        self.assertEqual(kmb.get_synced_probe_offsets(), (0.0, 0.0, 0.0))

    def test_multiple_sync_probe_tools_raises_config_error(self):
        raw_config = {
            "kmb": {"default_toolchanger": "tc0"},
            "kmb_toolchanger tc0": {"init_mode": "ON_START"},
            "kmb_tool p1": {"tool_number": "0", "toolchanger": "tc0", "sync_probe_offsets": "True"},
            "kmb_tool p2": {"tool_number": "1", "toolchanger": "tc0", "sync_probe_offsets": "True"},
        }
        self.harness.file_config.sections.update(raw_config)
        self.harness.load_kambium_stack(num_tools=0)
        tc0 = KambiumToolchanger(self.harness.get_config_wrapper("kmb_toolchanger tc0"))
        self.harness.printer.add_object("kmb_toolchanger tc0", tc0)
        p1 = KambiumTool(self.harness.get_config_wrapper("kmb_tool p1"))
        self.harness.printer.add_object("kmb_tool p1", p1)
        p2 = KambiumTool(self.harness.get_config_wrapper("kmb_tool p2"))
        self.harness.printer.add_object("kmb_tool p2", p2)
        with self.assertRaises(Exception) as ctx:
            self.harness.connect_and_ready()
        self.assertIn("sync_probe_offsets", str(ctx.exception))

    def test_probe_trigger_offset_single_z_float(self):
        kmb, probe = self._build_printer(
            sync_on_probe=True,
            extra_config={
                "kmb_tool probe_tool": {
                    "tool_number": "1",
                    "toolchanger": "tc0",
                    "requires_axis_homed": "",
                    "sync_probe_offsets": "True",
                    "probe_trigger_offset": "4.57875",
                }
            },
        )
        tc0 = kmb.all_toolchangers["tc0"]
        probe_tool = kmb.all_tools["probe_tool"]
        self.assertEqual(probe_tool.probe_trigger_offset, [0.0, 0.0, 4.57875])
        self.assertEqual(probe_tool.get_status()["probe_trigger_offset"], [0.0, 0.0, 4.57875])

        tc0.set_offset([1.0, -2.0, 29.542708])
        probe_tool.set_offset([19.0, 12.0, 10.837292])
        kmb.sync_probe_offsets()

        # tool_offset stays pure (not modified by probe_trigger_offset)
        self.assertEqual(probe_tool.offset, [19.0, 12.0, 10.837292])
        self.assertEqual(probe.get_offsets(), (-20.0, -10.0, 44.95875))

    def test_probe_trigger_offset_xyz_list(self):
        kmb, probe = self._build_printer(
            sync_on_probe=True,
            extra_config={
                "kmb_tool probe_tool": {
                    "tool_number": "1",
                    "toolchanger": "tc0",
                    "requires_axis_homed": "",
                    "sync_probe_offsets": "True",
                    "probe_trigger_offset": "1.5, -0.5, 4.0",
                }
            },
        )
        probe_tool = kmb.all_tools["probe_tool"]
        self.assertEqual(probe_tool.probe_trigger_offset, [1.5, -0.5, 4.0])
        probe_tool.set_offset([10.0, 5.0, 2.0])
        kmb.sync_probe_offsets()
        # Kambium total = [11.5, 4.5, 6.0] -> Klipper (-11.5, -4.5, 6.0)
        self.assertEqual(probe.get_offsets(), (-11.5, -4.5, 6.0))

    def test_probe_trigger_offset_invalid_length_raises(self):
        self.harness.file_config.sections.update({
            "kmb_tool bad_probe": {
                "tool_number": "5",
                "probe_trigger_offset": "1.0, 2.0",
            }
        })
        with self.assertRaises(Exception) as ctx:
            KambiumTool(self.harness.get_config_wrapper("kmb_tool bad_probe"))
        self.assertIn("probe_trigger_offset", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
