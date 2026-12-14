# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The generic drag maths shared by every viewer state.

Everything here answers in **world space**; a state maps the result into its own
value space (a node socket, a modifier property, a custom data-block).  That split
is deliberate: the calibration (how many pixels is one world unit, which way does
this ring turn on screen, how does a plane handle map to a 2D delta) is identical
for every state, while the value space never is.

Handle kinds and what :func:`update` returns for each:

================== ==========================================================
kind               payload
================== ==========================================================
TRANSLATE          float - signed world distance along the axis
PLANE              Vector - world delta in the plane
VIEW               Vector - world delta in the view plane
ROTATE             float - radians (already signed for the view direction)
SCALE              float - ratio, 0.0 = no change (``new = init * (1 + ratio)``)
UNIFORM            float - ratio for every axis
================== ==========================================================
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Quaternion, Vector

from ..utils.constants import (
    AXIS_VEC,
    HANDLE_PLANE,
    HANDLE_ROTATE,
    HANDLE_SCALE,
    HANDLE_TRANSLATE,
    HANDLE_UNIFORM,
    HANDLE_VIEW,
    MIN_AXIS_PIXELS,
    PLANES,
    VIEW_AXIS,
)

_VIEW_AXIS_VEC = Vector((0.0, 0.0, -1.0))


@dataclass
class Drag:
    """Everything calibrated once when the handle is grabbed."""

    kind: str
    axis: str
    center_px: Vector
    start_mouse: Vector
    #: unit screen direction of +axis (axis handles only)
    axis_px: Vector = field(default_factory=lambda: Vector((0.0, 1.0)))
    #: screen pixels per world unit along the axis
    pixels_per_unit: float = 100.0
    #: world direction of +axis
    axis_world: Vector = field(default_factory=lambda: Vector((0.0, 0.0, 1.0)))
    #: screen angle of the cursor at grab time (rotation)
    start_angle: float = 0.0
    #: signed screen distance from the centre at grab time (scale)
    start_distance: float = 100.0
    #: 2D screen vectors of one world unit along the two plane axes
    plane_screen: tuple = ()
    #: world directions of the two plane axes
    plane_axes: tuple = ()
    #: camera right/up in world space (view handles)
    view_right: Vector = field(default_factory=lambda: Vector((1.0, 0.0, 0.0)))
    view_up: Vector = field(default_factory=lambda: Vector((0.0, 1.0, 0.0)))
    #: rotation direction for this ring (+1 when the axis points at the viewer)
    sign: float = 1.0


@dataclass(frozen=True)
class DragResult:
    kind: str
    #: float for the scalar kinds, mathutils.Vector for PLANE/VIEW
    value: object
    #: True when the mouse has moved past the click slop since the grab
    moved: bool = False


def _clamp_pixels(value, minimum=MIN_AXIS_PIXELS):
    if value >= 0.0:
        return max(value, minimum)
    return min(value, -minimum)


def project(context, world_co):
    region = getattr(context, "region", None)
    rv3d = getattr(context, "region_data", None)
    if region is None or rv3d is None:
        return None
    return location_3d_to_region_2d(region, rv3d, Vector(world_co))


def _view_rotation(context) -> Quaternion:
    rv3d = getattr(context, "region_data", None)
    if rv3d is None:
        return Quaternion()
    return rv3d.view_matrix.to_quaternion().inverted()


def _rotation_axis_world(context, state, handle) -> Vector:
    if handle.axis == VIEW_AXIS:
        view_dir = _view_rotation(context) @ _VIEW_AXIS_VEC
        return -view_dir.normalized()
    axis = state.orientation() @ Vector(AXIS_VEC[handle.axis])
    return axis.normalized()


def _rotation_sign(context, axis_world) -> float:
    """+1 when a counter-clockwise screen drag is a positive rotation."""
    view_dir = (_view_rotation(context) @ _VIEW_AXIS_VEC).normalized()
    return -1.0 if axis_world.dot(view_dir) > 0.0 else 1.0


def begin(context, state, handle, event):
    """Calibrate a drag for *handle* at *event*; None when unusable."""
    origin = state.origin()
    center = project(context, origin)
    if center is None:
        return None
    start = Vector((event.mouse_region_x, event.mouse_region_y))
    drag = Drag(
        kind=handle.kind,
        axis=handle.axis,
        center_px=Vector(center),
        start_mouse=start,
    )

    if handle.kind in {HANDLE_TRANSLATE, HANDLE_SCALE}:
        axis_world = (state.orientation() @ Vector(AXIS_VEC[handle.axis])).normalized()
        drag.axis_world = axis_world
        tip = project(context, origin + axis_world)
        if tip is None:
            return None
        screen = Vector(tip) - drag.center_px
        drag.pixels_per_unit = _clamp_pixels(screen.length)
        drag.axis_px = screen.normalized() if screen.length > 1e-6 else Vector((0.0, 1.0))
        if handle.kind == HANDLE_SCALE:
            grabbed = abs((start - drag.center_px).dot(drag.axis_px))
            drag.start_distance = grabbed if grabbed >= MIN_AXIS_PIXELS else 0.0
        return drag

    if handle.kind == HANDLE_ROTATE:
        drag.axis_world = _rotation_axis_world(context, state, handle)
        drag.sign = _rotation_sign(context, drag.axis_world)
        drag.start_angle = math.atan2(
            start.y - drag.center_px.y, start.x - drag.center_px.x
        )
        return drag

    if handle.kind == HANDLE_PLANE:
        _ax1, _ax2, _normal = PLANES[handle.axis]
        axes = tuple((state.orientation() @ Vector(AXIS_VEC[axis])).normalized() for axis in (_ax1, _ax2))
        screens = []
        for axis_world in axes:
            tip = project(context, origin + axis_world)
            if tip is None:
                return None
            screens.append(Vector(tip) - drag.center_px)
        drag.plane_axes = axes
        drag.plane_screen = tuple(screens)
        return drag

    if handle.kind == HANDLE_VIEW:
        rotation = _view_rotation(context)
        drag.view_right = (rotation @ Vector((1.0, 0.0, 0.0))).normalized()
        drag.view_up = (rotation @ Vector((0.0, 1.0, 0.0))).normalized()
        screens = []
        for axis_world in (drag.view_right, drag.view_up):
            tip = project(context, origin + axis_world)
            if tip is None:
                return None
            screens.append(Vector(tip) - drag.center_px)
        drag.plane_axes = (drag.view_right, drag.view_up)
        drag.plane_screen = tuple(screens)
        return drag

    if handle.kind == HANDLE_UNIFORM:
        radius = (start - drag.center_px).length
        drag.start_distance = radius if radius >= MIN_AXIS_PIXELS else 0.0
        return drag

    return None


def _solve_2d(columns, delta):
    """Solve ``columns[0]*a + columns[1]*b = delta`` for (a, b)."""
    ax = columns[0]
    ay = columns[1]
    det = ax[0] * ay[1] - ay[0] * ax[1]
    if abs(det) < 1e-9:
        return None
    inv = 1.0 / det
    return (
        (delta[0] * ay[1] - delta[1] * ay[0]) * inv,
        (ax[0] * delta[1] - ax[1] * delta[0]) * inv,
    )


def update(drag: Drag, context, event, tweak=frozenset()) -> DragResult:
    """The raw (unsnapped) change for the current mouse position."""
    mouse = Vector((event.mouse_region_x, event.mouse_region_y))
    precise = 0.1 if "PRECISE" in tweak else 1.0
    delta = (mouse - drag.start_mouse) * precise
    moved = delta.length > 0.0

    if drag.kind == HANDLE_TRANSLATE:
        if drag.pixels_per_unit > 1e-6:
            along = (delta.x * drag.axis_px.x + delta.y * drag.axis_px.y) / drag.pixels_per_unit
        else:
            along = -delta.y / 100.0
        return DragResult(drag.kind, along, moved)

    if drag.kind == HANDLE_PLANE:
        solved = _solve_2d(drag.plane_screen, delta)
        if solved is None:
            return DragResult(drag.kind, Vector((0.0, 0.0, 0.0)), moved)
        a, b = solved
        world = drag.plane_axes[0] * a + drag.plane_axes[1] * b
        return DragResult(drag.kind, world, moved)

    if drag.kind == HANDLE_VIEW:
        solved = _solve_2d(drag.plane_screen, delta)
        if solved is None:
            return DragResult(drag.kind, Vector((0.0, 0.0, 0.0)), moved)
        a, b = solved
        world = drag.view_right * a + drag.view_up * b
        return DragResult(drag.kind, world, moved)

    if drag.kind == HANDLE_ROTATE:
        angle = math.atan2(mouse.y - drag.center_px.y, mouse.x - drag.center_px.x)
        turned = angle - drag.start_angle
        while turned > math.pi:
            turned -= 2.0 * math.pi
        while turned < -math.pi:
            turned += 2.0 * math.pi
        return DragResult(drag.kind, drag.sign * turned, moved)

    if drag.kind == HANDLE_SCALE:
        if drag.start_distance > 1e-6:
            current = abs((mouse - drag.center_px).dot(drag.axis_px))
            ratio = current / drag.start_distance - 1.0
        else:
            ratio = -delta.y / 100.0
        return DragResult(drag.kind, ratio, moved)

    if drag.kind == HANDLE_UNIFORM:
        radius = (mouse - drag.center_px).length
        if drag.start_distance:
            ratio = radius / drag.start_distance - 1.0
        else:
            ratio = -delta.y / 120.0
        return DragResult(drag.kind, ratio, moved)

    return DragResult(drag.kind, 0.0, moved)


# ----------------------------------------------------------------- snapping
def snap_value(value: float, step: float) -> float:
    if step <= 0.0:
        return value
    return round(value / step) * step


def snap_vector(vector, step: float):
    if step <= 0.0:
        return Vector(vector)
    return Vector(tuple(round(component / step) * step for component in vector))


def snap_active(state, tweak) -> bool:
    if "SNAP" in tweak:
        return True
    if getattr(state, "snap", False):
        return True
    try:
        return bool(state.snap_enabled())
    except Exception:  # noqa: BLE001 - a state without the optional hook
        return False


# ----------------------------------------------------------------- event tweaks
def tweak_from_event(event) -> set:
    """The same vocabulary a gizmo modal receives, built from raw modifier keys."""
    flags = set()
    if getattr(event, "ctrl", False):
        flags.add("SNAP")
    if getattr(event, "shift", False):
        flags.add("PRECISE")
    return flags


def tweak_from_gizmo(tweak) -> set:
    try:
        return {str(flag) for flag in tweak}
    except TypeError:
        return set()
