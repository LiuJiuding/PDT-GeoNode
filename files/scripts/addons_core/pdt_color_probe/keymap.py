# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""One 3D View keymap item: `Ctrl+Shift+X` for the native `view3d.color_probe`.

The operator (`VIEW3D_OT_color_probe`) is part of the build, so it is already reachable from the
View menu and from the search menu; what it cannot ship is a key. `Ctrl+Shift+X` was free in the
default 3D View keymap when this was added (2026-12-12, checked against the default, addon and
user keyconfigs: no item with `X` + Ctrl + Shift).

The item goes into the **addon** keyconfig, never the user one, so nothing the user configured is
touched; `Default Shortcut` in the preferences turns the binding off and leaves the item unbound
(findable in Preferences > Keymap > 3D View > PDT Color Probe).
"""

from __future__ import annotations

import bpy

from . import preferences

OPERATOR_IDNAME = "view3d.color_probe"
KEYMAP_NAME = "3D View"
KEYMAP_SPACE_TYPE = "VIEW_3D"
KEYMAP_ITEM = {"type": "X", "value": "PRESS", "ctrl": True, "shift": True}

_addon_keymap_items: list = []


def _addon_keyconfig():
    try:
        return bpy.context.window_manager.keyconfigs.addon
    except Exception:  # noqa: BLE001 - background/startup
        return None


def _keymap(create=True):
    keyconfig = _addon_keyconfig()
    if keyconfig is None:
        return None
    for keymap in keyconfig.keymaps:
        if keymap.name == KEYMAP_NAME and keymap.space_type == KEYMAP_SPACE_TYPE:
            return keymap
    if not create:
        return None
    return keyconfig.keymaps.new(
        name=KEYMAP_NAME, space_type=KEYMAP_SPACE_TYPE, region_type="WINDOW"
    )


def register() -> int:
    """Add the item once; returns how many items were added (0 when already present)."""
    keymap = _keymap()
    if keymap is None:
        return 0
    for _keymap_ref, item in _addon_keymap_items:
        try:
            item.as_pointer()
            return 0
        except Exception:  # noqa: BLE001 - a stale wrapper: drop it and look again
            continue
    _addon_keymap_items.clear()
    for item in keymap.keymap_items:
        if item.idname == OPERATOR_IDNAME:
            item.active = preferences.use_default_shortcut()
            _addon_keymap_items.append((keymap, item))
            return 0
    try:
        item = keymap.keymap_items.new(OPERATOR_IDNAME, **KEYMAP_ITEM)
    except Exception:  # noqa: BLE001 - the operator is not registered (official build)
        return 0
    item.active = preferences.use_default_shortcut()
    _addon_keymap_items.append((keymap, item))
    return 1


def unregister() -> None:
    for keymap, item in list(_addon_keymap_items):
        try:
            keymap.keymap_items.remove(item)
        except Exception:  # noqa: BLE001 - already gone
            pass
    _addon_keymap_items.clear()


def binding_is_active() -> bool:
    """True when the item is bound *and* active, i.e. the shortcut really fires."""
    for _keymap_ref, item in _addon_keymap_items:
        try:
            if str(getattr(item, "type", "NONE")) != "NONE" and bool(item.active):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False
