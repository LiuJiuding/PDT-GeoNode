/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include "BLI_index_mask.hh"
#include "BLI_string_ref.hh"
#include "BLI_vector.hh"

#include "DNA_space_enums.h"

namespace blender {

struct SpreadsheetTable;

namespace ed::spreadsheet {

class ColumnValues;

/**
 * Number of components a column of the given type is displayed with (1 for scalar types).
 * Matches how the cells are split by `draw_float_vector` / `draw_int_vector` in the layout.
 */
int spreadsheet_component_count(eSpreadsheetColumnValueType type);

/** Label of one component: "X"/"Y"/"Z"/"W", or "R"/"G"/"B"/"A" for colors. */
StringRefNull spreadsheet_component_name(eSpreadsheetColumnValueType type, int component);

/** True when the table has a sort column set, regardless of whether it resolves to a column. */
bool spreadsheet_sort_is_active(const SpreadsheetTable &table);

/** False for column types that have no meaningful order (matrix, bundle item, unknown). */
bool spreadsheet_column_type_is_sortable(eSpreadsheetColumnValueType type);

/** The direction reached by one click on the same column + component: none -> asc -> desc -> none. */
eSpreadsheetSortDirection spreadsheet_sort_next_direction(eSpreadsheetSortDirection direction);

void spreadsheet_sort_clear(SpreadsheetTable &table);

/**
 * Set the sort state. \param column_name is `SpreadsheetColumnID::name` (the column id, not the
 * translated display name, see docs/29-电子表格列排序.md §5-5). \param direction NONE clears the
 * state. \param component is clamped by the sorter if the column type has fewer components.
 */
void spreadsheet_sort_set(SpreadsheetTable &table,
                          StringRef column_name,
                          eSpreadsheetSortDirection direction,
                          int component);

/**
 * Compute the display order - real element indices, first displayed row first - of `visible_rows`
 * when sorted by `values`.
 *
 * Returns an empty vector when the column cannot be sorted (unsupported type, or the column data
 * does not cover the visible rows); callers then fall back to the identity order. Keys are equal
 * rows keep their relative order (stable sort) and NaNs are placed last in both directions.
 */
Vector<int> spreadsheet_sort_rows(const ColumnValues &values,
                                 const IndexMask &visible_rows,
                                 eSpreadsheetSortDirection direction,
                                 int component);

}  // namespace ed::spreadsheet
}  // namespace blender
