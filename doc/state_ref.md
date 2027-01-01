# Macros used by Kambium have this object states accesible
## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) **Kambium** - Is always accessible
  - `global_offset` - Computed read-only `[X, Y, Z]` offset arbitrated across all active `offset_group`s (platforms in the same group are mutually exclusive, most recently activated wins; platforms in different groups sum per axis).
  - `apply_tool_offset` - `True` if internal `move_transform` offset application is enabled on `[kmb]` or any toolchanger/tool.
  - `applied_offset` - Current `[X, Y, Z]` offset actively applied by Kambium's internal `move_transform`.
  - `offset_groups` - Dict of active offset groups mapping group name to `{toolchanger, active_tool, offset_axes, offset}`.
  - `probe_offset_tool` - Name of the tool configured with `sync_probe_offsets: True`, or `""` if none.
  - `synced_probe_offsets` - `[x_offset, y_offset, z_offset]` currently supplied to Klipper's `[probe]` in Klipper's sign convention (`(-kx, -ky, +kz)`), or `None` if probe sync is disabled.
  - `root_toolchangers` - List of root toolchanger names (with `default_toolchanger` first).
  - `active_tool` - Name of the active tool. Special names are: 'tool_unknown' and 'tool_none'. 
  - `active_tool_n` - Tool Number if any of the active tool. Special numbers are: -2 for 'tool_unknown' and -1 for 'tool_none'. 
  - `saved_fan_speed` - Speed saved at each fanspeedchange to be recovered at Toolchange.
  - `state` - State of Kambium, one of STATE_TYPE. When `propagate_state` is `True` (default), this is derived from all toolchangers: `UNINITIALIZED` if no toolchangers exist, otherwise bubbling states take precedence (`ERROR` > `NOT_CONFIGURED` > `UNINITIALIZED`), and all other states (`CONFIGURING`, `CONFIGURED`, `INITIALIZING`, `INITIALIZED`, transitions, `ENGAGED`, `SELECTED`, `ACTIVE`, `READY`) remain local to their tool/toolchanger with `kmb.state` reporting `READY`. When `propagate_state` is `False`, `kmb.state` is managed manually.
  - `tools` - List of all tool names.
  - `toolchangers` - List of all toolchangers.
  - `params_available` - List of available custom parameters as specified in the configuration file.
  - `params_*` - parameter in the above list.



## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) **Tool** - The tool calling this macro is referenced as `myself` in `tool_select_gcode:` and `tool_deselect_gcode:`. One can write `{myself.name}` which would return `3` for a tool named so.
  - `name` - Tool name. 0, 1, 2, etc.
  - `number` - Tool number.
  - `state` - State of the tool, one of STATE_TYPE.
  - `toolchanger` - Name of toolchanger this tool is on.
  - `tool_chain` - List of tool names from the root platform down to this tool.
  - `heater_names` - List of heaters this tool has.
  - `heater_state` - Current state for the tools heaters. 0 = off, 1 = standby temperature, 2 = active temperature.
  - `fans` - List of fans this tool has.
  - `offset` - Tool's local offset as `[X, Y, Z]` relative to its immediate parent toolchanger.
  - `effective_offset` - Bottom-up sum of this tool's local `offset` plus its child toolchanger's `effective_offset` (if any). Does not include parent masks, groups, or roots; use `toolchanger.effective_offset` or `kmb.global_offset` for masked/combined offsets.
  - `sync_probe_offsets` - `True` if this tool's full chain offset is synced to Klipper's `[probe]` object.
  - `probe_trigger_offset` - Optional `[X, Y, Z]` offset added to the probe tool's chain offset before mapping to Klipper `[probe]` offsets.
  - `heater_active_temp` - Temperature to set when in active mode.
  - `heater_standby_temp` - Temperature to set when in standby mode.
  - `heater_active_to_standby_delay` - Time in seconds from setting temperature to standby that the temperature actualy changes. Use 0.1 to change imediatley to standby temperature.
  - `standby_to_powerdown_delay` - Time in seconds from being parked to setting temperature to 0. Use something like 86400 to wait 24h if you want to disable. Requred on Physical tool.
  - `params_available` - List of available custom parameters as specified in the configuration file.
  - `params_*` - parameter in the above list.

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) **Toolchanger** - The toolchanger calling this macro is referenced as `myself` in `init_gcode:`, `engage_gcode:` and `disengage_gcode:`. One can write `{myself.name}` which would return `Jubilee` for a toolchanger named so.
  - `name` - Tool name. 0, 1, 2, etc.
  - `selected_tool` - Name of the selected tool. Special names are: 'tool_unknown' and 'tool_none'. 
  - `selected_tool_n` - Tool Number if any of the selected tool. Special numbers are: -2 for 'tool_unknown' and -1 for 'tool_none'. 
  - `active_tool` - Name of the active leaf tool tracked on this root platform.
  - `active_tool_n` - Tool number of `active_tool`.
  - `root_toolchanger` - Name of the root platform toolchanger (same as `name` for root toolchangers).
  - `restore_active_tool_on_boot` - Whether restoring a mounted tool at boot sets `kmb.active_tool`.
  - `offset` - Base local `[X, Y, Z]` offset of this toolchanger.
  - `effective_offset` - Bottom-up `(offset + selected_tool.effective_offset)` masked to this toolchanger's `offset_axes` (`[0, 0, 0]` when no tool is selected).
  - `offset_group` - Arbitration group label for this toolchanger (can be set on any toolchanger; arbitrated across root toolchangers by `kmb`).
  - `offset_axes` - Axis mask (`X`, `Y`, `Z` subset) applied to this toolchanger's `effective_offset` (can be set on any toolchanger).
  - `init_mode` - When this toolchanger is initialized: 'manual', 'on_start' or 'on_first_use'
  - `state` - State of the toolchanger, one of STATE_TYPE.
  - `tools` - List of all tool names attached to this toolchanger.
  - `params_available` - List of available custom parameters as specified in the configuration file.
  - `params_*` - parameter in the above list.

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) **STATE_TYPE** Constant valuse that the state of  kambium, a tool or toolchanger can have.
States can be set like: `KMB_SET_STATE TOOLCHANGER={myself.name} STATE=READY`
  - `ERROR` - Toolchanger or tool is in error state.
  - `DROPPED` - Tool was dropped unexpectedly.
  - `NOT_CONFIGURED` - Toolchanger or tool is not configured.
  - `CONFIGURING` - Toolchanger or tool is configuring.
  - `CONFIGURED` - Toolchanger or tool is configured but not initialized.
  - `UNINITIALIZED` - Toolchanger or tool is uninitialized.
  - `INITIALIZING` - Toolchanger or tool is initializing.
  - `INITIALIZED` - Toolchanger or tool is initialized but not ready.
  - `READY` - Toolchanger or tool is ready to be used.
  - `CHANGING` - Toolchanger or tool is changing tool.
  - `ENGAGING` - Toolchanger is engaging.
  - `SELECTING` - Tool is selecting.
  - `DISENGAGING` - Toolchanger or tool is disengaging.
  - `DESELECTING` - Tool is deselecting.
  - `ENGAGED` - Tollchanger or tool is engaged.
  - `SELECTED` - Tool is selected.
  - `ACTIVE` - Tool is active as main engaged tool for kambium.
