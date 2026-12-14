/* SPDX-FileCopyrightText: 2026 PDT Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup python
 *
 * PDT Python SOP: run one whole-geometry Python program during geometry evaluation.
 *
 * This lives in `bf_python` for the same reason `BPY_driver_exec` does: the calling
 * modules (nodes / modifiers) must not include Python themselves. The geometry node
 * hands over plain float/int buffers for up to four streams, this function acquires the
 * interpreter and calls `pdt_geo_sop.run()` (shipped in `scripts/modules`), which owns the
 * user-facing `geo_0`…`geo_3` API.
 *
 * Threading: dependency-graph evaluation releases the GIL for its whole duration
 * (`deg_eval.cc`, "Release the GIL so that Python drivers can be evaluated") and may
 * evaluate several objects on different threads, so:
 *  - the interpreter is entered with #PyGILState_Ensure (never assume the GIL is held);
 *  - calls are serialized with a mutex, because the attribute buffers handed in are the
 *    caller's and two Python SOPs must not interleave inside the interpreter.
 * The script itself gets no `bpy` (see the module docstring) -- that is what makes
 * running it off the main thread acceptable.
 */

#include <algorithm>
#include <cstring>
#include <mutex>
#include <string>
#include <vector>

#include "Python.h"

#include "BPY_extern.hh"

namespace blender {

namespace {

/** Serializes every Python SOP evaluation; Python is single-threaded anyway. */
std::mutex g_geo_sop_mutex;

/** Bytes per element of one wire type, 0 for an unknown type. */
int32_t geo_sop_element_size(const int32_t type)
{
  switch (type) {
    case PY_GEO_SOP_ATTR_BOOL:
      return 1;
    case PY_GEO_SOP_ATTR_INT:
    case PY_GEO_SOP_ATTR_FLOAT:
      return 4;
    case PY_GEO_SOP_ATTR_FLOAT2:
      return 8;
    case PY_GEO_SOP_ATTR_FLOAT3:
      return 12;
    default:
      return 0;
  }
}

int32_t geo_sop_components(const int32_t type)
{
  switch (type) {
    case PY_GEO_SOP_ATTR_FLOAT2:
      return 2;
    case PY_GEO_SOP_ATTR_FLOAT3:
      return 3;
    default:
      return 1;
  }
}

/** Format (and clear) the pending Python exception as a UTF-8 string. */
std::string geo_sop_python_error()
{
  PyObject *exc_type = nullptr;
  PyObject *exc_value = nullptr;
  PyObject *exc_traceback = nullptr;
  PyErr_Fetch(&exc_type, &exc_value, &exc_traceback);
  PyErr_NormalizeException(&exc_type, &exc_value, &exc_traceback);

  std::string result = "unknown Python error";
  if (exc_value != nullptr) {
    if (PyObject *as_text = PyObject_Str(exc_value)) {
      if (const char *utf8 = PyUnicode_AsUTF8(as_text)) {
        result = utf8;
      }
      Py_DECREF(as_text);
    }
  }
  Py_XDECREF(exc_type);
  Py_XDECREF(exc_value);
  Py_XDECREF(exc_traceback);
  return result;
}

/** `{name: (type_code, bytes)}` for every attribute handed in. */
PyObject *geo_sop_build_attribute_dict(const PyGeoSOPAttribute *attributes,
                                       const int attributes_num,
                                       const int num_points)
{
  PyObject *dict = PyDict_New();
  if (dict == nullptr) {
    return nullptr;
  }
  for (int i = 0; i < attributes_num; i++) {
    const PyGeoSOPAttribute &attribute = attributes[i];
    const int32_t element_size = geo_sop_element_size(attribute.type);
    if (attribute.name == nullptr || attribute.data == nullptr || element_size == 0) {
      continue;
    }
    const Py_ssize_t size = Py_ssize_t(num_points) * element_size;
    PyObject *bytes = PyBytes_FromStringAndSize(static_cast<const char *>(attribute.data), size);
    PyObject *tuple = PyTuple_New(2);
    if (bytes == nullptr || tuple == nullptr) {
      Py_XDECREF(bytes);
      Py_XDECREF(tuple);
      Py_DECREF(dict);
      return nullptr;
    }
    PyTuple_SET_ITEM(tuple, 0, PyLong_FromLong(attribute.type));
    PyTuple_SET_ITEM(tuple, 1, bytes);
    if (PyDict_SetItemString(dict, attribute.name, tuple) != 0) {
      Py_DECREF(tuple);
      Py_DECREF(dict);
      return nullptr;
    }
    Py_DECREF(tuple);
  }
  return dict;
}

/** Parse the dict the script returned into `r_attributes`. */
bool geo_sop_read_attribute_dict(PyObject *dict,
                                 const int num_points,
                                 std::vector<PyGeoSOPAttributeOut> &r_attributes)
{
  if (dict == nullptr || !PyDict_Check(dict)) {
    return false;
  }
  PyObject *key;
  PyObject *value;
  Py_ssize_t position = 0;
  while (PyDict_Next(dict, &position, &key, &value)) {
    const char *name = PyUnicode_AsUTF8(key);
    if (name == nullptr || !PyTuple_Check(value) || PyTuple_GET_SIZE(value) != 2) {
      continue;
    }
    PyObject *py_type = PyTuple_GET_ITEM(value, 0);
    PyObject *py_bytes = PyTuple_GET_ITEM(value, 1);
    if (!PyLong_Check(py_type) || !PyBytes_Check(py_bytes)) {
      continue;
    }
    const int32_t type = int32_t(PyLong_AsLong(py_type));
    const int32_t element_size = geo_sop_element_size(type);
    if (element_size == 0) {
      continue;
    }
    const int32_t components = geo_sop_components(type);
    const Py_ssize_t expected = Py_ssize_t(num_points) * element_size;
    if (PyBytes_GET_SIZE(py_bytes) != expected) {
      continue;
    }
    PyGeoSOPAttributeOut &out = r_attributes.emplace_back();
    out.name = name;
    out.type = type;
    out.components = components;
    const char *data = PyBytes_AS_STRING(py_bytes);
    out.data.assign(reinterpret_cast<const uint8_t *>(data),
                    reinterpret_cast<const uint8_t *>(data) + expected);
  }
  return true;
}

/** Read one `bytes` object of int32 values (topology arrays). */
bool geo_sop_read_int32_array(PyObject *bytes, std::vector<int32_t> &r_values)
{
  if (bytes == nullptr || !PyBytes_Check(bytes)) {
    return false;
  }
  const Py_ssize_t size = PyBytes_GET_SIZE(bytes);
  if (size % Py_ssize_t(sizeof(int32_t)) != 0) {
    return false;
  }
  r_values.resize(size_t(size) / sizeof(int32_t));
  if (size > 0) {
    memcpy(r_values.data(), PyBytes_AS_STRING(bytes), size_t(size));
  }
  return true;
}

/** The `bytes` object the script gets for one int32 array (topology). */
PyObject *geo_sop_build_int32_bytes(const int32_t *values, const int32_t count)
{
  if (values == nullptr || count <= 0) {
    return PyBytes_FromStringAndSize("", 0);
  }
  return PyBytes_FromStringAndSize(reinterpret_cast<const char *>(values),
                                   Py_ssize_t(count) * Py_ssize_t(sizeof(int32_t)));
}

/** One dict per stream: `{has_geometry, has_mesh, writable, num_points, positions, attributes}`. */
PyObject *geo_sop_build_streams(const PyGeoSOPStream *streams, const int streams_num)
{
  PyObject *list = PyList_New(streams_num);
  if (list == nullptr) {
    return nullptr;
  }
  for (int i = 0; i < streams_num; i++) {
    const PyGeoSOPStream &stream = streams[i];
    const bool has_mesh = stream.has_mesh && (stream.positions != nullptr || stream.num_points == 0);
    const Py_ssize_t positions_size = has_mesh ? Py_ssize_t(stream.num_points) * 3 *
                                                     Py_ssize_t(sizeof(float)) :
                                                 0;
    PyObject *dict = PyDict_New();
    PyObject *positions = PyBytes_FromStringAndSize(
        reinterpret_cast<const char *>(stream.positions), positions_size);
    PyObject *num_points = PyLong_FromLong(has_mesh ? stream.num_points : 0);
    PyObject *attributes = geo_sop_build_attribute_dict(
        stream.point_attributes, stream.point_attributes_num, stream.num_points);
    if (dict == nullptr || positions == nullptr || num_points == nullptr ||
        attributes == nullptr)
    {
      Py_XDECREF(dict);
      Py_XDECREF(positions);
      Py_XDECREF(num_points);
      Py_XDECREF(attributes);
      Py_DECREF(list);
      return nullptr;
    }
    PyDict_SetItemString(dict, "has_geometry", stream.has_geometry ? Py_True : Py_False);
    PyDict_SetItemString(dict, "has_mesh", has_mesh ? Py_True : Py_False);
    PyDict_SetItemString(dict, "writable", stream.writable ? Py_True : Py_False);
    PyDict_SetItemString(dict, "num_points", num_points);
    PyDict_SetItemString(dict, "positions", positions);
    PyDict_SetItemString(dict, "point_attributes", attributes);
    PyDict_SetItemString(dict,
                         "face_offsets",
                         geo_sop_build_int32_bytes(stream.face_offsets, stream.face_offsets_num));
    PyDict_SetItemString(dict,
                         "corner_verts",
                         geo_sop_build_int32_bytes(stream.corner_verts, stream.corner_verts_num));
    PyDict_SetItemString(dict,
                         "edge_verts",
                         geo_sop_build_int32_bytes(stream.edge_verts, stream.edge_verts_num));
    PyDict_SetItemString(dict,
                         "face_attributes",
                         geo_sop_build_attribute_dict(stream.face_attributes,
                                                      stream.face_attributes_num,
                                                      stream.face_offsets_num - 1));
    PyDict_SetItemString(dict,
                         "edge_attributes",
                         geo_sop_build_attribute_dict(stream.edge_attributes,
                                                      stream.edge_attributes_num,
                                                      stream.edge_verts_num / 2));
    PyDict_SetItemString(dict,
                         "corner_attributes",
                         geo_sop_build_attribute_dict(stream.corner_attributes,
                                                      stream.corner_attributes_num,
                                                      stream.corner_verts_num));
    Py_DECREF(positions);
    Py_DECREF(num_points);
    Py_DECREF(attributes);
    PyList_SET_ITEM(list, i, dict);
  }
  return list;
}

}  // namespace

/** `{name: (type_code, (v0[, v1, v2]))}` for every channel. */
static PyObject *geo_sop_build_channels(const PyGeoSOPChannel *channels, const int channels_num)
{
  PyObject *dict = PyDict_New();
  if (dict == nullptr) {
    return nullptr;
  }
  for (int i = 0; i < channels_num; i++) {
    const PyGeoSOPChannel &channel = channels[i];
    if (channel.name == nullptr) {
      continue;
    }
    const bool is_string = channel.type == PY_GEO_SOP_CHANNEL_STRING;
    const int32_t count = is_string ? 0 : (channel.type == PY_GEO_SOP_CHANNEL_VECTOR) ? 3 : 1;
    PyObject *tuple = PyTuple_New(2);
    PyObject *values = is_string ? nullptr : PyTuple_New(count);
    if (tuple == nullptr || (!is_string && values == nullptr)) {
      Py_XDECREF(tuple);
      Py_XDECREF(values);
      Py_DECREF(dict);
      return nullptr;
    }
    if (is_string) {
      PyTuple_SET_ITEM(tuple, 0, PyLong_FromLong(channel.type));
      PyTuple_SET_ITEM(tuple, 1, PyUnicode_FromString(channel.text != nullptr ? channel.text : ""));
    }
    else {
      for (int k = 0; k < count; k++) {
        PyTuple_SET_ITEM(values, k, PyFloat_FromDouble(channel.value[k]));
      }
      PyTuple_SET_ITEM(tuple, 0, PyLong_FromLong(channel.type));
      PyTuple_SET_ITEM(tuple, 1, values);
    }
    if (PyDict_SetItemString(dict, channel.name, tuple) != 0) {
      Py_DECREF(tuple);
      Py_DECREF(dict);
      return nullptr;
    }
    Py_DECREF(tuple);
  }
  return dict;
}

bool BPY_geo_sop_run(const char *source,
                     const PyGeoSOPStream *streams,
                     const int streams_num,
                     const PyGeoSOPChannel *channels,
                     const int channels_num,
                     PyGeoSOPStreamOut &r_output,
                     std::string &r_error)
{
  r_error.clear();
  r_output.attributes.clear();
  r_output.face_attributes.clear();
  r_output.edge_attributes.clear();
  r_output.corner_attributes.clear();
  r_output.positions.clear();
  r_output.topology = PyGeoSOPTopologyOut{};
  if (source == nullptr) {
    return true;
  }
  if (!Py_IsInitialized()) {
    r_error = "Python is not initialized in this Blender build";
    return false;
  }

  std::lock_guard<std::mutex> lock(g_geo_sop_mutex);
  const PyGILState_STATE gil_state = PyGILState_Ensure();

  bool ok = false;
  PyObject *module = PyImport_ImportModule("pdt_geo_sop");
  if (module == nullptr) {
    r_error = "cannot import 'pdt_geo_sop' (missing scripts/modules/pdt_geo_sop.py): " +
              geo_sop_python_error();
  }
  else {
    PyObject *py_streams = geo_sop_build_streams(streams, streams_num);
    PyObject *py_channels = geo_sop_build_channels(channels, channels_num);
    if (py_streams == nullptr || py_channels == nullptr) {
      r_error = geo_sop_python_error();
      Py_XDECREF(py_streams);
      Py_XDECREF(py_channels);
      Py_DECREF(module);
      PyGILState_Release(gil_state);
      return false;
    }
    else {
      PyObject *result = PyObject_CallMethod(module, "run", "sOO", source, py_streams, py_channels);
      if (result == nullptr) {
        r_error = geo_sop_python_error();
      }
      else if (!PyTuple_Check(result) || PyTuple_GET_SIZE(result) != 3) {
        r_error = "pdt_geo_sop.run() returned an unexpected value (expected a 3-tuple)";
      }
      else {
        ok = PyObject_IsTrue(PyTuple_GET_ITEM(result, 0)) == 1;
        if (!ok) {
          const char *error_text = PyUnicode_AsUTF8(PyTuple_GET_ITEM(result, 1));
          r_error = (error_text != nullptr) ? error_text : "script failed";
        }
        PyObject *out = PyTuple_GET_ITEM(result, 2);
        if (!PyDict_Check(out)) {
          ok = false;
          r_error = "pdt_geo_sop.run() returned an invalid output packet";
        }
        else if (ok) {
          const int num_points_in = (streams_num > 0 && streams[0].has_mesh) ?
                                        streams[0].num_points :
                                        0;
          PyObject *topology = PyDict_GetItemString(out, "topology");
          const bool topology_dirty = topology != nullptr && topology != Py_None;
          int num_points_out = num_points_in;
          if (topology_dirty && PyDict_Check(topology)) {
            PyObject *py_num_points = PyDict_GetItemString(topology, "num_points");
            if (py_num_points != nullptr) {
              num_points_out = int(PyLong_AsLong(py_num_points));
            }
          }
          const size_t buffer_size = size_t(num_points_out) * 3 * sizeof(float);
          PyObject *out_positions = PyDict_GetItemString(out, "positions");
          if (out_positions == nullptr || !PyBytes_Check(out_positions) ||
              size_t(PyBytes_GET_SIZE(out_positions)) != buffer_size)
          {
            ok = false;
            r_error = "pdt_geo_sop.run() returned a position buffer of the wrong size";
          }
          else {
            r_output.positions.resize(size_t(num_points_out) * 3);
            if (buffer_size > 0) {
              memcpy(r_output.positions.data(), PyBytes_AS_STRING(out_positions), buffer_size);
            }
          }
          if (ok && !geo_sop_read_attribute_dict(PyDict_GetItemString(out, "point_attributes"),
                                                 num_points_out,
                                                 r_output.attributes))
          {
            ok = false;
            r_error = "pdt_geo_sop.run() returned an invalid point attribute dict";
          }
          if (ok && !topology_dirty) {
            /* Topology untouched: domain attributes still apply to the existing mesh. */
            const int in_faces = (streams_num > 0) ?
                                     std::max(0, streams[0].face_offsets_num - 1) :
                                     0;
            const int in_edges = (streams_num > 0) ? streams[0].edge_verts_num / 2 : 0;
            const int in_corners = (streams_num > 0) ? streams[0].corner_verts_num : 0;
            if (!geo_sop_read_attribute_dict(PyDict_GetItemString(out, "face_attributes"),
                                            in_faces,
                                            r_output.face_attributes) ||
                !geo_sop_read_attribute_dict(PyDict_GetItemString(out, "edge_attributes"),
                                            in_edges,
                                            r_output.edge_attributes) ||
                !geo_sop_read_attribute_dict(PyDict_GetItemString(out, "corner_attributes"),
                                            in_corners,
                                            r_output.corner_attributes))
            {
              ok = false;
              r_error = "pdt_geo_sop.run() returned invalid domain attribute dicts";
            }
          }
          if (ok && topology_dirty) {
            PyGeoSOPTopologyOut &topo = r_output.topology;
            if (!PyDict_Check(topology)) {
              ok = false;
              r_error = "pdt_geo_sop.run() returned an invalid topology packet";
            }
            else {
              topo.dirty = true;
              topo.num_points = num_points_out;
              if (!geo_sop_read_int32_array(PyDict_GetItemString(topology, "face_offsets"),
                                            topo.face_offsets) ||
                  !geo_sop_read_int32_array(PyDict_GetItemString(topology, "corner_verts"),
                                            topo.corner_verts) ||
                  !geo_sop_read_int32_array(PyDict_GetItemString(topology, "edge_verts"),
                                            topo.edge_verts))
              {
                ok = false;
                r_error = "pdt_geo_sop.run() returned invalid topology arrays";
              }
              else {
                const int num_faces = int(topo.face_offsets.size()) - 1;
                const int num_edges = int(topo.edge_verts.size()) / 2;
                const int num_corners = int(topo.corner_verts.size());
                if (num_faces < 0) {
                  ok = false;
                  r_error = "pdt_geo_sop.run() returned invalid face offsets";
                }
                else if (!geo_sop_read_attribute_dict(
                             PyDict_GetItemString(out, "face_attributes"),
                             num_faces,
                             topo.face_attributes) ||
                         !geo_sop_read_attribute_dict(
                             PyDict_GetItemString(out, "edge_attributes"),
                             num_edges,
                             topo.edge_attributes) ||
                         !geo_sop_read_attribute_dict(
                             PyDict_GetItemString(out, "corner_attributes"),
                             num_corners,
                             topo.corner_attributes))
                {
                  ok = false;
                  r_error = "pdt_geo_sop.run() returned invalid domain attribute dicts";
                }
              }
            }
          }
        }
      }
      Py_XDECREF(py_streams);
      Py_XDECREF(py_channels);
      Py_XDECREF(result);
    }
    Py_DECREF(module);
  }

  PyGILState_Release(gil_state);
  return ok;
}

}  // namespace blender
