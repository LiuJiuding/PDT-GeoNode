/* SPDX-FileCopyrightText: 2026 Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

#include "infos/overlay_points_infos.hh"

FRAGMENT_SHADER_CREATE_INFO(overlay_points)

void main()
{
  /* PTS-3: a round dot, not a square. */
  float2 offset = gl_PointCoord * 2.0f - 1.0f;
  if (dot(offset, offset) > 1.0f) {
    gpu_discard_fragment();
  }
  frag_color = ucolor;
#ifdef LINE_OUTPUT
  line_output = float4(0.0f);
#endif
}
