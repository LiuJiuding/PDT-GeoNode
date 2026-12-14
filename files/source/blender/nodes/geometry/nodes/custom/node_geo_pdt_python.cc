/* SPDX-FileCopyrightText: 2026 PDT Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup geo_nodes
 *
 * PDT Python SOP: run user-written Python over the whole geometry, once per cook.
 *
 * This file is only the **host**:
 *   - it copies the mesh positions and the non-builtin point attributes of up to four streams
 *     into plain buffers (stream 0 writable, streams 1..3 read-only copies),
 *   - `bf_python` enters the interpreter and calls `scripts/modules/pdt_geo_sop.py`, which owns
 *     the user-facing `geo_0`…`geo_3` API (numpy arrays, no `bpy`),
 *   - stream 0 comes back modified and is written into the mesh (existing attributes updated,
 *     attributes the script created added). Streams 1..3 are never written back.
 *
 * v1 scope: mesh only, point domain, positions + bool/int/float/float2/float3 point attributes,
 * no topology creation. Channels are not implemented yet.
 *
 * Threading: dependency-graph evaluation may run this on a worker thread (measured: 20 threads
 * for 64 Python drivers). The bridge serializes the interpreter and the script never touches
 * `bpy`, so that is acceptable; see `docs/24-*` and `docs/26-*`.
 */

#include <cstdint>
#include <cstring>
#include <optional>
#include <string>
#include <vector>

#include "BLI_listbase_iterator.hh"
#include "BLI_math_vector_types.hh"
#include "BLI_span.hh"
#include "BLI_string_ref.hh"

#include "BLT_translation.hh"

#include "BKE_attribute.hh"
#include "BKE_geometry_set.hh"
#include "BKE_mesh.h"
#include "BKE_lib_id.hh"
#include "BKE_mesh.hh"

#include "UI_interface_layout.hh"
#include "UI_resources.hh"

#include "DNA_text_types.h"

#include "node_geometry_util.hh"

#include "NOD_geo_pdt_python.hh"
#include "NOD_geo_pdt_script.hh"
#include "NOD_socket_items_blend.hh"
#include "NOD_socket_items_ops.hh"
#include "NOD_socket_items_ui.hh"

#include "RNA_access.hh"
#include "RNA_prototypes.hh"

#include "BLO_read_write.hh"

#include "BPY_extern.hh"

namespace blender::nodes::node_geo_pdt_python_cc {

NODE_STORAGE_FUNCS(NodeGeometryPDTPython)

static constexpr int code_visible_lines = 14;

/* -------------------------------------------------------------------- */
/** \name Attribute marshalling
 * \{ */

/** One attribute copied out of the mesh, handed to the script, then written back (stream 0). */
struct AttributeBuffer {
  std::string name;
  int32_t type = PY_GEO_SOP_ATTR_FLOAT;
  int32_t components = 1;
  std::vector<uint8_t> data;
};

/** Wire code and component count for a Blender attribute type; -1 = not exposed in v1. */
static int32_t wire_type_of(const bke::AttrType type, int32_t &r_components)
{
  switch (type) {
    case bke::AttrType::Bool:
      r_components = 1;
      return PY_GEO_SOP_ATTR_BOOL;
    case bke::AttrType::Int32:
      r_components = 1;
      return PY_GEO_SOP_ATTR_INT;
    case bke::AttrType::Float:
      r_components = 1;
      return PY_GEO_SOP_ATTR_FLOAT;
    case bke::AttrType::Float2:
      r_components = 2;
      return PY_GEO_SOP_ATTR_FLOAT2;
    case bke::AttrType::Float3:
      r_components = 3;
      return PY_GEO_SOP_ATTR_FLOAT3;
    default:
      return -1;
  }
}

/** Inverse of #wire_type_of. */
static std::optional<bke::AttrType> attr_type_of_wire(const int32_t type)
{
  switch (type) {
    case PY_GEO_SOP_ATTR_BOOL:
      return bke::AttrType::Bool;
    case PY_GEO_SOP_ATTR_INT:
      return bke::AttrType::Int32;
    case PY_GEO_SOP_ATTR_FLOAT:
      return bke::AttrType::Float;
    case PY_GEO_SOP_ATTR_FLOAT2:
      return bke::AttrType::Float2;
    case PY_GEO_SOP_ATTR_FLOAT3:
      return bke::AttrType::Float3;
    default:
      return std::nullopt;
  }
}

template<typename T>
static void copy_attribute_out(const bke::AttributeAccessor &attributes,
                               const StringRef name,
                               const bke::AttrDomain domain,
                               std::vector<uint8_t> &r_data)
{
  const VArray<T> values = *attributes.lookup<T>(name, domain);
  T *data = reinterpret_cast<T *>(r_data.data());
  for (int i = 0; i < values.size(); i++) {
    data[i] = values[i];
  }
}

/** Every non-builtin attribute of one domain the API understands (position is separate). */
static std::vector<AttributeBuffer> collect_attributes(const Mesh &mesh,
                                                       const bke::AttrDomain domain)
{
  std::vector<AttributeBuffer> result;
  const bke::AttributeAccessor attributes = mesh.attributes();
  const int count = mesh.attributes().domain_size(domain);
  attributes.foreach_attribute([&](const bke::AttributeIter &iter) {
    if (iter.domain != domain) {
      return;
    }
    /* `position`, `material_index`, selections ... have their own meaning; `.`-prefixed
     * names are anonymous attributes Blender owns. Neither is the user's to edit. */
    if (iter.is_builtin || iter.name.is_empty() || iter.name[0] == '.') {
      return;
    }
    int32_t components = 0;
    const int32_t type = wire_type_of(iter.data_type, components);
    if (type < 0) {
      return;
    }
    AttributeBuffer &buffer = result.emplace_back();
    buffer.name.assign(iter.name.data(), iter.name.size());
    buffer.type = type;
    buffer.components = components;
    switch (iter.data_type) {
      case bke::AttrType::Bool:
        buffer.data.resize(size_t(count));
        copy_attribute_out<bool>(attributes, iter.name, domain, buffer.data);
        break;
      case bke::AttrType::Int32:
        buffer.data.resize(size_t(count) * sizeof(int32_t));
        copy_attribute_out<int32_t>(attributes, iter.name, domain, buffer.data);
        break;
      case bke::AttrType::Float:
        buffer.data.resize(size_t(count) * sizeof(float));
        copy_attribute_out<float>(attributes, iter.name, domain, buffer.data);
        break;
      case bke::AttrType::Float2:
        buffer.data.resize(size_t(count) * sizeof(float2));
        copy_attribute_out<float2>(attributes, iter.name, domain, buffer.data);
        break;
      case bke::AttrType::Float3:
        buffer.data.resize(size_t(count) * sizeof(float3));
        copy_attribute_out<float3>(attributes, iter.name, domain, buffer.data);
        break;
      default:
        break;
    }
  });
  return result;
}

template<typename T>
static bool write_attribute_span(bke::MutableAttributeAccessor attributes,
                                 const StringRef name,
                                 const int num_points,
                                 const bke::AttrDomain domain,
                                 const std::vector<uint8_t> &data)
{
  bke::SpanAttributeWriter<T> writer = attributes.lookup_or_add_for_write_span<T>(name, domain);
  if (!writer) {
    return false;
  }
  const T *source = reinterpret_cast<const T *>(data.data());
  MutableSpan<T> span = writer.span;
  for (int i = 0; i < num_points; i++) {
    span[i] = source[i];
  }
  writer.finish();
  return true;
}

/** Write back everything the script's container held for stream 0, on one attribute domain. */
static bool apply_attributes(Mesh &mesh,
                             const std::vector<PyGeoSOPAttributeOut> &attributes_out,
                             const int element_count,
                             const bke::AttrDomain domain,
                             std::string &r_error)
{
  bke::MutableAttributeAccessor attributes = mesh.attributes_for_write();
  for (const PyGeoSOPAttributeOut &attribute : attributes_out) {
    const std::optional<bke::AttrType> type = attr_type_of_wire(attribute.type);
    if (!type) {
      continue;
    }
    if (const std::optional<bke::AttributeMetaData> meta = attributes.lookup_meta_data(
            attribute.name))
    {
      if (meta->domain != domain) {
        r_error = "attribute \"" + attribute.name +
                  "\" already exists on another domain; the Python SOP cannot move it";
        return false;
      }
      if (meta->data_type != *type) {
        /* The script replaced the array with another type: recreate the attribute. */
        attributes.remove(attribute.name);
      }
    }
    bool ok = false;
    switch (attribute.type) {
      case PY_GEO_SOP_ATTR_BOOL:
        ok = write_attribute_span<bool>(attributes, attribute.name, element_count, domain, attribute.data);
        break;
      case PY_GEO_SOP_ATTR_INT:
        ok = write_attribute_span<int32_t>(
            attributes, attribute.name, element_count, domain, attribute.data);
        break;
      case PY_GEO_SOP_ATTR_FLOAT:
        ok = write_attribute_span<float>(
            attributes, attribute.name, element_count, domain, attribute.data);
        break;
      case PY_GEO_SOP_ATTR_FLOAT2:
        ok = write_attribute_span<float2>(
            attributes, attribute.name, element_count, domain, attribute.data);
        break;
      case PY_GEO_SOP_ATTR_FLOAT3:
        ok = write_attribute_span<float3>(
            attributes, attribute.name, element_count, domain, attribute.data);
        break;
      default:
        break;
    }
    if (!ok) {
      r_error = "cannot write attribute \"" + attribute.name + "\"";
      return false;
    }
  }
  return true;
}

/**
 * Build the output mesh from the topology snapshot the script left (`add_*` / `remove_*`).
 *
 * The script never touches the real mesh: it edits a shadow table and hands the final arrays
 * over, so a failure half way cannot leave a broken mesh behind. Validation here is the last
 * line of defence; the Python side reports the same problems with better messages first.
 */
static Mesh *build_mesh_from_topology(const PyGeoSOPTopologyOut &topo,
                                      const Span<const float> positions,
                                      const std::vector<PyGeoSOPAttributeOut> &point_attributes,
                                      std::string &r_error)
{
  const int num_points = topo.num_points;
  const int num_faces = int(topo.face_offsets.size()) - 1;
  const int num_corners = int(topo.corner_verts.size());
  const int num_edges = int(topo.edge_verts.size()) / 2;
  if (num_points < 0) {
    r_error = "topology: negative point count";
    return nullptr;
  }
  if (int(positions.size()) != num_points * 3) {
    r_error = "topology: the position buffer does not match the point count";
    return nullptr;
  }
  if (topo.face_offsets.empty() || topo.face_offsets.front() != 0 ||
      topo.face_offsets.back() != num_corners)
  {
    r_error = "topology: face offsets must start at 0 and end at the corner count";
    return nullptr;
  }
  for (const int face : IndexRange(num_faces)) {
    const int corners = topo.face_offsets[face + 1] - topo.face_offsets[face];
    if (corners < 0) {
      r_error = "topology: face offsets must not decrease";
      return nullptr;
    }
    if (corners < 3) {
      r_error = "topology: face " + std::to_string(face) + " has fewer than 3 corners";
      return nullptr;
    }
  }
  for (const int corner_vert : topo.corner_verts) {
    if (corner_vert < 0 || corner_vert >= num_points) {
      r_error = "topology: corner vertex " + std::to_string(corner_vert) + " is out of range";
      return nullptr;
    }
  }
  if (int(topo.edge_verts.size()) % 2 != 0) {
    r_error = "topology: edge list must hold pairs of vertex indices";
    return nullptr;
  }
  for (const int edge : IndexRange(num_edges)) {
    const int a = topo.edge_verts[edge * 2];
    const int b = topo.edge_verts[edge * 2 + 1];
    if (a < 0 || a >= num_points || b < 0 || b >= num_points) {
      r_error = "topology: edge " + std::to_string(edge) + " uses an out-of-range vertex";
      return nullptr;
    }
    if (a == b) {
      r_error = "topology: edge " + std::to_string(edge) + " connects a vertex to itself";
      return nullptr;
    }
  }

  Mesh *mesh = BKE_mesh_new_nomain(num_points, num_edges, num_faces, num_corners);
  if (num_points > 0) {
    MutableSpan<float3> dst_positions = mesh->vert_positions_for_write();
    memcpy(dst_positions.data(), positions.data(), size_t(num_points) * sizeof(float3));
  }
  if (num_edges > 0) {
    MutableSpan<int2> dst_edges = mesh->edges_for_write();
    for (const int edge : IndexRange(num_edges)) {
      dst_edges[edge] = int2(topo.edge_verts[edge * 2], topo.edge_verts[edge * 2 + 1]);
    }
  }
  if (num_faces > 0) {
    MutableSpan<int> dst_face_offsets = mesh->face_offsets_for_write();
    memcpy(dst_face_offsets.data(),
           topo.face_offsets.data(),
           topo.face_offsets.size() * sizeof(int));
    MutableSpan<int> dst_corner_verts = mesh->corner_verts_for_write();
    memcpy(dst_corner_verts.data(),
           topo.corner_verts.data(),
           topo.corner_verts.size() * sizeof(int));
  }
  /* Derive the face edges (keeping any explicit loose edges) and fill `.corner_edge`. */
  bke::mesh_calc_edges(*mesh, true, false);

  if (!apply_attributes(*mesh, point_attributes, num_points, bke::AttrDomain::Point, r_error) ||
      !apply_attributes(
          *mesh, topo.face_attributes, num_faces, bke::AttrDomain::Face, r_error) ||
      !apply_attributes(
          *mesh, topo.edge_attributes, num_edges, bke::AttrDomain::Edge, r_error) ||
      !apply_attributes(
          *mesh, topo.corner_attributes, num_corners, bke::AttrDomain::Corner, r_error))
  {
    BKE_id_free(nullptr, mesh);
    return nullptr;
  }
  return mesh;
}

/** \} */

/* -------------------------------------------------------------------- */
/** \name Node
 * \{ */

/** Per-stream storage that has to outlive the bridge call. */
struct StreamStorage {
  bool has_geometry = false;
  bool has_mesh = false;
  bool writable = false;
  int num_points = 0;
  std::vector<uint8_t> positions_copy; /* read-only streams only */
  std::vector<AttributeBuffer> point_attributes;
  std::vector<AttributeBuffer> face_attributes;
  std::vector<AttributeBuffer> edge_attributes;
  std::vector<AttributeBuffer> corner_attributes;
  std::vector<PyGeoSOPAttribute> wire_point_attributes;
  std::vector<PyGeoSOPAttribute> wire_face_attributes;
  std::vector<PyGeoSOPAttribute> wire_edge_attributes;
  std::vector<PyGeoSOPAttribute> wire_corner_attributes;
  /* Topology handed to the script (read-only): `face_offsets` has `num_faces + 1` entries. */
  std::vector<int32_t> face_offsets;
  std::vector<int32_t> corner_verts;
  std::vector<int32_t> edge_verts;
};

/** Copy the mesh topology into the int32 arrays the script reads. */
static void fill_topology_copy(StreamStorage &stream, const Mesh &mesh)
{
  const int *offsets = mesh.face_offsets().data();
  stream.face_offsets.assign(offsets, offsets + mesh.faces_num + 1);
  const Span<int> corner_verts = mesh.corner_verts();
  stream.corner_verts.assign(corner_verts.begin(), corner_verts.end());
  stream.edge_verts.resize(size_t(mesh.edges_num) * 2);
  for (const int edge : IndexRange(mesh.edges_num)) {
    const int2 verts = mesh.edges()[edge];
    stream.edge_verts[edge * 2] = verts.x;
    stream.edge_verts[edge * 2 + 1] = verts.y;
  }
}

/** Flatten the attribute buffers into the pointer table the bridge reads. */
static void make_wire_attributes(StreamStorage &stream)
{
  const auto fill = [](std::vector<AttributeBuffer> &buffers,
                       std::vector<PyGeoSOPAttribute> &wire) {
    wire.clear();
    wire.reserve(buffers.size());
    for (AttributeBuffer &buffer : buffers) {
      wire.push_back({buffer.name.c_str(), buffer.type, buffer.components, buffer.data.data()});
    }
  };
  fill(stream.point_attributes, stream.wire_point_attributes);
  fill(stream.face_attributes, stream.wire_face_attributes);
  fill(stream.edge_attributes, stream.wire_edge_attributes);
  fill(stream.corner_attributes, stream.wire_corner_attributes);
}

/* A linked string socket must show the incoming value rather than an editor that silently
 * has no effect. The textbox gets line numbers and no syntax colouring: the only lexer in
 * the build is the VEX one, and colouring Python with it would be a lie. */
static void draw_code_socket(CustomSocketDrawParams &params)
{
  if (params.socket.is_logically_linked()) {
    params.draw_standard(params.layout);
    return;
  }
  params.layout.textbox(&params.C,
                        &params.socket_ptr,
                        "default_value",
                        "",
                        IFACE_("// Python, e.g. geo_0.mesh.positions[:, 2] += 0.1"),
                        code_visible_lines,
                        false,
                        0,
                        0,
                        true);
}

static void node_declare(NodeDeclarationBuilder &b)
{
  const bNodeTree *tree = b.tree_or_null();
  const bNode *node = b.node_or_null();
  b.add_input<decl::Geometry>("Geometry"_ustr)
      .is_default_link_socket()
      .description("Geometry the script runs on (geo_0, writable)");
  b.add_input<decl::Geometry>("Input 1"_ustr, "INPUT_1"_ustr)
      .description("Second geometry stream (geo_1, read-only)");
  b.add_input<decl::Geometry>("Input 2"_ustr, "INPUT_2"_ustr)
      .description("Third geometry stream (geo_2, read-only)");
  b.add_input<decl::Geometry>("Input 3"_ustr, "INPUT_3"_ustr)
      .description("Fourth geometry stream (geo_3, read-only)");
  /* One value socket per channel, named by the item; the script reads it with
   * `channels["name"]`. */
  if (node != nullptr && node->storage != nullptr) {
    const NodeGeometryPDTPython &storage = node_storage(*node);
    for (const NodeGeometryPDTPythonItem &item : Span(storage.items, storage.items_num)) {
      const UString name(item.name);
      const UString identifier(PDTPythonItemsAccessor::socket_identifier_for_item(item));
      b.add_input(PDTPythonItemsAccessor::get_socket_type(item), name, identifier)
          .socket_name_ptr(tree != nullptr ? &tree->id : nullptr,
                           *PDTPythonItemsAccessor::item_srna,
                           &item,
                           "name")
          .structure_type(StructureType::Single)
          .description("Channel read as channels[\"name\"]");
    }
  }
  /* `Source` decides which of the two code entries exists: exactly one is shown, the other is
   * not declared at all (so it cannot be typed into by accident). */
  const PDTSourceMode source = (node != nullptr) ? PDTSourceMode(node->custom1) : PDT_SOURCE_CODE;
  if (source == PDT_SOURCE_CODE) {
    b.add_input<decl::String>("Code"_ustr)
        .custom_draw(draw_code_socket)
        .description("Python code, run once per cook; `geo_0`…`geo_3` and `channels` are injected");
  }
  /* The extend socket ("+" / drop target for `insert_link`) must be the **last** input: the lazy
   * function graph skips sockets whose type has no default value while
   * `GeoNodeExecParams::get_input_index()` only skips unavailable ones - a value socket after it
   * would be off by one. */
  if (node != nullptr && node->storage != nullptr) {
    b.add_input<decl::Extend>(""_ustr, "__extend__"_ustr)
        .structure_type(StructureType::Single)
        .custom_draw(socket_items::ui::draw_extend_socket_fn<PDTPythonItemsAccessor>());
  }
  b.add_output<decl::Geometry>("Geometry"_ustr);
}

static void node_geo_exec(GeoNodeExecParams params)
{
  GeometrySet geometry = params.extract_input<GeometrySet>("Geometry"_ustr);
  /* `Source` is authoritative: `Code` reads the socket, `Script` reads the Text datablock.
   * A blank Script is reported as a warning and passes the input through - there is no silent
   * fallback to the (undeclared, unreachable) Code field. */
  const PDTSourceMode source = PDTSourceMode(params.node().custom1);
  std::string code;
  if (source == PDT_SOURCE_SCRIPT) {
    code = pdt_script_text(params.node());
    if (pdt_source_is_blank(code)) {
      params.error_message_add(
          NodeWarningType::Warning,
          "PDT Python SOP: Source is set to Script but no (or an empty) Text datablock is "
          "selected; the input passes through");
      params.set_output("Geometry"_ustr, std::move(geometry));
      return;
    }
  }
  else {
    code = params.extract_input<std::string>("Code"_ustr);
  }

  if (code.empty()) {
    params.set_output("Geometry"_ustr, std::move(geometry));
    return;
  }

  Mesh *mesh = geometry.get_mesh_for_write();
  /* An empty input is fine: the script runs once (whole-geometry contract) and `geo_0.mesh`
   * starts as an empty mesh, so it can build geometry from nothing - the rebuild does not need
   * an input mesh. Non-mesh geometry (curves, ...) still passes through with a warning. */
  const bool empty_input = geometry.is_empty();
  if (mesh == nullptr && !empty_input) {
    params.error_message_add(
        NodeWarningType::Warning,
        "PDT Python SOP: only mesh geometry is supported so far; the input passes through");
    params.set_output("Geometry"_ustr, std::move(geometry));
    return;
  }

#ifdef WITH_PYTHON
  static_assert(sizeof(float3) == 3 * sizeof(float),
                "the bridge hands the positions over as three contiguous floats per point");
  constexpr int streams_num = 4;
  StreamStorage storage[streams_num];

  MutableSpan<float3> positions;
  int num_points = 0;
  if (mesh != nullptr) {
    positions = mesh->vert_positions_for_write();
    num_points = int(positions.size());
    storage[0].has_geometry = true;
    storage[0].has_mesh = true;
    storage[0].writable = true;
    storage[0].num_points = num_points;
    storage[0].point_attributes = collect_attributes(*mesh, bke::AttrDomain::Point);
    storage[0].face_attributes = collect_attributes(*mesh, bke::AttrDomain::Face);
    storage[0].edge_attributes = collect_attributes(*mesh, bke::AttrDomain::Edge);
    storage[0].corner_attributes = collect_attributes(*mesh, bke::AttrDomain::Corner);
    fill_topology_copy(storage[0], *mesh);
  }
  else {
    storage[0].has_geometry = false;
    storage[0].has_mesh = true;
    storage[0].writable = true;
    storage[0].num_points = 0;
    storage[0].face_offsets.push_back(0);
  }

  GeometrySet input_1 = params.extract_input<GeometrySet>("INPUT_1"_ustr);
  GeometrySet input_2 = params.extract_input<GeometrySet>("INPUT_2"_ustr);
  GeometrySet input_3 = params.extract_input<GeometrySet>("INPUT_3"_ustr);
  const GeometrySet *other_inputs[3] = {&input_1, &input_2, &input_3};
  for (int i = 0; i < 3; i++) {
    const GeometrySet &input = *other_inputs[i];
    StreamStorage &stream = storage[i + 1];
    stream.has_geometry = !input.is_empty();
    const Mesh *other_mesh = input.get_mesh();
    if (other_mesh == nullptr) {
      continue;
    }
    stream.has_mesh = true;
    stream.writable = false;
    stream.num_points = other_mesh->verts_num;
    const Span<float3> other_positions = other_mesh->vert_positions();
    stream.positions_copy.resize(size_t(stream.num_points) * sizeof(float3));
    if (!other_positions.is_empty()) {
      memcpy(stream.positions_copy.data(), other_positions.data(), stream.positions_copy.size());
    }
    stream.point_attributes = collect_attributes(*other_mesh, bke::AttrDomain::Point);
    stream.face_attributes = collect_attributes(*other_mesh, bke::AttrDomain::Face);
    stream.edge_attributes = collect_attributes(*other_mesh, bke::AttrDomain::Edge);
    stream.corner_attributes = collect_attributes(*other_mesh, bke::AttrDomain::Corner);
    fill_topology_copy(stream, *other_mesh);
  }

  PyGeoSOPStream streams[streams_num];
  for (int i = 0; i < streams_num; i++) {
    StreamStorage &stream = storage[i];
    make_wire_attributes(stream);
    streams[i].has_geometry = stream.has_geometry;
    streams[i].has_mesh = stream.has_mesh;
    streams[i].writable = stream.writable;
    streams[i].num_points = stream.num_points;
    streams[i].positions = stream.writable ?
                               reinterpret_cast<float *>(positions.data()) :
                               reinterpret_cast<float *>(stream.positions_copy.empty() ?
                                                             nullptr :
                                                             stream.positions_copy.data());
    streams[i].face_offsets = stream.face_offsets.data();
    streams[i].face_offsets_num = int(stream.face_offsets.size());
    streams[i].corner_verts = stream.corner_verts.data();
    streams[i].corner_verts_num = int(stream.corner_verts.size());
    streams[i].edge_verts = stream.edge_verts.data();
    streams[i].edge_verts_num = int(stream.edge_verts.size());
    streams[i].point_attributes = stream.wire_point_attributes.empty() ?
                                      nullptr :
                                      stream.wire_point_attributes.data();
    streams[i].point_attributes_num = int(stream.wire_point_attributes.size());
    streams[i].face_attributes = stream.wire_face_attributes.empty() ?
                                     nullptr :
                                     stream.wire_face_attributes.data();
    streams[i].face_attributes_num = int(stream.wire_face_attributes.size());
    streams[i].edge_attributes = stream.wire_edge_attributes.empty() ?
                                     nullptr :
                                     stream.wire_edge_attributes.data();
    streams[i].edge_attributes_num = int(stream.wire_edge_attributes.size());
    streams[i].corner_attributes = stream.wire_corner_attributes.empty() ?
                                       nullptr :
                                       stream.wire_corner_attributes.data();
    streams[i].corner_attributes_num = int(stream.wire_corner_attributes.size());
  }

  PyGeoSOPStreamOut output;
  std::string error;
  /* `channels`: read every channel once, before the script runs, so a linked socket is
   * evaluated exactly like an unlinked default. String channel storage is reserved up front so
   * the `c_str()` pointers handed to the bridge stay valid. */
  std::vector<PyGeoSOPChannel> channels;
  std::vector<std::string> channel_strings;
  const bNode &node = params.node();
  if (node.storage != nullptr) {
    const NodeGeometryPDTPython &storage = node_storage(node);
    channels.reserve(storage.items_num);
    channel_strings.reserve(storage.items_num);
    for (const NodeGeometryPDTPythonItem &item : Span(storage.items, storage.items_num)) {
      if (item.name == nullptr) {
        continue;
      }
      const UString identifier(PDTPythonItemsAccessor::socket_identifier_for_item(item));
      PyGeoSOPChannel channel;
      channel.name = item.name;
      switch (item.socket_type) {
        case SOCK_FLOAT:
          channel.type = PY_GEO_SOP_CHANNEL_FLOAT;
          channel.value[0] = params.extract_input<float>(identifier);
          break;
        case SOCK_INT:
          channel.type = PY_GEO_SOP_CHANNEL_INT;
          channel.value[0] = float(params.extract_input<int>(identifier));
          break;
        case SOCK_STRING: {
          channel_strings.push_back(params.extract_input<std::string>(identifier));
          channel.type = PY_GEO_SOP_CHANNEL_STRING;
          channel.text = channel_strings.back().c_str();
          break;
        }
        case SOCK_VECTOR: {
          const float3 value = params.extract_input<float3>(identifier);
          channel.type = PY_GEO_SOP_CHANNEL_VECTOR;
          channel.value[0] = value.x;
          channel.value[1] = value.y;
          channel.value[2] = value.z;
          break;
        }
        default:
          continue;
      }
      channels.push_back(channel);
    }
  }
  const bool ok = BPY_geo_sop_run(code.c_str(),
                                  streams,
                                  streams_num,
                                  channels.data(),
                                  int(channels.size()),
                                  output,
                                  error);
  if (!ok) {
    /* Same contract as the Wrangle: code that failed must not let the input leak through. */
    params.error_message_add(NodeWarningType::Error, error);
    params.set_output("Geometry"_ustr, GeometrySet{});
    return;
  }
  if (output.topology.dirty) {
    /* v2: the script changed topology, so the mesh is rebuilt from its snapshot. */
    Mesh *new_mesh = build_mesh_from_topology(
        output.topology,
        Span<const float>(output.positions.data(), output.positions.size()),
        output.attributes,
        error);
    if (new_mesh == nullptr) {
      params.error_message_add(NodeWarningType::Error, error);
      params.set_output("Geometry"_ustr, GeometrySet{});
      return;
    }
    geometry.replace_mesh(new_mesh);
    params.set_output("Geometry"_ustr, std::move(geometry));
    return;
  }
  /* v1: same point count, positions are written in place. With an empty input and no topology
   * change there is nothing to write: the (still empty) geometry passes through untouched. */
  if (mesh == nullptr) {
    params.set_output("Geometry"_ustr, std::move(geometry));
    return;
  }
  if (int(output.positions.size()) != num_points * 3) {
    params.error_message_add(NodeWarningType::Error,
                             "the script returned a position buffer of the wrong size");
    params.set_output("Geometry"_ustr, GeometrySet{});
    return;
  }
  if (num_points > 0) {
    memcpy(positions.data(), output.positions.data(), size_t(num_points) * sizeof(float3));
  }
  if (!apply_attributes(
          *mesh, output.attributes, num_points, bke::AttrDomain::Point, error) ||
      !apply_attributes(
          *mesh, output.face_attributes, mesh->faces_num, bke::AttrDomain::Face, error) ||
      !apply_attributes(
          *mesh, output.edge_attributes, mesh->edges_num, bke::AttrDomain::Edge, error) ||
      !apply_attributes(
          *mesh, output.corner_attributes, mesh->corners_num, bke::AttrDomain::Corner, error))
  {
    params.error_message_add(NodeWarningType::Error, error);
    params.set_output("Geometry"_ustr, GeometrySet{});
    return;
  }
  mesh->tag_positions_changed();
#else
  UNUSED_VARS(mesh);
  params.error_message_add(NodeWarningType::Error,
                           "This Blender build has no Python (WITH_PYTHON is off)");
  params.set_output("Geometry"_ustr, GeometrySet{});
  return;
#endif

  params.set_output("Geometry"_ustr, std::move(geometry));
}

/* -------------------------------------------------------------------- */
/** \name Channels (node storage + the shared `socket_items::` helpers)
 * \{ */

static void node_init(bNodeTree * /*tree*/, bNode *node)
{
  node->storage = MEM_new<NodeGeometryPDTPython>(__func__);
}

static void node_free_storage(bNode *node)
{
  socket_items::destruct_array<PDTPythonItemsAccessor>(*node);
  MEM_delete(static_cast<NodeGeometryPDTPython *>(node->storage));
}

static void node_copy_storage(bNodeTree * /*tree*/, bNode *dst_node, const bNode *src_node)
{
  const NodeGeometryPDTPython &src_storage = node_storage(*src_node);
  auto *dst_storage = MEM_new<NodeGeometryPDTPython>(__func__, dna::shallow_copy(src_storage));
  dst_node->storage = dst_storage;
  socket_items::copy_array<PDTPythonItemsAccessor>(*src_node, *dst_node);
}

/** Dragging a link onto the extend socket adds a channel of that type (the "+" button too). */
static bool node_insert_link(bke::NodeInsertLinkParams &params)
{
  return socket_items::try_add_item_via_any_extend_socket<PDTPythonItemsAccessor>(
      params.ntree, params.node, params.node, params.link);
}

static void node_operators()
{
  socket_items::ops::make_common_operators<PDTPythonItemsAccessor>();
}

/**
 * `Source` sits in the node body as two buttons (like the Shader Script node's `Mode`), not as
 * an input socket: the mode is a property, and the code entry itself follows it.
 */
static void node_layout(ui::Layout &layout, bContext * /*C*/, PointerRNA *ptr)
{
  {
    ui::Layout &row = layout.row(false);
    row.prop(ptr,
             "source",
             ui::ITEM_R_SPLIT_EMPTY_NAME | ui::ITEM_R_EXPAND,
             std::nullopt,
             ICON_NONE);
  }
  if (RNA_enum_get(ptr, "source") == PDT_SOURCE_SCRIPT) {
    ui::Layout &row = layout.row(true);
    row.prop(ptr, "script", ui::ITEM_R_SPLIT_EMPTY_NAME, "", ICON_NONE);
  }
}

/** The channel list: the panel's own list is where a channel is named, typed, added or removed. */
static void node_layout_ex(ui::Layout &layout, bContext *C, PointerRNA *ptr)
{
  bNodeTree &tree = *reinterpret_cast<bNodeTree *>(ptr->owner_id);
  bNode &node = *static_cast<bNode *>(ptr->data);

  /* The sidebar repeats the node-body buttons (same as the Shader Script node). */
  layout.separator();
  node_layout(layout, C, ptr);

  if (ui::Layout *panel = layout.panel(C, "pdt_python_channels", false, IFACE_("Channels"))) {
    socket_items::ui::draw_items_list_with_operators<PDTPythonItemsAccessor>(
        C, panel, tree, node);
    socket_items::ui::draw_active_item_props<PDTPythonItemsAccessor>(
        tree, node, [&](PointerRNA *item_ptr) {
          panel->use_property_split_set(true);
          panel->use_property_decorate_set(false);
          panel->prop(item_ptr, "socket_type", UI_ITEM_NONE, std::nullopt, ICON_NONE);
        });
  }
}

static void node_blend_write(const bNodeTree & /*tree*/, const bNode &node, BlendWriter &writer)
{
  socket_items::blend_write<PDTPythonItemsAccessor>(&writer, node);
}

static void node_blend_read(bNodeTree & /*tree*/, bNode &node, BlendDataReader &reader)
{
  /* Files saved before the channel storage existed have a null storage pointer. */
  if (node.storage == nullptr) {
    node.storage = MEM_new<NodeGeometryPDTPython>(__func__);
  }
  socket_items::blend_read_data<PDTPythonItemsAccessor>(&reader, node);
}

/** \} */

static void node_register()
{
  static bke::bNodeType ntype;

  geo_node_type_base(&ntype, "GeometryNodePDTPython"_ustr);
  ntype.ui_name = "PDT Python SOP";
  ntype.ui_description = "Run user-written Python over the whole geometry, once per cook";
  ntype.nclass = NODE_CLASS_GEOMETRY;
  ntype.default_width = bke::NodeWidth::_320;
  ntype.declare = node_declare;
  ntype.geometry_node_execute = node_geo_exec;
  ntype.initfunc = node_init;
  ntype.insert_link = node_insert_link;
  ntype.draw_buttons = node_layout;
  ntype.draw_buttons_ex = node_layout_ex;
  ntype.register_operators = node_operators;
  ntype.blend_write_storage_content = node_blend_write;
  ntype.blend_data_read_storage_content = node_blend_read;
  bke::node_type_storage(ntype, "NodeGeometryPDTPython", node_free_storage, node_copy_storage);

  bke::node_register_type(ntype);
}
NOD_REGISTER_NODE(node_register)

/** \} */

}  // namespace blender::nodes::node_geo_pdt_python_cc

namespace blender::nodes {

StructRNA **PDTPythonItemsAccessor::item_srna = &RNA_NodeGeometryPDTPythonItem;
int PDTPythonItemsAccessor::node_type = 0;

void PDTPythonItemsAccessor::blend_write_item(BlendWriter *writer, const ItemT &item)
{
  writer->write_string(item.name);
}

void PDTPythonItemsAccessor::blend_read_data_item(BlendDataReader *reader, ItemT &item)
{
  BLO_read_string(reader, &item.name);
}

}  // namespace blender::nodes




