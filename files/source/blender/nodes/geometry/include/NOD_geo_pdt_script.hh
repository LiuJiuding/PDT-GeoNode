/* SPDX-FileCopyrightText: 2026 PDT Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#pragma once

#include <string>

#include "BLI_listbase_iterator.hh"
#include "BLI_string_ref.hh"

#include "DNA_text_types.h"

namespace blender::nodes {

/**
 * The `Source` menu both PDT code nodes share (`custom1`): the code is either typed into the
 * node's `Code` field or stored in a `Script` Text datablock. The mode is authoritative - the
 * unused input is not even declared, so the node shows exactly one code entry.
 */
enum PDTSourceMode : int {
  PDT_SOURCE_CODE = 0,
  PDT_SOURCE_SCRIPT = 1,
};

/** Content of the node's `Script` Text datablock; empty when nothing is selected. */
inline std::string pdt_script_text(const bNode &node)
{
  const Text *text = reinterpret_cast<const Text *>(node.id);
  if (text == nullptr) {
    return {};
  }
  std::string result;
  for (const TextLine &line : text->lines) {
    if (line.line != nullptr) {
      result.append(line.line);
    }
    result.push_back('\n');
  }
  return result;
}

/** True when the source is empty or only whitespace (an empty Text still has one empty line). */
inline bool pdt_source_is_blank(const StringRef code)
{
  for (const char ch : code) {
    if (ch != ' ' && ch != '\t' && ch != '\r' && ch != '\n') {
      return false;
    }
  }
  return true;
}

}  // namespace blender::nodes
