/* SPDX-FileCopyrightText: 2026 PDT Blender Authors
 *
 * SPDX-License-Identifier: GPL-2.0-or-later */

/** \file
 * \ingroup spview3d
 *
 * "Sample Color" for the 3D viewport: the image editor's colour picker, pointed at the viewport.
 *
 * The pixel is read from the region's own `GPUViewport` colour texture - the engine's output in
 * scene linear, before the view transform is applied when the viewport is unbound from the
 * offscreen. That *is* the picture on screen: no second render, so it is instant, and it is the
 * only thing that works with Cycles, whose viewport render is asynchronous (measured
 * 2026-12-12: four `GPUOffScreen.draw_view3d` calls 250 ms apart returned 0,0,0, and
 * `render.opengl` returned only the world, while EEVEE / Material preview / Solid were correct).
 *
 * Both the value and the readout are Blender's own code, not a copy of it:
 * `IMB_colormanagement_pixel_to_display_space_v4(..., DISPLAY_SPACE_COLOR_INSPECTION)` is what the
 * image editor's inspector uses for its "Display" numbers, and `ED_image_draw_info()` *is* the
 * bar it draws (X/Y, `R:0.18164 G:... B:...`, swatch, `Display R:0.46275 ...`).
 *
 * The last sample is mirrored into the WindowManager's ID properties ("pdt_color_probe": `ok`,
 * `x`, `y`, `size`, `linear_r/g/b`, `display_r/g/b`) so scripts and the GUI test can read it.
 * Nothing else is exposed: like the image editor's picker, the tool only shows the numbers.
 */

#include <cmath>
#include <vector>

#include "DNA_screen_types.h"
#include "DNA_space_types.h"
#include "DNA_windowmanager_types.h"

#include "BLI_math_base.hh"

#include "BKE_context.hh"
#include "BKE_idprop.hh"
#include "BKE_screen.hh"

#include "IMB_colormanagement.hh"

#include "GPU_framebuffer.hh"
#include "GPU_texture.hh"
#include "GPU_viewport.hh"

#include "RNA_access.hh"
#include "RNA_define.hh"

#include "WM_api.hh"
#include "WM_types.hh"

#include "ED_image.hh"
#include "ED_screen.hh"
#include "ED_space_api.hh"

#include "view3d_intern.hh"

namespace blender {

/* -------------------------------------------------------------------- */
/** \name The sample
 * \{ */

struct ColorProbeInfo {
  ARegionType *art;
  void *draw_handle;
  int x;
  int y;
  int size;
  bool ok;
  /** Scene linear, averaged over the sample block (alpha included). */
  float linear[4];
  /** What the view transform makes of it (`DISPLAY_SPACE_COLOR_INSPECTION`). */
  float display[4];
};

static void color_probe_props_set(wmWindowManager *wm, const ColorProbeInfo *info)
{
  if (wm == nullptr) {
    return;
  }
  /* A fresh WindowManager has no ID property group at all (`wm->id.properties` is null and the
   * IDP getters require a group), so the container is created on first use. */
  if (wm->id.properties == nullptr) {
    wm->id.properties = bke::idprop::create_group("WindowManager.properties").release();
  }
  IDProperty *group = IDP_GetPropertyTypeFromGroup(wm->id.properties, "pdt_color_probe", IDP_GROUP);
  if (group == nullptr) {
    group = bke::idprop::create_group("pdt_color_probe").release();
    IDP_AddToGroup(wm->id.properties, group);
  }

  auto set_int = [group](const char *name, const int value) {
    IDProperty *prop = IDP_GetPropertyFromGroup_null(group, name);
    if (prop != nullptr && prop->type == IDP_INT) {
      IDP_int_set(prop, value);
      return;
    }
    IDP_AddToGroup(group, bke::idprop::create(name, int32_t(value)).release());
  };
  auto set_float = [group](const char *name, const float value) {
    IDProperty *prop = IDP_GetPropertyFromGroup_null(group, name);
    if (prop != nullptr && prop->type == IDP_FLOAT) {
      IDP_float_set(prop, value);
      return;
    }
    IDP_AddToGroup(group, bke::idprop::create(name, value).release());
  };

  set_int("ok", info->ok ? 1 : 0);
  set_int("x", info->x);
  set_int("y", info->y);
  set_int("size", info->size);
  set_float("linear_r", info->linear[0]);
  set_float("linear_g", info->linear[1]);
  set_float("linear_b", info->linear[2]);
  set_float("display_r", info->display[0]);
  set_float("display_g", info->display[1]);
  set_float("display_b", info->display[2]);
}

/** Read the pixel block at `region_x/region_y` (region pixels, bottom-left origin). */
static bool color_probe_read(bContext *C, ColorProbeInfo *info, const int region_x, const int region_y)
{
  Scene *scene = CTX_data_scene(C);
  ARegion *region = CTX_wm_region(C);
  info->ok = false;
  info->x = region_x;
  info->y = region_y;

  if (region == nullptr || region->winx <= 0 || region->winy <= 0) {
    return false;
  }
  GPUViewport *viewport = WM_draw_region_get_viewport(region);
  if (viewport == nullptr) {
    /* The region has never been drawn (or its buffers were freed on a resize). */
    return false;
  }
  gpu::Texture *texture = GPU_viewport_color_texture(viewport, GPU_viewport_active_view_get(viewport));
  gpu::FrameBuffer *framebuffer = GPU_viewport_framebuffer_render_get(viewport);
  if (texture == nullptr || framebuffer == nullptr) {
    return false;
  }

  const int tex_w = GPU_texture_width(texture);
  const int tex_h = GPU_texture_height(texture);
  /* The colour texture is the region's render size, which is not always 1:1 with the region. */
  const float scale_x = float(tex_w) / float(region->winx);
  const float scale_y = float(tex_h) / float(region->winy);
  const int centre_x = int(float(region_x) * scale_x);
  const int centre_y = int(float(region_y) * scale_y);
  const int half = (info->size - 1) / 2;

  const int x0 = max_ii(0, centre_x - half);
  const int y0 = max_ii(0, centre_y - half);
  const int x1 = min_ii(tex_w, centre_x + half + 1);
  const int y1 = min_ii(tex_h, centre_y + half + 1);
  if (x1 <= x0 || y1 <= y0) {
    return false;
  }
  const int width = x1 - x0;
  const int height = y1 - y0;

  std::vector<float> pixels(size_t(width) * size_t(height) * 4, 0.0f);
  GPU_framebuffer_read_color(framebuffer, x0, y0, width, height, 4, 0, GPU_DATA_FLOAT, pixels.data());

  float linear[4] = {0.0f, 0.0f, 0.0f, 0.0f};
  const int count = width * height;
  for (int index = 0; index < count; index++) {
    linear[0] += pixels[index * 4 + 0];
    linear[1] += pixels[index * 4 + 1];
    linear[2] += pixels[index * 4 + 2];
    linear[3] += pixels[index * 4 + 3];
  }
  const float inverse = 1.0f / float(count);
  for (float &channel : linear) {
    channel *= inverse;
  }

  float display[4] = {linear[0], linear[1], linear[2], 1.0f};
  IMB_colormanagement_pixel_to_display_space_v4(
      display, display, &scene->view_settings, &scene->display_settings, DISPLAY_SPACE_COLOR_INSPECTION);

  copy_v4_v4(info->linear, linear);
  copy_v4_v4(info->display, display);
  info->ok = true;
  return true;
}

/** \} */

/* -------------------------------------------------------------------- */
/** \name Draw and modal loop
 * \{ */

static void color_probe_draw(const bContext *C, ARegion *region, void *arg)
{
  ColorProbeInfo *info = static_cast<ColorProbeInfo *>(arg);
  if (!info->ok) {
    return;
  }
  Scene *scene = CTX_data_scene(C);
  if (scene == nullptr) {
    return;
  }
  /* Exactly the image editor's bar: the linear values as `fp`, the same values as `linearcol`
   * (the swatch and the "Display" row are derived from them by colour management). */
  float rgba[4] = {info->linear[0], info->linear[1], info->linear[2], 1.0f};
  ED_image_draw_info(
      scene, region, true, false, 3, info->x, info->y, nullptr, rgba, rgba);
}

static void color_probe_apply(bContext *C, wmOperator *op, const int mval[2])
{
  ColorProbeInfo *info = static_cast<ColorProbeInfo *>(op->customdata);
  if (info == nullptr) {
    return;
  }
  /* A scripted `INVOKE_DEFAULT` can carry the window cursor position, which is negative in
   * region space when the cursor is over the header. Clamp instead of failing, so the sample
   * lands on the nearest pixel. */
  ARegion *region = CTX_wm_region(C);
  int x = mval[0];
  int y = mval[1];
  if (region != nullptr) {
    x = clamp_i(x, 0, max_ii(0, region->winx - 1));
    y = clamp_i(y, 0, max_ii(0, region->winy - 1));
  }
  color_probe_read(C, info, x, y);
  color_probe_props_set(CTX_wm_manager(C), info);
  ED_area_tag_redraw(CTX_wm_area(C));
}

static void color_probe_exit(bContext *C, wmOperator *op)
{
  ColorProbeInfo *info = static_cast<ColorProbeInfo *>(op->customdata);
  if (info == nullptr) {
    return;
  }
  ED_region_draw_cb_exit(info->art, info->draw_handle);
  ED_area_tag_redraw(CTX_wm_area(C));
  MEM_delete(info);
  op->customdata = nullptr;
}

static wmOperatorStatus color_probe_invoke(bContext *C, wmOperator *op, const wmEvent *event)
{
  ARegion *region = CTX_wm_region(C);
  if (region == nullptr || region->regiontype != RGN_TYPE_WINDOW) {
    return OPERATOR_CANCELLED;
  }
  if (WM_draw_region_get_viewport(region) == nullptr) {
    return OPERATOR_CANCELLED;
  }
  ColorProbeInfo *info = MEM_new_zeroed<ColorProbeInfo>(__func__);
  info->size = max_ii(1, RNA_int_get(op->ptr, "size"));
  if (info->size % 2 == 0) {
    info->size += 1;
  }
  info->art = region->runtime->type;
  info->draw_handle = ED_region_draw_cb_activate(
      region->runtime->type, color_probe_draw, info, REGION_DRAW_POST_PIXEL);
  op->customdata = info;

  color_probe_apply(C, op, event->mval);
  WM_event_add_modal_handler(C, op);
  return OPERATOR_RUNNING_MODAL;
}

static wmOperatorStatus color_probe_modal(bContext *C, wmOperator *op, const wmEvent *event)
{
  switch (event->type) {
    case MOUSEMOVE:
      color_probe_apply(C, op, event->mval);
      break;
    case LEFTMOUSE:
    case RIGHTMOUSE:
      /* Like the image editor's picker: the bar is there while the button is held. */
      if (event->val == KM_RELEASE) {
        color_probe_exit(C, op);
        return OPERATOR_CANCELLED;
      }
      break;
    case EVT_ESCKEY:
      if (event->val == KM_PRESS) {
        color_probe_exit(C, op);
        return OPERATOR_CANCELLED;
      }
      break;
    default:
      break;
  }
  return OPERATOR_RUNNING_MODAL;
}

static void color_probe_cancel(bContext *C, wmOperator *op)
{
  color_probe_exit(C, op);
}

/** \} */

/* -------------------------------------------------------------------- */
/** \name Operator
 * \{ */

static bool color_probe_poll(bContext *C)
{
  ARegion *region = CTX_wm_region(C);
  if (region == nullptr || region->regiontype != RGN_TYPE_WINDOW) {
    return false;
  }
  return ED_operator_region_view3d_active(C) && (WM_draw_region_get_viewport(region) != nullptr);
}

void VIEW3D_OT_color_probe(wmOperatorType *ot)
{
  ot->name = "Sample Color";
  ot->description =
      "Sample the color of the viewport pixel under the cursor: scene linear value and the "
      "value after the view transform";
  ot->idname = "VIEW3D_OT_color_probe";

  ot->invoke = color_probe_invoke;
  ot->modal = color_probe_modal;
  ot->cancel = color_probe_cancel;
  ot->poll = color_probe_poll;

  ot->flag = OPTYPE_BLOCKING;

  RNA_def_int(ot->srna,
              "size",
              1,
              1,
              33,
              "Sample Size",
              "Odd block of pixels whose scene linear values are averaged",
              1,
              9);
}

/** \} */

}  // namespace blender
