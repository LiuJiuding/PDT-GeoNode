"""GUI test for the wheel's caret-based fine number editing - the part a `-b` run cannot reach.

Run it with a real window and Blender's event-injection feature:

    build\\...\\bin\\Release\\blender.exe --enable-event-simulate \
        --python tests\\gui_number_wheel.py

**No `--factory-startup`**: the run uses the user's own configuration on purpose (UI scale != 1 on
this machine), which is where a coordinate-space mistake shows up.

The feature: after clicking into a number field, the number is nudged with the wheel at the decimal
place of the digit the **text caret** (the blinking bar) is in front of, and every notch lands in
the scene immediately.

What it checks:

  A. Hovering a number field and wheeling does nothing - the pointer must not be able to cover the
     digits the user is aiming at; only the caret counts.
  B. One fresh edit session per caret position (`click` -> `Home` -> k x `Right` -> wheel): the step
     goes coarse -> fine, one power of ten per digit, from the units digit down to the last digit
     the editing text shows (`1e-06`).
  C. Repeating a notch at one caret position keeps the same step: the caret is put back on the same
     digit after the edited text is regenerated from the new value.
  D. Every notch is already in the scene on the next event-loop turn (no Enter/click).
  E. `Esc` still restores the value the editing session started from.

The field is the sidebar's *Item > Transform > Location X* row - a real number field the user
edits. Discovery uses `Ctrl`+wheel (which keeps its pre-existing "click the side arrow" meaning)
and does not click anything, so the test cannot collapse the panel it is measuring. Requires that
panel to be open; that is the one piece of the user's own layout the test assumes, and it fails
with a readable message instead of guessing when it is not.
"""

from __future__ import annotations

import math
import os
import traceback

import bpy

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(OUT_DIR, "_gui_number_wheel.txt")
START_VALUE = 0.123456
CARET_STEPS = 7

_state: dict = {}
_rows: list[int] = []
_deltas: list[float] = []
_repeat: list[float] = []
_failures: list[str] = []
_checks = 0


def say(line: str) -> None:
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def check(label: str, ok: bool, detail: str = "") -> None:
    global _checks
    _checks += 1
    if ok:
        say(f"OK   {label}{(' ' + detail) if detail else ''}")
    else:
        say(f"FAIL {label}{(' ' + detail) if detail else ''}")
        _failures.append(label)


def value() -> float:
    return bpy.context.object.location.x


def set_value(new_value: float) -> None:
    bpy.context.object.location.x = new_value


def redraw() -> None:
    bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=1)


def ev(kind: str, x: int, y: int, ctrl: bool = False, val: str | None = None) -> None:
    payload = {
        "type": kind,
        "value": val or ("NOTHING" if kind == "MOUSEMOVE" else "PRESS"),
        "x": x,
        "y": y,
    }
    if ctrl:
        payload["ctrl"] = True
    bpy.context.window.event_simulate(**payload)


def level(delta: float) -> int:
    return int(round(math.log10(abs(delta)))) if delta else 0


def check_sweep(row_y: int, deltas: list[float]) -> None:
    tag = f"row y={row_y}"
    check(f"{tag}: every caret position has a step", all(d != 0.0 for d in deltas), f"{deltas}")
    steps = [d for d in deltas if d]
    check(f"{tag}: steps are powers of ten",
          all(abs(abs(d) / (10.0 ** level(d)) - 1.0) <= 5e-3 for d in steps))
    check(f"{tag}: steps never grow as the caret moves right",
          all(abs(a) >= abs(b) * 0.999 for a, b in zip(steps, steps[1:])),
          f"{[f'{d:g}' for d in steps]}")
    levels = sorted({level(d) for d in steps})
    check(f"{tag}: at least six decimal levels reached", len(levels) >= 6, f"{levels}")
    check(f"{tag}: the units digit is 1", any(abs(abs(d) - 1.0) <= 1e-6 for d in steps))
    finest = min(abs(d) for d in steps)
    check(f"{tag}: the finest step is the last edited digit", abs(finest - 1e-6) <= 1e-8,
          f"finest={finest:g}")


def tick():
    try:
        phase = _state["phase"]

        if phase == "warmup":
            _state["warmup"] -= 1
            redraw()
            if _state["warmup"] <= 0:
                _state["phase"] = "scan_move"
                _state["scan_y"] = _state["ui_top"] - 8
            return 0.01

        if phase == "scan_move":
            if _state["scan_y"] < _state["ui_top"] - _state["scan_span"]:
                _state["phase"] = "row_pick"
                return 0.01
            set_value(START_VALUE)
            ev("MOUSEMOVE", _state["scan_x"], _state["scan_y"])
            redraw()
            _state["before"] = value()
            ev("WHEELUPMOUSE", _state["scan_x"], _state["scan_y"], ctrl=True)
            _state["phase"] = "scan_read"
            return 0.01

        if phase == "scan_read":
            if value() != _state["before"]:
                _rows.append(_state["scan_y"])
                ev("WHEELDOWNMOUSE", _state["scan_x"], _state["scan_y"], ctrl=True)
            _state["scan_y"] -= 4
            _state["phase"] = "scan_move"
            return 0.01

        if phase == "row_pick":
            bands: list[list[int]] = []
            for y in sorted(_rows, reverse=True):
                if bands and bands[-1][-1] - y <= 14:
                    bands[-1].append(y)
                else:
                    bands.append([y])
            centers = [band[len(band) // 2] for band in bands]
            check("the Item > Transform > Location X row is open and found", bool(centers),
                  f"rows={centers}"
                  " (open the 3D viewport sidebar's Item tab and its Transform panel)")
            if not centers:
                return finish()
            _state["row_y"] = centers[0]
            set_value(START_VALUE)
            ev("MOUSEMOVE", _state["scan_x"], _state["row_y"])
            redraw()
            _state["before"] = value()
            ev("WHEELUPMOUSE", _state["scan_x"], _state["row_y"])
            _state["phase"] = "hover_read"
            return 0.01

        if phase == "hover_read":
            check("hovering a number field does nothing (caret only)",
                  value() == _state["before"], f"{value():g} vs {_state['before']:g}")
            _state["k"] = 0
            _state["phase"] = "k_enter"
            return 0.01

        if phase == "k_enter":
            # One caret position per pass, always from a fresh edit session.
            if _state["k"] > CARET_STEPS:
                check_sweep(_state["row_y"], _deltas)
                _state["phase"] = "repeat_enter"
                return 0.01
            set_value(START_VALUE)
            _state["edit_start"] = START_VALUE
            ev("MOUSEMOVE", _state["scan_x"], _state["row_y"])
            ev("LEFTMOUSE", _state["scan_x"], _state["row_y"], val="PRESS")
            _state["phase"] = "k_release"
            return 0.03

        if phase == "k_release":
            ev("LEFTMOUSE", _state["scan_x"], _state["row_y"], val="RELEASE")
            _state["phase"] = "k_home"
            return 0.03

        if phase == "k_home":
            ev("HOME", _state["scan_x"], _state["row_y"])
            for _ in range(_state["k"]):
                ev("RIGHT_ARROW", _state["scan_x"], _state["row_y"])
            _state["phase"] = "k_up"
            return 0.02

        if phase == "k_up":
            _state["before"] = value()
            ev("WHEELUPMOUSE", _state["scan_x"], _state["row_y"])
            _state["phase"] = "k_read"
            return 0.02

        if phase == "k_read":
            _deltas.append(value() - _state["before"])
            ev("WHEELDOWNMOUSE", _state["scan_x"], _state["row_y"])
            ev("ESC", _state["scan_x"], _state["row_y"])
            _state["k"] += 1
            _state["phase"] = "k_enter"
            return 0.03

        if phase == "repeat_enter":
            set_value(START_VALUE)
            _state["edit_start"] = START_VALUE
            ev("MOUSEMOVE", _state["scan_x"], _state["row_y"])
            ev("LEFTMOUSE", _state["scan_x"], _state["row_y"], val="PRESS")
            _state["phase"] = "repeat_release"
            return 0.03

        if phase == "repeat_release":
            ev("LEFTMOUSE", _state["scan_x"], _state["row_y"], val="RELEASE")
            _state["phase"] = "repeat_move"
            return 0.03

        if phase == "repeat_move":
            # Home + 4 Rights: the caret sits in front of the third decimal ("0.123456").
            ev("HOME", _state["scan_x"], _state["row_y"])
            for _ in range(4):
                ev("RIGHT_ARROW", _state["scan_x"], _state["row_y"])
            _state["repeat"] = []
            _state["phase"] = "repeat_read"
            return 0.02

        if phase == "repeat_read":
            if len(_state["repeat"]) >= 3:
                deltas = _state["repeat"]
                same = all(abs(d) > 0 for d in deltas) and all(
                    abs(abs(d) - abs(deltas[0])) <= abs(deltas[0]) * 1e-3 for d in deltas)
                check("repeated notches at one caret keep the same decimal place", same,
                      f"{[f'{d:g}' for d in deltas]}")
                ev("ESC", _state["scan_x"], _state["row_y"])
                _state["phase"] = "esc_read"
                return 0.03
            _state["before"] = value()
            ev("WHEELUPMOUSE", _state["scan_x"], _state["row_y"])
            _state["repeat"].append(0.0)
            _state["phase"] = "repeat_measure"
            return 0.02

        if phase == "repeat_measure":
            _state["repeat"][-1] = value() - _state["before"]
            _state["phase"] = "repeat_read"
            return 0.02

        if phase == "esc_read":
            check("Esc restores the value the edit started from",
                  abs(value() - _state["edit_start"]) <= 1e-6,
                  f"{value():g} vs {_state['edit_start']:g}")
            _state["phase"] = "round_enter"
            return 0.02

        if phase == "round_enter":
            # Regression: 2.87 nudged three notches at the 0.01 place reaches 2.90. Blender renders
            # that as "2.9", so the caret must not end up without a digit at the edited place -
            # otherwise the next notch silently switches to 0.1.
            set_value(2.87)
            _state["edit_start"] = 2.87
            ev("MOUSEMOVE", _state["scan_x"], _state["row_y"])
            ev("LEFTMOUSE", _state["scan_x"], _state["row_y"], val="PRESS")
            _state["phase"] = "round_release"
            return 0.03

        if phase == "round_release":
            ev("LEFTMOUSE", _state["scan_x"], _state["row_y"], val="RELEASE")
            _state["phase"] = "round_move"
            return 0.03

        if phase == "round_move":
            # "2.87": Home then 3 x Right puts the caret in front of the `7` (the 0.01 place).
            ev("HOME", _state["scan_x"], _state["row_y"])
            for _ in range(3):
                ev("RIGHT_ARROW", _state["scan_x"], _state["row_y"])
            _state["round_deltas"] = []
            _state["phase"] = "round_read"
            return 0.02

        if phase == "round_read":
            if len(_state["round_deltas"]) >= 3:
                deltas = _state["round_deltas"]
                check("rounding to a shorter text keeps the 0.01 place",
                      all(abs(abs(d) - 0.01) <= 1e-6 for d in deltas),
                      f"{[f'{d:g}' for d in deltas]} -> {value():g}")
                check("three notches from 2.87 reach 2.90", abs(value() - 2.90) <= 1e-5,
                      f"{value():g}")
                ev("ESC", _state["scan_x"], _state["row_y"])
                _state["phase"] = "end_enter"
                return 0.03
            _state["before"] = value()
            ev("WHEELUPMOUSE", _state["scan_x"], _state["row_y"])
            _state["phase"] = "round_measure"
            return 0.02

        if phase == "round_measure":
            _state["round_deltas"].append(value() - _state["before"])
            _state["phase"] = "round_read"
            return 0.02

        if phase == "end_enter":
            # Caret at the very end of "2.87": no digit to its right, so the place is one decade
            # finer than the last digit (0.001) - and it must stay there on the next notch.
            set_value(2.87)
            _state["edit_start"] = 2.87
            ev("MOUSEMOVE", _state["scan_x"], _state["row_y"])
            ev("LEFTMOUSE", _state["scan_x"], _state["row_y"], val="PRESS")
            _state["phase"] = "end_release"
            return 0.03

        if phase == "end_release":
            ev("LEFTMOUSE", _state["scan_x"], _state["row_y"], val="RELEASE")
            _state["phase"] = "end_read"
            return 0.03

        if phase == "end_read":
            if len(_state.get("end_deltas", [])) >= 2:
                deltas = _state["end_deltas"]
                check("a caret at the end targets one place finer than the last digit",
                      all(abs(abs(d) - 0.001) <= 1e-5 for d in deltas),
                      f"{[f'{d:g}' for d in deltas]}")
                check("the end-of-text place also stays put", abs(value() - 2.872) <= 1e-5,
                      f"{value():g}")
                ev("ESC", _state["scan_x"], _state["row_y"])
                return finish()
            _state["before"] = value()
            ev("WHEELUPMOUSE", _state["scan_x"], _state["row_y"])
            _state["phase"] = "end_measure"
            return 0.02

        if phase == "end_measure":
            _state.setdefault("end_deltas", []).append(value() - _state["before"])
            _state["phase"] = "end_read"
            return 0.02

    except Exception:  # noqa: BLE001
        say("EXCEPTION\n" + traceback.format_exc())
        _failures.append("exception")
        return finish()
    return 0.01


def finish():
    say("")
    say(f"checks: {_checks}, failures: {len(_failures)}")
    for failure in _failures:
        say(f"  failed {failure}")
    say(f"GUI_TEST_RESULT: {'PASS' if not _failures else 'FAIL'}")
    try:
        bpy.ops.wm.quit_blender()
    except Exception:  # noqa: BLE001
        os._exit(0)
    return None


def main() -> None:
    window = bpy.context.window
    if window is None:
        say("FAIL no window (this test needs a real Blender GUI)")
        os._exit(1)
    if bpy.context.object is None:
        bpy.ops.mesh.primitive_cube_add()

    area = next(a for a in window.screen.areas if a.type == "VIEW_3D")
    area.spaces.active.show_region_ui = True
    set_value(START_VALUE)

    ui = next(r for r in area.regions if r.type == "UI")
    say(f"window {window.width}x{window.height}, UI region {ui.x},{ui.y} {ui.width}x{ui.height}")

    _state.update({
        "phase": "warmup",
        "warmup": 6,
        "ui_top": ui.y + ui.height,
        "scan_x": ui.x + 140,
        "scan_span": 320,
    })
    bpy.app.timers.register(tick, first_interval=0.05)


main()


def watchdog():
    say("GUI_TEST_RESULT: FAIL (watchdog: the injected run did not finish)")
    os._exit(1)


bpy.app.timers.register(watchdog, first_interval=180.0)
