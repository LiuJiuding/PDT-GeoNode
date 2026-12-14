/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "infos/overlay_points_infos.hh"

VERTEX_SHADER_CREATE_INFO(overlay_points)

#include "draw_model_lib.glsl"
#include "draw_view_lib.glsl"

void main()
{
  float3 world_pos = drw_point_object_to_world(pos);

  /* PTS-9: drop everything farther than `cull_distance` from the viewport camera. */
  if (cull_distance > 0.0f && distance(world_pos, drw_view_position()) > cull_distance) {
    gl_Position = float4(2.0f, 2.0f, 2.0f, 1.0f);
    gl_PointSize = 0.0f;
    return;
  }

  gl_Position = drw_point_world_to_homogenous(world_pos);

  /* PTS-4: the sprite spans several pixels around a point that sits *on* the surface, so a depth
   * test would cut it in half on a slanted surface (the neighbouring pixels are nearer). Whether
   * this point is hidden is decided once, at the point itself, against a copy of the scene depth:
   * hidden only if it is farther than all four texels of the gather footprint. The sprite is then
   * drawn without a depth test (see the pass state), so a visible point stays a whole dot. */
  float3 ndc = (gl_Position.xyz / gl_Position.w) * 0.5f + 0.5f;
  if (all(greaterThanEqual(ndc.xy, float2(0.0f))) && all(lessThanEqual(ndc.xy, float2(1.0f)))) {
    float4 surface_depths = textureGather(depth_tx, ndc.xy);
    if (all(greaterThan(float4(ndc.z), surface_depths))) {
      gl_Position = float4(2.0f, 2.0f, 2.0f, 1.0f);
      gl_PointSize = 0.0f;
      return;
    }
  }

  gl_PointSize = point_size;
}
