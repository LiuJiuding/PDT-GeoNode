/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#ifdef GPU_SHADER
#  pragma once
#  include "gpu_shader_compat.hh"

#  include "draw_view_infos.hh"
#  include "overlay_common_infos.hh"
#endif

#include "overlay_common_infos.hh"

/* PTS-1..PTS-5: the points of the active object's evaluated geometry, drawn as screen space
 * sprites. `point_size` is in pixels, `cull_distance` in world units (PTS-3, PTS-9). */
GPU_SHADER_CREATE_INFO(overlay_points)
DO_STATIC_COMPILATION()
PUSH_CONSTANT(float4, ucolor)
PUSH_CONSTANT(float, point_size)
PUSH_CONSTANT(float, cull_distance)
DEFINE("LINE_OUTPUT")
VERTEX_IN(0, float3, pos)
VERTEX_SOURCE("overlay_points_vert.glsl")
FRAGMENT_SOURCE("overlay_points_frag.glsl")
FRAGMENT_OUT(0, float4, frag_color)
FRAGMENT_OUT(1, float4, line_output)
/* Copy of the scene depth, used to decide whether the point is behind a surface (PTS-4). */
SAMPLER(1, sampler2DDepth, depth_tx)
ADDITIONAL_INFO(draw_view)
ADDITIONAL_INFO(draw_globals)
ADDITIONAL_INFO(draw_modelmat)
GPU_SHADER_CREATE_END()

CREATE_INFO_VARIANT(overlay_points_clipped, overlay_points, drw_clipped)

/* PTS-6/PTS-7: the point index, one quad per digit, so the depth buffer can hide it exactly like
 * the point it belongs to (the text cache has no depth). */
GPU_SHADER_INTERFACE_INFO(overlay_point_numbers_iface)
SMOOTH(float2, glyph_uv)
GPU_SHADER_INTERFACE_END()

GPU_SHADER_CREATE_INFO(overlay_point_numbers)
DO_STATIC_COMPILATION()
PUSH_CONSTANT(float4, ucolor)
PUSH_CONSTANT(float, cull_distance)
SAMPLER(0, sampler2D, glyph_atlas)
/* Copy of the scene depth, used to decide whether the point is behind a surface (PTS-7). */
SAMPLER(1, sampler2DDepth, depth_tx)
DEFINE("LINE_OUTPUT")
VERTEX_IN(0, float3, pos)
VERTEX_IN(1, float2, offset)
VERTEX_IN(2, float2, uv)
VERTEX_OUT(overlay_point_numbers_iface)
VERTEX_SOURCE("overlay_point_numbers_vert.glsl")
FRAGMENT_SOURCE("overlay_point_numbers_frag.glsl")
FRAGMENT_OUT(0, float4, frag_color)
FRAGMENT_OUT(1, float4, line_output)
ADDITIONAL_INFO(draw_view)
ADDITIONAL_INFO(draw_globals)
ADDITIONAL_INFO(draw_modelmat)
GPU_SHADER_CREATE_END()

CREATE_INFO_VARIANT(overlay_point_numbers_clipped, overlay_point_numbers, drw_clipped)
