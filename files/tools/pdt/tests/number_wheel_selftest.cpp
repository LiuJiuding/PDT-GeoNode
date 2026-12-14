/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/**
 * Standalone self-test for `interface_number_wheel.hh` (no Blender, ~2 s).
 *
 * The mapping is the whole point of the feature - "the cursor sits between the 2 and the 3 of
 * 5.23415, so a wheel notch is 0.01" - and it is pure text arithmetic, so it is tested directly
 * here instead of only through a real window.
 *
 * Build + run: tools\pdt\tests\build_number_wheel_selftest.ps1
 */

#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>

#include "interface_number_wheel.hh"

namespace nw = blender::ui::number_wheel;

static int g_checks = 0;
static int g_failed = 0;

static void check_step(const char *text, const int cursor, const double expected)
{
  const double step = nw::step_from_cursor(std::string_view(text, strlen(text)), cursor);
  const bool ok = (expected == 0.0) ? (step == 0.0) :
                                        (step > 0.0 &&
                                         std::fabs(step - expected) <= expected * 1e-12);
  g_checks++;
  if (!ok) {
    g_failed++;
    printf("FAIL step('%s', %d) = %.17g, expected %.17g\n", text, cursor, step, expected);
  }
}

static void check_text(const char *text, const int decimals, const char *expected)
{
  const std::string got = nw::text_with_decimals(std::string_view(text, strlen(text)), decimals);
  g_checks++;
  if (got != expected) {
    g_failed++;
    printf("FAIL text_with_decimals('%s', %d) = '%s', expected '%s'\n",
           text, decimals, got.c_str(), expected);
  }
}

static void check_caret(const char *text, const int cursor, const int expected_exponent)
{
  const nw::CaretPlace place = nw::caret_place(std::string_view(text, strlen(text)), cursor);
  g_checks++;
  if (!place.has_digit || place.place_exponent != expected_exponent) {
    g_failed++;
    printf("FAIL caret('%s', %d) = %d (has_digit %d), expected %d\n",
           text, cursor, place.place_exponent, int(place.has_digit), expected_exponent);
  }
}

static void check_index(const char *text, const int place_exponent, const int expected)
{
  const int index = nw::digit_index_for_place_exponent(std::string_view(text, strlen(text)),
                                                       place_exponent);
  g_checks++;
  if (index != expected) {
    g_failed++;
    printf("FAIL index('%s', %d) = %d, expected %d\n", text, place_exponent, index, expected);
  }
}

static void check_exponent(const char *text, const int cursor, const int expected)
{
  const int exponent = nw::place_exponent_at(std::string_view(text, strlen(text)), cursor);
  g_checks++;
  if (exponent != expected) {
    g_failed++;
    printf("FAIL exponent('%s', %d) = %d, expected %d\n", text, cursor, exponent, expected);
  }
}

int main()
{
  /* The example from the request: between the `2` and the `3` of 5.23415 the units are 0.01. */
  check_step("5.23415", 3, 0.01);
  check_exponent("5.23415", 3, -2);

  /* Every digit of the same number, left to right. */
  check_step("5.23415", 0, 1.0);
  check_step("5.23415", 2, 0.1);
  check_step("5.23415", 3, 0.01);
  check_step("5.23415", 4, 0.001);
  check_step("5.23415", 5, 0.0001);
  check_step("5.23415", 6, 0.00001);

  /* The caret is an insertion point: at the very end there is no digit to its right, so it means
   * one place finer than the last digit. */
  check_step("5.23415", 7, 0.000001);
  check_step("5.23415", 99, 0.000001);
  /* Before the start it clamps to the first digit. */
  check_step("5.23415", -5, 1.0);

  /* The end-of-text rule on its own: "2.87" with the caret at the end targets the 0.001 place,
   * while the same caret just before the `7` targets 0.01. */
  check_step("2.87", 4, 0.001);
  check_step("2.87", 3, 0.01);
  check_caret("2.87", 4, -3);
  /* Past a unit suffix counts as "after the last digit" as well. */
  check_step("2.87 m", 6, 0.001);
  check_step("2.87 m", 5, 0.001);
  /* Integers lose no precision by it: the end is the 0.1 place, and the integer clamp makes it 1. */
  check_step("523", 3, 0.1);
  check_step("0", 1, 0.1);
  /* A caret in front of a sign still reads the first digit. */
  check_step("-2.87", 0, 1.0);

  /* Integers count decades to the left. */
  check_step("523", 0, 100.0);
  check_step("523", 1, 10.0);
  check_step("523", 2, 1.0);
  check_step("0", 0, 1.0);

  /* A number button's drawn text carries its inline label, thousands separators and unit. */
  check_step("X: 0.12346 m", 5, 0.1);   /* the `1` */
  check_step("X: 0.12346 m", 6, 0.01);  /* the `2` */
  check_step("X: 0.12346 m", 9, 0.00001); /* the `6` */
  check_step("X: 0.12346 m", 11, 0.000001); /* past the last digit: one place finer */
  check_step("X: 0.12346 m", 12, 0.000001);
  check_step("1,234.5", 0, 1000.0);
  check_step("1,234.5", 2, 100.0);
  check_step("-5.2", 1, 1.0);

  /* A caret on the sign or the decimal point falls back to the nearest digit. */
  check_step("-5.2", 0, 1.0);
  check_step("5.2", 1, 0.1); /* the caret sits on the point: the digit to its right counts */

  /* Scientific notation shifts the mantissa; the exponent's own digits use that exponent. */
  check_step("1.5e-05", 0, 1e-5);  /* the `1` of the mantissa, shifted by the exponent */
  check_step("1.5e-05", 2, 1e-6);  /* 5 * 10^-6 */
  check_step("1.5e-05", 5, 1e-5);  /* exponent digit */
  check_step("1.5e+12", 0, 1e12);
  check_step("1.5e+12", 2, 1e11);

  /* Middle-clipped text ("5.23…15") keeps the visible prefix's places. */
  check_step("5.23\xE2\x80\xA6" "15", 4, 0.001); /* inside the ellipsis: first digit to the right */
  check_step("5.23\xE2\x80\xA6" "15", 3, 0.01);

  /* Putting the caret back on the same digit after the text was regenerated. */
  check_index("5.23415", -2, 3);  /* the `3` */
  check_index("5.23415", 0, 0);   /* the `5` */
  check_index("5.23415", -5, 6);  /* the last `5` */
  check_index("X: 0.12346 m", -1, 5);
  check_index("X: 0.12346 m", -2, 6);
  check_index("1.5e-05", -6, 2);
  check_index("1234", 3, 0);
  check_index("1234", 1, 2);
  check_index("5.2", -3, -1);     /* that place no longer exists */

  /* Round trip: every digit maps to its own place and back to its own byte index. */
  {
    const std::string_view text("5.23415");
    for (int i = 0; i < int(text.size()); i++) {
      if (!nw::is_digit(text[i])) {
        continue;
      }
      check_index("5.23415", nw::place_exponent_at(text, i), i);
    }
  }

  /* Rounding drops the trailing zero ("2.87 + 0.01" renders as "2.9"), and the caret then has no
   * digit at the edited place to stand on: pad it back to the place being edited. */
  check_text("2.9", 2, "2.90");
  check_text("2.9 m", 2, "2.90 m");
  check_text("3", 2, "3.00");
  check_text("-0.5", 3, "-0.500");
  check_text("1,234.5", 2, "1,234.50");
  check_text("2.", 2, "2.00");
  check_text("2.90", 1, "2.90");
  check_text("2.90", 2, "2.90");
  check_text("1.5e-05", 2, "1.5e-05");
  check_text("inf", 2, "inf");
  check_text("2.9", 0, "2.9");

  /* And the padded text really does give the caret a digit at that place again. */
  check_index("2.90", -2, 3);
  check_exponent("2.90", 3, -2);
  check_index("3.00", -1, 2);

  /* No digits at all means "no step", so the caller falls back to the button's own step. */
  check_step("X:", 1, 0.0);
  check_step("", 0, 0.0);
  check_step("inf", 1, 0.0);
  check_step("-inf", 2, 0.0);

  /* Absurd magnitudes clamp instead of producing a useless step. */
  check_exponent("0.000000000000000001", 20, nw::exponent_min);
  check_exponent("99999999999999999.5", 0, nw::exponent_max);

  printf("%s: %d checks, %d failed\n", g_failed == 0 ? "PASS" : "FAIL", g_checks, g_failed);
  return g_failed == 0 ? 0 : 1;
}
