# Unit tests for kmb_base.py
#
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase, TestConfigWrapper
from klippy.extras.kmb_base import (
    KambiumBaseClass,
    KambiumBaseChangerClass,
    KambiumBaseToolClass,
    KambiumConstantsClass,
    KambiumConfigurableEnum,
    PARAMS_TO_INHERIT,
    TOOL_NONE_N,
    TOOL_UNKNOWN_N,
    TOOL_NUMBERLESS_N,
)
from klippy.extras.kmb_toolchanger import KambiumToolchanger


class TestKambiumBase(KambiumTestCase):
    """Test suite for base classes, inheritance, enums and helpers."""

    def test_constants(self) -> None:
        """Verify internal sentinel constants and invalid tools."""
        c = KambiumConstantsClass()
        self.assertEqual(c.TOOL_NONE.number, TOOL_NONE_N)
        self.assertEqual(c.TOOL_UNKNOWN.number, TOOL_UNKNOWN_N)
        self.assertIn(c.TOOL_NONE, c.INVALID_TOOLS)
        self.assertIn(c.TOOL_UNKNOWN, c.INVALID_TOOLS)

    def test_configurable_enum(self) -> None:
        """Verify enum parsing from config values."""
        self.harness.file_config.sections["test_sec"] = {
            "mode_valid": "ON_START",
            "mode_case_insensitive": "manual",
            "mode_first": "on_first_use",
        }
        cfg = self.harness.get_config_wrapper("test_sec")

        val1 = KambiumToolchanger.InitModeType.get_value_from_configuration(
            cfg, "mode_valid", KambiumToolchanger.InitModeType.MANUAL
        )
        self.assertEqual(val1, KambiumToolchanger.InitModeType.ON_START)

        val2 = KambiumToolchanger.InitModeType.get_value_from_configuration(
            cfg, "mode_case_insensitive", KambiumToolchanger.InitModeType.ON_START
        )
        self.assertEqual(val2, KambiumToolchanger.InitModeType.MANUAL)

        val3 = KambiumToolchanger.InitModeType.get_value_from_configuration(
            cfg, "mode_first", KambiumToolchanger.InitModeType.MANUAL
        )
        self.assertEqual(val3, KambiumToolchanger.InitModeType.ON_FIRST_USE)

    def test_base_class_init(self) -> None:
        """Verify base class property loading and initial states."""
        self.harness.file_config.sections["kmb_base_test"] = {
            "requires_axis_homed": "xyz",
            "engage_gcode": "M117 Engage",
            "params_speed": "150",
            "params_temp": "210.5",
        }
        cfg = self.harness.get_config_wrapper("kmb_base_test")
        base = KambiumBaseClass(cfg)

        self.assertEqual(base.requires_axis_homed, "XYZ")
        self.assertEqual(base._engage_gcode, "M117 Engage")
        self.assertIn("params_speed", base.params)
        self.assertEqual(base.params["params_speed"], 150)
        self.assertEqual(base.params["params_temp"], 210.5)

    def test_fan_parsing(self) -> None:
        """Verify fan configuration string parsing and error conditions."""
        self.harness.file_config.sections["fans_valid"] = {
            "fans": "fan0, fan1:0.8"
        }
        cfg = self.harness.get_config_wrapper("fans_valid")
        obj = KambiumBaseClass(cfg)

        self.assertEqual(len(obj.fans), 2)
        self.assertEqual(obj.fans[0], ["fan0", 1.0])
        self.assertEqual(obj.fans[1], ["fan1", 0.8])

        # Invalid multiplier
        self.harness.file_config.sections["fans_bad_mult"] = {
            "fans": "fan0:bad_mult"
        }
        cfg_bad = self.harness.get_config_wrapper("fans_bad_mult")
        with self.assertRaises(Exception):
            KambiumBaseClass(cfg_bad)

        # Out of range multiplier
        self.harness.file_config.sections["fans_out_of_range"] = {
            "fans": "fan0:1.5"
        }
        cfg_oor = self.harness.get_config_wrapper("fans_out_of_range")
        with self.assertRaises(Exception):
            KambiumBaseClass(cfg_oor)

    def test_init_offset_seeds_without_error_and_preserves_saved(self) -> None:
        """Verify init_offset seeds missing offsets in one pass and keeps saved offsets without error."""
        self.harness.file_config.sections["kmb_tool 0"] = {
            "tool_number": "0",
            "toolchanger": "toolchanger",
            "init_offset": "10.0, 20.0, 30.0",
        }
        self.harness.file_config.sections["kmb_tool 1"] = {
            "tool_number": "1",
            "toolchanger": "toolchanger",
            "init_offset": "1.0, 2.0, 3.0",
        }
        kambium = self.harness.load_kambium_stack(num_tools=2)
        self.harness.connect_and_ready()

        tool0 = kambium.all_tools_by_number[0]
        tool1 = kambium.all_tools_by_number[1]
        self.assertEqual(tool0.offset, [10.0, 20.0, 30.0])
        self.assertEqual(tool1.offset, [1.0, 2.0, 3.0])
        self.assertEqual(tool0.persistent_state.get("offset"), [10.0, 20.0, 30.0])
        self.assertEqual(tool1.persistent_state.get("offset"), [1.0, 2.0, 3.0])

        # Simulate a newly calibrated offset saved for tool 0, then reconfigure
        self.harness.printer.gcode.responses.clear()
        tool0.persistent_state_set("offset", [99.0, 88.0, 77.0])
        tool0._state = tool0.StateType.NOT_CONFIGURED
        tool0.configure_inherited_params()
        self.assertEqual(tool0.offset, [99.0, 88.0, 77.0])
        self.assertEqual(tool0.persistent_state.get("offset"), [99.0, 88.0, 77.0])
        self.assertTrue(any(
            "WARNING" in msg and "Ignoring init_offset" in msg
            for msg in self.harness.printer.gcode.responses
        ))

    def test_offset_coordinates(self) -> None:
        """Verify coordinate offset list assignment."""
        obj = KambiumBaseClass(None)
        obj.offset = [10.5, -20.25, 5.0]
        self.assertEqual(obj.offset, [10.5, -20.25, 5.0])

    def test_gcode_template_cached_on_configure(self) -> None:
        """Verify G-code templates are compiled and cached during configure_inherited_params."""
        self.harness.file_config.sections["kmb_tool 0"] = {
            "tool_number": "0",
            "toolchanger": "toolchanger",
            "tool_select_gcode": "M117 Selecting {myself.name}",
        }
        kambium = self.harness.load_kambium_stack(num_tools=1)
        self.harness.connect_and_ready()
        tool = kambium.all_tools["0"]
        self.assertIn("_tool_select_gcode", tool._gcode_templates)
        self.assertIsNotNone(tool.gcode_macro)

    def test_run_gcode_template_executes_and_skips_empty(self) -> None:
        """Verify run_gcode_template executes cached templates and ad-hoc strings."""
        captured: list[str] = []
        self.harness.printer.gcode.register_command(
            "TEST_CAPTURE",
            lambda gcmd: captured.append(gcmd.get("MSG", "")),
        )
        self.harness.file_config.sections["kmb_tool 0"] = {
            "tool_number": "0",
            "toolchanger": "toolchanger",
            "tool_select_gcode": "TEST_CAPTURE MSG={myself.name}",
        }
        kambium = self.harness.load_kambium_stack(num_tools=1)
        self.harness.connect_and_ready()
        tool = kambium.all_tools["0"]

        # Cached attribute template
        self.assertTrue(tool.run_gcode_template("_tool_select_gcode"))
        self.assertEqual(captured, ["0"])

        # Empty attribute returns False without running script
        tool._on_tool_mount_gcode = "   "
        self.assertFalse(tool.run_gcode_template("_on_tool_mount_gcode"))
        self.assertEqual(captured, ["0"])

        # Ad-hoc string with custom context
        self.assertTrue(
            tool.run_gcode_template(
                gcode_str="TEST_CAPTURE MSG={myself.name}:{toolchanger.name}",
                myself=tool,
                toolchanger=tool.toolchanger,
            )
        )
        self.assertEqual(captured[-1], f"0:{tool.toolchanger.name}")

    def test_run_gcode_template_acquires_mutex_when_unheld(self) -> None:
        """Verify run_gcode_template uses run_script when G-code mutex is not held."""
        from unittest import mock

        kambium = self.harness.load_kambium_stack(num_tools=1)
        self.harness.connect_and_ready()
        tool0 = kambium.all_tools_by_number[0]
        tool0._tool_select_gcode = "M117 Test"
        tool0._compile_gcode_templates()

        fake_mutex = mock.Mock()
        fake_mutex.test.return_value = False
        with mock.patch.object(tool0.gcode, "get_mutex", return_value=fake_mutex, create=True), \
             mock.patch.object(tool0.gcode, "run_script") as mock_run_script:
            tool0.run_gcode_template(template_attr="_tool_select_gcode")
        mock_run_script.assert_called_once_with("M117 Test")

        fake_mutex.test.return_value = True
        template = tool0._gcode_templates["_tool_select_gcode"]
        with mock.patch.object(tool0.gcode, "get_mutex", return_value=fake_mutex, create=True), \
             mock.patch.object(template, "run_gcode_from_command") as mock_run_from_cmd:
            tool0.run_gcode_template(template_attr="_tool_select_gcode")
        self.assertEqual(mock_run_from_cmd.call_count, 1)


if __name__ == "__main__":
    unittest.main()
