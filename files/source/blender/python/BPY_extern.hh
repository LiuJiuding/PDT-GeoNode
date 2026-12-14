/* SPDX-FileCopyrightText: 2023 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup python
 */

#pragma once

#include <cstdint>
#include <optional>
#include <string>
#include <vector>

#include "BLI_sys_types.hh"

#ifdef WITH_INTERNATIONAL
#  include "BLI_string_ref.hh"
#endif

namespace blender {

struct ARegionType;
struct AnimationEvalContext;
struct ChannelDriver; /* DNA_anim_types.h */
struct ID;            /* DNA_ID.h */
struct ListBase;      /* DNA_listBase.h */
struct Object;        /* DNA_object_types.h */
struct PathResolvedRNA;
struct Text;              /* defined in DNA_text_types.h */
struct bConstraint;       /* DNA_constraint_types.h */
struct bConstraintOb;     /* DNA_constraint_types.h */
struct bConstraintTarget; /* DNA_constraint_types.h */
struct bContext;
struct bContextDataResult;
struct StructRNA;
struct wmWindowManager;

/* global interpreter lock */

using BPy_ThreadStatePtr = void *;

/**
 * Analogue of #PyEval_SaveThread()
 */
[[nodiscard]] BPy_ThreadStatePtr BPY_thread_save();
/**
 * Analogue of #PyEval_RestoreThread()
 */
void BPY_thread_restore(BPy_ThreadStatePtr tstate);

/** Our own wrappers to #Py_BEGIN_ALLOW_THREADS / #Py_END_ALLOW_THREADS */
#define BPy_BEGIN_ALLOW_THREADS \
  { \
    BPy_ThreadStatePtr _bpy_saved_tstate = BPY_thread_save(); \
    (void)0
#define BPy_END_ALLOW_THREADS \
  BPY_thread_restore(_bpy_saved_tstate); \
  } \
  (void)0

/**
 * Print the Python backtrace of the current thread state.
 *
 * Should be safe to call from anywhere at any point, may not output anything if there is no valid
 * python thread state available.
 */
void BPY_thread_backtrace_print();

void BPY_text_free_code(Text *text);
/**
 * Needed so the #Main pointer in `bpy.data` doesn't become out of date.
 */
void BPY_modules_update();
void BPY_modules_load_user(bContext *C);

void BPY_app_handlers_reset(bool do_all);

/**
 * Run on exit to free any cached data.
 */
void BPY_driver_exit();

/**
 * Update function, it gets rid of python-drivers global dictionary: `bpy.app.driver_namespace`,
 * forcing #BPY_driver_exec to recreate it. Use this when loading a new `.blend` file
 * so any variables setup by the previous blend file are cleared.
 */
void BPY_driver_reset();

/**
 * This evaluates Python driver expressions, `driver_orig->expression`
 * is a Python expression that should evaluate to a float number, which is returned.
 */
[[nodiscard]] float BPY_driver_exec(PathResolvedRNA *anim_rna,
                                    ChannelDriver *driver,
                                    ChannelDriver *driver_orig,
                                    const AnimationEvalContext *anim_eval_context);

/* `bpy_geo_sop.cc` */

/** Wire codes of one Python SOP attribute buffer; must match `scripts/modules/pdt_geo_sop.py`. */
enum PyGeoSOPAttrType : int32_t {
  PY_GEO_SOP_ATTR_BOOL = 0,
  PY_GEO_SOP_ATTR_INT = 1,
  PY_GEO_SOP_ATTR_FLOAT = 2,
  PY_GEO_SOP_ATTR_FLOAT2 = 3,
  PY_GEO_SOP_ATTR_FLOAT3 = 4,
};

/** Wire codes of one Python SOP channel; must match `scripts/modules/pdt_geo_sop.py`. */
enum PyGeoSOPChannelType : int32_t {
  PY_GEO_SOP_CHANNEL_FLOAT = 0,
  PY_GEO_SOP_CHANNEL_INT = 1,
  PY_GEO_SOP_CHANNEL_VECTOR = 2,
  PY_GEO_SOP_CHANNEL_STRING = 3,
};

/** One channel value handed to the script (`channels["name"]`). */
struct PyGeoSOPChannel {
  const char *name = nullptr;
  int32_t type = PY_GEO_SOP_CHANNEL_FLOAT;
  /** float: `value[0]`; int: `value[0]` (truncated); vector: xyz. */
  float value[3] = {0.0f, 0.0f, 0.0f};
  /** string channels only (must outlive the call). */
  const char *text = nullptr;
};

/**
 * One attribute handed to the script. \a data holds `num_points * components` elements of
 * \a type; the script may write it in place (the node copies it back afterwards).
 */
struct PyGeoSOPAttribute {
  const char *name = nullptr;
  int32_t type = PY_GEO_SOP_ATTR_FLOAT;
  int32_t components = 1;
  void *data = nullptr;
};

/** One attribute produced by the script (existing ones included; new ones are created). */
struct PyGeoSOPAttributeOut {
  std::string name;
  int32_t type = PY_GEO_SOP_ATTR_FLOAT;
  int32_t components = 1;
  std::vector<uint8_t> data;
};

/**
 * The topology the script wants for the output stream (v2: `add_point` / `add_face` /
 * `add_edge` / `remove_*`). Only filled when the script actually changed topology; the node
 * then rebuilds the mesh from these arrays (the mesh is not touched while the script runs).
 */
struct PyGeoSOPTopologyOut {
  bool dirty = false;
  int32_t num_points = 0;
  /** `num_faces + 1` offsets into #corner_verts. */
  std::vector<int32_t> face_offsets;
  /** `num_corners` point indices. */
  std::vector<int32_t> corner_verts;
  /** `2 * num_edges` point indices (flat pairs). */
  std::vector<int32_t> edge_verts;
  std::vector<PyGeoSOPAttributeOut> face_attributes;
  std::vector<PyGeoSOPAttributeOut> edge_attributes;
  std::vector<PyGeoSOPAttributeOut> corner_attributes;
};

/**
 * One geometry stream handed to the script (`geo_0` … `geo_3`).
 *
 * Stream 0 is the output stream and is the only writable one: the script moves its positions
 * and attributes in place and the node applies them afterwards. Streams 1..3 are read-only
 * copies -- the script sees them as non-writable numpy arrays, nothing is written back.
 */
struct PyGeoSOPStream {
  bool has_geometry = false;
  bool has_mesh = false;
  bool writable = false;
  int32_t num_points = 0;
  /** `num_points * 3` floats; in/out for a writable stream, ignored otherwise. */
  float *positions = nullptr;
  /* Topology (read-only; `face_offsets_num` is `num_faces + 1`). */
  const int32_t *face_offsets = nullptr;
  int32_t face_offsets_num = 0;
  const int32_t *corner_verts = nullptr;
  int32_t corner_verts_num = 0;
  const int32_t *edge_verts = nullptr;
  int32_t edge_verts_num = 0;
  /* Attributes per domain. */
  const PyGeoSOPAttribute *point_attributes = nullptr;
  int32_t point_attributes_num = 0;
  const PyGeoSOPAttribute *face_attributes = nullptr;
  int32_t face_attributes_num = 0;
  const PyGeoSOPAttribute *edge_attributes = nullptr;
  int32_t edge_attributes_num = 0;
  const PyGeoSOPAttribute *corner_attributes = nullptr;
  int32_t corner_attributes_num = 0;
};

/** The result for the writable stream: positions come back through `positions`, this carries
 * the attributes the script's container held (existing ones included, new ones created). */
struct PyGeoSOPStreamOut {
  std::vector<PyGeoSOPAttributeOut> attributes;
  std::vector<PyGeoSOPAttributeOut> face_attributes;
  std::vector<PyGeoSOPAttributeOut> edge_attributes;
  std::vector<PyGeoSOPAttributeOut> corner_attributes;
  /** `num_points * 3` floats: the positions the script left (stream 0). */
  std::vector<float> positions;
  PyGeoSOPTopologyOut topology;
};

/**
 * Run one whole-geometry Python SOP program during geometry evaluation.
 *
 * The program is `scripts/modules/pdt_geo_sop.py`'s `run()`, which injects `geo_0`…`geo_3`
 * (and later `channels`, `pdt`) and executes the user source once (no per-element Python).
 * `bpy` is not available to the script; the API is plain numpy arrays, so this is safe to
 * call from a non-main thread (the interpreter is entered with #PyGILState_Ensure and the
 * call is serialized).
 *
 * \param source: Python source, UTF-8. Compiled and executed once.
 * \param streams: the geometry streams, index 0 first.
 * \param channels: channel values (`channels["name"]`), read from the node's value sockets.
 * \param r_output: attributes of stream 0 after the run; the caller applies them.
 * \param r_error: set to a human readable error when the function returns false.
 * \return true when the script ran without raising.
 */
[[nodiscard]] bool BPY_geo_sop_run(const char *source,
                                   const PyGeoSOPStream *streams,
                                   int streams_num,
                                   const PyGeoSOPChannel *channels,
                                   int channels_num,
                                   PyGeoSOPStreamOut &r_output,
                                   std::string &r_error);

/**
 * Acquire the global-interpreter-lock (GIL) and wrap `Py_DECREF`.
 * as there are some cases when this needs to be called outside the Python API code.
 */
void BPY_DECREF(void *pyob_ptr);

void BPY_DECREF_RNA_INVALIDATE(void *pyob_ptr);
[[nodiscard]] bool BPY_context_member_get(bContext *C,
                                          const char *member,
                                          bContextDataResult *result);
/**
 * Set the global `bpy.context` for Python.
 * \param C: The context to set. In rare cases C can be null.
 */
void BPY_context_set(bContext *C);
/**
 * Use for updating while a python script runs - in case of file load.
 * \param C: The context to activate as `bpy.context`. In rare cases C can be null.
 */
void BPY_context_update(bContext *C);

/**
 * Use for `CTX_*_set(..)` functions need to set values which are later read back as expected.
 * In this case we don't want the Python context to override the values as it causes problems
 * see #66256.
 *
 * \param dict_p: A pointer to #bContext.data.py_context so we can assign a new value.
 * \param dict_orig: The value of #bContext.data.py_context_orig to check if we need to copy.
 */
void BPY_context_dict_clear_members_array(void **dict_p,
                                          void *dict_orig,
                                          const char *context_members[],
                                          uint context_members_len);

void BPY_id_release(ID *id);

/**
 * Free (actually dereference) the Python type object representing the given #StrucRNA type,
 * if it is defined.
 */
void BPY_free_srna_pytype(StructRNA *srna);

/**
 * Avoids duplicating keyword list.
 */
[[nodiscard]] bool BPY_string_is_keyword(const char *str);

/**
 * Get current Python stack location.
 * Returns a string like `filename.py:123` if available, #std::nullopt otherwise.
 */
[[nodiscard]] std::optional<std::string> BPY_python_current_file_and_line();

/* `bpy_rna_callback.cc` */

void BPY_callback_screen_free(ARegionType *art);
void BPY_callback_wm_free(wmWindowManager *wm);

/* I18n for addons */
#ifdef WITH_INTERNATIONAL
[[nodiscard]] std::optional<StringRefNull> BPY_app_translations_py_pgettext(StringRef msgctxt,
                                                                            StringRef msgid);
#endif

}  // namespace blender
