"""PDT Python SOP acceptance: node contract + the v1 `geo_0…geo_3` API.

    blender.exe -b --factory-startup --python-exit-code 1 --python <this file>

Groups (each line names what it pins):

  P-1  the node exists with exactly these sockets: Geometry, Input 1…3, Code (string), and one
       Geometry output; an unwired `Code` is a pass-through
  P-2  `geo_0.mesh.positions` is a writable numpy view: in-place edits reach the evaluated mesh
  P-3  `geo_0.mesh.points[i].position` (`.x/.y/.z`) is a live view and moves the point
  P-4  `geo_0.mesh.num_points` reports the point count
  P-5  a Python exception becomes a node **error** and leaves empty geometry
  P-6  `import bpy` is refused (the API is deliberately bpy-free)
  P-7  nothing but positions changes: the face count survives (no topology in v1)
  P-8  the code field survives save -> reload, and the node type comes back
  P-9  the same code twice gives the same result (nothing is baked, deterministic)
  A-1  point attributes are exposed by name (built-ins like `position` are not)
  A-2  reading an attribute gives its values; writing it in place writes back
  A-3  int / bool / float3 attributes round-trip with their type
  A-4  assigning a new array creates the attribute, including `(N, 3)` float3
  A-5  assigning a different type replaces the attribute's type
  A-6  a wrong-length assignment is an error, not a silent truncation
  R-1  streams 1…3 are read-only: writing their positions is an error
  R-2  a connected `Input 1` is readable through `geo_1.mesh.positions`
  R-3  an unconnected input is an empty stream (`geo_2.is_empty`)
  R-4  `pdt.api_version` is exposed
  R-5  `geo_0.is_writable` is true and `geo_1.is_writable` is false
  R-6  assigning an attribute on a read-only stream is refused
  T-13 an empty input can be built from nothing (and T-14 stays empty without a warning)
  C-1  a fresh node has no channels
  C-2  channels are sockets and their float / int / vector values are readable
  C-3  a linked channel is evaluated before the script sees it
  C-4  an unknown channel is a KeyError -> node error + empty geometry
  C-5  channels are read-only (assigning one raises)

Detail norms, the API surface and the design record live in
`docs/24-Python几何节点可行性调研.md`, `spec/pdt_python.md` (L0) and
`docs/reference/pythonsop-api.md`;
`docs/manual/nodes/pdt_python.md` is the user manual (written when the surface
stabilizes; `docs/26-Python节点实施记录.md` holds the measurements).
"""

from __future__ import annotations

import os

import bpy
import numpy as np

CHECKS = 0
FAILURES = []
NODE_TYPE = "GeometryNodePDTPython"
ATTRS = ("w", "n", "i", "flag")


def check_true(label: str, condition: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    if condition:
        print(f"OK   {label}")
    else:
        FAILURES.append(label)
        print(f"FAIL {label} :: {detail}")


def check_close(label: str, actual: float, expected: float, eps: float = 1e-5) -> None:
    check_true(label, abs(actual - expected) <= eps, f"got {actual!r}, expected {expected!r}")


def add_test_attributes(me):
    """Fixture: one attribute of every type the v1 API understands."""
    values = {
        "w": ("FLOAT", "value", [1.0, 2.0, 3.0, 4.0]),
        "n": ("FLOAT_VECTOR", "vector", [0, 0, 1, 0, 1, 0, 1, 0, 0, 0, 0, -1]),
        "i": ("INT", "value", [10, 20, 30, 40]),
        "flag": ("BOOLEAN", "value", [True, False, True, False]),
    }
    for name, (data_type, prop, data) in values.items():
        attribute = me.attributes.new(name, data_type, "POINT")
        attribute.data.foreach_set(prop, data)


def make_plane(name, z=0.0):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(-1, -1, z), (1, -1, z), (1, 1, z), (-1, 1, z)], [], [(0, 1, 2, 3)])
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    return ob


def make_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ob = make_plane("Plane", 0.0)
    add_test_attributes(ob.data)
    other = make_plane("Other", 5.0)
    add_test_attributes(other.data)

    tree = bpy.data.node_groups.new("PythonSOPTree", "GeometryNodeTree")
    tree.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    mod = ob.modifiers.new("GeometryNodes", "NODES")
    mod.node_group = tree

    gin = tree.nodes.new("NodeGroupInput")
    gout = tree.nodes.new("NodeGroupOutput")
    sop = tree.nodes.new(NODE_TYPE)
    info = tree.nodes.new("GeometryNodeObjectInfo")
    info.transform_space = "ORIGINAL"
    info.inputs["Object"].default_value = other

    tree.links.new(gin.outputs["Geometry"], sop.inputs["Geometry"])
    tree.links.new(info.outputs["Geometry"], sop.inputs["Input 1"])
    tree.links.new(sop.outputs["Geometry"], gout.inputs["Geometry"])
    bpy.context.view_layer.update()
    return ob, tree, mod, sop


def read_attribute(me, name, domain="POINT"):
    attribute = me.attributes.get(name)
    if attribute is None or attribute.domain != domain:
        return None, None
    count = len(attribute.data)
    if attribute.data_type == "FLOAT":
        values = np.empty(count, dtype=np.float32)
        attribute.data.foreach_get("value", values)
    elif attribute.data_type == "INT":
        values = np.empty(count, dtype=np.int32)
        attribute.data.foreach_get("value", values)
    elif attribute.data_type == "BOOLEAN":
        values = np.empty(count, dtype=bool)
        attribute.data.foreach_get("value", values)
    elif attribute.data_type == "FLOAT_VECTOR":
        values = np.empty(count * 3, dtype=np.float32)
        attribute.data.foreach_get("vector", values)
        values = values.reshape(count, 3)
    elif attribute.data_type == "FLOAT2":
        values = np.empty(count * 2, dtype=np.float32)
        attribute.data.foreach_get("vector", values)
        values = values.reshape(count, 2)
    else:
        return attribute.data_type, None
    return attribute.data_type, values


def evaluated(ob, attr_names=()):
    dg = bpy.context.evaluated_depsgraph_get()
    ob_eval = ob.evaluated_get(dg)
    me = ob_eval.to_mesh()
    try:
        n = len(me.vertices)
        co = np.empty(n * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        attributes = {}
        for spec in attr_names:
            name, domain = spec if isinstance(spec, tuple) else (spec, "POINT")
            attributes[spec] = read_attribute(me, name, domain)
        return co.reshape(n, 3), len(me.polygons), attributes
    finally:
        ob_eval.to_mesh_clear()


def cook(ob, tree, sop, code: str, attr_names=ATTRS):
    # `Source = Script` does not declare the Code socket at all, so only touch it when present.
    if "Code" in sop.inputs:
        sop.inputs["Code"].default_value = code
    tree.update_tag()
    bpy.context.view_layer.update()
    return evaluated(ob, attr_names)


def warnings(mod):
    return [(w.type, w.message) for w in mod.node_warnings]


def mean_z(positions) -> float:
    return float(positions[:, 2].mean()) if len(positions) else float("nan")


def scratch_dir():
    """A writable directory for the save/reload check.

    Order: `PDT_PYTHON_SOP_SCRATCH`, then next to `blender.exe` (the convention
    `test_pdt_wrangle.py` uses), then next to the repository. The build directory is
    read-only under the agent sandbox, and Blender's own temp dir is outside the workspace,
    so at least one of these is writable everywhere the gate runs; `None` = skip the check.
    """
    candidates = []
    override = os.environ.get("PDT_PYTHON_SOP_SCRATCH")
    if override:
        candidates.append(override)
    candidates.append(os.path.join(os.path.dirname(bpy.app.binary_path), "python_sop_scratch"))
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidates.append(os.path.join(os.path.dirname(repo), "pdt_scratch", "python_sop"))

    for path in candidates:
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, "_write_test")
            with open(probe, "w", encoding="utf-8") as handle:
                handle.write("x")
            os.remove(probe)
            return path
        except OSError:
            continue
    return None


def main() -> int:
    ob, tree, mod, sop = make_scene()

    # P-1: socket contract.
    inputs = [s.name for s in sop.inputs]
    outputs = [s.name for s in sop.outputs]
    check_true("P-1a sockets are Geometry, Input 1…3, Code, extend; one Geometry output",
               inputs == ["Geometry", "Input 1", "Input 2", "Input 3", "Code", ""]
               and outputs == ["Geometry"], f"{inputs} / {outputs}")
    check_true("P-1b Code is a string socket",
               sop.inputs["Code"].type == "STRING", sop.inputs["Code"].type)
    pos, faces, _ = cook(ob, tree, sop, "")
    check_true("P-1c empty code is a pass-through", pos.shape == (4, 3) and faces == 1,
               f"verts={pos.shape[0]} faces={faces}")

    # P-2: numpy positions.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 2] += 0.25")
    check_close("P-2 numpy positions move points", mean_z(pos), 0.25)
    check_true("P-2b faces survive a position edit", faces == 1, f"faces={faces}")

    # P-3: the `.position` proxy.
    pos, faces, _ = cook(ob, tree, sop, "for p in geo_0.mesh.points:\n    p.position.z += 1.0\n")
    check_close("P-3 geo_0.mesh.points[i].position moves the point", mean_z(pos), 1.0)

    # P-4: num_points.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 0] = geo_0.mesh.num_points")
    check_true("P-4 geo_0.mesh.num_points", np.allclose(pos[:, 0], 4.0), str(pos[:, 0].tolist()))

    # P-5: error -> node error + empty geometry.
    pos, faces, _ = cook(ob, tree, sop, "this is not python")
    mod_warnings = warnings(mod)
    check_true("P-5a Python error leaves empty geometry", pos.shape[0] == 0, f"verts={pos.shape[0]}")
    check_true("P-5b the error reaches the node as an ERROR warning",
               any(kind == "ERROR" and "NameError" in text for kind, text in mod_warnings),
               str(mod_warnings[:1]))

    # P-6: bpy is refused.
    pos, faces, _ = cook(ob, tree, sop, "import bpy")
    text = " ".join(text for _, text in warnings(mod))
    check_true("P-6 import bpy is refused",
               pos.shape[0] == 0 and "not available" in text, text[:160])

    # P-7: topology untouched.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 1] *= 2.0")
    check_true("P-7 topology survives (4 verts, 1 face)",
               pos.shape == (4, 3) and faces == 1, f"verts={pos.shape[0]} faces={faces}")

    # S-0: `Source` decides which code entry exists - only one is ever declared.
    check_true("S-0 Code mode declares the Code socket",
               "Code" in [s.name for s in sop.inputs], str([s.name for s in sop.inputs]))
    sop.source = "SCRIPT"
    bpy.context.view_layer.update()
    check_true("S-0 Script mode hides the Code socket",
               "Code" not in [s.name for s in sop.inputs], str([s.name for s in sop.inputs]))
    sop.source = "CODE"
    bpy.context.view_layer.update()
    check_true("S-0 going back to Code restores the socket",
               "Code" in [s.name for s in sop.inputs], str([s.name for s in sop.inputs]))

    # S-1 / S-2: the menu is authoritative, it is not a fallback rule.
    script_text = bpy.data.texts.new("pdt_python_script")
    script_text.write("geo_0.mesh.positions[:, 2] += 0.75\n")
    script_text_name = script_text.name
    sop.source = "SCRIPT"
    sop.script = script_text
    bpy.context.view_layer.update()
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 2] += 9.0")
    check_close("S-1 Script mode runs the Text datablock", mean_z(pos), 0.75)
    sop.source = "CODE"
    bpy.context.view_layer.update()
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 2] += 9.0")
    check_close("S-2 Code mode runs the Code field", mean_z(pos), 9.0)

    # S-4: Script mode with a blank Text warns and passes the input through (no fallback).
    sop.source = "SCRIPT"
    sop.script = script_text
    script_text.clear()
    bpy.context.view_layer.update()
    pos, faces, _ = cook(ob, tree, sop, "")
    text = " ".join(text for _, text in warnings(mod))
    check_true("S-4 a blank Script warns and passes the input through",
               pos.shape[0] == 4 and "passes through" in text, f"verts={pos.shape[0]} {text[:120]}")
    sop.source = "CODE"
    sop.script = None
    bpy.context.view_layer.update()

    # A-1: attribute names are exposed; built-ins are not.
    pos, faces, _ = cook(
        ob, tree, sop,
        "attrs = geo_0.mesh.point_attributes\n"
        "geo_0.mesh.positions[:, 0] = 1.0 if ('w' in attrs and 'position' not in attrs) else 0.0\n"
        "geo_0.mesh.positions[:, 1] = len(attrs)\n")
    check_true("A-1 point attributes are exposed by name, built-ins are not",
               np.allclose(pos[:, 0], 1.0) and np.allclose(pos[:, 1], 4.0),
               f"x={pos[0, 0]} count={pos[0, 1]}")

    # A-2: read values, write in place.
    pos, faces, attrs = cook(
        ob, tree, sop,
        "attrs = geo_0.mesh.point_attributes\n"
        "geo_0.mesh.positions[:, 0] = attrs['w']\n"
        "attrs['w'] *= 2.0\n")
    w_type, w_values = attrs["w"]
    check_true("A-2a reading a float attribute gives its values",
               np.allclose(pos[:, 0], [1.0, 2.0, 3.0, 4.0]), str(pos[:, 0].tolist()))
    check_true("A-2b writing it in place writes back",
               w_type == "FLOAT" and np.allclose(w_values, [2.0, 4.0, 6.0, 8.0]),
               f"{w_type} {w_values.tolist() if w_values is not None else None}")

    # A-3: int / bool / float3 round-trip.
    pos, faces, attrs = cook(
        ob, tree, sop,
        "attrs = geo_0.mesh.point_attributes\n"
        "attrs['i'] += 5\n"
        "attrs['flag'][:] = True\n"
        "attrs['n'] *= 2.0\n"
        "geo_0.mesh.positions[:, 0] = 1.0 if attrs.types['n'] == 'FLOAT3' else 0.0\n")
    i_type, i_values = attrs["i"]
    flag_type, flag_values = attrs["flag"]
    n_type, n_values = attrs["n"]
    check_true("A-3a int attribute round-trips",
               i_type == "INT" and np.allclose(i_values, [15, 25, 35, 45]),
               f"{i_type} {i_values.tolist() if i_values is not None else None}")
    check_true("A-3b bool attribute round-trips",
               flag_type == "BOOLEAN" and bool(np.all(flag_values)),
               f"{flag_type} {flag_values.tolist() if flag_values is not None else None}")
    check_true("A-3c float3 attribute round-trips, and `types` names it",
               n_type == "FLOAT_VECTOR"
               and np.allclose(n_values,
                               np.array([0, 0, 1, 0, 1, 0, 1, 0, 0, 0, 0, -1]).reshape(4, 3) * 2.0)
               and np.allclose(pos[:, 0], 1.0),
               f"{n_type} {n_values.tolist() if n_values is not None else None}")

    # A-4: creating attributes, including (N, 3).
    pos, faces, attrs = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "attrs = geo_0.mesh.point_attributes\n"
        "attrs['pdt_extra'] = np.arange(geo_0.mesh.num_points, dtype=np.float32) * 0.5\n"
        "attrs['pdt_vec'] = np.ones((geo_0.mesh.num_points, 3), np.float32) * 3.0\n",
        attr_names=("pdt_extra", "pdt_vec"))
    extra_type, extra_values = attrs["pdt_extra"]
    vec_type, vec_values = attrs["pdt_vec"]
    check_true("A-4a assigning a 1D array creates a float attribute",
               extra_type == "FLOAT" and np.allclose(extra_values, [0.0, 0.5, 1.0, 1.5]),
               f"{extra_type} {extra_values.tolist() if extra_values is not None else None}")
    check_true("A-4b assigning an (N, 3) array creates a float3 attribute",
               vec_type == "FLOAT_VECTOR" and np.allclose(vec_values, 3.0),
               f"{vec_type} {vec_values.tolist() if vec_values is not None else None}")

    # A-5: assigning a different type replaces the attribute.
    pos, faces, attrs = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "geo_0.mesh.point_attributes['i'] = np.full(geo_0.mesh.num_points, 0.25, np.float32)")
    i_type, i_values = attrs["i"]
    check_true("A-5 assigning a different type replaces the attribute",
               i_type == "FLOAT" and np.allclose(i_values, 0.25),
               f"{i_type} {i_values.tolist() if i_values is not None else None}")

    # A-6: wrong length is an error, not a silent truncation.
    pos, faces, _ = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "geo_0.mesh.point_attributes['w'] = np.zeros(3, np.float32)")
    text = " ".join(text for _, text in warnings(mod))
    check_true("A-6 a wrong-length assignment is an error",
               pos.shape[0] == 0 and "one value per" in text, text[:160])

    # R-1: streams 1..3 are read-only.
    pos, faces, _ = cook(ob, tree, sop, "geo_1.mesh.positions[0, 0] = 1.0")
    text = " ".join(text for _, text in warnings(mod))
    check_true("R-1 writing a read-only stream's positions is an error",
               pos.shape[0] == 0 and "read-only" in text, text[:160])

    # R-2: a connected Input 1 is readable; the "Other" plane sits at z = 5.
    pos, faces, _ = cook(
        ob, tree, sop, "geo_0.mesh.positions[:, 2] += geo_1.mesh.positions[:, 2]")
    check_close("R-2 geo_1 reads the connected input", mean_z(pos), 5.0)

    # R-3: an unconnected input is an empty stream.
    pos, faces, _ = cook(
        ob, tree, sop, "geo_0.mesh.positions[:, 0] = 1.0 if geo_2.is_empty else 0.0")
    check_true("R-3 an unconnected input is empty", np.allclose(pos[:, 0], 1.0), str(pos[0, 0]))

    # R-4: pdt.api_version.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 0] = pdt.api_version")
    check_true("R-4 pdt.api_version == 1", np.allclose(pos[:, 0], 1.0), str(pos[0, 0]))

    # R-5: writability flags.
    pos, faces, _ = cook(
        ob, tree, sop,
        "geo_0.mesh.positions[:, 0] = 1.0 if (geo_0.is_writable and not geo_1.is_writable) else 0.0")
    check_true("R-5 only geo_0 is writable", np.allclose(pos[:, 0], 1.0), str(pos[0, 0]))

    # R-6: assigning an attribute on a read-only stream is refused.
    pos, faces, _ = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "geo_1.mesh.point_attributes['x'] = np.zeros(geo_1.mesh.num_points, np.float32)")
    text = " ".join(text for _, text in warnings(mod))
    check_true("R-6 assigning an attribute on a read-only stream is refused",
               pos.shape[0] == 0 and "read-only" in text, text[:160])

    # T-1: add points, then a face built from the numbers add_point returned.
    pos, faces, _ = cook(
        ob, tree, sop,
        "m = geo_0.mesh\n"
        "n = m.num_points\n"
        "p0 = m.add_point([0.0, 0.0, 2.0])\n"
        "p1 = m.add_point([1.0, 0.0, 2.0])\n"
        "p2 = m.add_point([1.0, 1.0, 2.0])\n"
        "assert (p0, p1, p2) == (n, n + 1, n + 2), (p0, p1, p2, n)\n"
        "f = m.add_face([p0, p1, p2])\n"
        "assert f == 1, f\n"
        "m.positions[p1, 2] = 5.0\n")
    check_true("T-1 add_point/add_face build a triangle from new points",
               pos.shape[0] == 7 and faces == 2 and abs(float(pos[5, 2]) - 5.0) < 1e-5,
               f"verts={pos.shape[0]} faces={faces} z={pos[5, 2] if len(pos) > 5 else None}")

    # T-2: a face on existing points; its face attribute is written through the returned number.
    pos, faces, attrs = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "m = geo_0.mesh\n"
        "f = m.add_face([0, 1, 2, 3])\n"
        "m.face_attributes['pdt_tag'] = np.zeros(m.num_faces, np.int32)\n"
        "m.face_attributes['pdt_tag'][f] = 7\n",
        attr_names=(("pdt_tag", "FACE"),))
    tag_type, tag_values = attrs[("pdt_tag", "FACE")]
    check_true("T-2 add_face on existing points; face attribute keyed by its number",
               faces == 2 and tag_type == "INT" and tag_values is not None
               and int(tag_values[1]) == 7 and int(tag_values[0]) == 0,
               f"faces={faces} tag={tag_values.tolist() if tag_values is not None else None}")

    # T-3: topology is readable (offsets, corners, edges).
    pos, faces, _ = cook(
        ob, tree, sop,
        "m = geo_0.mesh\n"
        "m.positions[:, 0] = len(m.face_offsets)\n"
        "m.positions[:, 1] = m.num_corners\n"
        "m.positions[:, 2] = m.num_edges\n")
    check_true("T-3 face_offsets / num_corners / num_edges are readable",
               np.allclose(pos[:, 0], 2.0) and np.allclose(pos[:, 1], 4.0)
               and np.allclose(pos[:, 2], 4.0),
               f"offsets={pos[0, 0]} corners={pos[0, 1]} edges={pos[0, 2]}")

    # T-4: bulk add_points returns contiguous numbers.
    pos, faces, _ = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "m = geo_0.mesh\n"
        "idx = m.add_points(np.array([[0, 0, 1], [0, 0, 2]], np.float32))\n"
        "m.positions[0, 0] = idx[0]\n"
        "m.positions[0, 1] = idx[1]\n")
    check_true("T-4 add_points returns the contiguous numbers of the new points",
               pos.shape[0] == 6 and abs(float(pos[0, 0]) - 4.0) < 1e-5
               and abs(float(pos[0, 1]) - 5.0) < 1e-5,
               f"verts={pos.shape[0]} idx={pos[0, :2].tolist()}")

    # T-5: corner attributes round-trip.
    pos, faces, attrs = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "geo_0.mesh.corner_attributes['pdt_c'] = "
        "np.arange(geo_0.mesh.num_corners, dtype=np.float32)\n",
        attr_names=(("pdt_c", "CORNER"),))
    c_type, c_values = attrs[("pdt_c", "CORNER")]
    check_true("T-5 corner attributes round-trip",
               c_type == "FLOAT" and c_values is not None
               and np.allclose(c_values, [0.0, 1.0, 2.0, 3.0]),
               f"{c_type} {c_values.tolist() if c_values is not None else None}")

    # T-6: edge attributes round-trip.
    pos, faces, attrs = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "geo_0.mesh.edge_attributes['pdt_e'] = "
        "np.arange(geo_0.mesh.num_edges, dtype=np.float32) * 2.0\n",
        attr_names=(("pdt_e", "EDGE"),))
    e_type, e_values = attrs[("pdt_e", "EDGE")]
    check_true("T-6 edge attributes round-trip",
               e_type == "FLOAT" and e_values is not None
               and np.allclose(e_values, [0.0, 2.0, 4.0, 6.0]),
               f"{e_type} {e_values.tolist() if e_values is not None else None}")

    # T-7: remove_points drops the faces that used the point.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.remove_points([0])")
    check_true("T-7 remove_points drops the faces that used the point",
               pos.shape[0] == 3 and faces == 0, f"verts={pos.shape[0]} faces={faces}")

    # T-8: remove_faces keeps the points.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.remove_faces([0])")
    check_true("T-8 remove_faces keeps the points",
               pos.shape[0] == 4 and faces == 0, f"verts={pos.shape[0]} faces={faces}")

    # T-9: validation - a face needs at least 3 corners.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.add_face([0, 1])")
    text = " ".join(text for _, text in warnings(mod))
    check_true("T-9 a face with fewer than 3 corners is an error",
               pos.shape[0] == 0 and "fewer than 3" in text, text[:160])

    # T-10: validation - out-of-range corner numbers.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.add_face([0, 1, 99])")
    text = " ".join(text for _, text in warnings(mod))
    check_true("T-10 an out-of-range corner number is an error",
               pos.shape[0] == 0 and "must be in 0.." in text, text[:160])

    # T-11: a read-only stream refuses topology authoring.
    pos, faces, _ = cook(ob, tree, sop, "geo_1.mesh.add_point([0.0, 0.0, 0.0])")
    text = " ".join(text for _, text in warnings(mod))
    check_true("T-11 a read-only stream refuses add_point",
               pos.shape[0] == 0 and "read-only" in text, text[:160])

    # T-12: a loose edge can be added and removed; removal reports the count.
    pos, faces, _ = cook(
        ob, tree, sop,
        "m = geo_0.mesh\n"
        "e = m.add_edge([0, 2])\n"
        "added = m.num_edges\n"
        "gone = m.remove_edges([e])\n"
        "m.positions[0, 0] = added\n"
        "m.positions[0, 1] = gone\n"
        "m.positions[0, 2] = m.num_edges\n")
    check_true("T-12 add_edge / remove_edges work on loose edges",
               abs(float(pos[0, 0]) - 5.0) < 1e-5 and abs(float(pos[0, 1]) - 1.0) < 1e-5
               and abs(float(pos[0, 2]) - 4.0) < 1e-5,
               f"added={pos[0, 0]} gone={pos[0, 1]} edges={pos[0, 2]}")

    # T-13: an empty input is legal - the script runs once and builds from nothing.
    geometry_link = next(
        link for link in tree.links
        if link.to_node == sop and link.to_socket.name == "Geometry")
    tree.links.remove(geometry_link)
    pos, faces, _ = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "m = geo_0.mesh\n"
        "assert m.num_points == 0 and m.num_faces == 0, (m.num_points, m.num_faces)\n"
        "p = m.add_points(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32))\n"
        "m.add_face([p[0], p[1], p[2]])\n")
    check_true("T-13 an empty input can be built from nothing",
               pos.shape[0] == 3 and faces == 1,
               f"verts={pos.shape[0]} faces={faces}")

    # T-14: an empty input with a script that builds nothing stays empty, without a warning.
    pos, faces, _ = cook(ob, tree, sop, "pass")
    text = " ".join(text for _, text in warnings(mod))
    check_true("T-14 an empty input with no-op code stays empty and quiet",
               pos.shape[0] == 0 and faces == 0 and "ERROR" not in text and "WARNING" not in text,
               f"verts={pos.shape[0]} warnings={text[:120]}")

    # Reconnect the input and make sure the normal path still works.
    gin = next(node for node in tree.nodes if node.bl_idname == "NodeGroupInput")
    tree.links.new(gin.outputs["Geometry"], sop.inputs["Geometry"])
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 2] += 0.5")
    check_close("T-14b the connected input works again after relinking", mean_z(pos), 0.5)

    # T-15: views taken before a topology change are stale (PY-23).
    pos, faces, _ = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "m = geo_0.mesh\n"
        "old = m.positions\n"
        "m.add_points(np.zeros((1, 3), np.float32))\n"
        "old[0, 0] = 99.0\n")
    check_true("T-15a a positions view taken before add_points is stale",
               pos.shape[0] == 5 and abs(float(pos[0, 0]) + 1.0) < 1e-5,
               f"verts={pos.shape[0]} x={pos[0, 0] if len(pos) else None}")

    pos, faces, _ = cook(
        ob, tree, sop,
        "import numpy as np\n"
        "m = geo_0.mesh\n"
        "old_w = m.point_attributes['w']\n"
        "m.add_points(np.zeros((1, 3), np.float32))\n"
        "old_w[0] = 99.0\n"
        "m.positions[:, 0] = m.point_attributes['w']\n")
    check_true("T-15b an attribute view taken before add_points is stale",
               np.allclose(pos[:, 0], [1.0, 2.0, 3.0, 4.0, 0.0]),
               str(pos[:, 0].tolist()))

    # C-1: no channels by default.
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 0] = len(channels)")
    check_true("C-1 a fresh node has no channels",
               np.allclose(pos[:, 0], 0.0) and len(sop.channels) == 0, str(pos[0, 0]))

    # C-2: add channels and read float / int / vector values.
    sop.channels.new(socket_type="FLOAT", name="radius")
    sop.inputs["radius"].default_value = 2.5
    sop.channels.new(socket_type="INT", name="count")
    sop.inputs["count"].default_value = 3
    sop.channels.new(socket_type="VECTOR", name="offset")
    sop.inputs["offset"].default_value = (1.0, 2.0, 3.0)
    sop.channels.new(socket_type="STRING", name="tag")
    sop.inputs["tag"].default_value = "hello"
    check_true("C-2a channels become sockets",
               [s.name for s in sop.inputs][4:8] == ["radius", "count", "offset", "tag"],
               str([s.name for s in sop.inputs]))
    pos, faces, _ = cook(
        ob, tree, sop,
        "geo_0.mesh.positions[:, 0] = channels['radius']\n"
        "geo_0.mesh.positions[:, 1] = channels['count']\n"
        "geo_0.mesh.positions[:, 2] = channels['offset'].z\n"
        "geo_0.mesh.positions[0, 0] = 9.0 if channels.types['offset'] == 'VECTOR' else 0.0\n"
        "geo_0.mesh.positions[0, 1] = 7.0 if (channels['tag'] == 'hello' "
        "and channels.types['tag'] == 'STRING') else 0.0\n")
    check_true("C-2b float / int / vector / string channels are readable",
               abs(float(pos[1, 0]) - 2.5) < 1e-5 and abs(float(pos[1, 1]) - 3.0) < 1e-5
               and abs(float(pos[2, 2]) - 3.0) < 1e-5 and abs(float(pos[0, 0]) - 9.0) < 1e-5
               and abs(float(pos[0, 1]) - 7.0) < 1e-5,
               f"radius={pos[1, 0]} count={pos[1, 1]} z={pos[2, 2]} "
               f"offset_type={pos[0, 0]} tag={pos[0, 1]}")

    # C-3: a linked channel is read as its evaluated value.
    value_node = tree.nodes.new("ShaderNodeValue")
    value_node.outputs[0].default_value = 4.25
    link = tree.links.new(value_node.outputs[0], sop.inputs["radius"])
    pos, faces, _ = cook(
        ob, tree, sop, "geo_0.mesh.positions[:, 0] = channels['radius']")
    check_true("C-3 a linked channel is evaluated before the script sees it",
               np.allclose(pos[:, 0], 4.25), str(pos[0, 0]))
    tree.links.remove(link)

    # C-4: an unknown channel is a KeyError (error + empty geometry).
    pos, faces, _ = cook(ob, tree, sop, "geo_0.mesh.positions[:, 0] = channels['missing']")
    text = " ".join(text for _, text in warnings(mod))
    check_true("C-4 an unknown channel is an error",
               pos.shape[0] == 0 and "no channel" in text, text[:160])

    # C-5: channels are read-only.
    pos, faces, _ = cook(ob, tree, sop, "channels['radius'] = 1.0")
    text = " ".join(text for _, text in warnings(mod))
    check_true("C-5 channels cannot be written",
               pos.shape[0] == 0 and "does not support item assignment" in text, text[:160])

    # C-6: only the four value types are accepted as channels.
    try:
        sop.channels.new(socket_type="GEOMETRY", name="bad")
        check_true("C-6 only float / int / vector / string are channel types", False, "accepted")
    except RuntimeError:
        check_true("C-6 only float / int / vector / string are channel types", True)

    # P-8: save -> reload.
    scratch = scratch_dir()
    code = "geo_0.mesh.positions[:, 2] += channels['radius']"
    if scratch is None:
        print("[SKIP] P-8 save -> reload (no writable scratch directory)")
    else:
        path = os.path.join(scratch, "python_sop.blend")
        sop.inputs["Code"].default_value = code
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        ob2 = bpy.data.objects["Plane"]
        sop2 = next(n for n in ob2.modifiers["GeometryNodes"].node_group.nodes
                    if n.bl_idname == NODE_TYPE)
        check_true("P-8a code survives save -> reload",
                   sop2.inputs["Code"].default_value == code,
                   repr(sop2.inputs["Code"].default_value))
        check_true("P-8c channels survive save -> reload",
                   [item.name for item in sop2.channels] == ["radius", "count", "offset", "tag"]
                   and [item.socket_type for item in sop2.channels]
                   == ["FLOAT", "INT", "VECTOR", "STRING"],
                   f"{[(i.name, i.socket_type) for i in sop2.channels]}")
        check_true("P-8d channel values survive too",
                   abs(sop2.inputs["radius"].default_value - 2.5) < 1e-5
                   and sop2.inputs["count"].default_value == 3
                   and sop2.inputs["tag"].default_value == "hello",
                   f"radius={sop2.inputs['radius'].default_value} "
                   f"count={sop2.inputs['count'].default_value} "
                   f"tag={sop2.inputs['tag'].default_value!r}")
        pos, faces, _ = evaluated(ob2)
        check_close("P-8b the reloaded node still moves points (through a channel)",
                    mean_z(pos), 2.5)

        # S-3: Source = Script and the Text datablock survive save -> reload.
        text_name = script_text_name
        script_text = bpy.data.texts[text_name]
        script_text.clear()
        script_text.write("geo_0.mesh.positions[:, 2] += 3.5\n")
        sop2.source = "SCRIPT"
        sop2.script = script_text
        bpy.context.view_layer.update()
        bpy.ops.wm.save_as_mainfile(filepath=path)
        bpy.ops.wm.open_mainfile(filepath=path)
        ob3 = bpy.data.objects["Plane"]
        sop3 = next(n for n in ob3.modifiers["GeometryNodes"].node_group.nodes
                    if n.bl_idname == NODE_TYPE)
        check_true("S-3a the source mode and the script datablock survive save -> reload",
                   sop3.source == "SCRIPT" and sop3.script is not None
                   and sop3.script.name == text_name,
                   repr((sop3.source, sop3.script.name if sop3.script else None)))
        check_true("S-3b Script mode does not declare the Code socket after reload",
                   "Code" not in [s.name for s in sop3.inputs], str([s.name for s in sop3.inputs]))
        pos, faces, _ = evaluated(ob3)
        check_close("S-3c the reloaded node runs the script", mean_z(pos), 3.5)

        # P-9: nothing is baked between evaluations (back in Code mode, the snippet runs).
        sop3.source = "CODE"
        sop3.script = None
        tree2 = ob3.modifiers["GeometryNodes"].node_group
        pos_a, _, _ = cook(ob3, tree2, sop3, "geo_0.mesh.positions[:, 2] += 2.0")
        pos_b, _, _ = cook(ob3, tree2, sop3, "geo_0.mesh.positions[:, 2] += 2.0")
        check_true("P-9 repeated evaluation is deterministic and not baked",
                   abs(mean_z(pos_a) - mean_z(pos_b)) < 1e-6 and abs(mean_z(pos_b) - 2.0) < 1e-5,
                   f"a={mean_z(pos_a):.4f} b={mean_z(pos_b):.4f}")

        try:
            os.remove(path)
        except OSError:
            pass

    print(f"== test_pdt_python_sop: {CHECKS} checks, {len(FAILURES)} failed")
    for label in FAILURES:
        print(f"   failed: {label}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())



