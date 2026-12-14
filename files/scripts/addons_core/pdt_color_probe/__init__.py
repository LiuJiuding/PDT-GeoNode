# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""PDT Color Probe: the shortcut for the viewport's "Sample Color".

The tool itself is **native**: `VIEW3D_OT_color_probe`
(`source/blender/editors/space_view3d/view3d_color_probe.cc`) reads the pixel from the region's
own `GPUViewport` colour texture and draws its readout with `ED_image_draw_info()` - the same bar
the image editor's colour picker draws. There is therefore no UI in this add-on; it only puts
`Ctrl+Shift+X` on the operator (addon keyconfig only, never the user one) and lets the binding be
turned off, because a shortcut is the one thing a C++ operator cannot ship by itself.

The history of this file is worth knowing: an earlier version did the sampling in Python (an
offscreen re-render + PyOpenColorIO for the display value). It could not read a Cycles viewport -
that render is asynchronous, so every offscreen draw came back black - and it re-rendered the
viewport on every mouse move. Both went away when the read moved into C++.

Where things live:

    __init__.py      bl_info + register()/unregister()/register_once()
    preferences.py   the one setting: `Default Shortcut`
    keymap.py        the Ctrl+Shift+X item in the addon keyconfig
"""

from __future__ import annotations

import bpy

from . import keymap, preferences

bl_info = {
    "name": "PDT Color Probe",
    "author": "PDT",
    "version": (2, 0, 0),
    "blender": (5, 2, 0),
    "location": "3D Viewport > Ctrl+Shift+X (View menu > Sample Color)",
    "description": "Shortcut for the viewport colour picker: scene linear + OCIO display value",
    "category": "3D View",
}

#: Everything this add-on registers; each module owns its own list.
_CLASSES = preferences.classes


def register() -> None:
    preferences.register()
    added = keymap.register()
    if not keymap.binding_is_active():
        print(
            "PDT color probe: the shortcut is unbound - assign one in "
            "Preferences > Keymap > 3D View > PDT Color Probe"
        )
    print(f"PDT color probe: {bl_info['name']} {'.'.join(str(v) for v in bl_info['version'])}"
          f" ({added} keymap item)")


def unregister() -> None:
    keymap.unregister()
    preferences.unregister()


def register_once() -> None:
    """Idempotent registration: the test suite imports the package directly."""
    if hasattr(bpy.types, "PDT_ColorProbePreferences"):
        return
    register()
