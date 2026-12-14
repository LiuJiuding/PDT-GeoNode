# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The add-on's only setting.

The sampling, the display conversion and the readout are native
(`VIEW3D_OT_color_probe`); nothing here changes how the tool measures. `Default Shortcut` exists
because the shortcut has to live in a keyconfig, and a keyconfig item needs an owner: turn it off
and the item stays in Preferences > Keymap (unbound) for the user to assign.
"""

from __future__ import annotations

import bpy

ADDON_ID = "pdt_color_probe"


def use_default_shortcut() -> bool:
    try:
        addon = bpy.context.preferences.addons[ADDON_ID]
    except Exception:  # noqa: BLE001 - not enabled / headless probe
        return True
    preferences = getattr(addon, "preferences", None)
    return bool(getattr(preferences, "use_default_shortcut", True))


class PDT_ColorProbePreferences(bpy.types.AddonPreferences):
    bl_idname = ADDON_ID

    use_default_shortcut: bpy.props.BoolProperty(
        name="Default Shortcut",
        description=(
            "Bind Ctrl+Shift+X in the 3D Viewport to Sample Color. Off leaves the item unbound "
            "so it can be assigned in Preferences > Keymap"
        ),
        default=True,
    )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False
        layout.prop(self, "use_default_shortcut")
        layout.separator()
        layout.label(text="The tool itself lives in the 3D Viewport's View menu.", icon="INFO")


classes = (PDT_ColorProbePreferences,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
