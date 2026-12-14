# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The viewport paint hooks while a session runs: hint bar (2D) and guides (3D).

Two draw handlers, no event handling: the hint bar is read-only, and the guide
layer is rebuilt from the live state every redraw (3D pass), with its labels
projected and printed in the 2D pass.  Mouse input belongs entirely to the gizmos
and the session operator (which only handles Esc + the state's shortcuts).
"""

from __future__ import annotations

import bpy

from . import session
from .framework import hud
from .framework.guide import Guide

_HINT_HANDLE = None
_GUIDE_HANDLE = None
#: Labels from the guide built in the last 3D pass, printed in the 2D pass.
_GUIDE = None


def draw_hints():
    state = session.active_state()
    if state is None:
        return
    context = bpy.context
    if context.area is None or context.area.type != "VIEW_3D":
        return
    try:
        hud.draw(context, state)
    except Exception:  # noqa: BLE001 - a hint-bar bug must never take the viewport down
        import traceback

        traceback.print_exc()
    if _GUIDE is not None:
        try:
            _GUIDE.draw_labels(context)
        except Exception:  # noqa: BLE001
            import traceback

            traceback.print_exc()


def draw_guides():
    """Build and draw the state's 3D guide geometry (POST_VIEW = world space)."""
    global _GUIDE
    state = session.active_state()
    if state is None:
        _GUIDE = None
        return
    try:
        guide = Guide()
        state.draw_guide(guide)
        guide.draw_3d()
        _GUIDE = guide
    except Exception:  # noqa: BLE001 - a guide bug must never take the viewport down
        import traceback

        traceback.print_exc()
        _GUIDE = None


def reset():
    global _GUIDE
    hud.reset()
    _GUIDE = None


def register():
    global _HINT_HANDLE, _GUIDE_HANDLE
    if _HINT_HANDLE is None:
        _HINT_HANDLE = bpy.types.SpaceView3D.draw_handler_add(draw_hints, (), "WINDOW", "POST_PIXEL")
    if _GUIDE_HANDLE is None:
        _GUIDE_HANDLE = bpy.types.SpaceView3D.draw_handler_add(draw_guides, (), "WINDOW", "POST_VIEW")


def unregister():
    global _HINT_HANDLE, _GUIDE_HANDLE
    for attr, stage in (("_HINT_HANDLE", "POST_PIXEL"), ("_GUIDE_HANDLE", "POST_VIEW")):
        handle = globals()[attr]
        if handle is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")
            except Exception:  # noqa: BLE001
                pass
            globals()[attr] = None
    reset()
