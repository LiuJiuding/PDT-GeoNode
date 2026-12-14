# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The shortcut-triggered session operator.

It handles exactly three things: Esc (end the session / let a handle drag cancel
itself), the state's group shortcuts (``state.key()``), and passing every other
event through so navigation, selection and the gizmos keep working.  There is no
HUD interaction any more - the hint bar is read-only.
"""

from __future__ import annotations

import bpy
from bpy.types import Operator

from .. import session
from ..utils.constants import SESSION_OP_IDNAME


class PDT_OT_viewer_state_session(Operator):
    """Hover a node with a viewer state and press the shortcut; Esc ends the session"""

    bl_idname = SESSION_OP_IDNAME
    bl_label = "PDT Viewer State Session"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "NODE_EDITOR"

    def invoke(self, context, event):
        if session.is_active():
            # Re-triggering while a session runs retargets it instead of stacking
            # a second modal operator.
            session.retarget(context, event)
            return {"CANCELLED"}
        if not session.begin(context, event):
            self.report({"INFO"}, session.SESSION.reason)
            return {"CANCELLED"}
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if not session.is_active():
            return {"CANCELLED"}
        state = session.active_state()
        if state is None:
            return {"CANCELLED"}

        if event.type == "ESC" and event.value == "PRESS":
            from .. import gizmo

            if gizmo.is_dragging():
                # A handle modal owns the mouse: let Esc reach it so it can cancel
                # (and restore the value) instead of ending the session.
                return {"PASS_THROUGH"}
            session.end()
            return {"FINISHED"}

        if event.value == "PRESS" and not (event.ctrl or event.shift or event.alt):
            try:
                if state.key(event):
                    return {"RUNNING_MODAL"}
            except Exception:  # noqa: BLE001 - a broken key handler must not wedge the modal
                import traceback

                traceback.print_exc()

        return {"PASS_THROUGH"}

    def cancel(self, context):
        session.end()


classes = (PDT_OT_viewer_state_session,)
