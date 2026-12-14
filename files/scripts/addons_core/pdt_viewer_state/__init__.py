# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""PDT Viewer State - a template library for Houdini-style viewer states.

The goal is not one gizmo: it is a **template library** so that writing a viewport
viewer state for a node is a small class, and installing/managing it is a registry
entry.  The library ships one state (``Transform Geometry``) as its reference.

Where things live (one file per concern):

    framework/state.py       ViewerState: the class a new state subclasses
    framework/handles.py     ControlGroup + declarative 3D handles (arrow / plane / ring / box)
    framework/guide.py       guide geometry (lines / rings / arcs / points / labels)
    framework/interaction.py the generic drag maths (axis, plane, ring, scale, snapping)
    framework/registry.py    "install / list / enable" a state
    framework/hud.py         the read-only hint bar (title, active group, shortcuts)
    gizmo.py                 the generic VIEW_3D gizmo group + handle gizmo
    session.py               the fixed target and its lifetime
    states/                  built-in states (transform.py is the reference)
    templates/viewer_state.py a copy-me template (two control groups + a guide)
    preferences.py           settings + the installed-state manager panel
    keymap.py                the one unbound keymap item (the user assigns the key)
    interface.py             the hint + guide draw hooks
    operators/session.py     the modal session operator (Esc + state shortcuts)
    hit_test.py              which node is under the cursor

The decisions are the user's: L0 spec in ``tools/pdt/spec/`` (to be written) ->
``tools/pdt/docs/manual/operators/viewer_state.md`` (L1) -> the implementation.
"""

from __future__ import annotations

import bpy

from . import gizmo, interface, keymap, operators, preferences, states
from .utils.constants import ADDON_LABEL, REMINDER

bl_info = {
    # NOTE: every value must be a Python literal - Blender's add-on scanner runs
    # `ast.literal_eval()` over this dict and silently drops the add-on when it
    # cannot (measured: a name built from a constant raises "AST error parsing
    # bl_info", so the add-on never shows up in Preferences).
    "name": "PDT Viewer State",
    "author": "PDT",
    "version": (1, 0, 0),
    "blender": (5, 3, 0),
    "location": "Node Editor > assign a shortcut, hover a node with a viewer state",
    "description": "Houdini-style viewer states: template library + native-looking viewport handles",
    "category": "Node",
}

_REGISTERED = False


def register():
    global _REGISTERED
    states.register()        # pure Python registry; no bpy classes involved
    preferences.register()
    gizmo.register()
    operators.register()
    keymap.register()
    interface.register()
    _REGISTERED = True
    print(f"{ADDON_LABEL}: registered. {REMINDER}")


def unregister():
    global _REGISTERED
    try:
        from . import session

        session.end()
    except Exception:  # noqa: BLE001
        pass
    interface.unregister()
    keymap.unregister()
    operators.unregister()
    gizmo.unregister()
    preferences.unregister()
    states.unregister()
    _REGISTERED = False


def register_once():
    """Register the add-on if it is not registered yet (test/QA scripts).

    ``addon_utils.enable()`` is the normal path; a bare ``--python`` script has no
    add-on manager entry, so it calls this instead.  Returns True when it did work.
    """
    global _REGISTERED
    if _REGISTERED:
        return False
    register()
    return True


if __name__ == "__main__":
    register()
