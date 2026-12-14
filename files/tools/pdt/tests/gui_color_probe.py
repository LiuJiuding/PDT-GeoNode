"""GUI test for the viewport colour picker (`view3d.color_probe`).

    blender.exe --factory-startup --enable-event-simulate --python tools/pdt/tests/gui_color_probe.py

The operator reads the pixel from the region's own `GPUViewport` colour texture and draws the
image editor's bar (`ED_image_draw_info`), so a real window is the only place it exists. Measured
against a known emission:

  CP-1  the operator runs, samples, and reports the emission's scene linear value (0.18)
  CP-2  the display value is the view transform's (AgX) and differs from the linear one
  CP-3  the readout bar is really drawn: the bottom strip of a window capture changes
  CP-4  **Cycles**: the same pixel reads the same orange. This is the regression the C++ read
        exists for - Cycles' viewport render is asynchronous, so every offscreen read returned
        0,0,0 (`qa/color_probe/probe_black.py`)
  CP-5  the modal ends on a left-click release
  CP-6  `Ctrl+Shift+X` is registered in the addon keyconfig (one item, not in the user's keyconfig)

Everything the test needs to see is in `wm["pdt_color_probe"]` (`ok`, `x`, `y`, `linear_r/g/b`,
`display_r/g/b`), mirrored there by the operator; the bar itself is checked as pixels.

Prints `GUI_TEST_RESULT: PASS|FAIL` for `run_tests.ps1 -Gui`, screenshots in
`bin/Release/color_probe_shots`.
"""

from __future__ import annotations

import math
import os
import sys
import time
import traceback

import bpy
import mathutils

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
sys.path.insert(0, bpy.utils.resource_path("SYSTEM") + "/scripts/addons_core")

import pdt_color_probe as pdt  # noqa: E402
from pdt_color_probe import keymap as pdt_keymap  # noqa: E402

SHOTS = os.environ.get("PDT_COLOR_PROBE_SHOTS") or os.path.join(
    os.path.dirname(bpy.app.binary_path), "color_probe_shots")

WINDOW = None
AREA = None
REGION = None
CENTER = (0, 0)
CHECKS = 0
FAILURES: list[str] = []
STATE: dict[str, object] = {}
CAPTURES: dict[str, tuple] = {}


# ----------------------------------------------------------------------------- reporting
def say(line: str) -> None:
    print(line, flush=True)
    try:
        with open(_log_path(), "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:  # noqa: BLE001 - the log is a convenience
        pass


def _log_path() -> str:
    return os.path.join(HERE, "_gui_color_probe.txt")


def check(label, actual, expected):
    global CHECKS
    CHECKS += 1
    ok = actual == expected
    say(f"{'OK  ' if ok else 'FAIL'} {label}: {actual!r}" + ("" if ok else f"   want {expected!r}"))
    if not ok:
        FAILURES.append(label)


def check_close(label, actual, expected, tolerance):
    global CHECKS
    CHECKS += 1
    ok = abs(float(actual) - float(expected)) <= float(tolerance)
    say(f"{'OK  ' if ok else 'FAIL'} {label}: {float(actual):.5f}"
        + ("" if ok else f"   want {float(expected):.5f} +-{tolerance}"))
    if not ok:
        FAILURES.append(label)


def check_ge(label, actual, minimum):
    global CHECKS
    CHECKS += 1
    ok = actual >= minimum
    say(f"{'OK  ' if ok else 'FAIL'} {label}: {actual!r}" + ("" if ok else f"   want >= {minimum!r}"))
    if not ok:
        FAILURES.append(label)


# ------------------------------------------------------------------------------- scene
def find_view3d():
    global WINDOW, AREA, REGION
    window = bpy.context.window_manager.windows[0]
    for area in window.screen.areas:
        if area.type == "VIEW_3D":
            region = next(r for r in area.regions if r.type == "WINDOW")
            WINDOW, AREA, REGION = window, area, region
            return True
    return False


def build_scene():
    global CENTER
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.cycles.samples = 8
    scene.cycles.device = "CPU"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.0
    scene.view_settings.gamma = 1.0
    scene.display_settings.display_device = "sRGB"

    # A flat emission of exactly 0.18 linear, big enough to fill the middle of the view.
    bpy.ops.mesh.primitive_plane_add(size=8.0, location=(0.0, 0.0, 0.0))
    plane = bpy.context.active_object
    plane.rotation_euler = (math.radians(90.0), 0.0, 0.0)  # normal -Y: faces the front view
    material = bpy.data.materials.new("probe_emission")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    for node in list(nodes):
        nodes.remove(node)
    emission = nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (0.18, 0.18, 0.18, 1.0)
    emission.inputs["Strength"].default_value = 1.0
    output = nodes.new("ShaderNodeOutputMaterial")
    material.node_tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
    plane.data.materials.append(material)

    space = AREA.spaces.active
    space.shading.type = "RENDERED"
    space.shading.use_scene_world = False
    space.shading.use_scene_lights = False
    space.overlay.show_overlays = False
    with bpy.context.temp_override(window=WINDOW, area=AREA, region=REGION, space_data=space):
        bpy.ops.view3d.view_axis(type="FRONT", align_active=False)
    space.region_3d.view_location = (0.0, 0.0, 0.0)
    space.region_3d.view_distance = 8.0
    bpy.context.view_layer.update()
    CENTER = (REGION.width // 2, REGION.height // 2)


# ---------------------------------------------------------------------------- the tool
def probe_props():
    try:
        return dict(bpy.context.window_manager["pdt_color_probe"])
    except Exception:  # noqa: BLE001 - never sampled
        return None


def invoke_probe():
    with bpy.context.temp_override(window=WINDOW, area=AREA, region=REGION,
                                   space_data=AREA.spaces.active):
        result = bpy.ops.view3d.color_probe("INVOKE_DEFAULT")
    return result


def move_cursor(point=None):
    x, y = point or CENTER
    WINDOW.event_simulate(type="MOUSEMOVE", value="NOTHING",
                          x=REGION.x + int(x), y=REGION.y + int(y))


def click_release():
    x, y = CENTER
    WINDOW.event_simulate(type="LEFTMOUSE", value="RELEASE",
                          x=REGION.x + int(x), y=REGION.y + int(y))


def modals():
    return [op.bl_idname for op in WINDOW.modal_operators]


# -------------------------------------------------------------------------- capturing
def capture(name):
    import numpy as np

    os.makedirs(SHOTS, exist_ok=True)
    path = os.path.join(SHOTS, name + ".png")
    try:
        with bpy.context.temp_override(window=WINDOW, area=AREA):
            bpy.ops.screen.screenshot_area(filepath=path)
    except Exception as exc:  # noqa: BLE001
        say(f"     [{name}] screenshot_area failed: {type(exc).__name__}: {exc}")
        return None
    image = bpy.data.images.load(path, check_existing=False)
    try:
        width, height = image.size
        if width <= 8 or height <= 8:
            return None
        pixels = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        return path, pixels.reshape(height, width, 4)
    finally:
        bpy.data.images.remove(image)


def box_diff(before, during, x0, y0, x1, y1):
    import numpy as np

    height = min(before.shape[0], during.shape[0])
    width = min(before.shape[1], during.shape[1])
    y0, y1 = max(0, y0), min(height, y1)
    x0, x1 = max(0, x0), min(width, x1)
    diff = np.abs(before[y0:y1, x0:x1, :3] - during[y0:y1, x0:x1, :3])
    return int((diff.max(axis=2) > 0.02).sum())


# ------------------------------------------------------------------------------ steps
def step_dismiss_splash():
    center = (REGION.x + REGION.width // 2, REGION.y + REGION.height // 2)
    WINDOW.event_simulate(type="ESC", value="PRESS", x=center[0], y=center[1])
    WINDOW.event_simulate(type="ESC", value="RELEASE", x=center[0], y=center[1])


def step_keymap():
    items = []
    for keyconfig_name in ("addon", "user"):
        keyconfig = getattr(bpy.context.window_manager.keyconfigs, keyconfig_name, None)
        if keyconfig is None:
            continue
        for km in keyconfig.keymaps:
            for item in km.keymap_items:
                if item.idname == pdt_keymap.OPERATOR_IDNAME:
                    items.append((keyconfig_name, item.type, bool(item.ctrl), bool(item.shift),
                                  bool(item.active), km.name, km.space_type))
    say(f"     keymap items: {items}")
    check("CP-6 the shortcut is bound in the addon keyconfig",
          any(entry[0] == "addon" and entry[1] == "X" and entry[2] and entry[3] and entry[4]
              for entry in items), True)
    check("CP-6 the user keyconfig sees the merged item",
          any(entry[0] == "user" for entry in items), True)
    check("CP-6 binding_is_active", pdt_keymap.binding_is_active(), True)
    check("CP-6 the operator exists", "color_probe" in dir(bpy.ops.view3d), True)


def step_capture_before():
    result = capture("cp_before")
    if result is not None:
        CAPTURES["before"] = result
        say(f"     [CP-3] captured before: {result[1].shape}")


def step_eevee():
    bpy.context.scene.render.engine = "BLENDER_EEVEE"
    bpy.context.view_layer.update()
    say("     engine -> EEVEE")


def step_start_eevee():
    result = invoke_probe()
    say(f"     [CP-1] invoke -> {result}, modals={modals()}")
    check("CP-5 the modal picker is running", modals(), ["VIEW3D_OT_color_probe"])
    move_cursor()


def step_check_eevee():
    data = probe_props()
    say(f"     [CP-1] EEVEE sample: {data}")
    if not data or not data.get("ok"):
        FAILURES.append("CP-1 no sample")
        say("FAIL CP-1 the operator produced no sample")
        return
    check("CP-1 the sample is at the cursor", (data["x"], data["y"]), CENTER)
    check_close("CP-1 linear R of the 0.18 emission", data["linear_r"], 0.18, 0.003)
    check_close("CP-1 linear G of the 0.18 emission", data["linear_g"], 0.18, 0.003)
    check_close("CP-1 linear B of the 0.18 emission", data["linear_b"], 0.18, 0.003)
    # Blender's own inspector value for AgX(0.18) is 0.46124 (qa/color_probe/probe_ocio3.py).
    check_close("CP-2 the display value is AgX(0.18)", data["display_r"], 0.4612, 0.004)
    check("CP-2 display differs from linear", abs(data["display_r"] - data["linear_r"]) > 0.1, True)
    STATE["eevee"] = data


def step_capture_bar():
    result = capture("cp_bar")
    if result is not None:
        CAPTURES["bar"] = result
        say(f"     [CP-3] captured during: {result[1].shape}")


def step_check_bar():
    before, during = CAPTURES.get("before"), CAPTURES.get("bar")
    if before is None or during is None:
        FAILURES.append("CP-3 no window capture")
        say("FAIL CP-3 no window capture - the bar cannot be asserted")
        return
    changed = box_diff(before[1], during[1], 0, 0, 1400, 40)
    say(f"     [CP-3] changed pixels in the bottom strip: {changed}")
    check_ge("CP-3 the readout bar is drawn", changed, 500)


def step_stop():
    click_release()


def step_check_stopped():
    check("CP-5 a left click ends the modal", modals(), [])


def step_cycles():
    bpy.context.scene.render.engine = "CYCLES"
    bpy.context.view_layer.update()
    say("     engine -> CYCLES")


def step_start_cycles():
    result = invoke_probe()
    say(f"     [CP-4] invoke -> {result}, modals={modals()}")
    move_cursor()


def step_check_cycles():
    """Cycles renders asynchronously: retry across ticks until the viewport has pixels."""
    data = probe_props()
    tries = int(STATE.get("cycles_tries", 0))
    STATE["cycles_tries"] = tries + 1
    say(f"     [CP-4] CYCLES sample #{tries}: {data}")
    if data and data.get("ok") and float(data.get("linear_r", 0.0)) > 0.05:
        check_close("CP-4 Cycles reads the same 0.18 emission", data["linear_r"], 0.18, 0.01)
        check("CP-4 the modal is still running", modals(), ["VIEW3D_OT_color_probe"])
        click_release()
        return True
    if tries >= 8:
        FAILURES.append("CP-4 cycles never produced the emission")
        say("FAIL CP-4 Cycles never produced a non-black sample")
        return True
    return False


def report():
    say(f"\n{CHECKS} checks, {len(FAILURES)} failure(s)")
    for label in FAILURES:
        say(f"  failed: {label}")
    say("GUI_TEST_RESULT: " + ("PASS" if not FAILURES else "FAIL"))
    bpy.ops.wm.quit_blender()


# ------------------------------------------------------------------------- the schedule
def main():
    os.makedirs(SHOTS, exist_ok=True)
    open(_log_path(), "w", encoding="utf-8").close()
    say(f"== gui_color_probe: {bpy.app.version_string} ==")
    pdt.register_once()
    try:
        bpy.context.preferences.view.show_splash = False
    except Exception:  # noqa: BLE001
        pass
    if not find_view3d():
        say("GUI_TEST_RESULT: FAIL (no 3D viewport)")
        bpy.ops.wm.quit_blender()
        return
    build_scene()

    steps = [
        (0.8, step_dismiss_splash),
        (0.4, step_keymap),
        (0.2, step_eevee),
        (0.5, step_capture_before),
        (0.2, step_start_eevee),
        (0.6, step_check_eevee),
        (0.1, step_capture_bar),
        (0.5, step_check_bar),
        (0.1, step_stop),
        (0.5, step_check_stopped),
        (0.2, step_cycles),
        (1.5, step_start_cycles),
        (0.8, step_check_cycles),
        (0.8, step_check_cycles),
        (0.8, step_check_cycles),
        (0.8, step_check_cycles),
        (0.8, step_check_cycles),
        (0.8, step_check_cycles),
        (0.8, step_check_cycles),
        (0.8, step_check_cycles),
        (0.8, step_check_cycles),
        (0.2, report),
    ]
    state = {"index": 0, "next": time.monotonic() + steps[0][0]}

    def tick():
        now = time.monotonic()
        if now < state["next"]:
            return 0.02
        index = state["index"]
        if index >= len(steps):
            return None
        state["index"] = index + 1
        _, function = steps[index]
        stop_after = False
        try:
            stop_after = function() is True
        except Exception:  # noqa: BLE001 - one broken step must not hide the others
            say(f"EXCEPTION in {function.__name__}:\n{traceback.format_exc()}")
            FAILURES.append(function.__name__)
        if stop_after:
            # Skip the remaining retries of the Cycles poll.
            state["index"] = len(steps) - 1
        if state["index"] < len(steps):
            state["next"] = time.monotonic() + steps[state["index"]][0]
        return 0.02

    def watchdog():
        say("GUI_TEST_RESULT: FAIL (watchdog)")
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(tick, first_interval=0.5)
    bpy.app.timers.register(watchdog, first_interval=150.0)


main()
