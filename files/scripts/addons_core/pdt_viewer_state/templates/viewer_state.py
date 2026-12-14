# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Copy-me template: a viewer state with two independent control groups + a guide.

This mirrors what a falloff node needs (the user's next feature): one group of
axis handles, one group of shape handles, both toggleable with their own shortcut,
and the guide geometry that shows what the operation actually covers.

Drop a copy of this file into your add-on, rename the class, fill in the methods,
then register it from your add-on's ``register()`` / ``unregister()``:

    from pdt_viewer_state import framework

    framework.register_state(MyFalloffState)     # in register()
    framework.unregister_state(MyFalloffState)   # in unregister()

Groups in the same ``family`` are mutually exclusive (like Transform's G/R/S);
groups without a family are independent toggles (axis + shape + guide).  The hint
bar prints their shortcuts automatically - there is no editable panel.
"""

from __future__ import annotations

import math

from mathutils import Vector

from ..framework import interaction
from ..framework.guide import DEFAULT_COLOR
from ..framework.handles import ControlGroup, Handle
from ..framework.state import ViewerState
from ..utils.constants import TRANSFORM_NODE


class TemplateViewerState(ViewerState):
    """Example: move a Transform Geometry node along X, with a guide ring."""

    bl_idname = "template_example"
    node_type = TRANSFORM_NODE  # any node bl_idname; a tuple is allowed
    label = "Template Example"

    def __init__(self, target):
        super().__init__(target)
        self._initial = None
        self._undo_pushed = False
        self._radius = 1.0

    # ---------------------------------------------------------------- placement
    def origin(self) -> Vector:
        """Where the handles sit, in world space."""
        obj = self.obj
        node = self.node
        if obj is None or node is None:
            return Vector()
        return obj.matrix_world @ Vector(node.inputs["Translation"].default_value)

    # ----------------------------------------------------------------- controls
    def control_groups(self):
        return [
            # Exclusive family: pressing A or S switches between the two sets.
            ControlGroup(
                "axis",
                "Axis",
                (Handle("TRANSLATE", "X"),),
                shortcut="A",
                family="template",
                visible=True,
            ),
            ControlGroup(
                "shape",
                "Shape",
                (Handle("SCALE", "X"),),
                shortcut="S",
                family="template",
            ),
            # Independent toggle (no family): can be on together with the others.
            ControlGroup("ring", "Guide Ring", (), shortcut="O", visible=True, guide=True),
        ]

    def extra_hints(self):
        return [("Ctrl", "Snap"), ("Shift", "Fine"), ("Esc", "Close")]

    # ------------------------------------------------------------------- values
    def value_x(self) -> float:
        node = self.node
        return 0.0 if node is None else float(node.inputs["Translation"].default_value[0])

    def _write_x(self, value):
        node = self.node
        if node is None:
            return
        node.inputs["Translation"].default_value[0] = value
        self.redraw()

    # --------------------------------------------------------------- interaction
    def drag_begin(self, handle):
        self._initial = self.value_x()
        self._undo_pushed = False

    def drag_update(self, handle, payload, tweak):
        if self._initial is None:
            return
        if not self._undo_pushed:
            self.undo_push()
            self._undo_pushed = True
        value = self._initial + float(payload)
        if interaction.snap_active(self, tweak):
            value = interaction.snap_value(value, self.snap_steps()["translate"])
        self._write_x(value)

    def drag_end(self, handle, cancel=False):
        if cancel and self._initial is not None:
            self._write_x(self._initial)
        self._initial = None

    # ------------------------------------------------------------------- guide
    def draw_guide(self, guide):
        """Show the area the shape group would affect (a ring + centre cross)."""
        if not self.guide_visible("ring"):
            return
        origin = self.origin()
        guide.circle(origin, (0.0, 1.0, 0.0), self._radius, color=DEFAULT_COLOR, width=2.0)
        guide.line(origin - Vector((self._radius, 0.0, 0.0)), origin + Vector((self._radius, 0.0, 0.0)))
        guide.line(origin - Vector((0.0, 0.0, self._radius)), origin + Vector((0.0, 0.0, self._radius)))
        guide.label(origin + Vector((0.0, 0.0, self._radius)), f"r {self._radius:.2f}")


def register():
    from ..framework import registry

    registry.register_state(TemplateViewerState)


def unregister():
    from ..framework import registry

    registry.unregister_state(TemplateViewerState)
