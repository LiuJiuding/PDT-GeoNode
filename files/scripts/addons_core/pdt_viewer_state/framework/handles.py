# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""Declarative controls - what a viewer state asks the framework to draw.

Two levels, matching the Houdini split:

* **ControlGroup** is the "handle set" the user switches with a shortcut: a
  Transform node has one group per mode (Move/Rotate/Scale, G/R/S), a falloff node
  will have separate "axis" and "shape" (and "guide") groups.  Groups in the same
  ``family`` are exclusive (radio); groups without a family are plain toggles.
* **Handle** is one interactive control inside a group.  The framework builds a
  native-looking gizmo for it and the generic maths in :mod:`.interaction` turns a
  drag into a world-space value.

Handle kinds (see :mod:`..utils.constants`):

============= ================================================== ================
kind          drawn as                                            drag produces
============= ================================================== ================
TRANSLATE     an arrow along ``axis``                           +/- along axis
PLANE         a flat square between the two plane axes           a 2D world delta
VIEW          a circle at the centre (view plane)                a 2D world delta
ROTATE        a ring around ``axis``                             an angle
SCALE         a line + box along ``axis``                        a ratio
UNIFORM       a box at the centre                                a ratio, all axes
============= ================================================== ================
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..utils.constants import (
    AXES,
    HANDLE_PLANE,
    HANDLE_ROTATE,
    HANDLE_SCALE,
    HANDLE_TRANSLATE,
    HANDLE_UNIFORM,
    HANDLE_VIEW,
    PLANE_IDS,
    VIEW_AXIS,
)


@dataclass(frozen=True)
class Handle:
    """One interactive control.  Immutable, so a state can hand out constants."""

    kind: str
    axis: str = "Z"
    label: str = ""
    #: Override the theme colour; None means "axis colour, grey for planes,
    #: white for the view handles".
    color: tuple | None = None
    #: Relative size multiplier (1.0 is the native transform-gizmo size).
    size: float = 1.0

    @property
    def id(self) -> str:
        if self.label:
            return f"{self.kind}:{self.axis}:{self.label}"
        return f"{self.kind}:{self.axis}"

    @property
    def is_axis_aligned(self) -> bool:
        return self.kind in {HANDLE_TRANSLATE, HANDLE_ROTATE, HANDLE_SCALE} and self.axis in AXES


#: Default clip order: the centre point must win over side-on rings, which is why
#: the view handles come last in the groups below.
@dataclass(frozen=True)
class ControlGroup:
    """A switchable set of handles (the "handle set" of a Houdini viewer state).

    ``family`` makes the group exclusive with other groups of the same family:
    activating one hides the siblings.  Without a family the group is a plain
    toggle, which is what a complex node (axis handles + shape handles + guide)
    wants: every set can be on at the same time, and its shortcut toggles it.
    """

    id: str
    label: str
    handles: tuple = ()
    #: Plain key (no modifier) that activates/toggles this group.
    shortcut: str | None = None
    #: Exclusive family id; groups sharing it behave like radio buttons.
    family: str | None = None
    #: Initial visibility for non-family groups (family groups: first one visible).
    visible: bool = False
    #: Draw the parts of ``ViewerState.draw_guide`` that belong to this group.
    guide: bool = False
    #: False hides the group entirely (e.g. the socket is driven by a link).
    enabled: bool = True

    def __post_init__(self):
        object.__setattr__(self, "handles", tuple(self.handles))

    def __len__(self):
        return len(self.handles)


def translate_handles(*, planes=True, view=True) -> list[Handle]:
    handles = [Handle(HANDLE_TRANSLATE, axis) for axis in AXES]
    if planes:
        handles += [Handle(HANDLE_PLANE, plane) for plane in PLANE_IDS]
    if view:
        handles.append(Handle(HANDLE_VIEW, VIEW_AXIS))
    return handles


def rotate_handles(*, view=True) -> list[Handle]:
    handles = [Handle(HANDLE_ROTATE, axis) for axis in AXES]
    if view:
        handles.append(Handle(HANDLE_ROTATE, VIEW_AXIS))
    return handles


def scale_handles(*, uniform=True) -> list[Handle]:
    handles = [Handle(HANDLE_SCALE, axis) for axis in AXES]
    if uniform:
        handles.append(Handle(HANDLE_UNIFORM, "XYZ"))
    return handles
