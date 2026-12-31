# Unit tests for kmb_toolchanger.py
#
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase
from klippy.extras.kmb_toolchanger import KambiumToolchanger


class TestKambiumToolchanger(KambiumTestCase):
    """Test suite for toolchanger initialization, engage/disengage, and tool management."""

    def setUp(self) -> None:
        super().setUp()
        self.kambium = self.harness.load_kambium_stack(num_tools=2, has_heaters=False)
        self.harness.connect_and_ready()
        self.tc: KambiumToolchanger = self.kambium.default_toolchanger

    def test_toolchanger_initial_properties(self) -> None:
        """Verify toolchanger name, init modes, and tools registration."""
        self.assertEqual(self.tc.name, "toolchanger")
        self.assertEqual(self.tc.init_mode, KambiumToolchanger.InitModeType.MANUAL)
        self.assertEqual(self.tc.init_order, KambiumToolchanger.InitOrderType.INDEPENDENT)
        self.assertIn("0", self.tc.tools)
        self.assertIn("1", self.tc.tools)

    def test_engage_and_disengage(self) -> None:
        """Verify engage and disengage state transitions."""
        # Ready -> Engage -> Engaged
        self.tc.state = self.tc.StateType.READY
        self.tc.engage()
        self.assertEqual(self.tc.state, self.tc.StateType.ENGAGED)

        # Engaged -> Disengage -> Ready
        self.tc.disengage()
        self.assertEqual(self.tc.state, self.tc.StateType.READY)

    def test_initialize_from_configured(self) -> None:
        """Verify toolchanger initialization moves from CONFIGURED to READY."""
        self.tc.state = self.tc.StateType.CONFIGURED
        self.tc.initialize()
        self.assertEqual(self.tc.state, self.tc.StateType.READY)

    def test_invalid_parent_tool_check(self) -> None:
        """Verify non-existent parent_tool raises config error."""
        self.harness.file_config.sections["kmb_toolchanger bad_tc"] = {
            "parent_tool": "non_existent_tool",
        }
        cfg = self.harness.get_config_wrapper("kmb_toolchanger bad_tc")
        with self.assertRaises(Exception):
            KambiumToolchanger(cfg)

    def test_tc_macros_auto_transition_and_respect_propagate_flag(self) -> None:
        """Verify initialize/engage/disengage auto-transition when propagate_state is True."""
        self.tc._init_gcode = "M117 Init no state"
        self.tc._engage_gcode = "M117 Engage no state"
        self.tc._disengage_gcode = "M117 Disengage no state"
        self.tc._compile_gcode_templates()

        self.tc.state = self.tc.StateType.CONFIGURED
        self.tc.initialize()
        self.assertEqual(self.tc.state, self.tc.StateType.READY)

        self.tc.engage()
        self.assertEqual(self.tc.state, self.tc.StateType.ENGAGED)

        self.tc.disengage()
        self.assertEqual(self.tc.state, self.tc.StateType.READY)

        # With propagate_state=False, missing KMB_SET_STATE raises
        self.kambium.propagate_state = False
        with self.assertRaises(Exception):
            self.tc.engage()
        self.tc.state = self.tc.StateType.ENGAGED
        with self.assertRaises(Exception):
            self.tc.disengage()


if __name__ == "__main__":
    unittest.main()
