"""Colour Probe: what a headless run can prove about the viewport picker.

    blender.exe -b --factory-startup --python-exit-code 1 --python tools/pdt/tests/test_color_probe.py

The tool is native (`VIEW3D_OT_color_probe` in `editors/space_view3d/view3d_color_probe.cc`): it
reads the pixel from the region's `GPUViewport` colour texture and draws the image editor's
readout bar. The sampling itself needs a real window and is measured in `tests/gui_color_probe.py`;
what is checked here is the part that can silently drift without a window:

* the operator is registered and exposes its one property (`size`, hard range 1..33);
* it refuses to run outside a 3D viewport (there is no viewport buffer to read);
* the add-on registers the one `Ctrl+Shift+X` item in the addon keyconfig, leaves the user
  keyconfig alone, and unregisters without leaving the item behind;
* every icon the add-on uses exists in this build (the panel that used to live here shipped
  `icon="FILE_HISTORY"`, which this build does not have - `draw()` raised as soon as a sample
  existed).
"""

from __future__ import annotations

import os
import re
import sys

import bpy

sys.path.insert(0, bpy.utils.resource_path("SYSTEM") + "/scripts/addons_core")

import pdt_color_probe  # noqa: E402
from pdt_color_probe import keymap, preferences  # noqa: E402

OPERATOR_IDNAME = "view3d.color_probe"

CHECKS = 0
FAILURES: list[str] = []


def check(label, actual, expected):
    global CHECKS
    CHECKS += 1
    ok = actual == expected
    print(f"{'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {actual!r}, want {expected!r}"))
    if not ok:
        FAILURES.append(label)


def test_operator():
    check("the operator is registered", "color_probe" in dir(bpy.ops.view3d), True)
    check("the add-on uses that idname", keymap.OPERATOR_IDNAME, OPERATOR_IDNAME)
    rna = bpy.ops.view3d.color_probe.get_rna_type()
    check("its operator name", rna.name, "Sample Color")
    props = [prop.identifier for prop in rna.properties]
    check("it has the sample size property", "size" in props, True)
    size = rna.properties["size"]
    check("sample size hard range", (size.hard_min, size.hard_max), (1, 33))
    # Outside a 3D viewport there is no viewport buffer: the operator must refuse, not crash.
    check("poll refuses outside a viewport", bool(bpy.ops.view3d.color_probe.poll()), False)


def test_addon():
    pdt_color_probe.register_once()
    check("preferences idname", preferences.PDT_ColorProbePreferences.bl_idname, "pdt_color_probe")
    check("the default shortcut is on", preferences.use_default_shortcut(), True)
    items = []
    for keyconfig_name in ("addon", "user"):
        keyconfig = getattr(bpy.context.window_manager.keyconfigs, keyconfig_name, None)
        if keyconfig is None:
            continue
        for km in keyconfig.keymaps:
            for item in km.keymap_items:
                if item.idname == OPERATOR_IDNAME:
                    items.append((keyconfig_name, item.type, bool(item.ctrl), bool(item.shift),
                                  bool(item.active)))
    check("the addon keyconfig holds it", any(entry[0] == "addon" for entry in items), True)
    # The addon->user keyconfig merge needs a window and is asserted in `gui_color_probe.py`.
    check("it is Ctrl+Shift+X and active",
          [entry for entry in items if entry[0] == "addon"], [("addon", "X", True, True, True)])
    check("binding_is_active", keymap.binding_is_active(), True)


def test_icons():
    """Every icon name the add-on passes to `UILayout` must exist in this build."""
    prop = bpy.types.UILayout.bl_rna.functions["label"].parameters["icon"]
    valid = {item.identifier for item in prop.enum_items}
    package = os.path.dirname(pdt_color_probe.__file__)
    used = {}
    for name in sorted(os.listdir(package)):
        path = os.path.join(package, name)
        if not name.endswith(".py"):
            continue
        with open(path, encoding="utf-8") as handle:
            for icon in re.findall(r'icon="([A-Za-z0-9_]+)"', handle.read()):
                used[icon] = name
    missing = sorted(f"{icon} ({where})" for icon, where in used.items() if icon not in valid)
    check("every icon the add-on uses exists", missing, [])


def test_unregister():
    pdt_color_probe.unregister()
    check("preferences gone", hasattr(bpy.types, "PDT_ColorProbePreferences"), False)
    remaining = []
    keyconfig = bpy.context.window_manager.keyconfigs.addon
    if keyconfig is not None:
        for km in keyconfig.keymaps:
            for item in km.keymap_items:
                if item.idname == OPERATOR_IDNAME:
                    remaining.append(item.idname)
    check("the keymap item is gone", remaining, [])
    pdt_color_probe.register_once()
    check("registering again works", keymap.binding_is_active(), True)


def main():
    test_operator()
    test_addon()
    test_icons()
    test_unregister()
    print(f"COLOR_PROBE_HEADLESS: {CHECKS - len(FAILURES)}/{CHECKS} checks passed", flush=True)
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES), flush=True)


main()
if FAILURES:
    raise SystemExit(1)
