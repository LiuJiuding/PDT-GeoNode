/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "infos/overlay_points_infos.hh"

FRAGMENT_SHADER_CREATE_INFO(overlay_point_numbers)

void main()
{
  float alpha = texture(glyph_atlas, glyph_uv).a;
  if (alpha < 0.04f) {
    gpu_discard_fragment();
  }
  frag_color = float4(ucolor.rgb, ucolor.a * alpha);
#ifdef LINE_OUTPUT
  line_output = float4(0.0f);
#endif
}
