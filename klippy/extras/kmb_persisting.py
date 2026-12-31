# Kambium - Tool Changer for Klipper
# Persistent storage of variables for the Kambium
#
# Copyright (C) 2024 Andrei Ignat <andrei@ignat.se>
# Copyright (C) 2026 Asher Edwards <asher@fiatnovum.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
#

# This is based on the Klipper save_variables.py to be able to
# save variables from Kambium inddependent of other plugins.
# Using the default save_variables.py will cause conflicts when
# other plugins such as HappyHare tries to reference the file again.
# This will use a different filename to avoid this incompatibility.
#
# This module will also only save the variables when needed and no more.
# This is to avoid excessive writes to the SD card and overhaed on the system.

import os, os.path, ast, configparser, copy, tempfile, typing

# Only import these modules in Dev environment. Consult Dev_doc.md for more info.
if typing.TYPE_CHECKING:
    try:
        from klippy import configfile, klippy, reactor
    except (ImportError, ValueError):
        from ...klipper.klippy import configfile
        from ...klipper.klippy import klippy, reactor
    from . import kmb_log

# Constant values moved here to avoid circular imports
KAMBIUM_SAVE_VARIABLES_FILENAME = "kambium_variables.cfg"
KAMBIUM_SAVE_VARIABLES_DELAY = 10

class KambiumPersisting:
    def __init__(self, config: 'configfile.ConfigWrapper'):
        self.printer : 'klippy.Printer' = config.get_printer()
        self.reactor: 'reactor.Reactor' = self.printer.get_reactor()
        self.log = typing.cast('kmb_log.KambiumLog', self.printer.load_object(
            config, "kmb_log"
        ))

        raw_filename = os.path.expanduser(config.get("filename", KAMBIUM_SAVE_VARIABLES_FILENAME))
        if os.path.isabs(raw_filename):
            self.filename = raw_filename
        else:
            config_file = self.printer.get_start_args().get("config_file")
            if not config_file:
                raise config.error(
                    "Unable to resolve relative kmb_persisting filename '%s': "
                    "Klipper start_args['config_file'] is not set." % (raw_filename,)
                )
            config_dir = os.path.dirname(os.path.abspath(config_file))
            self.filename = os.path.join(config_dir, raw_filename)

        self.content = {}
        self.ready_to_save = False

        # Set up timer to only save values when needed
        # and no more than once every 10 seconds to allow for
        # multiple changes and avoid excessive writes
        self.timer_save = self.reactor.register_timer(
            self._save_changes_timer_event,
            self.reactor.monotonic() + (KAMBIUM_SAVE_VARIABLES_DELAY),
        )
        self.printer.register_event_handler("klippy:disconnect", self.disconnect)

        try:
            target_dir = os.path.dirname(os.path.abspath(self.filename))
            if target_dir:
                os.makedirs(target_dir, exist_ok=True)
            if not os.path.exists(self.filename):
                open(self.filename, "w", encoding="utf-8").close()
            self.load_content()
        except Exception as e:
            raise e.with_traceback(e.__traceback__)

    # Cancel the timer and flush any pending writes when Klipper shuts down
    def disconnect(self):
        self.reactor.update_timer(self.timer_save, self.reactor.NEVER)
        if self.ready_to_save:
            self.force_save()

    def load_content(self):
        sections = {}
        varfile = configparser.ConfigParser()
        try:
            varfile.read(self.filename)
            # Load variables for each section
            for section in varfile.sections():
                sections[section] = {}
                for name, val in varfile.items(section):
                    sections[section][name] = ast.literal_eval(val)
        except Exception as e:
            msg = "Unable to parse existing Kambium variable file: %s" % (self.filename,)
            raise Exception(msg) from e
        self.content = sections

    def save_value(self, varname: str, value: typing.Any, section: str = "Variables",
                   force_save: bool = False):
        if section not in self.content:
            self.content[section] = {}

        self.content[section][varname] = value
        self.ready_to_save = True

        if force_save:
            self.force_save()

    def save_variable(self, varname: str, value: str, section: str = "Variables",
                      force_save: bool = False):
        try:
            parsed_value = ast.literal_eval(value)
        except ValueError as e:
            raise Exception("Unable to parse '%s' as a literal: %s" % (value, e)) from e

        self.save_value(varname, parsed_value, section, force_save)

    def force_save(self):
        self.ready_to_save = True
        self._save_changes_timer_event(self.reactor.monotonic())

    def _save_changes_timer_event(self, eventtime):
        try:
            if self.ready_to_save:
                self.ready_to_save = False

                # Write file atomically via temp file + os.replace()
                varfile = configparser.ConfigParser()
                for section, variables in sorted(self.content.items()):
                    varfile.add_section(section)
                    for name, val in sorted(variables.items()):
                        varfile.set(section, name, repr(val))

                target_dir = os.path.dirname(os.path.abspath(self.filename))
                fd, tmp_path = tempfile.mkstemp(prefix=".kambium_vars_", dir=target_dir)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as f:
                        varfile.write(f)
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp_path, self.filename)
                except Exception:
                    if os.path.exists(tmp_path):
                        os.unlink(tmp_path)
                    raise
        except Exception as e:
            self.log.debug("_save_changes_timer_event:Exception: %s" % (str(e)))
            raise e.with_traceback(e.__traceback__)
        nextwake = eventtime + KAMBIUM_SAVE_VARIABLES_DELAY
        return nextwake

    def get_section(self, section: str) -> dict:
        """Return a deep copy of a persisted section dictionary."""
        return copy.deepcopy(self.content.get(section, {}))

    def get_status(self, eventtime=None):   # pylint: disable=unused-argument
        status = {
            "content": copy.deepcopy(self.content),
        }
        return status


def load_config(config):
    return KambiumPersisting(config)
