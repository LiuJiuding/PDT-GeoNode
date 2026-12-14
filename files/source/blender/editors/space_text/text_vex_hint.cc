/* SPDX-FileCopyrightText: 2026 Liu Jiuding
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup sptext
 *
 * The VEX function signature under the caret, drawn in the Text editor.
 *
 * The Wrangle node's `Code` box has shown this for a while (a strip at the bottom of the box that
 * highlights the argument the caret is in). The Text editor had no equivalent, so a `.vex` text
 * gets one here: a small box in the bottom-right corner with
 * `<function>(<arg>, …)  -  one-line description`, the current argument picked out in the theme's
 * syntax colour.
 *
 * Nothing is re-implemented: `signature_hint()` / `signature_pieces()` come from
 * `pdt_wrangle_suggest.hh`, the same header the node's strip and the completion list use, so the
 * three cannot disagree about what a call's arguments are.
 *
 * Only drawn for the VEX format, and only when the caret is actually inside a call. Colours are
 * theme slots (`TH_TEXT`, `TH_SYNTAX_B`, `TH_BACK`), never literals.
 */

#include <algorithm>
#include <string>

#include "BLI_listbase_iterator.hh"
#include "BLF_api.hh"

#include "DNA_space_types.h"
#include "DNA_text_types.h"

#include "BKE_text.h"

#include "UI_interface_c.hh"
#include "UI_resources.hh"

#include "text_format.hh"
#include "text_intern.hh"

#include "pdt_wrangle_suggest.hh"

namespace blender {

/** Padding inside the hint box, and its distance from the region's edges. */
static constexpr int pdt_vex_hint_pad_x = 9;
static constexpr int pdt_vex_hint_pad_y = 5;
static constexpr int pdt_vex_hint_margin = 14;

void ED_text_vex_hint_draw(const SpaceText *st, const ARegion *region)
{
  if (st == nullptr || st->text == nullptr || st->text->curl == nullptr) {
    return;
  }
  /* Only the VEX formatter (a `.vex` / `.wrangle` data-block) - see `text_format_vex.cc`. */
  if (ED_text_format_vex() == nullptr || ED_text_format_vex() != ED_text_format_get(st->text)) {
    return;
  }
  if (st->runtime->line_height_px <= 0) {
    return;
  }

  /* The signature walk wants the whole text and a caret offset into it. `Text.curc` is a byte
   * index into the current line, and `TextLine.len` is its byte length, so summing does it. */
  std::string code;
  int cursor = -1;
  for (TextLine &line : st->text->lines) {
    if (&line == st->text->curl) {
      cursor = int(code.size()) + st->text->curc;
    }
    code.append(line.line, size_t(line.len));
    code.push_back('\n');
  }
  if (cursor < 0) {
    return;
  }

  const pdt_wrangle::SignatureHint hint = pdt_wrangle::signature_hint(code, cursor);
  if (!hint.valid || hint.doc == nullptr) {
    return;
  }
  const pdt_wrangle::SignaturePieces pieces = pdt_wrangle::signature_pieces(hint);

  /* Layout: monospaced so the three runs abut, measured in pixels. */
  const int font = blf_mono_font;
  const float size = float(std::max(9, st->runtime->line_height_px - 2));
  BLF_size(font, size);
  const float width_before = BLF_width(font, pieces.before.c_str(), pieces.before.size());
  const float width_current = BLF_width(font, pieces.current.c_str(), pieces.current.size());
  const float width_after = BLF_width(font, pieces.after.c_str(), pieces.after.size());
  const float text_width = width_before + width_current + width_after;

  float x = float(region->winx) - float(pdt_vex_hint_margin) - text_width -
            float(2 * pdt_vex_hint_pad_x);
  float y = float(pdt_vex_hint_margin);
  if (x < 0.0f) {
    /* No room beside the longest line: pin it to the left edge instead of clipping it. */
    x = 0.0f;
  }

  rctf box;
  box.xmin = x;
  box.xmax = x + text_width + float(2 * pdt_vex_hint_pad_x);
  box.ymin = y;
  box.ymax = y + float(st->runtime->line_height_px) + float(2 * pdt_vex_hint_pad_y);

  float back[4];
  ui::theme::get_color_4fv(TH_BACK, back);
  back[3] = 0.90f;
  ui::draw_roundbox_4fv(&box, true, 4.0f, back);

  const float baseline = y + float(pdt_vex_hint_pad_y) + float(st->runtime->line_height_px) * 0.75f;
  float text_x = x + float(pdt_vex_hint_pad_x);

  ui::theme::font_theme_color_set(font, TH_TEXT);
  BLF_position(font, text_x, baseline, 0.0f);
  BLF_draw(font, pieces.before.c_str(), pieces.before.size());
  text_x += width_before;

  ui::theme::font_theme_color_set(font, TH_SYNTAX_B);
  BLF_position(font, text_x, baseline, 0.0f);
  BLF_draw(font, pieces.current.c_str(), pieces.current.size());
  text_x += width_current;

  ui::theme::font_theme_color_set(font, TH_TEXT);
  BLF_position(font, text_x, baseline, 0.0f);
  BLF_draw(font, pieces.after.c_str(), pieces.after.size());
}

}  // namespace blender
