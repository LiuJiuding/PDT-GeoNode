/* SPDX-FileCopyrightText: 2023 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

namespace blender {

struct ARegion;
struct bContext;
namespace ui {
struct Block;
}

namespace ed::spreadsheet {

struct CellDrawParams {
  ui::Block *block;
  int xmin, ymin;
  int width, height;
};

class SpreadsheetDrawer {
 public:
  int left_column_width;
  int top_row_height;
  int row_height;
  int tot_rows = 0;
  int tot_columns = 0;

  SpreadsheetDrawer();
  virtual ~SpreadsheetDrawer();

  virtual void draw_top_row_cell(int column_index, const CellDrawParams &params) const;

  virtual void draw_left_column_cell(int row_index, const CellDrawParams &params) const;

  virtual void draw_content_cell(int row_index,
                                 int column_index,
                                 const CellDrawParams &params) const;

  virtual int column_width(int column_index) const;

  /**
   * Index of the sorted column (into the displayed columns), or -1 when the table is not sorted.
   * Used to draw the segment ticks and the active-component underline over the header.
   */
  virtual int sort_column() const
  {
    return -1;
  }
  /** Component of the sorted column the rows are sorted by (0 when there is no sort). */
  virtual int sort_component() const
  {
    return 0;
  }
  /** #eSpreadsheetSortDirection of the sorted column. */
  virtual int sort_direction() const
  {
    return 0;
  }
  /** Number of clickable components in the header of this column (1 for scalar columns). */
  virtual int column_component_count(int /*column_index*/) const
  {
    return 1;
  }
};

void draw_spreadsheet_in_region(const bContext *C,
                                ARegion *region,
                                const SpreadsheetDrawer &drawer);

}  // namespace ed::spreadsheet
}  // namespace blender
