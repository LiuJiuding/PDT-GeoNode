"""SPC headless half: the spreadsheet sort's RNA surface (see spec/spreadsheet_sort.md).

    blender.exe -b --factory-startup --python-exit-code 1 --python tools/pdt/tests/test_spreadsheet_sort.py

What a headless run can check: the three `SpreadsheetTable` properties exist with the documented
enum / range, `SpaceSpreadsheet.visible_row_indices` is a collection of `SpreadsheetRowIndex`
(index per displayed row) and is empty before any sort, and the operator exposes the documented
`column_name` / `direction` / `component` properties.

The visible order itself needs a drawn spreadsheet: it is asserted in
`tests/gui_spreadsheet_sort.py`, together with the click gestures, stability, NaN handling, the
row filter interaction and the round trip through a saved .blend.
"""

from __future__ import annotations

import bpy

CHECKS = 0
FAILURES: list[str] = []


def check(label, actual, expected):
    global CHECKS
    CHECKS += 1
    ok = actual == expected
    print(f"{'OK  ' if ok else 'FAIL'} {label}"
          + ("" if ok else f"   got {actual!r}, want {expected!r}"))
    if not ok:
        FAILURES.append(label)


def check_true(label, value):
    check(label, bool(value), True)


def spreadsheet_spaces():
    """Background mode has no window, but the startup file's screens are still loaded."""
    return [
        area.spaces.active
        for screen in bpy.data.screens
        for area in screen.areas
        if area.type == "SPREADSHEET"
    ]


def main():
    table_props = bpy.types.SpreadsheetTable.bl_rna.properties
    check_true("sort_column_name exists", "sort_column_name" in table_props)
    check_true("sort_direction exists", "sort_direction" in table_props)
    check_true("sort_component exists", "sort_component" in table_props)

    direction = table_props["sort_direction"]
    check("sort_direction is an enum", direction.type, "ENUM")
    check("sort_direction items",
          [item.identifier for item in direction.enum_items],
          ["NONE", "ASCENDING", "DESCENDING"])

    component = table_props["sort_component"]
    check("sort_component is an int", component.type, "INT")
    check("sort_component range", (component.hard_min, component.hard_max), (0, 3))
    check("sort_component can be unset from the operator side", component.default, 0)

    space_props = bpy.types.SpaceSpreadsheet.bl_rna.properties
    check_true("visible_row_indices exists", "visible_row_indices" in space_props)
    visible = space_props["visible_row_indices"]
    check("visible_row_indices is a collection", visible.type, "COLLECTION")
    check("visible_row_indices item type", visible.fixed_type.identifier, "SpreadsheetRowIndex")

    row_props = bpy.types.SpreadsheetRowIndex.bl_rna.properties
    check_true("SpreadsheetRowIndex.index exists", "index" in row_props)
    check("index is an int", row_props["index"].type, "INT")
    check_true("index is read-only", row_props["index"].is_readonly)

    spaces = spreadsheet_spaces()
    check_true("the startup file has a spreadsheet space", spaces)
    if spaces:
        check("no rows are reported before any sort", len(spaces[0].visible_row_indices), 0)

    operator = bpy.ops.spreadsheet.sort_by_column.get_rna_type()
    operator_props = operator.properties
    check_true("operator has column_name", "column_name" in operator_props)
    check_true("operator has direction", "direction" in operator_props)
    check_true("operator has component", "component" in operator_props)
    check("operator direction items",
          [item.identifier for item in operator_props["direction"].enum_items],
          ["TOGGLE", "NONE", "ASCENDING", "DESCENDING"])
    check("operator component range",
          (operator_props["component"].hard_min, operator_props["component"].hard_max),
          (-1, 3))

    print(f"SPREADSHEET_SORT_HEADLESS: {CHECKS - len(FAILURES)}/{CHECKS} checks passed", flush=True)
    if FAILURES:
        print("FAILED: " + ", ".join(FAILURES), flush=True)


main()
if FAILURES:
    raise SystemExit(1)
