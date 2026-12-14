# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Add-on preferences: hint bar, handle orientation/size, snapping, state manager.

This is also the "manage installed viewer states" surface: every state registered
with :mod:`..framework.registry` is listed, with its node type, and can be enabled
or disabled per user.  A state stays registered while disabled - the toggle only
gates :func:`..framework.registry.is_enabled`, so re-enabling needs no reimport.
"""

from __future__ import annotations

import math

import bpy
from bpy.props import BoolProperty, FloatProperty, StringProperty
from bpy.types import AddonPreferences, Operator

from .framework import registry
from .utils.constants import (
    ADDON_MODULE,
    DEFAULT_SNAP_ROTATE,
    DEFAULT_SNAP_SCALE,
    DEFAULT_SNAP_TRANSLATE,
    REMINDER,
    RESET_STATE_OP_IDNAME,
    TOGGLE_STATE_OP_IDNAME,
)


def get_prefs(context=None):
    """The add-on preferences, or None when the add-on is not enabled."""
    context = context or bpy.context
    try:
        prefs = context.preferences.addons[ADDON_MODULE].preferences
    except Exception:  # noqa: BLE001 - headless import without registration
        return None
    return prefs


# --------------------------------------------------------------------- helpers
def _disabled_ids(prefs) -> set:
    raw = getattr(prefs, "disabled_states", "") or ""
    return {token.strip() for token in raw.split(",") if token.strip()}


def _write_disabled_ids(prefs, ids) -> None:
    prefs.disabled_states = ",".join(sorted(ids))


def state_is_enabled(state_id, context=None) -> bool:
    prefs = get_prefs(context)
    if prefs is None:
        return True
    return state_id not in _disabled_ids(prefs)


def set_state_enabled(state_id, enabled, context=None) -> None:
    prefs = get_prefs(context)
    if prefs is None:
        return
    ids = _disabled_ids(prefs)
    if enabled:
        ids.discard(state_id)
    else:
        ids.add(state_id)
    _write_disabled_ids(prefs, ids)


def snap_steps() -> dict:
    """Snapping steps; rotation is in radians because the drag maths is."""
    prefs = get_prefs()
    if prefs is None:
        return {
            "translate": DEFAULT_SNAP_TRANSLATE,
            "rotate": math.radians(DEFAULT_SNAP_ROTATE),
            "scale": DEFAULT_SNAP_SCALE,
        }
    return {
        "translate": max(float(prefs.snap_translate), 1e-4),
        "rotate": math.radians(max(float(prefs.snap_rotate), 0.01)),
        "scale": max(float(prefs.snap_scale), 1e-4),
    }


def hud_scale() -> float:
    prefs = get_prefs()
    return float(prefs.hud_scale) if prefs is not None else 1.0


def handle_size() -> float:
    prefs = get_prefs()
    return float(prefs.handle_size) if prefs is not None else 1.0


def show_hints() -> bool:
    prefs = get_prefs()
    return bool(prefs.show_hints) if prefs is not None else True


# --------------------------------------------------------------------- operator
class PDT_OT_viewer_state_toggle_state(Operator):
    """Enable or disable one registered viewer state"""

    bl_idname = TOGGLE_STATE_OP_IDNAME
    bl_label = "Toggle Viewer State"
    bl_options = {"REGISTER"}

    state_id: StringProperty(name="State", default="")

    def execute(self, context):
        cls = registry.state_by_id(self.state_id)
        if cls is None:
            self.report({"WARNING"}, "No such viewer state")
            return {"CANCELLED"}
        enabled = not registry.is_enabled(cls, context)
        set_state_enabled(cls.bl_idname, enabled, context)
        self.report({"INFO"}, f"{cls.label or cls.bl_idname}: {'enabled' if enabled else 'disabled'}")
        return {"FINISHED"}


class PDT_OT_viewer_state_reset_state(Operator):
    """Restore every viewer-state preference to its default"""

    bl_idname = RESET_STATE_OP_IDNAME
    bl_label = "Reset Viewer State Settings"
    bl_options = {"REGISTER"}

    def execute(self, context):
        prefs = get_prefs(context)
        if prefs is not None:
            prefs.disabled_states = ""
            prefs.show_hints = True
            prefs.handle_size = 1.0
            prefs.hud_scale = 1.0
            prefs.snap_translate = DEFAULT_SNAP_TRANSLATE
            prefs.snap_rotate = DEFAULT_SNAP_ROTATE
            prefs.snap_scale = DEFAULT_SNAP_SCALE
        return {"FINISHED"}


# --------------------------------------------------------------------- panel
class PDTViewerStatePreferences(AddonPreferences):
    """Settings plus the installed-state list."""

    bl_idname = ADDON_MODULE

    show_hints: BoolProperty(
        name="Show Hint Bar",
        description=(
            "Draw the read-only hint bar (title, active control group, shortcut list) "
            "in the 3D viewport while a session is active"
        ),
        default=True,
    )
    handle_size: FloatProperty(
        name="Handle Size",
        description="Size of the viewport handles (1.0 = Blender's native transform-gizmo size)",
        default=1.0,
        min=0.4,
        max=2.5,
    )
    hud_scale: FloatProperty(
        name="Hint Scale",
        description="Size of the hint bar (text and chip rows)",
        default=1.0,
        min=0.6,
        max=2.0,
    )
    snap_translate: FloatProperty(
        name="Translate Step",
        description="World-unit step while snapping (hold Ctrl)",
        default=DEFAULT_SNAP_TRANSLATE,
        min=0.0001,
        max=100.0,
        precision=4,
    )
    snap_rotate: FloatProperty(
        name="Rotate Step",
        description="Angle step in degrees while snapping (hold Ctrl)",
        default=DEFAULT_SNAP_ROTATE,
        min=0.01,
        max=180.0,
    )
    snap_scale: FloatProperty(
        name="Scale Step",
        description="Scale-factor step while snapping (hold Ctrl)",
        default=DEFAULT_SNAP_SCALE,
        min=0.0001,
        max=10.0,
        precision=4,
    )
    disabled_states: StringProperty(
        name="Disabled States",
        description="Comma separated bl_idnames of viewer states the user disabled",
        default="",
        options={"HIDDEN"},
    )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.use_property_decorate = False

        col = layout.column(align=True)
        col.label(text="Viewport")
        col.prop(self, "show_hints")
        col.prop(self, "handle_size")
        col.prop(self, "hud_scale")

        col = layout.column(align=True)
        col.label(text="Snapping (hold Ctrl)")
        col.prop(self, "snap_translate")
        col.prop(self, "snap_rotate")
        col.prop(self, "snap_scale")

        box = layout.box()
        box.label(text="Installed Viewer States", icon="NODETREE")
        states = registry.states()
        if not states:
            box.label(text="(none registered)", icon="INFO")
        for cls in states:
            enabled = registry.is_enabled(cls, context)
            row = box.row(align=True)
            op = row.operator(
                TOGGLE_STATE_OP_IDNAME,
                text="",
                icon="CHECKBOX_HLT" if enabled else "CHECKBOX_DEHLT",
                emboss=False,
            )
            op.state_id = cls.bl_idname
            sub = row.row(align=True)
            sub.active = enabled
            sub.label(text=cls.label or cls.bl_idname)
            node_type = cls.node_type if isinstance(cls.node_type, str) else ", ".join(cls.node_type)
            sub.label(text=node_type)
            if cls.description:
                box.label(text=cls.description, icon="BLANK1")

        row = layout.row()
        row.label(text=REMINDER, icon="INFO")
        layout.operator(RESET_STATE_OP_IDNAME, icon="LOOP_BACK")


classes = (
    PDTViewerStatePreferences,
    PDT_OT_viewer_state_toggle_state,
    PDT_OT_viewer_state_reset_state,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:  # noqa: BLE001 - unregister must never raise during reload
            pass
