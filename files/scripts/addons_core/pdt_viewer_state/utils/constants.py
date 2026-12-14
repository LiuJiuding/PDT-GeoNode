# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Fixed identifiers, numbers and vocabularies for PDT Viewer State."""

ADDON_LABEL = "PDT Viewer State"
ADDON_MODULE = "pdt_viewer_state"

# ----------------------------------------------------------------- operators
SESSION_OP_IDNAME = "pdt.viewer_state_session"
TOGGLE_STATE_OP_IDNAME = "pdt.viewer_state_toggle_state"
RESET_STATE_OP_IDNAME = "pdt.viewer_state_reset_state"

# ----------------------------------------------------------------- gizmos
GIZMO_GROUP_IDNAME = "PDT_GZG_viewer_state"
HANDLE_GIZMO_IDNAME = "PDT_GT_viewer_state_handle"

# ----------------------------------------------------------------- keymap
KEYMAP_NAME = "Node Editor"
KEYMAP_SPACE_TYPE = "NODE_EDITOR"
KEYMAP_ITEM = {"type": "NONE", "value": "PRESS"}
REMINDER = "Assign one shortcut yourself: Preferences > Keymap > PDT Viewer State"

# ----------------------------------------------------------------- nodes
#: The built-in state authored against this node.  A state picks its node type
#: through ``ViewerState.node_type``; this constant is only what the first state
#: and the tests use.
TRANSFORM_NODE = "GeometryNodeTransform"

#: The Transform Geometry node's three component groups and their sockets.
TRANSFORM_GROUPS = ("translate", "rotate", "scale")
SOCKET_FOR_GROUP = {
    "translate": "Translation",
    "rotate": "Rotation",
    "scale": "Scale",
}

# ----------------------------------------------------------------- axes
AXES = ("X", "Y", "Z")
AXIS_INDEX = {"X": 0, "Y": 1, "Z": 2}
AXIS_VEC = {
    "X": (1.0, 0.0, 0.0),
    "Y": (0.0, 1.0, 0.0),
    "Z": (0.0, 0.0, 1.0),
}
#: Plane handles: id -> (first axis, second axis, plane normal).  Node-space, same
#: order as Blender's own translate gizmo.
PLANES = {
    "XY": ("X", "Y", "Z"),
    "YZ": ("Y", "Z", "X"),
    "ZX": ("Z", "X", "Y"),
}
PLANE_IDS = ("XY", "YZ", "ZX")
VIEW_AXIS = "VIEW"

#: The Transform state's handle-orientation modes, cycled with ``M``.
#: NODE   = object world rotation x node Rotation (the node's own frame)
#: OBJECT = object world rotation only (aligned with the object)
#: WORLD  = global axes (never follows the object or the node)
ORIENT_NODE = "NODE"
ORIENT_OBJECT = "OBJECT"
ORIENT_WORLD = "WORLD"
ORIENTATION_MODES = (ORIENT_NODE, ORIENT_OBJECT, ORIENT_WORLD)
ORIENTATION_LABELS = {
    ORIENT_NODE: "Node",
    ORIENT_OBJECT: "Object",
    ORIENT_WORLD: "World",
}

# ----------------------------------------------------------------- handle kinds
#: One arrow along a local axis.
HANDLE_TRANSLATE = "TRANSLATE"
#: A flat square between two axes, moves in that plane.
HANDLE_PLANE = "PLANE"
#: The centre circle, moves in the view plane.
HANDLE_VIEW = "VIEW"
#: A ring around a local axis, rotates around it.
HANDLE_ROTATE = "ROTATE"
#: A line with a box at the end, scales along that axis.
HANDLE_SCALE = "SCALE"
#: A box at the centre, scales every axis together.
HANDLE_UNIFORM = "UNIFORM"

HANDLE_KINDS = (
    HANDLE_TRANSLATE,
    HANDLE_PLANE,
    HANDLE_VIEW,
    HANDLE_ROTATE,
    HANDLE_SCALE,
    HANDLE_UNIFORM,
)

# ----------------------------------------------------------------- HUD metrics
#: The hint bar is read-only; these are the only geometric constants it needs.
HUD_MARGIN = 14.0
HUD_PADDING = 8.0
HUD_CORNER = 4.0
HUD_TEXT_SIZE = 11.0
HUD_SMALL_TEXT_SIZE = 10.0

# ----------------------------------------------------------------- drag tuning
#: Screen space a one-unit drag needs when the axis points at the camera.
MIN_AXIS_PIXELS = 12.0
#: Default snapping steps; a state may expose them through preferences.
DEFAULT_SNAP_TRANSLATE = 0.1
DEFAULT_SNAP_ROTATE = 5.0
DEFAULT_SNAP_SCALE = 0.1
