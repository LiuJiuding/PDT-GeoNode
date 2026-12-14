# PDT Viewer State

Houdini-style **viewer states** for Blender: hover a node, press your own
Node Editor shortcut, and edit it with native-looking viewport handles, a compact
**read-only hint bar** (the state's shortcuts, never an editable panel), and
optional **guide geometry**.  More importantly it is a **template library**: a new
viewer state is one small class and one `register_state()` call, and the
preferences panel lists/installs them.

## Write a state

Copy `templates/viewer_state.py`, fill in the class, register it:

```python
from pdt_viewer_state import framework
from pdt_viewer_state.framework.handles import ControlGroup, Handle

class MyFalloffState(framework.ViewerState):
    bl_idname = "my_falloff_state"
    node_type = "GeometryNodeMyFalloff"

    def origin(self):                    # where the handles sit (world space)
        return self.obj.matrix_world.translation

    def control_groups(self):
        # exclusive family: A / S switch between axis and shape handles;
        # "ring" is independent and toggles with O.
        return [
            ControlGroup("axis", "Axis", (Handle("TRANSLATE", "X"),),
                         shortcut="A", family="falloff", visible=True),
            ControlGroup("shape", "Shape", (Handle("SCALE", "X"),),
                         shortcut="S", family="falloff"),
            ControlGroup("ring", "Guide Ring", (), shortcut="O", visible=True, guide=True),
        ]

    def draw_guide(self, guide):
        if self.guide_visible("ring"):
            guide.circle(self.origin(), (0, 0, 1), 1.0)     # orange guide ring

    def drag_update(self, handle, payload, tweak):
        ...                              # payload is world space / radians / ratio

framework.register_state(MyFalloffState)    # in register()
framework.unregister_state(MyFalloffState)  # in unregister()
```

The framework draws the handles (arrow / plane / ring / box primitives Blender's
own gizmos use), calibrates the drag (projection, angles, snapping with Ctrl,
precision with Shift), prints the shortcut list in the hint bar and renders the
guide geometry; a state only maps a world-space number onto its node.  The working
reference is `states/transform.py`.

## Framework API

| Module | What it gives you |
| --- | --- |
| `framework.state.ViewerState` | the class to subclass: placement, `control_groups()`, `hints()`, `draw_guide()`, `drag_*`, `key()` |
| `framework.handles` | `ControlGroup`, `Handle`, `translate_handles()`, `rotate_handles()`, `scale_handles()` |
| `framework.guide` | `Guide`: `line`, `polyline`, `circle`, `arc`, `point`, `label` (world-space) |
| `framework.registry` | `register_state()`, `unregister_state()`, `states()`, `state_for_node()` |
| `framework.interaction` | the drag maths; `snap_value()`, `snap_vector()`, `snap_active()` |

Control groups are the answer to "complex nodes have several kinds of handles":
groups in one `family` are exclusive (radio), groups without a family are
independent toggles; each one has its own shortcut and is printed in the hint bar.

## Use the built-in state

1. Enable the add-on: *Preferences > Add-ons > PDT Viewer State*.
2. Bind the shortcut: *Preferences > Keymap*, search **PDT Viewer State** - the
   add-on ships one **unbound** item and never assigns a key itself.
3. Hover a **Transform Geometry** node and press the shortcut.
4. Hint bar (top-left, read-only): active group + shortcuts.
   Keys: `G`/`R`/`S` switch Move/Rotate/Scale, `Ctrl` snaps, `Shift` is precise,
   `Esc` ends the session.
5. Handles: arrows (axis move), flat squares (plane move), centre circle (view-plane
   move), rings (axis and view rotation), box-tipped lines (axis scale), centre box
   (uniform scale).  They follow `Node` orientation by default (object world rotation
   × the node's `Rotation`); in a session `M` cycles `Node → Object → World`
   (`Object` = object rotation only, `World` = global axes, following neither the
   object nor the node).  The session default is a **state-level** choice
   (`default_orientation`; the built-in Transform state uses `Node`), not an add-on
   preference - a future state can pick a different default.

## Settings

*Preferences > Add-ons > PDT Viewer State*:

* **Viewport** - hint bar on/off + scale, handle size (handle orientation is a state setting, not a preference)
* **Snapping** - translate / rotate / scale steps (hold Ctrl)
* **Installed Viewer States** - every registered state with its node type, each can
  be enabled or disabled without unloading the add-on
