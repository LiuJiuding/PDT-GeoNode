# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Small shared helpers."""

from __future__ import annotations

import bpy


def tag_all_redraw():
    """Redraw every editor this add-on paints in."""
    win = bpy.context.window
    if not win or not win.screen:
        return
    for area in win.screen.areas:
        if area.type in {"VIEW_3D", "NODE_EDITOR", "PREFERENCES"}:
            area.tag_redraw()


def tag_view3d_redraw():
    win = bpy.context.window
    if not win or not win.screen:
        return
    for area in win.screen.areas:
        if area.type == "VIEW_3D":
            area.tag_redraw()


def undo_push(message="PDT Viewer State"):
    """Environment-safe undo push (operators may not be available on load)."""
    try:
        bpy.ops.ed.undo_push(message=message)
        return True
    except Exception:  # noqa: BLE001 - undo is a convenience, never a requirement
        return False
