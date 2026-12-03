"""Shape Studio's solids: exact, printable, no outside libraries (numpy only).

A body is a list of convex pieces; a piece is the planes that bound it
(n . x <= d, n a unit vector, millimetres). Every operation keeps that form
exactly, so whatever the hands make is a closed solid a slicer takes:

    box / cylinder / sphere / cone     new bodies standing on the plate (z = 0)
    pull(face, mm)                     a face moves along its normal (push/pull)
    cut(plane)                         a body splits in two along a plane
    extrude(sketch, mm)                a drawn outline grows out (+) or digs in (-)
    subtract / join                    convex differences keep pieces apart

render() draws the bodies with a depth buffer and returns, per pixel, which
body and face is there (picking), so a finger chooses exactly what it is on.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

EPS = 1e-6           # mm: on a plane
VOL_MIN = 1e-2       # mm^3: smaller pieces are slivers and go
BIG = 1e5            # the box every piece is cut out of


# ── one convex piece ─────────────────────────────────────────────────────────

def _unit(v):
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def _clip(poly: np.ndarray, n: np.ndarray, d: float):
    """The part of a convex polygon with n.x <= d, and the points where it
    crosses the plane."""
    s = poly @ n - d
    if np.all(s <= EPS):
        return poly, [p for p, si in zip(poly, s) if abs(si) <= EPS]
    if np.all(s >= -EPS):
        return None, [p for p, si in zip(poly, s) if abs(si) <= EPS]
    out, cross = [], []
    k = len(poly)
    for i in range(k):
        a, b, sa, sb = poly[i], poly[(i + 1) % k], s[i], s[(i + 1) % k]
        if sa <= EPS:
            out.append(a)
            if abs(sa) <= EPS:
                cross.append(a)
        if (sa < -EPS and sb > EPS) or (sa > EPS and sb < -EPS):
            p = a + (b - a) * (sa / (sa - sb))
            out.append(p)
            cross.append(p)
    return (np.array(out) if len(out) >= 3 else None), cross


def _basis(n: np.ndarray):
    if abs(n[0]) < 0.9:
        u = np.array([0.0, n[2], -n[1]])                # n x (1, 0, 0)
    else:
        u = np.array([-n[2], 0.0, n[0]])                # n x (0, 1, 0)
    u /= math.sqrt(u @ u)
    return u, np.array([n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0]])


def _ring(points, n: np.ndarray):
    """Points on a plane, in order round their middle (counter-clockwise
    seen from the side n points to); near-duplicates dropped."""
    if len(points) < 3:
        return None
    seen, keep = set(), []
    for q in points:
        k = (round(q[0] * 1e5), round(q[1] * 1e5), round(q[2] * 1e5))
        if k not in seen:
            seen.add(k)
            keep.append(q)
    if len(keep) < 3:
        return None
    P = np.array(keep)
    c = P.mean(axis=0)
    u, v = _basis(n)
    ang = np.arctan2((P - c) @ v, (P - c) @ u)
    return P[np.argsort(ang)]


def _cut_faces(faces, n: np.ndarray, d: float, pid: int):
    """A convex solid's faces cut by n.x <= d: what is left, with the new
    face (labelled `pid`) where it was cut. [] if nothing is left."""
    nxt, cap = [], []
    for fid, poly in faces:
        kept, cross = _clip(poly, n, d)
        cap += cross
        if kept is not None:
            nxt.append((fid, kept))
    ring = _ring(cap, n)
    if ring is not None:
        nxt.append((pid, ring))
    return nxt


def faces_of(planes: np.ndarray):
    """The faces of the piece bounded by `planes`: [(plane index, polygon)],
    polygons counter-clockwise seen from outside. [] if it is empty."""
    B = BIG
    cube = np.array([[-B, -B, -B], [B, -B, -B], [B, B, -B], [-B, B, -B],
                     [-B, -B, B], [B, -B, B], [B, B, B], [-B, B, B]])
    faces = [(-1, cube[[0, 3, 2, 1]]), (-1, cube[[4, 5, 6, 7]]), (-1, cube[[0, 1, 5, 4]]),
             (-1, cube[[2, 3, 7, 6]]), (-1, cube[[1, 2, 6, 5]]), (-1, cube[[3, 0, 4, 7]])]
    for i, pl in enumerate(planes):
        faces = _cut_faces(faces, pl[:3], pl[3], i)
        if not faces:
            return []
    if any(pid < 0 for pid, _ in faces):
        return []                                         # not closed: no solid
    return [(pid, poly) for pid, poly in faces if _area(poly) > 1e-6]


def _area(poly: np.ndarray) -> float:
    a = np.zeros(3)
    for i in range(1, len(poly) - 1):
        a += np.cross(poly[i] - poly[0], poly[i + 1] - poly[0])
    return float(np.linalg.norm(a)) / 2


def _volume(faces) -> float:
    v = 0.0
    for _pid, poly in faces:
        for i in range(1, len(poly) - 1):
            v += float(np.dot(poly[0], np.cross(poly[i], poly[i + 1])))
    return v / 6


@dataclass
class Piece:
    planes: np.ndarray                                   # (k, 4)
    _faces: Optional[list] = field(default=None, repr=False)

    @property
    def faces(self):
        if self._faces is None:
            self._faces = faces_of(self.planes)
        return self._faces

    @property
    def verts(self) -> np.ndarray:
        f = self.faces
        if getattr(self, "_v_of", None) is not f:
            self._v, self._v_of = (np.concatenate([p for _i, p in f]) if f else np.zeros((0, 3))), f
        return self._v

    def volume(self) -> float:
        return _volume(self.faces) if self.faces else 0.0

    def ok(self) -> bool:
        return bool(self.faces) and self.volume() > VOL_MIN

    def inside(self, x: np.ndarray, tol: float = 1e-4) -> bool:
        return bool(np.all(self.planes[:, :3] @ x - self.planes[:, 3] <= tol))

    def copy(self) -> "Piece":
        # the faces go along (never changed in place; a change of planes drops them)
        return Piece(self.planes.copy(), self._faces)

    def pruned(self) -> "Piece":
        """Only the planes that make a face (the rest are inside the others)."""
        used = sorted({pid for pid, _poly in self.faces})
        if len(used) == len(self.planes):
            return self
        remap = {old: new for new, old in enumerate(used)}
        return Piece(self.planes[used].copy(), [(remap[pid], poly) for pid, poly in self.faces])


def _piece(planes) -> Optional[Piece]:
    p = Piece(np.asarray(planes, float).reshape(-1, 4))
    return p.pruned() if p.ok() else None


def _boxes_apart(a: Piece, b: Piece) -> bool:
    va, vb = a.verts, b.verts
    if len(va) == 0 or len(vb) == 0:
        return True
    return bool(np.any(va.max(0) < vb.min(0) - 1e-6) or np.any(vb.max(0) < va.min(0) - 1e-6))


def difference(a: Piece, b: Piece) -> list[Piece]:
    """a without b, as convex pieces that do not overlap: for each plane of
    b, the part of what is left that lies outside it."""
    if _boxes_apart(a, b):
        return [a]
    out = []
    rest_f, rest_p = a.faces, list(a.planes)
    for pl in b.planes:
        va = np.concatenate([poly for _i, poly in rest_f])
        s = va @ pl[:3] - pl[3]
        if np.all(s <= 1e-6):
            continue                                      # what is left lies inside this plane of b
        if np.all(s >= -1e-6):
            out.append(Piece(np.array(rest_p), rest_f).pruned())
            return out                                    # ... wholly outside b
        k = len(rest_p)
        outside = _cut_faces(rest_f, -pl[:3], -pl[3], k)
        if outside and not any(fid < 0 for fid, _ in outside):
            p = Piece(np.array(rest_p + [np.r_[-pl[:3], -pl[3]]]), outside)
            if p.volume() > VOL_MIN:
                out.append(p.pruned())
        rest_f = _cut_faces(rest_f, pl[:3], pl[3], k)
        rest_p.append(np.asarray(pl, float))
        if not rest_f:
            break
    return out


def subtract_all(pieces: list[Piece], cutters: list[Piece]) -> list[Piece]:
    for c in cutters:
        nxt = []
        for p in pieces:
            nxt += difference(p, c)
        pieces = nxt
    return pieces


# ── bodies ───────────────────────────────────────────────────────────────────

@dataclass
class Body:
    pieces: list
    name: str = ""

    def copy(self) -> "Body":
        return Body([p.copy() for p in self.pieces], self.name)

    def verts(self) -> np.ndarray:
        vs = [p.verts for p in self.pieces if len(p.verts)]
        return np.concatenate(vs) if vs else np.zeros((0, 3))

    def bounds(self):
        v = self.verts()
        if len(v) == 0:
            return np.zeros(3), np.zeros(3)
        return v.min(0), v.max(0)

    def size(self) -> np.ndarray:
        lo, hi = self.bounds()
        return hi - lo

    def volume(self) -> float:
        return sum(p.volume() for p in self.pieces)

    def empty(self) -> bool:
        return not self.pieces

    def to_dict(self) -> dict:
        return {"name": self.name, "pieces": [np.round(p.planes, 6).tolist() for p in self.pieces]}

    @staticmethod
    def from_dict(d: dict) -> "Body":
        ps = [_piece(pl) for pl in d.get("pieces", [])]
        return Body([p for p in ps if p is not None], str(d.get("name", "")))


def _from_planes(planes, name) -> Body:
    p = _piece(planes)
    return Body([p] if p else [], name)


def box(w: float, d: float, h: float, at=(0.0, 0.0)) -> Body:
    x, y = at
    return _from_planes([[1, 0, 0, x + w / 2], [-1, 0, 0, -(x - w / 2)], [0, 1, 0, y + d / 2],
                         [0, -1, 0, -(y - d / 2)], [0, 0, 1, h], [0, 0, -1, 0]], "box")


def cylinder(diameter: float, h: float, at=(0.0, 0.0), sides: int = 48) -> Body:
    x, y = at
    r = diameter / 2
    pl = [[0, 0, 1, h], [0, 0, -1, 0]]
    for i in range(sides):
        a = 2 * math.pi * (i + 0.5) / sides
        n = np.array([math.cos(a), math.sin(a), 0.0])
        pl.append([*n, r * math.cos(math.pi / sides) + n[0] * x + n[1] * y])
    return _from_planes(pl, "cylinder")


def cone(diameter: float, h: float, at=(0.0, 0.0), sides: int = 48) -> Body:
    x, y = at
    r = diameter / 2
    pl = [[0, 0, -1, 0]]
    for i in range(sides):
        a = 2 * math.pi * (i + 0.5) / sides
        n = _unit([h * math.cos(a), h * math.sin(a), r])
        foot = np.array([x + r * math.cos(a), y + r * math.sin(a), 0.0])
        pl.append([*n, float(n @ foot)])
    return _from_planes(pl, "cone")


def sphere(diameter: float, at=(0.0, 0.0), count: int = 160) -> Body:
    """A ball standing on the plate: `count` faces spread evenly."""
    x, y = at
    r = diameter / 2
    c = np.array([x, y, r])
    i = np.arange(count) + 0.5
    z = 1 - 2 * i / count
    a = math.pi * (1 + 5 ** 0.5) * i
    N = np.c_[np.sqrt(1 - z * z) * np.cos(a), np.sqrt(1 - z * z) * np.sin(a), z]
    pl = np.c_[N, N @ c + r]
    pl = np.vstack([pl, [0, 0, -1, 0]])                    # flat where it stands
    return _from_planes(pl, "sphere")


SHAPES = {"box": box, "cylinder": cylinder, "sphere": sphere, "cone": cone}


def make(shape: str, size: float = 30.0, at=(0.0, 0.0), width=None, depth=None, height=None,
         diameter=None) -> Body:
    """A new shape `size` mm big (or the sizes given) standing at `at`."""
    shape = shape if shape in SHAPES else "box"
    if shape == "box":
        return box(width or size, depth or width or size, height or size, at)
    if shape == "sphere":
        return sphere(diameter or width or size, at)
    fn = SHAPES[shape]
    return fn(diameter or width or size, height or size, at)


# ── moving and changing bodies ───────────────────────────────────────────────

def moved(body: Body, t) -> Body:
    t = np.asarray(t, float)
    out = body.copy()
    for p in out.pieces:
        p.planes[:, 3] += p.planes[:, :3] @ t
        if p._faces is not None:
            p._faces = [(pid, poly + t) for pid, poly in p._faces]
    return out


def turned(body: Body, axis: str, degrees: float) -> Body:
    """Turned about its own middle round x, y or z."""
    lo, hi = body.bounds()
    c = (lo + hi) / 2
    a = math.radians(degrees)
    ca, sa = math.cos(a), math.sin(a)
    R = {"x": [[1, 0, 0], [0, ca, -sa], [0, sa, ca]], "y": [[ca, 0, sa], [0, 1, 0], [-sa, 0, ca]],
         "z": [[ca, -sa, 0], [sa, ca, 0], [0, 0, 1]]}[axis if axis in "xyz" else "z"]
    R = np.array(R)
    out = Body([], body.name)
    for p in body.pieces:
        N = p.planes[:, :3] @ R.T
        d = p.planes[:, 3] - p.planes[:, :3] @ c + N @ c
        q = _piece(np.c_[N, d])
        if q is not None:
            out.pieces.append(q)
    return on_plate(out)


def scaled(body: Body, factors) -> Body:
    """Stretched by `factors` (x, y, z) about its middle; standing on the plate."""
    f = np.asarray(factors, float)
    lo, hi = body.bounds()
    c = (lo + hi) / 2
    out = Body([], body.name)
    for p in body.pieces:
        N = p.planes[:, :3] / f
        d = p.planes[:, 3] - p.planes[:, :3] @ c + N @ c
        k = np.linalg.norm(N, axis=1)
        q = _piece(np.c_[N / k[:, None], d / k])
        if q is not None:
            out.pieces.append(q)
    return on_plate(out)


def sized(body: Body, width=None, depth=None, height=None) -> Body:
    """Stretched to these outside sizes (mm); the others keep theirs."""
    s = body.size()
    f = [1.0, 1.0, 1.0]
    for i, want in enumerate((width, depth, height)):
        if want and s[i] > 1e-6:
            f[i] = float(want) / s[i]
    return scaled(body, f)


def on_plate(body: Body) -> Body:
    lo, _hi = body.bounds()
    return moved(body, (0, 0, -lo[2])) if abs(lo[2]) > 1e-9 and not body.empty() else body


def face_key(n, d):
    return (round(float(n[0]), 4), round(float(n[1]), 4), round(float(n[2]), 4), round(float(d), 3))


def _touching(a: np.ndarray, b: np.ndarray, n: np.ndarray) -> bool:
    """Two polygons on one plane share at least a point (edge or corner)."""
    u, v = _basis(n)
    A2, B2 = np.c_[a @ u, a @ v], np.c_[b @ u, b @ v]
    for P, Q in ((A2, B2), (B2, A2)):
        for q in Q:
            if _in_convex2(P, q, 1e-4):
                return True
    return False


def _in_convex2(P: np.ndarray, q: np.ndarray, tol: float) -> bool:
    k = len(P)
    sgn = 0
    for i in range(k):
        a, b = P[i], P[(i + 1) % k]
        c = (b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0])
        if abs(c) <= tol * max(1.0, np.linalg.norm(b - a)):
            continue
        s = 1 if c > 0 else -1
        if sgn == 0:
            sgn = s
        elif s != sgn:
            return False
    return True


def face_group(body: Body, piece: int, plane: int) -> list[tuple[int, int]]:
    """The whole flat face a finger chose: every piece's face on the same
    plane that joins up with it (a face split by a hole is still one face)."""
    pl = body.pieces[piece].planes[plane]
    key = face_key(pl[:3], pl[3])
    polys = {}
    for i, p in enumerate(body.pieces):
        for pid, poly in p.faces:
            q = p.planes[pid]
            if face_key(q[:3], q[3]) == key:
                polys[(i, pid)] = poly
    start = (piece, plane)
    if start not in polys:
        return [start]
    group, todo = {start}, [start]
    while todo:
        cur = todo.pop()
        for k, poly in polys.items():
            if k not in group and _touching(polys[cur], poly, pl[:3]):
                group.add(k)
                todo.append(k)
    return sorted(group)


def pull(body: Body, piece: int, plane: int, mm: float, settle: bool = True) -> Body:
    """The face moves `mm` along its normal: out (+) or in (-). settle=False
    (a live preview) skips keeping grown pieces out of the others."""
    out = body.copy()
    moved_ = set()
    for i, pid in face_group(body, piece, plane):
        out.pieces[i].planes[pid, 3] += mm
        out.pieces[i]._faces = None
        moved_.add(i)
    changed = [p.pruned() for i, p in enumerate(out.pieces) if i in moved_ and p.ok()]
    still = [p for i, p in enumerate(out.pieces) if i not in moved_]
    if mm > 0 and settle:                        # grown pieces must not overlap the rest
        changed = subtract_all(changed, still)
    out.pieces = still + changed
    return out


def cut(body: Body, n, d: float, gap: float = 0.0):
    """Split along the plane n.x = d: (the side n points away from, the side
    it points to - moved `gap` mm apart). Either may be empty."""
    n = np.asarray(n, float)
    k = float(np.linalg.norm(n))
    n, d = n / k, d / k
    a, b = Body([], body.name), Body([], body.name)
    for p in body.pieces:
        pa = _piece(np.vstack([p.planes, [*n, d]]))
        pb = _piece(np.vstack([p.planes, [*(-n), -d]]))
        if pa is not None:
            a.pieces.append(pa)
        if pb is not None:
            b.pieces.append(pb)
    if gap and not b.empty():
        b = moved(b, n * gap)
    return a, b


def prism(poly: np.ndarray, n: np.ndarray, d0: float, d1: float) -> list[Piece]:
    """A convex outline on a plane (normal n) swept from n.x = d0 to d1."""
    lo, hi = min(d0, d1), max(d0, d1)
    poly = _ring(list(poly), n)
    if poly is None:
        return []
    pl = [[*n, hi], [*(-n), -lo]]
    k = len(poly)
    for i in range(k):
        a, b = poly[i], poly[(i + 1) % k]
        s = _unit(np.cross(b - a, n))
        if np.linalg.norm(s) < 0.5:
            continue
        pl.append([*s, float(s @ a)])
    p = _piece(pl)
    return [p] if p else []


def convex_parts(poly2: np.ndarray) -> list[np.ndarray]:
    """A drawn outline (2D, any shape) as convex parts: triangles from ear
    clipping, merged while they stay convex."""
    P = [tuple(p) for p in poly2]
    if len(P) < 3:
        return []
    area = sum(P[i][0] * P[(i + 1) % len(P)][1] - P[(i + 1) % len(P)][0] * P[i][1] for i in range(len(P)))
    if area < 0:
        P.reverse()
    if _convex2(np.array(P)):
        return [np.array(P)]
    tris, idx = [], list(range(len(P)))
    guard = 0
    while len(idx) > 3 and guard < 2000:
        guard += 1
        for k in range(len(idx)):
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]
            a, b, c = np.array(P[i0]), np.array(P[i1]), np.array(P[i2])
            if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) <= 1e-9:
                continue
            if any(_in_tri(np.array(P[j]), a, b, c) for j in idx if j not in (i0, i1, i2)):
                continue
            tris.append([i0, i1, i2])
            idx.pop(k)
            break
        else:
            break
    if len(idx) == 3:
        tris.append(idx[:])
    # merge neighbours while convex
    parts = [t for t in tris]
    merged = True
    while merged:
        merged = False
        for i in range(len(parts)):
            for j in range(i + 1, len(parts)):
                m = _merge(parts[i], parts[j])
                if m is not None and _convex2(np.array([P[k] for k in m])):
                    parts[i] = m
                    parts.pop(j)
                    merged = True
                    break
            if merged:
                break
    return [np.array([P[k] for k in part]) for part in parts]


def _in_tri(p, a, b, c) -> bool:
    def side(u, v, w):
        return (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0])
    return side(a, b, p) > 1e-9 and side(b, c, p) > 1e-9 and side(c, a, p) > 1e-9


def _merge(a: list, b: list):
    """Two ccw polygons sharing an edge (u->v in a, v->u in b), as one."""
    for i in range(len(a)):
        u, v = a[i], a[(i + 1) % len(a)]
        for j in range(len(b)):
            if b[j] == v and b[(j + 1) % len(b)] == u:
                ra = a[i + 1:] + a[:i + 1]                 # v ... u
                rb = b[j + 1:] + b[:j + 1]                 # u ... v
                return ra + rb[1:-1]
    return None


def _convex2(P: np.ndarray) -> bool:
    k = len(P)
    if k < 3:
        return False
    for i in range(k):
        a, b, c = P[i], P[(i + 1) % k], P[(i + 2) % k]
        if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) < -1e-9:
            return False
    return True


def extrude(body: Body, outline: np.ndarray, n, d: float, mm: float) -> Body:
    """An outline drawn on a face (points on the plane n.x = d) grows out of
    it (`mm` > 0, joined on) or is dug into the body (`mm` < 0)."""
    n = _unit(n)
    u, v = _basis(n)
    o = n * d
    parts = convex_parts(np.c_[(outline - o) @ u, (outline - o) @ v])
    solids = []
    for part in parts:
        P3 = o + part[:, :1] * u + part[:, 1:2] * v
        if mm > 0:
            solids += prism(P3, n, d - 1e-4, d + mm)
        else:
            solids += prism(P3, n, d + mm, d + 0.05)
    out = body.copy()
    if mm > 0:
        out.pieces += [p for p in subtract_all(solids, out.pieces) if p.ok()]
    elif mm < 0:
        out.pieces = subtract_all(out.pieces, solids)
    return out


def join(a: Body, b: Body) -> Body:
    """One body: b's pieces outside a are added to a."""
    out = a.copy()
    out.pieces += subtract_all([p.copy() for p in b.pieces], out.pieces)
    return out


def merged_for_print(bodies: list[Body]) -> list[Piece]:
    """Every body as pieces that do not overlap (a slicer joins touching ones)."""
    acc: list[Piece] = []
    for b in bodies:
        acc += subtract_all([p.copy() for p in b.pieces], acc)
    return acc


def stl_bytes(pieces: list[Piece], name: str = "shape studio") -> bytes:
    tris = []
    for p in pieces:
        for _pid, poly in p.faces:
            for i in range(1, len(poly) - 1):
                tris.append((poly[0], poly[i], poly[i + 1]))
    head = name.encode("ascii", "replace")[:80].ljust(80, b" ")
    out = [head, struct.pack("<I", len(tris))]
    for a, b, c in tris:
        n = _unit(np.cross(b - a, c - a))
        out.append(struct.pack("<12fH", *n, *a, *b, *c, 0))
    return b"".join(out)


def outside_faces(body: Body):
    """[(piece, plane, polygon)] for faces on the outside of the body (a face
    pressed against another piece of it is inside and left out)."""
    out = []
    for i, p in enumerate(body.pieces):
        for pid, poly in p.faces:
            n = p.planes[pid, :3]
            probe = poly.mean(axis=0) + n * 1e-3
            if any(j != i and q.inside(probe, 1e-6) for j, q in enumerate(body.pieces)):
                continue
            out.append((i, pid, poly))
    return out


def edges(body: Body, angle: float = 35.0):
    """The body's edges: [(a, b, n1, n2, sharp)] - a, b ends; n1, n2 the
    normals of the faces either side; sharp when they meet at more than
    `angle` degrees (else the edge only shows on the outline). Seams where
    pieces meet on one flat face are left out."""
    faces = [(i, pid, poly) for i, p in enumerate(body.pieces) for pid, poly in p.faces]
    if not faces:
        return []
    allp = np.concatenate([p.planes for p in body.pieces])
    starts = np.r_[0, np.cumsum([len(p.planes) for p in body.pieces])[:-1]]

    def covered(x, own):
        # inside another piece of the body: that side is not on the outside
        worst = np.maximum.reduceat(allp[:, :3] @ x - allp[:, 3], starts)
        worst[own] = 1.0
        return bool(np.any(worst <= 1e-7))
    # every corner once (corners closer than 1e-4 mm are one)
    index: dict = {}
    V: list = []

    def vid(x):
        k = tuple(np.round(x / 1e-4).astype(np.int64))
        for dk in ((0, 0, 0),):
            i = index.get(k)
            if i is not None:
                return i
        index[k] = len(V)
        V.append(np.asarray(x, float))
        return index[k]
    rings = []
    for i, pid, poly in faces:
        rings.append((body.pieces[i].planes[pid, :3], [vid(x) for x in poly], i, poly.mean(axis=0)))
    VA = np.array(V)
    segs: dict = {}
    cos_lim = math.cos(math.radians(angle))
    for n, ids, own, mid_f in rings:
        for k in range(len(ids)):
            ia, ib = ids[k], ids[(k + 1) % len(ids)]
            if ia == ib:
                continue
            a, b = VA[ia], VA[ib]
            ab = b - a
            L2 = float(ab @ ab)
            t = (VA - a) @ ab / L2
            off = np.linalg.norm((VA - a) - np.outer(t, ab), axis=1)
            on = np.where((t > 1e-6) & (t < 1 - 1e-6) & (off < 2e-4))[0]
            chain = [ia] + [int(j) for j in on[np.argsort(t[on])]] + [ib]
            # which way the face lies from this edge (in its plane)
            side = (mid_f - a) - ab * (float((mid_f - a) @ ab) / L2)
            side = side / max(1e-12, float(np.linalg.norm(side)))
            for u, v in zip(chain[:-1], chain[1:]):
                if u == v:
                    continue
                m = (VA[u] + VA[v]) / 2
                if covered(m + side * 2e-2 + n * 1e-3, own):
                    continue                           # this stretch of the face is inside the body
                segs.setdefault((min(u, v), max(u, v)), []).append(n)
    out = []
    for (u, v), ns in segs.items():
        uniq = []
        for n in ns:
            if all(float(n @ m) < 1 - 1e-6 for m in uniq):
                uniq.append(n)
        if len(uniq) == 1:
            continue                                   # a seam inside one flat face
        n1, n2 = uniq[0], uniq[1]
        out.append((VA[u], VA[v], n1, n2, float(n1 @ n2) < cos_lim))
    return out


# ── drawing ──────────────────────────────────────────────────────────────────

@dataclass
class View:
    yaw: float = -0.6                 # radians round z
    pitch: float = 0.55               # radians looking down
    zoom: float = 1.0
    centre: tuple = (0.0, 0.0, 15.0)
    span: float = 80.0                # mm across the picture at zoom 1

    def matrix(self):
        cy, sy, cp, sp = math.cos(self.yaw), math.sin(self.yaw), math.cos(self.pitch), math.sin(self.pitch)
        right = np.array([cy, sy, 0.0])
        fwd = np.array([-sy * cp, cy * cp, -sp])        # the way the eye looks
        up = np.array([-sy * sp, cy * sp, cp])          # right x fwd
        return right, up, fwd

    def project(self, P: np.ndarray, w: int, h: int):
        """World points -> (screen x, y, depth) - depth grows away from the eye."""
        right, up, fwd = self.matrix()
        s = min(w, h) / (self.span / self.zoom)
        Q = np.asarray(P, float) - np.asarray(self.centre)
        return np.c_[w / 2 + Q @ right * s, h / 2 - Q @ up * s, Q @ fwd]

    def px_per_mm(self, w: int, h: int) -> float:
        return min(w, h) / (self.span / self.zoom)

    def ray(self, x: float, y: float, w: int, h: int):
        """The eye's ray through screen (x, y): a point on it and its direction."""
        right, up, fwd = self.matrix()
        s = self.px_per_mm(w, h)
        p = np.asarray(self.centre) + right * (x - w / 2) / s - up * (y - h / 2) / s - fwd * 1e4
        return p, fwd


def _lit(base: np.ndarray, n: np.ndarray, fwd: np.ndarray) -> np.ndarray:
    L = _unit([-0.35, -0.5, 0.8])
    diff = max(0.0, float(n @ L))
    facing = max(0.0, float(-n @ fwd))
    rim = (1 - facing) ** 2
    c = base * (0.30 + 0.55 * diff + 0.25 * facing) + np.array([90, 200, 255]) * 0.45 * rim
    return np.clip(c, 0, 255)


def _prepared(b: Body):
    """A body's faces as flat arrays (made once per body: bodies never change,
    every operation makes a new one): corners, where each face's corners
    start, its normal and plane, and which (piece, plane) it is."""
    got = getattr(b, "_prep", None)
    if got is not None:
        return got
    V, start, N, D, keys = [], [0], [], [], []
    for pi, p in enumerate(b.pieces):
        for pid, poly in p.faces:
            V.append(poly)
            start.append(start[-1] + len(poly))
            N.append(p.planes[pid, :3])
            D.append(p.planes[pid, 3])
            keys.append((pi, pid))
    prep = (np.concatenate(V) if V else np.zeros((0, 3)), np.array(start), np.array(N).reshape(-1, 3),
            np.array(D, float), keys)
    b._prep = prep
    return prep


_LIGHT = np.array([-0.35, -0.5, 0.8]) / np.linalg.norm([-0.35, -0.5, 0.8])
_RIM = np.array([90.0, 200.0, 255.0])


def render(bodies: list[Body], view: View, w: int, h: int, colours=None, tint=None):
    """The bodies as an RGBA picture (w x h, uint8), its depth and, per pixel,
    which face is there: id = index into `ids` ((body, piece, plane)) or -1.
    colours: body index -> RGB; tint: (body, piece, plane) -> RGB."""
    try:
        import cv2
    except ImportError:              # pragma: no cover - the Holo Desk has OpenCV
        cv2 = None
    img = np.zeros((h, w, 4), np.uint8)
    depth = np.full((h, w), np.inf, np.float32)
    idbuf = np.full((h, w), -1, np.int32)
    ids: list = []
    right, up, fwd = view.matrix()
    sc = view.px_per_mm(w, h)
    cen = np.asarray(view.centre, float)
    for bi, b in enumerate(bodies):
        V, start, N, D, keys = _prepared(b)
        if not len(N):
            continue
        S_all = view.project(V, w, h)
        nf = N @ fwd
        show = np.nonzero(nf <= 0.02)[0]                      # faces towards the eye
        base = np.asarray((colours or {}).get(bi, (40, 170, 230)), float)
        diff = np.clip(N @ _LIGHT, 0, None)
        facing = np.clip(-nf, 0, None)
        cols = (base[None, :] * (0.30 + 0.55 * diff + 0.25 * facing)[:, None]
                + _RIM[None, :] * (0.45 * (1 - facing) ** 2)[:, None])
        cols = np.clip(cols, 0, 255).astype(np.uint8)
        # each face's depth on screen is a plane: z = ax + by + c
        den = np.where(np.abs(nf) < 1e-6, -1e-6, nf)
        ca = -(N @ right) / (sc * den)
        cb = (N @ up) / (sc * den)
        cc = (D - N @ cen) / den - ca * (w / 2) - cb * (h / 2)
        for f in show:
            key = (bi, *keys[f])
            col = cols[f]
            if tint:
                t_ = tint.get(key)
                if t_ is not None:
                    col = np.clip(_lit(np.asarray(t_, float), N[f], fwd), 0, 255).astype(np.uint8)
            ids.append(key)
            S_ = S_all[start[f]:start[f + 1]]
            if cv2 is not None:
                _face(S_, col, len(ids) - 1, img, depth, idbuf, cv2, (ca[f], cb[f], cc[f]))
            else:
                for i in range(1, len(S_) - 1):
                    _tri(S_[0], S_[i], S_[i + 1], col, len(ids) - 1, img, depth, idbuf)
    return img, depth, idbuf, ids


def _face(S_, col, fid, img, depth, idbuf, cv2, plane=None):
    """One flat convex face: OpenCV fills its outline, its depth is a plane."""
    h, w = depth.shape
    x0 = max(0, int(S_[:, 0].min()))
    x1 = min(w - 1, int(S_[:, 0].max()) + 1)
    y0 = max(0, int(S_[:, 1].min()))
    y1 = min(h - 1, int(S_[:, 1].max()) + 1)
    if x1 < x0 or y1 < y0:
        return
    pts = ((S_[:, :2] - 0.5 - (x0, y0)) * 16).round().astype(np.int32)
    mask = np.zeros((y1 - y0 + 1, x1 - x0 + 1), np.uint8)
    cv2.fillConvexPoly(mask, pts, 1, lineType=cv2.LINE_8, shift=4)
    m = mask.view(bool)
    if plane is None:
        A = np.c_[S_[:, 0], S_[:, 1], np.ones(len(S_))]
        (a, b, c), *_ = np.linalg.lstsq(A, S_[:, 2], rcond=None)
    else:
        a, b, c = plane
    z = ((a * (np.arange(x0, x1 + 1) + 0.5))[None, :] + (b * (np.arange(y0, y1 + 1) + 0.5) + c)[:, None]).astype(np.float32)
    sub = depth[y0:y1 + 1, x0:x1 + 1]
    m &= z < sub
    sub[m] = z[m]
    idbuf[y0:y1 + 1, x0:x1 + 1][m] = fid
    img[y0:y1 + 1, x0:x1 + 1][m] = (int(col[0]), int(col[1]), int(col[2]), 235)


def _tri(a, b, c, col, fid, img, depth, idbuf):
    h, w = depth.shape
    x0 = max(0, int(math.floor(min(a[0], b[0], c[0]))))
    x1 = min(w - 1, int(math.ceil(max(a[0], b[0], c[0]))))
    y0 = max(0, int(math.floor(min(a[1], b[1], c[1]))))
    y1 = min(h - 1, int(math.ceil(max(a[1], b[1], c[1]))))
    if x1 < x0 or y1 < y0:
        return
    area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    if abs(area) < 1e-9:
        return
    xs = np.arange(x0, x1 + 1) + 0.5
    ys = np.arange(y0, y1 + 1) + 0.5
    X, Y = np.meshgrid(xs, ys)
    w0 = ((b[0] - X) * (c[1] - Y) - (b[1] - Y) * (c[0] - X)) / area
    w1 = ((c[0] - X) * (a[1] - Y) - (c[1] - Y) * (a[0] - X)) / area
    w2 = 1 - w0 - w1
    m = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
    if not m.any():
        return
    z = w0 * a[2] + w1 * b[2] + w2 * c[2]
    sub = depth[y0:y1 + 1, x0:x1 + 1]
    m &= z < sub
    if not m.any():
        return
    sub[m] = z[m]
    idbuf[y0:y1 + 1, x0:x1 + 1][m] = fid
    img[y0:y1 + 1, x0:x1 + 1][m] = (int(col[0]), int(col[1]), int(col[2]), 235)


def _edge_arrays(b: Body, es):
    """A body's edges as arrays (made once per body)."""
    got = getattr(b, "_edge_prep", None)
    if got is not None and got[0] is es:
        return got[1]
    if es:
        P = np.array([e[0] for e in es])
        Q = np.array([e[1] for e in es])
        N1 = np.array([e[2] for e in es])
        N2 = np.array([e[3] for e in es])
        sharp = np.array([e[4] for e in es], bool)
    else:
        P = Q = N1 = N2 = np.zeros((0, 3))
        sharp = np.zeros(0, bool)
    arr = (P, Q, N1, N2, sharp)
    b._edge_prep = (es, arr)
    return arr


def visible_edges(bodies: list[Body], view: View, w: int, h: int, depth: np.ndarray, edge_cache=None):
    """Screen lines for the edges: [(x0, y0, x1, y1, body, shown)] - shown
    False when the edge is behind the solid (drawn faint). All edges are
    worked out together (a view that turns needs this every frame)."""
    try:
        import cv2
        near = cv2.erode(np.where(np.isfinite(depth), depth, 1e9).astype(np.float32), np.ones((3, 3), np.uint8))
    except ImportError:              # pragma: no cover
        near = depth
    _r, _u, fwd = view.matrix()
    ppm = view.px_per_mm(w, h)
    tol = 3.0 / ppm + 0.05                       # a face beside the edge slopes this much a pixel
    out = []
    for bi, b in enumerate(bodies):
        es = edge_cache[bi] if edge_cache is not None else edges(b)
        P, Q, N1, N2, sharp = _edge_arrays(b, es)
        if not len(P):
            continue
        f1, f2 = N1 @ fwd, N2 @ fwd
        keep = sharp | ((f1 < 0) != (f2 < 0))              # sharp, or on the outline
        if not keep.any():
            continue
        P, Q, f1, f2 = P[keep], Q[keep], f1[keep], f2[keep]
        # a face beside the edge may come nearer the eye pixel by pixel (seen
        # at a slant): a neighbour that much nearer does not hide it
        def slope(f):
            return np.where(f < 0.02, np.sqrt(np.clip(1 - f * f, 0, None)) / np.maximum(0.08, np.abs(f)), 0.0)
        tol_e = tol + 1.6 * np.maximum(slope(f1), slope(f2)) / ppm
        SP, SQ = view.project(P, w, h), view.project(Q, w, h)
        steps = np.maximum(2, (np.hypot(*(SQ[:, :2] - SP[:, :2]).T) / 3).astype(int))
        eid = np.repeat(np.arange(len(P)), steps)
        first = np.r_[0, np.cumsum(steps)[:-1]]
        k = np.arange(len(eid)) - np.repeat(first, steps)
        t = k / np.repeat(steps - 1, steps)
        pts = SP[eid] + (SQ[eid] - SP[eid]) * t[:, None]
        xi = np.clip(pts[:, 0].astype(int), 0, w - 1)
        yi = np.clip(pts[:, 1].astype(int), 0, h - 1)
        vis = pts[:, 2] <= near[yi, xi] + tol_e[eid]
        # runs of visible / hidden along each edge
        cut = np.nonzero((np.diff(eid) != 0) | (np.diff(vis.astype(np.int8)) != 0))[0]
        starts = np.r_[0, cut + 1]
        ends = np.r_[cut, len(eid) - 1]
        for s0, e0 in zip(starts, ends):
            if eid[s0] != eid[e0]:
                continue
            e1 = min(e0 + 1, len(eid) - 1) if eid[min(e0 + 1, len(eid) - 1)] == eid[e0] else e0
            a_, b_ = pts[s0], pts[e1]
            out.append((a_[0], a_[1], b_[0], b_[1], bi, bool(vis[s0])))
    return out


def render_quick(bodies: list[Body], view: View, w: int, h: int, colours=None):
    """A light picture for a view in motion (a spin): faces painted far to
    near, no depth buffer, and the edges on the side towards the eye - a
    few milliseconds. When the view stops, render() draws it exactly again.
    Returns (RGBA picture, lines as visible_edges gives them)."""
    import cv2
    img = np.zeros((h, w, 4), np.uint8)
    right, up, fwd = view.matrix()
    order = []                                         # (depth, poly on screen, colour)
    lines = []
    for bi, b in enumerate(bodies):
        V, start, N, D, keys = _prepared(b)
        if not len(N):
            continue
        S_all = view.project(V, w, h)
        nf = N @ fwd
        base = np.asarray((colours or {}).get(bi, (40, 170, 230)), float)
        diff = np.clip(N @ _LIGHT, 0, None)
        facing = np.clip(-nf, 0, None)
        cols = np.clip(base[None, :] * (0.30 + 0.55 * diff + 0.25 * facing)[:, None]
                       + _RIM[None, :] * (0.45 * (1 - facing) ** 2)[:, None], 0, 255).astype(np.uint8)
        for f in np.nonzero(nf <= 0.02)[0]:
            S_ = S_all[start[f]:start[f + 1]]
            order.append((float(S_[:, 2].mean()), S_[:, :2], cols[f]))
        es = getattr(b, "_edge_prep", None)
        if es is not None:
            P, Q, N1, N2, sharp = es[1]
            if len(P):
                f1, f2 = N1 @ fwd, N2 @ fwd
                keep = (sharp | ((f1 < 0) != (f2 < 0))) & ((f1 < 0) | (f2 < 0))
                SP, SQ = view.project(P[keep], w, h), view.project(Q[keep], w, h)
                lines += [(a[0], a[1], c[0], c[1], bi, True) for a, c in zip(SP, SQ)]
    order.sort(key=lambda o: -o[0])                    # far first
    for _d, pts, col in order:
        cv2.fillConvexPoly(img, ((pts - 0.5) * 16).round().astype(np.int32),
                           (int(col[0]), int(col[1]), int(col[2]), 235), lineType=cv2.LINE_AA, shift=4)
    return img, lines
