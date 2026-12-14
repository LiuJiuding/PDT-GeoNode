# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The viewport side of the template library: one gizmo per declared handle.

The group is generic - it never knows what state is running.  ``draw_prepare`` asks
the active state for its handles, placement and colours, then reuses a small pool of
:class:`PDT_GT_viewer_state_handle` gizmos (avoiding add/remove during draw prepare).

The handles are drawn with the *same recipe as Blender's own transform gizmo*: thin
screen-space polylines for stems and rings, filled cones / cubes / quads for heads,
and a separate, deliberately fattened ``draw_select`` pass so a 2 px line is still
comfortable to grab.  The numbers below are copied from
``source/blender/editors/gizmo_library/gizmo_types/arrow3d_gizmo.cc`` (arrow),
``dial3d_gizmo.cc`` (rotate ring), ``primitive3d_gizmo.cc`` (centre circles) and
``source/blender/editors/transform/transform_gizmo_3d.cc`` (line ranges, line widths,
``GIZMO_AXIS_LINE_WIDTH``, ``MAN_AXIS_SCALE_PLANE_SCALE``), all expressed in the
gizmo's local units so the result lands on screen at the native proportions:

============== =========================================================
kind           native geometry
============== =========================================================
TRANSLATE      stem 0.2 -> 1.0 (2 px), cone base r=0.06, length 0.25
PLANE          square from 0.7/sqrt(2) both axes, side 0.2/sqrt(2), 1 px
               outline + 50 % alpha fill
ROTATE         ring r=1.0 (view ring r=1.2), 2 px, filled arc on hover
SCALE          stem 0.2 -> 1.0 (2 px) + 0.05 cube head at 1.0
VIEW           circle r=0.2, 2 px, white
UNIFORM        centre cube
============== =========================================================

Only the interaction stays ours: that is what lets a drag write a node socket
instead of an object transform.
"""

from __future__ import annotations

import math
import os

import bpy
import gpu
from bpy.types import Gizmo, GizmoGroup
from mathutils import Matrix, Quaternion, Vector

from . import session
from .framework import interaction
from .utils.constants import (
    HANDLE_GIZMO_IDNAME,
    HANDLE_PLANE,
    HANDLE_ROTATE,
    HANDLE_SCALE,
    HANDLE_TRANSLATE,
    HANDLE_UNIFORM,
    HANDLE_VIEW,
    GIZMO_GROUP_IDNAME,
    PLANES,
    VIEW_AXIS,
)

#: Set PDT_VIEWER_STATE_DEBUG=1 to print the gizmo group's lifecycle.
_DEBUG = bool(os.environ.get("PDT_VIEWER_STATE_DEBUG"))


def _debug(*args):
    if _DEBUG:
        print("[pdt_viewer_state.gizmo]", *args, flush=True)

#: Enough for the widest state the framework ships (7 translate handles).
_POOL_SIZE = 10

# ------------------------------------------------------------------ native metrics
# Gizmo-local units; ``matrix_world`` already applies the gizmo's final scale, so
# these are exactly the numbers the native transform gizmo draws with.

#: Arrow/scale stem: the native transform gizmo starts it at 0.2 (to clear the
#: centre handle) and ends it at 1.0 (``gizmo_line_range``).
_ARROW_START = 0.2
_ARROW_END = 1.0
#: Cone head, normal / selection (arrow3d_gizmo.cc, ED_GIZMO_ARROW_STYLE_NORMAL).
_CONE_LENGTH = 0.25
_CONE_RADIUS = 0.06
_CONE_LENGTH_SELECT = 0.35
_CONE_RADIUS_SELECT = 0.12
_CONE_SEGMENTS = 8
#: Box head (ED_GIZMO_ARROW_STYLE_BOX): half size 0.05 normal, 0.11 selection.
_BOX_HALF = 0.05
_BOX_HALF_SELECT = 0.11
#: Flat plane handle (ED_GIZMO_ARROW_STYLE_PLANE), at MAN_AXIS_SCALE_PLANE_SCALE 0.7
#: along the plane diagonal: the square's inner corner sits at 0.7/sqrt(2) ~ 0.495
#: along both axes and its side is 2*scale/sqrt(2).
_PLANE_OFFSET = 0.7 / math.sqrt(2.0)
_PLANE_SIZE = 0.2 / math.sqrt(2.0)
_PLANE_SIZE_SELECT = 0.3 / math.sqrt(2.0)
#: Centre handles (primitive3d_gizmo.cc + transform_gizmo_3d.cc): tiny view circle,
#: a 1.0 rotate ring, and a 1.2 white view-rotation ring.
_VIEW_CIRCLE_RADIUS = 0.2
_ROTATE_RADIUS = 1.0
_VIEW_RING_RADIUS = 1.2
_UNIFORM_BOX_HALF = 0.1
_UNIFORM_BOX_HALF_SELECT = 0.13
#: Screen-space line widths, in logical pixels (native GIZMO_AXIS_LINE_WIDTH is 2,
#: plane outlines use 1; the rings keep 2 px so they stay crisp instead of the
#: 3 px the native dial uses).
_LINE_WIDTH_PX = {
    HANDLE_TRANSLATE: 2.0,
    HANDLE_SCALE: 2.0,
    HANDLE_ROTATE: 2.0,
    HANDLE_PLANE: 1.0,
    HANDLE_VIEW: 2.0,
    HANDLE_UNIFORM: 2.0,
}
#: Selection inflation: native gizmos draw their select geometry with
#: WM_GIZMO_SELECT_BIAS (6 px on a 1x display) added to every line width, and
#: inflate cone/box heads, so a 2 px stem is grabbed by an 8 px band.
_SELECT_BIAS_PX = 6.0
#: Resolution of the generated circles (native dial uses DIAL_RESOLUTION = 48).
_CIRCLE_SEGMENTS = 64

#: Grey plane handles (Houdini-style), white when highlighted.
_PLANE_COLOR = (0.86, 0.86, 0.90)
_VIEW_COLOR = (0.95, 0.95, 0.97)
_DRAG_ARC_COLOR = (0.80, 0.80, 0.80)

#: Ring rotation: local Z (the ring normal) -> each axis.  The same rotation turns
#: the arrow/scale geometry (built along local Z) onto its own axis.
_AXIS_MATRIX = {
    "X": Vector((0.0, 0.0, 1.0)).rotation_difference(Vector((1.0, 0.0, 0.0))).to_matrix().to_4x4(),
    "Y": Vector((0.0, 0.0, 1.0)).rotation_difference(Vector((0.0, 1.0, 0.0))).to_matrix().to_4x4(),
    "Z": Matrix.Identity(4),
}


# --------------------------------------------------------------------- styling
def _axis_colors():
    try:
        ui = bpy.context.preferences.themes[0].user_interface
        return {
            "X": tuple(ui.axis_x[:3]),
            "Y": tuple(ui.axis_y[:3]),
            "Z": tuple(ui.axis_z[:3]),
        }
    except Exception:  # noqa: BLE001 - theme unavailable during startup
        return {"X": (0.95, 0.25, 0.25), "Y": (0.55, 0.90, 0.20), "Z": (0.25, 0.55, 0.95)}


def _style(handle):
    """(color, alpha, highlight colour, highlight alpha) for one handle.

    Native transform-gizmo values: axis colours at 0.6 alpha, fully opaque and in
    the same hue while highlighted; centre/view handles are near-white and turn
    plain white on hover.
    """
    colors = _axis_colors()
    if handle.color is not None:
        return tuple(handle.color), 0.6, (1.0, 1.0, 1.0), 1.0
    if handle.kind in {HANDLE_TRANSLATE, HANDLE_ROTATE, HANDLE_SCALE} and handle.axis in colors:
        return colors[handle.axis], 0.6, colors[handle.axis], 1.0
    if handle.kind == HANDLE_PLANE:
        return _PLANE_COLOR, 0.6, (1.0, 1.0, 1.0), 1.0
    if handle.kind in {HANDLE_VIEW, HANDLE_UNIFORM}:
        return _VIEW_COLOR, 0.6, (1.0, 1.0, 1.0), 1.0
    return (0.85, 0.85, 0.85), 0.6, (1.0, 1.0, 1.0), 1.0


def _pixel_scale():
    """DPI factor equivalent to the native ``U.pixelsize``."""
    try:
        return max(1.0, float(bpy.context.preferences.system.ui_scale))
    except Exception:  # noqa: BLE001 - preferences unavailable during startup
        return 1.0


def _camera_rotation(context):
    rv3d = getattr(context, "region_data", None)
    if rv3d is None:
        return Quaternion()
    return rv3d.view_matrix.to_quaternion().inverted()


def _plane_matrix(plane_id, offset, size):
    """Matrix mapping the unit square onto a native flat plane handle."""
    first, second, normal = PLANES[plane_id]
    axes = {
        "X": Vector((1.0, 0.0, 0.0)),
        "Y": Vector((0.0, 1.0, 0.0)),
        "Z": Vector((0.0, 0.0, 1.0)),
    }
    u_axis = axes[first] * size
    v_axis = axes[second] * size
    n_axis = axes[normal]
    origin = axes[first] * offset + axes[second] * offset
    return Matrix((
        (u_axis.x, v_axis.x, n_axis.x, origin.x),
        (u_axis.y, v_axis.y, n_axis.y, origin.y),
        (u_axis.z, v_axis.z, n_axis.z, origin.z),
        (0.0, 0.0, 0.0, 1.0),
    ))


# --------------------------------------------------------------- shape generation
def _circle_verts(radius=1.0, segments=_CIRCLE_SEGMENTS, sweep=math.tau):
    """Polyline circle.

    The last point repeats the first so the loop reads closed, but there is no
    zero-length segment (the polyline geometry shader would normalize a null
    vector for one).
    """
    return [
        (
            radius * math.cos(sweep * index / segments),
            radius * math.sin(sweep * index / segments),
            0.0,
        )
        for index in range(segments + 1)
    ]


def _disc_verts(radius=1.0, segments=48):
    verts = []
    for index in range(segments):
        angle0 = math.tau * index / segments
        angle1 = math.tau * (index + 1) / segments
        verts.append((0.0, 0.0, 0.0))
        verts.append((radius * math.cos(angle0), radius * math.sin(angle0), 0.0))
        verts.append((radius * math.cos(angle1), radius * math.sin(angle1), 0.0))
    return verts


def _cone_verts(segments=_CONE_SEGMENTS):
    """Unit cone: base radius 1 at z=0, apex at z=1, base cap closed."""
    verts = []
    for index in range(segments):
        angle0 = math.tau * index / segments
        angle1 = math.tau * (index + 1) / segments
        p0 = (math.cos(angle0), math.sin(angle0), 0.0)
        p1 = (math.cos(angle1), math.sin(angle1), 0.0)
        apex = (0.0, 0.0, 1.0)
        verts.extend((p0, p1, apex))
        verts.extend(((0.0, 0.0, 0.0), p1, p0))
    return verts


def _cube_verts():
    """Unit cube from -1..1 (12 triangles, flat colour like the native preset)."""
    corners = (
        (-1.0, -1.0, -1.0), (1.0, -1.0, -1.0), (1.0, 1.0, -1.0), (-1.0, 1.0, -1.0),
        (-1.0, -1.0, 1.0), (1.0, -1.0, 1.0), (1.0, 1.0, 1.0), (-1.0, 1.0, 1.0),
    )
    faces = (
        (0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
        (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0),
    )
    verts = []
    for a, b, c, d in faces:
        verts.extend((corners[a], corners[b], corners[c]))
        verts.extend((corners[a], corners[c], corners[d]))
    return verts


def _band_verts(inner=0.86, outer=1.0, segments=48):
    """Filled annulus used as the native "dial" hover fill."""
    verts = []
    for index in range(segments):
        angle0 = math.tau * index / segments
        angle1 = math.tau * (index + 1) / segments
        i0 = (inner * math.cos(angle0), inner * math.sin(angle0), 0.0)
        o0 = (outer * math.cos(angle0), outer * math.sin(angle0), 0.0)
        i1 = (inner * math.cos(angle1), inner * math.sin(angle1), 0.0)
        o1 = (outer * math.cos(angle1), outer * math.sin(angle1), 0.0)
        verts.extend((i0, o0, o1))
        verts.extend((i0, o1, i1))
    return verts


def _sector_verts(sweep, segments=48):
    """Filled pie slice from angle 0 to angle ``sweep`` (native ghost arc)."""
    if abs(sweep) < 1e-6:
        sweep = 1e-6
    verts = []
    for index in range(segments):
        angle0 = sweep * index / segments
        angle1 = sweep * (index + 1) / segments
        verts.append((0.0, 0.0, 0.0))
        verts.append((math.cos(angle0), math.sin(angle0), 0.0))
        verts.append((math.cos(angle1), math.sin(angle1), 0.0))
    return verts


_QUAD_LINE = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 0.0))
_QUAD_FILL = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0),
              (0.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0))
_RADIUS_LINE = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))


# --------------------------------------------------------------------- gizmo
class PDT_GT_viewer_state_handle(Gizmo):
    """One declared handle; kind/axis live on the instance, set by the group."""

    bl_idname = HANDLE_GIZMO_IDNAME

    #: ``handle`` (a framework.handles.Handle) and ``size`` are assigned by the
    #: group in draw_prepare; they are plain Python attributes of the instance.
    handle = None
    size = 1.0

    # ------------------------------------------------------------------ shapes
    def _make_polyline(self, verts):
        batch, _shader = self.new_custom_shape("LINE_STRIP", verts)
        return (batch, gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR"))

    def _shapes(self):
        shapes = getattr(self, "_shape_cache", None)
        if shapes is not None:
            return shapes
        shapes = {
            "line": self._make_polyline(((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))),
            "radius": self._make_polyline(_RADIUS_LINE),
            "ring": self._make_polyline(_circle_verts()),
            "quad_line": self._make_polyline(_QUAD_LINE),
            "disc": self.new_custom_shape("TRIS", _disc_verts()),
            "cone": self.new_custom_shape("TRIS", _cone_verts()),
            "quad_fill": self.new_custom_shape("TRIS", _QUAD_FILL),
            "cube": self.new_custom_shape("TRIS", _cube_verts()),
            "band": self.new_custom_shape("TRIS", _band_verts()),
        }
        self._shape_cache = shapes
        return shapes

    def _sector_shape(self, sweep):
        # 3 degree buckets keep the draw-time allocation count low while still
        # following the drag closely; the sign matters (clockwise vs counter).
        clamped = math.copysign(min(abs(sweep), math.tau), sweep)
        bucket = int(round(math.degrees(clamped) / 3.0))
        cache = getattr(self, "_sector_cache", None)
        if cache is None:
            cache = self._sector_cache = {}
        shape = cache.get(bucket)
        if shape is None:
            if len(cache) > 96:  # a twitchy drag must not leak batches
                cache.clear()
            shape = self.new_custom_shape("TRIS", _sector_verts(bucket * math.radians(3.0)))
            cache[bucket] = shape
        return shape

    # ------------------------------------------------------------- low-level draw
    @staticmethod
    def _width_px(base_px, select):
        return base_px * _pixel_scale() + (_SELECT_BIAS_PX if select else 0.0)

    def _draw_polyline(self, shape, matrix, select_id, color, alpha, width_px):
        batch, shader = shape
        shader.bind()
        try:
            shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
        except Exception:  # noqa: BLE001 - some backends want a vec2
            pass
        shader.uniform_float("lineWidth", width_px)
        shader.uniform_float("color", (*color, alpha))
        if select_id is not None:
            gpu.select.load_id(select_id)
        with gpu.matrix.push_pop():
            gpu.matrix.multiply_matrix(matrix)
            batch.draw(shader)

    def _draw_fill(self, shape, matrix, select_id, color, alpha):
        batch, shader = shape
        shader.bind()
        shader.uniform_float("color", (*color, alpha))
        if select_id is not None:
            gpu.select.load_id(select_id)
        with gpu.matrix.push_pop():
            gpu.matrix.multiply_matrix(matrix)
            batch.draw(shader)

    # ------------------------------------------------------------- per-handle draw
    def _draw_translate(self, shapes, matrix, handle, color, alpha, select_id):
        select = select_id is not None
        matrix = matrix @ _AXIS_MATRIX[handle.axis]
        self._draw_polyline(
            shapes["line"],
            matrix @ Matrix.Translation((0.0, 0.0, _ARROW_START))
            @ Matrix.Diagonal((1.0, 1.0, _ARROW_END - _ARROW_START, 1.0)),
            select_id, color, alpha, self._width_px(_LINE_WIDTH_PX[HANDLE_TRANSLATE], select),
        )
        radius = _CONE_RADIUS_SELECT if select else _CONE_RADIUS
        length = _CONE_LENGTH_SELECT if select else _CONE_LENGTH
        self._draw_fill(
            shapes["cone"],
            matrix @ Matrix.Translation((0.0, 0.0, _ARROW_END))
            @ Matrix.Diagonal((radius, radius, length, 1.0)),
            select_id, color, alpha,
        )

    def _draw_scale(self, shapes, matrix, handle, color, alpha, select_id):
        select = select_id is not None
        matrix = matrix @ _AXIS_MATRIX[handle.axis]
        self._draw_polyline(
            shapes["line"],
            matrix @ Matrix.Translation((0.0, 0.0, _ARROW_START))
            @ Matrix.Diagonal((1.0, 1.0, _ARROW_END - _ARROW_START, 1.0)),
            select_id, color, alpha, self._width_px(_LINE_WIDTH_PX[HANDLE_SCALE], select),
        )
        half = _BOX_HALF_SELECT if select else _BOX_HALF
        self._draw_fill(
            shapes["cube"],
            matrix @ Matrix.Translation((0.0, 0.0, _ARROW_END + half))
            @ Matrix.Diagonal((half, half, half, 1.0)),
            select_id, color, alpha,
        )

    def _draw_plane(self, shapes, matrix, handle, color, alpha, select_id):
        select = select_id is not None
        size = _PLANE_SIZE_SELECT if select else _PLANE_SIZE
        local = matrix @ _plane_matrix(handle.axis, _PLANE_OFFSET, size)
        # Native plane handles are an outline plus a 50 % alpha fill.
        self._draw_fill(shapes["quad_fill"], local, select_id, color, alpha * 0.5)
        self._draw_polyline(
            shapes["quad_line"], local, select_id, color, alpha,
            self._width_px(_LINE_WIDTH_PX[HANDLE_PLANE], select),
        )

    def _draw_view(self, shapes, matrix, color, alpha, select_id):
        select = select_id is not None
        scale = Matrix.Diagonal((_VIEW_CIRCLE_RADIUS, _VIEW_CIRCLE_RADIUS, _VIEW_CIRCLE_RADIUS, 1.0))
        if select:
            # Native primitive circles draw a filled disc as their select shape.
            self._draw_fill(shapes["disc"], matrix @ scale, select_id, color, alpha)
        else:
            self._draw_polyline(
                shapes["ring"], matrix @ scale, None, color, alpha,
                self._width_px(_LINE_WIDTH_PX[HANDLE_VIEW], False),
            )

    def _draw_uniform(self, shapes, matrix, color, alpha, select_id):
        select = select_id is not None
        half = _UNIFORM_BOX_HALF_SELECT if select else _UNIFORM_BOX_HALF
        self._draw_fill(
            shapes["cube"],
            matrix @ Matrix.Diagonal((half, half, half, 1.0)),
            select_id, color, alpha,
        )

    def _draw_rotate(self, shapes, matrix, handle, color, alpha, select_id):
        select = select_id is not None
        if handle.axis == VIEW_AXIS:
            ring_matrix = matrix
            radius = _VIEW_RING_RADIUS
        else:
            ring_matrix = matrix @ _AXIS_MATRIX[handle.axis]
            radius = _ROTATE_RADIUS
        ring_matrix = ring_matrix @ Matrix.Diagonal((radius, radius, radius, 1.0))

        if select_id is None:
            sweep = getattr(self, "_drag_angle", 0.0)
            if getattr(self, "_dragging", False) and abs(sweep) > 0.02:
                # Native dial ghost arc: a translucent pie slice plus the two
                # helplines that mark the start and the current angle.
                self._draw_fill(
                    self._sector_shape(sweep), ring_matrix, None, _DRAG_ARC_COLOR, 0.20,
                )
                helpline_alpha = min(1.0, alpha + 0.2)
                for angle in (0.0, float(sweep)):
                    self._draw_polyline(
                        shapes["radius"], ring_matrix @ Matrix.Rotation(angle, 4, "Z"),
                        None, color, helpline_alpha, self._width_px(1.5, False),
                    )
            elif self.is_highlight:
                # Hover: a soft filled band along the ring reads as the native
                # "this ring is live" dial highlight.
                self._draw_fill(shapes["band"], ring_matrix, None, color, 0.28)

        self._draw_polyline(
            shapes["ring"], ring_matrix, select_id, color, alpha,
            self._width_px(_LINE_WIDTH_PX[HANDLE_ROTATE], select),
        )

    # ------------------------------------------------------------------ dispatch
    def _draw(self, context, select_id=None):
        handle = self.handle
        if handle is None:
            return
        matrix = self.matrix_world
        if self.is_highlight:
            color = tuple(self.color_highlight)
            alpha = float(self.alpha_highlight)
        else:
            color = tuple(self.color)
            alpha = float(self.alpha)
        shapes = self._shapes()
        kind = handle.kind
        if kind == HANDLE_TRANSLATE:
            self._draw_translate(shapes, matrix, handle, color, alpha, select_id)
        elif kind == HANDLE_PLANE:
            self._draw_plane(shapes, matrix, handle, color, alpha, select_id)
        elif kind == HANDLE_VIEW:
            self._draw_view(shapes, matrix, color, alpha, select_id)
        elif kind == HANDLE_ROTATE:
            self._draw_rotate(shapes, matrix, handle, color, alpha, select_id)
        elif kind == HANDLE_SCALE:
            self._draw_scale(shapes, matrix, handle, color, alpha, select_id)
        elif kind == HANDLE_UNIFORM:
            self._draw_uniform(shapes, matrix, color, alpha, select_id)

    def draw(self, context):
        if _DEBUG and getattr(self, "_debug_drawn", False) is False:
            self._debug_drawn = True
            _debug(
                "draw",
                self.handle.id if self.handle else None,
                "world_scale:",
                [round(value, 4) for value in self.matrix_world.to_scale()],
                "basis_scale:",
                [round(value, 4) for value in self.matrix_basis.to_scale()],
                "scale_basis:",
                round(getattr(self, "scale_basis", -1.0), 4),
                "hide:",
                self.hide,
            )
        gpu.state.blend_set("ALPHA")
        try:
            self._draw(context)
        finally:
            gpu.state.blend_set("NONE")

    def draw_select(self, context, select_id):
        # The select pass draws the same handles with WM_GIZMO_SELECT_BIAS-width
        # lines and inflated heads, which is how the native gizmos make thin
        # geometry easy to hit.
        gpu.state.blend_set("ALPHA")
        try:
            self._draw(context, select_id)
        finally:
            gpu.state.blend_set("NONE")

    # ------------------------------------------------------------------ modal
    def invoke(self, context, event):
        state = session.active_state()
        if state is None or self.handle is None:
            return {"CANCELLED"}
        drag = interaction.begin(context, state, self.handle, event)
        if drag is None:
            return {"CANCELLED"}
        self._drag = drag
        self._dragging = True
        self._drag_angle = 0.0
        global _DRAGGING
        _DRAGGING = True
        try:
            state.drag_begin(self.handle)
        except Exception:  # noqa: BLE001 - a broken state must not wedge the mouse
            import traceback

            traceback.print_exc()
            self._drag = None
            self._dragging = False
            _DRAGGING = False
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}

    def modal(self, context, event, tweak):
        state = session.active_state()
        if state is None or self._drag is None or self.handle is None:
            self._end(state, cancel=True)
            return {"CANCELLED"}
        tweaks = interaction.tweak_from_gizmo(tweak)
        if event.type == "MOUSEMOVE":
            result = interaction.update(self._drag, context, event, tweaks)
            try:
                state.drag_update(self.handle, result.value, tweaks)
            except Exception:  # noqa: BLE001
                import traceback

                traceback.print_exc()
                self._end(state, cancel=True)
                return {"CANCELLED"}
            if self.handle.kind == HANDLE_ROTATE:
                # Only used to draw the native-style angle arc; the drag maths
                # itself stays in framework.interaction / the state.
                try:
                    self._drag_angle = float(result.value)
                except (TypeError, ValueError):
                    self._drag_angle = 0.0
            return {"RUNNING_MODAL"}
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self._end(state, cancel=True)
            return {"CANCELLED"}
        if event.type == "LEFTMOUSE" and event.value == "RELEASE":
            self._end(state, cancel=False)
            return {"FINISHED"}
        return {"RUNNING_MODAL"}

    def _end(self, state, cancel):
        drag = getattr(self, "_drag", None)
        global _DRAGGING
        _DRAGGING = False
        if drag is None:
            return
        self._drag = None
        self._dragging = False
        self._drag_angle = 0.0
        if state is not None and self.handle is not None:
            try:
                state.drag_end(self.handle, cancel=cancel)
            except Exception:  # noqa: BLE001
                import traceback

                traceback.print_exc()

    def exit(self, context, cancel):
        state = session.active_state()
        self._end(state, cancel=cancel)


# --------------------------------------------------------------------- group
class PDT_GZG_viewer_state(GizmoGroup):
    """One persistent group for whichever state is active."""

    bl_idname = GIZMO_GROUP_IDNAME
    bl_label = "PDT Viewer State"
    bl_space_type = "VIEW_3D"
    bl_region_type = "WINDOW"
    bl_options = {"3D", "PERSISTENT"}

    @classmethod
    def poll(cls, context):
        state = session.active_state()
        if state is None:
            return False
        try:
            result = bool(state.handles())
        except Exception:  # noqa: BLE001
            return False
        _debug("poll", cls.bl_idname, result)
        return result

    def setup(self, context):
        self.pool = []
        for _index in range(_POOL_SIZE):
            gizmo = self.gizmos.new(HANDLE_GIZMO_IDNAME)
            gizmo.handle = None
            gizmo.hide = True
            gizmo.use_draw_modal = True
            gizmo.use_draw_hover = False
            gizmo.use_draw_value = False
            self.pool.append(gizmo)
        self._signature = None
        _debug("setup", len(self.pool), "gizmos")

    def draw_prepare(self, context):
        state = session.active_state()
        if state is None:
            _debug("draw_prepare: no state")
            return
        try:
            handles = state.handles()
        except Exception:  # noqa: BLE001
            handles = []
        _debug("draw_prepare", state.bl_idname, len(handles), "handles")
        origin = state.origin()
        orientation = state.orientation()
        camera = _camera_rotation(context)
        try:
            from . import preferences

            size = preferences.handle_size() * float(state.handle_scale())
        except Exception:  # noqa: BLE001
            size = 1.0

        for index, gizmo in enumerate(self.pool):
            handle = handles[index] if index < len(handles) else None
            gizmo.handle = handle
            if handle is None:
                gizmo.hide = True
                continue
            if handle.axis == VIEW_AXIS or handle.kind == HANDLE_VIEW:
                basis = Matrix.LocRotScale(origin, camera, Vector((1.0, 1.0, 1.0)))
            else:
                basis = Matrix.LocRotScale(origin, orientation, Vector((1.0, 1.0, 1.0)))
            gizmo.matrix_basis = basis
            gizmo.scale_basis = size
            color, alpha, highlight, highlight_alpha = _style(handle)
            gizmo.color = color
            gizmo.alpha = alpha
            gizmo.color_highlight = highlight
            gizmo.alpha_highlight = highlight_alpha
            # Matching the native transform gizmo's declared line width also feeds
            # the 3D select hotspot calculation; the depth bias keeps the centre
            # handles from stealing hits from the axis arrows.
            gizmo.line_width = _LINE_WIDTH_PX.get(handle.kind, 2.0)
            gizmo.select_bias = 2.0 if handle.kind == HANDLE_VIEW else 0.0
            gizmo.hide = False
        self._signature = tuple((handle.kind, handle.axis) for handle in handles)
        if _DEBUG and getattr(self, "_debug_once", False) is False:
            self._debug_once = True
            _debug(
                "after prepare:",
                [(pool.handle.id if pool.handle else None, pool.hide) for pool in self.pool],
                "origin:",
                [round(value, 3) for value in origin],
                "size:",
                size,
            )


classes = (
    PDT_GT_viewer_state_handle,
    PDT_GZG_viewer_state,
)

#: True while a handle modal owns the mouse.  The session operator asks this before
#: swallowing Esc, so a drag can cancel itself instead of ending the session with a
#: half-applied value.
_DRAGGING = False


def is_dragging():
    return _DRAGGING


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:  # noqa: BLE001
            pass
