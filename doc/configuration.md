# Kambium Configuration reference

This document is a reference for options available in the Kambium
config file.

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Configuration file structure

The configuration for Kambium can be saved in one or multiple files that are referenced by printer.cfg

Minimum amount of information is one `[kmb_tool name]` section that will initiate one tool with a name.

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Structure

One Kambium object can be configured and supports **one or more root toolchangers** (a forest of independent motion platforms, each with `parent_tool` unset). `default_toolchanger` designates the primary/fallback platform. Each toolchanger can contain one or multiple tools, and each tool can have a nested child toolchanger:

- [kmb]
    - [kmb_toolchanger Head] *(root, primary, `offset_group: head`, `offset_axes: XYZ`)*
        - [kmb_tool 0]
            - [kmb_toolchanger SubChanger]
                - [kmb_tool 0-0]
                - [kmb_tool 0-1]
        - [kmb_tool 1]
    - [kmb_toolchanger Bedplates] *(root, secondary, `offset_group: bed`, `offset_axes: Z`)*
        - [kmb_tool plate_pei]
        - [kmb_tool plate_smooth]

### Inheritance

Inheritable options are propagated down the object tree until overridden.

For the previous structure, the following code would set all tools to require_axis_homed except for those under the toolchanger named "SubChanger" whose tools have no required axis to home and kmb_tool 2 that requires all XYZ as in default.
```
[kmb]
requires_axis_homed = XY

[kmb_toolchanger SubChanger]
requires_axis_homed = None

[kmb_tool 2]
requires_axis_homed =
```
### ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Initiating options

Some options that are stored inside the persistence file (`kambium_variables.cfg`) can be seeded from configuration. When Klipper starts and finds such an option:

- If no saved value exists yet, Kambium saves the configured value to persistent state and logs a warning. All missing `init_*` values across all tools, toolchangers, and `[kmb]` are saved in a single startup pass—no restart is required per tool.
- If a saved value already exists, Kambium keeps the saved value, ignores the `init_*` option, and logs a warning showing both values. It does **not** raise an error or stop Klipper from starting.

**Best practice:** Remove or comment out `init_*` options after initial seeding to silence startup warnings and keep `kambium_variables.cfg` as the single source of truth. Use `KMB_TOOL_OFFSET_SAVE` (with `TOOL=`, `T=`, or `TOOLCHANGER=`) to change offsets at runtime. Only leave `init_*` in config if you intentionally want default seed values in case `kambium_variables.cfg` is cleared or reset.

```
#init_offset = 0.0, 0.0, 0.0
#   Seeds the initial local offset for a tool or toolchanger when no saved offset
#   exists in kambium_variables.cfg.
#   Logs a warning while present; remove or comment out after seeding to silence it.
#   Use 'KMB_TOOL_OFFSET_SAVE' to update at runtime.
#
#   Note: 'init_global_offset' has been removed. To set a base offset across all
#   tools on a platform, set 'init_offset' on that root toolchanger instead. Any
#   legacy saved global_offset in kambium_variables.cfg is automatically migrated
#   once into default_toolchanger.offset with a warning.
```

### ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Inheritable options

The following options can be set to either kambium, kmb_toolchanger or kmb_tool and will propagate down the object tree untill overridden by specifying it as empty `option=` or with a overriding value.

When not specified they will be initialized with the default value as below.

```
#engage_gcode = ""
#   Macro name or G-code to run when 'KMB_TOOLCHANGER_ENGAGE' runs for a kmb_toolchanger.
#   The toolchanger state is set to 'ENGAGING' before running and automatically
#     transitions to 'ENGAGED' on success when propagate_state is True.
#     The macro may still override the state (for example to 'ERROR').
#     When propagate_state is False, the macro must set the final state via KMB_SET_STATE.

#disengage_gcode
#   Macro name or G-code to run when 'KMB_TOOLCHANGER_DISENGAGE' runs for a kmb_toolchanger.
#   The toolchanger state is set to 'DISENGAGING' before running and automatically
#     transitions to 'READY' on success when propagate_state is True.
#     The macro may still override the state (for example to 'ERROR').
#     When propagate_state is False, the macro must set the final state via KMB_SET_STATE.

#init_gcode = ""
#   Macro name or G-code to run when 'KMB_TOOLCHANGER_INITIALIZE' runs for a kmb_toolchanger.
#   The toolchanger state is set to 'INITIALIZING' before running and automatically
#     transitions to 'READY' on success when propagate_state is True.
#     The macro may still override the state (for example to 'INITIALIZED' or 'ERROR').
#     When propagate_state is False, the macro must set the final state via KMB_SET_STATE.

#tool_select_gcode = ""
#   Macro name or G-code to run when selecting a tool,
#     for example 'KMB_T' runs for a kmb_tool.
#   The tool state is set to 'SELECTING' before running and automatically
#     transitions to 'SELECTED' (or 'ACTIVE' for the final tool) on success when
#     propagate_state is True. The macro may still override the state (for example to 'ERROR').
#     When propagate_state is False, the macro must set the final state via KMB_SET_STATE.

#tool_deselect_gcode = ""
#   Macro name or G-code to run when deselecting a tool,
#     for example 'KMB_T' or 'KMB_DESELECT_ALL' runs for a kmb_tool.
#   The tool state is set to 'DESELECTING' before running and automatically
#     transitions to 'READY' on success when propagate_state is True.
#     The macro may still override the state (for example to 'ERROR').
#     When propagate_state is False, the macro must set the final state via KMB_SET_STATE.

#force_deselect_when_parent_deselects = True
#   Used with nested toolchangers.
#   Forces all child tools to deselect before deselecting the parent.
#   For the toolchanger in the 'Strcture' example above when changing from 0-1 to 2:
#     If True then it will deselect 0-1 and 0 before selecting 2.
#     If False then it will deselect 0 before selecting 2. 0-1 will be selected on ERCF
#      toolchanger and 2 will be selected on the main toolchanger and active on kambium.
#      When changing back to 0-1 from 2, it will select 0 and not need to select 0-1 again.
#      This saves time on expensive toolchanges.

#parent_must_be_selected_on_deselect = True
#   Used with nested toolchangers having 'force_deselect_when_parent_deselects = False'

#apply_tool_offset = False
#   When True, Kambium installs an internal gcode_move move_transform wrapper
#   (chaining after bed_mesh / skew_correction) to apply kmb.global_offset
#   without touching Klipper's gcode_move.homing_position.
#   Defaults to False for migration safety so legacy SET_GCODE_OFFSET macros
#   keep working until you opt in.
#   Enables KMB_DISABLE_OFFSET and KMB_TOOL_OFFSET_APPLY for macro hooks.
#   When deselecting all tools with 'KMB_DESELECT_ALL' if 0-1 is selected but not 0 is:
#     If True, it will first select 0 before deselecting 0-1 and then 0.
#     If False, it will run 'tool_deselect_gcode' for 0-1 while not 0 is selected.
#   Setting it to False can be usefull when the tools are not dependent on eachother.

#heater = 
#   Used by kmb_tool to specify if the tool has one or more heaters and if it has a offset.
#   Heater names are comma separated with optional collon separated temperature offset.
#     'heater = extruder3:-100, extruder2'
#     Will set the tool to have 2 heaters. When setting temperature to 210*C, 
#       kambium will set the temperature to 210 for extruder2 and 110 for extruder3
#   Having multiple heaters per tool allows preheating filament for high speed printing.
#   When waiting for temperatures, Kambium will wait for all the heaters on the tool.

#fans =
#   Used by kmb_tool to specify if the tool has one or more partcooling fans
#     and if it has a offset.
#   Fan names are comma separated with optional collon separated speed offset.
#     'fans = partfan_t11:-0.2, curtain_cooler'
#     Will set the tool to have 2 fans. When setting fan speed to 80%, 
#       kambium will set the speed to 80% for curtain_cooler and 64% for partfan_t11

#requires_axis_homed = XYZ
#   Specifies axis to ensure are homed before trying to select or deselect a tool.
#   'requires_axis_homed =' disables any check of axis.

#heater_active_to_standby_delay = 0.1
#   When changing the heaters of a tool from active to standby, the temperatures
#     will not change imediatley but after the specified time in seconds.
#   0.1 seconds is actually instant. This can be usefull for verry short toolchanges
#     to spped up the time it takes to get up to active tool temerature.

#heater_standby_to_powerdown_delay = 600
#   After the heaters of a tool have entered standby, a timer will start counting down
#     to the specified seconds and then change state to turn off the heaters.
#   Default is 10 minutes. This prevents having a tool run hot for a long time when
#     not being used. When selecting the tool again, it will enter active mode and heat
#     back up.

#tool_present_pin = None
#   Optional MCU input pin connected to the physical tool presence switch.
#   Can also be named tool_present_sensor.
#   Can be configured on [kmb_toolchanger] (carriage sensor) or [kmb_tool] (toolhead sensor).
#   Supports hardware MCU pins with optional pullup (^) and inversion (!), e.g. ^!PG12.
#   If not configured, safety transparently falls back to software state.
#dock_pin = None
#   Optional MCU input pin connected to a switch on the tool dock.
#   Can also be named dock_sensor. Configured on [kmb_tool].

#prevent_toolchange_on_reboot_attached = True
#   If True and a tool presence switch detects a tool is attached on startup/reboot,
#   the toolchanger is placed in ERROR state to prevent unexpected blind tool changes.
#   Run KMB_SAFETY_UNLOCK to clear the error.

#verify_tool_pickup = True
#   If True and a sensor is present, verifies that the tool presence switch is
#   triggered after tool_select_gcode. If not, sets ERROR and runs on_tool_change_error_gcode.

#verify_tool_dropoff = True
#   If True and a sensor is present, verifies that the tool presence switch is
#   released after tool_deselect_gcode. If not, sets ERROR and runs on_tool_change_error_gcode.

#on_tool_drop_gcode = PAUSE
#   G-code macro or command to execute if a tool presence switch opens unexpectedly
#   while a tool is active/engaged. Default is PAUSE.
#   Provides 'myself' (with .name and .number), 'toolchanger', 'kmb', and 'STATE_TYPE'.

#event_delay = 0.25
#   Minimum amount of time in seconds (default 0.25, i.e. 250ms) that a tool presence switch
#   must continuously remain untriggered while moving or mounted before declaring an unexpected tool drop.
#   Filters transient contact chatter, electrical noise, or vibrations.
#   Set to 0 to disable delay and trigger immediately on switch release.

#on_tool_mount_gcode =
#   G-code macro or command to execute when a tool is physically mounted or reconnected.
#   Provides 'myself' (with .name and .number), 'toolchanger', 'kmb', and 'STATE_TYPE'.

#on_tool_dismount_gcode =
#   G-code macro or command to execute when a tool is manually dismounted while idle (READY) or in ERROR.
#   (Note: during active/engaged printing, an unexpected detachment triggers on_tool_drop_gcode instead).
#   Provides 'myself' (with .name and .number), 'toolchanger', 'kmb', and 'STATE_TYPE'.

#on_reboot_tool_attached_gcode =
#   G-code macro or command to execute when a tool is sensed attached on reboot.
#   Provides 'myself', 'toolchanger', 'kmb', and 'STATE_TYPE'.

#on_reboot_tool_attached_delay = 2.0
#   Delay in seconds before executing on_reboot_tool_attached_gcode and printing
#   the reboot safety warning to the console. Default is 2.0 seconds, allowing
#   Moonraker and web clients (Mainsail/Fluidd) time to connect and render console
#   messages and action prompts/dialogs. Set to 0 to run immediately.

#on_tool_change_error_gcode = PAUSE
#   G-code macro or command to execute if pickup or dropoff switch verification fails.
#   Can also be named failure_gcode or on_failure_gcode. Default is PAUSE.
#   Can be set on [kmb], [kmb_toolchanger], or per-tool on [kmb_tool].
#   Provides 'myself', 'toolchanger', 'kmb', and 'STATE_TYPE'.

#on_set_active_tool_gcode =
#   G-code macro or command to execute when KMB_SET_ACTIVE_TOOL is called manually.
#   Provides 'myself' (with .name and .number), 'toolchanger', 'kmb', and 'STATE_TYPE'.
```

### ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Custom parameters

User defined parameters can be set to the kambium, any tool or toolchanger. Theese are also inherited. To specify such a parameter use the prefix "params_". For example `params_meltzone_lenght = 14`. All user parameters are accessible from macros as read-only. They can be named as anything as long as they have the right prefix and do not use spaces or invalid characters.

### ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) [Kambium]

The topmost object contains inheritable options that will be inherited by all other objects unless they are specifically overridden.

```
[kmb]
#propagate_state = True
#   When True, lifecycle methods (select, deselect, engage, disengage, initialize)
#   and KambiumSafety manage cross-element state transitions automatically,
#   callback macros do not need to call KMB_SET_STATE for normal completion,
#   and kmb.state is derived from toolchangers (ERROR > NOT_CONFIGURED >
#   UNINITIALIZED, otherwise READY; UNINITIALIZED when no toolchangers exist).
#   Set to False to disable automatic cross-element/completion transitions and
#   manage all states manually via KMB_SET_STATE.

#default_toolchanger = <name of the only kmb_toolchanger object>
#   This is required when specifying more than one kmb_toolchanger section.
#   Otherwise it will default to the name of the only
#   kmb_toolchanger object available.

#debug_with_profile = False
#   Use profiler to measure time it takes to run diffrent commands and output to kmb.log
```

### ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) [kmb_toolchanger]

For each toolchanger. If no such section is defined a toolchanger named default_toolchanger with the default options will be created.

```
[kmb_toolchanger default_toolchanger]
#parent_tool = <None>
#   Specifies the tool this toolchanger has as parent.
#   Leave unset to define an independent root motion platform (multiple root
#   toolchangers are supported; default_toolchanger identifies the primary platform).

#restore_active_tool_on_boot = <True for primary platform, False for secondary>
#   Controls whether restoring a mounted tool at boot sets kmb.active_tool.
#   Each platform still persists and restores its own selected_tool/active_tool.

#offset_group = default
#   Arbitration group label (can be set on any toolchanger).
#   At the top level (kmb), root toolchangers in the SAME offset_group are mutually
#   exclusive (only the most recently activated contributes to kmb.global_offset).
#   Platforms in DIFFERENT offset_groups are additive (contributions sum per axis).

#offset_axes = XYZ
#   Subset of X, Y, Z applied to this toolchanger's effective_offset (can be set
#   on any toolchanger, root or nested — e.g. 'Z' for a bedplate changer).
#   Example: bedplate (group: bed, axes: Z, +0.12) + toolhead (group: head,
#   axes: XYZ, [1.0, -0.5, -0.25]) -> kmb.global_offset = [1.0, -0.5, -0.13].

#init_offset = 0.0, 0.0, 0.0
#   Optional base local offset for this toolchanger/platform, summed into the
#   effective offset of its tools (replaces legacy init_global_offset).
```

### ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) [kmb_tool]

Requires one kmb_tool section for each tool to be used. Only the section name is required as all other options have default values.

```
[kmb_tool name_of_this_tool]
#tool_number = -3
#   Map this tool to a number. Available numbers start at 0. Needs one to be usefull.
#   Default -3 denotes it not having a number.

#toolchanger = <kmb.default_toolchanger>
#   The name of the toolchanger when using layered toolchangers.
#   Defauts to the 'default_toolchanger' of kambium.

#sync_probe_offsets = False
#   Opt-in binding (at most one [kmb_tool] may set this to True).
#   When True, this tool's full chain offset (plus optional probe_trigger_offset,
#   measured relative to a common reference such as Nudge) is dynamically supplied
#   to Klipper's [probe] (or [bltouch]) get_offsets() at runtime so
#   BED_MESH_CALIBRATE, QGL, and Z_TILT use the calibrated offsets without
#   copying them into printer.cfg.
#   Sign/frame mapping from Kambium offset [kx, ky, kz] to Klipper [probe]:
#     x_offset = -kx   (probe_x - nozzle_x)
#     y_offset = -ky   (probe_y - nozzle_y)
#     z_offset = +kz   (bed-to-nozzle distance when the probe triggers)
#   Updates automatically at klippy:ready and whenever KMB_TOOL_OFFSET_SAVE
#   modifies the probe tool or any toolchanger in its chain.
#
#probe_trigger_offset = 0.0, 0.0, 0.0
#   Optional constant offset added to the probe tool's chain offset (in
#   Kambium's frame) before mapping to Klipper [probe]/[bltouch] offsets.
#   Accepts either a single float (Z only) or 3 comma-separated floats (X, Y, Z).
#   Useful for deployable probes (e.g. BLTouch) calibrated retracted on Nudge
#   so probe_tool.offset stays pure at the shared reference origin:
#     [kmb_tool probe]
#     sync_probe_offsets: True
#     probe_trigger_offset: 4.57875
#   Resulting Klipper z_offset:
#     toolchanger_0.offset[2] + probe.offset[2] + 4.57875
#
#   Additive Z note across offset_groups:
#   Keep bedplate Z calculations reading this probe tool's offset directly
#   from Kambium so all offsets share one reference origin. When multiple
#   offset_groups sum on Z (e.g. a head group + bed group), verify the sign
#   of each group's Z offset so they combine rather than cancel out.
```

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Log and persistence

Kambium uses its own logging module that creates a file named `kmb.log`.

Persistent options are saved in `kambium_variables.cfg` inside the same folder as your active `printer.cfg` (so it stays visible and backed up alongside the rest of your Klipper configuration) and does not conflict with Klipper's `variables.cfg` file.

> [!IMPORTANT]
> **Change from original KTC:** Original KTC saved its variables file in the user's home directory (`~/ktc_variables.cfg` / `~/kambium_variables.cfg`). Kambium defaults to `kambium_variables.cfg` **relative to the active config directory** (`printer.cfg`'s folder) with **no automatic fallback** to `~/`. If you are migrating from KTC, move your existing variables file into your config folder or explicitly set `filename:` under `[kmb_persisting]`.

The log and persistence modules require no configuration when using the defaults.

```ini
[kmb_persisting]
#filename = kambium_variables.cfg
#   Path to the persistent variables file.
#   Relative paths are resolved relative to the folder containing printer.cfg
#   (e.g. 'kambium/vars.cfg' -> '<config_dir>/kambium/vars.cfg').
#   Absolute paths or paths starting with '~/' are used as-is.
#   No fallback to '~/' is performed if the file does not exist.

[kmb_log]
#log_level = 1
#   Determines the amount of logging displayed on the console.
#   Log levels:
#   - 0 = Only the Always messages
#   - 1 = Info messages and above
#   - 2 = Debug messages and above
#   - 3 = Trace messages and above

#logfile_level = 3
#   Determines the amount of logging saved to file, levels as above.

#rollover_logfile_at_startup = False
#   When enabled, it will clear the log file existing under another name at each startup.
#   Usefull when debugging.
```

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) [kmb_tools_calibrate] (Tool Offset Calibration)

Configures automated multi-tool nozzle offset calibration using a physical contact probe switch (e.g. sexbolt, 3-axis switch, or nudge probe).

> [!NOTE]
> Offsets calibrated with `KMB_TOOL_CALIBRATE_OFFSET SAVE=1` are saved directly to Kambium runtime objects and persistent variables (`<config_dir>/kambium_variables.cfg`) without requiring firmware restarts.

```ini
[kmb_tools_calibrate]
#pin: ^!PG12
#   MCU input pin connected to the physical tool calibration contact switch probe.
#travel_speed: 150
#   Speed (mm/s) for positioning moves between probe touchpoints.
#spread: 5.0
#   X/Y search radial distance (mm) from probe center when probing lateral edges.
#lower_z: 0.5
#   Z distance (mm) to lower nozzle below top Z contact point during lateral X/Y probing moves.
#lift_z: 1.0
#   Z distance (mm) to lift nozzle before lateral search moves.
#final_lift_z: 4.0
#   Clearance (mm) to lift nozzle above sensor after probing finishes.
#sensor_x: 150.0
#   (Optional) Nominal machine X coordinate of the calibration sensor pin.
#sensor_y: 200.0
#   (Optional) Nominal machine Y coordinate of the calibration sensor pin.
#sensor_z: 10.0
#   (Optional) Nominal machine Z coordinate of the calibration sensor pin.
#speed: 3.0
#   Movement speed (mm/s) during active probing contact moves.
#lift_speed: 10.0
#   Retract speed (mm/s) when backing off after trigger contact.
#samples: 3
#   Number of contact probing samples per side.
#samples_tolerance: 0.05
#   Maximum allowable deviation (mm) between probing samples before error.
```

