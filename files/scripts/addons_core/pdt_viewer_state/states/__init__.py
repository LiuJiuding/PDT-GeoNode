# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Built-in viewer states.

Each module exposes a ``ViewerState`` subclass; this package registers them in a
deterministic order.  A third-party add-on does not have to touch this file - it
calls ``framework.register_state(MyState)`` from its own ``register()``.
"""

from __future__ import annotations

from .transform import TransformGeometryState

#: Registration order = order in the preferences panel.
BUILTIN_STATES = (TransformGeometryState,)


def register():
    from ..framework import registry

    for cls in BUILTIN_STATES:
        registry.register_state(cls)


def unregister():
    from ..framework import registry

    for cls in reversed(BUILTIN_STATES):
        registry.unregister_state(cls)
