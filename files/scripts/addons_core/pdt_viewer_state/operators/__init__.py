# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The add-on's operators and their registration list."""

from __future__ import annotations

import bpy

from .session import PDT_OT_viewer_state_session

classes = (PDT_OT_viewer_state_session,)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:  # noqa: BLE001
            pass
