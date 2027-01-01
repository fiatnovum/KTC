## ![#f03c15](/doc/f03c15.png) ![#c5f015](/doc/c5f015.png) ![#1589F0](/doc/1589F0.png) Architecture & Refactoring Roadmap

Items are grouped into **phases**. Tasks within a coupled phase should be implemented together; tasks marked *independent* can be picked up individually at any time.

---

### Phase 1: Bug Fixes (Independent — low risk, do anytime)
Each item is isolated and can be fixed and tested on its own:

- [x] **Fix `KMB_T#` command callback** — Register `tool.cmd_SelectTool` instead of `tool.select` in `klippy/extras/kmb.py` (`_register_tool_gcode_commands`). Currently Klipper passes `gcmd` as `final_selected`, which only works by accident because `gcmd` is truthy.
- [x] **Fix dict indexed as list in `get_toolchanger_from_gcmd`** — `klippy/extras/kmb.py` does `self.all_toolchangers[0]` on a `dict[str, KambiumToolchanger]`, raising `KeyError: 0` when only one toolchanger exists and `TOOLCHANGER=` is omitted. Use `self.default_toolchanger`.
- [x] **Fix missing `setattr` in `_increase_tool_time_diff`** — `klippy/extras/kmb_log.py` updates local variable `final_time += time_spent` without writing it back to `self.tool_stats[tool.name]`, so elapsed tool/heater times are never accumulated.
- [x] **Fix `"ktc_tool_changer"` lookup typo** — `klippy/extras/kmb_log.py` looks up `"ktc_tool_changer"` instead of `"kmb_toolchanger"` in `_reset_statistics` and `_changer_stats_to_human_string`.
- [x] **Fix missing `f`-string prefix in `cmd_KMB_TOOL_MAP_NR`** — `klippy/extras/kmb.py` outputs literal `{self.all_tools_by_number[set_tool].name}` in the error message.
- [x] Figure out reboot tool attached issues why the heater isn't activated and why the gcode offsets aren't reapplied. It is very annoying

---

### Phase 2: Shared Infrastructure & Module Hygiene (Mostly independent)
Prep work that reduces duplication and makes later phases much smaller. Individual items can be landed separately:

- [x] **Shared G-code template runner & caching** — Add a `run_gcode_template()` helper on `KambiumBaseClass` (in `kmb_base.py`) to replace the duplicated `load_template -> create_template_context -> run_gcode_from_command` blocks across `kmb.py`, `kmb_toolchanger.py`, `kmb_tool.py`, and `kmb_safety.py`. Compile/cache templates once during `configure_inherited_params()`.
- [x] **Cache `self.log` on `KambiumHeater`** — Remove repeated `self.printer.lookup_object("kmb_log")` calls on every property write in `klippy/extras/kmb_heater.py`.
- [x] **Self-contained `KambiumPersisting` lifecycle** — Register `klippy:disconnect` directly in `klippy/extras/kmb_persisting.py` (cancel save timer and flush pending writes) instead of relying on `KambiumLog._handle_disconnect()`.
- [x] **Atomic writes & native values in `KambiumPersisting`** — Write `kambium_variables.cfg` via temp file + `os.replace()` to prevent corruption on power loss. Add a native-object save method so `KambiumBaseClass.persistent_state_set()` stops doing `str(state)` -> `ast.literal_eval()`.
- [x] **Remove duplicate `TOOL_NONE` / `TOOL_UNKNOWN` registration** — In `kmb.py` (`_config_tools`), stop inserting them inside the `for tc in self.all_toolchangers.values()` loop (they are already added right after).
- [x] **Remove dead commented-out profiling blocks** — Clean up the trailing commented `cProfile` blocks in `kmb.py` and `kmb_toolchanger.py`.
- [x] Fix failing Python version 3.9 test on github, or perhaps remove support for it.
- [x] Cleanup old links to the prior repo and direct to this repo. Includes payment, fork count, stars, any other links. Some are not 1-to-1 matches

---

### Phase 3: Decouple `kmb.py` & `kmb_safety.py` (Implement together)
Tightens the boundary between `Kambium` and `KambiumSafety` so neither reaches into the other’s private state:

- [x] **Move safety CLI commands** — Move `KMB_SAFETY_UNLOCK`, `KMB_SAFETY_ENABLE`, `KMB_SAFETY_DISABLE`, and `KMB_SAFETY_QUERY` registration/formatting into `kmb_safety.py`.
- [x] **Replace private safety access in `_temperature_wait_with_tolerance`** — Expose a public method on `KambiumSafety` (e.g., `check_drop_during_wait(tool, curtime)`) instead of `kmb.py` reading `safety._in_toolchange`, calling `safety._resolve_event_delay()`, and invoking `safety._execute_tool_drop()`.
- [x] **Eliminate duplicate parameter fallback resolution in `KambiumSafety`** — Remove `_resolve_event_delay`, `_resolve_gcode_param`, and manual `getattr` chains for reboot delay/gcode; rely on `configure_inherited_params()` as the single source of truth.
- [x] **Deduplicate tool list & transition checks in `KambiumSafety`** — Add `_iter_tools()` and `is_in_transition()` helpers to remove repeated fallbacks and `transition_states` tuples across `kmb_safety.py`.
- [x] Don't error out on init_offset still being in the config if there is a new saved offset for the tool Init offset can be kept in config. Also make sure all init values are saved, in one go if the variables don't exist, a restart shouldn't be required per tool until you get through all tools

---

### Phase 4: Explicit State Model (Implement together)
Must be done as one coordinated change across `kmb_base.py`, `kmb_toolchanger.py`, `kmb_tool.py`, and `kmb.py`:

- [x] **Remove upward state propagation from property setters** — Stop `KambiumBaseToolClass.state.setter` from mutating `toolchanger.state` / `kmb.active_tool`, and stop `KambiumToolchanger.state.setter` from mutating `kmb.state`.
- [x] **Make `kmb.state` a derived/aggregated property** — Compute overall state from all toolchangers (e.g., `ERROR` if any TC is in `ERROR`, `CHANGING` if any is changing, etc.) so one toolchanger doesn’t overwrite another’s status.
- [x] **Consolidate explicit state transitions** — Perform all state transitions explicitly inside `select()`, `deselect()`, `engage()`, `disengage()`, and `KambiumSafety` methods.
- [x] Make all state transistions from macros optional. State before macro and after macro are set internally but any state override within scope of the macro callback is allowed.

---

### Phase 5A: Multi-Platform Forest & Platform-Scoped Lifecycle
Depends on **Phase 4** for clean per-platform state. Pure tree/state change with no offset-math or live motion changes:

- [x] **Allow multiple root toolchangers (forest model)** — Relax the single-root check in `kmb.py` (`_config_default_toolchanger`) so multiple toolchangers may have `parent_tool is None`. Each root toolchanger represents an independent motion platform; `default_toolchanger` remains the fallback/primary when none is specified.
- [x] **Iterate all root toolchangers in tree walkers** — Update `_recursive_configure_inherited_attributes()`, `_recursive_initialize_toolchangers()`, and `traverse_tools_from_deepest()` (used by `deselect_all_tools()`) in `kmb.py` to iterate over **all** root toolchangers instead of starting only from `self.default_toolchanger`.
- [x] **Track active tool per root platform & add boot-restore flag** — Keep each platform’s mounted tool state independent (persisted per platform). Add a per-platform flag controlling boot state restore / setting `kmb.active_tool` at boot (defaults to `True` **only** for `default_toolchanger`, `False` for secondary root platforms).
- [x] **Guard `kmb.active_tool` in `kmb_safety.py`** — Apply the same primary-platform rule when a secondary platform mounts, dismounts, or unlocks a tool so it does not overwrite `kmb.active_tool`.
- [x] **Scope cross-toolchanger deselection to the same root platform** — Update `KambiumTool.select()` in `kmb_tool.py` so selecting a tool on another root platform (e.g., a bedplate changer) does not deselect the mounted tool on a different platform (e.g., the toolhead changer). Keep deselection scoped strictly to the **same root platform** (not `offset_group`).
- [x] **Add chain traversal helpers** — Implement `get_root_toolchanger()` and `get_tool_chain()` on tools/toolchangers and reuse them across lifecycle and status code.

---

### Phase 5B: Offset Groups & Computed `global_offset`
Pure offset math and status exposure; testable in unit tests before touching Klipper motion:

- [x] **Arbitrate overlapping axes via `offset_group` + `offset_axes`** — Give each root toolchanger:
  - `offset_axes` (default `XYZ`; e.g., `Z` for a bedplate changer, `XYZ` for a toolhead changer).
  - `offset_group` (string label; default shared group for backward compatibility).
  - Platforms in the **same** `offset_group` are mutually exclusive (only the most recently activated platform contributes).
  - Platforms in **different** `offset_group`s are additive (contributions sum per axis, even when axes overlap).
  - Example: bedplate (`group: bed`, `axes: Z`, `+0.12`) + toolhead (`group: head`, `axes: XYZ`, `[1.0, -0.5, -0.25]`) → final `[1.0, -0.5, -0.13]`.
- [x] **Add effective offset helper & convert `kmb.global_offset` to computed read-only property** — Implement `get_effective_offset(tool)` where:
  - `tool.offset` is always local to its immediate parent toolchanger (and `tc.offset` holds any optional platform/toolchanger base offset).
  - Do not add a per-platform `global_offset`.
  - Platform effective offset = `sum(node.offset for node in chain)` masked to `offset_axes`.
  - Convert `kmb.global_offset` from a persisted list to a **computed read-only property**: the final arbitrated `[x, y, z]` offset applied to Klipper across all active `offset_group`s.
  - Reuse these helpers in `get_status()`, calibration, and offset application.
- [x] **Deprecate/migrate persisted `global_offset` & `init_global_offset`** — Remove `KMB_GLOBAL_OFFSET_SAVE` (and `set_global_offset()`) in `kmb.py`, `TOOL=global` handling in `kmb_tools_calibrate.py`, and `init_global_offset` in `kmb_base.py`. If an existing saved `global_offset` is found in `kambium_variables.cfg`, **log a warning and migrate it once into `default_toolchanger.offset`**.
- [x] **Expose offset hierarchy to G-code macros** — Expose local, per-platform/group, and computed `kmb.global_offset` values via `get_status()` to help with calibration routines or special cases.

---

### Phase 5C: Internal `gcode_move` Transform & Phase-Scoped Macro Hooks
Gated behind `apply_tool_offset: False` (default `False` for migration safety, inheritable). Isolated here for safe hardware testing and rollback:

- [x] **Internal `gcode_move` transform offset applier (`move_transform`)** — Add a lightweight `gcode_move.set_move_transform()` wrapper (chaining cleanly with `bed_mesh` / `skew_correction` via `next_transform`) instead of using `SET_GCODE_OFFSET`:
  - Keeps Kambium's offset orthogonal to Klipper's `gcode_move.homing_position` so user babystepping, `SET_GCODE_OFFSET Z=0`, and `RESTORE_GCODE_STATE` cannot wipe or drift Kambium's applied offset.
  - Swapping offset frames (tool/bedplate change or `KMB_DISABLE_OFFSET`) updates the active offset atomically and calls `gcode_move.reset_last_position()`.
  - **Wrap order note:** In Klipper, the *last* registered transform wraps the previous one (`G-code → last.move() → prev.move() → toolhead.move()`). Register **after** `bed_mesh` / `skew_correction` so Kambium applies its offset *before* mesh lookup (true nozzle XY coordinates) and reverses it after on `get_position()`.
- [x] **Phase-scoped offset hooks** — Under `apply_tool_offset`:
  - Allow users in `SELECT_TOOL`, `DESELECT_TOOL`, `TOOLCHANGE`, and other related macros to use `KMB_DISABLE_OFFSET` with per-axis and per-scope/group/platform override capability. Use `try/finally` around macro execution so an error mid-macro restores the previous offset frame. Default scope is `SELECT_TOOL`.
  - Allow users to apply offsets from any scope, toolchanger, tool, `offset_group`, or computed `global` via `KMB_TOOL_OFFSET_APPLY` with optional axis parameters (`X`, `Y`, `Z`; defaults to all axes). All offset math stays internal using the tree/group model.
  - If no offset frame is explicitly applied in the macro, default to the offset stack frame from the tool currently being selected/deselected/toolchanged.

---

### Phase 5D: `[probe]` Offset Sync & Calibration Macro Hooks
Independent add-on; does not block Phases 5A–5C:

- [x] **Kambium-to-`[probe]` offset sync** — Add an opt-in binding ( `sync_probe_offsets`) so a calibrated probe tool's `kmb_tool.offset` (measured relative to a common reference like Nudge) is automatically supplied to Klipper's `[probe]` `get_offsets()` at runtime:
  - Eliminates manually copying calibrated probe offsets from Kambium into `[probe]` in `printer.cfg` for `BED_MESH_CALIBRATE`, `QGL`, and `Z_TILT`.
  - Document and apply the explicit sign/frame mapping between Kambium's reference offset and Klipper's `[probe]` `x_offset` / `y_offset` / `z_offset` convention.
  - Keep bedplate Z calculation reading `probe_tool.offset` directly from Kambium so all offsets share one reference origin.
- [x] Let the user decide how to probe and calculate offsets per system (documenting sign convention so additive Z offsets across groups don't cancel out). An example existing user workaround for Z offset of a bltouch: toolchanger_0(29.542708 from nudge) + probe_offset(10.837292 from tc0) + params_probe_extend_offset(4.57875 from trigger to retracted state that was probed by tools calibrate) + bed_offset(-3.9270840061268117 from nudge)

---

### Existing Planned Features (Independent / Backlog)
- Mainsail integration
- KlipperScreen integration
- Add selectable automatic calculation of active times based on previous times. Ex:
  - Mean Layer time Standby mode. - Save time at every layerchange and at toolchange set to mean time of last 3 layers *2 or at last layer *1.5 with a Maximum and a minimum time. Needs to be analyzed further.
  - Save the time it was in Standby last time and apply a fuzzfactor. Put tool in standby and heatup with presumption that next time will be aproximatley after the same time as last. +/- Fuzzfactor.
- Infinite axis expansion with dynamic changes
  - Upgrading [x, y, z] translations to full transforms (e.g., (translation, rotation) / 4×4 matrix)
  - Dynamic parent_tool re-parenting at runtime (moving a sub-toolchanger between gantries)
  - Relative coordinate-space queries (get_transform(from_node, to_node) via lowest common ancestor)

### Tests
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
- Idea for preprocessing to get time of toolchange is using a module that has a opiton named time before ToolChange.
  - CMD in GCODE before waiting for bed to reach temperature.
  - The cmd is searching for T# commands that do toolchange.
  - Parse chunks of rows before T# and see how much time it takes.
    - If takes less than option above then add a chunk, but not more than untill previous T#.
    - If takes more than option above then note row and have T# heat up when gcode file has been run past that command.
    - Check line once a second or twice a second, configurable.
  - Maybe using something from:
    https://github.com/Annex-Engineering/klipper_estimator