# Unit tests for kmb_persisting.py
#
#
# This file may be distributed under the terms of the GNU GPLv3 license.

from __future__ import annotations
import os
import unittest

from tests.harness import KambiumTestCase
from klippy.extras.kmb_persisting import KambiumPersisting


class TestKambiumPersisting(KambiumTestCase):
    """Test suite for persistent storage I/O and batch saving."""

    def setUp(self) -> None:
        super().setUp()
        self.var_path = os.path.join(self.harness.temp_dir, "test_variables.cfg")
        self.harness.file_config.sections["kmb_persisting"] = {
            "filename": self.var_path,
        }
        self.cfg = self.harness.get_config_wrapper("kmb_persisting")
        self.persisting = KambiumPersisting(self.cfg)

    def test_file_creation(self) -> None:
        """Verify variables file is created if it does not exist."""
        self.assertTrue(os.path.exists(self.var_path))

    def test_save_and_load_variables(self) -> None:
        """Verify variable saving, file writing, and reloading."""
        self.persisting.save_variable("test_str", "'hello'")
        self.persisting.save_variable("test_int", "42")
        self.persisting.save_variable("test_list", "[1.0, 2.0, 3.0]")

        self.assertTrue(self.persisting.ready_to_save)

        # Trigger timer write event
        self.persisting._save_changes_timer_event(self.harness.printer.reactor.monotonic())
        self.assertFalse(self.persisting.ready_to_save)

        # Create new instance to reload from file
        reloaded = KambiumPersisting(self.cfg)
        vars_sec = reloaded.content.get("Variables", {})
        self.assertEqual(vars_sec.get("test_str"), "hello")
        self.assertEqual(vars_sec.get("test_int"), 42)
        self.assertEqual(vars_sec.get("test_list"), [1.0, 2.0, 3.0])

    def test_delayed_timer_save(self) -> None:
        """Verify that changes are automatically written after timer delay."""
        self.persisting.save_variable("deferred_key", "'deferred_value'")
        self.assertTrue(self.persisting.ready_to_save)

        # Advance reactor time past save delay (10s)
        self.harness.advance_time(10.5)

        self.assertFalse(self.persisting.ready_to_save)

        # Verify on-disk file has been updated
        reloaded = KambiumPersisting(self.cfg)
        vars_sec = reloaded.content.get("Variables", {})
        self.assertEqual(vars_sec.get("deferred_key"), "deferred_value")

    def test_disconnect(self) -> None:
        """Verify timer is stopped and pending writes are flushed on disconnect."""
        self.persisting.save_variable("disconnect_key", "'flushed_value'")
        self.assertTrue(self.persisting.ready_to_save)

        self.harness.printer.send_event("klippy:disconnect")

        timer_handle = self.persisting.timer_save
        self.assertEqual(timer_handle.waketime, self.harness.printer.reactor.NEVER)
        self.assertFalse(self.persisting.ready_to_save)

        reloaded = KambiumPersisting(self.cfg)
        self.assertEqual(
            reloaded.content.get("Variables", {}).get("disconnect_key"),
            "flushed_value",
        )

    def test_save_value_native_objects(self) -> None:
        """Verify save_value stores native Python objects without literal parsing."""
        state = {"offset": [1.0, -0.5, 0.25], "enabled": True, "name": "T0"}
        self.persisting.save_value("kmb_tool_t0", state, section="State", force_save=True)

        self.assertEqual(self.persisting.content["State"]["kmb_tool_t0"], state)
        self.assertFalse(self.persisting.ready_to_save)

        reloaded = KambiumPersisting(self.cfg)
        self.assertEqual(reloaded.content.get("State", {}).get("kmb_tool_t0"), state)

    def test_atomic_write_replaces_via_temp_file(self) -> None:
        """Verify saves write via a temp file and os.replace without leaving temp files."""
        from unittest import mock

        self.persisting.save_value("atomic_key", {"count": 1})
        with mock.patch("klippy.extras.kmb_persisting.os.replace", wraps=os.replace) as mock_replace:
            self.persisting.force_save()

        self.assertEqual(mock_replace.call_count, 1)
        src_path, dst_path = mock_replace.call_args.args
        self.assertNotEqual(src_path, dst_path)
        self.assertEqual(dst_path, self.var_path)
        self.assertFalse(os.path.exists(src_path))
        leftover_tmp = [f for f in os.listdir(self.harness.temp_dir) if f.startswith(".kambium_vars_")]
        self.assertEqual(leftover_tmp, [])

    def test_default_filename_relative_to_config_dir(self) -> None:
        """Verify omitted filename resolves to <config_dir>/kambium_variables.cfg."""
        config_dir = os.path.join(self.harness.temp_dir, "custom_config")
        os.makedirs(config_dir, exist_ok=True)
        self.harness.printer.start_args["config_file"] = os.path.join(config_dir, "printer.cfg")
        self.harness.file_config.sections["kmb_persisting"] = {}
        cfg = self.harness.get_config_wrapper("kmb_persisting")

        persisting = KambiumPersisting(cfg)
        expected_path = os.path.join(config_dir, "kambium_variables.cfg")
        self.assertEqual(persisting.filename, expected_path)
        self.assertTrue(os.path.exists(expected_path))

    def test_relative_filename_creates_subdirectory(self) -> None:
        """Verify relative filename resolves under config dir and creates parent directories."""
        config_dir = os.path.join(self.harness.temp_dir, "printer_cfg")
        self.harness.printer.start_args["config_file"] = os.path.join(config_dir, "printer.cfg")
        self.harness.file_config.sections["kmb_persisting"] = {
            "filename": "kambium/vars.cfg",
        }
        cfg = self.harness.get_config_wrapper("kmb_persisting")

        persisting = KambiumPersisting(cfg)
        expected_path = os.path.join(config_dir, "kambium", "vars.cfg")
        self.assertEqual(persisting.filename, expected_path)
        self.assertTrue(os.path.exists(expected_path))

    def test_relative_filename_errors_without_config_file(self) -> None:
        """Verify relative filename raises a config error when config_file start arg is missing."""
        self.harness.printer.start_args.pop("config_file", None)
        self.harness.file_config.sections["kmb_persisting"] = {}
        cfg = self.harness.get_config_wrapper("kmb_persisting")

        with self.assertRaises(Exception) as ctx:
            KambiumPersisting(cfg)
        self.assertIn("config_file", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
