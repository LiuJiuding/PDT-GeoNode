# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Guide geometry: the Blender counterpart of Houdini's ``sopguide``/drawable layer.

A viewer state implements ``draw_guide(guide)`` and appends primitives in **world
space**; :mod:`..interface` calls it every redraw (3D) and draws the labels in the
2D pass.  This is what a falloff node needs to show what the operation actually
does: the falloff shape, the real axis/plane the curve lives in, a radius ring, the
wipe arc, and a read-out label next to the handle being dragged.

The Houdini notes (``docs/pop-hda-guide-and-viewerstate.md``, appendix A.1/A.8) are
the reason this exists as a framework feature instead of per-state drawing code:
guides are the *first* thing that goes visually wrong, and every state needs the
same line/ring/arc/label vocabulary.  Blender has one advantage the Houdini notes
do not: the guide is rebuilt from live values every redraw, so there is no
``onParmChange`` refresh dance and no stale geometry.  The notes' "the guide must
match the real axis/plane, and the wedge needs its two radius lines" lessons are
also why :meth:`Guide.arc` always emits the two centre->end edges.

Rendering contract
------------------
* 3D lines are **screen-constant width**: the collected width is in logical pixels
  and is multiplied by the UI scale at draw time (the native overlays use ~1.5-2 px),
  so a guide looks the same at 100 % and 150 % DPI.
* Lines are anti-aliased and drawn with ``depth_test NONE``/``depth_mask False`` so
  the wireframe reads on top of the mesh (Houdini's ``sopguide`` is an overlay too).
* All GPU state touched here is saved and restored - a guide must never change how
  the rest of the viewport draws.
* Points are drawn in the **2D (POST_PIXEL) pass** as screen-constant filled discs
  with a dark rim, because world-space point geometry changes size with the zoom.
* Labels are drawn in the 2D pass with a UI-scaled font, a dark shadow for contrast,
  and are clamped inside the viewport's visible rectangle so a label anchored near
  a header/corner cannot end up hidden behind another region (measured: the bottom
  baseline of a label was landing under the 3D view header).

Every collector is defensive: non-finite / absurd coordinates, zero-length lines,
a zero radius circle, a zero axis or a bad segment count are skipped instead of
raising or producing invisible garbage.  A guide bug must never take the viewport
down.

Collected primitives (also read by the headless tests):

``segments``   ``(a, b, color, width)`` - ``a``/``b`` are :class:`Vector`
``polylines``  ``(points, color, width, closed)`` - ``points`` is a tuple of Vectors
``points``     ``(co, color, size)`` - ``size`` is a diameter in logical pixels
``labels``     ``(co, text, color, offset)``
"""

from __future__ import annotations

import math

import blf
import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

#: The orange from the Houdini guide network (``color1`` in the notes).
DEFAULT_COLOR = (1.0, 0.55, 0.1, 1.0)

#: Default label colour (the read-out states pass their own warmer tint).
DEFAULT_LABEL_COLOR = (1.0, 1.0, 1.0, 1.0)

_UI_SCALE_FALLBACK = 1.0
#: Logical-pixel line widths are clamped to a sane range before drawing.
_MIN_WIDTH_PX = 0.5
_MAX_WIDTH_PX = 32.0
#: Circle/arc segment counts are clamped; 64+ is enough for a 1 px ring with no
#: visible faceting at normal zoom levels.
_MIN_SEGMENTS = 3
_MAX_SEGMENTS = 512
#: Coordinates beyond this (world units) are treated as garbage: float precision
#: makes the projected line unusable and a state with a broken matrix must not
#: paint a screen-wide streak.
_MAX_COORD = 1.0e6
#: Base label font size in logical pixels; scaled by the UI scale at draw time.
_LABEL_SIZE_PX = 13.0
_MIN_LABEL_SIZE_PX = 8.0
_MAX_LABEL_SIZE_PX = 48.0
#: Points smaller than this would be invisible: clamp the drawn diameter.
_MIN_POINT_PX = 3.0
_MAX_POINT_PX = 48.0
#: Circle resolution for the 2D point discs (small, so 12 is smooth enough).
_POINT_SEGMENTS = 12

#: Dark rim under point discs and shadow under labels (contrast on light meshes).
_SHADOW_COLOR = (0.0, 0.0, 0.0, 0.75)


# --------------------------------------------------------------------- sanitising
def _finite(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _float(value, default):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _rgb(color):
    """A finite RGBA tuple; invalid input falls back to the guide orange."""
    if color is None:
        return DEFAULT_COLOR
    try:
        components = [float(component) for component in color]
    except (TypeError, ValueError):
        return DEFAULT_COLOR
    if len(components) == 3:
        components.append(1.0)
    if len(components) < 4 or not all(math.isfinite(value) for value in components):
        return DEFAULT_COLOR
    return tuple(max(0.0, min(1.0, value)) for value in components)


def _width(width):
    """Line width in logical pixels, clamped to a drawable range."""
    value = _float(width, 2.0)
    return max(_MIN_WIDTH_PX, min(_MAX_WIDTH_PX, value))


def _segments(count, default, minimum=_MIN_SEGMENTS):
    if count is None:
        count = default
    try:
        value = int(count)
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(_MAX_SEGMENTS, value))


def _co3(value):
    """A finite, reasonably sized world-space :class:`Vector`, or ``None``."""
    try:
        vector = Vector(value)
    except (TypeError, ValueError, IndexError):
        return None
    if len(vector) != 3:
        return None
    if not all(math.isfinite(component) for component in vector):
        return None
    if max(abs(component) for component in vector) > _MAX_COORD:
        return None
    return vector


def _basis(axis):
    """Two unit vectors spanning the plane perpendicular to *axis*, or ``None``."""
    try:
        direction = Vector(axis)
    except (TypeError, ValueError, IndexError):
        return None
    if len(direction) != 3 or not all(math.isfinite(component) for component in direction):
        return None
    if direction.length < 1.0e-9:
        return None
    direction.normalize()
    reference = Vector((0.0, 0.0, 1.0)) if abs(direction.z) < 0.9 else Vector((1.0, 0.0, 0.0))
    first = direction.cross(reference)
    if first.length < 1.0e-9:
        return None
    first.normalize()
    second = direction.cross(first)
    if second.length < 1.0e-9:
        return None
    second.normalize()
    return first, second


def _ui_scale(context=None):
    """The UI/DPI factor; line widths and font sizes are logical pixels."""
    context = context if context is not None else bpy.context
    try:
        system = context.preferences.system
    except Exception:  # noqa: BLE001 - headless probe without preferences
        return _UI_SCALE_FALLBACK
    scale = float(getattr(system, "ui_scale", 0.0) or 0.0)
    if scale > 0.0:
        return scale
    dpi = float(getattr(system, "dpi", 0.0) or 0.0)
    return (dpi / 72.0) if dpi > 0.0 else _UI_SCALE_FALLBACK


# ------------------------------------------------------------------ 2D helpers
def _region_view(context=None):
    """(region, RegionView3D) for the 3D viewport being painted, or (None, None).

    ``bpy.context`` inside a draw handler normally already points at the WINDOW
    region of the SpaceView3D, but some call paths give a context without
    ``region_data``; fall back through ``region.data`` and the active space.
    """
    context = context if context is not None else bpy.context
    region = getattr(context, "region", None)
    rv3d = getattr(context, "region_data", None)
    if region is None or getattr(region, "type", None) != "WINDOW":
        area = getattr(context, "area", None)
        if area is not None and getattr(area, "type", None) == "VIEW_3D":
            fallback = next((item for item in area.regions if item.type == "WINDOW"), None)
            region = fallback or region
    if rv3d is None and region is not None:
        rv3d = getattr(region, "data", None)
    if rv3d is None:
        area = getattr(context, "area", None)
        if area is not None:
            spaces = getattr(area, "spaces", None)
            space = spaces.active if spaces is not None else None
            rv3d = getattr(space, "region_3d", None)
    if region is None or rv3d is None:
        return None, None
    return region, rv3d


def _view_insets(context, region):
    """Pixels hidden behind the 3D view's header/tool strips (measured, not guessed).

    The SpaceView3D WINDOW region covers the whole area including the header
    strips, so text clamped to ``region.height`` would land underneath them.
    """
    left = 0.0
    top = 0.0
    area = getattr(context, "area", None)
    if area is None:
        return left, top
    try:
        regions = tuple(area.regions)
    except Exception:  # noqa: BLE001
        return left, top
    for item in regions:
        if item is region:
            continue
        kind = getattr(item, "type", "")
        if kind in {"HEADER", "TOOL_HEADER"}:
            top += float(getattr(item, "height", 0) or 0)
        elif kind in {"TOOLS", "UI"} and getattr(item, "width", 0) < 80:
            left = max(left, float(getattr(item, "width", 0) or 0))
    return left, top


def _disc_verts(x, y, radius, segments=_POINT_SEGMENTS):
    """Triangle list for a filled screen-space disc."""
    verts = []
    for index in range(segments):
        angle0 = math.tau * index / segments
        angle1 = math.tau * (index + 1) / segments
        verts.append((x, y))
        verts.append((x + radius * math.cos(angle0), y + radius * math.sin(angle0)))
        verts.append((x + radius * math.cos(angle1), y + radius * math.sin(angle1)))
    return verts


class _SavedGpuState:
    """Save/restore the small part of the GPU state guide drawing touches."""

    __slots__ = ("blend", "depth_test", "depth_mask")

    def __enter__(self):
        self.blend = gpu.state.blend_get()
        self.depth_test = gpu.state.depth_test_get()
        self.depth_mask = gpu.state.depth_mask_get()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            gpu.state.depth_mask_set(self.depth_mask)
        except Exception:  # noqa: BLE001 - never mask the original exception
            pass
        try:
            gpu.state.depth_test_set(self.depth_test)
        except Exception:  # noqa: BLE001
            pass
        try:
            gpu.state.blend_set(self.blend)
        except Exception:  # noqa: BLE001
            pass
        return False


class Guide:
    """One frame of guide geometry; created and filled by ``ViewerState.draw_guide``."""

    def __init__(self):
        self.segments = []
        self.polylines = []
        self.points = []
        self.labels = []

    # ------------------------------------------------------------------ collect
    def line(self, start, end, color=None, width=2.0):
        try:
            first = _co3(start)
            last = _co3(end)
            if first is None or last is None:
                return
            if (last - first).length < 1.0e-9:
                return  # a zero-length line has nothing to show
            self.segments.append((first, last, _rgb(color), _width(width)))
        except Exception:  # noqa: BLE001 - guide collection must never raise
            return

    def polyline(self, points, color=None, width=2.0, closed=False):
        try:
            coords = []
            for point in points:
                vector = _co3(point)
                if vector is None:
                    return  # skip the whole primitive: a gap would mislead
                coords.append(vector)
            if len(coords) < 2:
                return
            self.polylines.append(
                (tuple(coords), _rgb(color), _width(width), bool(closed))
            )
        except Exception:  # noqa: BLE001
            return

    def circle(self, center, axis, radius, color=None, width=2.0, segments=64):
        try:
            origin = _co3(center)
            span = _basis(axis)
            radius = _float(radius, 0.0)
            if origin is None or span is None or radius <= 1.0e-9:
                return  # degenerate: nothing visible to draw
            first, second = span
            count = _segments(segments, 64)
            points = tuple(
                origin
                + first * (radius * math.cos(math.tau * index / count))
                + second * (radius * math.sin(math.tau * index / count))
                for index in range(count + 1)
            )
            self.polyline(points, color=color, width=width)
        except Exception:  # noqa: BLE001
            return

    def arc(
        self,
        center,
        axis,
        radius,
        start_angle,
        end_angle,
        color=None,
        width=2.0,
        segments=32,
    ):
        try:
            origin = _co3(center)
            span = _basis(axis)
            radius = _float(radius, 0.0)
            start = _float(start_angle, None)
            end = _float(end_angle, None)
            if origin is None or span is None or radius <= 1.0e-9:
                return
            if start is None or end is None:
                return
            sweep = end - start
            if abs(sweep) < 1.0e-9:
                return  # no visible wedge
            first, second = span
            count = _segments(segments, 32, minimum=2)
            points = tuple(
                origin
                + first * (radius * math.cos(start + sweep * index / count))
                + second * (radius * math.sin(start + sweep * index / count))
                for index in range(count + 1)
            )
            self.polyline(points, color=color, width=width)
            # Wedge edges: the Houdini notes had to add these to the radial wipe
            # guide because an arc alone does not show which way the wedge points.
            self.line(origin, points[0], color=color, width=width)
            self.line(origin, points[-1], color=color, width=width)
        except Exception:  # noqa: BLE001
            return

    def point(self, co, color=None, size=6.0):
        try:
            position = _co3(co)
            if position is None:
                return
            diameter = _float(size, 6.0)
            diameter = max(_MIN_POINT_PX, min(_MAX_POINT_PX, diameter))
            self.points.append((position, _rgb(color), diameter))
        except Exception:  # noqa: BLE001
            return

    def label(self, co, text, color=DEFAULT_LABEL_COLOR, offset=(12.0, 12.0)):
        try:
            position = _co3(co)
            if position is None or text is None:
                return
            text = str(text)
            if not text.strip():
                return
            offset_x = _float(offset[0], 12.0)
            offset_y = _float(offset[1], 12.0)
            self.labels.append((position, text, _rgb(color), (offset_x, offset_y)))
        except Exception:  # noqa: BLE001
            return

    # ------------------------------------------------------------------ status
    def clear(self):
        self.segments.clear()
        self.polylines.clear()
        self.points.clear()
        self.labels.clear()

    def is_empty(self):
        return not (self.segments or self.polylines or self.points or self.labels)

    # ------------------------------------------------------------------ render
    def draw_3d(self, context=None):
        """Draw the 3D primitives; called from the POST_VIEW handler.

        Only lines live in the 3D pass: points and labels are screen-sized and are
        drawn by :meth:`draw_labels` in the 2D pass.
        """
        if not (self.segments or self.polylines):
            return
        scale = _ui_scale(context)
        try:
            with _SavedGpuState():
                gpu.state.blend_set("ALPHA")
                gpu.state.depth_test_set("NONE")
                gpu.state.depth_mask_set(False)
                shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
                shader.bind()
                try:
                    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
                except Exception:  # noqa: BLE001 - backend may not expose it
                    pass
                try:
                    # The polyline shader can anti-alias (`lineSmooth`); the native
                    # gizmo leaves it off, guides look better with it on.
                    shader.uniform_bool("lineSmooth", True)
                except Exception:  # noqa: BLE001 - older shader variant
                    pass
                self._draw_segments_3d(shader, scale)
                self._draw_polylines_3d(shader, scale)
        except Exception:  # noqa: BLE001 - a guide must never take the viewport down
            return

    def _draw_segments_3d(self, shader, scale):
        # Merge all plain segments that share a colour/width into one LINES batch:
        # a state can emit dozens of axis ticks without a draw call each.
        groups = {}
        for start, end, color, width in self.segments:
            groups.setdefault((color, _width(width)), []).extend((tuple(start), tuple(end)))
        for (color, width), coords in groups.items():
            try:
                batch = batch_for_shader(shader, "LINES", {"pos": coords})
                shader.uniform_float("lineWidth", width * scale)
                shader.uniform_float("color", color)
                batch.draw(shader)
            except Exception:  # noqa: BLE001 - skip one broken primitive only
                continue

    def _draw_polylines_3d(self, shader, scale):
        for points, color, width, closed in self.polylines:
            try:
                coords = [tuple(point) for point in points]
                if closed and coords[0] != coords[-1]:
                    coords.append(coords[0])
                batch = batch_for_shader(shader, "LINE_STRIP", {"pos": coords})
                shader.uniform_float("lineWidth", _width(width) * scale)
                shader.uniform_float("color", color)
                batch.draw(shader)
            except Exception:  # noqa: BLE001
                continue

    def draw_labels(self, context=None):
        """2D pass: screen-constant point discs first, then the labels.

        Despite the name (kept for the ``interface.py`` call site) this is the whole
        POST_PIXEL pass: points must be screen-sized, so they belong here rather
        than in ``draw_3d``.
        """
        if not (self.points or self.labels):
            return
        region, rv3d = _region_view(context)
        if region is None or rv3d is None:
            return
        width = int(getattr(region, "width", 0) or 0)
        height = int(getattr(region, "height", 0) or 0)
        if width <= 0 or height <= 0:
            return
        scale = _ui_scale(context)
        try:
            with _SavedGpuState():
                gpu.state.blend_set("ALPHA")
                if self.points:
                    self._draw_points_2d(region, rv3d, scale)
                if self.labels:
                    inset_left, inset_top = _view_insets(context, region)
                    self._draw_labels_2d(
                        region, rv3d, scale, float(inset_left), float(inset_top)
                    )
        except Exception:  # noqa: BLE001
            return

    def _draw_points_2d(self, region, rv3d, scale):
        projected = []
        for co, color, size in self.points:
            try:
                screen = location_3d_to_region_2d(region, rv3d, co)
            except Exception:  # noqa: BLE001
                continue
            if screen is None:
                continue  # behind the camera
            projected.append((float(screen[0]), float(screen[1]), color, size))
        if not projected:
            return

        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        shader.bind()

        # Dark rim first (one batch for every point), then the coloured discs.
        try:
            rim_verts = []
            for x, y, _color, size in projected:
                radius = max(1.0, 0.5 * size * scale) + 1.0
                rim_verts.extend(_disc_verts(x, y, radius))
            batch = batch_for_shader(shader, "TRIS", {"pos": rim_verts})
            shader.uniform_float("color", _SHADOW_COLOR)
            batch.draw(shader)
        except Exception:  # noqa: BLE001
            pass

        groups = {}
        for x, y, color, size in projected:
            radius = max(1.0, 0.5 * size * scale)
            groups.setdefault(color, []).extend(_disc_verts(x, y, radius))
        for color, verts in groups.items():
            try:
                batch = batch_for_shader(shader, "TRIS", {"pos": verts})
                shader.uniform_float("color", color)
                batch.draw(shader)
            except Exception:  # noqa: BLE001
                continue

    def _draw_labels_2d(self, region, rv3d, scale, inset_left, inset_top):
        region_width = float(getattr(region, "width", 0) or 0)
        region_height = float(getattr(region, "height", 0) or 0)
        size = max(_MIN_LABEL_SIZE_PX, min(_MAX_LABEL_SIZE_PX, _LABEL_SIZE_PX * scale))
        try:
            blf.size(0, size)
        except Exception:  # noqa: BLE001 - no font: nothing legible to draw
            return

        # A dark drop shadow keeps the read-out readable on a bright mesh; it also
        # makes a white label work over the light grey Houdini-style guide lines.
        shadow = False
        try:
            blf.enable(0, blf.SHADOW)
            blf.shadow(0, 3, 0.0, 0.0, 0.0, 0.95)
            blf.shadow_offset(0, 1, -1)
            shadow = True
        except Exception:  # noqa: BLE001
            shadow = False
        try:
            margin = 2.0
            left = inset_left + margin
            bottom = margin
            for co, text, color, offset in self.labels:
                try:
                    screen = location_3d_to_region_2d(region, rv3d, co)
                except Exception:  # noqa: BLE001
                    continue
                if screen is None:
                    continue
                try:
                    text_width, text_height = blf.dimensions(0, text)
                except Exception:  # noqa: BLE001
                    text_width, text_height = 0.55 * size * len(text), size
                x = screen[0] + offset[0] * scale
                y = screen[1] + offset[1] * scale
                # Keep the text inside the part of the region that is not covered
                # by the header/tool strips; a label hidden under the header is a
                # silent failure (measured with a world anchor above the gizmo).
                x = max(left, min(region_width - text_width - margin, x))
                y = max(bottom, min(region_height - inset_top - text_height - margin, y))
                try:
                    blf.color(0, *color)
                    blf.position(0, x, y, 0.0)
                    blf.draw(0, text)
                except Exception:  # noqa: BLE001 - text is never worth a crash
                    continue
        finally:
            if shadow:
                try:
                    blf.disable(0, blf.SHADOW)
                except Exception:  # noqa: BLE001
                    pass
