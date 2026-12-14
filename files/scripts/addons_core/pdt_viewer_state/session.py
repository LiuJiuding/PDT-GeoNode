# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Session state: which node one viewer state is bound to, and its lifetime.

The session is deliberately thin.  It fixes the target at trigger time, creates the
state instance and calls ``enter``/``exit``; everything else (handles, HUD, values)
lives on the state.  Keeping the target as *names* means an undo/redo that
re-allocates nodes cannot leave a dangling pointer behind - ``get_target``
re-resolves and the session ends cleanly when the node is gone.
"""

from __future__ import annotations

import traceback
from dataclasses import dataclass

import bpy

from . import hit_test
from .framework import registry
from .framework.state import Target
from .utils import tag_all_redraw


@dataclass
class Session:
    target: Target | None = None
    state: object | None = None
    active: bool = False
    #: Last refusal, for tests and the operator report.
    reason: str = ""


SESSION = Session()


def find_object_for_tree(tree):
    """The object whose Nodes modifier uses *tree*, preferring the active object."""
    if tree is None:
        return None
    users = []
    for obj in bpy.data.objects:
        for mod in obj.modifiers:
            if mod.type == "NODES" and mod.node_group == tree:
                users.append(obj)
                break
    if not users:
        return None
    active = bpy.context.view_layer.objects.active
    if active in users:
        return active
    return users[0]


def _node_types(cls):
    node_type = getattr(cls, "node_type", "")
    return (node_type,) if isinstance(node_type, str) else tuple(node_type)


def state_class_for(node):
    """The enabled state class serving *node*, or None (with SESSION.reason)."""
    cls = registry.state_for_node(node)
    if cls is None:
        SESSION.reason = "no viewer state for this node type"
        return None
    if not registry.is_enabled(cls):
        SESSION.reason = f"viewer state {cls.bl_idname!r} is disabled in the preferences"
        return None
    return cls


def get_target():
    """The live (object, node) for the fixed target, or None."""
    target = SESSION.target
    if target is None:
        return None
    resolved = target.resolve()
    if resolved is None:
        return None
    obj, node = resolved
    cls = SESSION.state.__class__ if SESSION.state is not None else None
    if cls is not None and node.bl_idname not in _node_types(cls):
        return None
    return obj, node


def active_state():
    """The state instance, or None - and quietly end a session whose node died."""
    if not SESSION.active:
        return None
    if get_target() is None:
        end()
        return None
    return SESSION.state


def is_active():
    return SESSION.active and get_target() is not None


def begin(context, event, node=None):
    """Arm a session for the node under the cursor / *node*; False when unusable."""
    if node is None:
        node = hit_test.node_under_cursor(context, event)
    if node is None:
        SESSION.reason = "hover a node with a viewer state"
        return False
    cls = state_class_for(node)
    if cls is None:
        return False
    tree = node.id_data
    obj = find_object_for_tree(tree)
    if obj is None:
        SESSION.reason = "the node tree is not used by any object's Nodes modifier"
        return False
    return begin_for_target(Target(obj.name, tree.name, node.name))


def begin_for_target(target: Target):
    """Arm a session for an explicit target (tests, QA harness, retargeting)."""
    resolved = target.resolve()
    if resolved is None:
        SESSION.reason = "target does not resolve"
        return False
    _obj, node = resolved
    cls = state_class_for(node)
    if cls is None:
        return False
    previous = SESSION.state if SESSION.active else None
    state = cls(target)
    try:
        state._prepare_groups()
        state.enter()
    except Exception:  # noqa: BLE001 - a broken state must not wedge the session
        traceback.print_exc()
        SESSION.reason = f"{cls.bl_idname}.enter() raised"
        return False
    if previous is not None:
        # Retargeting: the old state must still see its exit() so it can drop
        # whatever it registered (handlers, temp data).
        try:
            previous.exit()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    SESSION.target = target
    SESSION.state = state
    SESSION.active = True
    SESSION.reason = "running"
    state.started = True
    _reset_overlays()
    tag_all_redraw()
    return True


def end(silent=False):
    state = SESSION.state
    SESSION.active = False
    SESSION.target = None
    SESSION.state = None
    if state is not None and not silent:
        try:
            state.exit()
        except Exception:  # noqa: BLE001 - report but never block the end
            traceback.print_exc()
    _reset_overlays()
    tag_all_redraw()


def retarget(context, event, node=None):
    """Switch an active session to another node, without stacking operators."""
    if node is None:
        node = hit_test.node_under_cursor(context, event)
    if node is None:
        return False
    cls = state_class_for(node)
    if cls is None:
        return False
    tree = node.id_data
    obj = find_object_for_tree(tree)
    if obj is None:
        return False
    return begin_for_target(Target(obj.name, tree.name, node.name))


def _reset_overlays():
    try:
        from . import interface

        interface.reset()
    except Exception:  # noqa: BLE001 - import order during register/unregister
        pass
