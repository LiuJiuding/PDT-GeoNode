# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The state registry: which :class:`ViewerState` serves which node type.

This is the "install" side of the template library.  A state is a subclass of
:class:`~.state.ViewerState` with a unique ``bl_idname`` and a ``node_type``;
``register_state`` makes the session pick it up when the user triggers on a node
of that type.  States can be registered from any add-on (the built-in
``GeometryNodeTransform`` state does exactly that), and the preferences panel
lists and enables/disables everything registered.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # noqa: F401 - only for the type hints
    from .state import ViewerState


class RegistryError(ValueError):
    """A state cannot be registered (bad class, duplicate id, duplicate node)."""


#: node bl_idname -> state class
_BY_NODE: dict[str, type] = {}
#: state bl_idname -> state class
_BY_ID: dict[str, type] = {}
#: registration order (preferences panel, deterministic tests)
_ORDER: list[type] = []


def _node_types(cls) -> tuple[str, ...]:
    node_type = getattr(cls, "node_type", "")
    if isinstance(node_type, str):
        return (node_type,) if node_type else ()
    return tuple(node_type)


def _validate(cls) -> None:
    from .state import ViewerState

    if not isinstance(cls, type) or not issubclass(cls, ViewerState):
        raise RegistryError(f"{cls!r} is not a ViewerState subclass")
    state_id = getattr(cls, "bl_idname", "")
    if not state_id or not isinstance(state_id, str):
        raise RegistryError(f"{cls.__name__} has no bl_idname")
    if not _node_types(cls):
        raise RegistryError(f"{cls.__name__} has no node_type")
    if state_id in _BY_ID:
        existing = _BY_ID[state_id]
        if existing is cls:
            return
        raise RegistryError(f"bl_idname {state_id!r} is already registered by {existing.__name__}")
    for node_type in _node_types(cls):
        existing = _BY_NODE.get(node_type)
        if existing is not None and existing is not cls:
            raise RegistryError(
                f"node type {node_type!r} is already served by {existing.__name__}; "
                f"{cls.__name__} needs a lower priority or a different node type"
            )


def register_state(cls):
    """Register *cls*; returns it so it can be used as a decorator."""
    _validate(cls)
    state_id = cls.bl_idname
    if state_id in _BY_ID:
        return cls  # idempotent: the same class registered twice is a no-op
    _BY_ID[state_id] = cls
    for node_type in _node_types(cls):
        _BY_NODE[node_type] = cls
    _ORDER.append(cls)
    return cls


def unregister_state(cls):
    """Remove *cls*; safe to call for a class that is not registered."""
    state_id = getattr(cls, "bl_idname", "")
    registered = _BY_ID.get(state_id)
    if registered is None:
        return False
    _BY_ID.pop(state_id, None)
    for node_type in _node_types(registered):
        if _BY_NODE.get(node_type) is registered:
            _BY_NODE.pop(node_type, None)
    try:
        _ORDER.remove(registered)
    except ValueError:
        pass
    return True


def clear():
    _BY_NODE.clear()
    _BY_ID.clear()
    _ORDER.clear()


def state_for_node(node):
    """The state class serving *node*, or None."""
    if node is None:
        return None
    return _BY_NODE.get(getattr(node, "bl_idname", ""))


def state_by_id(state_id):
    return _BY_ID.get(state_id)


def states():
    """Every registered state class, in registration order."""
    return list(_ORDER)


def is_enabled(cls, context=None):
    """False when the user disabled this state in the preferences."""
    state_id = getattr(cls, "bl_idname", "")
    try:
        from .. import preferences

        return preferences.state_is_enabled(state_id, context)
    except Exception:  # noqa: BLE001 - no preferences (e.g. headless probe) means enabled
        return True


def enabled_states(context=None):
    return [cls for cls in _ORDER if is_enabled(cls, context)]
