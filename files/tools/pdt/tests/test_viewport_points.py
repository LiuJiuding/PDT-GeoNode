"""PTS-1..PTS-12: the viewport points overlay's settings (headless half).

    blender.exe -b --factory-startup --python-exit-code 1 --python tools/pdt/tests/test_viewport_points.py

What a headless run can check: the four overlay properties exist, their defaults and hard ranges
match `tools/pdt/spec/viewport_points.md` (PTS-3, PTS-8, PTS-9), the two switches are independent
and off by default, and the values survive a save/load round trip (that is what proves the DNA
fields are really wired and that an old file migration leaves sane values).

The drawing itself needs a real viewport: occlusion, the numbers and the budgets are counted as
pixels in `tests/gui_viewport_points.py`.
"""

from __future__ import annotations

import os

import bpy

CHECKS = 0
FAILURES: list[str] = []


def scratch_dir():
    """Where the round trip writes its file.

    Not the system temp dir: the dsh file sandbox denies writes there. Next to the running binary
    is writable and stays outside the git checkout.
    """
    override = os.environ.get("PDT_VIEWPORT_POINTS_SCRATCH")
    if override:
        return override
    return os.path.join(os.path.dirname(bpy.app.binary_path), "viewport_points_scratch")


def check(label, actual, expected):
    global CHECKS
    CHECKS += 1
    ok = actual == expected
    print(f"{'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {actual!r}, want {expected!r}"))
    if not ok:
        FAILURES.append(label)


def check_true(label, value):
    check(label, bool(value), True)


def check_close(label, actual, expected, eps=1.0e-6):
    global CHECKS
    CHECKS += 1
    ok = abs(float(actual) - float(expected)) <= eps
    print(f"{'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {actual!r}, want {expected!r}"))
    if not ok:
        FAILURES.append(label)


def view3d_overlays():
    """Background mode has no window, but the startup file's screens are still loaded."""
    return [space.overlay
            for screen in bpy.data.screens
            for area in screen.areas
            for space in area.spaces
            if space.type == "VIEW_3D"]


def main():
    overlays = view3d_overlays()
    check("a viewport overlay is reachable headless (test premise)", len(overlays) > 0, True)
    if not overlays:
        return
    overlay = overlays[0]

    # A stale binary (built before this feature) must fail with a readable line, not a traceback.
    if not hasattr(overlay, "show_points"):
        check("the built blender carries the new overlay properties "
              "(run tools/pdt/build_dev.ps1 -Target install)", False, True)
        return

    props = bpy.types.View3DOverlay.bl_rna.properties

    # PTS-8: two independent switches, both off by default (PTS-1 does nothing until asked).
    check("PTS-8 show_points exists", hasattr(overlay, "show_points"), True)
    check("PTS-8 show_point_numbers exists", hasattr(overlay, "show_point_numbers"), True)
    check("PTS-8 show_points defaults to off", bool(overlay.show_points), False)
    check("PTS-8 show_point_numbers defaults to off", bool(overlay.show_point_numbers), False)

    # PTS-3: the size is a pixel diameter between 1 and 20, 4 by default.
    check("PTS-3 point_size exists", hasattr(overlay, "point_size"), True)
    check_close("PTS-3 point_size default is 4 px", overlay.point_size, 4.0)
    check_close("PTS-3 point_size hard min is 1 px", props["point_size"].hard_min, 1.0)
    check_close("PTS-3 point_size hard max is 20 px", props["point_size"].hard_max, 20.0)

    # PTS-9: culling is off by default, and negative distances are rejected.
    check("PTS-9 point_cull_distance exists", hasattr(overlay, "point_cull_distance"), True)
    check_close("PTS-9 point_cull_distance default is 0 (no culling)", overlay.point_cull_distance, 0.0)
    check_close("PTS-9 point_cull_distance hard min is 0", props["point_cull_distance"].hard_min, 0.0)

    # The switches are independent: either can be flipped without touching the other.
    overlay.show_points = True
    check("PTS-8 numbers stay off when only points are switched on",
          bool(overlay.show_point_numbers), False)
    overlay.show_points = False
    overlay.show_point_numbers = True
    check("PTS-8 points stay off when only numbers are switched on",
          bool(overlay.show_points), False)
    overlay.show_point_numbers = False

    # Persistence: the DNA fields really are the storage of these settings.
    os.makedirs(scratch_dir(), exist_ok=True)
    path = os.path.join(scratch_dir(), "viewport_points_roundtrip.blend")
    overlay.show_points = True
    overlay.show_point_numbers = True
    overlay.point_size = 13.5
    overlay.point_cull_distance = 7.25
    bpy.ops.wm.save_as_mainfile(filepath=path)

    bpy.ops.wm.open_mainfile(filepath=path)
    reloaded = view3d_overlays()[0]
    check("round trip keeps show_points", bool(reloaded.show_points), True)
    check("round trip keeps show_point_numbers", bool(reloaded.show_point_numbers), True)
    check_close("round trip keeps point_size", reloaded.point_size, 13.5)
    check_close("round trip keeps point_cull_distance", reloaded.point_cull_distance, 7.25)

    # Reset so a following run starts from the documented defaults.
    reloaded.show_points = False
    reloaded.show_point_numbers = False
    reloaded.point_size = 4.0
    reloaded.point_cull_distance = 0.0

    print(f"VIEWPORT_POINTS_HEADLESS: {CHECKS - len(FAILURES)}/{CHECKS} checks passed", flush=True)
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES), flush=True)


main()
if FAILURES:
    raise SystemExit(1)
