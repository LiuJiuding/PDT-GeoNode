/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "infos/overlay_points_infos.hh"

VERTEX_SHADER_CREATE_INFO(overlay_point_numbers)

#include "draw_model_lib.glsl"
#include "draw_view_lib.glsl"

void main()
{
  float3 world_pos = drw_point_object_to_world(pos);

  /* PTS-9: the numbers are culled exactly like the points they belong to. */
  if (cull_distance > 0.0f && distance(world_pos, drw_view_position()) > cull_distance) {
    gl_Position = float4(2.0f, 2.0f, 2.0f, 1.0f);
    return;
  }

  float4 point_clip = drw_point_world_to_homogenous(world_pos);

  /* PTS-7: the label disappears with its point. The label itself is a screen space quad at one
   * depth, so it cannot be depth tested against the slanted surface it sits on (half of it would
   * be cut away); instead the *point's own* depth is compared once, here, against a copy of the
   * scene depth. The label is then drawn without a depth test. */
  float3 point_ndc = (point_clip.xyz / point_clip.w) * 0.5f + 0.5f;
  if (all(greaterThanEqual(point_ndc.xy, float2(0.0f))) &&
      all(lessThanEqual(point_ndc.xy, float2(1.0f))))
  {
    /* The point sits *on* the surface, and at a grazing angle a neighbour texel can be nearer by
     * more than any fixed epsilon. So compare against all four texels of the gather footprint and
     * only cull when the point is behind every one of them (the same rule the edit-mesh overlay
     * uses to decide that a vertex is hidden). */
    float4 surface_depths = textureGather(depth_tx, point_ndc.xy);
    if (all(greaterThan(float4(point_ndc.z), surface_depths))) {
      gl_Position = float4(2.0f, 2.0f, 2.0f, 1.0f);
      return;
    }
  }

  gl_Position = point_clip;
  /* PTS-6: the label sits beside the point, offset in screen pixels. */
  gl_Position.xy += offset * uniform_buf.size_viewport_inv * 2.0f * gl_Position.w;

  /* Snap the glyph quad to whole pixels. The glyph strip is baked 1:1, so a half-pixel placement
   * would sample a thin stroke between two texels and fade it out (the top bar of "7" did). */
  float2 pixel = (gl_Position.xy / gl_Position.w * 0.5f + 0.5f) * uniform_buf.size_viewport;
  pixel = floor(pixel + 0.5f);
  gl_Position.xy = (pixel * uniform_buf.size_viewport_inv * 2.0f - 1.0f) * gl_Position.w;

  /* Slightly in front of the point sprite so the label is never eaten by its own dot. */
  gl_Position.z -= 1.0e-6f * abs(gl_Position.w);

  glyph_uv = uv;
}
