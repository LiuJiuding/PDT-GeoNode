"""`code-completion`: structural guards for the Code box's function list and signature hint.

    blender.exe -b --factory-startup --python-exit-code 1 --python tools/pdt/tests/test_wrangle_completion.py

Same split as `test_wrangle_code_box.py`, for the same measured reason (2026-10-09): a text box
cannot be driven headlessly - a simulated `LEFTMOUSE` never puts it into its editing state, so
neither keys nor pixels can be exercised from a script. So:

* the **rule** - which prefix matches, which candidate is selected, what accepting writes, which
  call the caret is inside of and which parameter that is - is a Blender-free function in
  `pdt_wrangle_suggest.hh`, asserted in `wrangle_engine_selftest.cpp` (behaviour, not structure);
* the **wiring** is what this file guards: the drawer's use sites (the list, the signature strip and
  the fact that both stay inside the field's own scissor), the five key branches, the shared runtime
  that keeps the highlight between an event and a redraw, and the theme-colour discipline. The eye
  check is the user's (there is no pixel assertion for a popup).

It also guards the **documentation side of the same table**: `manual/reference/wrangle_functions.md`
must carry every signature verbatim, so the popup, the reference page and the compiler cannot drift
apart (the popup used to show pre-`domain` signatures long after the language grew them).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
UI = REPO / "source" / "blender" / "editors" / "interface"
NODE = REPO / "source" / "blender" / "nodes" / "geometry" / "nodes" / "custom"

CHECKS = 0
FAILURES: list[str] = []


def check(label, actual, expected):
    global CHECKS
    CHECKS += 1
    ok = actual == expected
    print(f"{'OK  ' if ok else 'FAIL'} {label}" + ("" if ok else f"   got {actual!r}, want {expected!r}"))
    if not ok:
        FAILURES.append(label)


def check_true(label, condition):
    check(label, bool(condition), True)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def body_of(text: str, signature: str) -> str:
    """The text of one function: from its signature to the closing brace in column 0."""
    start = text.index(signature)
    end = text.index("\n}\n", start)
    return text[start:end]


def main():
    suggest_hh = read(NODE / "pdt_wrangle_suggest.hh")
    widgets_cc = read(UI / "interface_widgets.cc")
    handlers_cc = read(UI / "interface_handlers.cc")

    # ------------------------------------------------------------------ one table, two users
    check_true("completion the rule lives in its own Blender-free header",
               "namespace pdt_wrangle" in suggest_hh and "#include \"pdt_wrangle_highlight.hh\"" in suggest_hh)
    check_true("completion the drawer includes it",
               "pdt_wrangle_suggest.hh" in widgets_cc)
    check_true("completion the key handler includes it",
               "pdt_wrangle_suggest.hh" in handlers_cc)
    check_true("completion both go through the same runtime accessor",
               "pdt_wrangle::completion_runtime()" in widgets_cc and
               "pdt_wrangle::completion_runtime()" in handlers_cc)

    # ------------------------------------------------------------ the drawer: list + signature
    textbox_draw = body_of(widgets_cc, "static void widget_draw_textbox(")
    check_true("completion only the Code box draws it (the syntax-highlight flag)",
               "textbox->syntax_highlight && but->editstr" in textbox_draw)
    check_true("completion the drawer asks the rule for the list",
               "pdt_wrangle::completion_state(" in textbox_draw)
    check_true("completion and for the call the caret is inside of",
               "pdt_wrangle::signature_hint(" in textbox_draw)
    check_true("completion the signature strip splits into three coloured runs",
               "pdt_wrangle::signature_pieces(" in textbox_draw)
    check_true("completion the selected argument uses the theme's function colour",
               "TH_SYNTAX_B" in textbox_draw)

    # Inside the field's scissor: the text loop ends, the list is drawn, and only then the previous
    # scissor is restored - that is what keeps the list inside the box instead of over the node.
    text_loop_end = textbox_draw.index("    rect.xmin = line_left;")
    completion_draw = textbox_draw.index("    if (completion.visible && panel_right - text_left > 60)")
    scissor_restore = textbox_draw.index("  GPU_scissor(scissor[0], scissor[1], scissor[2], scissor[3]);")
    check_true("completion is drawn after the text", text_loop_end < completion_draw)
    check_true("completion is drawn inside the field's own scissor (not over the node)",
               completion_draw < scissor_restore)
    check_true("completion takes its colours from the widget/theme, never a literal",
               "immUniformColor3f(" not in textbox_draw and "immUniformColor4f(" not in textbox_draw)

    # ---------------------------------------------------------------- the keys: five branches
    code_box = body_of(handlers_cc, "static bool textedit_is_wrangle_code_box(")
    check_true("completion the box is still recognised by its own flag",
               "syntax_highlight" in code_box)

    up = handlers_cc[handlers_cc.index("        if (textbox && event->type == EVT_UPARROWKEY) {"):]
    up = up[: up.index("textbox_jump_line")]
    check_true("completion Up moves the highlight before it jumps a line",
               "textedit_wrangle_completion_move(but, text_edit, -1)" in up and
               "textedit_is_wrangle_code_box(but, data)" in up)

    down = handlers_cc[handlers_cc.index("        if (textbox && event->type == EVT_DOWNARROWKEY) {"):]
    down = down[: down.index("textbox_jump_line")]
    check_true("completion Down does the same in the other direction",
               "textedit_wrangle_completion_move(but, text_edit, 1)" in down)

    space = handlers_cc[handlers_cc.index("      case EVT_SPACEKEY:"):]
    space = space[: space.index("      case EVT_TABKEY:")]
    check_true("completion Ctrl+Space toggles the full list on the Code box only",
               "event->modifier & KM_CTRL" in space and
               "textedit_is_wrangle_code_box(but, data)" in space and
               "runtime.forced = !runtime.forced;" in space)

    tab = handlers_cc[handlers_cc.index("      case EVT_TABKEY:"):]
    tab = tab[: tab.index("      case EVT_ZKEY:")]
    accept = tab.index("textedit_wrangle_accept_completion(but, data->text_edit)")
    indent = tab.index("textedit_wrangle_apply(but, data->text_edit, false, false)")
    check_true("completion Tab accepts before it indents", accept < indent)
    check_true("completion and only without a modifier", "event->modifier == 0" in tab[:accept])

    escape = handlers_cc[handlers_cc.index("    case EVT_ESCKEY:"):]
    escape = escape[: escape.index("data->cancel = true;")]
    check_true("completion Esc closes the list instead of cancelling the edit",
               "textedit_wrangle_completion(but, data->text_edit).visible" in escape and
               "dismissed = true" in escape)

    # ------------------------------------------------------------- accepting and session state
    accept_body = body_of(handlers_cc, "static bool textedit_wrangle_accept_completion(")
    check_true("completion accepting writes name( through the text box's own setter",
               "accept_completion(" in accept_body and "textedit_string_set(but, text_edit," in accept_body)
    check_true("completion the caret lands inside the parentheses",
               "but->pos = accept.cursor;" in accept_body)
    begin = body_of(handlers_cc, "static void textedit_begin(")
    end = body_of(handlers_cc, "static void textedit_end(")
    check_true("completion a session starts with the list closed",
               "pdt_wrangle::completion_runtime() = pdt_wrangle::CompletionRuntime{};" in begin)
    check_true("completion and leaving the box clears it again",
               "pdt_wrangle::completion_runtime() = pdt_wrangle::CompletionRuntime{};" in end)

    # --------------------------------------------------------------- the text box's font
    # The `Code` box draws its coloured runs itself, but with **Blender's own text box font**:
    # no second font instance, no extra letter spacing, and the click-to-caret mapping is the
    # stock one on the same BLF font. The face, spacing and caret are what a normal String field
    # shows (2026-10-27: the monospaced/letter-spaced variant was removed on the user's call).
    style_cc = read(UI / "interface_style.cc")
    textbox_cc = read(UI / "buttons" / "interface_textbox.cc")
    check_true("code-font no second font instance is loaded for the Code box",
               "blf_code_font" not in style_cc and "BLF_letter_spacing" not in style_cc)
    check_true("code-font the box measures with the widget font (one fontstyle helper)",
               textbox_cc.count("textbox_fontstyle(") >= 5 and
               "syntax_highlight" not in body_of(textbox_cc, "static uiFontStyle textbox_fontstyle("))
    check_true("code-font the drawer paints with the style's own BLF font",
               "const int text_font = fontstyle_blf_id(fstyle);" in widgets_cc)
    check_true("code-font click-to-caret is Blender's own mapping on that font",
               "BLF_str_offset_from_cursor_position(" in textbox_cc and
               "textbox_code_offset_from_x" not in textbox_cc)
    check_true("code-font the gutter and the caret use the same face as the text",
               "draw_gutter_number" in widgets_cc and
               "BLF_str_offset_to_cursor(text_font" in widgets_cc)

    # ------------------------------------------------- the table and the reference page agree
    # The popup draws `signature`; the manual page prints it. Asserting the same strings in both
    # places is what stops the popup from showing yesterday's argument list (`fpoint(0, name, index)`
    # while the compiler demanded `fpoint(0, domain, name, index)`), and what makes a new function
    # show up in the reference page in the same commit.
    reference = read(REPO / "tools" / "pdt" / "docs" / "manual" / "reference" / "wrangle_functions.md")
    node_page = read(REPO / "tools" / "pdt" / "docs" / "manual" / "nodes" / "pdt_wrangle.md")
    entries = re.findall(r'\{"([a-z_0-9]+)", "([^"]*)"', suggest_hh)
    declared = len(re.findall(r'\{"[a-z_0-9]+", "', suggest_hh))
    check("completion every table entry is parsed", len(entries), declared)

    missing = [(name, signature) for name, signature in entries if signature not in reference]
    check_true(f"completion the reference page carries all {len(entries)} signatures verbatim",
               not missing)
    if missing:
        print("      missing:", ", ".join(name for name, _signature in missing))
    check_true("completion the node page links the reference page",
               "../reference/wrangle_functions.md" in node_page)
    check_true("completion both pages quote the table's function count",
               f"{len(entries)} 个函数" in reference and f"{len(entries)} 个函数" in node_page)

    print(f"== test_wrangle_completion: {CHECKS} checks, {len(FAILURES)} failure(s) ==")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
