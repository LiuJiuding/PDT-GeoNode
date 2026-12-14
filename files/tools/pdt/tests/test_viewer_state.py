"""Headless tests for the PDT Viewer State add-on v2 (template library half).

    blender.exe -b --factory-startup --python-exit-code 1 \
        --python tools\\pdt\\tests\\test_viewer_state.py

v2 replaced the editable viewport panel with a **read-only hint bar + control
groups + guide geometry**.  Everything that does not need a window is checked here:
the registry, the declarative `ControlGroup` model (exclusive families vs
independent toggles, enabled gating, hints), the node-rotation handle orientation,
socket writes from rotated axes, the drag guide collection, the `Guide` API, the
keymap discipline, the session lifetime and the preferences defaults.

The user-facing guarantees are numbered ``VS-1``…``VS-12`` in
``docs/manual/operators/viewer_state.md``; every check label below starts with the
guarantee it pins, so the manual and this file can be read side by side.  The real
window half (hint-bar drawing, G/R/S key injection, gizmo drag, ``Esc``) is
``tools/pdt/tests/gui_viewer_state.py``.
"""

from __future__ import annotations

import importlib.util
import inspect
import math
import sys
import types

import addon_utils
import bpy

# The installed copies, exactly like the other add-on tests: exercise what the build
# ships, not the source tree.
sys.path.insert(0, bpy.utils.resource_path("SYSTEM") + "/scripts/addons_core")
sys.path.insert(0, bpy.utils.resource_path("SYSTEM") + "/scripts/modules")

import pdt_viewer_state as vs  # noqa: E402
from pdt_viewer_state import framework as vs_framework  # noqa: E402
from pdt_viewer_state import keymap as vs_keymap  # noqa: E402
from pdt_viewer_state import preferences as vs_preferences  # noqa: E402
from pdt_viewer_state import session as vs_session  # noqa: E402
from pdt_viewer_state.framework import guide as vs_guide  # noqa: E402
from pdt_viewer_state.framework import handles as vs_handles  # noqa: E402
from pdt_viewer_state.framework import hud as vs_hud  # noqa: E402
from pdt_viewer_state.framework import interaction as vs_interaction  # noqa: E402
from pdt_viewer_state.framework import registry as vs_registry  # noqa: E402
from pdt_viewer_state.framework.guide import Guide  # noqa: E402
from pdt_viewer_state.framework.handles import (  # noqa: E402
    ControlGroup,
    Handle,
    rotate_handles,
    scale_handles,
    translate_handles,
)
from pdt_viewer_state.framework.state import Target, ViewerState  # noqa: E402
from pdt_viewer_state.operators.session import PDT_OT_viewer_state_session  # noqa: E402
from pdt_viewer_state.states.transform import TransformGeometryState  # noqa: E402
from pdt_viewer_state.templates.viewer_state import TemplateViewerState  # noqa: E402
from pdt_viewer_state.utils import constants as C  # noqa: E402

CHECKS = 0
FAILURES: list[str] = []
EPS = 1.0e-4


# --------------------------------------------------------------------------- harness
def check(label, actual, expected):
    global CHECKS
    CHECKS += 1
    if actual == expected:
        print(f"OK   {label}: {actual}", flush=True)
    else:
        print(f"FAIL {label}: got {actual!r}, expected {expected!r}", flush=True)
        FAILURES.append(label)


def check_true(label, condition, detail=""):
    check(label, bool(condition), True)
    if not condition and detail:
        print(f"     ({detail})", flush=True)


def check_close(label, actual, expected, eps=EPS):
    global CHECKS
    CHECKS += 1
    try:
        ok = abs(float(actual) - float(expected)) <= eps
    except (TypeError, ValueError):
        ok = False
    print(
        f"{'OK  ' if ok else 'FAIL'} {label}: {actual!r}"
        + ("" if ok else f" (expected {expected!r})"),
        flush=True,
    )
    if not ok:
        FAILURES.append(label)


def fake_event(kind, value="PRESS", *, ctrl=False, shift=False, alt=False):
    return types.SimpleNamespace(
        type=kind,
        value=value,
        mouse_region_x=0.0,
        mouse_region_y=0.0,
        mouse_x=0.0,
        mouse_y=0.0,
        ctrl=ctrl,
        shift=shift,
        alt=alt,
    )


class _FakeNode:
    """Just enough of a node for ``state_for_node``."""

    def __init__(self, bl_idname):
        self.bl_idname = bl_idname
        self.name = bl_idname


# --------------------------------------------------------------------- the scene
def build_scene(name="ViewerStateTest"):
    """A cube driven by a ``GeometryNodeTransform`` node, like the QA harness."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for tree in list(bpy.data.node_groups):
        bpy.data.node_groups.remove(tree)

    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    tree.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    node = tree.nodes.new("GeometryNodeTransform")
    node.location = (0.0, 0.0)
    node.name = "Transform Geometry"
    output = tree.nodes.new("NodeGroupOutput")
    output.location = (300.0, 0.0)
    group_input = tree.nodes.new("NodeGroupInput")
    group_input.location = (-300.0, 0.0)
    tree.links.new(group_input.outputs[0], node.inputs["Geometry"])
    tree.links.new(node.outputs[0], output.inputs[0])

    mesh = bpy.data.meshes.new(name + "Mesh")
    import bmesh

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name + "Object", mesh)
    bpy.context.scene.collection.objects.link(obj)
    modifier = obj.modifiers.new(name, "NODES")
    modifier.node_group = tree
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    node.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
    bpy.context.view_layer.update()
    return obj, tree, node


def transform_state(obj, tree, node, prepare=True):
    """The built-in state, with the session's group preparation applied."""
    state = TransformGeometryState(Target(obj.name, tree.name, node.name))
    if prepare:
        state._prepare_groups()
    return state


def guide_of(state):
    guide = Guide()
    state.draw_guide(guide)
    return guide


def handles_after_key(state, key):
    """Press *key* through the state's key handling and return the new handle ids."""
    state.key(fake_event(key))
    return [handle.id for handle in state.handles()]


def fake_context(region_width=1280.0, region_height=720.0):
    """The minimum read-only-hint-bar code reads: a 3D viewport WINDOW region."""
    region = types.SimpleNamespace(type="WINDOW", x=0.0, y=0.0,
                                   width=region_width, height=region_height)
    area = types.SimpleNamespace(type="VIEW_3D", x=0.0, y=0.0,
                                 width=region_width, height=region_height,
                                 regions=[region])
    return types.SimpleNamespace(region=region, area=area, window=None,
                                 space_data=None, region_data=None,
                                 preferences=bpy.context.preferences)


# ------------------------------------------------------------------- VS-1 keymap
def test_keymap():
    items = list(vs_keymap._addon_keymap_items)
    check("VS-1 the add-on registered exactly one keymap item", len(items), 1)
    if not items:
        return
    item = items[0][1]
    check("VS-1 that item is the session operator", item.idname, C.SESSION_OP_IDNAME)
    check("VS-1 it is unbound (type NONE)", item.type, "NONE")
    check("VS-1 and triggers on PRESS", item.value, "PRESS")
    check("VS-1 binding_is_active() is False for an unbound item",
          vs_keymap.binding_is_active(bpy.context), False)
    check("VS-1 the item lives in the Node Editor keymap",
          (C.KEYMAP_NAME, C.KEYMAP_SPACE_TYPE), ("Node Editor", "NODE_EDITOR"))

    # Re-registering must not stack a second item or a second bookkeeping entry.
    check("VS-1 re-registering reports no new item", vs_keymap.register(), 0)
    check("VS-1 ... and the bookkeeping stays at one", len(vs_keymap._addon_keymap_items), 1)
    keymap = vs_keymap._addon_keymap()
    live = [entry for entry in keymap.keymap_items if entry.idname == C.SESSION_OP_IDNAME]
    check("VS-1 ... and the keymap holds exactly one", len(live), 1)

    # The add-on only ever touches its own `keyconfigs.addon` table.
    source = inspect.getsource(vs_keymap)
    check_true("VS-1 the keymap module never writes the user keyconfig",
               "keyconfigs.user" not in source, "found 'keyconfigs.user' in keymap.py")
    check_true("VS-1 ... nor the default keyconfig",
               "keyconfigs.default" not in source, "found 'keyconfigs.default' in keymap.py")
    check_true("VS-1 the operator is not INTERNAL (searchable in Keymap)",
               "INTERNAL" not in PDT_OT_viewer_state_session.bl_options)

    vs_keymap.unregister()
    check("VS-1 unregister() removes the item", len(vs_keymap._addon_keymap_items), 0)
    check("VS-1 register() puts it back", vs_keymap.register(), 1)
    restored = vs_keymap._addon_keymap_items[0][1]
    check("VS-1 ... still unbound", restored.type, "NONE")


# ----------------------------------------------------------------- VS-2 registry
def test_registry():
    check("VS-2 the built-in transform state is registered",
          vs_registry.state_by_id(TransformGeometryState.bl_idname), TransformGeometryState)
    check("VS-2 states() lists it", TransformGeometryState in vs_registry.states(), True)
    check("VS-2 the built-in state is the one serving GeometryNodeTransform",
          vs_registry.state_for_node(_FakeNode(C.TRANSFORM_NODE)), TransformGeometryState)
    check("VS-2 an unrelated node has no state",
          vs_registry.state_for_node(_FakeNode("GeometryNodeSetPosition")), None)
    check("VS-2 the node type constant is the documented one",
          C.TRANSFORM_NODE, "GeometryNodeTransform")
    check("VS-2 register_state(transform) again is an idempotent no-op",
          vs_registry.register_state(TransformGeometryState), TransformGeometryState)

    class TempState(ViewerState):
        bl_idname = "test_temp_state"
        node_type = ("GeometryNodeTestA", "GeometryNodeTestB")

    check("VS-2 a new state registers", vs_registry.register_state(TempState), TempState)
    check("VS-2 it serves both declared node types",
          (vs_registry.state_for_node(_FakeNode("GeometryNodeTestA")),
           vs_registry.state_for_node(_FakeNode("GeometryNodeTestB"))),
          (TempState, TempState))
    check("VS-2 unregistering removes both mappings",
          (vs_registry.unregister_state(TempState),
           vs_registry.state_for_node(_FakeNode("GeometryNodeTestA"))),
          (True, None))
    check("VS-2 unregistering an unknown class is safe",
          vs_registry.unregister_state(TempState), False)

    before = len(vs_registry.states())

    class DuplicateId(ViewerState):
        bl_idname = TransformGeometryState.bl_idname
        node_type = "GeometryNodeNoSuchNode"

    class DuplicateNode(ViewerState):
        bl_idname = "test_duplicate_node"
        node_type = C.TRANSFORM_NODE

    class NotAState:
        bl_idname = "test_not_a_state"
        node_type = "GeometryNodeNoSuchNode"

    for label, cls in (
        ("a duplicate bl_idname", DuplicateId),
        ("a node type already served", DuplicateNode),
        ("a class that is not a ViewerState", NotAState),
    ):
        try:
            vs_registry.register_state(cls)
            check(f"VS-2 {label} is rejected", "no exception", "RegistryError")
        except vs_registry.RegistryError:
            check(f"VS-2 {label} is rejected", True, True)
    check("VS-2 rejected registrations leave the registry unchanged",
          len(vs_registry.states()), before)
    check("VS-2 ... and don't steal the node type",
          vs_registry.state_for_node(_FakeNode(C.TRANSFORM_NODE)), TransformGeometryState)


# ------------------------------------------------------- VS-4 the control groups
def test_control_group_model():
    group = ControlGroup("g", "G")
    check("VS-4 ControlGroup defaults: no handles", group.handles, ())
    check("VS-4 ... no shortcut", group.shortcut, None)
    check("VS-4 ... no family (an independent toggle)", group.family, None)
    check("VS-4 ... initially invisible", group.visible, False)
    check("VS-4 ... no guide by default", group.guide, False)
    check("VS-4 ... enabled by default", group.enabled, True)
    check("VS-4 len(ControlGroup) is its handle count", len(group), 0)

    many = ControlGroup("h", "H", [Handle("TRANSLATE", "X"), Handle("SCALE", "Y")])
    check("VS-4 handles are frozen into a tuple", (type(many.handles).__name__, len(many)), ("tuple", 2))
    check("VS-4 len() follows the handles", len(many), 2)
    try:
        many.enabled = False
        check("VS-4 ControlGroup is immutable", "assignment allowed", "FrozenInstanceError")
    except Exception as exc:  # noqa: BLE001 - dataclass raises FrozenInstanceError
        check("VS-4 ControlGroup is immutable", type(exc).__name__, "FrozenInstanceError")

    # Handle itself is unchanged from v1: stable id, axis-alignment flag.
    check("VS-4 Handle.id without a label", Handle("TRANSLATE", "X").id, "TRANSLATE:X")
    check("VS-4 Handle.id with a label", Handle("SCALE", "X", "Radius").id, "SCALE:X:Radius")
    check("VS-4 axis handles advertise themselves",
          (Handle("TRANSLATE", "X").is_axis_aligned, Handle("VIEW", "VIEW").is_axis_aligned),
          (True, False))

    # The three constructors still build the per-mode handle sets.
    check("VS-4 translate_handles() defaults to seven", len(translate_handles()), 7)
    check("VS-4 translate_handles() is configurable",
          (len(translate_handles(planes=False, view=False)),
           len(translate_handles(planes=True, view=False))), (3, 6))
    check("VS-4 rotate_handles()", (len(rotate_handles()), len(rotate_handles(view=False))), (4, 3))
    check("VS-4 scale_handles()", (len(scale_handles()), len(scale_handles(uniform=False))), (4, 3))


def test_transform_groups(obj, tree, node):
    state = transform_state(obj, tree, node)
    groups = state.control_groups()
    check("VS-4 the Transform state declares three groups", [group.id for group in groups],
          ["translate", "rotate", "scale"])
    check("VS-4 their labels are the UI vocabulary",
          [group.label for group in groups], ["Move", "Rotate", "Scale"])
    check("VS-4 G/R/S are the group shortcuts", [group.shortcut for group in groups],
          ["G", "R", "S"])
    check("VS-4 they share the exclusive family 'transform'",
          {group.family for group in groups}, {"transform"})
    check("VS-4 all three advertise guide geometry",
          [group.guide for group in groups], [True, True, True])
    check("VS-4 Move starts visible (the first family member with visible=True)",
          (groups[0].visible, groups[1].visible, groups[2].visible), (True, False, False))

    # A session prepares visibility before enter(); doing it by hand is the same call.
    check("VS-4 preparation shows only Move", state.visible_group_ids(), ["translate"])
    check("VS-4 and makes it the active group", state.active_group(), groups[0])
    check("VS-4 the hint header prints the active group label", state.group_label(), "Move")

    def handles():
        return [handle.id for handle in state.handles()]

    check("VS-4 Move shows the seven translate handles", len(handles()), 7)
    check("VS-4 ... exactly the Move set",
          handles(), ["TRANSLATE:X", "TRANSLATE:Y", "TRANSLATE:Z",
                      "PLANE:XY", "PLANE:YZ", "PLANE:ZX", "VIEW:VIEW"])

    # G/R/S switch the exclusive family: exactly one visible group at a time.
    for key, expected in (("R", "rotate"), ("S", "scale"), ("G", "translate")):
        consumed = state.key(fake_event(key))
        check(f"VS-4 {key} is consumed by the session state", consumed, True)
        check(f"VS-4 {key} shows exactly one group", state.visible_group_ids(), [expected])
    check("VS-4 R shows the four rotate handles", len(handles_after_key(state, "R")), 4)
    check("VS-4 S shows the four scale handles", len(handles_after_key(state, "S")), 4)

    # Modifier chords are not group shortcuts (they belong to Blender).
    check("VS-4 Ctrl+R is not consumed", state.key(fake_event("R", ctrl=True)), False)
    check("VS-4 key releases are not consumed", state.key(fake_event("R", "RELEASE")), False)
    check("VS-4 an unknown key is not consumed", state.key(fake_event("X")), False)

    # Pressing the active exclusive group again keeps it active (never an empty state).
    state.key(fake_event("R"))
    state.key(fake_event("R"))
    check("VS-4 re-pressing the active exclusive group keeps it", state.visible_group_ids(), ["rotate"])

    # set_group / toggle_group / activate_group are the library-level API.  An
    # exclusive family always keeps exactly one member visible: hiding its last
    # visible member falls back to the family's first member (a state with no
    # handles at all reads as a bug - the same rule as toggle_group).
    check("VS-4 set_group(shown) on an exclusive group switches to it",
          (state.set_group("scale", True), state.visible_group_ids()), (True, ["scale"]))
    check("VS-4 hiding the only visible exclusive member falls back to the family default",
          (state.set_group("scale", False), state.visible_group_ids()), (True, ["translate"]))
    check("VS-4 activate_group on an exclusive group switches to it",
          (state.activate_group("scale"), state.visible_group_ids()), (True, ["scale"]))
    check("VS-4 is_group_visible agrees", (state.is_group_visible("scale"),
                                           state.is_group_visible("translate")), (True, False))
    check("VS-4 show/hide/activate reject an unknown id",
          (state.set_group("nope"), state.toggle_group("nope"), state.activate_group("nope")),
          (False, False, False))
    check("VS-4 group() returns None for an unknown id", state.group("nope"), None)

    # A state that declares nothing has no handles at all.
    empty = ViewerState(Target("no", "no", "no"))
    check("VS-4 a base ViewerState draws no handles", empty.handles(), [])
    check("VS-4 ... and has no control groups", empty.control_groups(), [])


def test_template_groups(obj, tree, node):
    """The copy-me template: two exclusive groups + one independent toggle."""
    state = TemplateViewerState(Target(obj.name, tree.name, node.name))
    state._prepare_groups()
    groups = state.control_groups()
    check("VS-4 the template declares three groups", [group.id for group in groups],
          ["axis", "shape", "ring"])
    check("VS-4 two of them are one exclusive family",
          [(group.family, group.shortcut) for group in groups],
          [("template", "A"), ("template", "S"), (None, "O")])
    check("VS-4 the independent group starts visible", groups[2].visible, True)
    check("VS-4 initial visibility = family default + independent", state.visible_group_ids(),
          ["axis", "ring"])
    check("VS-4 handles are the visible groups concatenated",
          [handle.id for handle in state.handles()], ["TRANSLATE:X"])
    check("VS-4 hints list every shortcut in declaration order", state.hints(),
          [("A", "Axis"), ("S", "Shape"), ("O", "Guide Ring"),
           ("Ctrl", "Snap"), ("Shift", "Fine"), ("Esc", "Close")])

    # Exclusive switch keeps the independent group visible.
    state.key(fake_event("S"))
    check("VS-4 S switches the exclusive axis/shape pair", state.visible_group_ids(),
          ["shape", "ring"])
    check("VS-4 ... and the handles follow", [handle.id for handle in state.handles()],
          ["SCALE:X"])

    # The independent group toggles on its own.
    state.key(fake_event("O"))
    check("VS-4 O hides the independent guide ring", state.visible_group_ids(), ["shape"])
    check("VS-4 ... which also turns its guide parts off", state.guide_visible("ring"), False)
    check("VS-4 ... and hiding it removes nothing else", [handle.id for handle in state.handles()],
          ["SCALE:X"])
    state.key(fake_event("O"))
    check("VS-4 O shows it again", state.visible_group_ids(), ["shape", "ring"])
    check("VS-4 ... and its guide is visible again", state.guide_visible("ring"), True)

    # activate_group on a non-family group toggles (Houdini-style key).
    check("VS-4 activate_group toggles a non-family group",
          (state.activate_group("ring"), state.is_group_visible("ring")), (True, False))
    # ... and set_group can hide/show an independent group explicitly.
    check("VS-4 set_group can hide an independent group",
          (state.set_group("ring", True), state.visible_group_ids()), (True, ["shape", "ring"]))
    check("VS-4 ... and hide it again without touching the family",
          (state.set_group("ring", False), state.visible_group_ids()), (True, ["shape"]))


# ---------------------------------------------------------- VS-8 socket writes
def test_sockets(obj, tree, node):
    node.inputs["Mode"].default_value = "Components"
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    node.inputs["Scale"].default_value = (1.1, 0.9, 1.0)
    state = transform_state(obj, tree, node)

    components = state.read_components()
    check_true("VS-8 read_components() reads the node's three sockets", components is not None)
    if components is None:
        return
    translation, rotation, scale = components
    check_close("VS-8 Translation.x", translation.x, 1.0)
    check_close("VS-8 Translation.y", translation.y, 0.4)
    check_close("VS-8 Scale.x", scale.x, 1.1)
    check("VS-8 sockets_ok() on a Components node", state.sockets_ok(), True)
    check("VS-8 group_enabled() per socket",
          [state.group_enabled(group) for group in C.TRANSFORM_GROUPS], [True, True, True])

    # Move: one axis drag adds the payload along the (orientation) axis.
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    state.key(fake_event("G"))
    handle = Handle(C.HANDLE_TRANSLATE, "X")
    state.drag_begin(handle)
    state.drag_update(handle, 0.5, set())
    check_close("VS-8 a Move-X drag adds the payload to Translation.x",
                node.inputs["Translation"].default_value[0], 1.5)
    check_close("VS-8 ... and leaves Translation.y alone",
                node.inputs["Translation"].default_value[1], 0.4)
    state.drag_end(handle)

    # Rotate: payload is radians; the drag composes a rotation about the axis the
    # ring is *shown* on (so it must not be a plain Euler-channel addition).
    node.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(25.0))
    state.key(fake_event("R"))
    handle = Handle(C.HANDLE_ROTATE, "Z")
    state.drag_begin(handle)
    state.drag_update(handle, math.radians(10.0), set())
    check_close("VS-8 a Rotate-Z drag adds radians to Rotation.z",
                node.inputs["Rotation"].default_value[2], math.radians(35.0), eps=1.0e-3)
    state.drag_end(handle)

    # VS-8 rotation must follow the current orientation: after an X rotation the
    # Y ring is displayed on the rotated Y direction, so a Y drag composes
    # Rot(displayed_Y, angle) * R instead of writing Euler.y.
    from mathutils import Euler as _Euler
    from mathutils import Quaternion as _Quaternion
    from mathutils import Vector as _Vector

    node.inputs["Rotation"].default_value = (math.radians(60.0), 0.0, 0.0)
    state.key(fake_event("R"))
    handle = Handle(C.HANDLE_ROTATE, "Y")
    state.drag_begin(handle)
    state.drag_update(handle, math.radians(90.0), set())
    composed = _Euler(node.inputs["Rotation"].default_value)
    initial = _Euler((math.radians(60.0), 0.0, 0.0)).to_quaternion()
    displayed_axis = initial @ _Vector((0.0, 1.0, 0.0))
    expected = _Quaternion(displayed_axis, math.radians(90.0)) @ initial
    delta = max(abs(a - b) for a, b in zip(composed.to_quaternion(), expected))
    check_true("VS-8 a Y-ring drag after an X rotation composes about the displayed Y axis",
               delta < 1.0e-4, f"max|dq|={delta:.3g}")
    check("VS-8 ... so Euler.y is not the naïve 90 degrees",
          round(math.degrees(composed.y), 3), 30.0)
    check("VS-8 ... and X/Z move with it",
          (round(math.degrees(composed.x), 3), round(math.degrees(composed.z), 3)),
          (90.0, 90.0))
    state.drag_end(handle)
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)

    # Scale: payload is a ratio (new = initial * (1 + payload)).
    node.inputs["Scale"].default_value = (1.1, 0.9, 1.0)
    state.key(fake_event("S"))
    handle = Handle(C.HANDLE_SCALE, "X")
    state.drag_begin(handle)
    state.drag_update(handle, 0.5, set())
    check_close("VS-8 a Scale-X drag multiplies Scale.x by (1 + payload)",
                node.inputs["Scale"].default_value[0], 1.65)
    state.drag_end(handle)

    node.inputs["Scale"].default_value = (1.1, 0.9, 1.0)
    handle = Handle(C.HANDLE_UNIFORM, "XYZ")
    state.drag_begin(handle)
    state.drag_update(handle, 1.0, set())
    check("VS-8 the uniform box scales all three axes",
          tuple(round(value, 5) for value in node.inputs["Scale"].default_value),
          (2.2, 1.8, 2.0))
    state.drag_end(handle)

    # A cancelled drag restores the whole socket, not just one channel.
    # (Reset the node rotation first: the handles follow it, so a rotated node would
    # split the Y payload across X/Y - that behaviour has its own test above.)
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    state.key(fake_event("G"))
    handle = Handle(C.HANDLE_TRANSLATE, "Y")
    state.drag_begin(handle)
    state.drag_update(handle, 2.0, set())
    check_close("VS-8 the drag moved the socket", node.inputs["Translation"].default_value[1], 2.4)
    state.drag_end(handle, cancel=True)
    check("VS-8 drag_end(cancel=True) restores the start values",
          tuple(round(value, 5) for value in node.inputs["Translation"].default_value),
          (1.0, 0.4, 0.0))


# ------------------------------------------------- VS-6 orientation follows node
def test_orientation(obj, tree, node):
    from mathutils import Euler, Quaternion, Vector

    node.inputs["Mode"].default_value = "Components"
    obj.rotation_euler = (0.0, 0.0, math.radians(90.0))
    node.inputs["Rotation"].default_value = (math.radians(90.0), 0.0, 0.0)
    bpy.context.view_layer.update()
    state = transform_state(obj, tree, node)

    expected = obj.matrix_world.to_quaternion() @ Quaternion(
        Vector((1.0, 0.0, 0.0)), math.radians(90.0))
    actual = state.orientation()
    check("VS-6 orientation() = object world rotation x node Rotation (default)",
          all(abs(a - b) < 1.0e-4 for a, b in zip(actual, expected)), True)
    check("VS-6 the state's default orientation is Node",
          (state.default_orientation, state.orientation_mode()), ("NODE", "NODE"))
    check("VS-6 follows_node_rotation() agrees", state.follows_node_rotation(), True)

    class ObjectDefaultState(TransformGeometryState):
        default_orientation = "OBJECT"

    object_default = ObjectDefaultState(Target(obj.name, tree.name, node.name))
    check("VS-6 a state can choose its own default orientation",
          object_default.orientation_mode(), "OBJECT")
    object_only = obj.matrix_world.to_quaternion()
    check("VS-6 ... and the handles use it",
          all(abs(a - b) < 1.0e-4 for a, b in zip(object_default.orientation(), object_only)),
          True)

    # M is the session-level orientation cycle; the state default is untouched and
    # the rest of the session (rotation composition) must follow the new frame.
    state = transform_state(obj, tree, node)
    node.inputs["Rotation"].default_value = (math.radians(60.0), 0.0, 0.0)
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)

    # 1) NODE -> OBJECT
    check("VS-6 M is consumed by the state", state.key(fake_event("M")), True)
    check("VS-6 ... and cycles to Object orientation", state.orientation_mode(), "OBJECT")
    check("VS-6 ... the hint names the mode", state.extra_hints()[0], ("M", "Orient: Object"))
    check("VS-6 ... the state default is untouched", state.default_orientation, "NODE")
    check("VS-6 ... orientation() becomes object-only",
          all(abs(a - b) < 1.0e-4 for a, b in zip(state.orientation(), obj.matrix_world.to_quaternion())),
          True)

    # Object mode: the Y ring sits on the object-space Y.
    handle = Handle(C.HANDLE_ROTATE, "Y")
    state.drag_begin(handle)
    state.drag_update(handle, math.radians(90.0), set())
    initial = Euler((math.radians(60.0), 0.0, 0.0)).to_quaternion()
    expected_object = Quaternion(Vector((0.0, 1.0, 0.0)), math.radians(90.0)) @ initial
    actual_object = Euler(node.inputs["Rotation"].default_value).to_quaternion()
    check("VS-6 a Y-ring drag in Object mode composes about the object-space Y",
          all(abs(a - b) < 1.0e-4 for a, b in zip(actual_object, expected_object)), True)
    state.drag_end(handle)
    node.inputs["Rotation"].default_value = (math.radians(60.0), 0.0, 0.0)

    # 2) OBJECT -> WORLD: global axes, never following object or node.
    check("VS-6 M cycles on to World", state.key(fake_event("M")), True)
    check("VS-6 ... the hint names the mode", state.extra_hints()[0], ("M", "Orient: World"))
    check("VS-6 ... orientation() is the global identity",
          tuple(round(value, 6) for value in state.orientation()), (1.0, 0.0, 0.0, 0.0))
    obj.rotation_euler = (0.0, 0.0, math.radians(30.0))
    bpy.context.view_layer.update()
    check("VS-6 ... and it survives an object rotation",
          tuple(round(value, 6) for value in state.orientation()),
          (1.0, 0.0, 0.0, 0.0))
    obj.rotation_euler = (0.0, 0.0, math.radians(90.0))
    bpy.context.view_layer.update()

    # World mode rotation: R' = Rot(M^-1 * world_axis, angle) * R.
    handle = Handle(C.HANDLE_ROTATE, "Y")
    state.drag_begin(handle)
    state.drag_update(handle, math.radians(90.0), set())
    object_quat = obj.matrix_world.to_quaternion()
    local_axis = (object_quat.inverted() @ Vector((0.0, 1.0, 0.0))).normalized()
    expected_world_rot = Quaternion(local_axis, math.radians(90.0)) @ initial
    actual_world_rot = Euler(node.inputs["Rotation"].default_value).to_quaternion()
    check("VS-6 a Y-ring drag in World mode composes about the global Y",
          all(abs(a - b) < 1.0e-4 for a, b in zip(actual_world_rot, expected_world_rot)), True)
    state.drag_end(handle)
    node.inputs["Rotation"].default_value = (math.radians(60.0), 0.0, 0.0)

    # World mode translation: world X -> object-local -Y at object rotation Z90.
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    handle = Handle(C.HANDLE_TRANSLATE, "X")
    state.drag_begin(handle)
    state.drag_update(handle, 0.5, set())
    check("VS-6 a World-mode X drag moves along the global X",
          tuple(round(value, 4) for value in node.inputs["Translation"].default_value),
          (1.0, -0.1, 0.0))
    state.drag_end(handle, cancel=True)

    # 3) WORLD -> NODE
    check("VS-6 M cycles back to Node", state.key(fake_event("M")), True)
    check("VS-6 ... the hint follows", state.extra_hints()[0], ("M", "Orient: Node"))
    check("VS-6 ... the state default is still Node", state.default_orientation, "NODE")

    # Mid-drag the calibrated frame must not change under the mouse.
    handle = Handle(C.HANDLE_TRANSLATE, "X")
    state.drag_begin(handle)
    check("VS-6 M is ignored in the middle of a drag", state.key(fake_event("M")), False)
    state.drag_end(handle, cancel=True)

    # A fresh session starts from the state's own default again (WORLD is session-only).
    state = transform_state(obj, tree, node)
    state.enter()
    check("VS-6 a new session starts from the state default",
          state.orientation_mode(), TransformGeometryState.default_orientation)

    # Restore the scene.
    obj.rotation_euler = (0.0, 0.0, 0.0)
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()


# ------------------------------------------------- VS-6 rotated-axis translation
def test_rotated_axis_translate(obj, tree, node):
    node.inputs["Mode"].default_value = "Components"
    node.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(90.0))
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()
    state = transform_state(obj, tree, node)
    state.key(fake_event("G"))
    handle = Handle(C.HANDLE_TRANSLATE, "X")   # displayed along the rotated X
    state.drag_begin(handle)
    state.drag_update(handle, 0.5, set())
    check("VS-6 a drag along the node-rotated X arrow writes the local Y component",
          tuple(round(value, 5) for value in node.inputs["Translation"].default_value),
          (1.0, 0.9, 0.0))
    state.drag_end(handle)

    # With the object itself rotated, the world displacement is converted back into
    # object-local components before it is written.
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    obj.rotation_euler = (0.0, 0.0, math.radians(90.0))
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    bpy.context.view_layer.update()
    state = transform_state(obj, tree, node)
    state.key(fake_event("G"))
    handle = Handle(C.HANDLE_TRANSLATE, "X")
    state.drag_begin(handle)
    state.drag_update(handle, 0.5, set())
    check("VS-6 an object-rotated X arrow writes Translation.x (world -> object-local)",
          tuple(round(value, 5) for value in node.inputs["Translation"].default_value),
          (1.5, 0.4, 0.0))
    state.drag_end(handle)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()


# ------------------------------------------------------------ VS-12 guide drag
def test_drag_guide(obj, tree, node):
    node.inputs["Mode"].default_value = "Components"
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    node.inputs["Scale"].default_value = (1.0, 1.0, 1.0)
    bpy.context.view_layer.update()
    state = transform_state(obj, tree, node)

    # Nothing is drawn when no drag runs.
    check("VS-12 the guide is empty outside a drag", guide_of(state).is_empty(), True)

    # Move drag: a line along the axis, a point at its end and a read-out label.
    state.key(fake_event("G"))
    handle = Handle(C.HANDLE_TRANSLATE, "X")
    state.drag_begin(handle)
    state.drag_update(handle, 0.5, set())
    guide = guide_of(state)
    check("VS-12 a Move drag draws one guide line", len(guide.segments), 1)
    check("VS-12 ... one guide point", len(guide.points), 1)
    check("VS-12 ... and one read-out label", len(guide.labels), 1)
    check("VS-12 the read-out names the axis and the distance",
          guide.labels[0][1], "X +0.500")
    start, end = guide.segments[0][0], guide.segments[0][1]
    check("VS-12 the line starts at the handle origin",
          tuple(round(value, 5) for value in start),
          tuple(round(value, 5) for value in state.origin()))
    check("VS-12 the line points along the +X axis", round(end.x - start.x, 5) > 0.0, True)
    state.drag_end(handle)
    check("VS-12 the guide disappears when the drag ends", guide_of(state).is_empty(), True)

    # Rotate drag: a full circle, the wedge arc and its two radial edges.
    state.key(fake_event("R"))
    handle = Handle(C.HANDLE_ROTATE, "Z")
    state.drag_begin(handle)
    state.drag_update(handle, math.radians(35.0), set())
    guide = guide_of(state)
    check("VS-12 a Rotate drag draws a ring and a wedge (two polylines)",
          len(guide.polylines), 2)
    check("VS-12 ... the ring is the closed-dot circle (65 points)",
          len(guide.polylines[0][0]), 65)
    check("VS-12 ... the wedge arc is an open 33-point polyline",
          len(guide.polylines[1][0]), 33)
    check("VS-12 the wedge has its two centre->end radial edges", len(guide.segments), 2)
    check("VS-12 the rotate read-out is in degrees", guide.labels[0][1], "Z 35.0°")
    state.drag_end(handle)

    # Scale drag: same line+point read-out as Move.
    state.key(fake_event("S"))
    handle = Handle(C.HANDLE_SCALE, "X")
    state.drag_begin(handle)
    state.drag_update(handle, 0.5, set())
    guide = guide_of(state)
    check("VS-12 a Scale drag draws a line, a point and a read-out",
          (len(guide.segments), len(guide.points), len(guide.labels)), (1, 1, 1))
    state.drag_end(handle)

    # The guide is part of the framework, not of one state.
    check("VS-12 the base ViewerState draws no guide", guide_of(ViewerState(Target("no", "no", "no"))).is_empty(), True)


# ------------------------------------------------------------- VS-11 Guide API
def test_guide_api():
    guide = Guide()
    check("VS-11 a fresh Guide is empty", guide.is_empty(), True)

    guide.line((0.0, 0.0, 0.0), (1.0, 0.0, 0.0))
    check("VS-11 line() collects one segment", len(guide.segments), 1)
    start, end, color, width = guide.segments[0]
    check("VS-11 ... with the default orange", color, vs_guide.DEFAULT_COLOR)
    check("VS-11 ... and the requested width", width, 2.0)
    check("VS-11 ... the endpoints are mathutils vectors",
          (type(start).__name__, round((end - start).length, 5)), ("Vector", 1.0))

    guide.polyline([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0)], closed=True)
    check("VS-11 polyline() keeps the closed flag", guide.polylines[-1][3], True)
    check("VS-11 ... and its point count", len(guide.polylines[-1][0]), 3)

    guide.circle((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0, segments=8)
    circle_points = guide.polylines[-1][0]
    check("VS-11 circle() uses segments+1 points (first == last)", len(circle_points), 9)
    check("VS-11 ... so the drawn ring closes exactly",
          (circle_points[0] - circle_points[-1]).length < 1.0e-6, True)
    check("VS-11 ... and every point is at the requested radius",
          all(abs(point.length - 1.0) < 1.0e-5 for point in circle_points), True)

    guide.arc((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 1.0, 0.0, math.pi, segments=8)
    check("VS-11 arc() draws the open arc as a polyline", len(guide.polylines[-1][0]), 9)
    check("VS-11 ... plus the two centre->end wedge edges the notes require",
          len(guide.segments), 3)

    guide.point((0.0, 0.0, 0.0), size=5.0)
    check("VS-11 point() collects a sized point", len(guide.points), 1)
    check("VS-11 ... with its size kept", guide.points[0][2], 5.0)

    guide.label((0.0, 0.0, 0.0), "hello", offset=(4.0, 6.0))
    check("VS-11 label() collects world coords + text + offset",
          (guide.labels[0][1], guide.labels[0][3]), ("hello", (4.0, 6.0)))

    # Degenerate input must not produce visible geometry.
    degenerate = Guide()
    degenerate.polyline([(0.0, 0.0, 0.0)])          # a single point cannot be a line
    check("VS-11 a one-point polyline is a no-op", degenerate.is_empty(), True)
    degenerate.circle((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0, segments=8)
    if degenerate.polylines:
        centre = degenerate.polylines[0][0]
        check("VS-11 a zero-radius circle has no visible extent",
              max((point - centre[0]).length for point in centre), 0.0)
    else:
        check("VS-11 a zero-radius circle is a no-op", True, True)
    degenerate.clear()
    check("VS-11 clear() empties every collection", degenerate.is_empty(), True)

    check("VS-11 the Guide and ControlGroup are exported by the framework package",
          (vs_framework.Guide, vs_framework.ControlGroup), (Guide, ControlGroup))


# ------------------------------------------------------ VS-5 the read-only hint bar
def test_no_editable_panel():
    # The user rejected the editable panel: the widget API must be gone, not hidden.
    for name in ("widgets", "value_get", "value_set", "value_format",
                 "value_edit_begin", "value_edit_end", "widget_changed", "modes"):
        check(f"VS-5 ViewerState has no `{name}` any more", hasattr(ViewerState, name), False)
    check("VS-5 the widgets module file is gone",
          importlib.util.find_spec("pdt_viewer_state.framework.widgets") is None, True)
    check("VS-5 no WIDGET_* constants are left",
          [name for name in dir(C) if name.startswith("WIDGET")], [])
    check("VS-5 hud exposes a read-only layout/draw/reset, nothing interactive",
          [name for name in ("draw", "layout", "reset") if hasattr(vs_hud, name)],
          ["draw", "layout", "reset"])
    check("VS-5 hud exposes no mouse/event handling at all",
          [name for name in ("handle_event", "is_dragging", "cancel_drag", "hit_test",
                             "dispatch", "widgets") if hasattr(vs_hud, name)],
          [])
    bar_fields = set(vs_hud.HintBar.__dataclass_fields__)
    check("VS-5 the laid-out hint bar has no widget/hover/drag state",
          sorted(name for name in bar_fields
                 if any(token in name for token in ("widget", "hover", "drag", "mouse",
                                                    "hit", "value", "active_index"))),
          [])
    check("VS-5 a hint row is just key/label/chip width",
          sorted(vs_hud.HintRow.__dataclass_fields__), ["chip_width", "key", "label"])
    check("VS-5 the interface has no HUD event dispatcher",
          hasattr(__import__("pdt_viewer_state.interface", fromlist=["x"]), "dispatch"), False)


def test_hint_bar_layout(obj, tree, node):
    """VS-5: the hint bar is laid out for painting only; it is never hit-tested."""
    context = fake_context()
    state = transform_state(obj, tree, node)
    first = vs_hud.layout(context, state)
    second = vs_hud.layout(context, state)
    check("VS-5 layout() is a pure function of (context, state)", first, second)
    check("VS-5 the bar prints the state title", first.title, "Transform Geometry")
    check("VS-5 ... and the active control group", first.group, "Move")
    check("VS-5 ... and one row per hint, in order",
          [(row.key, row.label) for row in first.rows],
          [("G", "Move"), ("R", "Rotate"), ("S", "Scale"),
           ("M", "Orient: Node"), ("Ctrl", "Snap"), ("Shift", "Fine"), ("Esc", "Close")])
    check("VS-5 the bar has real geometry", (first.width > 0.0, first.height > 0.0),
          (True, True))
    check_true("VS-5 the bar stays inside the viewport region",
               first.x >= 0.0 and first.right <= 1280.0
               and first.top <= 720.0 and first.bottom >= 0.0,
               f"bar=({first.x:.1f},{first.top:.1f},{first.width:.1f},{first.height:.1f})")
    check("VS-5 the first hint row is below the header",
          first.row_top(0) < first.separator_y, True)

    prefs = vs_preferences.get_prefs()
    prefs.hud_scale = 2.0
    try:
        doubled = vs_hud.layout(context, state)
        check("VS-5 the hint scale preference scales the bar", doubled.scale, 2.0)
        check_true("VS-5 ... including its geometry",
                   doubled.width > first.width, f"{first.width} -> {doubled.width}")
    finally:
        prefs.hud_scale = 1.0

    # The hint bar is also gated by the show flag; with the flag off draw() is a
    # no-op that returns before touching the GPU (safe to call outside a draw pass).
    prefs.show_hints = False
    try:
        check("VS-5 with 'Show Hint Bar' off draw() is a no-op",
              vs_hud.draw(context, state), None)
    finally:
        prefs.show_hints = True
    check("VS-5 draw(None) is safe", vs_hud.draw(context, None), None)
    check("VS-5 the HUD offers mouse input nothing to grab",
          [name for name in dir(vs_hud) if "event" in name.lower() or "mouse" in name.lower()], [])


def test_hints(obj, tree, node):
    node.inputs["Mode"].default_value = "Components"
    for socket in ("Translation", "Rotation", "Scale"):
        for link in list(node.inputs[socket].links):
            tree.links.remove(link)
    state = transform_state(obj, tree, node)
    check("VS-5 the title is the state label", state.title(), "Transform Geometry")
    check("VS-5 the subtitle is empty for this state", state.subtitle(), "")
    check("VS-5 hints = group shortcuts then the state's extra hints", state.hints(),
          [("G", "Move"), ("R", "Rotate"), ("S", "Scale"),
           ("M", "Orient: Node"), ("Ctrl", "Snap"), ("Shift", "Fine"), ("Esc", "Close")])
    check("VS-5 the extra hints are the non-group rows", state.extra_hints(),
          [("M", "Orient: Node"), ("Ctrl", "Snap"), ("Shift", "Fine"), ("Esc", "Close")])
    check("VS-5 the hint header follows the active group",
          (state.group_label(), [state.key(fake_event("R")), state.group_label()]),
          ("Move", [True, "Rotate"]))
    state.key(fake_event("G"))

    # A linked socket disables its group entirely: no handles, no hint row, no key.
    position = tree.nodes.new("GeometryNodeInputPosition")
    tree.links.new(position.outputs[0], node.inputs["Rotation"])
    try:
        state = transform_state(obj, tree, node)
        check("VS-7 a linked socket disables its group (enabled=False)",
              [(group.id, group.enabled) for group in state.control_groups()],
              [("translate", True), ("rotate", False), ("scale", True)])
        check("VS-7 ... so it never becomes visible", state.visible_group_ids(), ["translate"])
        check("VS-7 ... shows no handles", [handle.id for handle in state.handles()],
              ["TRANSLATE:X", "TRANSLATE:Y", "TRANSLATE:Z",
               "PLANE:XY", "PLANE:YZ", "PLANE:ZX", "VIEW:VIEW"])
        check("VS-7 ... drops its hint row", state.hints(),
              [("G", "Move"), ("S", "Scale"), ("M", "Orient: Node"),
               ("Ctrl", "Snap"), ("Shift", "Fine"), ("Esc", "Close")])
        check("VS-7 ... ignores its shortcut", state.key(fake_event("R")), False)
        check("VS-7 ... and cannot be force-shown",
              (state.set_group("rotate", True), state.is_group_visible("rotate")), (False, False))
    finally:
        tree.links.remove(node.inputs["Rotation"].links[0])
        tree.nodes.remove(position)

    # Not a Components node: every group disappears and one readable hint says why.
    node.inputs["Mode"].default_value = "Matrix"
    try:
        state = transform_state(obj, tree, node)
        check("VS-7 a Matrix-mode node has no enabled groups",
              [group.enabled for group in state.control_groups()], [False, False, False])
        check("VS-7 ... no handles", state.handles(), [])
        check("VS-7 ... and a readable first hint",
              state.hints()[0], ("!", "Set Mode to Components to edit T/R/S"))
    finally:
        node.inputs["Mode"].default_value = "Components"

    # Everything linked: same treatment, different message.
    links = []
    for socket in ("Translation", "Rotation", "Scale"):
        source = tree.nodes.new("GeometryNodeInputPosition")
        links.append((socket, source))
        tree.links.new(source.outputs[0], node.inputs[socket])
    try:
        state = transform_state(obj, tree, node)
        check("VS-7 all T/R/S sockets linked leaves nothing to drag", state.handles(), [])
        check("VS-7 ... with the 'every socket is linked' hint",
              state.hints()[0], ("!", "Every T/R/S socket is linked"))
    finally:
        for socket, source in links:
            for link in list(node.inputs[socket].links):
                tree.links.remove(link)
            tree.nodes.remove(source)


# ------------------------------------------------------- VS-9 snapping / precision
def test_snapping(obj, tree, node):
    check_close("VS-9 snap_value() rounds to the step", vs_interaction.snap_value(0.34, 0.1), 0.3)
    check_close("VS-9 ... on the negative side too", vs_interaction.snap_value(-0.34, 0.1), -0.3)
    check_close("VS-9 snap_value() keeps the value for a zero step",
                vs_interaction.snap_value(0.37, 0.0), 0.37)
    check("VS-9 snap_vector() snaps per component",
          tuple(round(value, 5) for value in vs_interaction.snap_vector((0.34, -0.26, 1.0), 0.1)),
          (0.3, -0.3, 1.0))
    fake = types.SimpleNamespace(snap=False)
    check("VS-9 pad snapping is on only with Ctrl/SNAP",
          (vs_interaction.snap_active(fake, set()),
           vs_interaction.snap_active(fake, {"SNAP"})), (False, True))
    check("VS-9 Ctrl becomes the SNAP tweak",
          vs_interaction.tweak_from_event(fake_event("MOUSEMOVE", ctrl=True)), {"SNAP"})
    check("VS-9 Shift becomes the PRECISE tweak",
          vs_interaction.tweak_from_event(fake_event("MOUSEMOVE", shift=True)), {"PRECISE"})

    from mathutils import Vector

    drag = vs_interaction.Drag(
        kind=C.HANDLE_TRANSLATE, axis="X",
        center_px=Vector((100.0, 100.0)), start_mouse=Vector((100.0, 100.0)),
    )
    drag.axis_px = Vector((1.0, 0.0))
    drag.pixels_per_unit = 100.0
    event = fake_event("MOUSEMOVE")
    event.mouse_region_x, event.mouse_region_y = 150.0, 100.0
    normal = vs_interaction.update(drag, None, event, frozenset())
    precise = vs_interaction.update(
        drag, None, event,
        vs_interaction.tweak_from_event(
            types.SimpleNamespace(ctrl=False, shift=True)))
    check_close("VS-9 a 50 px drag is 0.5 world units", normal.value, 0.5)
    check_close("VS-9 with Shift it is a tenth of that", precise.value, 0.05)

    node.inputs["Mode"].default_value = "Components"
    node.inputs["Translation"].default_value = (1.0, 0.0, 0.0)
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    state = transform_state(obj, tree, node)
    state.key(fake_event("G"))
    handle = Handle(C.HANDLE_TRANSLATE, "X")
    state.drag_begin(handle)
    state.drag_update(handle, 0.37, {"SNAP"})
    check_close("VS-9 Ctrl snaps a Move drag to the translate step (0.1)",
                node.inputs["Translation"].default_value[0], 1.4, eps=1.0e-3)
    state.drag_end(handle)

    steps = vs_preferences.snap_steps()
    check_close("VS-9 the translate step comes from the preferences",
                steps["translate"], C.DEFAULT_SNAP_TRANSLATE)
    check_close("VS-9 the rotate step is in radians", steps["rotate"],
                math.radians(C.DEFAULT_SNAP_ROTATE))
    check_close("VS-9 the scale step", steps["scale"], C.DEFAULT_SNAP_SCALE)

    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    state.key(fake_event("R"))
    handle = Handle(C.HANDLE_ROTATE, "Z")
    state.drag_begin(handle)
    state.drag_update(handle, math.radians(7.0), {"SNAP"})
    check_close("VS-9 an unsnapped 7 degree rotate snaps to 5 degrees",
                math.degrees(node.inputs["Rotation"].default_value[2]), 5.0, eps=1.0e-2)
    state.drag_end(handle)


# ------------------------------------------------- VS-9 preferences / VS-6 pref
def test_preferences():
    prefs = vs_preferences.get_prefs()
    if prefs is None:
        addon = bpy.context.preferences.addons.new()
        addon.module = C.ADDON_MODULE
        prefs = addon.preferences
    check("VS-5 the preferences class is the add-on's", type(prefs).__name__,
          "PDTViewerStatePreferences")
    check("VS-5 the hint bar is on by default", bool(prefs.show_hints), True)
    check_close("VS-5 the hint scale defaults to 1.0", prefs.hud_scale, 1.0)
    check_close("VS-9 handle size defaults to 1.0", prefs.handle_size, 1.0)
    check_close("VS-9 default translate step is 0.1", prefs.snap_translate,
                C.DEFAULT_SNAP_TRANSLATE)
    check_close("VS-9 default rotate step is 5 degrees", prefs.snap_rotate,
                C.DEFAULT_SNAP_ROTATE)
    check_close("VS-9 default scale step is 0.1", prefs.snap_scale, C.DEFAULT_SNAP_SCALE)
    check("VS-1 no state is disabled by default", prefs.disabled_states, "")
    check("VS-1 the shortcut reminder is the documented sentence",
          C.REMINDER, "Assign one shortcut yourself: Preferences > Keymap > PDT Viewer State")

    state_id = TransformGeometryState.bl_idname
    vs_preferences.set_state_enabled(state_id, False, bpy.context)
    check("VS-2 a disabled state reports disabled",
          (vs_registry.is_enabled(TransformGeometryState, bpy.context),
           vs_registry.enabled_states(bpy.context)), (False, []))
    vs_preferences.set_state_enabled(state_id, True, bpy.context)
    check("VS-2 re-enabling restores it",
          TransformGeometryState in vs_registry.enabled_states(bpy.context), True)

    # The RESET button restores every default, including the orientation choice.
    prefs.show_hints = False
    prefs.hud_scale = 1.7
    prefs.handle_size = 2.0
    prefs.snap_translate = 2.5
    prefs.snap_rotate = 30.0
    prefs.snap_scale = 0.5
    vs_preferences.set_state_enabled(state_id, False, bpy.context)
    check("VS-9 the RESET button runs", bpy.ops.pdt.viewer_state_reset_state(), {"FINISHED"})
    check("VS-9 ... and restores every default",
          (bool(prefs.show_hints), round(prefs.hud_scale, 5), round(prefs.handle_size, 5),
           round(prefs.snap_translate, 5), round(prefs.snap_rotate, 5),
           round(prefs.snap_scale, 5), prefs.disabled_states),
          (True, 1.0, 1.0, 0.1, 5.0, 0.1, ""))
    check("VS-6 handle orientation is a state setting, not a preference",
          hasattr(prefs, "orient_by_node"), False)
    check("VS-2 ... so the state is enabled again",
          vs_registry.is_enabled(TransformGeometryState, bpy.context), True)

    # The hint bar reads its scale from the preference (ui_scale is 1.0 here).
    context = fake_context()
    prefs.hud_scale = 2.0
    try:
        check_close("VS-5 the hint scale preference scales the bar",
                    vs_hud._hud_scale(context), 2.0 * vs_hud.ui_scale(context))
    finally:
        prefs.hud_scale = 1.0
        prefs.show_hints = True


# ------------------------------------------------------ VS-3 session lifetime
def test_session(obj, tree, node):
    node.inputs["Mode"].default_value = "Components"
    target = Target(obj.name, tree.name, node.name)
    check("VS-3 begin_for_target() arms a session", vs_session.begin_for_target(target), True)
    state = vs_session.active_state()
    check_true("VS-3 active_state() returns the built-in state",
               isinstance(state, TransformGeometryState))
    check("VS-3 the state is marked started", state.started, True)
    check("VS-3 the session prepared the control groups before enter()",
          state.visible_group_ids(), ["translate"])
    resolved = vs_session.get_target()
    check("VS-3 get_target() resolves the names",
          (resolved[1].name, resolved[0].name),
          ("Transform Geometry", obj.name))
    check("VS-3 is_active()", vs_session.is_active(), True)

    # VS-10: the template library can be hot-plugged while a session runs.
    class TempDuringSession(ViewerState):
        bl_idname = "test_session_temp"
        node_type = "GeometryNodeTempDuringSession"

    vs_registry.register_state(TempDuringSession)
    try:
        check("VS-10 registering another state during a session does not disturb it",
              (vs_session.is_active(), vs_session.get_target()[1].name),
              (True, "Transform Geometry"))
        check("VS-10 ... the running state instance is unchanged",
              vs_session.active_state() is state, True)
        check("VS-10 ... and the new state is registered for its own node type",
              vs_registry.state_for_node(_FakeNode("GeometryNodeTempDuringSession")),
              TempDuringSession)
    finally:
        vs_session.end()
    check("VS-10 ending the session leaves the other state registered",
          vs_registry.state_by_id("test_session_temp"), TempDuringSession)
    vs_registry.unregister_state(TempDuringSession)

    # The target is stored as names: deleting the node ends the session cleanly.
    node.id_data.nodes.remove(node)
    check("VS-3 deleting the node ends the session", vs_session.active_state(), None)
    check("VS-3 ... and the session is no longer active", vs_session.is_active(), False)
    vs_session.end()

    refused = Target("no-such-object", "no-such-tree", "no-such-node")
    check("VS-3 an unresolvable target is refused",
          vs_session.begin_for_target(refused), False)
    check_true("VS-3 ... with a readable reason", bool(vs_session.SESSION.reason),
               vs_session.SESSION.reason)

    unknown = _FakeNode("GeometryNodeSetPosition")
    vs_session.SESSION.reason = ""
    check("VS-3 a node without a state has no state class",
          vs_session.state_class_for(unknown), None)
    check_true("VS-3 ... and the refusal is readable",
               "viewer state" in vs_session.SESSION.reason, vs_session.SESSION.reason)


# ------------------------------------------------ VS-12 keys / modal event routing
def test_keys_and_modal():
    obj, tree, node = build_scene("ViewerStateModalTest")
    node.inputs["Mode"].default_value = "Components"
    check("VS-12 a fresh session can be armed",
          vs_session.begin_for_target(Target(obj.name, tree.name, node.name)), True)
    state = vs_session.active_state()
    context = types.SimpleNamespace(
        area=types.SimpleNamespace(type="VIEW_3D"),
        window=None,
        preferences=bpy.context.preferences,
    )

    check("VS-12 an unrelated key passes through",
          PDT_OT_viewer_state_session.modal(None, context, fake_event("X")), {"PASS_THROUGH"})
    check("VS-12 a mouse event passes through to the gizmos/viewport",
          PDT_OT_viewer_state_session.modal(None, context,
                                            fake_event("MOUSEMOVE", "NOTHING")),
          {"PASS_THROUGH"})
    state.set_group("translate", True)
    check("VS-12 R is consumed by the modal and switches groups",
          PDT_OT_viewer_state_session.modal(None, context, fake_event("R")),
          {"RUNNING_MODAL"})
    check("VS-12 ... and the rotate group is now the only one", state.visible_group_ids(),
          ["rotate"])
    check("VS-12 a modifier chord is left to Blender",
          PDT_OT_viewer_state_session.modal(None, context, fake_event("R", ctrl=True)),
          {"PASS_THROUGH"})
    check("VS-12 Esc finishes the modal",
          PDT_OT_viewer_state_session.modal(None, context, fake_event("ESC")), {"FINISHED"})
    check("VS-12 ... and ends the session", vs_session.is_active(), False)
    check("VS-12 the gizmo reports no drag while idle",
          __import__("pdt_viewer_state.gizmo", fromlist=["x"]).is_dragging(), False)


# -------------------------------------------------------------------- main
def main():
    print("== test_viewer_state: headless (v2) ==", flush=True)

    loaded = addon_utils.enable("pdt_viewer_state", default_set=False)
    check_true("the add-on enables through addon_utils", loaded is not None)
    check("the add-on is listed by the add-on scanner",
          any(module.__name__ == "pdt_viewer_state"
              for module in addon_utils.modules(refresh=True)), True)
    if loaded is None:
        raise SystemExit(1)
    # A `--python` test gets no `preferences.addons` entry from
    # `addon_utils.enable(..., default_set=False)`; create the RNA entry the add-on
    # manager would (same trick as `test_mmb_node_info.py`).
    if vs_preferences.get_prefs() is None:
        addon = bpy.context.preferences.addons.new()
        addon.module = C.ADDON_MODULE

    test_keymap()
    test_registry()
    test_control_group_model()
    test_no_editable_panel()

    obj, tree, node = build_scene()
    test_transform_groups(obj, tree, node)
    test_template_groups(obj, tree, node)
    test_sockets(obj, tree, node)
    test_orientation(obj, tree, node)
    test_rotated_axis_translate(obj, tree, node)
    test_drag_guide(obj, tree, node)
    test_guide_api()
    test_hints(obj, tree, node)
    test_hint_bar_layout(obj, tree, node)
    test_snapping(obj, tree, node)
    test_preferences()
    test_session(obj, tree, node)
    test_keys_and_modal()

    total = CHECKS
    print(f"VIEWER_STATE_HEADLESS: {total - len(FAILURES)}/{total} checks passed", flush=True)
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES), flush=True)


main()
if FAILURES:
    raise SystemExit(1)
