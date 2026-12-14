/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup buttons
 */

#pragma once

#include "BLI_math_vector_types.hh"
#include "BLI_span.hh"
#include "BLI_string_cursor_utf8.hh"
#include "BLI_string_ref.hh"
#include "BLI_vector.hh"

namespace blender {
struct ARegion;
struct TextboxState;

namespace ui {

struct ButtonTextBox;

constexpr int textbox_minimum_visible_lines = 1;

void textbox_add_scroll(ButtonTextBox *textbox, int step);

/** Scroll the textbox to make the text cursor visible. */
void textbox_scroll_to_cursor(ButtonTextBox *textbox);

/** Moves the text cursor under the `xy` point. */
void textbox_textedit_set_cursor_pos(ButtonTextBox *textbox,
                                     const ARegion *region,
                                     const float2 xy);

/** Returns the index of the line which contains the string offset. */
int textbox_wrapped_line_index_from_char_offset(Span<StringRef> lines, int offset);

/**
 * Moves te cursor in the textbox one line up/down and tries to maintain the horizontal offset in
 * pixels from the current line.
 */
void textbox_jump_line(ButtonTextBox *textbox,
                       eStrCursorJumpDirection direction,
                       const bool select);

/**
 * Wraps input text into lines, if the button is in text editing mode it will insert and wrap
 * ongoing IME composition string if available. This may override active font style.
 */
Vector<StringRef> textbox_wrap_lines(ButtonTextBox *textbox);

Vector<StringRef> textbox_wrap_placeholder(ButtonTextBox *textbox);

/**
 * `code-line-numbers`: `0` when this text box shows no line numbers, otherwise how far the text starts from the
 * **widget's own left edge** (`button_text_padding()` *inside* the rectangle it is given): the band -
 * a digits-wide number field with one digit of air on each side - plus one digit of air before the
 * text. Measured in the text-box rectangle's space, like `textbox_line_number_digit_width()`.
 */
int textbox_line_number_inset(const ButtonTextBox *textbox);

/** `code-line-numbers`: the width of one digit in this text box's font - the unit the gutter is built from. */
int textbox_line_number_digit_width(const ButtonTextBox *textbox);

float textbox_grip_height();

/* Top/Bottom padding for text in a text-box. */
float textbox_vertical_padding();

TextboxState *textbox_ensure_state(ARegion *region,
                                   StringRefNull idname,
                                   const int initial_visible_lines = 3);

}  // namespace ui
}  // namespace blender
