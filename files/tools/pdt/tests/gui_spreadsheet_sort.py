"""SPS-1..SPS-13: the spreadsheet column sort, measured in a real window.

    blender.exe --factory-startup --enable-event-simulate --python tools/pdt/tests/gui_spreadsheet_sort.py

Why a real window: the feature is a click gesture plus a row-order permutation that only exists
while the editor draws. The click has to travel through Blender's own event pipeline (`CLICK` vs
`CLICK_DRAG` vs edge `PRESS`), and `SpaceSpreadsheet.visible_row_indices` is only filled by a
draw.

What is checked here: the click cycle, the header thirds, stability, NaN handling, the row-filter
interaction, unsupported column types, the inert state when the column disappears, the drag / edge
gestures, that the geometry itself never changes, and a save/load round trip.

Not checkable here (covered by `qa/spreadsheet_sort/checklist.md`): the pixels of the arrow /
ticks / underline, and two editors showing the same data independently (SPS-14).
"""

from __future__ import annotations

import math
import os
import time
import traceback

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(HERE, "_gui_spreadsheet_sort.txt")

STEP = 0.16
VALUES = [3.0, 1.0, 4.0, 1.0, 5.0, 0.5, 6.0, float("nan")]
VEC_VALUES = [
    (1.0, 3.0, 0.0),
    (2.0, 1.0, 5.0),
    (3.0, 2.0, 4.0),
    (0.0, 5.0, 1.0),
    (4.0, 0.0, 2.0),
    (5.0, 4.0, 3.0),
    (2.0, 2.0, 2.0),
    (6.0, 0.0, 1.0),
]

_checks = 0
_failures: list[str] = []
_state: dict = {}


def say(line):
    print(line, flush=True)
    with open(LOG_PATH, "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def check(label, actual, expected):
    global _checks
    _checks += 1
    if actual == expected:
        say(f"OK   {label}: {actual!r}")
    else:
        say(f"FAIL {label}: got {actual!r}, expected {expected!r}")
        _failures.append(label)


def quit_soon(delay):
    def _quit():
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(_quit, first_interval=delay)


def expected_order(values, descending, visible=None):
    """Reference implementation of the sort rules: stable ties and NaN last in both directions."""
    indices = list(range(len(values))) if visible is None else list(visible)

    def key(index):
        value = values[index]
        if math.isnan(value):
            return (1, 0.0, index)
        return (0, (-value if descending else value), index)

    return sorted(indices, key=key)


def build_scene():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    mesh = bpy.data.meshes.new("probe_mesh")
    mesh.from_pydata([(0.0, 0.0, z) for z in range(len(VALUES))], [], [])
    mesh.update()
    floats = mesh.attributes.new("probe", "FLOAT", "POINT")
    for index, value in enumerate(VALUES):
        floats.data[index].value = value
    vectors = mesh.attributes.new("vec", "FLOAT_VECTOR", "POINT")
    for index, value in enumerate(VEC_VALUES):
        vectors.data[index].vector = value
    # Unsupported sort type (SPS-8).
    mesh.attributes.new("mat", "FLOAT4X4", "POINT")
    object_ = bpy.data.objects.new("gui_sort", mesh)
    bpy.context.scene.collection.objects.link(object_)
    bpy.context.view_layer.objects.active = object_
    object_.select_set(True)
    return mesh


def setup_area():
    window = bpy.context.window or bpy.context.window_manager.windows[0]
    area = max(window.screen.areas, key=lambda a: a.width * a.height)
    area.type = "SPREADSHEET"
    space = area.spaces.active
    for prop, value in (("geometry_component_type", "MESH"), ("attribute_domain", "POINT")):
        try:
            setattr(space, prop, value)
        except Exception as ex:  # noqa: BLE001
            say(f"     [setup] {prop}={value} failed: {ex}")
    bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=3)
    region = next(r for r in area.regions if r.type == "WINDOW")
    return window, area, space, region


def main():
    open(LOG_PATH, "w", encoding="utf-8").close()
    quit_soon(120.0)
    say(f"== gui_spreadsheet_sort: {time.strftime('%Y-%m-%d %H:%M:%S')} ==")
    mesh = build_scene()
    window, area, space, region = setup_area()
    header_y = region.y + region.height - 8
    table = space.tables.active
    check("a table exists after one draw", table is not None, True)
    if table is None:
        say("GUI_TEST_RESULT: FAIL (no table)")
        return

    keymap = bpy.context.window_manager.keyconfigs.user.keymaps["Spreadsheet Generic"]
    check("the sort gesture is bound in the user keymap",
          any(item.idname == "spreadsheet.sort_by_column" and item.value == "CLICK"
              for item in keymap.keymap_items), True)

    def state():
        return (table.sort_column_name, table.sort_direction, table.sort_component)

    def rows():
        return [row.index for row in space.visible_row_indices]

    def redraw():
        area.tag_redraw()
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)

    def set_sort(column, direction="ASCENDING", component=0):
        table.sort_column_name = column
        table.sort_direction = direction
        table.sort_component = component
        redraw()

    def press(x, y=header_y):
        window.event_simulate(type="LEFTMOUSE", value="PRESS", x=x, y=y)

    def release(x, y=header_y):
        window.event_simulate(type="LEFTMOUSE", value="RELEASE", x=x, y=y)

    def move(x, y=header_y):
        window.event_simulate(type="MOUSEMOVE", value="NOTHING", x=x, y=y)

    def click(x):
        press(x)
        release(x)

    # ---------------------------------------------------------------- column scan
    # No column geometry is exposed to Python; click across the header once and record which
    # column each click sorted. Clicks on an edge are taken by the resize operator and change
    # nothing, so they are skipped.
    samples = []
    scan = {"x": region.x + 40}

    def scan_step():
        if scan["x"] > region.x + 1000:
            finish_scan()
            return None
        _state["before_scan"] = state()
        press(scan["x"])
        release(scan["x"])
        bpy.app.timers.register(scan_after, first_interval=STEP)
        return None

    def scan_after():
        current = state()
        if current != _state.get("before_scan") and current[0]:
            samples.append((scan["x"], current[0]))
        scan["x"] += 20
        bpy.app.timers.register(scan_step, first_interval=STEP * 0.5)
        return None

    def column_range(name):
        xs = [x for x, column in samples if column == name]
        return (min(xs), max(xs)) if xs else None

    def finish_scan():
        names = {column for _x, column in samples}
        _state["ranges"] = {name: column_range(name) for name in names}
        table_columns = [column.id.name for column in table.columns]
        say(f"     [scan] column x ranges: {_state['ranges']}")
        say(f"     [scan] table columns: {table_columns}")
        for name in ("probe", "vec"):
            check(f"the header scan found the {name} column", name in names, True)
        check("the unsupported-type column is present", "mat" in table_columns, True)
        clear_and_start()

    def clear_and_start():
        table.sort_column_name = ""
        table.sort_direction = "NONE"
        redraw()
        _state["geometry_before"] = ([tuple(v.co) for v in mesh.vertices],
                                     [v.select for v in mesh.vertices])
        start_three_state()

    # ---------------------------------------------------------------- SPS-3 / 5 / 6
    def probe_x():
        low, high = _state["ranges"]["probe"]
        return (low + high) // 2

    def start_three_state():
        check("unsorted: no visible row order is reported", rows(), [])
        click(probe_x())
        bpy.app.timers.register(check_ascending, first_interval=STEP)

    def check_ascending():
        check("the first click sorts ascending", state(), ("probe", "ASCENDING", 0))
        check("ascending order (stable ties, NaN last)", rows(),
              expected_order(VALUES, False))
        click(probe_x())
        bpy.app.timers.register(check_descending, first_interval=STEP)

    def check_descending():
        check("the second click sorts descending", state(), ("probe", "DESCENDING", 0))
        check("descending order (stable ties, NaN last)", rows(),
              expected_order(VALUES, True))
        click(probe_x())
        bpy.app.timers.register(check_cleared, first_interval=STEP)

    def check_cleared():
        check("the third click clears the sort", state(), ("", "NONE", 0))
        check("cleared: no visible row order is reported", rows(), [])
        start_components()

    # ---------------------------------------------------------------- SPS-4
    def start_components():
        low, high = _state["ranges"]["vec"]
        width = high - low
        _state["vec"] = (low, width)
        click(low + width // 2)
        bpy.app.timers.register(check_middle, first_interval=STEP)

    def check_middle():
        check("the middle third sorts by component 1", state(), ("vec", "ASCENDING", 1))
        check("vec Y ascending order", rows(),
              expected_order([value[1] for value in VEC_VALUES], False))
        low, width = _state["vec"]
        click(low + (width * 5) // 6)
        bpy.app.timers.register(check_right, first_interval=STEP)

    def check_right():
        check("the right third keeps the direction, switches to component 2",
              state(), ("vec", "ASCENDING", 2))
        check("vec Z ascending order", rows(),
              expected_order([value[2] for value in VEC_VALUES], False))
        start_row_filter()

    # ---------------------------------------------------------------- SPS-2
    def start_row_filter():
        set_sort("probe", "ASCENDING", 0)
        with bpy.context.temp_override(window=window, area=area, region=region,
                                       space_data=space):
            bpy.ops.spreadsheet.add_row_filter_rule()
        filter_ = space.row_filters[-1]
        filter_.column_name = "probe"
        filter_.operation = "GREATER"
        filter_.value_float = 2.0
        space.use_filter = True
        redraw()
        bpy.app.timers.register(check_row_filter, first_interval=STEP)

    def check_row_filter():
        visible = [index for index, value in enumerate(VALUES)
                   if not math.isnan(value) and value > 2.0]
        check("the row filter keeps only the visible rows", len(rows()), len(visible))
        check("and sorts them by probe", rows(), expected_order(VALUES, False, visible))
        space.use_filter = False
        redraw()
        start_unsupported()

    # ---------------------------------------------------------------- SPS-8
    def start_unsupported():
        set_sort("probe", "DESCENDING", 0)
        before = state()
        with bpy.context.temp_override(window=window, area=area, region=region,
                                       space_data=space):
            result = bpy.ops.spreadsheet.sort_by_column(column_name="mat",
                                                        direction="ASCENDING")
        check("an unsupported column type is refused", result, {"CANCELLED"})
        check("and leaves the sort state unchanged", state(), before)
        start_missing_column()

    # ---------------------------------------------------------------- SPS-9
    def force_data_update():
        """Renaming an attribute does not tag the geometry by itself; push it to the depsgraph."""
        mesh.update_tag()
        bpy.context.evaluated_depsgraph_get().update()

    def start_missing_column():
        set_sort("probe", "ASCENDING", 0)
        check("the sort is active before the rename", rows(), expected_order(VALUES, False))
        mesh.attributes["probe"].name = "probe_gone"
        force_data_update()
        redraw()
        check("a missing sort column makes the sort inert", rows(), [])
        mesh.attributes["probe_gone"].name = "probe"
        force_data_update()
        redraw()
        check("the order comes back when the column returns", rows(),
              expected_order(VALUES, False))
        start_gestures()

    # ---------------------------------------------------------------- SPS-10 / SPS-11
    def start_gestures():
        set_sort("probe", "ASCENDING", 0)
        # The scanned x values are clicks that *landed* in the probe column; its right edge is a
        # bit further right. Walk forward in 4 px steps until the resize operator takes a press.
        _state["edge"] = {"x": _state["ranges"]["probe"][1] + 4, "tries": 0}
        edge_step()

    def edge_step():
        edge = _state["edge"]
        if edge["tries"] >= 14:
            check("found the resize zone of the probe column", False, True)
            start_drag()
            return None
        set_sort("probe", "ASCENDING", 0)
        _state["before_edge"] = (state(), rows())
        press(edge["x"])
        bpy.app.timers.register(edge_check, first_interval=STEP)
        return None

    def edge_check():
        edge = _state["edge"]
        if len(window.modal_operators) >= 1:
            # Resize the column a bit, then check the sort survived it (width is not part of the
            # sort state, and the cached order must not depend on it either).
            move(edge["x"] + 16)
            bpy.app.timers.register(edge_release, first_interval=STEP)
            return None
        release(edge["x"])
        edge["x"] += 4
        edge["tries"] += 1
        bpy.app.timers.register(edge_step, first_interval=STEP * 0.75)
        return None

    def edge_release():
        release(_state["edge"]["x"] + 16)
        bpy.app.timers.register(edge_done, first_interval=STEP)

    def edge_done():
        check("an edge press is handled by the resize operator, not by the sort",
              state(), _state["before_edge"][0])
        check("resizing keeps the sorted row order", rows(), _state["before_edge"][1])
        check("the resize modal ended", len(window.modal_operators), 0)
        start_drag()

    def start_drag():
        set_sort("probe", "DESCENDING", 0)
        _state["before_drag"] = state()
        press(probe_x())
        bpy.app.timers.register(drag_move, first_interval=STEP)

    def drag_move():
        move(probe_x() + 60)
        bpy.app.timers.register(drag_check, first_interval=STEP)

    def drag_check():
        check("the drag starts the reorder modal", len(window.modal_operators), 1)
        release(probe_x() + 60)
        bpy.app.timers.register(drag_done, first_interval=STEP)

    def drag_done():
        check("the drag does not change the sort state", state(), _state["before_drag"])
        check("reordering columns keeps the sort on its column (by id)", rows(),
              expected_order(VALUES, True))
        finish()

    # ---------------------------------------------------------------- SPS-1 / round trip
    def finish():
        geometry_after = ([tuple(v.co) for v in mesh.vertices],
                          [v.select for v in mesh.vertices])
        check("sorting never changes the geometry or the selection",
              geometry_after, _state["geometry_before"])
        save_and_reload()

    def save_and_reload():
        _state["screen"] = window.screen.name
        set_sort("probe", "DESCENDING", 0)
        expected = expected_order(VALUES, True)
        scratch = os.path.join(os.path.dirname(bpy.app.binary_path), "spreadsheet_sort_scratch")
        os.makedirs(scratch, exist_ok=True)
        path = os.path.join(scratch, "sort_roundtrip.blend")
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        bpy.app.timers.register(lambda: check_reloaded(expected), first_interval=STEP * 3)

    def check_reloaded(expected):
        screen = bpy.data.screens.get(_state["screen"])
        check("the saved file still has the screen", screen is not None, True)
        if screen is None:
            report()
            return
        spreadsheet_areas = [area_ for area_ in screen.areas if area_.type == "SPREADSHEET"]
        check("the saved file still has a spreadsheet area", len(spreadsheet_areas), 1)
        if not spreadsheet_areas:
            report()
            return
        area_ = spreadsheet_areas[0]
        space_ = area_.spaces.active
        table_ = space_.tables.active
        check("the sort state survived the round trip",
              (table_.sort_column_name, table_.sort_direction, table_.sort_component),
              ("probe", "DESCENDING", 0))
        area_.tag_redraw()
        bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)
        check("and so did the row order",
              [row.index for row in space_.visible_row_indices], expected)
        report()

    # ---------------------------------------------------------------- report
    def report():
        say(f"GUI_TEST_RESULT: {'FAIL' if _failures else 'PASS'} "
            f"({_checks} checks, {len(_failures)} failure(s))")
        for failure in _failures:
            say(f"  failed: {failure}")
        bpy.app.timers.register(_quit, first_interval=0.4)

    def _quit():
        bpy.ops.wm.quit_blender()
        return None

    bpy.app.timers.register(scan_step, first_interval=0.5)
    say("     [setup] steps queued; the scan walks the header once")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as handle:
                handle.write(traceback.format_exc())
        except Exception:  # noqa: BLE001
            pass
        quit_soon(3.0)
