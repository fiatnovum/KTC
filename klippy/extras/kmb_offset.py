# Kambium - Tool Changer for Klipper
# Internal gcode_move transform offset applier and phase-scoped macro hooks
#
# Copyright (C) 2026 Asher Edwards <asher@fiatnovum.com>
#
# This file may be distributed under the terms of the GNU GPLv3 license.
#
from __future__ import annotations
import contextlib
import typing

if typing.TYPE_CHECKING:
    try:
        from klippy import gcode
    except (ImportError, ValueError):
        from ...klipper.klippy import gcode
    from . import kmb

_AXIS_NAMES = ("X", "Y", "Z")


def _parse_axis_flags(gcmd: "gcode.GCodeCommand") -> list[bool]:
    """Parse optional AXIS= parameter (e.g. X, XY, XYZ, ALL) from gcmd. Defaults to all three axes."""
    axis_param = gcmd.get("AXIS", None)
    if axis_param is not None:
        axis_upper = str(axis_param).upper()
        if "ALL" in axis_upper:
            return [True, True, True]
        return [axis in axis_upper for axis in _AXIS_NAMES]
    return [True, True, True]


class KambiumOffsetTransform:
    """Lightweight gcode_move move_transform wrapper for Kambium tool offsets.

    Chains cleanly with bed_mesh / skew_correction via next_transform.
    Keeps Kambium's offset orthogonal to gcode_move.homing_position so user
    babystepping, SET_GCODE_OFFSET Z=0, and RESTORE_GCODE_STATE cannot wipe
    or drift Kambium's applied offset.
    """

    def __init__(self, printer, kambium: "kmb.Kambium"):
        self.printer = printer
        self.kambium = kambium
        self.gcode_move = None
        self.next_transform = None
        self._installed: bool = False
        self._active_offset: list[float] = [0.0, 0.0, 0.0]
        self._frame_stack: list[dict[str, typing.Any]] = []

    @property
    def installed(self) -> bool:
        return self._installed

    @property
    def active_offset(self) -> list[float]:
        return list(self._active_offset)

    @property
    def current_frame_explicitly_applied(self) -> bool:
        return bool(self._frame_stack and self._frame_stack[-1].get("explicit_apply", False))

    def install(self) -> bool:
        """Install this transform on gcode_move, wrapping any existing transform
        (such as bed_mesh or skew_correction) via next_transform."""
        if self._installed:
            return True
        gmove = self.printer.lookup_object("gcode_move", None)
        if gmove is None or not hasattr(gmove, "set_move_transform"):
            return False
        self.gcode_move = gmove
        self.next_transform = gmove.set_move_transform(self, force=True)
        self._installed = True
        return True

    def move(self, newpos, speed):
        """Apply Kambium's active offset before forwarding to next_transform."""
        ox, oy, oz = self._active_offset
        transformed = [
            newpos[0] + ox,
            newpos[1] + oy,
            newpos[2] + oz,
            newpos[3],
        ]
        self.next_transform.move(transformed, speed)

    def get_position(self):
        """Reverse Kambium's active offset on positions read back from next_transform."""
        pos = list(self.next_transform.get_position())
        ox, oy, oz = self._active_offset
        pos[0] -= ox
        pos[1] -= oy
        pos[2] -= oz
        return pos

    def set_active_offset(self, offset: list[float]):
        """Atomically update the active offset and call gcode_move.reset_last_position()."""
        new_offset = [round(float(offset[i]), 6) for i in range(3)]
        if new_offset == self._active_offset:
            return
        self._active_offset = new_offset
        if self._installed and self.gcode_move is not None:
            reset = getattr(self.gcode_move, "reset_last_position", None)
            if callable(reset):
                reset()

    def push_frame(
        self,
        offset: typing.Optional[list[float]] = None,
        pending_selection: typing.Optional[tuple] = None,
    ):
        """Push the current offset frame onto the stack and optionally switch to offset."""
        self._frame_stack.append({
            "offset": list(self._active_offset),
            "explicit_apply": False,
            "pending_selection": pending_selection,
        })
        if offset is not None:
            self.set_active_offset(offset)

    def pop_frame(self) -> typing.Optional[dict[str, typing.Any]]:
        """Pop and restore the previous offset frame from the stack."""
        if not self._frame_stack:
            return None
        frame = self._frame_stack.pop()
        self.set_active_offset(frame["offset"])
        return frame

    def mark_explicit_apply(self):
        """Record that the active macro scope explicitly modified the offset frame."""
        if self._frame_stack:
            self._frame_stack[-1]["explicit_apply"] = True

    @contextlib.contextmanager
    def with_pending_selection(self):
        """Temporarily expose the active frame's pending_selection for live reads
        without mutating persistent state or firing setters."""
        pending = (
            self._frame_stack[-1].get("pending_selection")
            if self._frame_stack
            else None
        )
        if pending is None:
            yield
            return
        tc, tool = pending
        if tc is None:
            yield
            return
        old_selected = tc._selected_tool
        root_tc = tc.get_root_toolchanger() if hasattr(tc, "get_root_toolchanger") else None
        old_seq = root_tc._activation_seq if root_tc is not None else 0
        tc._selected_tool = tool
        if root_tc is not None and tool not in self.kambium.INVALID_TOOLS:
            root_tc._activation_seq = self.kambium._activation_seq + 1
        try:
            yield
        finally:
            tc._selected_tool = old_selected
            if root_tc is not None:
                root_tc._activation_seq = old_seq

    def preview_global_offset(self) -> list[float]:
        """Compute global_offset including the active frame's pending_selection
        without mutating persistent state or firing setters."""
        with self.with_pending_selection():
            return list(self.kambium.global_offset)

    @contextlib.contextmanager
    def scoped_frame(
        self,
        offset: typing.Optional[list[float]] = None,
        pending_selection: typing.Optional[tuple] = None,
    ):
        """Context manager guaranteeing the previous offset frame is restored on error."""
        self.push_frame(offset, pending_selection=pending_selection)
        frame = self._frame_stack[-1]
        try:
            yield frame
        finally:
            if self._frame_stack and self._frame_stack[-1] is frame:
                self._frame_stack.pop()
                self.set_active_offset(frame["offset"])

    def sync_from_kambium(self):
        """Apply Kambium's computed global_offset (including any pending selection) to this transform."""
        if not self._installed:
            return
        self.set_active_offset(self.preview_global_offset())


def _resolve_scope_offset(
    kambium: "kmb.Kambium", gcmd: "gcode.GCodeCommand"
) -> typing.Tuple[typing.Optional[list[float]], bool]:
    """Resolve an optional target scope (GLOBAL, GROUP, TOOLCHANGER, TOOL/T).

    Uses the active frame's pending_selection so GROUP=, TOOLCHANGER=, GLOBAL=1,
    and default scopes see live values during select()/deselect() macros.
    Returns (offset_list, had_explicit_scope).
    """
    with kambium.offset_transform.with_pending_selection():
        global_flag = gcmd.get("GLOBAL", None)
        if global_flag is not None and kambium.parse_bool(str(global_flag)):
            return list(kambium.global_offset), True

        group_name = gcmd.get("GROUP", None)
        if group_name is not None:
            groups = kambium.get_active_offset_groups()
            info = groups.get(str(group_name).strip())
            return (list(info["offset"]) if info is not None else [0.0, 0.0, 0.0]), True

        tc = kambium.get_toolchanger_from_gcmd(gcmd, explicit=True)
        tool = kambium.get_tool_from_gcmd(gcmd, explicit=True)
        if tool is not None:
            return list(tool.effective_offset), True
        if tc is not None:
            return list(tc.effective_offset), True

        return None, False


def _format_xyz(values: typing.Sequence[float]) -> str:
    return f"X={float(values[0]):.6f} Y={float(values[1]):.6f} Z={float(values[2]):.6f}"


def format_offsets_status(
    kambium: "kmb.Kambium",
    toolchanger=None,
    tool=None,
) -> str:
    """Format a human-readable offset status report for KMB_DEBUG_OFFSETS."""
    transform = kambium.offset_transform
    with transform.with_pending_selection():
        global_offset = kambium.global_offset
        groups = kambium.get_active_offset_groups()
        uses_internal = kambium.uses_internal_tool_offset()
        if transform.installed:
            transform_status = f"INSTALLED ({_format_xyz(transform.active_offset)})"
        elif uses_internal:
            transform_status = f"ENABLED (not installed, {_format_xyz(transform.active_offset)})"
        else:
            transform_status = "DISABLED (apply_tool_offset: False)"

        lines = [
            "// --- Kambium OFFSET STATUS ---",
            f"// Global Offset: {_format_xyz(global_offset)}",
            f"// Applied Transform: {transform_status}",
        ]

        if toolchanger is None and tool is None:
            if groups:
                lines.append("// Active Offset Groups:")
                for group_name, info in groups.items():
                    lines.append(
                        f"//   {group_name}: {_format_xyz(info['offset'])} "
                        f"(tc={info['toolchanger']}, active_tool={info['active_tool']}, "
                        f"axes={info['offset_axes']})"
                    )
            else:
                lines.append("// Active Offset Groups: None")

        if tool is not None:
            tc_name = tool.toolchanger.name if getattr(tool, "toolchanger", None) else "None"
            lines.append(
                f"// Tool {tool.name} (T{tool.number}, tc={tc_name}):"
            )
            lines.append(f"//   local:     {_format_xyz(tool.offset)}")
            lines.append(f"//   effective: {_format_xyz(tool.effective_offset)}")
            return "\n".join(lines)

        if toolchanger is not None:
            tcs = [toolchanger]
        else:
            tcs = list(kambium.all_toolchangers.values())

        if tcs:
            lines.append("// Toolchangers:")
            for tc in tcs:
                sel = getattr(tc, "selected_tool", None)
                sel_name = (
                    sel.name
                    if sel is not None and sel not in tc.INVALID_TOOLS
                    else "None"
                )
                parent_tool = getattr(tc, "parent_tool", None)
                parent_info = f", parent_tool={parent_tool.name}" if parent_tool is not None else ""
                lines.append(
                    f"//   {tc.name} (group={tc.offset_group}, axes={tc.offset_axes}, "
                    f"selected={sel_name}{parent_info}):"
                )
                lines.append(f"//     local:     {_format_xyz(tc.offset)}")
                lines.append(f"//     effective: {_format_xyz(tc.effective_offset)}")
        else:
            lines.append("// Toolchangers: None")

        tools = [
            t
            for t in kambium.all_tools.values()
            if t not in kambium.INVALID_TOOLS
            and (toolchanger is None or getattr(t, "toolchanger", None) is toolchanger)
        ]
        if tools:
            lines.append("// Tools:")
            for t in tools:
                tc_name = t.toolchanger.name if getattr(t, "toolchanger", None) else "None"
                lines.append(
                    f"//   {t.name} (T{t.number}, tc={tc_name}): "
                    f"local=[{_format_xyz(t.offset)}] "
                    f"effective=[{_format_xyz(t.effective_offset)}]"
                )
        else:
            lines.append("// Tools: None")

        return "\n".join(lines)


def register_commands(kambium: "kmb.Kambium"):
    """Register KMB_DEBUG_OFFSETS and (when enabled) KMB_DISABLE_OFFSET / KMB_TOOL_OFFSET_APPLY."""
    gcode = kambium.gcode
    printer = kambium.printer

    cmd_debug_help = (
        "[TOOLCHANGER=<name>] [TOOL=<name> | T=<index>]\n"
        "Report computed global, applied transform, offset group, toolchanger, and tool offsets."
    )

    def cmd_KMB_DEBUG_OFFSETS(gcmd: "gcode.GCodeCommand"):
        try:
            tc_name = gcmd.get("TOOLCHANGER", None)
            tc = None
            if tc_name is not None:
                tc = kambium.get_toolchanger_by_name(tc_name)
                if tc is None:
                    raise gcmd.error(f"Toolchanger {tc_name} not found")
            tool = kambium.get_tool_from_gcmd(
                gcmd, allow_invalid_active_tool=False, explicit=True
            )
            gcmd.respond_info(
                format_offsets_status(kambium, toolchanger=tc, tool=tool)
            )
        except Exception as e:
            raise printer.command_error(
                f"Error querying offsets with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    gcode.register_command("KMB_DEBUG_OFFSETS", cmd_KMB_DEBUG_OFFSETS, desc=cmd_debug_help)

    if not kambium.uses_internal_tool_offset():
        return

    cmd_disable_help = (
        "[AXIS=ALL|XYZ] [TOOL=<name>|T=<index>] "
        "[TOOLCHANGER=<name>] [GROUP=<name>]\n"
        "Disable Kambium's applied offset for the given axes (default XYZ) "
        "or subtract the specified scope's contribution."
    )

    def cmd_KMB_DISABLE_OFFSET(gcmd: "gcode.GCodeCommand"):
        try:
            transform = kambium.offset_transform
            axes = _parse_axis_flags(gcmd)
            scope_offset, has_scope = _resolve_scope_offset(kambium, gcmd)
            new_offset = transform.active_offset
            if has_scope and scope_offset is not None:
                for i in range(3):
                    if axes[i]:
                        new_offset[i] -= float(scope_offset[i])
            else:
                for i in range(3):
                    if axes[i]:
                        new_offset[i] = 0.0
            transform.set_active_offset(new_offset)
            transform.mark_explicit_apply()
            kambium.log.debug(f"Applied offset: {transform.active_offset}")
        except Exception as e:
            raise printer.command_error(
                f"Error disabling offset with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    cmd_apply_help = (
        "[TOOL=<name>|T=<index>] [TOOLCHANGER=<name>] [GROUP=<name>|GLOBAL=1] "
        "[AXIS=ALL|XYZ]\n"
        "Apply the offset of the specified tool, toolchanger, offset_group, or "
        "computed global offset (default) on the given axes (default XYZ)."
    )

    def cmd_KMB_TOOL_OFFSET_APPLY(gcmd: "gcode.GCodeCommand"):
        try:
            transform = kambium.offset_transform
            axes = _parse_axis_flags(gcmd)
            scope_offset, has_scope = _resolve_scope_offset(kambium, gcmd)
            target = (
                scope_offset
                if (has_scope and scope_offset is not None)
                else transform.preview_global_offset()
            )
            new_offset = transform.active_offset
            for i in range(3):
                if axes[i]:
                    new_offset[i] = float(target[i])
            transform.set_active_offset(new_offset)
            transform.mark_explicit_apply()
            kambium.log.debug(f"Applied offset: {transform.active_offset}")
        except Exception as e:
            raise printer.command_error(
                f"Error applying offset with command {gcmd.get_commandline()}: {str(e)}"
            ) from e

    for cmd, func, desc in (
        ("KMB_DISABLE_OFFSET", cmd_KMB_DISABLE_OFFSET, cmd_disable_help),
        ("KMB_TOOL_OFFSET_APPLY", cmd_KMB_TOOL_OFFSET_APPLY, cmd_apply_help),
    ):
        gcode.register_command(cmd, func, desc=desc)
