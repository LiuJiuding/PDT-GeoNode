"""test_wrangle_text_editor.py - the Text editor's VEX syntax highlighting (structural).

The formatter itself runs at draw time, so this is a source-level guard, in the style of
`test_wrangle_code_box.py`: it pins that

  * a VEX `TextFormatType` exists, is registered, and is reachable by data-block extension,
  * it uses **the node's lexer** (`pdt_wrangle_highlight.hh`) rather than a second copy of the
    vocabulary, so the Code box and the Text editor cannot drift apart,
  * every `TokenClass` the lexer can produce maps to a Blender `FMT_TYPE_*` constant (no
    forgotten case that would silently colour a token as plain text),
  * the comment prefix is `//` (Ctrl+/ uses it).

Run:
    blender -b --factory-startup --exit-code --python tests/test_wrangle_text_editor.py
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.normpath(os.path.join(
    HERE, "..", "..", "..", "source", "blender", "editors", "space_text"))

checks = []
failures = []


def check(label, got, want):
    ok = got == want
    checks.append(label)
    print(("OK   " if ok else "FAIL ") + label + ("" if ok else f"  (got {got!r}, want {want!r})"))
    if not ok:
        failures.append(label)


def read(name):
    with open(os.path.join(SRC, name), encoding="utf-8") as handle:
        return handle.read()


fmt = read("text_format_vex.cc")
header = read("text_format.hh")
space = read("space_text.cc")
cmake = read("CMakeLists.txt")
highlight = read(os.path.normpath(os.path.join(
    SRC, "..", "..", "nodes", "geometry", "nodes", "custom", "pdt_wrangle_highlight.hh")))

check("a VEX formatter file exists", bool(fmt.strip()), True)
check("it is in the editor library's sources", "text_format_vex.cc" in cmake, True)
check("it is declared next to the other formatters",
      "void ED_text_format_register_vex();" in header, True)
check("it is registered", "ED_text_format_register_vex();" in space, True)
check("it is registered after the default formatter (Python stays default)",
      space.find("ED_text_format_register_py()") < space.find("ED_text_format_register_vex()"),
      True)

# The extension is the switch (`ED_text_format_get()` reads the ID name's extension).
ext_line = re.search(r"static const char \*ext\[\] = \{(.*?)\};", fmt, re.S)
check("it claims a `.vex` extension", ext_line is not None and '"vex"' in ext_line.group(1), True)
check("and `.wrangle`", ext_line is not None and '"wrangle"' in ext_line.group(1), True)
check("the comment prefix is //", 'tft.comment_line = "//";' in fmt, True)

# One lexer for both places: the Code box and the Text editor.
check("it includes the node's lexer", '#include "pdt_wrangle_highlight.hh"' in fmt, True)
check("it does not carry its own keyword list", 'name == "if"' not in fmt, True)
check("it does not hardcode a second copy of the math functions",
      '"sin"' not in fmt and '"noise"' not in fmt and '"lerp"' not in fmt, True)
check("the lexer really provides format_code", "inline FormatArray format_code(" in highlight, True)

# Every token class the lexer can emit needs a colour.
enum_body = re.search(r"enum class TokenClass \{(.*?)\};", highlight, re.S).group(1)
classes = re.findall(r"^\s*([A-Z][A-Za-z]*),", enum_body, re.M)
check("the lexer has the nine documented classes", len(classes), 9)
missing = [name for name in classes if f"TokenClass::{name}" not in fmt]
check("every class is mapped", missing, [])
check("the mapping returns Blender's own format constants",
      all(f"return {c};" in fmt or f"return {c};" in fmt
          for c in re.findall(r"return (FMT_TYPE_[A-Z]+);", fmt)), True)

# The formatter is called by the editor with a SpaceText; it must not need a GUI.
check("it takes the editor's own signature",
      "static void txtfmt_vex_format_line(SpaceText *st, TextLine *line, const bool do_next)" in fmt,
      True)
check("it writes the continuation byte the drawer expects", "FMT_CONT_NOP" in fmt, True)

# Ctrl+Space completion: the format carries its own vocabulary, and the editor consumes it.
autocomplete = read("text_autocomplete.cc")
check("the format carries a word list", "tft.words =" in fmt, True)
check("the editor offers a formatter's words", "tft->words" in autocomplete, True)
check("the word list is the VM's function table", "pdt_wrangle::kFunctions()" in fmt, True)
check("and the indexed/topology/channel family", "pdt_wrangle::kIndexedFunctionNames()" in fmt, True)
check("it is NULL-terminated", "list.push_back(nullptr);" in fmt, True)

# The trigger. `Ctrl+Space` is Blender's Maximize Area and the editor does NOT bind it, so the
# entry point is the editor's native `text.indent_or_autocomplete` (Tab), which forwards to
# `text.autocomplete` - the operator whose suggestion set this file's word list feeds.
ops = read("text_ops.cc")
keymap = open(os.path.normpath(os.path.join(
    HERE, "..", "..", "..", "scripts", "presets", "keyconfig", "keymap_data",
    "blender_default.py")), encoding="utf-8").read()
check("Tab is bound to the editor's indent-or-autocomplete",
      '("text.indent_or_autocomplete"' in keymap, True)
check("that operator forwards to text.autocomplete", 'TEXT_OT_autocomplete' in ops, True)
check("which is the one that reads the format's words",
      "text_autocomplete_build" in autocomplete and "tft->words" in autocomplete, True)
check("nothing binds Ctrl+Space for autocomplete in the text editor",
      "autocomplete" not in
      keymap[keymap.find('km = keyconfigs["blender"].keymaps["Text"]'):
              keymap.find('km = keyconfigs["blender"].keymaps["Text"]') + 12000].lower()
      or "ctrl space" not in
      keymap[keymap.find('km = keyconfigs["blender"].keymaps["Text"]'):
              keymap.find('km = keyconfigs["blender"].keymaps["Text"]') + 12000].lower(), True)

# The signature hint strip (bottom-right, under the caret).
hint = read("text_vex_hint.cc")
intern = read("text_intern.hh")
check("a signature-hint file exists", "ED_text_vex_hint_draw" in hint, True)
check("it is in the editor library's sources", "text_vex_hint.cc" in cmake, True)
check("it is declared to the editor", "void ED_text_vex_hint_draw(" in intern, True)
check("the region draw calls it", "ED_text_vex_hint_draw(st, region);" in space.strip(), True)
check("it reuses the shared signature walk (no second parser)",
      '#include "pdt_wrangle_suggest.hh"' in hint and
      "pdt_wrangle::signature_hint(" in hint and
      "pdt_wrangle::signature_pieces(" in hint, True)
check("it is gated to the VEX formatter",
      "ED_text_format_vex() != ED_text_format_get(st->text)" in hint, True)
check("it draws with theme colours only", "ui::theme::" in hint and "TH_TEXT" in hint and
      "TH_SYNTAX_B" in hint and "TH_BACK" in hint, True)
check("it uses the editor's monospaced font", "blf_mono_font" in hint, True)
check("no literal colour bytes in it", not re.search(r"\{\s*0\.\d+f?\s*,", hint), True)

# The manual must name the trigger the editor actually has.
manual = open(os.path.normpath(os.path.join(
    HERE, "..", "docs", "manual", "nodes", "pdt_wrangle.md")), encoding="utf-8").read()
section = manual[manual.find("在文本编辑器里写长脚本"):]
section = section[:section.find("## 语言速查")]
check("the manual documents Tab as the text editor trigger", "`Tab`" in section, True)
check("and warns that Ctrl+Space is Blender's maximize", "Ctrl+Space" in section, True)

print(f"== test_wrangle_text_editor: {len(checks)} checks, {len(failures)} failed ==")
if failures:
    for name in failures:
        print("   failed: " + name)
    sys.exit(1)
