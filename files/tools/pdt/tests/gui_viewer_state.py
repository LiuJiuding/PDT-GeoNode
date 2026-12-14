"""Real-window acceptance for the PDT Viewer State add-on v2.

    blender.exe --enable-event-simulate --python tools\\pdt\\tests\\gui_viewer_state.py

v2 has **no editable viewport panel**: the HUD is a read-only hint bar, control
groups are switched with plain keys (G/R/S), guide geometry is drawn by the
framework, and all mouse input belongs to the 3D handles.  A `-b` run cannot build
gizmos, run a draw handler or receive injected events, so the acceptance is this
real-window run:

1. the add-on enables through the add-on manager (its `bl_info` must be literal
   data, otherwise Blender's scanner silently drops the add-on);
2. the session operator arms the state from the Node Editor and its modal runs;
3. **the hint bar is really painted** by the POST_PIXEL handler (`hud.draw` is
   spied around a redraw, so "drawn" means the callback ran without raising);
4. **G/R/S switch control groups** through injected key events (handles change);
5. a press / 6 moves / release on the X handle changes `Translation.x`, and the
   **guide geometry renders during the drag** (the state's guide is non-empty and
   `Guide.draw_3d` is called by the POST_VIEW handler during the drag);
6. `Esc` ends the session and leaves no modal operator behind (VS-12).

Every check prints ``OK``/``FAIL``; the last line is
``GUI_TEST_RESULT: PASS|FAIL (<n> checks, <m> failure(s))`` and is what
``run_tests.ps1 -Gui`` reads.  The log is ``tests/_gui_viewer_state.txt``.

Needs a real desktop session.  Splash-free isolated preferences are recommended:

    $env:BLENDER_USER_CONFIG = "<workspace>\\qa\\viewer_state\\blender_config"

and never pass ``--factory-startup`` to this script.
"""

from __future__ import annotations

import math
import os
import sys
import traceback

import bpy
from mathutils import Euler, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(HERE, "_gui_viewer_state.txt")
#: Hard stop so a broken step can never wedge a `run_tests.ps1 -Gui` run.
GUI_TIMEOUT = 75.0

CTX: dict = {}
_checks = 0
_failures: list[str] = []
_reported = False


# ----------------------------------------------------------------------- harness
def say(line: str) -> None:
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:  # noqa: BLE001 - the log is a convenience, never a requirement
        pass


def check(label: str, actual, expected) -> None:
    global _checks
    _checks += 1
    if actual == expected:
        say(f"OK   {label}: {actual}")
    else:
        say(f"FAIL {label}: got {actual!r}, expected {expected!r}")
        _failures.append(label)


def check_true(label: str, condition, detail: str = "") -> None:
    check(label, bool(condition), True)
    if not condition and detail:
        say(f"     ({detail})")


def quit_soon(delay: float) -> None:
    def _quit():
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(_quit, first_interval=delay)


def later(delay: float, fn) -> None:
    """Run *fn* on a later event-loop tick (injected events need one to be handled)."""

    def guarded():
        try:
            fn()
        except Exception as ex:  # noqa: BLE001 - record it, keep the run going
            traceback.print_exc()
            check(f"step {getattr(fn, '__name__', fn)} ran without raising",
                  f"{type(ex).__name__}: {ex}", None)
            report_and_quit()
        return None

    bpy.app.timers.register(guarded, first_interval=delay)


def report_and_quit() -> None:
    global _reported
    if _reported:
        return
    _reported = True
    say(f"GUI_TEST_RESULT: {'FAIL' if _failures else 'PASS'} "
        f"({_checks} checks, {len(_failures)} failure(s))")
    for label in _failures:
        say(f"  failed: {label}")
    quit_soon(0.4)


# ------------------------------------------------------------------------ scene
def build_scene():
    """A cube driven by a ``Transform Geometry`` node, rotation 0 for determinism."""
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for tree in list(bpy.data.node_groups):
        bpy.data.node_groups.remove(tree)

    tree = bpy.data.node_groups.new("ViewerStateGuiTest", "GeometryNodeTree")
    tree.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    node = tree.nodes.new("GeometryNodeTransform")
    node.name = "Transform Geometry"
    node.location = (0.0, 0.0)
    output = tree.nodes.new("NodeGroupOutput")
    output.location = (300.0, 0.0)
    group_input = tree.nodes.new("NodeGroupInput")
    group_input.location = (-300.0, 0.0)
    tree.links.new(group_input.outputs[0], node.inputs["Geometry"])
    tree.links.new(node.outputs[0], output.inputs[0])
    node.inputs["Translation"].default_value = (1.0, 0.4, 0.0)
    node.inputs["Rotation"].default_value = (0.0, 0.0, 0.0)
    node.inputs["Scale"].default_value = (1.0, 1.0, 1.0)

    mesh = bpy.data.meshes.new("ViewerStateGuiTestMesh")
    import bmesh

    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("ViewerStateGuiTestObject", mesh)
    bpy.context.scene.collection.objects.link(obj)
    modifier = obj.modifiers.new("ViewerStateGuiTest", "NODES")
    modifier.node_group = tree
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    return obj, tree, node


def region_of(area):
    return next((region for region in area.regions if region.type == "WINDOW"), None)


def window_point(region, point):
    """Region pixel -> window pixel (``ARegion.x/y`` are window-relative)."""
    return (float(region.x) + float(point[0]), float(region.y) + float(point[1]))


# ------------------------------------------------------------------------- boot
def boot() -> None:
    open(LOG_PATH, "w", encoding="utf-8").close()
    quit_soon(GUI_TIMEOUT)
    say("== gui_viewer_state: real window + injected events (v2) ==")

    sys.path.insert(0, bpy.utils.resource_path("SYSTEM") + "/scripts/addons_core")
    sys.path.insert(0, bpy.utils.resource_path("SYSTEM") + "/scripts/modules")
    import addon_utils

    loaded = addon_utils.enable("pdt_viewer_state", default_set=False)
    check_true("the add-on enables through the add-on manager", loaded is not None)
    check("the add-on is listed by the add-on scanner",
          any(module.__name__ == "pdt_viewer_state"
              for module in addon_utils.modules(refresh=True)), True)
    if loaded is None:
        report_and_quit()
        return

    from pdt_viewer_state import interface as vs_interface
    from pdt_viewer_state.framework import guide as guide_mod
    from pdt_viewer_state.framework import hud as hud_mod
    from pdt_viewer_state.framework.state import Target
    from pdt_viewer_state.utils import constants as C

    window = bpy.context.window or bpy.context.window_manager.windows[0]
    areas = sorted(window.screen.areas, key=lambda area: area.width * area.height, reverse=True)
    view_area = next((area for area in areas if area.type == "VIEW_3D"), areas[0] if areas else None)
    node_area = next((area for area in areas if area is not view_area), None)
    if view_area is None:
        check("a 3D viewport exists (test premise)", False, True)
        report_and_quit()
        return
    say("     [setup] areas: " + ", ".join(
        f"{area.type}@{area.x},{area.y} {area.width}x{area.height}" for area in areas))
    CTX.update(window=window, view_area=view_area, node_area=node_area,
               reuse_area=node_area is None, hud=hud_mod, guide=guide_mod,
               interface=vs_interface, C=C)

    # -------------------------------------------------------------- VS-1 keymap
    addon_keyconfig = bpy.context.window_manager.keyconfigs.addon
    addon_items = [
        item
        for keymap in (addon_keyconfig.keymaps if addon_keyconfig else [])
        if keymap.name == C.KEYMAP_NAME
        for item in keymap.keymap_items
        if item.idname == C.SESSION_OP_IDNAME
    ]
    check("VS-1 the add-on registers exactly one Node Editor keymap item",
          len(addon_items), 1)
    check("VS-1 that item is unbound (the user assigns the key)",
          [str(item.type) for item in addon_items], ["NONE"])

    # The read-only hint bar and the guide layer must both be registered as viewport
    # draw handlers even before a session starts.
    check_true("VS-5 the hint-bar POST_PIXEL handler is registered",
               vs_interface._HINT_HANDLE is not None)
    check_true("VS-12 the guide POST_VIEW handler is registered",
               vs_interface._GUIDE_HANDLE is not None)

    # ------------------------------------------------------------- the node editor
    obj, tree, node = build_scene()
    CTX.update(obj=obj, tree=tree, node=node)
    editor_area = node_area or view_area
    editor_area.type = "NODE_EDITOR"
    space = editor_area.spaces.active
    space.node_tree = tree
    for candidate in tree.nodes:
        candidate.select = candidate is node
    tree.nodes.active = node
    editor_area.tag_redraw()
    bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=3)

    editor_region = region_of(editor_area)
    if editor_region is None:
        check("the Node Editor has a WINDOW region", False, True)
        report_and_quit()
        return
    view2d = editor_region.view2d
    left_top = view2d.view_to_region(node.location_absolute[0], node.location_absolute[1])
    right_bottom = view2d.view_to_region(
        node.location_absolute[0] + node.dimensions[0],
        node.location_absolute[1] - node.dimensions[1],
    )
    node_center = ((left_top[0] + right_bottom[0]) * 0.5,
                   (left_top[1] + right_bottom[1]) * 0.5)
    check_true("the node editor has drawn the Transform Geometry node",
               node.dimensions[0] > 1.0 and node.dimensions[1] > 1.0,
               f"dimensions={tuple(node.dimensions)}")
    pointer = window_point(editor_region, node_center)
    say(f"     [setup] node centre (window px): "
        + str(tuple(int(value) for value in pointer)))
    CTX.update(editor_area=editor_area, editor_region=editor_region, space=space)
    window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                          x=int(pointer[0]), y=int(pointer[1]))
    later(0.5, invoke_session)


# ------------------------------------------------------------ the session operator
def invoke_session() -> None:
    from pdt_viewer_state import session

    window = CTX["window"]
    editor_area, editor_region = CTX["editor_area"], CTX["editor_region"]
    with bpy.context.temp_override(window=window, area=editor_area, region=editor_region,
                                   space_data=CTX["space"]):
        result = bpy.ops.pdt.viewer_state_session("INVOKE_DEFAULT")
    say(f"     [session] invoke -> {result}, modals={len(window.modal_operators)}")
    check("VS-12 the shortcut operator arms the session", result, {"RUNNING_MODAL"})
    check("VS-3 the session is active", session.is_active(), True)
    if not session.is_active():
        report_and_quit()
        return
    check("VS-12 exactly one modal operator owns the session",
          [operator.bl_idname for operator in window.modal_operators],
          ["PDT_OT_viewer_state_session"])
    state = session.active_state()
    check("VS-3 the state is the built-in Transform Geometry state",
          state.bl_idname, "transform_geometry")
    check("VS-4 Move is the starting control group", state.visible_group_ids(),
          ["translate"])
    check("VS-4 ... with its seven handles", len(state.handles()), 7)
    check("VS-5 the hint list names the three groups, the orient toggle and the modifiers",
          state.hints(),
          [("G", "Move"), ("R", "Rotate"), ("S", "Scale"),
           ("M", "Orient: Node"), ("Ctrl", "Snap"), ("Shift", "Fine"), ("Esc", "Close")])
    CTX["state"] = state
    CTX["before"] = tuple(CTX["node"].inputs["Translation"].default_value)
    CTX["attempts"] = [70, 62, 78, 55, 85, 48, 95, 105]
    CTX["attempt"] = 0

    if CTX["reuse_area"]:
        editor_area.type = "VIEW_3D"
    view_area = CTX["view_area"]
    view_area.tag_redraw()
    bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)
    view_region = region_of(view_area)
    rv3d = view_area.spaces.active.region_3d
    rv3d.view_location = state.origin()
    rv3d.view_distance = 4.0
    rv3d.view_rotation = Euler(
        (math.radians(64.0), 0.0, math.radians(38.0)), "XYZ").to_quaternion()
    view_area.tag_redraw()
    bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)
    CTX.update(view_area=view_area, view_region=view_region, rv3d=rv3d)
    later(0.4, draw_hint_bar)


# ---------------------------------------------------------------- the hint bar
def draw_hint_bar() -> None:
    """Spy the hint-bar draw callback around a real redraw (best-effort proof)."""
    window = CTX["window"]
    hud_mod = CTX["hud"]
    calls = {"n": 0, "error": None}
    original = hud_mod.draw

    def spy(context, state):
        calls["n"] += 1
        try:
            return original(context, state)
        except Exception as exc:  # noqa: BLE001 - record the real drawing failure
            calls["error"] = f"{type(exc).__name__}: {exc}"
            raise

    hud_mod.draw = spy
    try:
        window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                              x=int(CTX["view_area"].x + CTX["view_region"].width * 0.5),
                              y=int(CTX["view_area"].y + CTX["view_region"].height * 0.5))
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=3)
    finally:
        hud_mod.draw = original
    say(f"     [hint] hud.draw calls={calls['n']} error={calls['error']}")
    check("VS-5 the hint bar is painted by the real viewport draw handler",
          calls["n"] > 0, True)
    check("VS-5 ... without raising", calls["error"], None)
    later(0.3, key_switch_rotate)


# --------------------------------------------------------- G/R/S group switching
def press_key(kind: str) -> None:
    """Inject a plain key press over the viewport (the session modal owns keys)."""
    view_area, view_region = CTX["view_area"], CTX["view_region"]
    point = window_point(view_region, (view_region.width * 0.5,
                                       view_region.height * 0.5))
    CTX["window"].event_simulate(type=kind, value="PRESS",
                                 x=int(point[0]), y=int(point[1]))


def key_switch_rotate() -> None:
    press_key("R")
    later(0.35, check_rotate)


def check_rotate() -> None:
    state = CTX["state"]
    say(f"     [keys] after R: {state.visible_group_ids()} "
        f"{[handle.id for handle in state.handles()]}")
    check("VS-4 the injected R key switches to the Rotate control group",
          state.visible_group_ids(), ["rotate"])
    check("VS-4 ... and the handles follow the group", len(state.handles()), 4)
    check("VS-5 ... and the hint header follows too", state.group_label(), "Rotate")
    press_key("S")
    later(0.35, check_scale)


def check_scale() -> None:
    state = CTX["state"]
    check("VS-4 the injected S key switches to the Scale control group",
          state.visible_group_ids(), ["scale"])
    check("VS-4 ... with its four handles", len(state.handles()), 4)
    press_key("G")
    later(0.35, check_back_to_move)


def check_back_to_move() -> None:
    state = CTX["state"]
    check("VS-4 the injected G key switches back to Move",
          state.visible_group_ids(), ["translate"])
    check("VS-4 ... with the seven translate handles", len(state.handles()), 7)
    press_key("M")
    later(0.35, check_orient_object)


def check_orient_object() -> None:
    state = CTX["state"]
    check("VS-6 the injected M key cycles the handle orientation to Object",
          state.orientation_mode(), "OBJECT")
    check("VS-6 ... and the hint names Object", state.hints()[3], ("M", "Orient: Object"))
    press_key("M")
    later(0.35, check_orient_world)


def check_orient_world() -> None:
    state = CTX["state"]
    check("VS-6 a second M cycles on to World", state.orientation_mode(), "WORLD")
    check("VS-6 ... and the hint names World", state.hints()[3], ("M", "Orient: World"))
    press_key("M")
    later(0.35, check_orient_node)


def check_orient_node() -> None:
    state = CTX["state"]
    check("VS-6 a third M cycles back to Node", state.orientation_mode(), "NODE")
    check("VS-6 ... and the hint names Node", state.hints()[3], ("M", "Orient: Node"))
    CTX["attempt"] = 0
    later(0.2, start_drag_attempt)


# --------------------------------------------------------------- the gizmo drag
def start_drag_attempt() -> None:
    from bpy_extras.view3d_utils import location_3d_to_region_2d

    state = CTX["state"]
    view_region, rv3d = CTX["view_region"], CTX["rv3d"]
    origin = state.origin()
    origin_px = location_3d_to_region_2d(view_region, rv3d, origin)
    tip_px = location_3d_to_region_2d(view_region, rv3d, origin + Vector((1.0, 0.0, 0.0)))
    if origin_px is None or tip_px is None:
        check("the handles project into the viewport", False, True)
        report_and_quit()
        return
    direction = (Vector(tip_px) - Vector(origin_px)).normalized()
    offset = CTX["attempts"][CTX["attempt"]]
    local = (origin_px[0] + direction.x * offset, origin_px[1] + direction.y * offset)
    press = window_point(view_region, local)
    CTX.update(direction=direction, press=press)
    say(f"     [drag] attempt {CTX['attempt']}: offset {offset} px at "
        f"{tuple(int(value) for value in press)}, before={CTX['before']}")
    window = CTX["window"]
    window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                          x=int(press[0]), y=int(press[1]))
    window.event_simulate(type="LEFTMOUSE", value="PRESS",
                          x=int(press[0]), y=int(press[1]))
    later(0.3, lambda: drag_move(1))


def drag_move(step: int) -> None:
    direction = CTX["direction"]
    press = CTX["press"]
    window = CTX["window"]
    if step <= 6:
        point = (press[0] + direction.x * 4 * step, press[1] + direction.y * 4 * step)
        window.event_simulate(type="MOUSEMOVE", value="NOTHING",
                              x=int(point[0]), y=int(point[1]))
        later(0.15, lambda: drag_move(step + 1))
        return
    # While the drag is live the guide geometry must be collected and rendered.
    check_guide_during_drag()
    window.event_simulate(type="LEFTMOUSE", value="RELEASE",
                          x=int(press[0]), y=int(press[1]))
    later(0.35, drag_done)


def check_guide_during_drag() -> None:
    state = CTX["state"]
    guide_mod = CTX["guide"]
    window = CTX["window"]
    from pdt_viewer_state.framework.guide import Guide

    collected = Guide()
    state.draw_guide(collected)
    check("VS-12 a live drag collects guide geometry (line/point/label)",
          (len(collected.segments), len(collected.points), len(collected.labels)),
          (1, 1, 1))
    calls = {"n": 0, "error": None}
    original = guide_mod.Guide.draw_3d

    def spy(self):
        calls["n"] += 1
        try:
            return original(self)
        except Exception as exc:  # noqa: BLE001 - record the real drawing failure
            calls["error"] = f"{type(exc).__name__}: {exc}"
            raise

    guide_mod.Guide.draw_3d = spy
    try:
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)
    finally:
        guide_mod.Guide.draw_3d = original
    say(f"     [guide] draw_3d calls={calls['n']} error={calls['error']}")
    check("VS-12 the guide layer is painted by the real POST_VIEW handler",
          calls["n"] > 0, True)
    check("VS-12 ... without raising", calls["error"], None)


def drag_done() -> None:
    node = CTX["node"]
    before = CTX["before"]
    after = tuple(node.inputs["Translation"].default_value)
    changed = tuple(round(value, 4) for value in after) != tuple(round(value, 4) for value in before)
    check("VS-8 dragging the X handle changes Translation.x", changed, True)
    if not changed:
        node.inputs["Translation"].default_value = before
        CTX["attempt"] += 1
        if CTX["attempt"] < len(CTX["attempts"]):
            later(0.3, start_drag_attempt)
        else:
            say("     [drag] no screen offset could grab the X arrow")
            report_and_quit()
        return
    check("VS-8 ... and leaves Translation.y and .z alone",
          (round(after[1], 4), round(after[2], 4)),
          (round(before[1], 4), round(before[2], 4)))
    say(f"     [drag] after={tuple(round(value, 4) for value in after)}")
    check("VS-12 the drag guide is gone after the release",
          _guide_empty(), True)
    later(0.3, press_escape)


def _guide_empty() -> bool:
    from pdt_viewer_state.framework.guide import Guide

    collected = Guide()
    CTX["state"].draw_guide(collected)
    return collected.is_empty()


# --------------------------------------------------------------------- Esc / end
def press_escape() -> None:
    window = CTX["window"]
    point = CTX["press"]
    window.event_simulate(type="ESC", value="PRESS",
                          x=int(point[0]), y=int(point[1]))
    later(0.5, check_escape)


def check_escape() -> None:
    from pdt_viewer_state import session

    check("VS-12 Esc ends the session", session.is_active(), False)
    check("VS-12 ... and leaves no modal operator behind",
          len(CTX["window"].modal_operators), 0)
    after = tuple(round(value, 4) for value in CTX["node"].inputs["Translation"].default_value)
    check_true("VS-8 ending the session keeps the edited socket value",
               CTX.get("before") is not None
               and after != tuple(round(value, 4) for value in CTX["before"]),
               f"before={tuple(CTX['before'])}, after={after}")
    report_and_quit()


try:
    bpy.app.timers.register(boot, first_interval=0.6)
except Exception:  # noqa: BLE001 - no window at all (headless invocation)
    traceback.print_exc()
    print("GUI_TEST_RESULT: FAIL (no window; run with --enable-event-simulate on a desktop)",
          flush=True)
