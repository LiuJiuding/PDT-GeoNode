# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Public API of the viewer-state template library.

A third-party add-on only needs this module::

    from pdt_viewer_state import framework
    from pdt_viewer_state.framework.handles import ControlGroup, Handle

    class MyState(framework.ViewerState):
        bl_idname = "my_state"
        node_type = "GeometryNodeMyNode"

        def control_groups(self):
            return [ControlGroup("shape", "Shape", (Handle("SCALE", "X"),), shortcut="S")]

        def draw_guide(self, guide):
            guide.circle(self.origin(), (0, 0, 1), 1.0)

    framework.register_state(MyState)

Built-in states are registered the same way from ``pdt_viewer_state/states/``.
"""

from __future__ import annotations

from .guide import Guide
from .handles import (
    ControlGroup,
    Handle,
    rotate_handles,
    scale_handles,
    translate_handles,
)
from .interaction import Drag, DragResult
from .registry import (
    RegistryError,
    enabled_states,
    register_state,
    state_by_id,
    state_for_node,
    states,
    unregister_state,
)
from .state import Target, ViewerState

__all__ = (
    "ControlGroup",
    "Drag",
    "DragResult",
    "Guide",
    "Handle",
    "RegistryError",
    "Target",
    "ViewerState",
    "enabled_states",
    "register_state",
    "rotate_handles",
    "scale_handles",
    "state_by_id",
    "state_for_node",
    "states",
    "translate_handles",
    "unregister_state",
)
