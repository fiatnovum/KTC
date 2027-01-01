# Kambium - Tool Changer for Klipper
# Base classes and types for Kambium to inherit from.
# This file is part of the Kambium extension for the Klipper firmware.
# This should not import any other Kambium module but can be imported by any Kambium module.
#
# Copyright (C) 2024 Andrei Ignat <andrei@ignat.se>
# Copyright (C) 2026 Asher Edwards <asher@fiatnovum.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
#
from __future__ import annotations
import ast, typing, re
import cProfile, pstats, io
from enum import IntEnum, Enum

# Ensure sibling kmb_*.py modules resolve when loaded from klippy/plugins/
if __package__:
    import os as _os, sys as _sys
    _pkg = _sys.modules.get(__package__)
    _dir = _os.path.dirname(_os.path.realpath(__file__))
    if _pkg is not None and hasattr(_pkg, "__path__") and _dir not in _pkg.__path__:
        _pkg.__path__.append(_dir)

# Default heater delay constants (defined here so kmb_base imports no other Kambium module).
DEFAULT_HEATER_ACTIVE_TO_STANDBY_DELAY = 0.1
DEFAULT_HEATER_STANDBY_TO_POWERDOWN_DELAY = 600


# Only import these modules in Dev environment. Consult Dev_doc.md for more info.
if typing.TYPE_CHECKING:
    try:
        from klippy import configfile, gcode, klippy
        from klippy.extras import gcode_macro as klippy_gcode_macro
    except (ImportError, ValueError):
        from ...klipper.klippy import configfile, gcode, klippy
        from ...klipper.klippy.extras import gcode_macro as klippy_gcode_macro
    from . import kmb_heater, kmb_log, kmb_toolchanger, kmb_tool, kmb, kmb_persisting, kmb_safety

# Value of Unknown and None tools.
TOOL_NUMBERLESS_N = -3
TOOL_UNKNOWN_N = -2
TOOL_NONE_N = -1

# Parameters available for inheritance by all tools and their default values.
PARAMS_TO_INHERIT = {"_engage_gcode": "",
                     "_disengage_gcode": "",
                     "_init_gcode": "",
                     "_tool_select_gcode": "",
                     "_tool_deselect_gcode": "",
                     "force_deselect_when_parent_deselects": True,
                     "parent_must_be_selected_on_deselect": True,
                     "_heaters_config": "",
                     "fans": "",
                     "offset": [0.0, 0.0, 0.0],
                     "requires_axis_homed": "XYZ",
                     "_heater_active_to_standby_delay_in_config":
                         DEFAULT_HEATER_ACTIVE_TO_STANDBY_DELAY,
                     "_heater_standby_to_powerdown_delay_in_config":
                         DEFAULT_HEATER_STANDBY_TO_POWERDOWN_DELAY,
                     "prevent_toolchange_on_reboot_attached": True,
                     "verify_tool_pickup": True,
                     "verify_tool_dropoff": True,
                     "_on_tool_drop_gcode": "PAUSE",
                     "event_delay": 0.25,
                     "_on_reboot_tool_attached_gcode": "",
                     "on_reboot_tool_attached_delay": 2.0,
                     "_on_tool_change_error_gcode": "PAUSE",
                     "_on_set_active_tool_gcode": "",
                     "_on_tool_mount_gcode": "",
                     "_on_tool_dismount_gcode": "",
                     "apply_tool_offset": False,
                     }

# Inheritable parameters that hold G-code templates to compile and cache.
GCODE_TEMPLATE_PARAMS = (
    "_engage_gcode",
    "_disengage_gcode",
    "_init_gcode",
    "_tool_select_gcode",
    "_tool_deselect_gcode",
    "_on_tool_drop_gcode",
    "_on_reboot_tool_attached_gcode",
    "_on_tool_change_error_gcode",
    "_on_set_active_tool_gcode",
    "_on_tool_mount_gcode",
    "_on_tool_dismount_gcode",
)

class KambiumConfigurableEnum(Enum):
    @classmethod
    def get_value_from_configuration(cls, config: 'configfile.ConfigWrapper', value_name: str,
                                     default_name: typing.Optional[str] = None):
        val = typing.cast(str, config.get(value_name, default_name))  # type: ignore
        val = val.strip().upper()
        if val == "":
            raise ValueError(f"Value {value_name} not found in configuration.")
        if val not in cls.list_valid_values():
            raise ValueError(f"Value {val} not valid for {value_name}"
                                +f" in configuration for {config.get_name()}."
                + f"Valid values are: {cls.list_valid_values()}")
        return cls[val]

    @classmethod
    def list_valid_values(cls):
        return [str(name) for name in cls.__members__]

    def __str__(self):
        return f"'{self.name}'"

class KambiumBaseClass:
    """Base class for Kambium. Contains common methods and properties."""

    def __init__(self, config: "configfile.ConfigWrapper"): # type: ignore
        self.config = typing.cast('configfile.ConfigWrapper', config)
        self.name: str = ""

        #: To store performance data on startup for later logging.
        self.debug_init_profile:str = None    # type: ignore

        self.debug_with_profile: bool = False

        # Can contain "X", "Y", "Z" or a combination.
        self.requires_axis_homed: str = ""
        self._state = self.StateType.NOT_CONFIGURED

        self.force_deselect_when_parent_deselects: bool = None  # type: ignore
        self.parent_must_be_selected_on_deselect: bool = None  # type: ignore

        self.gcode_macro: typing.Optional['klippy_gcode_macro.PrinterGCodeMacro'] = None
        self._gcode_templates: dict[str, typing.Any] = {}

        # If this is a empty object then don't load the config.
        if config is None:
            return

        self.force_deselect_when_parent_deselects: bool = config.getboolean(
            "force_deselect_when_parent_deselects", None)  # type: ignore

        self.parent_must_be_selected_on_deselect: bool = config.getboolean(
            "parent_must_be_selected_on_deselect", None)  # type: ignore

        self.printer : 'klippy.Printer' = config.get_printer()
        self.reactor: 'klippy.reactor.Reactor' = self.printer.get_reactor()
        self.gcode = typing.cast('gcode.GCodeDispatch', self.printer.lookup_object("gcode"))
        self.log: 'kmb_log.KambiumLog' = None # type: ignore # We are loading it later.
        self._kambium: 'kmb.Kambium' = None # type: ignore # We are loading it later.

        self._state = self.StateType.NOT_CONFIGURED
        self.offset: list[float, float, float] = [0.0, 0.0, 0.0]

        self.params = self.get_params_dict_from_config(config)
        # Get inheritable parameters from the config.
        # Empty strings are NOT overwritten by the parent object in configure_inherited_params.
        # Must be set to None as standard.
        # Initalized to default values in Kambium as topmost parent.
        self._engage_gcode = config.get("engage_gcode", None)  # type: ignore
        self._disengage_gcode = config.get("disengage_gcode", None)  # type: ignore
        self._init_gcode = config.get("init_gcode", None)  # type: ignore
        self._tool_select_gcode = config.get("tool_select_gcode", None)     # type: ignore
        self._tool_deselect_gcode = config.get("tool_deselect_gcode", None) # type: ignore

        self._heaters_config: str = self.config.get("heater", None)    # type: ignore

        # Extended tool safety options
        self.tool_present_pin = config.get(
            "tool_present_pin",
            config.get("tool_present_sensor", None)
        )
        self.dock_pin = config.get(
            "dock_pin",
            config.get("dock_sensor", None)
        )
        self.prevent_toolchange_on_reboot_attached = config.getboolean(
            "prevent_toolchange_on_reboot_attached", None)
        self.verify_tool_pickup = config.getboolean(
            "verify_tool_pickup", None)
        self.verify_tool_dropoff = config.getboolean(
            "verify_tool_dropoff", None)
        self._on_tool_drop_gcode = config.get("on_tool_drop_gcode", None)
        self.event_delay = config.getfloat("event_delay", None, minval=0.0)
        self._on_reboot_tool_attached_gcode = config.get("on_reboot_tool_attached_gcode", None)
        self.on_reboot_tool_attached_delay = config.getfloat(
            "on_reboot_tool_attached_delay",
            config.getfloat("reboot_tool_attached_delay", None, minval=0.0),
            minval=0.0,
        )
        self._on_tool_change_error_gcode = config.get(
            "on_tool_change_error_gcode",
            config.get("failure_gcode", config.get("on_failure_gcode", None))
        )
        self._on_set_active_tool_gcode = config.get(
            "on_set_active_tool_gcode",
            config.get("set_active_tool_gcode", None),
        )
        self._on_tool_mount_gcode = config.get("on_tool_mount_gcode", None)
        self._on_tool_dismount_gcode = config.get("on_tool_dismount_gcode", None)
        self.apply_tool_offset: typing.Optional[bool] = config.getboolean(
            "apply_tool_offset", None
        )

        # Minimum time is 0.1 seconds. 0 disables the timer thus never changes the temperature.
        self._heater_active_to_standby_delay_in_config = self.config.getfloat(
            "heater_active_to_standby_delay", None, 0.1)    # type: ignore
        self._heater_standby_to_powerdown_delay_in_config = self.config.getfloat(
            "heater_standby_to_powerdown_delay", None, 0.1) # type: ignore

        # Fans are a list of lists with the first value being the name
        # of the fan and the second value being the speed scaling 0-1.
        f = typing.cast(str, self.config.get("fans", "")).replace(" ", "")
        self.fans = [x.split(":") for x in f.split(",")] if f != "" else []
        fan: list[typing.Any]
        for fan in self.fans:
            errmsg = ("Invalid fan speed scaling for" +
                      f" {self.config.get_name()}: {fan[0]}. " +
                      "Fan speed must be a float between 0 and 1.")
            if len(fan) == 1:
                fan.append(1.0)
            elif not self.is_float(fan[1]):
                raise config.error(errmsg)
            else:
                if fan[1] is not None:
                    fan[1] = float(fan[1])
            if fan[1] < 0 or fan[1] > 1:
                raise config.error(errmsg)
            if len(fan) != 2:
                raise config.error(f"Fan settings for {self.config.get_name()} are invalid.")

        # requires_axis_homed can contain "X", "Y", "Z" or a combination. Remove all other.
        self.requires_axis_homed: str = self.config.get(
            "requires_axis_homed", None)   # type: ignore
        if self.requires_axis_homed is not None and self.requires_axis_homed != "":
            self.requires_axis_homed = re.sub(r'[^XYZ]', '', self.requires_axis_homed.upper())

        # Initiating values are only red once and then saved to the persistent state and
        # must be removed from the config file to continue.
        self._initiating_config = {}
        # Offset as a list of 3 floats (local to this object).
        init: str = ""
        # Check first if the section exists in the configuration, get_prefix_options will fail otherwise.
        if config.has_section(config.get_name()):
            for init in config.get_prefix_options("init_"):
                init = init.strip().lower()
                if 'offset' in init:
                    try:
                        if init == "init_global_offset":
                            raise ValueError(
                                "init_global_offset has been removed. "
                                "Use init_offset on the default toolchanger instead."
                            )
                        elif init != "init_offset":
                            raise ValueError(
                                f"Invalid initializing option name {init} "
                                + f"for {self.config.get_name()}.")
                        v = typing.cast(str, config.get(init)).replace(" ", "")
                        if v:
                            vl = [float(x) for x in v.split(",")]
                            if len(vl) != 3:
                                raise ValueError(f"{init} must be a list of 3 floats.")
                            self._initiating_config[init[len("init_"):]] = vl
                    except Exception as e:
                        raise self.config.error(f"Invalid {init} for {self.config.get_name()}: {e}")

    def configure_inherited_params(self):
        '''Load inherited parameters from instances that this instance inherits from.
        This is called after all instances are loaded.'''
        # Ref. to the kmb_persisting object. Loaded by kmb_log.
        self._kambium_persistent: 'kmb_persisting.KambiumPersisting' = (  # type: ignore # pylint: disable=attribute-defined-outside-init
            self.printer.lookup_object("kmb_persisting")
        )

        # Check for circular inheritance.
        if self._state >= self.StateType.CONFIGURED:
            return
        elif self._state == self.StateType.CONFIGURING:
            raise ValueError("Can't configure inherited parameters while already configuring "
                             + self.config.get_name())
        # Ref. to kambium objects.
        self._kambium = typing.cast('kmb.Kambium', self.printer.lookup_object("kmb"))
        self.log = typing.cast('kmb_log.KambiumLog', self.printer.lookup_object(
            "kmb_log"))  # Load the log object.

        # Seed initiating offset values if not yet persisted.
        # Do not overwrite existing saved offsets or raise an error, so init_*
        # can remain in config and all missing init values are saved in one pass.
        if len(self._initiating_config) > 0:
            existing_state = self.persistent_state
            for key, value in self._initiating_config.items():
                if "offset" not in key:
                    continue
                saved_value = existing_state.get(key)
                if saved_value is None:
                    self.persistent_state_set(key, value)
                    self.log.always(
                        f"Kambium WARNING: Initialized {key} for {self.config.get_name()} "
                        f"to {value} from init_{key}. Remove init_{key} from config to silence this warning."
                    )
                else:
                    self.log.always(
                        f"Kambium WARNING: Ignoring init_{key} ({value}) for {self.config.get_name()}; "
                        f"using saved {key} ({saved_value}). Remove init_{key} from config to silence this warning."
                    )

        if self.debug_init_profile is not None:
            self.log.trace("Kambium startup profile: " + str(self.debug_init_profile))

        self._state = self.StateType.CONFIGURING

        # Get Offset from persistent storage
        self.offset = self.persistent_state.get("offset", [0.0, 0.0, 0.0])
        if self.offset is None:
            self.offset = [0.0, 0.0, 0.0]

        #  Set the parent object via subclass hook
        parent = self._inheritance_parent()

        if self != parent:
            # Set the parameters from the parent object if they are not set.
            for attr, _ in PARAMS_TO_INHERIT.items():
                if getattr(self, attr) is None:
                    setattr(self, attr, getattr(parent, attr))
            for v in parent.params: # type: ignore
                if v not in self.params:
                    self.params[v] = parent.params[v]   # type: ignore
        else:
            # For top kambium object initialize unused parameters.
            for attr, default_value in PARAMS_TO_INHERIT.items():
                if getattr(self, attr) is None:
                    setattr(self, attr, default_value)

        self.gcode_macro = typing.cast(
            'klippy_gcode_macro.PrinterGCodeMacro',
            self.printer.lookup_object("gcode_macro"),
        )
        self._compile_gcode_templates()

    def _compile_gcode_templates(self):
        """Compile and cache G-code templates for inherited template parameters."""
        if self.gcode_macro is None:
            self.gcode_macro = typing.cast(
                'klippy_gcode_macro.PrinterGCodeMacro',
                self.printer.lookup_object("gcode_macro"),
            )
        self._gcode_templates = {}
        for attr in GCODE_TEMPLATE_PARAMS:
            gcode_str = getattr(self, attr, None)
            if gcode_str and gcode_str.strip():
                self._gcode_templates[attr] = self.gcode_macro.load_template(
                    self.config, "", gcode_str
                )

    def has_gcode_template(self, template_attr: str) -> bool:
        """Return True if the named G-code template attribute is non-empty."""
        raw = getattr(self, template_attr, None)
        return bool(raw and raw.strip())

    def run_gcode_template(
        self,
        template_attr: typing.Optional[str] = None,
        gcode_str: typing.Optional[str] = None,
        myself: typing.Any = None,
        toolchanger: typing.Any = None,
        extra_context: typing.Optional[dict[str, typing.Any]] = None,
    ) -> bool:
        """Run a cached G-code template (by attribute name) or an ad-hoc gcode string.

        Returns True if a template was executed, False if empty or blank.
        """
        template = None
        if template_attr is not None:
            raw = getattr(self, template_attr, None)
            if not raw or not raw.strip():
                return False
            template = self._gcode_templates.get(template_attr)
            if template is None:
                if self.gcode_macro is None:
                    self.gcode_macro = typing.cast(
                        'klippy_gcode_macro.PrinterGCodeMacro',
                        self.printer.lookup_object("gcode_macro"),
                    )
                template = self.gcode_macro.load_template(self.config, "", raw)
                self._gcode_templates[template_attr] = template
        elif gcode_str is not None:
            if not gcode_str or not gcode_str.strip():
                return False
            if self.gcode_macro is None:
                self.gcode_macro = typing.cast(
                    'klippy_gcode_macro.PrinterGCodeMacro',
                    self.printer.lookup_object("gcode_macro"),
                )
            template = self.gcode_macro.load_template(self.config, "", gcode_str)
        else:
            return False

        context = template.create_template_context()
        target = myself if myself is not None else self
        if hasattr(target, "get_status"):
            context["myself"] = target.get_status()
        if toolchanger is not None and hasattr(toolchanger, "get_status"):
            context["toolchanger"] = toolchanger.get_status()
        if self._kambium is not None and hasattr(self._kambium, "get_status"):
            context["kmb"] = self._kambium.get_status()
        context["STATE_TYPE"] = self.StateType
        if extra_context:
            context.update(extra_context)
        mutex = self.gcode.get_mutex() if hasattr(self.gcode, "get_mutex") else None
        if mutex is not None and not mutex.test():
            self.gcode.run_script(template.render(context))
        else:
            template.run_gcode_from_command(context)
        return True

    @staticmethod
    def get_params_dict_from_config(config: 'configfile.ConfigWrapper'):
        """Get a dict of atributes starting with params_ from the config."""
        result = {}

        if config is None or not config.has_section(config.get_name()):
            return result

        # Get all options that start with "params_" and add them to the result dict.
        for option in config.get_prefix_options("params_"):
            try:
                value : str = config.get(option)
                # Boolean:
                if value.lower().strip() in ("true", "false"):
                    result[option] = config.getboolean(option)
                # Integer:
                elif value.replace("-", "").replace(" ", "").isdigit():
                    result[option] = config.getint(option)
                # Float:
                elif value.replace(".", "").replace("-", "").replace(" ", "").isdigit():
                    result[option] = config.getfloat(option)
                # List of Integers:
                elif value.replace("-", "").replace(" ", "").replace(",", "").isdigit():
                    result[option] = [int(x) for x in value.split(",")]
                # List of Floats:
                elif value.replace(".", "").replace("-", "").replace(
                    " ", "").replace(",", "").isdigit():
                    result[option] = [float(x) for x in value.split(",")]
                # String with quotes:
                elif value.startswith('"') and value.endswith('"'):
                    result[option] = ast.literal_eval(value)
                # String with single quotes:
                elif value.startswith("'") and value.endswith("'"):
                    result[option] = ast.literal_eval(value)
                # Check if it is a valid String:
                else:
                    result[option] = ast.literal_eval('"' + value + '"')
            except ValueError as e:
                raise config.error(
                    "Option '%s' in section '%s' is not a valid literal: %s."
                    % (option, config.get_name(), e)
                )
        return result

    class StateType(IntEnum, KambiumConfigurableEnum):
        """Constants for the status of the toolchanger.
        Using dataclasses to allow for easy traversal of the values."""
        ERROR= -50              # Toolchanger or tool is in error state.
        DROPPED = -40           # Tool was dropped unexpectedly.
        NOT_CONFIGURED = -12    # Toolchanger or tool is not configured.
        CONFIGURING = -11       # Toolchanger or tool is configuring.
        CONFIGURED = -10        # Toolchanger or tool is configured but not initialized.
        UNINITIALIZED = -2      # Toolchanger or tool is uninitialized.
        INITIALIZING = -1       # Toolchanger or tool is initializing.
        INITIALIZED = 0         # Toolchanger or tool is initialized but not ready.
        READY = 1               # Toolchanger or tool is ready to be used.
        CHANGING = 2            # Toolchanger or tool is changing tool.
        ENGAGING = 3            # Toolchanger is engaging.
        SELECTING = 3           # Tool is selecting.
        DISENGAGING = 4         # Toolchanger or tool is disengaging.
        DESELECTING = 4         # Tool is deselecting.
        ENGAGED = 5             # Tollchanger or tool is engaged.
        SELECTED = 5            # Tool is selected.
        ACTIVE = 10             # Tool is active as main engaged tool for kambium.

        @classmethod
        def list_valid_values(cls):
            return [name for name, _ in cls.__members__]

        def __str__(self):
            return f'{self.name}'

    @property
    def state(self):
        return self._state
    @state.setter
    def state(self, value):
        try:
            self._state = self.StateType[str(value).upper()]
        except KeyError as e:
            raise ValueError("Invalid state value: " + str(value)) from e


    def _inheritance_parent(self):
        """Return the parent object to inherit configuration parameters from."""
        return self

    def _ensure_persistent(self):
        if getattr(self, "_kambium_persistent", None) is None:
            self._kambium_persistent: 'kmb_persisting.KambiumPersisting' = (  # type: ignore # pylint: disable=attribute-defined-outside-init
                self.printer.lookup_object("kmb_persisting")
            )

    @property
    def persistent_state(self) -> dict:
        '''Return a copy of the persistent state from file.
        Is initialized inside _handle_connect.
        Use persistent_state_set to set the state.'''
        self._ensure_persistent()
        c = self._get_type_for_persistent_state()
        v: dict = self._kambium_persistent.get_section("State")
        return v.get(c, {})

    def persistent_state_set(self, key: str, value: typing.Any):
        '''Set the persistent state for the object. Use persistent_state to get the state.'''
        self._ensure_persistent()
        c = self._get_type_for_persistent_state()

        state: dict = self._kambium_persistent.get_section("State").get(c, {})
        state[key] = value

        self._kambium_persistent.save_value(c, state, "State", True)

    def _get_type_for_persistent_state(self) -> str:
        return "kmb"

    def set_offset(self, offset: list[float]):
        """Update and persist this object's local XYZ offset."""
        self.offset = list(offset)
        self.persistent_state_set("offset", list(self.offset))

    @staticmethod
    def is_float(value: str) -> bool:
        try:
            float(value)
            return True
        except ValueError:
            return False

    @staticmethod
    def parse_bool(value: str) -> bool:
        if value.isnumeric():
            return bool(int(value))
        return value.strip().lower() in ("true", "1", "yes")

    def run_with_profile(self, method, *args, **kwargs):
        '''Run a profile on a method. Used for debugging.'''
        if not getattr(self, "debug_with_profile", False):
            method(*args, **kwargs)
            return
        pr = cProfile.Profile()
        pr.enable()
        method(*args, **kwargs)
        pr.disable()
        s = io.StringIO()
        ps = pstats.Stats(pr, stream=s).sort_stats('cumulative')
        ps.print_stats()
        stats_string = s.getvalue()
        s.close()

        # Trim to 20 lines.
        carriage_return_count = stats_string.count('\n')
        if carriage_return_count >= 20:
            index = -1
            for _ in range(20):
                index = stats_string.find('\n', index + 1)
            # index now contains the index of the 10th carriage return
        else:
            index = len(stats_string) - 1

        self.log.trace(
            f"Performance profile for {method.__name__}:\n" + stats_string[:index])

class KambiumBaseChangerClass(KambiumBaseClass):
    '''Base class for toolchangers. Contains common methods and properties.'''
    def __init__(self, config: 'configfile.ConfigWrapper'):
        super().__init__(config)
        self.name: str = str(config.get_name()).split(" ", 1)[1]
        # The parent tool of the toolchanger if it is not default changer.
        self.parent_tool: 'kmb_tool.KambiumTool' = None # type: ignore
        # self.selected_tool = KambiumConstantsClass.TOOL_NONE
        self.tools: dict[str, 'kmb_tool.KambiumTool'] = {}
        self._engage_gcode_template: klippy_gcode_macro.GCodeMacro = None # type: ignore
        self._disengage_gcode_template: klippy_gcode_macro.GCodeMacro = None # type: ignore
        self.safety: 'kmb_safety.KambiumSafety' = None # type: ignore

    def _inheritance_parent(self):
        if self.parent_tool is not None:
            return self.parent_tool
        return typing.cast('kmb.Kambium', self.printer.lookup_object("kmb"))

    def _get_type_for_persistent_state(self) -> str:
        return "kmb_toolchanger_" + self.name.lower()

    def get_root_toolchanger(self) -> 'KambiumBaseChangerClass':
        """Walk parent_tool links upward and return the root toolchanger for this platform."""
        node: 'KambiumBaseChangerClass' = self
        visited: set[int] = set()
        while node.parent_tool is not None:
            if id(node) in visited:
                raise ValueError(f"Cycle detected in toolchanger hierarchy at '{node.name}'.")
            visited.add(id(node))
            parent_tc = node.parent_tool.toolchanger
            if parent_tc is None:
                break
            node = parent_tc
        return node

    def get_tool_chain(self) -> list['KambiumBaseToolClass']:
        """Return the ancestor tool chain from root down to parent_tool (empty for root)."""
        if self.parent_tool is None:
            return []
        return self.parent_tool.get_tool_chain()

    def is_primary_platform(self) -> bool:
        """Return True if this toolchanger belongs to the primary (default) root platform."""
        kambium = self._kambium
        if kambium is None or kambium.default_toolchanger is None:
            return True
        return self.get_root_toolchanger() == kambium.default_toolchanger

class KambiumBaseToolClass(KambiumBaseClass):
    '''Base class for tools. Contains common methods and properties.'''
    def __init__(self, config: "configfile.ConfigWrapper",
                 name: str = "", number: int = TOOL_NUMBERLESS_N):
        super().__init__(config)

        self.name = name        # Override the name in case it is supplied.
        self.number = number
        # Is overridden by the tool object.
        self._toolchanger: 'kmb_toolchanger.KambiumToolchanger' = None   # type: ignore
        self.toolchanger: 'kmb_toolchanger.KambiumToolchanger' = self._toolchanger # type: ignore
        self.extruder: typing.Optional['kmb_heater.KambiumToolExtruder'] = None
        self.tool_present_sensor: typing.Optional['kmb_safety.KambiumSwitchSensor'] = None
        self.dock_sensor: typing.Optional['kmb_safety.KambiumSwitchSensor'] = None

    def _inheritance_parent(self):
        return self.toolchanger

    def _get_type_for_persistent_state(self) -> str:
        return "kmb_tool_" + self.name.lower()

    def get_root_toolchanger(self) -> typing.Optional['kmb_toolchanger.KambiumToolchanger']:
        """Return the root toolchanger for this tool's platform, or None if unattached."""
        if self.toolchanger is None:
            return None
        return self.toolchanger.get_root_toolchanger()

    def get_tool_chain(self) -> list['KambiumBaseToolClass']:
        """Return the tool chain from the root platform tool down to self."""
        if self in KambiumConstantsClass.INVALID_TOOLS:
            return []
        chain: list['KambiumBaseToolClass'] = []
        visited: set[int] = set()
        node: typing.Optional['KambiumBaseToolClass'] = self
        while node is not None and node not in KambiumConstantsClass.INVALID_TOOLS:
            if id(node) in visited:
                raise ValueError(f"Cycle detected in tool hierarchy at '{node.name}'.")
            visited.add(id(node))
            chain.append(node)
            tc = node.toolchanger
            node = tc.parent_tool if tc is not None else None
        chain.reverse()
        return chain

    @KambiumBaseClass.state.setter
    def state(self, value):
        '''Set state of the tool. Cross-element state transitions are performed
        explicitly by lifecycle and safety methods, not by this setter.'''
        super(KambiumBaseToolClass, type(self)).state.fset(self, value) # type: ignore

        # TOOL_UNKNOWN and TOOL_NONE has no _kambium object.
        if self in KambiumConstantsClass.INVALID_TOOLS:
            return

        if self._state == self.StateType.ERROR and self.log is not None:
            self.log.always("Kambium Tool %s is now in error state." % self.name)
        elif self._state == self.StateType.DROPPED and self.log is not None:
            self.log.always("Kambium Tool %s is now in dropped state." % self.name)

    def select(self, final_selected=False):
        pass

    def deselect(self):
        pass

class KambiumConstantsClass:
    '''Constants for Kambium. These are to be inherited by other classes.
    '''
    # Value of Unknown and None tools are set in module scope.
    TOOL_NUMBERLESS_N = TOOL_NUMBERLESS_N
    TOOL_UNKNOWN_N = TOOL_UNKNOWN_N
    TOOL_NONE_N = TOOL_NONE_N
    TOOL_UNKNOWN = typing.cast(
        'kmb_tool.KambiumTool',
        KambiumBaseToolClass(name="tool_unknown",
                         number=TOOL_UNKNOWN_N,
                         config = None))   # type: ignore
    TOOL_NONE = typing.cast(
        'kmb_tool.KambiumTool',
        KambiumBaseToolClass(name="tool_none",
                         number=TOOL_NONE_N,
                         config = None))         # type: ignore
    INVALID_TOOLS = (TOOL_UNKNOWN, TOOL_NONE, None)


KambiumConstantsClass.TOOL_NONE.state = KambiumBaseClass.StateType.CONFIGURED
KambiumConstantsClass.TOOL_UNKNOWN.state = KambiumBaseClass.StateType.CONFIGURED
