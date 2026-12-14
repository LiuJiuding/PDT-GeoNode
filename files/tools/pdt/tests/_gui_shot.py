# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Viewport captures for the pixel GUI tests, without trusting the window.

Two separate traps were hit here on 2026-11-12, and both had to be fixed before a pixel test
could pass at all:

1. **PNG writing was broken by a missing LFS blob**, not by the screenshot code.
   `Image.save()`, `save_render()` and `screen.screenshot_area()` all failed with
   `ICC profile too short / No IDATs written into file`, leaving 49-byte files, while
   JPEG/BMP/TGA/EXR wrote fine and the official 5.2.1 build wrote PNG from the same script.
   The cause: this checkout had a 128-byte git-lfs **pointer** at
   `release/datafiles/colormanagement/icc/srgb_rec709_display.icc` instead of the 480-byte
   profile, so Blender embedded pointer text as the ICC profile into every PNG. Fixed with
   `git lfs pull --include release/datafiles/colormanagement/icc/srgb_rec709_display.icc` plus
   a copy into `<build>/bin/Release/5.3/datafiles/colormanagement/icc/` - which fixed the
   build *and* the user's own "Save Image" (measured: `ret=['FINISHED']`, 631 KB PNG).

2. **Neither window capture returns a live frame here.** With the desktop session
   disconnected the window is not recomposited: `screen.screenshot_area()` gave the start-up
   picture four times in a row (the cube's material changed red -> blue -> green changed
   nothing), and the dsh-blender plugin's PrintWindow capture gave the same frozen frame.

So `capture()` draws the viewport **offscreen** with `bpy.ops.render.opengl(view_context=True)`
and saves `Render Result` - that follows the scene, includes the overlay engine's own drawing
(points on/off = 405 px apart) and does not care about the window. Blender's own
`screenshot_area()` is the second choice and the plugin's PrintWindow capture (via
`dsh_blender_screenshot.py`, override its path with `PDT_SHOT_HELPER`) the third; every path is
validated before it is accepted.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import time

MODULE_NAME = "dsh_blender_screenshot"

DEFAULT_HELPER = os.path.join(
    os.path.expanduser("~"),
    ".dsh",
    "profiles",
    "web",
    "node_modules",
    "dsh-blender",
    "scripts",
    "dsh_blender_screenshot.py",
)

_HELPER = None


def helper_path():
    """Where the capture implementation is expected to be (env override first)."""
    return os.environ.get("PDT_SHOT_HELPER") or DEFAULT_HELPER


def load():
    """Import the plugin module by path, once; raises when it is not there."""
    global _HELPER
    if _HELPER is not None:
        return _HELPER
    path = helper_path()
    if not os.path.exists(path):
        raise RuntimeError(
            "the screenshot helper is missing: "
            f"{path} (install the dsh-blender plugin, or point PDT_SHOT_HELPER at "
            "dsh_blender_screenshot.py)"
        )
    spec = importlib.util.spec_from_file_location(MODULE_NAME, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE_NAME] = module
    spec.loader.exec_module(module)
    _HELPER = module
    return module


def available():
    """True when the helper can be imported (tests use this to fail early and clearly)."""
    try:
        load()
    except Exception:  # noqa: BLE001 - a missing helper is a skip, not a crash
        return False
    return True


def capture(name, area, quiet=True, retries=3):
    """Screenshot `area` of the current window; returns `{imagePath, method, width, height}`.

    Three paths, tried in this order, because this machine made each of them fail once:

    1. **`bpy.ops.render.opengl(view_context=True)` -> `Render Result.save_render()`**. This is
       the one that works here: it draws the viewport into an offscreen buffer, so it does not
       depend on the window being composited, and it does include the overlay engine's own
       drawing (measured 2026-11-12: points on vs off = 405 px). Resolution is set to the
       area's size for the duration of the render.
    2. **`bpy.ops.screen.screenshot_area()`** - the front-buffer read the pixel tests were
       originally calibrated on. Kept as the second choice because it is Blender's own answer
       for "what the user sees"; with the desktop session disconnected it can return a frozen
       frame (measured: the start-up picture four times in a row).
    3. **PrintWindow** (the dsh-blender plugin's `_grab`), written as PNG and then BMP - the
       README's prescription, and the right answer when both Blender paths give a 1x1 image.

    Every path is validated (`_looks_like_a_picture`) before it is accepted, so a stale-but-
    valid frame is the only failure mode that can slip through - which is why step 1 exists.
    """
    import bpy

    base = os.path.join(
        os.path.dirname(os.path.abspath(name)), os.path.splitext(os.path.basename(name))[0]
    )
    window = bpy.context.window or bpy.context.window_manager.windows[0]
    region = next((r for r in area.regions if r.type == "WINDOW"), None)
    attempts = []

    for _ in range(retries):
        path = base + ".png"
        try:
            _render_viewport(path, window, area, region)
        except Exception as exc:  # noqa: BLE001 - fall through to the next path
            attempts.append(f"render.opengl: {type(exc).__name__}: {exc}")
            break
        look = _looks_like_a_picture(path)
        if look is not None:
            return {
                "imagePath": path,
                "method": "render.opengl",
                "width": look[0],
                "height": look[1],
                "attempts": attempts,
            }
        attempts.append(f"render.opengl: {look}")

    for _ in range(retries):
        path = base + ".png"
        try:
            with bpy.context.temp_override(window=window, area=area):
                bpy.ops.screen.screenshot_area(filepath=path)
        except Exception as exc:  # noqa: BLE001 - fall through to the next path
            attempts.append(f"screen.screenshot_area: {type(exc).__name__}: {exc}")
            continue
        look = _looks_like_a_picture(path)
        if look is not None:
            return {
                "imagePath": path,
                "method": "screenshot_area",
                "width": look[0],
                "height": look[1],
                "attempts": attempts,
            }
        attempts.append(f"screen.screenshot_area: {look}")

    try:
        module = load()
    except Exception as exc:  # noqa: BLE001 - no plugin: report every half
        raise RuntimeError(
            "screenshot failed: " + "; ".join(attempts + [f"PrintWindow helper: {exc}"])
        ) from None
    module.prepare(quiet=quiet)
    hwnd = module.window_handle()
    scale = module._dpi_scale(hwnd, window)
    # The queued `Esc` is only handled when the window manager pumps its queue.
    time.sleep(0.15)
    patch = module._grab(hwnd, area, scale)
    if patch is None:
        raise RuntimeError(
            "screenshot failed: " + "; ".join(attempts + ["PrintWindow: no bitmap"])
        )
    for file_format, extension in (("PNG", ".png"), ("BMP", ".bmp")):
        path = base + extension
        try:
            _write(patch, path, file_format)
        except Exception as exc:  # noqa: BLE001 - try the next format
            attempts.append(f"PrintWindow {file_format}: {type(exc).__name__}: {exc}")
            continue
        look = _looks_like_a_picture(path)
        if look is None:
            attempts.append(f"PrintWindow {file_format}: not a readable picture")
            continue
        return {
            "imagePath": path,
            "method": f"PrintWindow {file_format}",
            "width": look[0],
            "height": look[1],
            "attempts": attempts,
        }
    raise RuntimeError("screenshot failed: " + "; ".join(attempts))


def _render_viewport(path, window, area, region):
    """OpenGL-render the viewport of `area` at its pixel size and save it as PNG."""
    import bpy

    scene = bpy.context.scene
    saved = (
        scene.render.resolution_x,
        scene.render.resolution_y,
        scene.render.resolution_percentage,
        scene.render.image_settings.file_format,
    )
    try:
        scene.render.resolution_x = area.width
        scene.render.resolution_y = area.height
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        with bpy.context.temp_override(window=window, area=area, region=region):
            bpy.ops.render.opengl(write_still=False, view_context=True)
        result = bpy.data.images.get("Render Result")
        if result is None:
            raise RuntimeError("render.opengl produced no Render Result")
        result.save_render(path, scene=scene)
    finally:
        scene.render.resolution_x = saved[0]
        scene.render.resolution_y = saved[1]
        scene.render.resolution_percentage = saved[2]
        scene.render.image_settings.file_format = saved[3]


def _looks_like_a_picture(path):
    """`(width, height)` when `path` holds a real screenshot, else None.

    The failure this exists for is the operator's famous 1x1 PNG (README: 8 of 10 runs), and
    the 49-byte file a broken ICC profile leaves behind. Both are caught by "exists, bigger
    than 8x8, and not one flat colour".
    """
    import bpy
    import numpy as np

    try:
        if not os.path.exists(path) or os.path.getsize(path) < 64:
            return None
        image = bpy.data.images.load(path, check_existing=False)
    except Exception:  # noqa: BLE001 - unreadable file
        return None
    try:
        width, height = image.size
        if width <= 8 or height <= 8:
            return None
        pixels = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        sample = pixels.reshape(-1, 4)[:: max(1, (width * height) // 512), :3]
        if len(np.unique(sample.round(3), axis=0)) < 3:
            return None
        return width, height
    finally:
        bpy.data.images.remove(image)


def _write(rgb_top_down, path, file_format):
    """Write a top-down BGRA uint8 array through Blender's image API (bottom-up, 8 bit)."""
    import bpy
    import numpy as np

    height, width = rgb_top_down.shape[0], rgb_top_down.shape[1]
    rgba = np.empty((height, width, 4), dtype=np.float32)
    rgba[:, :, :3] = rgb_top_down[:, :, [2, 1, 0]].astype(np.float32) / 255.0  # BGRA -> RGB
    rgba[:, :, 3] = 1.0
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    image = bpy.data.images.new("pdt_gui_shot", width=width, height=height, alpha=False)
    try:
        image.pixels.foreach_set(rgba[::-1].ravel())
        image.filepath_raw = os.path.abspath(path)
        image.file_format = file_format
        image.save()
    finally:
        bpy.data.images.remove(image)
