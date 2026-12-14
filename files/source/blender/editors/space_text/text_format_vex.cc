/* SPDX-FileCopyrightText: 2026 Liu Jiuding
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup sptext
 *
 * VEX (PDT Wrangle) syntax highlighting for the Text editor.
 *
 * The Wrangle node's `Code` box has had VEX highlighting for a while (`pdt_wrangle_highlight.hh`);
 * the Text editor does not, and `Source = Script` means long wrangles are written there. This
 * formatter is the **same lexer** as the node's, so the two cannot drift: it rebuilds the text,
 * classifies it with `pdt_wrangle::format_code()` and writes this line's slice of the result.
 *
 * The formatter is selected by the data-block name's extension, like every other formatter in
 * this editor (`ED_text_format_get()`): name the Text `something.vex` (or `something.wrangle`).
 * There is no per-text enum in this fork, so the extension *is* the switch.
 *
 * Rebuilding the whole text per line sounds expensive, but the editor only formats lines it
 * draws and only when `TextLine.format` was invalidated (an edit), and the lexer is a single
 * linear pass. Above `PDT_VEX_FORMAT_MAX_BYTES` it degrades to formatting the line alone
 * (no multi-line comment state) rather than walking a huge file on every redraw.
 */

#include <cstring>
#include <vector>
#include <string>

#include "BLI_listbase_iterator.hh"
#include "DNA_space_types.h"
#include "DNA_text_types.h"

#include "BKE_text.h"

#include "text_format.hh"

#include "pdt_wrangle_highlight.hh"

namespace blender {

/** The registered VEX formatter (`ED_text_format_vex()` hands it out). */
static TextFormatType *vex_format = nullptr;

/** Above this, format the line on its own instead of re-lexing the whole text (see the file note). */
static constexpr size_t PDT_VEX_FORMAT_MAX_BYTES = 128 * 1024;

static char pdt_vex_format_class(const pdt_wrangle::TokenClass token)
{
  switch (token) {
    case pdt_wrangle::TokenClass::Keyword:
      return FMT_TYPE_KEYWORD;
    case pdt_wrangle::TokenClass::Type:
      return FMT_TYPE_RESERVED;
    case pdt_wrangle::TokenClass::Function:
      return FMT_TYPE_KEYWORD;
    case pdt_wrangle::TokenClass::Reference:
      return FMT_TYPE_SPECIAL;
    case pdt_wrangle::TokenClass::Number:
      return FMT_TYPE_NUMERAL;
    case pdt_wrangle::TokenClass::String:
      return FMT_TYPE_STRING;
    case pdt_wrangle::TokenClass::Comment:
      return FMT_TYPE_COMMENT;
    case pdt_wrangle::TokenClass::Error:
      return FMT_TYPE_DIRECTIVE;
    case pdt_wrangle::TokenClass::Plain:
      break;
  }
  return FMT_TYPE_DEFAULT;
}

/** One identifier's class - the editor uses this for the word under the cursor. */
static char txtfmt_vex_format_identifier(const char *str)
{
  const std::string name(str);
  if (pdt_wrangle::is_keyword(name)) {
    return FMT_TYPE_KEYWORD;
  }
  if (pdt_wrangle::is_type_name(name)) {
    return FMT_TYPE_RESERVED;
  }
  if (pdt_wrangle::is_function_name(name) || pdt_wrangle::is_indexed_function_name(name)) {
    return FMT_TYPE_KEYWORD;
  }
  return FMT_TYPE_DEFAULT;
}

static void txtfmt_vex_format_line(SpaceText *st, TextLine *line, const bool do_next)
{
  if (st == nullptr || st->text == nullptr || line == nullptr) {
    return;
  }
  Text *text = st->text;

  /* Flatten every line (tabs become spaces) and keep this line's offset, so the classification
   * indexes the same characters the drawer will. */
  FlattenString fs;
  std::string code;
  size_t offset = 0;
  int flattened_len = 0;
  bool found = false;
  for (TextLine &l : text->lines) {
    const int len = flatten_string(st, &fs, l.line);
    if (&l == line) {
      offset = code.size();
      flattened_len = len;
      found = true;
    }
    code.append(fs.buf, size_t(len));
    code.push_back('\n');
    if (&l == line) {
      found = true;
      /* Only the text **up to** this line matters: what colours this line is the state it started
       * in (an open block comment or string above it), and nothing below can change that. */
      break;
    }
  }
  flatten_string_free(&fs);
  if (!found) {
    return;
  }

  if (!text_check_format_len(line, uint(flattened_len))) {
    return;
  }

  pdt_wrangle::FormatArray format;
  if (code.size() <= PDT_VEX_FORMAT_MAX_BYTES) {
    format = pdt_wrangle::format_code(code);
  }
  else {
    /* Fall back to the single line: no multi-line comment state, but bounded work. */
    format = pdt_wrangle::format_code(code.substr(offset, size_t(flattened_len)));
    offset = 0;
  }

  char *fmt = line->format;
  for (int i = 0; i < flattened_len; i++) {
    const size_t index = offset + size_t(i);
    fmt[i] = (index < format.size()) ? pdt_vex_format_class(format[index]) : FMT_TYPE_DEFAULT;
  }
  fmt[flattened_len] = '\0';
  /* The result already accounts for the whole text, so there is nothing to propagate. */
  fmt[flattened_len + 1] = FMT_CONT_NOP;
  (void)do_next;
}

void ED_text_format_register_vex()
{
  static TextFormatType tft = {nullptr};
  static const char *ext[] = {"vex", "wrangle", nullptr};

  /* Ctrl+Space offers the language's own vocabulary. It is **the VM's table** (`kFunctions()` is
   * what the compiler and the reference page are checked against, `kIndexedFunctionNames()` the
   * topology/channel family), so a function that compiles is a function that completes. */
  static std::vector<const char *> words = []() {
    std::vector<const char *> list;
    for (const pdt_wrangle::FunctionInfo &function : pdt_wrangle::kFunctions()) {
      list.push_back(function.name);
    }
    for (const char *name : pdt_wrangle::kIndexedFunctionNames()) {
      list.push_back(name);
    }
    static const char *const keywords[] = {
        "if", "else", "for", "while", "break", "continue",
        "float", "int", "vector", "quat", "matrix",
    };
    for (const char *keyword : keywords) {
      list.push_back(keyword);
    }
    list.push_back(nullptr);
    return list;
  }();

  tft.format_identifier = txtfmt_vex_format_identifier;
  tft.format_line = txtfmt_vex_format_line;
  tft.ext = ext;
  /* `break` / `continue` are the only statements that care, and Ctrl+/ inserts this. */
  tft.comment_line = "//";
  tft.words = const_cast<const char **>(words.data());

  ED_text_format_register(&tft);
  vex_format = &tft;
}

TextFormatType *ED_text_format_vex()
{
  /* Set at registration, so a caller can ask "is this text VEX" without repeating the
   * extension rules (`text_vex_hint.cc` does exactly that). Null before registration. */
  return vex_format;
}

}  // namespace blender
