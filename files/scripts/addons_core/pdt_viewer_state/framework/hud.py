# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Read-only hint bar (no editable panel, no mouse interaction).

The viewport HUD is deliberately **not interactive**: it prints the state title, the
active control group and the state's shortcut list, and nothing else.  All mouse
input belongs to the 3D handles, so there is no hit-testing, no hover/drag state and
no event dispatch here - only :func:`draw` and :func:`reset`.

Placement is measured, never guessed.  Blender draws two overlays into the same
WINDOW region the HUD paints in, and the hint bar has to clear both:

* the viewport chrome - the tool column (``TOOLS`` region) on the left and the area
  header / tool-header strips at the top, read from ``context.area.regions``;
* the viewport **text info overlay** ("User Perspective", object info, ...), drawn at
  ``ED_region_visible_rect(region).xmin/ymax`` below those strips.  Its line height
  is ``widget.points * ui_scale * 1.6`` (``VIEW3D_OVERLAY_LINEHEIGHT`` in
  ``view3d_draw.cc``); the line count comes from the same preferences/overlay flags
  the native overlay reads (``prefs.view.show_view_name`` / ``show_object_info``,
  ``View3DOverlay.show_text`` / ``show_stats`` / ``show_performance``).

Only then does the bar's own geometry start: a compact popover with a 1 px rounded
border, a soft shadow, the state title in white, the active group in the theme's
selection blue, and one row per hint - a small rounded key chip in amber followed by
the label.  Colours come from ``preferences.themes[0].user_interface`` with measured
dark-theme fallbacks.  Nothing here writes a preference or keeps state between
frames.
"""

from __future__ import annotations

import math
import traceback
from dataclasses import dataclass, field

import blf
import gpu
from gpu_extras.batch import batch_for_shader

from ..utils.constants import (
    HUD_CORNER,
    HUD_MARGIN,
    HUD_PADDING,
    HUD_SMALL_TEXT_SIZE,
    HUD_TEXT_SIZE,
)

# --------------------------------------------------------------------- metrics
#: Text sizes of the title line and the hint rows (logical px, scaled at draw time).
HUD_TITLE_TEXT_SIZE = HUD_TEXT_SIZE * 1.14
HUD_BODY_TEXT_SIZE = HUD_SMALL_TEXT_SIZE * 1.02
#: One hint row: chip height, horizontal chip padding, chip radius, chip-to-label gap.
HUD_ROW_HEIGHT = 16.0
HUD_CHIP_HEIGHT = 14.0
HUD_CHIP_PAD = 4.0
HUD_CHIP_RADIUS = 2.5
HUD_CHIP_GAP = 6.0
#: Header line, gap under it, hairline, gap before the first row.
HUD_HEADER_GAP = 4.0
HUD_SEPARATOR_GAP = 5.0
#: The bar stays a strip: content wider than this is elided.
HUD_MAX_CONTENT_WIDTH = 300.0
#: blf positions text by its baseline; Blender centres a row by
#: ``(rect_height - (ascender + descender)) / 2``, i.e. this fraction of the font
#: size below the row centre for the default UI font.
HUD_BASELINE_FACTOR = 0.346
#: ``VIEW3D_OVERLAY_LINEHEIGHT`` in ``view3d_draw.cc``:
#: ``ui::style_get()->widget.points * UI_SCALE_FAC * 1.6f``.
VIEW3D_INFO_LINE_FACTOR = 1.6
#: Extra reserve when the info overlay can print variable-length blocks.
VIEW3D_INFO_STATS_LINES = 8
VIEW3D_INFO_PERF_LINES = 4

#: Measured Blender-dark theme values, used when a theme/attr is unavailable.
_FALLBACK_PANEL_BG = (0.094, 0.094, 0.094, 1.0)
_FALLBACK_BORDER = (0.239, 0.239, 0.239, 1.0)
_FALLBACK_TEXT = (0.902, 0.902, 0.902, 1.0)
_FALLBACK_SELECT_BLUE = (0.278, 0.447, 0.702, 1.0)
_FALLBACK_WARNING = (0.675, 0.529, 0.216, 1.0)
_FALLBACK_KEY = (1.0, 0.80, 0.35, 1.0)


# ---------------------------------------------------------------------- helpers
def _luma(color) -> float:
    return 0.2126 * float(color[0]) + 0.7152 * float(color[1]) + 0.0722 * float(color[2])


def _with_alpha(color, alpha):
    return (float(color[0]), float(color[1]), float(color[2]), float(alpha))


def _mix(first, second, factor):
    factor = min(1.0, max(0.0, float(factor)))
    return (
        float(first[0]) + (float(second[0]) - float(first[0])) * factor,
        float(first[1]) + (float(second[1]) - float(first[1])) * factor,
        float(first[2]) + (float(second[2]) - float(first[2])) * factor,
        float(first[3]) if len(first) > 3 else 1.0,
    )


def _lighten(color, amount):
    """Value lift in the spirit of Blender's ``widget_active_color``."""
    return _mix(color, (1.0, 1.0, 1.0, color[3] if len(color) > 3 else 1.0), amount)


def ui_scale(context=None) -> float:
    """Blender's UI (DPI/resolution) scale, pixels per logical unit."""
    try:
        system = context.preferences.system
    except Exception:  # noqa: BLE001 - headless context
        return 1.0
    scale = float(getattr(system, "ui_scale", 0.0) or 0.0)
    if scale > 0.0:
        return scale
    dpi = float(getattr(system, "dpi", 0.0) or 0.0)
    return (dpi / 72.0) if dpi > 0.0 else 1.0


def _hud_scale(context) -> float:
    """UI scale x the user's HUD-size preference."""
    try:
        from .. import preferences

        user = float(preferences.hud_scale())
    except Exception:  # noqa: BLE001 - headless probe without preferences
        user = 1.0
    return ui_scale(context) * max(0.5, user)


def _show_hints(context) -> bool:
    try:
        from .. import preferences

        return bool(preferences.show_hints())
    except Exception:  # noqa: BLE001
        return True


def _text_width(text, size) -> float:
    try:
        blf.size(0, size)
        return float(blf.dimensions(0, str(text))[0])
    except Exception:  # noqa: BLE001 - no font yet (startup/headless): estimate
        return 0.55 * float(size) * len(str(text))


def _text(x, y, text, size, color, max_width=None):
    """Draw *text* with its baseline at *y*; elide when wider than *max_width*."""
    text = str(text)
    if not text:
        return
    if max_width is not None and max_width > 0.0:
        text = _elide(text, size, max_width)
    try:
        blf.size(0, max(1.0, float(size)))
        blf.color(
            0,
            float(color[0]),
            float(color[1]),
            float(color[2]),
            float(color[3]) if len(color) > 3 else 1.0,
        )
        blf.position(0, float(x), float(y), 0.0)
        blf.draw(0, text)
    except Exception:  # noqa: BLE001 - a font that is not ready must not kill drawing
        traceback.print_exc()


def _elide(text, size, max_width) -> str:
    try:
        if _text_width(text, size) <= max_width:
            return text
        suffix = "…"
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if _text_width(text[:middle] + suffix, size) <= max_width:
                low = middle
            else:
                high = middle - 1
        return text[:low] + suffix if low > 0 else suffix
    except Exception:  # noqa: BLE001
        return str(text)


def _baseline(center_y, size) -> float:
    return float(center_y) - float(size) * HUD_BASELINE_FACTOR


def _window_region(context):
    """The WINDOW region this POST_PIXEL handler paints in."""
    region = getattr(context, "region", None)
    if region is not None and getattr(region, "type", "") == "WINDOW":
        return region
    area = getattr(context, "area", None)
    if area is None:
        return region
    try:
        for candidate in area.regions:
            if candidate.type == "WINDOW" and candidate.width > 2 and candidate.height > 2:
                return candidate
    except Exception:  # noqa: BLE001 - fake context in tests
        pass
    return region


def _chrome_insets(context):
    """``(left, top)`` pixels the viewport chrome covers inside the WINDOW region.

    The 3D viewport's WINDOW region spans the whole area; the tool shelf (a tall left
    column) and the header/tool-header strips (thin full-width rows at the top) are
    drawn over it.  Measured from ``area.regions`` so the bar clears them on any
    layout, not just the default 2100x1221 one.
    """
    area = getattr(context, "area", None)
    window = _window_region(context)
    if area is None or window is None:
        return 0.0, 0.0
    try:
        regions = list(area.regions)
    except Exception:  # noqa: BLE001
        return 0.0, 0.0
    window_left = float(window.x)
    window_top = float(window.y + window.height)
    window_width = float(window.width)
    window_height = float(window.height)

    left = 0.0
    strips = []
    for candidate in regions:
        if candidate is window:
            continue
        width = float(candidate.width)
        height = float(candidate.height)
        if width <= 2.0 or height <= 2.0:
            continue
        # A tall left column: the tool shelf.
        if (
            abs(float(candidate.x) - window_left) <= 1.0
            and height >= window_height * 0.5
            and width <= window_width * 0.45
        ):
            left = max(left, width)
        # A thin full-width row at the top: the area header or the tool header.
        if width >= window_width * 0.5 and height <= window_height * 0.3:
            strips.append(candidate)

    # Stack the top strips downwards from the window's top edge.
    cursor = window_top
    for candidate in sorted(strips, key=lambda item: item.y + item.height, reverse=True):
        top_edge = float(candidate.y + candidate.height)
        if abs(top_edge - cursor) <= 2.0:
            cursor = float(candidate.y)
    top = max(0.0, window_top - cursor)
    return left, top


def _viewport_info_lines(context) -> int:
    """How many text lines the viewport's top-left info overlay will draw.

    Mirrors ``view3d_draw_region_info`` (``view3d_draw.cc``): the block is skipped
    entirely when ``View3DOverlay.show_text`` is off, and otherwise prints the view
    name (``prefs.view.show_view_name``), the object info
    (``prefs.view.show_object_info``), optional grid-unit / engine lines, then stats
    and performance blocks when those overlays are enabled.
    """
    lines = 0
    try:
        view3d = getattr(context, "space_data", None)
        overlay = getattr(view3d, "overlay", None) if view3d is not None else None
        if overlay is not None and not bool(getattr(overlay, "show_overlays", True)):
            # V3D_HIDE_OVERLAYS: the whole info block is skipped.
            return 0
        if overlay is not None and not bool(getattr(overlay, "show_text", True)):
            return 0
        preferences = getattr(context, "preferences", None)
        view = getattr(preferences, "view", None) if preferences is not None else None
        if view is not None:
            if bool(getattr(view, "show_view_name", True)):
                lines += 1
            if bool(getattr(view, "show_object_info", True)):
                lines += 1
        else:
            lines = 2
        if overlay is not None:
            if bool(getattr(overlay, "show_stats", False)):
                lines += VIEW3D_INFO_STATS_LINES
            if bool(getattr(overlay, "show_performance", False)):
                lines += VIEW3D_INFO_PERF_LINES
        # An axis-aligned ortho view adds the grid-unit name line (only when a grid
        # axis/floor is drawn at all).
        region_data = getattr(context, "region_data", None)
        if region_data is None:
            space = getattr(context, "space_data", None)
            region_data = getattr(space, "region_3d", None)
        if region_data is not None:
            perspective = _is_perspective(region_data)
            if not perspective:
                grid_shown = True
                if overlay is not None:
                    grid_shown = any(
                        bool(getattr(overlay, attribute, False))
                        for attribute in ("show_floor", "show_axis_x", "show_axis_y", "show_axis_z")
                    )
                if grid_shown:
                    lines += 1
    except Exception:  # noqa: BLE001 - a probe without a real context
        return 2
    return lines


def _is_perspective(region_data) -> bool:
    """RegionView3D perspective flag (``is_perspective`` on 5.x, ``is_persp`` before)."""
    value = getattr(region_data, "is_perspective", None)
    if value is None:
        value = getattr(region_data, "is_persp", None)
    if value is None:
        value = str(getattr(region_data, "view_perspective", "PERSP")).upper().startswith("PERSP")
    return bool(value)


def _info_line_height(context) -> float:
    """``VIEW3D_OVERLAY_LINEHEIGHT``: widget points x UI scale x 1.6."""
    points = 11.0
    try:
        styles = context.preferences.ui_styles
        if len(styles) > 0:
            points = float(getattr(styles[0].widget, "points", points) or points)
    except Exception:  # noqa: BLE001
        points = 11.0
    return max(7.0, points * ui_scale(context)) * VIEW3D_INFO_LINE_FACTOR


def _widget_unit(context) -> float:
    """Approximation of ``U.widget_unit`` (``round(18 * scale) + 2 * pixelsize``)."""
    scale = ui_scale(context)
    try:
        pixelsize = int(getattr(context.preferences.system, "pixel_size", 1) or 1)
    except Exception:  # noqa: BLE001
        pixelsize = 1
    return float(int(round(18.0 * scale)) + 2 * pixelsize)


def _info_block_height(context) -> float:
    """Height the text info overlay occupies below the viewport chrome."""
    lines = _viewport_info_lines(context)
    if lines <= 0:
        return 0.0
    # 0.1 * U.widget_unit top margin + n line heights + a descender of the last line.
    font_pixel = max(7.0, _info_line_height(context) / VIEW3D_INFO_LINE_FACTOR)
    return 0.1 * _widget_unit(context) + lines * _info_line_height(context) + 0.25 * font_pixel


# ---------------------------------------------------------------------- palette
@dataclass(frozen=True)
class Palette:
    """Every colour the hint bar paints, resolved once per frame from the theme."""

    bg: tuple
    border: tuple
    separator: tuple
    shadow: tuple
    title: tuple
    group: tuple
    label: tuple
    label_warning: tuple
    chip_bg: tuple
    chip_border: tuple
    chip_text: tuple


def _theme_colour(ui, widget_name, member, fallback):
    try:
        value = getattr(getattr(ui, widget_name), member)
        red, green, blue = float(value[0]), float(value[1]), float(value[2])
        alpha = float(value[3]) if len(value) > 3 else 1.0
        return (red, green, blue, alpha)
    except Exception:  # noqa: BLE001 - a theme without that widget
        return fallback


def _theme_palette(context) -> Palette:
    ui = None
    try:
        preferences = getattr(context, "preferences", None)
        if preferences is None:
            import bpy

            preferences = bpy.context.preferences
        themes = getattr(preferences, "themes", None)
        if themes is not None and len(themes) > 0:
            ui = themes[0].user_interface
    except Exception:  # noqa: BLE001 - headless context without preferences
        ui = None

    bg_raw = _theme_colour(ui, "wcol_menu_back", "inner", _FALLBACK_PANEL_BG)
    bg = _with_alpha(bg_raw, max(0.92, bg_raw[3]))
    border = _theme_colour(ui, "wcol_regular", "outline", _FALLBACK_BORDER)
    if abs(_luma(border) - _luma(bg)) < 0.055:
        border = _lighten(bg, 0.24) if _luma(bg) < 0.5 else _mix(bg, (0.0, 0.0, 0.0, 1.0), 0.3)
    border = _with_alpha(border, max(0.85, border[3]))
    text = _theme_colour(ui, "wcol_regular", "text", _FALLBACK_TEXT)
    select_blue = _theme_colour(ui, "wcol_regular", "inner_sel", _FALLBACK_SELECT_BLUE)
    warning = _theme_colour(ui, "wcol_state", "warning", _FALLBACK_WARNING)
    key_text = _theme_colour(ui, "wcol_progress", "item", _FALLBACK_KEY)
    # ``wcol_progress.item`` is the theme selection blue in the default theme; keys
    # read better in amber, so only take a warm/odd theme colour, else the fallback.
    if abs(_luma(key_text) - _luma(select_blue)) < 0.08:
        key_text = _FALLBACK_KEY

    chip_bg = _with_alpha(_mix(bg, (0.0, 0.0, 0.0, 1.0), 0.55), 0.95)
    return Palette(
        bg=bg,
        border=border,
        separator=_with_alpha(text, 0.10),
        shadow=(0.0, 0.0, 0.0, 0.055),
        title=text,
        # The selection blue is the theme channel colour; one small lift keeps the
        # group label readable as text on the very dark popover background.
        group=_lighten(select_blue, 0.12),
        label=_with_alpha(_mix(text, bg, 0.32), 0.95),
        label_warning=_mix(warning, (1.0, 1.0, 1.0, 1.0), 0.25),
        chip_bg=chip_bg,
        chip_border=_with_alpha(border, 0.7),
        chip_text=key_text,
    )


# ----------------------------------------------------------------------- layout
@dataclass
class HintRow:
    """One laid-out hint: the key chip and the label after it."""

    key: str
    label: str
    chip_width: float


@dataclass
class HintBar:
    """The laid-out hint bar; pure geometry, no drawing state."""

    x: float = 0.0
    top: float = 0.0
    width: float = 0.0
    height: float = 0.0
    scale: float = 1.0
    title: str = ""
    group: str = ""
    rows: list = field(default_factory=list)
    #: Inner metrics the painter reuses.
    pad: float = 0.0
    header_height: float = 0.0
    separator_y: float = 0.0
    content_top: float = 0.0
    content_x: float = 0.0
    content_width: float = 0.0
    row_height: float = 0.0
    title_size: float = 0.0
    body_size: float = 0.0

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.top - self.height

    def row_top(self, index) -> float:
        return self.content_top - index * self.row_height


def _state_text(state, name) -> str:
    try:
        value = getattr(state, name)()
        return str(value) if value else ""
    except Exception:  # noqa: BLE001 - a state bug must not kill the hint bar
        traceback.print_exc()
        return ""


def _state_hints(state):
    """``state.hints()`` normalised to ``[(key, label), ...]``."""
    try:
        raw = state.hints() or []
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return []
    rows = []
    for item in raw:
        try:
            key, label = item
        except (TypeError, ValueError):
            continue
        key = str(key) if key is not None else ""
        label = str(label) if label is not None else ""
        if key or label:
            rows.append((key, label))
    return rows


def layout(context, state) -> HintBar:
    """Lay the hint bar out for *state*; pure given the context/state."""
    scale = _hud_scale(context)
    viewport = _window_region(context)
    region_width = float(getattr(viewport, "width", 0.0) or 0.0)
    region_height = float(getattr(viewport, "height", 0.0) or 0.0)
    if region_width <= 1.0:
        region_width = 1280.0
    if region_height <= 1.0:
        region_height = 720.0
    left_inset, top_inset = _chrome_insets(context)
    margin = HUD_MARGIN * scale
    pad = HUD_PADDING * scale
    title_size = HUD_TITLE_TEXT_SIZE * scale
    body_size = HUD_BODY_TEXT_SIZE * scale
    row_height = HUD_ROW_HEIGHT * scale
    header_height = title_size * 1.35
    chip_pad = HUD_CHIP_PAD * scale
    chip_gap = HUD_CHIP_GAP * scale

    bar = HintBar(
        scale=scale,
        pad=pad,
        header_height=header_height,
        row_height=row_height,
        title_size=title_size,
        body_size=body_size,
    )
    bar.title = _state_text(state, "title")
    bar.group = _state_text(state, "group_label")
    hints = _state_hints(state)
    if not bar.title and not bar.group and not hints:
        return bar

    # Horizontal origin: right of the tool column.  Vertical: below the chrome strips
    # and below the viewport's text info overlay.
    bar.x = left_inset + margin
    info_height = _info_block_height(context)
    bar.content_x = bar.x + pad
    bar.content_width = min(
        HUD_MAX_CONTENT_WIDTH * scale,
        max(80.0 * scale, region_width - bar.x - margin - 2.0 * pad),
    )

    # Header line: "Title · Group" with the group in the selection blue.
    group_suffix = ""
    if bar.group:
        group_suffix = "  ·  " + bar.group
    title_width = _text_width(bar.title, title_size) if bar.title else 0.0
    group_width = _text_width(group_suffix, body_size) if group_suffix else 0.0
    header_width = min(bar.content_width, title_width + group_width)

    # Rows: key chip + label.
    rows = []
    widest = header_width
    for key, label in hints:
        chip_width = _text_width(key, body_size) + 2.0 * chip_pad
        label_width = _text_width(label, body_size)
        row_width = chip_width + chip_gap + label_width
        widest = max(widest, row_width)
        rows.append(HintRow(key, label, chip_width))
    content_width = min(bar.content_width, widest)
    bar.content_width = content_width
    # Elide labels that no longer fit after the width cap.
    for row in rows:
        limit = content_width - row.chip_width - chip_gap
        if limit <= 0.0:
            continue
        if _text_width(row.label, body_size) > limit:
            row.label = _elide(row.label, body_size, limit)
    bar.rows = rows

    # Fit rows into the available vertical space (a state with a long hint list must
    # not push the bar off the screen); the last row then summarises what is hidden.
    content_height_available = (
        region_height - top_inset - info_height - margin - 2.0 * pad - header_height
        - HUD_HEADER_GAP * scale - max(1.0, scale) - HUD_SEPARATOR_GAP * scale - margin
    )
    max_rows = max(1, int(content_height_available // max(1.0, row_height)))
    if len(bar.rows) > max_rows:
        hidden = len(bar.rows) - (max_rows - 1)
        kept = bar.rows[: max(0, max_rows - 1)]
        summary_chip = _text_width("…", body_size) + 2.0 * chip_pad
        kept.append(HintRow("…", f"{hidden} more", summary_chip))
        bar.rows = kept

    bar.width = content_width + 2.0 * pad
    bar.height = (
        2.0 * pad
        + header_height
        + HUD_HEADER_GAP * scale
        + max(1.0, scale)
        + HUD_SEPARATOR_GAP * scale
        + len(bar.rows) * row_height
    )
    bar.top = region_height - top_inset - info_height - margin
    bar.separator_y = bar.top - pad - header_height - HUD_HEADER_GAP * scale
    bar.content_top = bar.separator_y - max(1.0, scale) - HUD_SEPARATOR_GAP * scale
    return bar


# ---------------------------------------------------------------------- drawing
def _rounded_points(x, top, width, height, radius, segments=5):
    """Perimeter points of a rounded rectangle in screen coordinates (top-down)."""
    radius = max(0.0, min(float(radius), width * 0.5, height * 0.5))
    if radius <= 0.5:
        return [(x, top), (x + width, top), (x + width, top - height), (x, top - height)]
    points = []

    def arc(center_x, center_y, start, end):
        for index in range(segments + 1):
            angle = start + (end - start) * index / segments
            points.append((center_x + radius * math.cos(angle), center_y + radius * math.sin(angle)))

    arc(x + radius, top - radius, math.pi, math.pi * 0.5)
    arc(x + width - radius, top - radius, math.pi * 0.5, 0.0)
    arc(x + width - radius, top - height + radius, 0.0, -math.pi * 0.5)
    arc(x + radius, top - height + radius, -math.pi * 0.5, -math.pi)
    return points


class _Painter:
    """Batched rounded-rect painter; one shader bind per frame."""

    def __init__(self):
        self._shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        self._bound = False

    def _draw(self, points, mode, color):
        if not points:
            return
        if not self._bound:
            self._shader.bind()
            self._bound = True
        self._shader.uniform_float("color", color)
        batch = batch_for_shader(self._shader, mode, {"pos": points})
        batch.draw(self._shader)

    def rect(self, x, top, width, height, color, radius=0.0):
        if width <= 0.0 or height <= 0.0:
            return
        if radius > 0.5:
            self._draw(_rounded_points(x, top, width, height, radius), "TRI_FAN", color)
        else:
            self._draw(
                [(x, top), (x + width, top), (x + width, top - height), (x, top - height)],
                "TRI_FAN",
                color,
            )


def _draw_shadow(painter, bar, palette, scale):
    radius = HUD_CORNER * scale
    for layer in range(3, 0, -1):
        grow = layer * 2.0 * scale
        painter.rect(
            bar.x - grow,
            bar.top + grow * 0.5,
            bar.width + 2.0 * grow,
            bar.height + grow * 1.2,
            palette.shadow,
            radius + grow * 0.6,
        )


def _draw_chip(painter, bar, row, index, palette):
    scale = bar.scale
    row_top = bar.row_top(index)
    chip_height = HUD_CHIP_HEIGHT * scale
    chip_top = row_top - (bar.row_height - chip_height) * 0.5
    warning = row.key == "!"
    border = palette.label_warning if warning else palette.chip_border
    text_color = palette.label_warning if warning else palette.chip_text
    painter.rect(bar.content_x, chip_top, row.chip_width, chip_height, border, HUD_CHIP_RADIUS * scale)
    inset = max(1.0, scale)
    painter.rect(
        bar.content_x + inset,
        chip_top - inset,
        max(0.0, row.chip_width - 2.0 * inset),
        max(0.0, chip_height - 2.0 * inset),
        palette.chip_bg,
        max(0.0, HUD_CHIP_RADIUS * scale - inset),
    )
    key_width = _text_width(row.key, bar.body_size)
    _text(
        bar.content_x + (row.chip_width - key_width) * 0.5,
        _baseline(row_top - bar.row_height * 0.5, bar.body_size),
        row.key,
        bar.body_size,
        text_color,
        max_width=max(4.0, row.chip_width - 2.0 * scale),
    )
    label_x = bar.content_x + row.chip_width + HUD_CHIP_GAP * scale
    _text(
        label_x,
        _baseline(row_top - bar.row_height * 0.5, bar.body_size),
        row.label,
        bar.body_size,
        palette.label_warning if warning else palette.label,
        max_width=max(4.0, bar.right - bar.pad - label_x),
    )


def _paint(context, bar: HintBar):
    scale = bar.scale
    palette = _theme_palette(context)
    painter = _Painter()
    radius = HUD_CORNER * scale

    _draw_shadow(painter, bar, palette, scale)
    painter.rect(bar.x, bar.top, bar.width, bar.height, palette.border, radius)
    inset = max(1.0, scale)
    painter.rect(
        bar.x + inset,
        bar.top - inset,
        max(0.0, bar.width - 2.0 * inset),
        max(0.0, bar.height - 2.0 * inset),
        palette.bg,
        max(0.0, radius - inset),
    )
    # Header: title in white, active group in the selection blue.
    header_center = bar.top - bar.pad - bar.header_height * 0.5
    baseline = _baseline(header_center, bar.title_size)
    title_x = bar.content_x
    if bar.title:
        _text(title_x, baseline, bar.title, bar.title_size, palette.title, max_width=bar.content_width)
        if bar.group:
            suffix = "  ·  " + bar.group
            suffix_x = title_x + _text_width(bar.title, bar.title_size)
            _text(
                suffix_x,
                baseline,
                suffix,
                bar.body_size,
                palette.group,
                max_width=max(4.0, bar.right - bar.pad - suffix_x),
            )
    elif bar.group:
        _text(title_x, baseline, bar.group, bar.body_size, palette.group, max_width=bar.content_width)

    painter.rect(
        bar.x + bar.pad * 0.5,
        bar.separator_y,
        max(0.0, bar.width - bar.pad),
        max(1.0, scale),
        palette.separator,
        0.0,
    )
    for index, row in enumerate(bar.rows):
        _draw_chip(painter, bar, row, index, palette)


def draw(context, state):
    """Paint the read-only hint bar for *state* (no-op when it has nothing to say)."""
    if state is None:
        return
    try:
        if not _show_hints(context):
            return
        bar = layout(context, state)
        if bar.width <= 0.0 or bar.height <= 0.0:
            return
        gpu.state.blend_set("ALPHA")
        try:
            _paint(context, bar)
        finally:
            gpu.state.blend_set("NONE")
            try:
                gpu.state.line_width_set(1.0)
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001 - a hint-bar bug must never take the viewport down
        traceback.print_exc()


def reset():
    """Kept for symmetry with ``interface.reset()``; the hint bar keeps no state."""
