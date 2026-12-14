/* SPDX-FileCopyrightText: 2026 PDT Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup nodes
 *
 * The `Code` box's function list and the two things built on it: **completion** (type a prefix,
 * pick a function) and the **signature hint** (what the call you are inside of expects).
 *
 * Like the lexer and the text transforms next door this header has no Blender dependency, so both
 * rules can be asserted in the standalone engine self-test - a popup cannot be asserted, the list
 * it shows and the text an accepted completion produces can. The caller (the text box's key
 * handler and its drawer) only turns the answers into an edit and into pixels.
 *
 * The table is **one entry per function the compiler accepts**, and the self-test checks that its
 * name set is exactly the compiler's (`kFunctions()` plus `kIndexedFunctionNames()`), so a new
 * function cannot ship without a line here - and a typo here cannot point at something that does
 * not compile.
 *
 * A `signature` is the compiler's argument list, not a paraphrase: `domain` / `pointdomain` / the
 * literal words are part of it, because that is what the parser demands (`fpoint(0, "mesh", "P", i)`,
 * `addpoint(0, "pointcloud", pos)`). The self-test additionally checks the shape (a parenthesis, one
 * parameter per argument the compiler takes, `domain` present on the indexed family), and the manual
 * page `manual/reference/wrangle_functions.md` is asserted to contain every signature verbatim -
 * so the popup, the reference page and the compiler cannot drift apart.
 */

#pragma once

#include "pdt_wrangle_highlight.hh"

#include <algorithm>
#include <string>
#include <string_view>
#include <vector>

namespace pdt_wrangle {

/** One function as the list shows it: the name the compiler knows, the signature a user reads, and
 * one short line saying what it does. `signature` is documentation, not the compiler's own text -
 * it follows the manual (`manual/reference/wrangle_functions.md`) so the popup and the page agree. */
struct FunctionDoc {
  const char *name;
  const char *signature;
  const char *summary;
};

/** Every function the compiler accepts, in the order the list shows them: math, the explicit
 * reads, the writes, the channels, then the rotation/matrix family. */
inline const std::vector<FunctionDoc> &kFunctionDocs()
{
  static const std::vector<FunctionDoc> table = {
      /* ---------------------------------------------------------- math library */
      {"sin", "float sin(float x)", "Sine of radians; component-wise on a vector."},
      {"cos", "float cos(float x)", "Cosine of radians; component-wise on a vector."},
      {"tan", "float tan(float x)", "Tangent of radians; component-wise on a vector."},
      {"asin", "float asin(float x)", "Arcsine, in radians."},
      {"acos", "float acos(float x)", "Arccosine, in radians."},
      {"atan", "float atan(float x)", "Arctangent, in radians."},
      {"sqrt", "float sqrt(float x)", "Square root."},
      {"exp", "float exp(float x)", "e raised to x."},
      {"log", "float log(float x)", "Natural logarithm."},
      {"log10", "float log10(float x)", "Base-10 logarithm."},
      {"abs", "float abs(float x)", "Absolute value."},
      {"floor", "float floor(float x)", "Round down to a whole number."},
      {"ceil", "float ceil(float x)", "Round up to a whole number."},
      {"round", "float round(float x)", "Round to the nearest whole number."},
      {"trunc", "float trunc(float x)", "Drop the fractional part."},
      {"fract", "float fract(float x)", "Fractional part, always positive."},
      {"sign", "float sign(float x)", "-1, 0 or 1."},
      {"radians", "float radians(float degrees)", "Degrees to radians."},
      {"degrees", "float degrees(float radians)", "Radians to degrees."},
      {"atan2", "float atan2(float y, float x)", "Angle of (x, y), in radians."},
      {"pow", "float pow(float base, float exponent)", "Power."},
      {"min", "float min(float a, float b)", "Smaller of two; also takes vectors."},
      {"max", "float max(float a, float b)", "Larger of two; also takes vectors."},
      {"step", "float step(float edge, float x)", "0 below the edge, 1 at or above it."},
      {"lerp", "float lerp(float a, float b, float t)", "Linear blend from a to b."},
      {"clamp", "float clamp(float x, float lo, float hi)", "Clamp into a range."},
      {"smoothstep", "float smoothstep(float e0, float e1, float x)", "Smooth 0..1 ramp."},
      {"fit", "float fit(float x, float oldmin, float oldmax, float newmin, float newmax)", "Remap one range onto another."},
      {"length", "float length(vector v)", "Vector length."},
      {"lensq", "float lensq(vector v)", "Squared vector length."},
      {"distance", "float distance(vector a, vector b)", "Distance between two points."},
      {"dot", "float dot(vector a, vector b)", "Dot product."},
      {"cross", "vector cross(vector a, vector b)", "Cross product."},
      {"normalize", "vector normalize(vector v)", "Unit vector (0 for a zero vector)."},
      {"rand", "float rand(float seed)", "Deterministic pseudo-random in 0..1."},
      {"noise", "float noise(float x)", "Deterministic value noise in -1..1; also takes a vector."},
      {"float", "float float(x)", "Convert to a float."},
      {"int", "int int(x)", "Convert to an int (truncates)."},
      {"vector", "vector vector(float x, float y, float z)", "Build a vector from three numbers; vector(x) gives {x, 0, 0}."},

      /* ---------------------------------------------------------- explicit reads */
      {"fpoint", "float fpoint(int geo, string domain, string name, int index)", "Read a float off a point table (mesh / curve / pointcloud / instance)."},
      {"ipoint", "int ipoint(int geo, string domain, string name, int index)", "Read an int off a point table."},
      {"vpoint", "vector vpoint(int geo, string domain, string name, int index)", "Read a vector off a point table."},
      {"qpoint", "quat qpoint(int geo, string domain, string name, int index)", "Read a rotation off a point table."},
      {"mpoint", "matrix mpoint(int geo, string domain, string name, int index)", "Read a matrix off a point table."},
      {"fprim", "float fprim(int geo, string domain, string name, int index)", "Read a float off a prim table (mesh face / curve spline)."},
      {"iprim", "int iprim(int geo, string domain, string name, int index)", "Read an int off a prim table."},
      {"vprim", "vector vprim(int geo, string domain, string name, int index)", "Read a vector off a prim table."},
      {"qprim", "quat qprim(int geo, string domain, string name, int index)", "Read a rotation off a prim table."},
      {"mprim", "matrix mprim(int geo, string domain, string name, int index)", "Read a matrix off a prim table."},
      {"npoints", "int npoints(int geo, string domain)", "Point count of the named component at the start of this evaluation."},
      {"nprimitives", "int nprimitives(int geo, string domain)", "Prim count of the named table at the start of this evaluation."},

      /* ---------------------------------------------------------- writes and topology */
      {"setpointattrib", "void setpointattrib(int geo, string domain, string name, int index, value)", "Buffer a write into the point table of a named component."},
      {"setprimattrib", "void setprimattrib(int geo, string domain, string name, int index, value)", "Buffer a write into the prim table of a named component."},
      {"addpoint", "int addpoint(int geo, string domain, vector pos)", "New point number; domain is mesh or pointcloud."},
      {"addprim", "int addprim(int geo, string domain, string pointdomain, int p0, int p1, ...)", "New face (mesh) or spline (curve); the points come from pointdomain."},
      {"removepoint", "int removepoint(int geo, string domain, int index)", "Remove a point from the named component."},
      {"removeprim", "int removeprim(int geo, string domain, int index)", "Remove a face or spline from the named table."},

      /* ---------------------------------------------------------- channels */
      {"chf", "float chf(string name)", "Read a Float channel of this node."},
      {"chi", "int chi(string name)", "Read an Int channel (floats truncate)."},
      {"chv", "vector chv(string name)", "Read a Vector channel."},
      {"chq", "quat chq(string name)", "Read a Rotation channel."},
      {"chm", "matrix chm(string name)", "Read a Matrix channel."},
      {"chramp", "float chramp(string name, float value)", "Map the value through the Float Curve wired into a channel."},

      /* ---------------------------------------------------------- rotation and matrix */
      {"quaternion", "quat quaternion(float w, float x, float y, float z)", "Build a rotation from four parts (w first)."},
      {"axis_angle_rotation", "quat axis_angle_rotation(vector axis, float angle)", "Rotation from an axis and an angle in radians."},
      {"euler_rotation", "quat euler_rotation(vector euler)", "Rotation from XYZ Euler angles in radians."},
      {"rotate_vector", "vector rotate_vector(vector v, quat r)", "Rotate a vector (no translation)."},
      {"rotate_rotation", "quat rotate_rotation(string space, quat base, quat by)", "space is \"global\" or \"local\"."},
      {"to_euler", "vector to_euler(quat r)", "Rotation to XYZ Euler angles in radians."},
      {"to_axis_angle", "void to_axis_angle(quat r, vector &axis, float &angle)", "Out params: axis and angle in radians."},
      {"axes_rotation", "quat axes_rotation(string primary_axis, string secondary_axis, vector primary, vector secondary)", "Rotation from two axes (\"x\"/\"y\"/\"z\")."},
      {"invert_rotation", "quat invert_rotation(quat r)", "The opposite rotation."},
      {"align_rotation_to_vector", "quat align_rotation_to_vector(string axis, string pivot, quat rotation, float factor, vector v)", "Turn a local axis onto v."},
      {"combine_transform", "matrix combine_transform(vector translation, quat rotation, vector scale)", "Build a 4x4 from t, r, s."},
      {"matrix_multiply", "matrix matrix_multiply(matrix a, matrix b)", "a x b."},
      {"invert_matrix", "matrix invert_matrix(matrix m)", "Inverse; the identity when not invertible."},
      {"transpose_matrix", "matrix transpose_matrix(matrix m)", "Swap rows and columns."},
      {"matrix_determinant", "float matrix_determinant(matrix m)", "Determinant of the 4x4."},
      {"separate_transform", "void separate_transform(matrix m, vector &translation, quat &rotation, vector &scale)", "Out params: t, r, s."},
  };
  return table;
}

inline const FunctionDoc *find_function_doc(const std::string_view name)
{
  for (const FunctionDoc &doc : kFunctionDocs()) {
    if (name == doc.name) {
      return &doc;
    }
  }
  return nullptr;
}

/* ------------------------------------------------------------------ */
/** \name Completion                                                    */
/* ------------------------------------------------------------------ */

/** The identifier the caret is at the end of; `start == end` when there is none. */
struct TokenSpan {
  int start = 0;
  int end = 0;
  bool valid() const
  {
    return end > start;
  }
};

inline TokenSpan token_before_cursor(const std::string &code, const int cursor)
{
  const int at = std::clamp(cursor, 0, int(code.size()));
  int start = at;
  while (start > 0 && is_ident_char(code[size_t(start - 1)])) {
    start--;
  }
  if (start == at || !is_ident_start(code[size_t(start)])) {
    return {};
  }
  /* `v@Cd` is a reference and `a.b` a member: neither is a function name being typed. */
  if (start > 0 && (code[size_t(start - 1)] == '@' || code[size_t(start - 1)] == '.')) {
    return {};
  }
  return TokenSpan{start, at};
}

/** UI state that has to survive between a key event and the next redraw. One text box is edited at
 * a time, so one instance is enough; `interface_widgets.cc` and `interface_handlers.cc` both use
 * this accessor and therefore share it. */
struct CompletionRuntime {
  /** `Ctrl+Space` asked for the whole list even without a prefix. */
  bool forced = false;
  /** `Esc` closed the list; typing a different prefix opens it again. */
  bool dismissed = false;
  int selected = 0;
  /** The prefix `selected` belongs to, so typing resets the highlight but moving does not. */
  std::string token;
};

inline CompletionRuntime &completion_runtime()
{
  static CompletionRuntime runtime;
  return runtime;
}

struct CompletionState {
  bool visible = false;
  TokenSpan token;
  std::vector<const FunctionDoc *> matches;
  int selected = 0;
};

/** The list for the caret's position. Typing two characters opens it, `Ctrl+Space` opens it with
 * no prefix at all, a prefix with no match closes it, and `Esc` keeps it closed until the prefix
 * changes. `selected` is kept in `runtime` and clamped here.
 *
 * It only opens while a name is being **typed**: with the caret in the middle of a word (the next
 * character is still an identifier) or on a word that already *is* a function name, there is
 * nothing left to complete, and a list there just covers the code. `Ctrl+Space` overrides both. */
inline CompletionState completion_state(const std::string &code,
                                       const int cursor,
                                       CompletionRuntime &runtime)
{
  CompletionState state;
  state.token = token_before_cursor(code, cursor);
  const int at = std::clamp(cursor, 0, int(code.size()));
  const std::string typed = state.token.valid() ?
                                code.substr(size_t(state.token.start),
                                            size_t(state.token.end - state.token.start)) :
                                std::string();
  if (runtime.token != typed) {
    runtime.token = typed;
    runtime.selected = 0;
    runtime.dismissed = false;
  }
  const bool at_word_end = (at >= int(code.size())) || !is_ident_char(code[size_t(at)]);
  const bool already_complete = find_function_doc(typed) != nullptr;
  const bool long_enough = (runtime.forced || typed.size() >= 2) && at_word_end &&
                           (runtime.forced || !already_complete);
  if (long_enough && !runtime.dismissed) {
    for (const FunctionDoc &doc : kFunctionDocs()) {
      if (typed.empty() ||
          std::string_view(doc.name).compare(0, typed.size(), typed) == 0)
      {
        state.matches.push_back(&doc);
      }
    }
  }
  if (state.matches.empty()) {
    runtime.selected = 0;
    return state;
  }
  state.visible = true;
  runtime.selected = std::clamp(runtime.selected, 0, int(state.matches.size()) - 1);
  state.selected = runtime.selected;
  return state;
}

struct CompletionAccept {
  std::string code;
  int cursor = 0;
};

/** What accepting `doc` does: the typed prefix becomes `name(` and the caret moves inside the
 * parentheses, which is where the signature hint takes over. */
inline CompletionAccept accept_completion(const std::string &code,
                                          const CompletionState &state,
                                          const FunctionDoc &doc)
{
  CompletionAccept out;
  const int start = std::clamp(state.token.start, 0, int(code.size()));
  const int end = std::clamp(state.token.end, start, int(code.size()));
  out.code = code.substr(0, size_t(start)) + doc.name + "(" + code.substr(size_t(end));
  out.cursor = start + int(std::string_view(doc.name).size()) + 1;
  return out;
}

/* ------------------------------------------------------------------ */
/** \name Signature hint                                                */
/* ------------------------------------------------------------------ */

struct SignatureHint {
  bool valid = false;
  const FunctionDoc *doc = nullptr;
  /** 0-based index of the argument the caret is in; clamped to the last one. */
  int arg_index = 0;
  int arg_count = 0;
  /** Byte range of that argument **inside `doc->signature`**, for drawing it highlighted. */
  int param_start = 0;
  int param_end = 0;
};

inline bool is_skipped_class(const FormatArray &format, const int index)
{
  if (index < 0 || index >= int(format.size())) {
    return false;
  }
  return format[size_t(index)] == TokenClass::String || format[size_t(index)] == TokenClass::Comment;
}

/** The call the caret is inside of: walks back to the innermost unclosed `(`, takes the identifier
 * in front of it and counts the top-level commas since. Strings and comments are skipped (their
 * `(` and `,` are not syntax), and a `;` / `{` / `}` at depth 0 ends the search - a call from an
 * earlier statement is not "the call you are in". */
inline SignatureHint signature_hint(const std::string &code, const int cursor)
{
  SignatureHint hint;
  const int at = std::clamp(cursor, 0, int(code.size()));
  const FormatArray format = format_code(code);

  int depth = 0;
  int open = -1;
  for (int i = at - 1; i >= 0; i--) {
    if (is_skipped_class(format, i)) {
      continue;
    }
    const char c = code[size_t(i)];
    if (c == ')') {
      depth++;
    }
    else if (c == '(') {
      if (depth == 0) {
        open = i;
        break;
      }
      depth--;
    }
    else if ((c == ';' || c == '{' || c == '}') && depth == 0) {
      break;
    }
  }
  if (open < 0) {
    return hint;
  }

  /* The identifier in front of the parenthesis. */
  int name_end = open;
  while (name_end > 0 && (code[size_t(name_end - 1)] == ' ' || code[size_t(name_end - 1)] == '\t' ||
                          code[size_t(name_end - 1)] == '\n' || code[size_t(name_end - 1)] == '\r'))
  {
    name_end--;
  }
  int name_start = name_end;
  while (name_start > 0 && is_ident_char(code[size_t(name_start - 1)])) {
    name_start--;
  }
  if (name_start == name_end || !is_ident_start(code[size_t(name_start)])) {
    return hint;
  }
  const FunctionDoc *doc = find_function_doc(
      std::string_view(code).substr(size_t(name_start), size_t(name_end - name_start)));
  if (doc == nullptr) {
    return hint;
  }
  hint.doc = doc;

  /* How many top-level commas are between the `(` and the caret. */
  int arg = 0;
  depth = 0;
  for (int i = open + 1; i < at; i++) {
    if (is_skipped_class(format, i)) {
      continue;
    }
    const char c = code[size_t(i)];
    if (c == '(') {
      depth++;
    }
    else if (c == ')') {
      if (depth == 0) {
        break;
      }
      depth--;
    }
    else if (c == ',' && depth == 0) {
      arg++;
    }
  }
  hint.arg_index = arg;

  /* The signature's own parameter spans: the list a reader sees must match the arguments counted
   * above, and the drawing highlights one of these. Signatures are flat (no nested calls), so a
   * simple comma split is exact. */
  const std::string_view signature(doc->signature);
  const size_t open_paren = signature.find('(');
  if (open_paren == std::string_view::npos) {
    return hint;
  }
  std::vector<std::pair<int, int>> params;
  int param_start = int(open_paren) + 1;
  for (size_t i = open_paren + 1; i < signature.size(); i++) {
    const char c = signature[i];
    if (c == ')') {
      params.emplace_back(param_start, int(i));
      break;
    }
    if (c == ',') {
      params.emplace_back(param_start, int(i));
      param_start = int(i) + 1;
    }
  }
  for (auto &param : params) {
    while (param.first < param.second && signature[size_t(param.first)] == ' ') {
      param.first++;
    }
    while (param.second > param.first && signature[size_t(param.second - 1)] == ' ') {
      param.second--;
    }
  }
  hint.arg_count = int(params.size());
  hint.valid = true;
  if (!params.empty()) {
    const int index = std::clamp(arg, 0, hint.arg_count - 1);
    hint.param_start = params[size_t(index)].first;
    hint.param_end = params[size_t(index)].second;
  }
  return hint;
}

/** The signature split around the argument the caret is in, for drawing three coloured runs. */
struct SignaturePieces {
  std::string before;
  std::string current;
  std::string after;
};

inline SignaturePieces signature_pieces(const SignatureHint &hint)
{
  SignaturePieces pieces;
  if (!hint.valid || hint.doc == nullptr) {
    return pieces;
  }
  const std::string_view signature(hint.doc->signature);
  pieces.before = std::string(signature.substr(0, size_t(hint.param_start)));
  pieces.current = std::string(
      signature.substr(size_t(hint.param_start), size_t(hint.param_end - hint.param_start)));
  pieces.after = std::string(signature.substr(size_t(hint.param_end)));
  return pieces;
}

}  // namespace pdt_wrangle
