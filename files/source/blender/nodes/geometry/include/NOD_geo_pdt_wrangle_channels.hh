/* SPDX-FileCopyrightText: 2026 PDT Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include <optional>
#include <string>
#include <vector>

#include "BLI_string_ref.hh"
#include "BLI_ustring.hh"

#include "DNA_node_types.h"

#include "NOD_geo_pdt_script.hh"
#include "NOD_geo_pdt_wrangle.hh"
#include "NOD_socket_items.hh"

namespace blender::nodes {

/**
 * `channel-from-code`: one channel the code reads, as found by scanning the code.
 *
 * The scan is **lexical**, not a compile: the channel's own type is decided by the function that
 * reads it (`chf` a Float, `chi` an Int, `chv` a Vector, `chq` a Rotation, `chm` a Matrix, and
 * `chramp` a Float - it samples the curve wired into a Float channel), because the compiler
 * cannot know the type of a channel that does not exist yet.
 */
struct PDTChannelUse {
  std::string name;
  eNodeSocketDatatype socket_type;
};

/** The type a channel-reading function implies, or nothing when `function` is not one of them. */
inline std::optional<eNodeSocketDatatype> pdt_channel_socket_type(const StringRef function)
{
  if (function == "chf" || function == "chramp") {
    return SOCK_FLOAT;
  }
  if (function == "chi") {
    return SOCK_INT;
  }
  if (function == "chv") {
    return SOCK_VECTOR;
  }
  if (function == "chq") {
    return SOCK_ROTATION;
  }
  if (function == "chm") {
    return SOCK_MATRIX;
  }
  return std::nullopt;
}

inline bool pdt_channel_name_start(const char ch)
{
  return (ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || ch == '_';
}

inline bool pdt_channel_name_char(const char ch)
{
  return pdt_channel_name_start(ch) || (ch >= '0' && ch <= '9');
}

inline void pdt_channel_skip_space(const StringRef code, int &pos)
{
  const int size = int(code.size());
  while (pos < size) {
    const char ch = code[pos];
    if (ch != ' ' && ch != '\t' && ch != '\r' && ch != '\n') {
      break;
    }
    pos++;
  }
}

/**
 * `channel-from-code`: every channel the code reads, in the order the code first names it.
 *
 * A use is a call of `chf` / `chi` / `chv` / `chq` / `chm` / `chramp` whose **name argument is a
 * string literal** - exactly what the language requires (`channel-read`). Comments and other
 * string literals are skipped, a name used twice is reported once (the first call decides the
 * type), names are case-sensitive and an empty name is ignored.
 *
 * The scan does not depend on the code compiling: the button is useful while the code still has
 * errors, and a name written as a variable is a compile error of the language anyway.
 */
inline std::vector<PDTChannelUse> pdt_wrangle_channel_uses(const StringRef code)
{
  std::vector<PDTChannelUse> uses;
  const int size = int(code.size());
  int pos = 0;
  while (pos < size) {
    const char ch = code[pos];
    /* `//` comment: to the end of the line. */
    if (ch == '/' && pos + 1 < size && code[pos + 1] == '/') {
      pos += 2;
      while (pos < size && code[pos] != '\n') {
        pos++;
      }
      continue;
    }
    /* A block comment: to its terminator, or to the end when it is unterminated. */
    if (ch == '/' && pos + 1 < size && code[pos + 1] == '*') {
      pos += 2;
      while (pos + 1 < size && !(code[pos] == '*' && code[pos + 1] == '/')) {
        pos++;
      }
      pos = (pos + 1 < size) ? pos + 2 : size;
      continue;
    }
    /* A string literal that is not a channel name: skip it whole (with `\` escapes). */
    if (ch == '"') {
      pos++;
      while (pos < size) {
        if (code[pos] == '\\' && pos + 1 < size) {
          pos += 2;
          continue;
        }
        if (code[pos] == '"') {
          pos++;
          break;
        }
        pos++;
      }
      continue;
    }
    if (!pdt_channel_name_start(ch)) {
      pos++;
      continue;
    }

    const int function_start = pos;
    while (pos < size && pdt_channel_name_char(code[pos])) {
      pos++;
    }
    const std::optional<eNodeSocketDatatype> socket_type = pdt_channel_socket_type(
        code.substr(function_start, pos - function_start));
    if (!socket_type.has_value()) {
      continue;
    }
    /* The name must be the first argument, and a literal: `chf ( "name" )`. */
    int arg = pos;
    pdt_channel_skip_space(code, arg);
    if (arg >= size || code[arg] != '(') {
      continue;
    }
    arg++;
    pdt_channel_skip_space(code, arg);
    if (arg >= size || code[arg] != '"') {
      continue;
    }
    arg++;
    std::string name;
    bool closed = false;
    while (arg < size) {
      const char name_ch = code[arg];
      if (name_ch == '\\' && arg + 1 < size) {
        /* Keep the escape as written: the compiler's own name is the text between the quotes. */
        name.push_back(name_ch);
        name.push_back(code[arg + 1]);
        arg += 2;
        continue;
      }
      if (name_ch == '"') {
        arg++;
        closed = true;
        break;
      }
      name.push_back(name_ch);
      arg++;
    }
    if (!closed || name.empty()) {
      continue;
    }
    bool already_used = false;
    for (const PDTChannelUse &use : uses) {
      if (use.name == name) {
        already_used = true;
        break;
      }
    }
    if (!already_used) {
      uses.push_back({std::move(name), *socket_type});
    }
  }
  return uses;
}

/**
 * The code the node would run, as it is stored: `Source = Script` reads the selected `Script`
 * Text datablock, otherwise the text typed into the `Code` field.
 *
 * A linked `Code` socket is not followed - the field's own text is what the button scans (the
 * evaluated string is only available while the tree is being evaluated).
 */
inline std::string pdt_wrangle_node_code(const bNode &node)
{
  if (PDTSourceMode(node.custom1) == PDT_SOURCE_SCRIPT) {
    return pdt_script_text(node);
  }
  const bNodeSocket *socket = node.input_by_identifier(UString("Code"));
  if (socket == nullptr || socket->default_value == nullptr) {
    return {};
  }
  const auto *value = static_cast<const bNodeSocketValueString *>(socket->default_value);
  return std::string(value->value);
}

/** `channel-from-code`: what one click of the button did. */
struct PDTChannelCreateResult {
  /** Names of the channels that were added, in the order the code first uses them. */
  std::vector<std::string> created;
  /** Number of distinct channel names the code reads. */
  int used = 0;
  /** How many of those the node already had (whatever their type - they are not touched). */
  int existing = 0;
};

/**
 * `channel-from-code`: add one channel for every channel name the code reads that the node does
 * not have yet.
 *
 * Existing channels are **never** removed, renamed or retyped - not even when the function that
 * reads them implies another type, and not when the code does not mention them at all (the user
 * keeps their own extra channels). The caller owns the update: tag the node property and notify,
 * the same way the channel-list operators do.
 */
inline PDTChannelCreateResult pdt_wrangle_create_missing_channels(bNodeTree &tree, bNode &node)
{
  PDTChannelCreateResult result;
  if (node.storage == nullptr) {
    return result;
  }
  const std::vector<PDTChannelUse> uses = pdt_wrangle_channel_uses(pdt_wrangle_node_code(node));
  result.used = int(uses.size());
  for (const PDTChannelUse &use : uses) {
    /* The storage pointer moves when a channel is added, so it is re-read for every use. */
    const NodeGeometryPDTWrangle &storage = *static_cast<const NodeGeometryPDTWrangle *>(
        node.storage);
    bool exists = false;
    for (int i = 0; i < storage.items_num; i++) {
      const NodeGeometryPDTWrangleItem &item = storage.items[i];
      if (item.name != nullptr && use.name == item.name) {
        exists = true;
        break;
      }
    }
    if (exists) {
      result.existing++;
      continue;
    }
    socket_items::add_item_with_socket_type_and_name<PDTWrangleItemsAccessor>(
        tree, node, use.socket_type, use.name.c_str());
    result.created.push_back(use.name);
  }
  return result;
}

}  // namespace blender::nodes
