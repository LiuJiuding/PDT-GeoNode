# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""One unbound Node Editor keymap item.

The add-on never assigns a shortcut.  The item exists so the operator can be
found in Preferences > Keymap and bound by the user; ``type="NONE"`` is what the
Keymap editor itself writes for a freshly added item.  This follows
``pdt_mmb_info/keymap.py`` (MMB-8).
"""

from __future__ import annotations

import bpy

from .utils.constants import KEYMAP_ITEM, KEYMAP_NAME, KEYMAP_SPACE_TYPE, SESSION_OP_IDNAME

_addon_keymap_items: list = []


def _keyconfig(name):
    try:
        keyconfigs = bpy.context.window_manager.keyconfigs
    except Exception:  # noqa: BLE001
        return None
    return getattr(keyconfigs, name, None)


def _node_editor_keymaps(keyconfig):
    if keyconfig is None:
        return []
    return [
        keymap for keymap in keyconfig.keymaps
        if keymap.name == KEYMAP_NAME and keymap.space_type == KEYMAP_SPACE_TYPE
    ]


def _addon_keymap(create=True):
    keyconfig = _keyconfig("addon")
    if keyconfig is None:
        return None
    found = _node_editor_keymaps(keyconfig)
    if found:
        return found[0]
    if not create:
        return None
    return keyconfig.keymaps.new(
        name=KEYMAP_NAME, space_type=KEYMAP_SPACE_TYPE, region_type="WINDOW"
    )


def register():
    keymap = _addon_keymap()
    if keymap is None:
        return 0
    for item in keymap.keymap_items:
        if item.idname == SESSION_OP_IDNAME:
            # RNA wrappers are re-created per access, so `is` never holds; compare
            # the underlying pointers instead (docs-tests found the duplicate
            # bookkeeping entry: harmless for removal, but confusing in tests).
            for existing_keymap, existing in _addon_keymap_items:
                if (
                    existing_keymap.as_pointer() == keymap.as_pointer()
                    and existing.as_pointer() == item.as_pointer()
                ):
                    return 0
            _addon_keymap_items.append((keymap, item))
            return 0
    item = keymap.keymap_items.new(SESSION_OP_IDNAME, **KEYMAP_ITEM)
    _addon_keymap_items.append((keymap, item))
    return 1


def unregister():
    for keymap, item in list(_addon_keymap_items):
        try:
            keymap.keymap_items.remove(item)
        except Exception:  # noqa: BLE001
            pass
    _addon_keymap_items.clear()


def binding_is_active(context=None):
    """True when the user has assigned a real key to our unbound item."""
    context = context or bpy.context
    for _keymap, item in _addon_keymap_items:
        if getattr(item, "type", "NONE") not in {"NONE", ""}:
            return True
    return False
