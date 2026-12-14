/* SPDX-FileCopyrightText: 2023 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup editors
 */

#pragma once

#include "BLI_span.hh"

namespace blender {

struct ID;
struct SpaceSpreadsheet;
struct SpreadsheetTable;
struct SpreadsheetRowIndex;

namespace ed::spreadsheet {

ID *get_current_id(const SpaceSpreadsheet *sspreadsheet);

SpreadsheetTable *get_active_table(SpaceSpreadsheet &sspreadsheet);
const SpreadsheetTable *get_active_table(const SpaceSpreadsheet &sspreadsheet);

/**
 * Display order of the rows of the active table (real element indices, first displayed row
 * first) while a sort is in effect. Empty when the table is not sorted (or the sort is inert).
 */
Span<const SpreadsheetRowIndex> spreadsheet_visible_row_indices(const SpaceSpreadsheet &sspreadsheet);

}  // namespace ed::spreadsheet
}  // namespace blender
