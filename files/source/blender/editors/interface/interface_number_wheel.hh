/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup edinterface
 *
 * Fine numeric editing with the wheel: turn the cursor's position inside a *drawn* number into
 * the decimal place of the digit it points at.
 *
 * Kept free of Blender dependencies (and inline) so the mapping can be unit tested on its own; the
 * caller supplies the very string the button drew, so units, thousands separators,
 * scientific-notation exponents and the middle-clipping ellipsis are all handled by position.
 */

#pragma once

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <string>
#include <string_view>

namespace blender::ui::number_wheel {

/** Sane bounds for the place exponent; a notch outside of these is meaningless. */
constexpr int exponent_min = -12;
constexpr int exponent_max = 12;

inline bool is_digit(const char c)
{
  return c >= '0' && c <= '9';
}

/**
 * The digit a caret at #cursor_index refers to.
 *
 * A caret sits *between* characters, so the digit to its right is the one it is in front of, and
 * that is the digit the user means (placing the caret between the `2` and the `3` of `5.23415`
 * targets the `3`). At the end of the string the digit on its left is used instead, and if neither
 * is a digit the nearest one either way is picked (e.g. the caret on `.` or on a unit suffix).
 *
 * \return byte index of that digit in #text, or -1 when the text holds no digit at all.
 */
inline int digit_index_at(const std::string_view text, const int cursor_index)
{
  const int len = int(text.size());
  if (len == 0) {
    return -1;
  }
  const int index = std::clamp(cursor_index, 0, len);
  if (index < len && is_digit(text[index])) {
    return index;
  }
  if (index > 0 && is_digit(text[index - 1])) {
    return index - 1;
  }
  for (int i = index; i < len; i++) {
    if (is_digit(text[i])) {
      return i;
    }
  }
  for (int i = index - 1; i >= 0; i--) {
    if (is_digit(text[i])) {
      return i;
    }
  }
  return -1;
}

/**
 * Decimal place of the digit at #cursor_index, as a power of ten.
 *
 * The digits after the decimal point count one decade each (`+0.01` is exponent -2), the digits
 * before it count decades to the left, and a scientific-notation exponent shifts the whole
 * mantissa. Non-digit characters (thousands separators, unit suffixes) are skipped, and a cursor
 * on the exponent's own digits uses that exponent.
 */
inline int place_exponent_at(const std::string_view text, const int cursor_index)
{
  const int digit = digit_index_at(text, cursor_index);
  if (digit < 0) {
    return 0;
  }

  const int len = int(text.size());
  int e_index = -1;
  for (int i = 0; i < len; i++) {
    if (text[i] == 'e' || text[i] == 'E') {
      e_index = i;
      break;
    }
  }

  int exponent = 0;
  if (e_index >= 0) {
    int i = e_index + 1;
    const bool negative = (i < len && text[i] == '-');
    if (i < len && (text[i] == '+' || text[i] == '-')) {
      i++;
    }
    for (; i < len && is_digit(text[i]); i++) {
      exponent = exponent * 10 + (text[i] - '0');
    }
    if (negative) {
      exponent = -exponent;
    }
    if (digit > e_index) {
      return std::clamp(exponent, exponent_min, exponent_max);
    }
  }

  const int mantissa_len = (e_index >= 0) ? e_index : len;
  int dot_index = -1;
  for (int i = 0; i < mantissa_len; i++) {
    if (text[i] == '.') {
      dot_index = i;
      break;
    }
  }

  int place;
  if (dot_index < 0 || digit < dot_index) {
    /* Whole part: one decade per digit between it and the point. */
    const int stop = (dot_index < 0) ? mantissa_len : dot_index;
    int decade = 0;
    for (int i = digit + 1; i < stop; i++) {
      if (is_digit(text[i])) {
        decade++;
      }
    }
    place = decade;
  }
  else {
    /* Fractional part: one decade per digit from the point up to and including it. */
    int decade = 0;
    for (int i = dot_index + 1; i <= digit; i++) {
      if (is_digit(text[i])) {
        decade++;
      }
    }
    place = -decade;
  }

  return std::clamp(place + exponent, exponent_min, exponent_max);
}

/** Size of one wheel notch for a digit at #place_exponent (e.g. -2 -> 0.01). */
inline double step_at_place_exponent(const int place_exponent)
{
  return std::pow(10.0, double(place_exponent));
}

/**
 * What the text caret at #cursor_index is aiming at.
 *
 * The caret is an insertion point: the place is the one of the digit to its **right** (`5.23415`
 * with the caret between the `2` and the `3` targets the `3`, so `0.01`). When there is no digit
 * at or after the caret - it sits past the last digit, or inside a unit suffix - the caret means
 * "one place to the right of the last digit", i.e. one decade finer than it (`2.87` with the caret
 * at the end targets `0.001`). That keeps a caret parked at the end useful instead of silently
 * reusing the last digit's place.
 */
struct CaretPlace {
  /** Power of ten of the place the caret targets (only meaningful when #has_digit). */
  int place_exponent = 0;
  /** False when the text holds no digit at all ("inf", an empty field, ...). */
  bool has_digit = false;
};

inline CaretPlace caret_place(const std::string_view text, const int cursor_index)
{
  const int len = int(text.size());
  const int index = std::clamp(cursor_index, 0, len);

  /* First digit to the right of (or exactly at) the caret. */
  for (int i = index; i < len; i++) {
    if (is_digit(text[i])) {
      return {place_exponent_at(text, i), true};
    }
  }

  /* Past the last digit: one decade finer than it. */
  for (int i = len - 1; i >= 0; i--) {
    if (is_digit(text[i])) {
      return {std::clamp(place_exponent_at(text, i) - 1, exponent_min, exponent_max), true};
    }
  }
  return {};
}

/**
 * Size of one wheel notch for the digit under #cursor_index, in the units the text is displayed
 * in. Returns 0.0 when the text holds no digit.
 */
inline double step_from_cursor(const std::string_view text, const int cursor_index)
{
  const CaretPlace place = caret_place(text, cursor_index);
  return place.has_digit ? step_at_place_exponent(place.place_exponent) : 0.0;
}

/**
 * Byte index of the digit whose place is #place_exponent, for putting the text caret back on the
 * same digit after the value (and therefore the text) was regenerated. The caret is an insertion
 * point, so the index returned is the digit's own byte index, i.e. the caret sits right before it -
 * exactly the position #place_exponent_at reads the place from.
 *
 * \return -1 when the text no longer shows a digit at that place.
 */
inline int digit_index_for_place_exponent(const std::string_view text, const int place_exponent)
{
  for (int i = 0; i < int(text.size()); i++) {
    if (!is_digit(text[i])) {
      continue;
    }
    if (place_exponent_at(text, i) == place_exponent) {
      return i;
    }
  }
  return -1;
}

/**
 * Make the numeric token in #text show at least #decimals digits after the point, by inserting
 * zeros before any unit suffix: `"2.9 m"` with 2 decimals becomes `"2.90 m"`.
 *
 * This is what keeps a wheel notch at one decimal place: after `2.87 + 0.01` the regenerated text
 * would drop the trailing zero (`"2.9"`), leaving the caret no digit at the `0.01` place to stand
 * on, so the next notch would silently jump to `0.1`. Text that already has enough decimals, has
 * no numeric part, or is in scientific notation (where appending zeros is meaningless) is returned
 * unchanged.
 */
inline std::string text_with_decimals(const std::string_view text, const int decimals)
{
  if (decimals <= 0) {
    return std::string(text);
  }

  /* The numeric token: first sign/digit/point, then everything up to the last digit. */
  int start = -1;
  for (int i = 0; i < int(text.size()); i++) {
    if (is_digit(text[i]) || text[i] == '-' || text[i] == '+' || text[i] == '.') {
      start = i;
      break;
    }
  }
  if (start < 0) {
    return std::string(text);
  }
  /* Walk the numeric token: digits, one point, thousands separators; stop at the unit suffix. */
  int dot = -1;
  int last_digit = -1;
  for (int i = start; i < int(text.size()); i++) {
    const char c = text[i];
    if (is_digit(c)) {
      last_digit = i;
      continue;
    }
    if (c == '.' && dot < 0) {
      dot = i;
      continue;
    }
    if (c == ',' || c == '-' || c == '+') {
      continue;
    }
    if (c == 'e' || c == 'E') {
      /* Scientific notation: the zero-padding rule does not apply. */
      return std::string(text);
    }
    break; /* unit suffix (or anything else) starts here */
  }
  if (last_digit < 0) {
    return std::string(text);
  }

  const int have = (dot >= 0 && dot < last_digit) ? (last_digit - dot) : 0;
  if (have >= decimals) {
    return std::string(text);
  }

  std::string out(text);
  if (dot < 0) {
    out.insert(size_t(last_digit) + 1, 1, '.');
    out.insert(size_t(last_digit) + 2, size_t(decimals), '0');
  }
  else if (dot > last_digit) {
    /* "2." - a dot with nothing behind it yet. */
    out.insert(size_t(dot) + 1, size_t(decimals), '0');
  }
  else {
    out.insert(size_t(last_digit) + 1, size_t(decimals - have), '0');
  }
  return out;
}

}  // namespace blender::ui::number_wheel
