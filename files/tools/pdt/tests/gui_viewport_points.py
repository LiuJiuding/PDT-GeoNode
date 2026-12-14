"""PTS-3..PTS-12: the viewport points overlay, measured as pixels in a real window.

    blender.exe --enable-event-simulate --factory-startup \
        --python tools/pdt/tests/gui_viewport_points.py

The drawing cannot be exercised headless, so the acceptance criteria of
`tools/pdt/spec/viewport_points.md` are counted from screenshots of the 3D viewport. Every
measurement is a difference between two renders of the same scene (same camera, same theme,
only the overlay state differs), so it does not depend on the view transform or on the
background:

  PTS-3  Point Size changes how many pixels a point covers
  PTS-4  Solid: points behind a surface are not drawn (an occluder cube, and the object's own
         back side on a turned closed cube)
  PTS-5  Wireframe: the back side points are drawn too
  PTS-6  the number is the point's index (a 2 digit index draws about twice the glyph pixels)
  PTS-7  numbers behind the occluder are not drawn
  PTS-8  Point Numbers works with Points switched off
  PTS-9  Point Cull Distance removes the points outside the radius
  PTS-10 nothing is added in Edit Mode
  PTS-12 above 10,000 points the points stay and the numbers do not

Prints `GUI_TEST_RESULT: PASS|FAIL` for `run_tests.ps1 -Gui`, plus one screenshot per state in
`bin/Release/viewport_points_shots`.
"""

from __future__ import annotations

import math
import os
import sys

import bpy
import mathutils

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import _gui_shot  # noqa: E402

SHOTS = os.environ.get("PDT_VIEWPORT_POINTS_SHOTS") or os.path.join(
    os.path.dirname(bpy.app.binary_path), "viewport_points_shots")

CHECKS = 0
FAILURES: list[str] = []
NOISE_FLOOR = 0
WINDOW = None
AREA = None
REGION = None


def check(label, actual, expected):
    global CHECKS
    CHECKS += 1
    ok = actual == expected
    print(f"{'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {actual!r}, want {expected!r}"),
          flush=True)
    if not ok:
        FAILURES.append(label)


def check_ge(label, actual, minimum):
    global CHECKS
    CHECKS += 1
    ok = actual >= minimum
    print(f"{'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {actual!r}, want >= {minimum!r}"),
          flush=True)
    if not ok:
        FAILURES.append(label)


def check_le(label, actual, maximum):
    global CHECKS
    CHECKS += 1
    ok = actual <= maximum
    print(f"{'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {actual!r}, want <= {maximum!r}"),
          flush=True)
    if not ok:
        FAILURES.append(label)


# --------------------------------------------------------------------------------------
# window / viewport
# --------------------------------------------------------------------------------------

def find_view3d():
    global WINDOW, AREA, REGION
    window = bpy.context.window_manager.windows[0]
    for area in window.screen.areas:
        if area.type == "VIEW_3D":
            region = next(r for r in area.regions if r.type == "WINDOW")
            WINDOW, AREA, REGION = window, area, region
            return True
    return False


def space():
    return AREA.spaces.active


def set_view(shading="SOLID", perspective="ORTHO", distance=11.0):
    sp = space()
    sp.shading.type = shading
    r3d = sp.region_3d
    r3d.view_perspective = perspective
    r3d.view_rotation = mathutils.Euler((math.radians(90.0), 0.0, 0.0), "XYZ").to_quaternion()
    r3d.view_location = (0.0, 0.0, 0.0)
    r3d.view_distance = distance


def overlay_state(show_points, show_numbers, size=6.0, cull=0.0):
    ov = space().overlay
    ov.show_overlays = True
    ov.show_points = show_points
    ov.show_point_numbers = show_numbers
    ov.point_size = size
    ov.point_cull_distance = cull


# --------------------------------------------------------------------------------------
# scene
# --------------------------------------------------------------------------------------

def _ops_override():
    return bpy.context.temp_override(window=WINDOW, area=AREA, region=REGION)


def wipe():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    for mesh in list(bpy.data.meshes):
        bpy.data.meshes.remove(mesh)


def add_grid(x=7, y=5, size=6.0):
    with _ops_override():
        bpy.ops.mesh.primitive_grid_add(x_subdivisions=x,
                                        y_subdivisions=y,
                                        size=size,
                                        rotation=(math.radians(90.0), 0.0, 0.0))
    obj = bpy.context.object
    obj.name = "PointsTest"
    return obj


def add_cube(location, size):
    with _ops_override():
        bpy.ops.mesh.primitive_cube_add(size=size, location=location)
    return bpy.context.object


def add_closed_cube():
    """A subdivided cube: 98 points on 6 faces, only the ones on the visible faces stay.

    Enough points that a 4:1 solid/wireframe difference is measurable (a plain cube has 8
    corners and half of them sit on the silhouette, where the per-point visibility rule is
    lenient by design).
    """
    import bmesh

    mesh = bpy.data.meshes.new("CubeGrid")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=3.2)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=7, use_grid_fill=True)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new("PointsTest", mesh)
    bpy.context.scene.collection.objects.link(obj)
    # Turned so the back faces' points project to different screen positions than the front ones.
    obj.rotation_euler = (0.35, 0.0, 0.5)
    return obj


def add_index_line(count, visible_index):
    """A mesh of `count` vertices: only `visible_index` is in front of the camera.

    Used by PTS-6: the glyph pixels of a 2 digit index must be about twice those of a 1 digit
    one, which only holds if the drawn text really is the index.
    """
    mesh = bpy.data.meshes.new("IndexLine")
    verts = [(0.0, 0.0, -1000.0)] * count
    verts[visible_index] = (0.0, 0.0, 0.0)
    mesh.from_pydata([tuple(v) for v in verts], [], [])
    mesh.update()
    obj = bpy.data.objects.new("PointsTest", mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def finish_scene(active):
    with _ops_override():
        bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = active
    active.select_set(True)
    bpy.context.scene.render.engine = "BLENDER_WORKBENCH"
    bpy.context.scene.display.viewport_aa = "OFF"
    space().overlay.show_ortho_grid = False


# --------------------------------------------------------------------------------------
# capture
# --------------------------------------------------------------------------------------

def image_rgb(path):
    import numpy as np

    image = bpy.data.images.load(path, check_existing=False)
    image.colorspace_settings.name = "Non-Color"
    image.reload()
    width, height = image.size
    pixels = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    rgb = pixels.reshape(height, width, 4)[:, :, :3].copy()
    bpy.data.images.remove(image)
    return rgb


def render(name):
    bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=3)
    # The capture helper owns the extension (PNG is broken on this build; it falls back to
    # BMP), so the path it returns is what `image_rgb` must load.
    path = _gui_shot.capture(os.path.join(SHOTS, f"{name}.png"), AREA)["imagePath"]
    return image_rgb(path)


def diff(a, b, threshold=0.02):
    import numpy as np

    return np.abs(a - b).max(axis=2) > threshold


def count(mask):
    return int(mask.sum())


def count_region(mask, x0, x1):
    width = mask.shape[1]
    return int(mask[:, int(width * x0):int(width * x1)].sum())


def shot(name, points, numbers, size=6.0, cull=0.0):
    """Render one overlay state and return its pixels."""
    overlay_state(points, numbers, size, cull)
    return render(name)


# --------------------------------------------------------------------------------------
# phases
# --------------------------------------------------------------------------------------

def phase_occluder():
    """PTS-4 / PTS-6 / PTS-7 / PTS-8: an opaque cube over the left half of a grid."""
    print("[phase] occluder cube", flush=True)
    wipe()
    grid = add_grid()
    cube = add_cube((-3.5, -1.6, 0.0), 6.4)
    finish_scene(grid)
    set_view("SOLID", "ORTHO", 11.0)

    off = shot("occ_off", False, False)
    points = shot("occ_points", True, False)
    points_mask = diff(off, points)
    points_px = count(points_mask)
    left = count_region(points_mask, 0.0, 0.35)
    right = count_region(points_mask, 0.35, 1.0)
    print(f"  points={points_px} left={left} right={right}", flush=True)
    check_ge("PTS-4 points are drawn in Solid", points_px, 300)
    check_ge("PTS-4 the right half (not behind the cube) draws points", right, 200)
    check_le("PTS-4 the left half (behind the cube) draws almost nothing", left, max(60, right // 10))

    cube.hide_viewport = True
    unoccluded = count(diff(off, render("occ_points_nocube")))
    cube.hide_viewport = False
    print(f"  points without the cube={unoccluded}", flush=True)
    check_ge("PTS-4 hiding the occluder reveals more points", unoccluded - points_px, 300)

    numbers = shot("occ_numbers", True, True)
    number_mask = diff(points, numbers)
    numbers_left = count_region(number_mask, 0.0, 0.35)
    print(f"  numbers={count(number_mask)} left={numbers_left}", flush=True)
    check_ge("PTS-6 numbers are drawn", count(number_mask), 150)
    check_le("PTS-7 numbers behind the cube are not drawn (left side)",
             numbers_left, max(60, NOISE_FLOOR * 4))

    only_numbers = count(diff(off, shot("occ_numbers_only", False, True)))
    check_ge("PTS-8 Point Numbers works with Points switched off", only_numbers, 100)


def phase_wireframe_and_size():
    """PTS-5 on a plane (all points visible in both modes) and PTS-3."""
    print("[phase] size / wireframe", flush=True)
    set_view("SOLID", "ORTHO", 11.0)
    off = shot("size_off", False, False, size=4.0)
    small = count(diff(off, shot("size_4", True, False, size=4.0)))
    big = count(diff(off, shot("size_14", True, False, size=14.0)))
    print(f"  size4={small} size14={big}", flush=True)
    check_ge("PTS-3 a 14 px point covers more pixels than a 4 px one", big, int(small * 2.0))

    set_view("WIREFRAME", "ORTHO", 11.0)
    woff = shot("wire_off", False, False, size=4.0)
    wire = count(diff(woff, shot("wire_points", True, False, size=4.0)))
    print(f"  solid={small} wireframe={wire}", flush=True)
    check_ge("PTS-5 wireframe shows the points the cube hides (wireframe > solid)",
             wire, int(small * 1.3))
    set_view("SOLID", "ORTHO", 11.0)


def phase_self_occlusion():
    """PTS-4/PTS-5 on the object's own back side (a turned closed cube, no other object)."""
    print("[phase] sphere self occlusion", flush=True)
    wipe()
    closed = add_closed_cube()
    finish_scene(closed)
    # Measured through the labels: each visible corner has one, they are ~50 px each and are
    # culled per point, so 4 labels vs 8 labels is a much cleaner signal than dot pixels.
    set_view("SOLID", "ORTHO", 8.0)
    soff = shot("cube_off", True, False)
    solid = count(diff(soff, shot("cube_solid", True, True)))
    set_view("WIREFRAME", "ORTHO", 8.0)
    woff = shot("cube_wire_off", True, False)
    wire = count(diff(woff, shot("cube_wire", True, True)))
    print(f"  labels solid={solid} wireframe={wire}", flush=True)
    check_ge("PTS-4 a closed cube hides its own back faces (wireframe > solid)",
             wire, int(solid * 1.8))
    set_view("SOLID", "ORTHO", 8.0)


def phase_cull():
    """PTS-9: only the points within the distance are drawn."""
    print("[phase] cull distance", flush=True)
    wipe()
    grid = add_grid(x=40, y=40, size=6.0)
    finish_scene(grid)
    set_view("SOLID", "PERSP", 8.0)
    off = shot("cull_off", False, False, size=4.0, cull=0.0)
    full = count(diff(off, shot("cull_full", True, False, size=4.0, cull=0.0)))
    culled = count(diff(off, shot("cull_8_35", True, False, size=4.0, cull=8.35)))
    print(f"  full={full} culled={culled}", flush=True)
    check_ge("PTS-9 points are drawn at all", full, 500)
    check("PTS-9 a cull radius removes points (culled < 80% of full)", culled * 100 < full * 80, True)
    check_ge("PTS-9 the points inside the radius are still drawn", culled, 300)


def phase_number_budget():
    """PTS-12: above 10,000 points the numbers are suppressed, the points are not."""
    print("[phase] number budget", flush=True)
    wipe()
    grid = add_grid(x=120, y=120, size=6.0)
    finish_scene(grid)
    set_view("SOLID", "ORTHO", 11.0)
    off = shot("budget_off", False, False, size=3.0)
    points = count(diff(off, shot("budget_points", True, False, size=3.0)))
    with_numbers = count(diff(off, shot("budget_numbers", True, True, size=3.0)))
    print(f"  points={points} with_numbers={with_numbers}", flush=True)
    check_ge("PTS-12 the points are still drawn over the budget", points, 2000)
    # The only permitted addition over the budget is the one line note, not 14k glyphs.
    check_le("PTS-12 the numbers are not drawn over the 10,000 budget (only the note)",
             with_numbers - points, 3000)


def phase_edit_mode():
    """PTS-10: no overlay in Edit Mode."""
    print("[phase] edit mode", flush=True)
    wipe()
    grid = add_grid()
    finish_scene(grid)
    set_view("SOLID", "ORTHO", 11.0)

    off = shot("edit_object_off", False, False)
    drawn = count(diff(off, shot("edit_object_on", True, True)))
    check_ge("PTS-10 the overlay draws in object mode (control)", drawn, 200)

    with _ops_override():
        bpy.ops.object.mode_set(mode="EDIT")
    edit_off = shot("edit_off", False, False)
    edit_drawn = count(diff(edit_off, shot("edit_on", True, True)))
    with _ops_override():
        bpy.ops.object.mode_set(mode="OBJECT")
    print(f"  object={drawn} edit={edit_drawn}", flush=True)
    check_le("PTS-10 the overlay adds nothing in Edit Mode", edit_drawn, max(150, NOISE_FLOOR * 4))


def phase_number_content():
    """PTS-6: the number is the index - a 2 digit index draws about twice the glyph pixels."""
    print("[phase] number content", flush=True)
    results = {}
    for visible_index, name in ((5, "one_digit"), (47, "two_digits")):
        wipe()
        obj = add_index_line(count=48, visible_index=visible_index)
        finish_scene(obj)
        set_view("SOLID", "ORTHO", 4.0)
        off = shot(f"content_{name}_off", True, False)
        on = shot(f"content_{name}_on", True, True)
        results[name] = count(diff(off, on))
    print(f"  one_digit={results['one_digit']} two_digits={results['two_digits']}", flush=True)
    check_ge("PTS-6 a single number is drawn", results["one_digit"], 15)
    check_ge("PTS-6 a 2 digit index draws more glyph pixels than a 1 digit one",
             results["two_digits"], int(results["one_digit"] * 1.5))


def measure_noise():
    global NOISE_FLOOR
    overlay_state(True, True)
    NOISE_FLOOR = count(diff(render("noise_a"), render("noise_b")))
    print(f"  noise floor: {NOISE_FLOOR} px", flush=True)


def main():
    os.makedirs(SHOTS, exist_ok=True)
    if not find_view3d():
        print("GUI_TEST_RESULT: FAIL (no 3D viewport)", flush=True)
        bpy.ops.wm.quit_blender()
        return

    try:
        measure_noise()
        phase_occluder()
        phase_wireframe_and_size()
        phase_self_occlusion()
        phase_cull()
        phase_number_budget()
        phase_edit_mode()
        phase_number_content()
    except Exception:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        FAILURES.append("exception")

    passed = CHECKS - len(FAILURES)
    print(f"GUI_TEST_RESULT: {'PASS' if not FAILURES else 'FAIL'} ({passed}/{CHECKS} checks)", flush=True)
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES), flush=True)
    bpy.ops.wm.quit_blender()


#: A green run of this test is **9 s** (measured 2026-11-12, all 19 checks), so 120 s is
#: already 13x the honest cost: the cap is there to turn a *blocked* capture into a verdict,
#: not to tolerate a slow one.
WATCHDOG_SECONDS = 120.0


def _watchdog():
    """Unconditional quit, so a capture that blocks cannot hang `run_tests.ps1 -Gui`.

    Measured 2026-11-12: with the first capture failing, this test kept its process alive -
    the gate sat there for 23 minutes with 691 s of CPU and no verdict at all. The other GUI
    tests register this before anything else for the same reason (`docs/机器与会话.md`:
    "真窗口探针必须有看门狗"), and they keep the same order of magnitude (MMB 120 s for a 2 s
    run, the overlay 120 s for a 19 s run).
    """
    print(f"GUI_TEST_RESULT: FAIL (watchdog: the test did not finish in {WATCHDOG_SECONDS:.0f} s)",
          flush=True)
    print("  failed: watchdog timeout", flush=True)
    try:
        bpy.ops.wm.quit_blender()
    except Exception:  # noqa: BLE001
        pass
    return None


if __name__ == "__main__":
    bpy.app.timers.register(_watchdog, first_interval=WATCHDOG_SECONDS)
    main()
