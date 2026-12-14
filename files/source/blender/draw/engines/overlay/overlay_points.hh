/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup overlay
 *
 * Viewport points and point numbers overlay. The decisions live in
 * `tools/pdt/spec/viewport_points.md` (`PTS-1`..`PTS-12`); this file is the implementation.
 */

#pragma once

#include <string>

#include "BLI_math_color.hh"
#include "BLI_math_matrix.hh"
#include "BLI_math_vector.hh"
#include "BLI_vector.hh"

#include "BKE_curves.hh"
#include "BKE_geometry_set.hh"
#include "BKE_geometry_set_instances.hh"
#include "BKE_instances.hh"
#include "BKE_mesh.hh"
#include "BKE_pointcloud.hh"

#include "draw_cache.hh"
#include "draw_manager_text.hh"
#include "overlay_base.hh"

namespace blender::draw::overlay {

/** `PTS-12`: budgets of the overlay, applied *after* the distance culling of `PTS-9`. */
constexpr int64_t VIEWPORT_POINTS_MAX_POINTS = 1000000;
constexpr int64_t VIEWPORT_POINTS_MAX_NUMBERS = 10000;

/**
 * Draws the points of the active object's evaluated geometry and their indices.
 *
 * - `PTS-1`/`PTS-2`: only the active object, evaluated geometry; the active viewer node snapshot
 *   is preferred over the object's own final geometry.
 * - `PTS-4`/`PTS-5`: occluded by the geometry in Solid, always visible in Wireframe and X-ray.
 * - `PTS-6`/`PTS-7`: the indices are drawn as depth tested quads (one quad per digit), because
 *   the text cache has no depth and could not be hidden like the point it belongs to.
 * - `PTS-9`/`PTS-12`: distance culling around the viewport camera, then the two budgets.
 */
class Points : Overlay {
 private:
  PassMain points_ps_ = {"Points"};
  PassMain numbers_ps_ = {"Point Numbers"};
  PassMain::Sub *points_sub_ = nullptr;
  PassMain::Sub *numbers_sub_ = nullptr;

  /** One point sprite. */
  struct PointVertex {
    float3 pos;
    GPU_VERTEX_FORMAT_FUNC(PointVertex, pos);
  };

  /** One digit of a point number, two triangles. */
  struct NumberVertex {
    float3 pos;
    float2 offset;
    float2 uv;
    GPU_VERTEX_FORMAT_FUNC(NumberVertex, pos, offset, uv);
  };

  /** Gathered in `object_sync`, view agnostic. The GPU data is built once in `end_sync`. */
  Vector<float3> base_positions_;
  Vector<int> base_indices_;
  Vector<float3> preview_positions_;
  Vector<int> preview_indices_;
  bool gathered_base_ = false;
  bool gathered_preview_ = false;

  ResourceHandleRange handle_ = {};
  float4x4 object_to_world_ = float4x4::identity();
  float3 origin_ = float3(0.0f);

  /** Batches built in `end_sync`, released at the next `begin_sync`. */
  Vector<gpu::Batch *> batches_;
  bool has_points_batch_ = false;
  bool has_numbers_batch_ = false;

  /** Solid (no X-ray): the points and the labels are occluded by the geometry. */
  bool occlude_ = false;
  /** Copy of the scene depth for the labels' per-point visibility test (`PTS-7`). */
  TextureFromPool tmp_depth_tx_ = {"pdt_points_depth_tx"};

  bool show_points_ = false;
  bool show_numbers_ = false;

 public:
  void begin_sync(Resources &res, const State &state) final
  {
    this->release_batches();
    base_positions_.clear();
    base_indices_.clear();
    preview_positions_.clear();
    preview_indices_.clear();
    gathered_base_ = false;
    gathered_preview_ = false;
    handle_ = {};
    object_to_world_ = float4x4::identity();
    origin_ = float3(0.0f);
    points_sub_ = nullptr;
    numbers_sub_ = nullptr;
    show_points_ = false;
    show_numbers_ = false;
    occlude_ = false;

    enabled_ = false;

    /* Not for the selection engine, the image editor, or with overlays hidden. */
    if (!state.is_space_v3d() || res.is_selection() || state.hide_overlays ||
        state.is_depth_only_drawing)
    {
      return;
    }
    /* `PTS-10`: in the other modes Blender draws its own points, this overlay stays out. */
    if (state.object_mode != OB_MODE_OBJECT || state.object_active == nullptr) {
      return;
    }

    show_points_ = state.overlay.show_points;
    show_numbers_ = state.overlay.show_point_numbers;
    if (!show_points_ && !show_numbers_) {
      return;
    }
    enabled_ = true;

    /* `PTS-4`/`PTS-5`: Solid occludes, Wireframe and X-ray show everything. */
    occlude_ = !state.is_wireframe_mode && !state.xray_enabled;
    /**
     * Neither the dots nor the labels are depth tested: both are small screen space quads sitting
     * on a single depth, so on a slanted surface a depth test would slice off the half that lands
     * on a nearer part of the surface (a point lies *on* the surface, its own neighbours are
     * nearer). `PTS-4`/`PTS-7` are honoured by testing the *point's own* depth once in the vertex
     * shader, against a copy of the scene depth, and culling the whole sprite.
     */
    const DRWState overlay_state_mode = DRW_STATE_WRITE_COLOR | DRW_STATE_BLEND_ALPHA |
                                        DRW_STATE_DEPTH_ALWAYS;

    float4 point_color;
    ui::theme::get_color_4fv(TH_VERTEX, point_color);
    srgb_to_linearrgb_v4(point_color, point_color);

    float4 number_color;
    ui::theme::get_color_4fv(TH_TEXT_HI, number_color);
    srgb_to_linearrgb_v4(number_color, number_color);

    if (show_points_) {
      points_ps_.init();
      points_ps_.bind_ubo(OVERLAY_GLOBALS_SLOT, &res.globals_buf);
      points_ps_.bind_ubo(DRW_CLIPPING_UBO_SLOT, &res.clip_planes_buf);

      auto &sub = points_ps_.sub("points");
      sub.state_set(overlay_state_mode, state.clipping_plane_count);
      sub.shader_set(res.shaders->points.get());
      sub.push_constant("ucolor", point_color);
      /* `PTS-3`: the size is in screen pixels, but follows the UI scale like the other dots. */
      sub.push_constant("point_size", state.overlay.point_size * U.pixelsize);
      sub.push_constant("cull_distance", state.overlay.point_cull_distance);
      sub.bind_texture("depth_tx", occlude_ ? &tmp_depth_tx_ : &res.dummy_depth_tx);
      points_sub_ = &sub;
    }

    if (show_numbers_) {
      res.ensure_point_number_atlas();

      if (res.point_number_atlas.is_valid()) {
        numbers_ps_.init();
        numbers_ps_.bind_ubo(OVERLAY_GLOBALS_SLOT, &res.globals_buf);
        numbers_ps_.bind_ubo(DRW_CLIPPING_UBO_SLOT, &res.clip_planes_buf);

        auto &sub = numbers_ps_.sub("point_numbers");
        sub.state_set(overlay_state_mode, state.clipping_plane_count);
        sub.shader_set(res.shaders->point_numbers.get());
        sub.push_constant("ucolor", number_color);
        sub.push_constant("cull_distance", state.overlay.point_cull_distance);
        sub.bind_texture("glyph_atlas", &res.point_number_atlas);
        /* Deferred binding: `copy_depth()` fills this one right before the draws. When the
         * overlay does not occlude, the 1x1 dummy (its only texel is the far plane) makes the
         * visibility test in the shader always pass. */
        sub.bind_texture("depth_tx", occlude_ ? &tmp_depth_tx_ : &res.dummy_depth_tx);
        numbers_sub_ = &sub;
      }
    }
  }

  void object_sync(Manager &manager,
                   const ObjectRef &ob_ref,
                   Resources & /*res*/,
                   const State &state) final
  {
    if (!enabled_) {
      return;
    }
    /* `PTS-1`: only the active object. */
    if (!ob_ref.is_active(state.object_active)) {
      return;
    }

    /* `PTS-2`: an active viewer node takes priority over the object's final geometry. */
    if (const bke::GeometrySet *preview = ob_ref.preview_base_geometry()) {
      if (gathered_preview_) {
        return;
      }
      gather_geometry(*preview, preview_positions_, preview_indices_);
      gathered_preview_ = true;
    }
    else {
      if (gathered_base_) {
        return;
      }
      const bke::GeometrySet geometry = bke::object_get_evaluated_geometry_set(*ob_ref.object);
      gather_geometry(geometry, base_positions_, base_indices_);
      gathered_base_ = true;
    }

    handle_ = manager.unique_handle(ob_ref);
    object_to_world_ = ob_ref.object->object_to_world();
    origin_ = object_to_world_.location();
  }

  void end_sync(Resources &res, const State &state) final
  {
    if (!enabled_) {
      return;
    }

    const Span<float3> positions = gathered_preview_ ? Span<float3>(preview_positions_) :
                                                       Span<float3>(base_positions_);
    const Span<int> indices = gathered_preview_ ? Span<int>(preview_indices_) :
                                                  Span<int>(base_indices_);
    if (positions.is_empty()) {
      return;
    }

    /* `PTS-9`: keep only the points within `point_cull_distance` of the viewport camera. */
    const float cull_distance = state.overlay.point_cull_distance;
    const bool culled = cull_distance > 0.0f;
    Vector<int> keep;
    if (culled) {
      const float3 camera = state.camera_position;
      keep.reserve(positions.size());
      for (const int i : positions.index_range()) {
        if (math::distance(math::transform_point(object_to_world_, positions[i]), camera) <=
            cull_distance)
        {
          keep.append(i);
        }
      }
    }

    const int64_t count = culled ? int64_t(keep.size()) : int64_t(positions.size());

    /* `PTS-12`: over the point budget the overlay draws nothing and only reports the count. */
    if (count > VIEWPORT_POINTS_MAX_POINTS) {
      this->add_note(state,
                     "Points overlay: " + std::to_string(count) + " points (limit " +
                         std::to_string(VIEWPORT_POINTS_MAX_POINTS) + "), not drawn");
      return;
    }

    const bool numbers_allowed = show_numbers_ && res.point_number_atlas.is_valid() &&
                                 count <= VIEWPORT_POINTS_MAX_NUMBERS;
    if (show_numbers_ && !numbers_allowed) {
      this->add_note(state,
                     "Point numbers: " + std::to_string(count) + " points (limit " +
                         std::to_string(VIEWPORT_POINTS_MAX_NUMBERS) + "), not drawn");
    }

    if (show_points_) {
      gpu::VertBuf *vbo = GPU_vertbuf_create_with_format(PointVertex::format());
      GPU_vertbuf_data_alloc(*vbo, int(count));
      MutableSpan<float3> data = vbo->data<float3>();
      for (const int i : IndexRange(int(count))) {
        data[i] = positions[culled ? keep[i] : i];
      }
      gpu::Batch *batch = GPU_batch_create_ex(GPU_PRIM_POINTS, vbo, nullptr, GPU_BATCH_OWNS_VBO);
      batches_.append(batch);
      points_sub_->draw(batch, handle_);
      has_points_batch_ = true;
    }

    if (numbers_allowed) {
      this->build_numbers(res, positions, indices, keep, culled, int(count));
    }
  }

  void pre_draw(Manager &manager, View &view) final
  {
    if (!enabled_) {
      return;
    }
    if (has_points_batch_) {
      manager.generate_commands(points_ps_, view);
    }
    if (has_numbers_batch_) {
      manager.generate_commands(numbers_ps_, view);
    }
  }

  /**
   * `PTS-7`: copy the scene depth so the label shader can ask "is this point behind a surface?".
   * The same workaround the wireframe overlay uses: the depth texture cannot be sampled while it
   * is still attached to the frame-buffer the labels are drawn into.
   */
  void copy_depth(TextureRef &depth_tx)
  {
    if (!enabled_ || !occlude_ || (!has_points_batch_ && !has_numbers_batch_)) {
      return;
    }
    const eGPUTextureUsage usage = GPU_TEXTURE_USAGE_SHADER_READ | GPU_TEXTURE_USAGE_ATTACHMENT;
    tmp_depth_tx_.acquire_2d(int2(depth_tx.size()), gpu::TextureFormat::SFLOAT_32_DEPTH_UINT_8, usage);
    GPU_texture_copy(tmp_depth_tx_, depth_tx);
  }

  void draw_line(Framebuffer &framebuffer, Manager &manager, View &view) final
  {
    if (!enabled_) {
      return;
    }

    /* Drawn in the line pass, after the other line overlays, so the dots and the labels sit on
     * top of the object's wireframe instead of behind it. */
    GPU_framebuffer_bind(framebuffer);
    if (has_points_batch_) {
      manager.submit(points_ps_, view);
    }
    if (has_numbers_batch_) {
      manager.submit(numbers_ps_, view);
    }
    tmp_depth_tx_.release();
  }

 private:
  void release_batches()
  {
    for (gpu::Batch *batch : batches_) {
      GPU_BATCH_DISCARD_SAFE(batch);
    }
    batches_.clear();
    has_points_batch_ = false;
    has_numbers_batch_ = false;
  }

  /**
   * `PTS-1`/`PTS-2`: collect the point positions of a geometry set, in object space. Mixed
   * geometry types each start their indices at zero.
   */
  static void gather_geometry(const bke::GeometrySet &geometry,
                              Vector<float3> &r_positions,
                              Vector<int> &r_indices)
  {
    if (const Mesh *mesh = geometry.get_mesh()) {
      const Span<float3> positions = mesh->vert_positions();
      for (const int i : positions.index_range()) {
        r_positions.append(positions[i]);
        r_indices.append(i);
      }
    }
    if (const PointCloud *pointcloud = geometry.get_pointcloud()) {
      const Span<float3> positions = pointcloud->positions();
      for (const int i : positions.index_range()) {
        r_positions.append(positions[i]);
        r_indices.append(i);
      }
    }
    if (const blender::Curves *curves_id = geometry.get_curves()) {
      const bke::CurvesGeometry &curves = curves_id->geometry.wrap();
      const Span<float3> positions = curves.positions();
      for (const int i : positions.index_range()) {
        r_positions.append(positions[i]);
        r_indices.append(i);
      }
    }
    if (const bke::Instances *instances = geometry.get_instances()) {
      const Span<float4x4> transforms = instances->transforms();
      for (const int i : transforms.index_range()) {
        r_positions.append(math::transform_point(transforms[i], float3(0.0f)));
        r_indices.append(i);
      }
    }
  }

  /**
   * `PTS-6`/`PTS-7`: one quad per digit, each carrying the point's own depth so the depth buffer
   * hides the label exactly like the point. The offset is fixed and does not follow `Point Size`.
   */
  void build_numbers(const Resources &res,
                     const Span<float3> positions,
                     const Span<int> indices,
                     const Span<int> keep,
                     const bool culled,
                     const int count)
  {
    const float2 cell = res.point_number_glyph_size;
    if (cell.x <= 0.0f || cell.y <= 0.0f) {
      return;
    }

    const float2 base_offset = float2(5.0f, 5.0f);

    Vector<NumberVertex> verts;
    verts.reserve(size_t(count) * 6 * 4);

    const float2 corners[4] = {float2(0.0f, 0.0f),
                               float2(1.0f, 0.0f),
                               float2(1.0f, 1.0f),
                               float2(0.0f, 1.0f)};
    const int tri[6] = {0, 1, 2, 0, 2, 3};

    for (const int i : IndexRange(count)) {
      const int index = culled ? keep[i] : i;
      const int value = indices[index];
      const float3 position = positions[index];

      const std::string text = std::to_string(value);

      for (const int d : IndexRange(int(text.size()))) {
        const int digit = text[d] - '0';
        if (digit < 0 || digit > 9) {
          continue;
        }
        const float4 &rect = res.point_number_glyph_uv[digit];
        const float2 origin = base_offset + float2(float(d) * cell.x, 0.0f);

        const float2 uvs[4] = {float2(rect.x, rect.y),
                               float2(rect.z, rect.y),
                               float2(rect.z, rect.w),
                               float2(rect.x, rect.w)};

        for (const int k : IndexRange(6)) {
          const int c = tri[k];
          NumberVertex vert;
          vert.pos = position;
          vert.offset = origin + corners[c] * cell;
          vert.uv = uvs[c];
          verts.append(vert);
        }
      }
    }

    if (verts.is_empty()) {
      return;
    }

    gpu::VertBuf *vbo = GPU_vertbuf_create_with_format(NumberVertex::format());
    GPU_vertbuf_data_alloc(*vbo, int(verts.size()));
    vbo->data<NumberVertex>().copy_from(verts);
    gpu::Batch *batch = GPU_batch_create_ex(GPU_PRIM_TRIS, vbo, nullptr, GPU_BATCH_OWNS_VBO);
    batches_.append(batch);
    numbers_sub_->draw(batch, handle_);
    has_numbers_batch_ = true;
  }

  /** `PTS-12`: a single line of text explains why nothing (or no numbers) is drawn. */
  void add_note(const State &state, const StringRefNull text) const
  {
    if (state.dt == nullptr) {
      return;
    }
    uchar color[4];
    ui::theme::get_color_4ubv(TH_TEXT_HI, color);
    DRW_text_cache_add(state.dt,
                       origin_,
                       text.data(),
                       text.size(),
                       0,
                       0,
                       DRW_TEXT_CACHE_GLOBALSPACE,
                       color,
                       true,
                       true);
  }
};

}  // namespace blender::draw::overlay
