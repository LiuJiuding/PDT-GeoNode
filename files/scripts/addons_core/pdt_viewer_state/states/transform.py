# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The built-in viewer state: a Geometry Nodes ``Transform Geometry`` node.

Reference implementation of the template library: hover a ``Transform Geometry``
node, press the shortcut you bound, and edit the node's Translation / Rotation /
Scale with native-looking viewport handles.  The three control groups are exclusive
(G/R/S), which is the first half of the Houdini viewer-state model; the template in
``templates/viewer_state.py`` shows the other half (several independent groups plus
guide geometry, e.g. a falloff's axis + shape).

The handles follow the node's **Rotation socket** (object world rotation x node
rotation) by default.  The default is a *state-level* choice
(``default_orientation``), not an add-on preference: a future state can pick a
different one, and in a session ``M`` cycles Node -> Object -> World without
writing any preference.  Translation still writes the socket in the node's own
space, so a drag along a rotated arrow writes the combination of components that
the displayed direction implies.
"""

from __future__ import annotations

import math

import bpy
from mathutils import Euler, Quaternion, Vector

from ..framework import interaction
from ..framework.handles import (
    ControlGroup,
    rotate_handles,
    scale_handles,
    translate_handles,
)
from ..framework.state import ViewerState
from ..utils.constants import (
    AXES,
    AXIS_INDEX,
    AXIS_VEC,
    HANDLE_PLANE,
    HANDLE_ROTATE,
    HANDLE_SCALE,
    HANDLE_TRANSLATE,
    HANDLE_UNIFORM,
    HANDLE_VIEW,
    ORIENT_NODE,
    ORIENT_OBJECT,
    ORIENT_WORLD,
    ORIENTATION_LABELS,
    ORIENTATION_MODES,
    PLANES,
    SOCKET_FOR_GROUP,
    TRANSFORM_GROUPS,
    TRANSFORM_NODE,
    VIEW_AXIS,
)


class TransformGeometryState(ViewerState):
    """Translation / Rotation / Scale of a Transform Geometry node."""

    bl_idname = "transform_geometry"
    node_type = TRANSFORM_NODE
    label = "Transform Geometry"
    description = "Move, rotate and scale a Transform Geometry node with viewport handles"
    #: Default handle orientation for this state.  It is a state-level setting (not an
    #: add-on preference): a future state may pick a different default, and the M key
    #: cycles the session through Node -> Object -> World without writing any preference.
    default_orientation = ORIENT_NODE

    def __init__(self, target):
        super().__init__(target)
        self._init = None
        self._undo_pushed = False
        self._readout = None
        self._readout_world = None
        self._drag_handle = None
        #: Session-only override for the handle orientation (M cycles it);
        #: None = derive from the preference (Node / Object).
        self._orient_override = None
        self._drag_angle = 0.0

    # ------------------------------------------------------------------ sockets
    def _socket(self, group_id):
        node = self.node
        if node is None:
            return None
        socket_name = SOCKET_FOR_GROUP.get(group_id)
        return node.inputs.get(socket_name) if socket_name else None

    def sockets_ok(self):
        """Only the Components mode exposes editable T/R/S sockets."""
        node = self.node
        if node is None or node.bl_idname != TRANSFORM_NODE:
            return False
        mode = node.inputs.get("Mode")
        if mode is not None:
            try:
                if mode.default_value != "Components":
                    return False
            except Exception:  # noqa: BLE001 - a newer/older socket layout
                pass
        return all(self._socket(group) is not None for group in TRANSFORM_GROUPS)

    def group_enabled(self, group_id):
        socket = self._socket(group_id)
        return self.sockets_ok() and socket is not None and not socket.is_linked

    def read_components(self):
        """(Translation, Rotation, Scale) as mathutils values, or None."""
        if not self.sockets_ok():
            return None
        try:
            node = self.node
            return (
                Vector(node.inputs["Translation"].default_value),
                Euler(node.inputs["Rotation"].default_value),
                Vector(node.inputs["Scale"].default_value),
            )
        except Exception:  # noqa: BLE001
            return None

    def _write(self, group_id, *, component=None, value=None, vector=None):
        socket = self._socket(group_id)
        if socket is None or socket.is_linked:
            return False
        try:
            if group_id == "rotate":
                current = Euler(socket.default_value)
                if vector is not None:
                    socket.default_value = Euler(vector)
                else:
                    current[component] = value
                    socket.default_value = current
            else:
                current = Vector(socket.default_value)
                if vector is not None:
                    socket.default_value = Vector(vector)
                else:
                    current[component] = value
                    socket.default_value = current
        except Exception as exc:  # noqa: BLE001 - report, never raise into a modal
            print("PDT Viewer State: socket write failed:", exc)
            return False
        self.redraw()
        return True

    def _ensure_undo(self):
        if not self._undo_pushed:
            self.undo_push()
            self._undo_pushed = True

    # ------------------------------------------------------------------ controls
    def control_groups(self):
        enabled = self.sockets_ok()
        return [
            ControlGroup(
                "translate",
                "Move",
                translate_handles(planes=True, view=True),
                shortcut="G",
                family="transform",
                visible=True,
                guide=True,
                enabled=enabled and self.group_enabled("translate"),
            ),
            ControlGroup(
                "rotate",
                "Rotate",
                rotate_handles(view=True),
                shortcut="R",
                family="transform",
                guide=True,
                enabled=enabled and self.group_enabled("rotate"),
            ),
            ControlGroup(
                "scale",
                "Scale",
                scale_handles(uniform=True),
                shortcut="S",
                family="transform",
                guide=True,
                enabled=enabled and self.group_enabled("scale"),
            ),
        ]

    def enter(self):
        # A session starts from the preference; M then overrides it for this session.
        self._orient_override = None

    def extra_hints(self):
        rows = [
            ("M", f"Orient: {self.orientation_label()}"),
            ("Ctrl", "Snap"),
            ("Shift", "Fine"),
            ("Esc", "Close"),
        ]
        if self.sockets_ok() and not any(self.group_enabled(group) for group in TRANSFORM_GROUPS):
            rows.insert(0, ("!", "Every T/R/S socket is linked"))
        elif self.node is not None and not self.sockets_ok():
            rows.insert(0, ("!", "Set Mode to Components to edit T/R/S"))
        return rows

    def on_key(self, event):
        """M cycles the handle orientation for the current session."""
        if str(getattr(event, "type", "")).upper() != "M":
            return False
        if self._drag_handle is not None:
            # Mid-drag the frame is already calibrated; changing it would be confusing.
            return False
        self.cycle_orientation()
        return True

    def orientation_label(self) -> str:
        return ORIENTATION_LABELS[self.orientation_mode()]

    def orientation_mode(self) -> str:
        """NODE / OBJECT / WORLD, with the session override taking precedence."""
        if self._orient_override is not None:
            return self._orient_override
        return self.default_orientation

    def cycle_orientation(self) -> str:
        """M: NODE -> OBJECT -> WORLD -> NODE, session-only."""
        current = self.orientation_mode()
        index = ORIENTATION_MODES.index(current)
        self._orient_override = ORIENTATION_MODES[(index + 1) % len(ORIENTATION_MODES)]
        self.redraw()
        return self._orient_override

    def toggle_orientation(self) -> str:
        """Kept as a name for the old one-step toggle; now it cycles."""
        return self.cycle_orientation()

    # ------------------------------------------------------------------ placement
    def origin(self) -> Vector:
        components = self.read_components()
        obj = self.obj
        if components is None or obj is None:
            return Vector((0.0, 0.0, 0.0))
        return obj.matrix_world @ Vector(components[0])

    def orientation(self) -> Quaternion:
        mode = self.orientation_mode()
        obj = self.obj
        if obj is None:
            return Quaternion()
        if mode == ORIENT_WORLD:
            return Quaternion()  # global axes: never follows object or node
        rotation = obj.matrix_world.to_quaternion()
        if mode == ORIENT_OBJECT:
            return rotation
        components = self.read_components()
        if components is None:
            return rotation
        return rotation @ Euler(components[1]).to_quaternion()

    def follows_node_rotation(self) -> bool:
        """True only in NODE mode (the preference's "follow Rotation" state)."""
        return self.orientation_mode() == ORIENT_NODE

    # ------------------------------------------------------------------ drags
    def drag_begin(self, handle):
        components = self.read_components()
        if components is None:
            return
        self._init = (
            [float(component) for component in components[0]],
            [float(component) for component in components[1]],
            [float(component) for component in components[2]],
        )
        self._undo_pushed = False
        self._readout = None
        self._readout_world = None
        self._drag_handle = handle
        self._drag_angle = 0.0

    def _world_to_local(self, world_vector: Vector) -> Vector:
        """Object-space (== socket-space for Translation) equivalent of a world
        displacement."""
        obj = self.obj
        if obj is None:
            return Vector(world_vector)
        matrix = obj.matrix_world.to_3x3()
        try:
            return matrix.inverted() @ Vector(world_vector)
        except Exception:  # noqa: BLE001 - singular object matrix
            return Vector(world_vector)

    def _axis_world(self, axis):
        return (self.orientation() @ Vector(AXIS_VEC[axis])).normalized()

    def _set_readout(self, text, world_position):
        self._readout = text
        self._readout_world = Vector(world_position)

    def drag_update(self, handle, payload, tweak):
        if self._init is None:
            return
        translation, rotation, scale = self._init
        steps = self.snap_steps()
        snap = interaction.snap_active(self, tweak)
        self._ensure_undo()

        if handle.kind in {HANDLE_TRANSLATE, HANDLE_PLANE, HANDLE_VIEW}:
            new = Vector(translation)
            if handle.kind == HANDLE_TRANSLATE:
                axis_world = self._axis_world(handle.axis)
                distance = float(payload)
                if snap:
                    distance = interaction.snap_value(distance, steps["translate"])
                new += self._world_to_local(axis_world * distance)
                self._set_readout(
                    f"{handle.axis} {distance:+.3f}",
                    self.origin() + axis_world * 1.35,
                )
            else:
                new += self._world_to_local(Vector(payload))
                if snap:
                    new = interaction.snap_vector(new, steps["translate"])
                self._set_readout(None, self.origin())
            self._write("translate", vector=new)
            return

        if handle.kind == HANDLE_ROTATE:
            angle = float(payload)
            # `payload` is the total angle since the grab, not an increment.
            if snap:
                angle = interaction.snap_value(angle, steps["rotate"])
            self._drag_angle = angle
            if handle.axis == VIEW_AXIS:
                self._rotate_around_view(rotation, angle)
                self._set_readout(
                    f"{math.degrees(angle):+.1f}°",
                    self.origin() + Vector((0.0, 0.0, 0.0)),
                )
            else:
                # Rotate about the axis the ring is *shown* on: after an X
                # rotation the Y ring is no longer the node's Y channel, so
                # adding to Euler.y alone would be wrong.  Compose
                # `Rot(R * e_axis, angle) * R` and write the resulting Euler back.
                self._rotate_around_displayed_axis(rotation, handle.axis, angle)
                self._set_readout(
                    f"{handle.axis} {math.degrees(angle):.1f}°",
                    self.origin() + self._axis_world(handle.axis) * 1.35,
                )
            return

        if handle.kind == HANDLE_SCALE:
            factor = max(0.001, 1.0 + float(payload))
            index = AXIS_INDEX[handle.axis]
            value = scale[index] * factor
            if snap:
                value = interaction.snap_value(value, steps["scale"])
            if abs(value) < 1e-5:
                value = 1e-5
            self._write("scale", component=index, value=value)
            self._set_readout(
                f"S{handle.axis} {value:.3f}",
                self.origin() + self._axis_world(handle.axis) * 1.35,
            )
            return

        if handle.kind == HANDLE_UNIFORM:
            factor = max(0.001, 1.0 + float(payload))
            values = [component * factor for component in scale]
            if snap:
                values = [interaction.snap_value(component, steps["scale"]) for component in values]
            values = [component if abs(component) >= 1e-5 else 1e-5 for component in values]
            self._write("scale", vector=values)
            self._set_readout(f"All {factor:.3f}×", self.origin() + Vector((0.0, 0.0, 1.35)))
            return

    def _rotate_around_view(self, rotation, angle):
        """A screen-facing ring: compose the delta in world space, write an Euler."""
        obj = self.obj
        rv3d = getattr(bpy.context, "region_data", None)
        if obj is None or rv3d is None:
            return
        view_rotation = rv3d.view_matrix.to_quaternion().inverted()
        world_axis = (view_rotation @ Vector((0.0, 0.0, -1.0))).normalized()
        local_axis = (obj.matrix_world.to_quaternion().inverted() @ world_axis).normalized()
        delta = Quaternion(local_axis, angle)
        initial = Euler((rotation[0], rotation[1], rotation[2]), "XYZ").to_quaternion()
        result = (delta @ initial).to_euler("XYZ")
        self._write("rotate", vector=(result.x, result.y, result.z))

    def _rotate_around_displayed_axis(self, rotation, axis, angle):
        """Rotate about the ring as currently drawn, not about the raw Euler channel.

        The handles follow the node's Rotation, so after e.g. an X rotation the Y
        ring sits on the *rotated* Y direction.  A drag of that ring must rotate the
        geometry about that direction (``R' = Rot(R * e_axis, angle) * R``), which is
        what Blender's own rotate gizmo does; writing ``Euler.y += angle`` would
        instead turn about the unrotated channel and tumble the geometry.
        """
        initial = Euler((rotation[0], rotation[1], rotation[2]), "XYZ").to_quaternion()
        mode = self.orientation_mode()
        if mode == ORIENT_NODE:
            # Displayed axis = R * e_axis in node-local space.
            local_axis = (initial @ Vector(AXIS_VEC[axis])).normalized()
        elif mode == ORIENT_OBJECT:
            # Displayed axis = object-space axis.
            local_axis = Vector(AXIS_VEC[axis]).normalized()
        else:
            # WORLD: R' = Rot(M^-1 * world_axis, angle) * R, so the displayed world
            # axis has to be carried through the inverse object rotation.
            obj = self.obj
            if obj is None:
                local_axis = Vector(AXIS_VEC[axis]).normalized()
            else:
                local_axis = (
                    obj.matrix_world.to_quaternion().inverted() @ Vector(AXIS_VEC[axis])
                ).normalized()
        delta = Quaternion(local_axis, angle)
        result = (delta @ initial).to_euler("XYZ")
        self._write("rotate", vector=(result.x, result.y, result.z))
        return local_axis

    def drag_end(self, handle, cancel=False):
        if cancel and self._init is not None:
            translation, rotation, scale = self._init
            if handle.kind in {HANDLE_TRANSLATE, HANDLE_PLANE, HANDLE_VIEW}:
                self._write("translate", vector=translation)
            elif handle.kind == HANDLE_ROTATE:
                self._write("rotate", vector=rotation)
            elif handle.kind in {HANDLE_SCALE, HANDLE_UNIFORM}:
                self._write("scale", vector=scale)
        self._init = None
        self._readout = None
        self._readout_world = None
        self._drag_handle = None
        self._drag_angle = 0.0
        self.redraw()

    # ------------------------------------------------------------------ guide
    def draw_guide(self, guide):
        """Drag read-out plus the guide line/ring/arc that explains the drag."""
        if self._readout and self._readout_world is not None:
            guide.label(
                self._readout_world,
                self._readout,
                color=(1.0, 0.82, 0.35, 1.0),
                offset=(10.0, 10.0),
            )
        handle = self._drag_handle
        if handle is None or not self.sockets_ok():
            return
        origin = self.origin()
        if handle.kind == HANDLE_TRANSLATE:
            axis_world = self._axis_world(handle.axis)
            end = origin + axis_world * 1.35
            guide.line(origin, end, width=1.5)
            guide.point(end, size=7.0)
        elif handle.kind == HANDLE_ROTATE and handle.axis != VIEW_AXIS:
            axis_world = self._axis_world(handle.axis)
            guide.circle(origin, axis_world, 1.2, width=1.5)
            if abs(self._drag_angle) > 1e-4:
                guide.arc(
                    origin,
                    axis_world,
                    1.2,
                    0.0,
                    self._drag_angle,
                    color=(1.0, 0.80, 0.30, 1.0),
                    width=3.0,
                )
        elif handle.kind == HANDLE_SCALE:
            axis_world = self._axis_world(handle.axis)
            end = origin + axis_world * 1.35
            guide.line(origin, end, width=1.5)
            guide.point(end, size=7.0)


def register():
    from ..framework import registry

    registry.register_state(TransformGeometryState)


def unregister():
    from ..framework import registry

    registry.unregister_state(TransformGeometryState)
