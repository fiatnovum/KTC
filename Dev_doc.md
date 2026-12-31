# Development doc for Kambium

## Setting up enviroment.
Kambium includes PEP 484 type stub interfaces (`typings/klippy/*.pyi`), so external Klipper source is NOT required for typing or IDE autocompletion. Standard Python IDE type checkers (Pyright, Pylance, Mypy) work out of the box with `stubPath: "typings"`. Run tests with `python3 run_tests.py`.

## Why so many classes?
> Using inherited classes from Kambium code can use the BaseClass for typechecks and not cross import.
> This minimizes risk for circular imports.
>
> Each class can import kmb and kambium can not import them inside the init().
> The classes should not import or load eachother inside the init()

## Load paths
### Minimum configuration load path:
Minimum configuration would be one tool declared.

- The tool loads kambium in it's init.
- kambium loads kambium_persistent at init.
- kambium_persistent loads log at init.
- kambium_persistent loads persistent data from file at init.
- kmb_config_default_toolchanger adds default_toolchanger
- kmb_config_default_toolchanger adds the toolchanger to kmb.toolchangers
- kambium._config_tools adds the tool(s) to kmb.default_toolchanger.tools
- kambium._config_tools adds the tool(s) to kambium.all_toolls

1- (Run configure_inherited_params recursevly)
    1- Run on kambium
        2- Run on default_toolchanger
        3- Make a dictionary of tools that are toolchanger parents.
        3- Run on first tool of default_toolchanger
            4- Run on first toolchanger having the above tool as parent from (3)
            4b- Run on next
        3b- Run on next
All obj having ran configure_inherited_params get state=configured.

## SELECT
- If no tool is selected then just select
- If active tool needs deselecting, deselect.
- Check if toolchanger on same level has a tool selected
    - Check if tool needs force deselect.
- Check if toolchanger over this needs deselecting

- If tool on same changer is selected deselect first.
- If active tool is on changer under a sibling
- If active tool is on changer 


## Tool Heaters
When a tool has a heater it checks if a heater obj exists for it in kambium.all_heaters[]
If it exists, then link to it.
If it does not exist, create with own timers. Own object.
When selecting tool, check if heater changes.
- Setting state
    - State is set on tool.extruder.
        - For each heater it sets state if ACTIVE
            - Sets timers and ACTIVE temperatures with offset.
        - For each heater it checks if active on another tool too
            - If STANDBY
                - Set to STANDBY
                - Sets timers and STANDBY temperatures with offset.
            - If OFF
                - just set to OFF


- kambium runs .initialize() on all toolchangers with .init_mode == "ON_START" recursevly.

## Configuration:
### Inheritable
- engage_gcode = "":    Gcode to run at toochanger engage, status from READY to ENGAGED
- disengage_gcode = "": Gcode to run at toochanger disengage, status from ENGAGED to READY
- init_gcode = "":      Gcode to run at toolchanger initialization, from CONFIGURED to READY. When propagate_state is True, state transitions to READY automatically unless overridden (e.g. to ERROR). When False, the Gcode must set the final state.
- requires_axis_homed = "": Axis in XYZ to be required before tool can be changed, for select
- tool_select_gcode = "":   Gcode to run whan selecting the tool, from ready to SELECTED
- tool_deselect_gcode = "": Oposite of above.
- standby_to_powerdown_time = 0.1:     Seconds to wait when a tool has been deselected, before changing temperature on heater to standy temperature. 0.1 is a tenth of a second.
Use something like  86400 to wait 24h if you want to run indefinitly.
- heater_standby_to_powerdown_delay = 0.2: As above but from active to off.
- init_offset = "":     Toolhead offset. If not set anywhere, will default to "0.0,0.0,0.0". Best practice is to delete after the value has been read once.
- force_deselect_when_parent_deselects = True: 
    Does nothing for tools on default toolchanger.
    When deselecting the parent tool, deselect this tool first. Otherwise it will be left
    selected on the toolchanger but not active on kambium.
- parent_must_be_selected_on_deselect = True:
    Does nothing for tools on default toolchanger or tools having force_deselect_when_parent_deselects True.
    Used to speed up multilayer toolchanging when False.
    When deselecting the tool and the parent tool for this tools toolchanger is not selected, select it recursivley for all tools also having this as True, before deselecting.
- heater: A list of heaters and their offset: Example: "heater0:0, preheater:-100.5"
    This configures heater0 and heater1 where preheater will be set to 100 degrees less than the configured temperature for the tool.
    At least heater_name is required if tool has a heater.
    To override inheritance, add it without any values: "heater:"

    When the tool is deselected, the heater goes in standby after "active to standby delay" seconds and then to off after "standby to powerdown time". This is so the heater waits in standby for short toolchanges and shuts down if not used for a while. 
    Speeds up toolchanging while providing security

### NonInheritable
#### Kambium (all optional)
- propagate_state = True. When True, lifecycle methods and KambiumSafety perform explicit cross-element transitions and auto-complete macro transitions (macros may still override state, e.g. to ERROR), and kmb.state is derived from toolchangers (ERROR > NOT_CONFIGURED > UNINITIALIZED, else READY; UNINITIALIZED when empty). Property setters themselves do not propagate upward. Use False to control all states manually from GCode.


#### KambiumToolchanger
- init_mode = MANUAL:    When is the toolchanger initialized in relation to printer start and homing.
- init_order = INDEPENDENT:   And in relation to the parent tool.
- force_deselect_when_parent_deselects = False
- parent_tool = ""

### KambiumTool
tool_number = None:     For use with "T#" gcode commands in by slicer. Defaults to not using.
toolchanger = Default:  Toolchanger this is on, defaults to Default changer.


## Base clases defined in kmb.py

> ### KambiumBaseClass:
> The base all Kambium Classes inherits.
> - functions:
>   - __init__:   Optional config. If config is not None, Load self.config, self.printer and self.gcode reference.
>   - configure_inherited_params:     Loads inherited parameters from instances that this instance inherits from.
> - variables:
>   - self.config:
>   - self.name:
>   - self.printer:
>   - self.gcode:
>   - self.reactor:

> ### KambiumBaseChangerClass(KambiumBaseClass)
> The base all Kambium_Toolchanger inherits.
> - functions:
>   - __init__: config required.
>   - configure_inherited_params:     Loads inherited parameters from instances that this instance inherits from.
> - variables:
>   - self.parent_tool:     None if main toolchanger. Otherwise the tool this tool uses
>   - self.tools{}:         List of all tools on the toolchanger.
>   - self.active_tool:     Selected Tool.

> ### KambiumBaseToolClass(KambiumBaseClass)
> The base all Kambium_Toolchanger inherits.
> - functions:
>   - __init__: config required.
>   - configure_inherited_params:     Loads inherited parameters from instances that this instance inherits from.
> - variables:
>   - self.parent_tool:     None if main toolchanger. Otherwise the tool this tool uses
>   - self.tools{}:         List of all tools on the toolchanger.
>   - self.active_tool:     Selected Tool.



> ### KambiumConstantsClass:
> Class to include CONSTANTS. This are instances of KambiumBaseToolClass so they must be inherited paralel.
> - CONSTANTS:
>   - TOOL_NUMBERLESS_N = TOOL_NUMBERLESS_N
>   - TOOL_NONE_N: -1
>   - TOOL_UNKNOWN_N: -2
>   - TOOL_UNKNOWN: Instance KambiumBaseToolClass: name="tool_unknown", number=TOOL_UNKNOWN_N
>   - TOOL_NONE = Instance KambiumBaseToolClass:name="tool_none", number=TOOL_NONE_N


## Python files:


> ###class INIT_MODE(str, Enum):
>   Constants for the initialization mode of the toolchanger.
>   Inherits from str so it can be JSON serializable.
>   Not using StrEnum as it was first introduced in Python 3.11.
>   Enum was introduced in Python 3.4.



kmb.py has all common methods that need only initialized once.
    -constants
    TOOL_UNKNOWN :  Special tool indicating stateunknown.
    TOOL_NONE :     Special tool when known state is that a toolchanger has no tool engaged.

    - configurable    
    global_offset:  X,Y,Z.
    params_*:   Aditional personizable options that can be used by macros.
    default_toolchanger:Toolchanger object 
    params_*:           Aditional personizable options that can be used by macros.

    -params
    tools:              dict[tool_name:tool]
    tools_by_number:    dict[int, kmb_tool.KambiumTool]
    self.toolchangers:  dict[str, kmb_toolchanger.KambiumToolchanger]

    -get_status
    global_offset:      X,Y,Z
    active_tool:
?   active_tool_n:
    saved_fan_speed:
?   restore_axis_on_toolchange:
?   saved_position
    tools:              list of tool names
    TOOL_NONE:          TOOL_NONE.name
    TOOL_UNKNOWN:       TOOL_UNKNOWN.name
    **self.params


kmb_log.py is is initialized once and used for logging, statistics and saving persistant settings like offsets.


kmb_toolchanger.py is initialized for each toolchanger system and can have a parent_tool.
    - configurable
    Name:       is case sensitive and can contain spaces
    params_*:           Aditional personizable options that can be used by macros.
    disengage_gcode:    G-Code run when disengaging 
    init_mode:          When to initialize the toolchanger: manual, on_start, on_first_use, homing_start, homing_end
                        Can also be set to manual and called manualy inside the homing file for example.
    init_order:         Defaults to independent Required if not default, not usable on default.
                        Defaults to manual.
    parent_tool:    Required for changers other than the default.
    init_gcode:         G-code running on initialization. active_tool is loaded before running this
    engage_gcode:       G-code running when engaging tool-lock.
    disengage_gcode:    G-code running when disengaging tool-lock.

    -params
    tools:              dict[tool_name:tool]
    persistent_state:   Get the persistend state. ex. {'active_tool':'20',}
    state :         kmb_toolchanger.STATE attr indicating current state.
    init_mode:      kmb_toolchanger.INIT_MODE attr indicating method of initialization.
    active_tool:    tool object currently active. Defaults to TOOL_UNKNOWN
    init_order:     
    <!-- active_tool_n:  The toolnumber of the active_tool. -->
    tools:                

    - get_status:
    tools:          list of tool.names in tools
    active_tool:    active_tool.name
    init_mode:      kmb_toolchanger.INIT_MODE attr indicating method of initialization.
    active_tool:    tool object currently active. Defaults to TOOL_UNKNOWN

    - methods
    engage :        method to engage the tool lock. Locking the tool
    disengage :     method to disengage the tool lock. Unlocking the tool.
    change :        method to change the tool.
    init:           Method to init the changer. 
                        Loads persisted active_tool.
                        Then checks if a init_gcode has been specified.
                            If no init_gcode is specified then it will set state to STATE.INITIALIZED.
                            If init_gcode is specified, it will run it.
                                Atleast myself.state should be set for example to STATE.INITIALIZED.
                                Can access this context: 
                                    myself: The kmb_toolchanger being initialized.
                                    kambium:    The kambium object.
                                    STATE:  Constants for setting and comparing myself.state
                                    INIT_MODE: Constants for setting and comparing myself.init_mode
    persistent_state_set: Set the persistend state. ex. {'active_tool':'20',}
    - G-Code commands                                

    

kmb_tool.py is initialized for each tool.
    Name is case sensitive and can contain spaces
    params_*:        Aditional personizable options that can be used by macros.
    toolchanger:     Optional alternative. Uses default if not specified.
    
    Offset is overwritten to persistant variable.




- If final_selected has same changer as active_tool.
    - Deselect active_tool and continue selecting final_selected.
- Else
    - Recursivly check tools from active_tool to kambium if force_deselect_when_parent_change.
        - Deselect those tools while checking.
    - Recursivly check all layers from final_selected to kambium If not selected
        - Add to ordered list?
        - Select all tools in ordered list one by one.

Function get_list_from_tool_traversal_(checking)(start_tool, parameter_to_check, value_to_check, comparer_to_check)

force_deselect_when_parent_deselects
final_selected



# To try to keep terms apart:
Inheritance: tool <- inheriting_tool <- toolchanger <- tool <-  inheriting_tool <- toolchanger <- kambium
- Add T# macros if option (default) is True. Do trough adding a gcodemacro object and rename any existing. Maybe renaming to random number, recursive until not already existing.
Each tool has a id (name) (kmb_tool name) and a nr.

# Select: Tool is selected and loaded for use, be it a physical or a virtual on physical.
    When a child tool is selected it will be active on it's toolchanger and on kambium while the parent only on it's toolchanger.
# Deselect: Tool is deselected and unloaded, be it a physical or a virtual on physical.

## TESTS TO DO
- Check if it selects previous tool for deselecting a tool that needs tool selected.
- If T0 -> T11 -> Deselect_all should: Deselect T11, select T20, deselect T0, deselect T20.

class kambium_MeanLayerTime:
    def __init__(self, printer):
        # Run before toolchange to set time like in StandbyToolTimer.
        # Save time for last 5 (except for first) layers
        # Provide a mean layer time.
        # Have Tool have a min and max 2standby time.
        # If mean time for 3 layers is higher than max, then set min time.
        # Reset time if layer time is higher than max time. Pause or anything else that has happened.
        # Method to reset layer times.
        pass


- Extruder -> heater_collection (HeaterCollectionWrapper)
- Add context as constants that are inherited. Add a kambium._run_gcode_from_context()
- Combine KMB_SET_STATUS with TOOL and TOOLCHANGER
- Add Tn in addition to KMB_Tn

- Idea for preprocessing to get time of toolchange is using a module that has a opiton named time before ToolChange.
    - CMD in GCODE before waiting for bed to reach temperature.
    - The cmd is searching for T# commands that do toolchange.
    - Parse chunks of rows before T# and see how much time it takes.
        - If takes less than option above then add a chunk, but not more than untill previous T#.
        - If takes more than option above then note row and have T# heat up when gcode file has been run past that command.
        - Check line once a second or twice a second, configurable.
-Maybe using something from:
    https://github.com/Annex-Engineering/klipper_estimator

## Kalico `klippy/plugins/` Import Guard

When `klippy/plugins/` exists (e.g. on Kalico), `install.sh` symlinks `kmb_*.py` there instead of `klippy/extras/`. Kalico can load those files under `__package__ == "klippy.extras"`, which makes plain relative imports like `from .kmb_base import ...` fail with `ModuleNotFoundError: No module named 'klippy.extras.kmb_base'` because Python searches `klippy/extras/` instead of `klippy/plugins/`.

To keep single module identity across all `kmb_*.py` files (avoiding duplicate module objects that break `isinstance()` checks), every module with top-level `from .kmb_*` imports includes this guard before its relative imports:

```python
# Ensure sibling kmb_*.py modules resolve when loaded from klippy/plugins/
if __package__:
    import os as _os, sys as _sys
    _pkg = _sys.modules.get(__package__)
    _dir = _os.path.dirname(_os.path.abspath(__file__))
    if _pkg is not None and hasattr(_pkg, "__path__") and _dir not in _pkg.__path__:
        _pkg.__path__.append(_dir)
```

- Uses `os.path.abspath(__file__)` (not `realpath`) so symlinked files inside `klippy/plugins/` add the `plugins/` directory itself.
- Is a no-op on standard Klipper where `__file__` is already inside `klippy/extras/`.
- Any **new** `kmb_*.py` module that does top-level `from .kmb_*` imports should include this snippet so it works regardless of `printer.cfg` section load order.
- Note: the `try: from klippy.extras import foo except ImportError: from . import foo` pattern (used by plugins like `autotune_tmc`) only solves importing **built-in** Klipper extras from `klippy/extras/`, not sibling plugins in `klippy/plugins/` when `__package__` is `klippy.extras`.
