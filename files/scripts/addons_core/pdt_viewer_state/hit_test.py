# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Which node is under the cursor.

Adapted from ``pdt_mmb_info/hit_test.py`` (Blender Foundation, GPL-2.0-or-later).
The two details that matter:

* ``View2D.region_to_view()`` answers in *view* space, so the point must be
  divided by ``UI_SCALE_FAC`` before it can be compared with node coordinates.
* ``node.location_absolute`` is the raw node-space location; ``node.dimensions``
  is the drawn size in view space.  Collapsed nodes are centred on their location.
"""

from __future__ import annotations

import math

import bpy


def _c_round(value):
    """roundf(): half away from zero, unlike Python's banker's rounding."""
    return math.floor(value + 0.5) if value >= 0.0 else math.ceil(value - 0.5)


def _ui_scale():
    """UI_SCALE_FAC: node space -> view space."""
    try:
        system = bpy.context.preferences.system
    except Exception:  # noqa: BLE001 - headless probe without a context
        return 1.0
    scale = float(getattr(system, "ui_scale", 0.0) or 0.0)
    if scale > 0.0:
        return scale
    dpi = float(getattr(system, "dpi", 0.0) or 0.0)
    return (dpi / 72.0) if dpi > 0.0 else 1.0


def _node_dy():
    """NODE_DY: the node header height in node space."""
    try:
        system = bpy.context.preferences.system
    except Exception:  # noqa: BLE001
        return 20.0
    pixelsize = getattr(system, "pixel_size", None)
    pixelsize = int(pixelsize) if pixelsize else 1
    return float(int(_c_round(18.0 * _ui_scale())) + 2 * pixelsize)


def _node_box(location, dimensions, *, collapsed=False, ui_scale=None, node_dy=None):
    """Drawn node rectangle in node space: (left, top, width, height)."""
    scale = _ui_scale() if ui_scale is None else float(ui_scale)
    if scale <= 0.0:
        scale = 1.0
    left = _c_round(location[0] * scale) / scale
    top = _c_round(location[1] * scale) / scale
    width = float(dimensions[0]) / scale
    height = float(dimensions[1]) / scale
    if collapsed:
        dy = _node_dy() if node_dy is None else float(node_dy)
        top = float(location[1]) + (float(dimensions[1]) * 0.5 - dy * 0.5) / scale
    return float(left), float(top), width, height


def _node_extent(node):
    location = getattr(node, "location_absolute", None)
    if location is None:
        location = node.location
        parent = node.parent
        while parent is not None:
            location = location + parent.location
            parent = parent.parent
    return _node_box(location, node.dimensions, collapsed=bool(getattr(node, "hide", False)))


def _is_drawn(node):
    dimensions = node.dimensions
    return dimensions[0] > 0.0 and dimensions[1] > 0.0


def _is_frame(node):
    return getattr(node, "bl_idname", "") == "NodeFrame"


def _draw_order(node, index):
    """A stand-in for the editor's ui_order: selected/front nodes win."""
    depth = 0
    selected = bool(getattr(node, "select", False))
    parent = getattr(node, "parent", None)
    while parent is not None:
        depth += 1
        selected = selected or bool(getattr(parent, "select", False))
        parent = getattr(parent, "parent", None)
    return (1 if selected else 0, depth, index)


def _nearest_node(tree, world_x, world_y):
    best = None
    best_distance = None
    for node in tree.nodes:
        if _is_frame(node) or not _is_drawn(node):
            continue
        left, top, width, height = _node_extent(node)
        distance = (left + width * 0.5 - world_x) ** 2 + (top - height * 0.5 - world_y) ** 2
        if best_distance is None or distance < best_distance:
            best, best_distance = node, distance
    return best


def _node_at(tree, world_x, world_y):
    """Topmost drawn node containing a node-space point, or None."""
    entries = [
        (_draw_order(node, index), node)
        for index, node in enumerate(tree.nodes)
        if not _is_frame(node)
    ]
    entries.sort(key=lambda entry: entry[0])
    for _order, node in reversed(entries):
        if not _is_drawn(node):
            continue
        left, top, width, height = _node_extent(node)
        if left <= world_x <= left + width and top - height <= world_y <= top:
            return node
    return None


def _cursor_node_space(context, space, event):
    """Trigger pointer in node space, or None when it cannot be determined."""
    region = getattr(context, "region", None)
    view2d = getattr(region, "view2d", None)
    if region is None or view2d is None:
        return None
    scale = _ui_scale() or 1.0

    if event is not None and hasattr(event, "mouse_region_x"):
        local_x, local_y = event.mouse_region_x, event.mouse_region_y
    elif event is not None and hasattr(event, "mouse_x"):
        window_x, window_y = event.mouse_x, event.mouse_y
        inside = (
            window_x is not None
            and window_y is not None
            and region.x <= window_x <= region.x + region.width
            and region.y <= window_y <= region.y + region.height
        )
        if inside:
            local_x, local_y = window_x - region.x, window_y - region.y
        else:
            cursor_location = getattr(space, "cursor_location", None)
            if cursor_location is not None and (cursor_location[0] or cursor_location[1]):
                return float(cursor_location[0]), float(cursor_location[1])
            local_x, local_y = region.width * 0.5, region.height * 0.5
    else:
        cursor_location = getattr(space, "cursor_location", None)
        if cursor_location is not None and (cursor_location[0] or cursor_location[1]):
            return float(cursor_location[0]), float(cursor_location[1])
        local_x, local_y = region.width * 0.5, region.height * 0.5

    world_x, world_y = view2d.region_to_view(local_x, local_y)
    return world_x / scale, world_y / scale


def node_under_cursor(context, event):
    """The node the trigger points at, or None."""
    space = getattr(context, "space_data", None)
    if space is None or getattr(space, "type", "") != "NODE_EDITOR":
        return None
    tree = getattr(space, "edit_tree", None) or getattr(space, "node_tree", None)
    if tree is None:
        return None

    if event is None:
        selected = [node for node in tree.nodes if node.select]
        return selected[0] if len(selected) == 1 else None

    point = _cursor_node_space(context, space, event)
    if point is None:
        return None
    node = _node_at(tree, point[0], point[1])
    if node is None and not hasattr(event, "mouse_region_x"):
        return _nearest_node(tree, point[0], point[1])
    return node
