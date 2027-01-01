# Kambium - Command Reference

  ## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Basic Toolchanger functionality
  | Command | Description | 
  | ------- | ----------- |
  | `KMB_TOOLCHANGER_ENGAGE [TOOLCHANGER=<name>] [DISREGARD_ENGAGED=<0\|1>]` | Engage or lock the tool. |
  | `KMB_TOOLCHANGER_DISENGAGE [TOOLCHANGER=<name>] [DISREGARD_DISENGAGED=<0\|1>]` | Disengage or unlock from the tool. |
  | `KMB_T<index>` | Select the tool with number. |
  | `KMB_DESELECT_ALL` | Recursivley deselects all tools. |
  | `KMB_TOOL_SET_TEMPERATURE [TOOL=<name> \| T=<index>] [ACTV_TMP=<temperature>] [STDB_TMP=<temperature>] [CHNG_STATE=<0\|1\|2>\|<OFF\|STANDBY\|ACTIVE>] [STDB_TIMEOUT=<seconds>] [SHTDWN_TIMEOUT=<seconds>]` | Change temperature settings for active or specified tool. |
  | `KMB_SET_AND_SAVE_PARTFAN_SPEED [TOOL=<name> \| T=<index>] [S=<value>]` | Set the part cooling fan speed for the active or specified tool. If no speed value is specified, the fan will run at full speed by default. |
  | `KMB_TEMPERATURE_WAIT_WITH_TOLERANCE [TOOL=<name> \| T=<index>] [TOLERANCE=<0-9>]` | Waits for the specified tool or heater's temperature to reach its target temperature with a set tolerance. The default tolerance is 1°C. If no tool or heater is specified, it waits for all temperatures to reach their target temperatures. |
  <br>

  ## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Offset commands
  | Command | Description | 
  | ------- | ----------- |
  | `KMB_TOOL_OFFSET_SAVE [TOOL=<name> \| T=<index> \| TOOLCHANGER=<name>] [ [[X=<pos>] [Y=<pos>] [Z=<pos>]] \| [[X_ADJUST=<adjust>] [Y_ADJUST=<adjust>] [Z_ADJUST=<adjust>]] ] [APPLY=<0\|1>]` | Save the local positional offset of an individual tool or toolchanger (such as a platform base offset) to persistent storage. Reports the current local offset if no offset parameter is provided. Pass `APPLY=1` to immediately apply the saved offset to the internal `move_transform`. (`KMB_GLOBAL_OFFSET_SAVE` has been removed; `kmb.global_offset` is now a computed read-only property.) |
  | `KMB_DISABLE_OFFSET [X=1] [Y=1] [Z=1] [AXIS=XYZ] [TOOL=<name> \| T=<index>] [TOOLCHANGER=<name>] [GROUP=<name>]` | *(Requires `apply_tool_offset: True`)* Disable Kambium's applied `move_transform` offset on the given axes (default `XYZ`), or subtract the specified scope's contribution. |
  | `KMB_TOOL_OFFSET_APPLY [TOOL=<name> \| T=<index>] [TOOLCHANGER=<name>] [GROUP=<name> \| GLOBAL=1] [X=1] [Y=1] [Z=1] [AXIS=XYZ]` | *(Requires `apply_tool_offset: True`)* Apply the offset of a tool, toolchanger, `offset_group`, or computed `global` offset (default) to the internal `move_transform` on the given axes (default `XYZ`). |
  <br>

  ## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Tool Offset Calibration Commands (`kmb_tools_calibrate`)

> [!NOTE]
> Supports physical contact probe switches (e.g. sexbolt, nudge probe) for automated multi-tool nozzle offset calibration. Saved offsets automatically sync to Kambium persistent storage (`<config_dir>/kambium_variables.cfg`) without requiring firmware restarts.

  | Command | Description |
  | ------- | ----------- |
  | `KMB_TOOL_LOCATE_SENSOR [AXIS=ALL\|X\|Y\|Z] [X=1] [Y=1] [Z=1] [PROBE_SPEED=<speed>] [SAMPLES=<count>] [SAMPLE_RETRACT_DIST=<dist>] [SAMPLES_TOLERANCE=<tol>] [SAMPLES_TOLERANCE_RETRIES=<retries>] [SAMPLES_RESULT=<median\|average>] [LIFT_SPEED=<speed>]` | Locate reference pin coordinate using reference tool (T0). Supports specifying individual axes or omitting to probe all. |
  | `KMB_TOOL_CALIBRATE_OFFSET [AXIS=ALL\|X\|Y\|Z] [X=1] [Y=1] [Z=1] [SAVE=0\|1] [APPLY=0\|1] [PROBE_SPEED=<speed>] [SAMPLES=<count>] [SAMPLE_RETRACT_DIST=<dist>] [SAMPLES_TOLERANCE=<tol>] [SAMPLES_TOLERANCE_RETRIES=<retries>] [SAMPLES_RESULT=<median\|average>] [LIFT_SPEED=<speed>]` | Calibrate tool offset relative to reference sensor location for specified axes (or all axes if unspecified). Pass `SAVE=1` to persist offset in one step, and `APPLY=1` to immediately apply it to the internal `move_transform`. |
  | `KMB_TOOL_CALIBRATE_SAVE [TOOL=<name>] [T=<index>] [AXIS=ALL\|X\|Y\|Z] [X=1] [Y=1] [Z=1] [APPLY=0\|1] [SECTION=<name> ATTRIBUTE=<attr>] [MACRO=<name> VARIABLE=<var>] [VALUE=<format>]` | Save calibrated tool offset directly to Kambium tool object and persistent storage. Automatically updates only the probed axes (or specified axes). Pass `APPLY=1` to immediately apply it to the internal `move_transform`. Falls back to config/macro variables if `SECTION` or `MACRO` is provided. (`TOOL=global` has been removed.) |
  | `KMB_TOOL_CALIBRATE_QUERY` | Query current trigger state of the calibration probe. |

  <br>

  ## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Tool number mapping commands
  | Command | Description | 
  | ------- | ----------- |
  | `KMB_TOOLS_DISPLAY` | Report the current mapping of tools to other Kambium tools. |
  | `KMB_TOOL_MAP_NR TOOL=<name> SET=<index>` | Map a tool to a index. Index must not be already in use. |
  <br>

  ## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Advanced commands, rarely used
  | Command | Description |
  | ------- | ----------- |
  | `KMB_SET_ACTIVE_TOOL TOOL=<name> \| T=<index>`|  Set the Kambium active tool manually to the specified. For overriding when loading a tool manually. Runs `on_set_active_tool_gcode` callback if defined. |
  | `KMB_SET_STATE [TOOL=<name> \| T=<index> \| TOOLCHANGER=<value>] [STATE=<ERROR \| DROPPED \| NOT_CONFIGURED \| CONFIGURING \| CONFIGURED \| UNINITIALIZED \| INITIALIZING \| INITIALIZED \| READY \| CHANGING \| ENGAGING \| SELECTING \| DISENGAGING \| DESELECTING \| ENGAGED \| SELECTED \| ACTIVE>]` | Sets the state of the specified tool, toolchanger, or Kambium itself. Without `STATE`, reports the current state. When `propagate_state` is `True` (default), top-level `kmb.state` is derived from toolchangers and setting it directly (omitting `TOOL`/`T`/`TOOLCHANGER`) raises an error; set `propagate_state: False` to manage it manually. Setting a tool or toolchanger state does not implicitly mutate parent states. |
  | `KMB_TOOLCHANGER_SET_SELECTED_TOOL TOOL=<name> \| T=<index> [TOOLCHANGER=<value>]` | Manually sets the selected tool of a specified or the default toolchanger. |
  | `KMB_TOOLCHANGER_INITIALIZE [TOOLCHANGER=<value>]` | Manually initialize the specified or default toolchanger. |
  | `KMB_HEATERS_PAUSE` | Turns off all heaters that are configured for tools and saves the changes. The heaters can be resumed later using the command KMB_HEATERS_RESUME. This command does not affect heated beds. |
  | `KMB_HEATERS_RESUME` | Resumes all heaters that were previously turned off by the `KMB_HEATERS_PAUSE` command. |
  <br>

  ## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Extended Tool Safety Commands
  | Command | Description |
  | ------- | ----------- |
  | `KMB_SAFETY_UNLOCK [TOOLCHANGER=<name>]` | Unlock safety lockout (clears `ERROR` state). Evaluates sensors or prior state: if a tool is sensed attached, sets state to `ENGAGED` with the attached tool so subsequent tool changes run normal deselect routines; if sensed empty (or no sensor), sets state to `READY` with `TOOL_NONE`. |
  | `KMB_SAFETY_ENABLE [TOOLCHANGER=<name>]` | Enable active drop monitoring for the specified or all toolchangers. |
  | `KMB_SAFETY_DISABLE [TOOLCHANGER=<name>]` | Disable active drop monitoring for the specified or all toolchangers. |
  | `KMB_SAFETY_QUERY [TOOLCHANGER=<name>] [TOOL=<name> \| T=<index>]` | Report current safety monitoring status and switch trigger states (carriage, toolhead, and dock sensors). |
  <br>

  ## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Status, Logging and Persisted state
  | Command | Description |
  | ------- | ----------- |
  | `KMB_STATS_REPORT` | Report the Kambium statistics to console. |
  | `KMB_PRINT_STATS_REPORT` | Report Kambium statistics since last print started. |
  | `KMB_RESET_STATS SURE=YES` | Reset all the Kambium statistics. |
  | `KMB_RESET_PRINT_STATS` | Run at start of a print to initialize and reset the Kambium print statistics | |
  | `KMB_SET_LOG_LEVEL [LEVEL=<0-3>] [LOGFILE=<0-3>]` | Set the log level for the Kambium.<br>- `LEVEL` determines the amount of logging displayed on the console.<br>- `LOGFILE` determines the amount of logging saved to a file.<br> Log levels:<br> ( 0 = Only the Always messages )<br>( 1 = Info messages and above )<br>( 2 = Debug messages and above )<br>( 3 = Trace messages and above ) |
  | `KMB_LOG_TRACE MSG=<message>` |  Send a message to log at this logging level |
  | `KMB_LOG_DEBUG MSG=<message>` | Send a message to log at this logging level |
  | `KMB_LOG_INFO MSG=<message>` | Send a message to log at this logging level |
  | `KMB_LOG_ALWAYS MSG=<message>` | Send a message to log at this logging level |
  <br>

  ## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Debuging
  | Command | Description |
  | ------- | ----------- |
  | `KMB_DEBUG_HEATERS` | Reports current status of heaters. |
  | `KMB_DEBUG_TOOLS` | Reports current status of tools. |
  <br>
