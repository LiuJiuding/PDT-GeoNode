/* SPDX-FileCopyrightText: 2023 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include "BLI_index_mask.hh"
#include "BLI_span.hh"

#include "spreadsheet_column_values.hh"
#include "spreadsheet_draw.hh"

namespace blender::ed::spreadsheet {

/* Layout information for a single column. */
struct ColumnLayout {
  const ColumnValues *values;
  int width;
};

/* Layout information for the entire spreadsheet. */
struct SpreadsheetLayout {
  Vector<ColumnLayout> columns;
  IndexMask row_indices;
  /**
   * Display order (real element indices, first displayed row first). Empty means the rows are
   * displayed in `row_indices` order, i.e. the table is not sorted.
   */
  Span<int> row_order;
  /** Index into #columns of the sorted column, or -1 when the displayed table is not sorted. */
  int sort_column = -1;
  /** #eSpreadsheetSortDirection of the sorted column. */
  int8_t sort_direction = 0;
  /** Component of the sorted column the rows are sorted by. */
  int sort_component = 0;
  int index_column_width = 100;
};

std::unique_ptr<SpreadsheetDrawer> spreadsheet_drawer_from_layout(
    const SpreadsheetLayout &spreadsheet_layout);

}  // namespace blender::ed::spreadsheet
