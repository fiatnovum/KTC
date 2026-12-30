<p align="center">
  <img src="doc/header_image.jpg" alt='A Toolchenager' width='40%'>
  <h1 align="center">Kambium</h1>
</p>

<p align="center">
Universal Toolchanger helper for Klipper
</p>

<p align="center">
  <a aria-label="Downloads" href="https://github.com/fiatnovum/Kambium/releases">
    <img src="https://img.shields.io/github/release/fiatnovum/Kambium?display_name=tag&style=flat-square"  alt="Downloads Badge">
  </a>
  <a aria-label="Stars" href="https://github.com/fiatnovum/Kambium/stargazers">
    <img src="https://img.shields.io/github/stars/fiatnovum/Kambium?style=flat-square"  alt="Stars Badge">
  </a>
  <a aria-label="Forks" href="https://github.com/fiatnovum/Kambium/network/members">
    <img src="https://img.shields.io/github/forks/fiatnovum/Kambium?style=flat-square" alt="Forks Badge">
  </a>
  <a aria-label="License" href="https://github.com/fiatnovum/Kambium/blob/main/LICENSE">
    <img src="https://img.shields.io/github/license/fiatnovum/Kambium?style=flat-square" alt="License Badge">
  </a>
</p>

This is a hard fork of [KTC V2](https://github.com/TypQxQ/KTC/) to fix general usabilty issues and add many new features.

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Major features:
<ul>
  <li>Support any type of toolchanger and any type of tool.</li>
  <li>Infinite levels of nested changers and tools with inheritance.</li>
  <li>Handles Tool temperature transfers on tool select/deselect with multiple heaters and offsets.</li>
  <li>Standby temperatures for parked tools.</li>
  <li>Handles multiple fans per tool and speed transfer between tools.</li>
  <li>Wait to reach temperature with configurable tolerance for tool.</li>
  <li>Unlimited parameters for each object, accesible by macros.</li>
  <li>Tool number maping. Remap a tool to another, no need to reslice.</li>
  <li>Persitance of state and statistics across restarts.</li>
</ul>

<br>

## Fork Bug Fixes & Features:

- Added optional tool presence and dock sensors with configurable button debounce and safety callbacks (`on_tool_drop_gcode`, `on_tool_mount_gcode`, `on_tool_dismount_gcode`, `on_reboot_tool_attached_gcode`, `on_tool_change_error_gcode`, `on_set_active_tool_gcode`)
- Added safety management commands (`KMB_SAFETY_UNLOCK`, `KMB_SAFETY_ENABLE`, `KMB_SAFETY_DISABLE`, `KMB_SAFETY_QUERY`) and toolchanger status fields (`safety_enabled`, `tool_present`)
- Integrated `kmb_tools_calibrate` for automated multi-tool X/Y/Z offset calibration (based on viesturz tools_calibrate) with optional single-axis probing, repeatability stats, and direct persistence to Kambium storage
- Added Kalico `klippy/plugins/` install support, stale symlink cleanup, and non-interactive (`-y`) Moonraker update support without overwriting external config files
- Added configurable save variables filename in `kmb_persisting.py`
- Added float temperature value support
- Added unit and integration test suite, GitHub Actions CI workflow, and PEP 484 type stubs
- (Bug) Fixed tool drops not triggering until after temperature waits
- (Bug) Fixed `KMB_T` command callback handling
- (Bug) Fixed default toolchanger failsafe and initialization check for toolchangers
- (Bug) Fixed toolchanger prefix collision during tool configuration
- (Bug) Fixed fan speed comparison, `init_offset` validation, `params_` inheritance, and `run_with_profile` recursion in `kmb_base.py`
- (Bug) Fixed `KambiumBaseToolClass` state check and `super()` call in `kmb_tool.py`
- (Bug) Fixed heater time stats not being written back, stats typos, missing internal function name, zero-division errors, and log handler closing in `kmb_log.py`
- (Bug) Fixed race condition on restart from a GUI causing Kambium to halt the startup process due to missing init values
- (Bug) Fixed installation script not being executable by default for Moonraker
- (cleanup) Moved `/extensions` to `/klippy/extras` to match standard Klipper extras repositories
- (cleanup) Removed deprecated tool offset/nudge/safety aliases and legacy config files

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Installation

The code requires Klipper to run on Python v.3 and is not compatible with Python v.2.

### 1\. Automatic install with Moonraker autoupdate support
Connect to your klipper machine using SSH and run this one line command:
```
cd ~/ && git clone https://github.com/fiatnovum/Kambium.git && bash ~/Kambium/install.sh
```

Configure away inside printer.cfg or a file referenced by it.

### 2\. Manual Install
Copy or link the python (`*.py`) files into the `\klipper\klippy\extras` directory.

Copy the macros inside the macros folder and reference them in printer.cfg.

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Minimum Configuration:
* At least one tool needs to be defined, ex:

 `[kmb_tool 0]`

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Help and community:
[The discution forums here on Github](https://github.com/fiatnovum/Kambium/discussions)

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Configuration Examples:
Configuration example can be found here:

* [Simple Configuration with one toolchanger](/config/example_config/simple/simple_example.cfg)
* [Full Configuration with one Toolchanger](/config/example_config/complete/complete_example.cfg)
* [Macros for T# toolchange](/config/example_config/TOOL_MACROS.cfg)

A full working example printer can be found at https://github.com/fiatnovum/Meteoroid

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) References:

**[Configuation Reference](./doc/configuration.md)**<br>
Explains all configurable options.

**[Command Reference](./doc/command_ref.md)**<br>
Lists all the commands available at runtime from Klipper.

**[Object state Reference](./doc/state_ref.md)**<br>
Lists all available object variables available to macros.

## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Related projects
  - [kTAMV - Klipper Tool Alignment (using) Machine Vision](https://github.com/TypQxQ/kTAMV)  allows X and Y allignment betwween multiple tools on a 3D printer using a camera that points up towards the nozzle from inside Klipper.

  - [Nudge](https://github.com/zruncho3d/nudge) A very useful probe that supports all three axis with simple hardware and only one endstop pin

  - [Query Endstop Continuesly in Klipper](https://github.com/TypQxQ/Query-Endstop-Continuesly-in-Klipper) Klipper module that adds a G-code command so Klipper will pause until specified endstop is in selected state, triggered or not triggered. Alternativley it can query a specified amount of times.

  - [KTC V2](https://github.com/TypQxQ/KTC/) What this was forked from

  - [Meteoroid](https://github.com/fiatnovum/Meteoroid) The toolchanging 3D printer that started this fork, because I wanted something modern and flexible


## ![#f98b00](/doc/f98b00.png) ![#fe3263](/doc/fe3263.png) ![#0fefa9](/doc/0fefa9.png) ![#085afe](/doc/085afe.png) Limitations
  - T<index> commands need to be added by macros. Mainsail looks for `[gcode_macros T#]` inside the printer config. Adding a gcode_macro component for the tool at runtime will not work with current implementation of Mainsail and no button will show up. Therefore KMB_T<index> should be manuly called by a corresponding T<index> script as in the [Macros for T# toolchange example](/config/example_config/TOOL_MACROS.cfg).

  - Saving to configuration files does not work in Klipper when the section is not in printer.cfg. That is the reason of the persistent storage. This enables organized and distributable configuration files.
