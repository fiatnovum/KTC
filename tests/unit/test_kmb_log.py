# Unit tests for kmb_log.py
#
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import unittest

from tests.harness import KambiumTestCase
from klippy.extras.kmb_log import (
    KambiumLog,
    ToolStatisticsClass,
    ChangerStatisticsClass,
)


class TestKambiumLog(KambiumTestCase):
    """Test suite for logging filters, levels, statistics, and reporting."""

    def setUp(self) -> None:
        super().setUp()
        self.printer = self.harness.printer
        self.harness.file_config.sections["kmb_log"] = {
            "log_level": "2",  # DEBUG level
            "logfile_level": "-1",  # No background queue thread needed for test
        }
        self.cfg = self.harness.get_config_wrapper("kmb_log")
        self.log = KambiumLog(self.cfg)
        self.printer.add_object("kmb_log", self.log)

    def test_log_level_filtering(self) -> None:
        """Verify that log methods output according to log_level threshold."""
        self.printer.gcode.responses.clear()

        self.log.trace("Test Trace Message")
        self.assertFalse(any("Test Trace Message" in r for r in self.printer.gcode.responses))

        self.log.debug("Test Debug Message")
        self.assertTrue(any("Test Debug Message" in r for r in self.printer.gcode.responses))

        self.log.info("Test Info Message")
        self.assertTrue(any("Test Info Message" in r for r in self.printer.gcode.responses))

        self.log.always("Test Always Message")
        self.assertTrue(any("Test Always Message" in r for r in self.printer.gcode.responses))

    def test_cmd_set_log_level(self) -> None:
        """Verify KMB_SET_LOG_LEVEL command updates log thresholds."""
        from klippy.gcode import GCodeCommand

        # Change level to 0 (off)
        gcmd = GCodeCommand("KMB_SET_LOG_LEVEL", {"LEVEL": "0"}, self.printer.gcode)
        self.log.cmd_KMB_SET_LOG_LEVEL(gcmd)
        self.assertEqual(self.log.log_level, 0)

        self.printer.gcode.responses.clear()
        self.log.info("Hidden message")
        self.assertFalse(any("Hidden message" in r for r in self.printer.gcode.responses))

        # Change level to 3 (TRACE)
        gcmd3 = GCodeCommand("KMB_SET_LOG_LEVEL", {"LEVEL": "3"}, self.printer.gcode)
        self.log.cmd_KMB_SET_LOG_LEVEL(gcmd3)
        self.assertEqual(self.log.log_level, 3)

        self.log.trace("Visible trace")
        self.assertTrue(any("Visible trace" in r for r in self.printer.gcode.responses))

    def test_tool_and_changer_statistics(self) -> None:
        """Verify tracking of tool and changer usage counts."""
        tool_stat = ToolStatisticsClass()
        self.assertEqual(tool_stat.selects_completed, 0)
        tool_stat.selects_completed += 1
        self.assertEqual(tool_stat.selects_completed, 1)

        tc_stat = ChangerStatisticsClass()
        self.assertEqual(tc_stat.engages, 0)
        tc_stat.engages += 5
        self.assertEqual(tc_stat.engages, 5)

    def test_reset_statistics(self) -> None:
        """Verify resetting session and print statistics snapshots."""
        self.log.changer_stats["default"] = ChangerStatisticsClass()
        self.log.changer_stats["default"].engages = 10
        self.log.print_changer_stats["default"] = ChangerStatisticsClass()
        self.log.print_changer_stats["default"].engages = 0

        # Reset print stats snapshots current changer_stats
        from klippy.gcode import GCodeCommand
        gcmd = GCodeCommand("KMB_RESET_PRINT_STATS", {}, self.printer.gcode)
        self.log.cmd_KMB_RESET_PRINT_STATS(gcmd)
        self.assertEqual(self.log.print_changer_stats["default"].engages, 10)

    def test_increase_tool_time_diff_accumulates_time(self) -> None:
        """Verify _increase_tool_time_diff writes updated elapsed time back to tool_stats."""
        from types import SimpleNamespace
        from unittest.mock import patch

        tool = SimpleNamespace(name="0")
        self.log.tool_stats["0"] = ToolStatisticsClass()
        self.log.tool_stats["0"].start_time_selected = 100
        self.log.tool_stats["0"].time_selected = 5.0

        with patch("klippy.extras.kmb_log.time.time", return_value=112.5):
            self.log._increase_tool_time_diff(tool, "time_selected")

        self.assertEqual(self.log.tool_stats["0"].time_selected, 17.5)
        self.assertEqual(self.log.tool_stats["0"].start_time_selected, 0)


if __name__ == "__main__":
    unittest.main()
