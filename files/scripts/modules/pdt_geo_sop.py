# SPDX-FileCopyrightText: 2026 PDT Blender Authors
#
# SPDX-License-Identifier: GPL-2.0-or-later

"""The geometry API a `PDT Python SOP` script runs against.

The node calls :func:`run` **once per cook** with up to four geometry streams; the script
edits the first one in place. Nothing in this module touches `bpy` -- the node evaluates
during dependency-graph evaluation, where `bpy` data access is not safe, and the API is
plain arrays on purpose (that is also what makes it fast enough to be useful).

Surface (mesh only):

    geo_0 … geo_3                  geometry streams; geo_0 is writable, the others read-only
    geo_N.is_empty                 bool: the stream carries no components at all
    geo_N.is_writable              bool: only geo_0
    geo_N.components               ("mesh",) or ()
    geo_N.mesh                     MeshView or None
    geo_N.mesh.num_points          int
    geo_N.mesh.positions           numpy float32 (N, 3), writable in place (geo_0 only)
    geo_N.mesh.points              sequence of Point proxies (len, index, slice, iteration)
    geo_N.mesh.points[i].position  Vector view (`.x`/`.y`/`.z`, indexable) of one point
    geo_N.mesh.point_attributes    dict-like point attributes (see below)
    geo_N.mesh.num_faces           int
    geo_N.mesh.num_edges           int
    geo_N.mesh.num_corners         int
    geo_N.mesh.face_offsets        int32 (F+1,): the first corner of every face
    geo_N.mesh.corner_verts        int32 (M,): the point of every corner
    geo_N.mesh.edge_verts          int32 (E, 2): the two points of every edge
    geo_N.mesh.face_attributes     dict-like face attributes
    geo_N.mesh.edge_attributes     dict-like edge attributes
    geo_N.mesh.corner_attributes   dict-like corner attributes
    geo_N.mesh.add_point(p)        -> int absolute point number
    geo_N.mesh.add_points(P)       -> int32 (K,) absolute point numbers
    geo_N.mesh.add_face(points)    -> int absolute face number
    geo_N.mesh.add_faces(offsets, corner_verts) -> int32 (F,) absolute face numbers
    geo_N.mesh.add_edge(points)    -> int absolute edge number
    geo_N.mesh.add_edges(edge_verts) -> int32 (E,) absolute edge numbers
    geo_N.mesh.remove_points(i) / remove_faces(i) / remove_edges(i) -> int (how many went)
    channels                       the node's value channels (float / int / vector / string),
                                   evaluated (read-only)
    pdt.api_version                int, the API version this script runs against

Attributes are read **and written** through a dict-like container::

    import numpy as np

    attrs = geo_0.mesh.point_attributes
    attrs["width"] *= 2.0                  # existing float attribute
    attrs["axis"] = np.array([0, 1, 0])    # new int attribute (shape (N,))
    attrs["Cd"] = np.zeros((geo_0.mesh.num_points, 3), np.float32)  # new float3

Supported element types: ``bool``, ``int`` (int32), ``float`` (float32), ``float2``
(shape ``(N, 2)``), ``float3`` (shape ``(N, 3)``). Reading gives a live numpy view for
attributes that came in, so ``attrs["w"] += 1`` writes back; assigning a new array creates
the attribute (or replaces it, if the type changed). Deleting an attribute is not
supported yet.

Topology is edited on a **shadow** table: nothing is written back while the script runs,
the node rebuilds the mesh from the final arrays after the script returned successfully.
That is why the returned element numbers are stable within the cook (they are the final
numbers, not Houdini's ghost numbers), and why a failed script cannot leave a half-built
mesh behind. Removal is applied immediately to the shadow, so numbers shift after a
`remove_*` -- do not hold indices across one.

Streams 1…3 are **read-only**: their arrays are non-writable numpy arrays and their
attribute container refuses assignment. Writing to them raises; nothing they contain is
written back.

The numpy path is the intended one::

    geo_0.mesh.positions[:, 2] += np.sin(geo_0.mesh.positions[:, 0] * 3.0) * 0.2

`mesh.points` exists because Houdini's Python SOP reads like that, and per-point Python
is slow enough that it should look slow. Vectorised edits are typically three orders of
magnitude faster on a million points.

Not available on purpose: `bpy`, `bmesh`. Importing them raises ImportError (they would
either touch dependency-graph data from inside evaluation, or reach into Blender data a
node must not own). `numpy`, `mathutils`, `math` and the rest of the standard library are
available.
"""

from __future__ import annotations

import builtins
import traceback

import numpy as np

__all__ = [
    "AttributeDict",
    "Channels",
    "Geo",
    "MeshView",
    "Point",
    "PointAttributes",
    "Points",
    "Vector",
    "run",
]

#: Importing any of these inside a script is refused (see the module docstring).
_BLOCKED_IMPORTS = frozenset({"bpy", "_bpy", "bmesh", "gpu", "blf"})

_real_import = builtins.__import__


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level == 0 and name.split(".")[0] in _BLOCKED_IMPORTS:
        raise ImportError(
            f"{name!r} is not available inside a PDT Python SOP; "
            "use the `geo_0`…`geo_3` API (and numpy) instead"
        )
    return _real_import(name, globals, locals, fromlist, level)


def _make_builtins():
    namespace = dict(vars(builtins))
    namespace["__import__"] = _guarded_import
    return namespace


_SCRIPT_BUILTINS = _make_builtins()

# Wire codes shared with `BPY_geo_sop_run` (source/blender/python/BPY_extern.hh).
_TYPE_BOOL = 0
_TYPE_INT = 1
_TYPE_FLOAT = 2
_TYPE_FLOAT2 = 3
_TYPE_FLOAT3 = 4

_TYPE_DTYPES = {
    _TYPE_BOOL: np.bool_,
    _TYPE_INT: np.int32,
    _TYPE_FLOAT: np.float32,
    _TYPE_FLOAT2: np.float32,
    _TYPE_FLOAT3: np.float32,
}
_TYPE_COMPONENTS = {_TYPE_BOOL: 1, _TYPE_INT: 1, _TYPE_FLOAT: 1, _TYPE_FLOAT2: 2, _TYPE_FLOAT3: 3}
_TYPE_NAMES = {
    _TYPE_BOOL: "BOOL",
    _TYPE_INT: "INT",
    _TYPE_FLOAT: "FLOAT",
    _TYPE_FLOAT2: "FLOAT2",
    _TYPE_FLOAT3: "FLOAT3",
}

# Channel wire codes, shared with `BPY_geo_sop_run`.
_CHANNEL_FLOAT = 0
_CHANNEL_INT = 1
_CHANNEL_VECTOR = 2
_CHANNEL_STRING = 3
_CHANNEL_NAMES = {
    _CHANNEL_FLOAT: "FLOAT",
    _CHANNEL_INT: "INT",
    _CHANNEL_VECTOR: "VECTOR",
    _CHANNEL_STRING: "STRING",
}


class _PDT:
    """The `pdt` namespace injected into every script."""

    #: 1 = the surface described by `docs/reference/pythonsop-api.md`; additive changes keep it
    #: (the L0 `api-version` rule: only renames / removals / semantic changes bump it).
    api_version = 1


class Channels:
    """`channels`: the node's named value channels, as evaluated for this cook (read-only).

    A channel is a value socket the user adds to the node (float / int / vector / string).
    The script reads it like a dict: `channels["radius"]`. It cannot be written: channels are
    inputs.
    """

    __slots__ = ("_values", "_types")

    def __init__(self, values, types):
        self._values = values
        self._types = types

    def __len__(self):
        return len(self._values)

    def __iter__(self):
        return iter(self._values)

    def __contains__(self, name):
        return name in self._values

    def keys(self):
        return list(self._values)

    def get(self, name, default=None):
        return self._values.get(name, default)

    @property
    def types(self):
        """`{name: 'FLOAT' | 'INT' | 'VECTOR' | 'STRING'}`."""
        return {name: _CHANNEL_NAMES[code] for name, code in self._types.items()}

    def __getitem__(self, name):
        try:
            return self._values[name]
        except KeyError:
            available = ", ".join(sorted(self._values)) or "(none)"
            raise KeyError(f"no channel {name!r}; available: {available}") from None

    def __repr__(self):
        return f"Channels({', '.join(sorted(self._values)) or 'empty'})"


class Vector:
    """A view of one float3 (one point's position): `.x`/`.y`/`.z` are live, so writing
    them moves the point. Also indexable/iterable and convertible to numpy.

    This exists because `.position.z += 0.1` is how people write it; the fast path is
    still `mesh.positions[:, 2]` on the whole array at once.
    """

    __slots__ = ("_values",)

    def __init__(self, values):
        self._values = values

    @property
    def x(self):
        return float(self._values[0])

    @x.setter
    def x(self, value):
        self._values[0] = value

    @property
    def y(self):
        return float(self._values[1])

    @y.setter
    def y(self, value):
        self._values[1] = value

    @property
    def z(self):
        return float(self._values[2])

    @z.setter
    def z(self, value):
        self._values[2] = value

    def __len__(self):
        return 3

    def __getitem__(self, index):
        return float(self._values[index])

    def __setitem__(self, index, value):
        self._values[index] = value

    def __iter__(self):
        return iter((self.x, self.y, self.z))

    def __array__(self, dtype=None, copy=None):
        return np.asarray(self._values, dtype=dtype)

    def __repr__(self):
        return f"Vector({self.x:g}, {self.y:g}, {self.z:g})"


class Point:
    """One point of the geometry. `position` is a live view: writing it moves the point."""

    __slots__ = ("_mesh", "_index")

    def __init__(self, mesh, index):
        self._mesh = mesh
        self._index = index

    @property
    def index(self):
        return self._index

    @property
    def position(self):
        return Vector(self._mesh.positions[self._index])

    @position.setter
    def position(self, value):
        self._mesh.positions[self._index] = value

    def __repr__(self):
        return f"Point({self._index}, {self.position})"


class Points:
    """`mesh.points`: indexable/iterable view over the position array."""

    __slots__ = ("_mesh",)

    def __init__(self, mesh):
        self._mesh = mesh

    def __len__(self):
        return self._mesh.num_points

    def __getitem__(self, index):
        count = self._mesh.num_points
        if isinstance(index, slice):
            return [Point(self._mesh, i) for i in range(*index.indices(count))]
        if index < 0:
            index += count
        if not 0 <= index < count:
            raise IndexError(f"point index {index} out of range (0..{count - 1})")
        return Point(self._mesh, index)

    def __iter__(self):
        for i in range(self._mesh.num_points):
            yield Point(self._mesh, i)

    def __repr__(self):
        return f"Points({self._mesh.num_points})"


def _infer_type(values, count):
    """Map a numpy array to a wire type code, or explain why it cannot be stored."""
    array = np.asarray(values)
    if array.ndim not in (1, 2):
        raise ValueError(f"attribute arrays must be 1D or 2D, got {array.ndim} dimension(s)")
    if array.shape[0] != count:
        raise ValueError(
            f"attribute arrays need one value per element ({count}), got {array.shape[0]}"
        )
    if array.dtype == np.bool_:
        return _TYPE_BOOL, array
    if array.dtype.kind in "iu":
        return _TYPE_INT, array.astype(np.int32, copy=False)
    if array.dtype.kind == "f":
        if array.ndim == 1:
            return _TYPE_FLOAT, array.astype(np.float32, copy=False)
        if array.shape[1] == 2:
            return _TYPE_FLOAT2, array.astype(np.float32, copy=False)
        if array.shape[1] == 3:
            return _TYPE_FLOAT3, array.astype(np.float32, copy=False)
        raise ValueError(
            f"float attributes must be shape (N,), (N, 2) or (N, 3); got (N, {array.shape[1]})"
        )
    raise TypeError(
        f"unsupported attribute dtype {array.dtype!r}; "
        "use bool, int, float32, (N, 2) float32 or (N, 3) float32"
    )


class AttributeDict:
    """Dict-like container of the attributes of one domain (point / face / edge / corner).

    Reading returns the stored numpy array (a live view for the writable stream), assigning
    an array creates or replaces the attribute, `del` is not supported yet.
    """

    __slots__ = ("_values", "_types", "_count", "_writable", "_domain")

    def __init__(self, values, types, count, writable, domain="point"):
        self._values = values
        self._types = types
        self._count = count
        self._writable = writable
        self._domain = domain

    def __len__(self):
        return len(self._values)

    def __iter__(self):
        return iter(self._values)

    def __contains__(self, name):
        return name in self._values

    def keys(self):
        return list(self._values)

    @property
    def names(self):
        return list(self._values)

    @property
    def types(self):
        """`{name: 'FLOAT' | 'INT' | 'BOOL' | 'FLOAT2' | 'FLOAT3'}`."""
        return {name: _TYPE_NAMES[code] for name, code in self._types.items()}

    def __getitem__(self, name):
        try:
            return self._values[name]
        except KeyError:
            available = ", ".join(sorted(self._values)) or "(none)"
            raise KeyError(
                f"no {self._domain} attribute {name!r}; available: {available}"
            ) from None

    def __setitem__(self, name, values):
        if not self._writable:
            raise ValueError(
                "this geometry stream is read-only (only geo_0 can be written); "
                f"cannot set {self._domain} attribute {name!r}"
            )
        code, array = _infer_type(values, self._count)
        self._values[name] = array
        self._types[name] = code

    def __delitem__(self, name):
        raise NotImplementedError(
            "removing attributes is not supported yet; assign an empty/default array instead"
        )

    def _resize(self, new_count):
        """Grow (or shrink) every stored array to `new_count`, keeping the leading values."""
        if new_count == self._count:
            return
        for name, array in self._values.items():
            tail = array.shape[1:]
            grown = np.zeros((new_count, *tail), dtype=array.dtype)
            keep = min(new_count, len(array))
            if keep > 0:
                grown[:keep] = array[:keep]
            self._values[name] = grown
        self._count = new_count

    def _take(self, keep):
        """Keep only the elements selected by the boolean mask `keep`."""
        keep = np.asarray(keep, dtype=bool)
        for name, array in self._values.items():
            self._values[name] = np.ascontiguousarray(array[keep])
        self._count = int(keep.sum())

    def to_wire(self):
        return {
            name: (self._types[name], np.ascontiguousarray(array).tobytes())
            for name, array in self._values.items()
        }

    def __repr__(self):
        return (
            f"{type(self).__name__}({self._domain}: "
            f"{', '.join(sorted(self._values)) or 'empty'})"
        )


#: The class the API documents for point attributes (same container for every domain).
PointAttributes = AttributeDict


def _as_int_array(values, what):
    array = np.asarray(values)
    if array.dtype.kind not in "iu":
        raise TypeError(f"{what} must be integers, got dtype {array.dtype!r}")
    return array.astype(np.int32, copy=False)


class MeshView:
    """`geo_N.mesh`: the mesh of one geometry stream, plus the v2 topology authoring API."""

    __slots__ = (
        "_positions",
        "_points",
        "_point_attributes",
        "_face_offsets",
        "_corner_verts",
        "_edge_verts",
        "_face_attributes",
        "_edge_attributes",
        "_corner_attributes",
        "_writable",
        "_dirty",
    )

    def __init__(
        self,
        positions,
        point_attributes,
        writable,
        face_offsets=None,
        corner_verts=None,
        edge_verts=None,
        face_attributes=None,
        edge_attributes=None,
        corner_attributes=None,
    ):
        self._positions = positions
        self._points = Points(self)
        self._point_attributes = point_attributes
        self._face_offsets = (
            np.zeros(1, np.int32) if face_offsets is None else face_offsets.astype(np.int32)
        )
        self._corner_verts = (
            np.zeros(0, np.int32) if corner_verts is None else corner_verts.astype(np.int32)
        )
        self._edge_verts = (
            np.zeros((0, 2), np.int32) if edge_verts is None else edge_verts.reshape(-1, 2).astype(np.int32)
        )
        self._face_attributes = (
            face_attributes
            if face_attributes is not None
            else AttributeDict({}, {}, 0, writable, "face")
        )
        self._edge_attributes = (
            edge_attributes
            if edge_attributes is not None
            else AttributeDict({}, {}, 0, writable, "edge")
        )
        self._corner_attributes = (
            corner_attributes
            if corner_attributes is not None
            else AttributeDict({}, {}, 0, writable, "corner")
        )
        self._writable = writable
        self._dirty = False

    # -- read ---------------------------------------------------------

    @property
    def num_points(self):
        return len(self._positions)

    @property
    def positions(self):
        return self._positions

    @property
    def points(self):
        return self._points

    @property
    def point_attributes(self):
        return self._point_attributes

    @property
    def num_faces(self):
        return len(self._face_offsets) - 1

    @property
    def num_edges(self):
        return len(self._edge_verts)

    @property
    def num_corners(self):
        return len(self._corner_verts)

    @property
    def face_offsets(self):
        return self._face_offsets

    @property
    def corner_verts(self):
        return self._corner_verts

    @property
    def edge_verts(self):
        return self._edge_verts

    @property
    def face_attributes(self):
        return self._face_attributes

    @property
    def edge_attributes(self):
        return self._edge_attributes

    @property
    def corner_attributes(self):
        return self._corner_attributes

    @property
    def is_writable(self):
        return self._writable

    # -- topology (write) ---------------------------------------------

    def _require_writable(self, what):
        if not self._writable:
            raise ValueError(
                "this geometry stream is read-only (only geo_0 can be written); "
                f"cannot {what}"
            )

    def add_point(self, position):
        """Append one point; returns its **absolute** point number."""
        self._require_writable("add a point")
        return int(self.add_points(np.asarray([position], np.float32))[0])

    def add_points(self, positions):
        """Append `K` points from an `(K, 3)` array; returns their absolute numbers."""
        self._require_writable("add points")
        array = np.asarray(positions, np.float32)
        if array.ndim == 1:
            array = array.reshape(1, 3)
        if array.ndim != 2 or array.shape[1] != 3:
            raise ValueError(
                f"add_points() needs an (K, 3) float array, got shape {array.shape}"
            )
        start = self.num_points
        count = array.shape[0]
        grown = np.empty((start + count, 3), np.float32)
        grown[:start] = self._positions
        grown[start:] = array
        self._positions = grown
        self._point_attributes._resize(start + count)
        self._dirty = True
        return np.arange(start, start + count, dtype=np.int32)

    def add_face(self, points):
        """Append one face from the given point numbers; returns its absolute face number."""
        self._require_writable("add a face")
        corners = _as_int_array(points, "a face's point numbers").reshape(-1)
        return int(self.add_faces(np.array([0, len(corners)], np.int32), corners)[0])

    def add_faces(self, face_offsets, corner_verts):
        """Append faces; `face_offsets` starts at 0 and ends at `len(corner_verts)`.

        Returns the absolute face numbers of the new faces.
        """
        self._require_writable("add faces")
        offsets = _as_int_array(face_offsets, "face_offsets").reshape(-1)
        corners = _as_int_array(corner_verts, "corner_verts").reshape(-1)
        if len(offsets) < 2 or offsets[0] != 0 or offsets[-1] != len(corners):
            raise ValueError("face_offsets must start at 0 and end at the number of corners")
        if np.any(np.diff(offsets) < 0):
            raise ValueError("face_offsets must not decrease")
        if np.any(np.diff(offsets) < 3):
            bad = int(np.flatnonzero(np.diff(offsets) < 3)[0])
            raise ValueError(f"face {bad} has fewer than 3 corners")
        if len(corners) and (corners.min() < 0 or corners.max() >= self.num_points):
            raise ValueError(
                f"corner point numbers must be in 0..{self.num_points - 1} "
                "(add the points first; their numbers are returned by add_points)"
            )
        start_face = self.num_faces
        new_faces = len(offsets) - 1
        self._corner_verts = np.concatenate([self._corner_verts, corners])
        self._face_offsets = np.concatenate(
            [self._face_offsets[:-1], offsets + (len(self._corner_verts) - len(corners))]
        ).astype(np.int32)
        self._face_attributes._resize(start_face + new_faces)
        self._dirty = True
        return np.arange(start_face, start_face + new_faces, dtype=np.int32)

    def add_edge(self, points):
        """Append one edge; returns its absolute edge number."""
        self._require_writable("add an edge")
        pair = _as_int_array(points, "an edge's point numbers").reshape(-1)
        return int(self.add_edges(pair.reshape(1, 2))[0])

    def add_edges(self, edge_verts):
        """Append edges from an `(E, 2)` array; returns their absolute edge numbers."""
        self._require_writable("add edges")
        array = _as_int_array(edge_verts, "edge_verts")
        if array.ndim == 1:
            array = array.reshape(-1, 2)
        if array.ndim != 2 or array.shape[1] != 2:
            raise ValueError(f"add_edges() needs an (E, 2) int array, got shape {array.shape}")
        if len(array) and (array.min() < 0 or array.max() >= self.num_points):
            raise ValueError(f"edge point numbers must be in 0..{self.num_points - 1}")
        if np.any(array[:, 0] == array[:, 1]):
            raise ValueError("an edge cannot connect a point to itself")
        start = self.num_edges
        self._edge_verts = np.concatenate([self._edge_verts, array])
        self._edge_attributes._resize(start + len(array))
        self._dirty = True
        return np.arange(start, start + len(array), dtype=np.int32)

    def remove_points(self, indices):
        """Remove points (and every face/edge that uses them); returns how many went."""
        self._require_writable("remove points")
        drop = np.zeros(self.num_points, dtype=bool)
        drop[_as_int_array(indices, "point indices")] = True
        if not drop.any():
            return 0
        keep = ~drop
        self._positions = np.ascontiguousarray(self._positions[keep])
        self._point_attributes._take(keep)
        # Faces with a removed corner go away entirely.
        face_keep = np.ones(self.num_faces, dtype=bool)
        if self.num_corners:
            corner_face = np.repeat(np.arange(self.num_faces), np.diff(self._face_offsets))
            face_keep = ~np.bincount(
                corner_face[drop[self._corner_verts]], minlength=self.num_faces
            ).astype(bool)
        if not face_keep.all():
            self._remove_faces_mask(face_keep)
        edge_keep = keep[self._edge_verts[:, 0]] & keep[self._edge_verts[:, 1]] if self.num_edges else np.ones(0, bool)
        if len(edge_keep) and not edge_keep.all():
            self._remove_edges_mask(edge_keep)
        # Re-number the remaining corners and edges (the point array shrank).
        remap = np.cumsum(keep, dtype=np.int32) - 1
        if self.num_corners:
            self._corner_verts = remap[self._corner_verts]
        if self.num_edges:
            self._edge_verts = remap[self._edge_verts]
        self._dirty = True
        return int(drop.sum())

    def remove_faces(self, indices):
        """Remove faces by their numbers; returns how many went."""
        self._require_writable("remove faces")
        drop = np.zeros(self.num_faces, dtype=bool)
        drop[_as_int_array(indices, "face indices")] = True
        if not drop.any():
            return 0
        self._remove_faces_mask(~drop)
        self._dirty = True
        return int(drop.sum())

    def remove_edges(self, indices):
        """Remove edges by their numbers; returns how many went."""
        self._require_writable("remove edges")
        drop = np.zeros(self.num_edges, dtype=bool)
        drop[_as_int_array(indices, "edge indices")] = True
        if not drop.any():
            return 0
        self._remove_edges_mask(~drop)
        self._dirty = True
        return int(drop.sum())

    def _remove_faces_mask(self, keep):
        start = self._face_offsets[:-1]
        lengths = np.diff(self._face_offsets)
        corner_keep = np.zeros(self.num_corners, dtype=bool)
        for face in np.flatnonzero(keep):
            corner_keep[start[face] : start[face] + lengths[face]] = True
        self._corner_verts = np.ascontiguousarray(self._corner_verts[corner_keep])
        kept_lengths = lengths[keep]
        self._face_offsets = np.concatenate(
            [[0], np.cumsum(kept_lengths, dtype=np.int32)]
        ).astype(np.int32)
        self._face_attributes._take(np.asarray(keep, dtype=bool))

    def _remove_edges_mask(self, keep):
        self._edge_verts = np.ascontiguousarray(self._edge_verts[keep])
        self._edge_attributes._take(np.asarray(keep, dtype=bool))

    # -- output -------------------------------------------------------

    def _wire(self):
        """The packet the node rebuilds the mesh from (stream 0 only)."""
        payload = {
            "positions": np.ascontiguousarray(self._positions).tobytes(),
            "point_attributes": self._point_attributes.to_wire(),
            "topology": None,
            "face_attributes": self._face_attributes.to_wire(),
            "edge_attributes": self._edge_attributes.to_wire(),
            "corner_attributes": self._corner_attributes.to_wire(),
        }
        if self._dirty:
            payload["topology"] = {
                "num_points": self.num_points,
                "face_offsets": self._face_offsets.astype(np.int32).tobytes(),
                "corner_verts": self._corner_verts.astype(np.int32).tobytes(),
                "edge_verts": self._edge_verts.astype(np.int32).reshape(-1).tobytes(),
            }
        return payload

    def __repr__(self):
        return (
            f"MeshView(num_points={self.num_points}, num_faces={self.num_faces}, "
            f"num_edges={self.num_edges}, writable={self._writable})"
        )


class Geo:
    """One geometry stream (`geo_0` … `geo_3`)."""

    __slots__ = ("_mesh", "_writable", "_has_geometry")

    def __init__(self, mesh, writable, has_geometry):
        self._mesh = mesh
        self._writable = writable
        self._has_geometry = has_geometry

    @property
    def is_empty(self):
        return not self._has_geometry

    @property
    def is_writable(self):
        return self._writable

    @property
    def components(self):
        return ("mesh",) if self._mesh is not None else ()

    @property
    def mesh(self):
        return self._mesh

    def __repr__(self):
        return f"Geo(components={self.components}, writable={self._writable})"


def _make_attributes(attributes_bytes, count, writable, domain):
    values = {}
    types = {}
    for name, (code, data) in attributes_bytes.items():
        dtype = _TYPE_DTYPES.get(code)
        components = _TYPE_COMPONENTS.get(code)
        if dtype is None or components is None:
            continue
        array = np.frombuffer(bytearray(data), dtype=dtype, count=count * components)
        if components > 1:
            array = array.reshape(count, components)
        if not writable:
            array.flags.writeable = False
        values[name] = array
        types[name] = code
    return AttributeDict(values, types, count, writable, domain)


def _make_geo(stream):
    writable = bool(stream["writable"])
    has_geometry = bool(stream["has_geometry"])
    has_mesh = bool(stream["has_mesh"])
    if not has_mesh:
        return Geo(None, writable, has_geometry)
    num_points = int(stream["num_points"])
    positions = np.frombuffer(
        bytearray(stream["positions"]), dtype=np.float32, count=num_points * 3
    ).reshape(num_points, 3)
    if not writable:
        positions.flags.writeable = False
    point_attributes = _make_attributes(stream["point_attributes"], num_points, writable, "point")
    face_offsets = np.frombuffer(bytearray(stream["face_offsets"]), dtype=np.int32)
    corner_verts = np.frombuffer(bytearray(stream["corner_verts"]), dtype=np.int32)
    edge_verts = np.frombuffer(bytearray(stream["edge_verts"]), dtype=np.int32).reshape(-1, 2)
    for array in (face_offsets, corner_verts, edge_verts):
        if not writable:
            array.flags.writeable = False
    mesh = MeshView(
        positions,
        point_attributes,
        writable,
        face_offsets.astype(np.int32),
        corner_verts.astype(np.int32),
        edge_verts.astype(np.int32),
        _make_attributes(stream["face_attributes"], len(face_offsets) - 1, writable, "face"),
        _make_attributes(stream["edge_attributes"], len(edge_verts), writable, "edge"),
        _make_attributes(stream["corner_attributes"], len(corner_verts), writable, "corner"),
    )
    return Geo(mesh, writable, has_geometry)


def _make_channels(channels_wire):
    values = {}
    types = {}
    for name, (code, raw) in channels_wire.items():
        if code == _CHANNEL_FLOAT:
            values[name] = float(raw[0])
        elif code == _CHANNEL_INT:
            values[name] = int(raw[0])
        elif code == _CHANNEL_VECTOR:
            array = np.array(raw, dtype=np.float32)
            array.flags.writeable = False
            values[name] = Vector(array)
        elif code == _CHANNEL_STRING:
            values[name] = str(raw)
        else:
            continue
        types[name] = code
    return Channels(values, types)


def run(source, streams, channels_wire):
    """Entry point used by the node; not part of the user-facing API.

    Returns ``(ok, error_text, payload)`` for stream 0. The payload is always built, so a
    script that failed half way still hands back what it had (the node discards it and
    reports the error).
    """
    geos = [_make_geo(stream) for stream in streams]
    channels = _make_channels(channels_wire)
    namespace = {
        "__name__": "pdt_python_sop",
        "__builtins__": _SCRIPT_BUILTINS,
        "channels": channels,
        "pdt": _PDT,
    }
    for index, geo in enumerate(geos):
        namespace[f"geo_{index}"] = geo

    try:
        code = compile(source, "<PDT Python SOP>", "exec")
        exec(code, namespace, namespace)
    except Exception:
        return (False, traceback.format_exc(), {})

    output = geos[0] if geos else None
    if output is None or output.mesh is None:
        return (True, "", {"positions": b"", "point_attributes": {}, "topology": None})
    return (True, "", output.mesh._wire())

