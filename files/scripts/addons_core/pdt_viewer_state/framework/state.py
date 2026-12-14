# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The viewer-state template: subclass :class:`ViewerState` to add a state.

A state owns exactly one node while a session runs.  It answers four questions and
gets the rest for free (gizmos, hint bar, drag calibration, snapping, undo, guide
rendering):

1. **what scene placement** the handles live at - :meth:`ViewerState.origin`,
   :meth:`ViewerState.orientation`;
2. **which controls** - :meth:`ViewerState.control_groups` returning
   :class:`~.handles.ControlGroup` items; each group has its own handles and an
   optional shortcut, so a complex node can show axis handles *and* shape handles
   and switch between them with keys (the Houdini viewer-state split);
3. **which shortcuts to print** - :meth:`ViewerState.hints` (read-only hint bar;
   there is deliberately no editable panel in the viewport);
4. **what a change means** - :meth:`ViewerState.drag_update` for handle drags.

Optional: :meth:`ViewerState.draw_guide` adds guide geometry (lines, rings, arcs,
points, labels) every redraw - the Blender counterpart of the Houdini
``sopguide``/``GeometryDrawable`` layer a falloff node needs.

The built-in ``GeometryNodeTransform`` state in ``states/transform.py`` is the
reference implementation; ``templates/viewer_state.py`` is the copy-me skeleton.
"""

from __future__ import annotations

from dataclasses import dataclass

import bpy
from mathutils import Quaternion, Vector

from ..utils import tag_all_redraw, undo_push


@dataclass(frozen=True)
class Target:
    """What the session is bound to, stored as names so undo/redo cannot dangle.

    ``object`` may be None for a node tree that no object uses yet - the session
    refuses those at trigger time, but a target can outlive its object for one
    redraw, and resolve() then answers None instead of raising.
    """

    object_name: str
    tree_name: str
    node_name: str

    def resolve(self):
        """(object, node) or None when anything went away."""
        obj = bpy.data.objects.get(self.object_name)
        tree = bpy.data.node_groups.get(self.tree_name)
        node = tree.nodes.get(self.node_name) if tree is not None else None
        if obj is None or tree is None or node is None:
            return None
        return obj, node

    @property
    def node(self):
        resolved = self.resolve()
        return resolved[1] if resolved else None

    @property
    def object(self):
        resolved = self.resolve()
        return resolved[0] if resolved else None

    @property
    def tree(self):
        return bpy.data.node_groups.get(self.tree_name)


class ViewerState:
    """Base class.  Only ``bl_idname``/``node_type`` are mandatory."""

    #: Unique id, also the key preferences use to enable/disable the state.
    bl_idname: str = ""
    #: Node bl_idname (or a tuple of them) this state serves.
    node_type: str = ""
    #: Human label, shown in the hint bar and the preferences panel.
    label: str = ""
    #: One line for the preferences panel / template docs.
    description: str = ""

    def __init__(self, target: Target):
        self.target = target
        #: Ids of the currently shown control groups (managed by the framework).
        self.visible_groups: set[str] = set()
        #: The group whose label is printed in the hint header.
        self.active_group_id: str | None = None
        #: Session bookkeeping (set by the session module).
        self.started = False

    # ------------------------------------------------------------- convenience
    @property
    def node(self):
        return self.target.node

    @property
    def obj(self):
        return self.target.object

    def redraw(self):
        tag_all_redraw()

    def undo_push(self, message="PDT Viewer State"):
        undo_push(message)

    # ------------------------------------------------------------- lifecycle
    def enter(self):
        """Called once when the session starts; raise to refuse the session."""

    def exit(self):
        """Called once when the session ends (or the target disappears)."""

    # ------------------------------------------------------------- placement
    def origin(self) -> Vector:
        """World-space centre of the handles."""
        return Vector((0.0, 0.0, 0.0))

    def orientation(self) -> Quaternion:
        """World-space rotation the axis handles are aligned to."""
        return Quaternion()

    def handle_scale(self) -> float:
        """Extra size multiplier for the handles (1.0 = native size)."""
        return 1.0

    # ------------------------------------------------------------- controls
    def control_groups(self):
        """List of :class:`~.handles.ControlGroup`; [] hides the gizmos."""
        return []

    def _enabled_groups(self):
        # NOTE: no `_ensure_groups()` here - `_prepare_groups()` calls this method,
        # and the lazy guard would re-enter it forever (measured RecursionError).
        return [group for group in self.control_groups() if group.enabled]

    def _ensure_groups(self):
        """Lazily prepare visibility when a caller skipped the session."""
        if self.active_group_id is None and not self.visible_groups:
            self._prepare_groups()

    def _prepare_groups(self):
        """Pick the initial visibility: one group per exclusive family, the rest
        from ``ControlGroup.visible``.  Called by the session before ``enter``."""
        groups = self._enabled_groups()
        self.visible_groups = set()
        families: dict[str, list] = {}
        for group in groups:
            if group.family:
                families.setdefault(group.family, []).append(group)
            elif group.visible:
                self.visible_groups.add(group.id)
        for members in families.values():
            chosen = next((group for group in members if group.visible), members[0])
            self.visible_groups.add(chosen.id)
        visible = [group.id for group in groups if group.id in self.visible_groups]
        self.active_group_id = visible[0] if visible else None

    def group(self, group_id):
        for group in self.control_groups():
            if group.id == group_id:
                return group
        return None

    def visible_group_ids(self):
        """Visible group ids in declaration order (hint header, tests)."""
        self._ensure_groups()
        return [
            group.id
            for group in self.control_groups()
            if group.enabled and group.id in self.visible_groups
        ]

    def is_group_visible(self, group_id) -> bool:
        group = self.group(group_id)
        if group is None or not group.enabled:
            return False
        return group_id in self.visible_groups

    def active_group(self):
        group = self.group(self.active_group_id) if self.active_group_id else None
        if group is not None and group.enabled and group.id in self.visible_groups:
            return group
        visible = self.visible_group_ids()
        return self.group(visible[0]) if visible else None

    def set_group(self, group_id, visible=True) -> bool:
        """Show/hide a group.  Showing an exclusive group hides its siblings."""
        group = self.group(group_id)
        if group is None or not group.enabled:
            return False
        if visible:
            if group.family:
                for sibling in self._enabled_groups():
                    if sibling.family == group.family and sibling.id != group.id:
                        self.visible_groups.discard(sibling.id)
            self.visible_groups.add(group.id)
            self.active_group_id = group.id
        else:
            self.visible_groups.discard(group.id)
            if self.active_group_id == group.id:
                remaining = self.visible_group_ids()
                self.active_group_id = remaining[0] if remaining else None
        self.redraw()
        return True

    def toggle_group(self, group_id) -> bool:
        group = self.group(group_id)
        if group is None or not group.enabled:
            return False
        if group.family:
            # An exclusive group cannot be hidden by its own shortcut - pressing
            # it again just keeps it active (the alternative is a state with no
            # handles at all, which reads as a bug).
            return self.set_group(group_id, True)
        return self.set_group(group_id, not self.is_group_visible(group_id))

    def activate_group(self, group_id) -> bool:
        group = self.group(group_id)
        if group is None or not group.enabled:
            return False
        if group.family:
            return self.set_group(group_id, True)
        return self.toggle_group(group_id)

    def handles(self):
        """Concatenation of the visible groups' handles."""
        self._ensure_groups()
        handles = []
        for group in self._enabled_groups():
            if group.id in self.visible_groups:
                handles.extend(group.handles)
        return handles

    # ------------------------------------------------------------- hints
    def hints(self):
        """Read-only (key, label) rows for the hint bar."""
        self._ensure_groups()
        rows = []
        for group in self._enabled_groups():
            if group.shortcut:
                rows.append((group.shortcut, group.label))
        rows.extend(self.extra_hints())
        return rows

    def extra_hints(self):
        return []

    def title(self):
        return self.label or self.bl_idname

    def subtitle(self):
        """Optional second line under the title (usually empty)."""
        return ""

    def group_label(self) -> str:
        self._ensure_groups()
        group = self.active_group()
        return group.label if group is not None else ""

    # ------------------------------------------------------------- keys
    def key(self, event) -> bool:
        """Group shortcuts first, then :meth:`on_key`; True when consumed."""
        if getattr(event, "value", "PRESS") != "PRESS":
            return False
        if getattr(event, "ctrl", False) or getattr(event, "shift", False) or getattr(event, "alt", False):
            return False
        event_type = str(getattr(event, "type", "")).upper()
        for group in self._enabled_groups():
            if group.shortcut and group.shortcut.upper() == event_type:
                return self.activate_group(group.id)
        return bool(self.on_key(event))

    def on_key(self, event) -> bool:
        """Extra state-specific keys; group shortcuts are handled above."""
        return False

    # ------------------------------------------------------------- guide
    def draw_guide(self, guide):
        """Add guide geometry for this frame; see :class:`~.guide.Guide`."""

    def guide_visible(self, group_id) -> bool:
        """True when the group is visible and advertised ``guide=True``."""
        group = self.group(group_id)
        if group is None or not group.guide:
            return False
        return self.is_group_visible(group_id)

    # ------------------------------------------------------------- interaction
    def drag_begin(self, handle):
        """A handle drag started; snapshot the values here."""

    def drag_update(self, handle, value, tweak):
        """Apply a new value produced by the generic interaction math.

        ``value`` is a float for axis handles and a Vector/tuple for
        plane/view/uniform handles.  ``tweak`` is a set containing ``'SNAP'``
        and/or ``'PRECISE'`` when the user held Ctrl/Shift.
        """

    def drag_end(self, handle, cancel=False):
        """A handle drag ended; ``cancel`` means restore ``drag_begin`` state."""

    # ------------------------------------------------------------- snapping
    def snap_enabled(self) -> bool:
        """Extra snap switch on top of holding Ctrl (states may override)."""
        return False

    def snap_steps(self) -> dict:
        """World-unit / radian snapping steps for the handle kinds."""
        try:
            from .. import preferences

            return preferences.snap_steps()
        except Exception:  # noqa: BLE001 - headless probe without preferences
            import math

            from ..utils.constants import (
                DEFAULT_SNAP_ROTATE,
                DEFAULT_SNAP_SCALE,
                DEFAULT_SNAP_TRANSLATE,
            )

            return {
                "translate": DEFAULT_SNAP_TRANSLATE,
                "rotate": math.radians(DEFAULT_SNAP_ROTATE),
                "scale": DEFAULT_SNAP_SCALE,
            }
