"""Shape Studio's Holo Desk panel: 3D modelling with the hands.

Tools (the strip under the picture; voice can do the same, shape_studio.py):

    Pull    pinch a face and pull - it grows out or goes in (push/pull)
            a shape drawn on a face: pinch inside it and pull it out or push it in
    Move    pinch a body and slide it on the plate; fling it away to delete it
    Draw    draw a closed shape on a face with the pinch (a circle comes out round)
    Cut     draw a line across a body: it splits there, the two halves apart

Everywhere: a pinch on empty space turns the view, two pinching hands zoom,
a quick pinch chooses a face/body, ↶ takes back the last change. Cube,
cylinder, ball and cone stand a new shape on the plate. The title bar moves
the panel as always - throw it at the printer panel and what you made prints.

The solids: _shape_core.py (exact convex pieces, numpy only).
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import numpy as np

from core.qt.QtCore import QLineF, QPointF, QRectF, Qt
from core.qt.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF

try:
    from plugins import _holo_desk_core as D
    from plugins import _shape_core as S
except ImportError:             # loaded outside the package
    import _holo_desk_core as D  # type: ignore
    import _shape_core as S  # type: ignore

_say = D._say

TOOLS = (("pull", "Pull", "⇕"), ("move", "Move", "✥"), ("draw", "Draw", "✎"), ("cut", "Cut", "✂"))
ACTIONS = (("undo", "Undo", "↶"), ("box", "Cube", "▣"), ("cylinder", "Cylinder", "◎"),
           ("sphere", "Ball", "●"), ("cone", "Cone", "▲"))
HINTS = {
    "pull": "Pinch a face and pull it out or push it in",
    "move": "Pinch a shape to slide it - fling it away to delete it",
    "draw": "Draw a closed shape on a face",
    "cut": "Draw a line across a shape to cut it",
}
NEW_SIZE = 30.0           # mm: a new shape
SNAP_MM = 1.0             # pulls and moves go in whole millimetres
FLING = 1400.0            # panel px/s: a body let go this fast is thrown away
UNDO_MAX = 40
SPIN_MIN = 1.2            # rad/s: a turn of the view let go faster than this keeps turning
SPIN_SLOW = 1.1           # how fast a spinning view slows down (1/s)
BODY = np.array([40, 170, 230])
CHOSEN = np.array([70, 200, 255])
ACTIVE = np.array([60, 240, 150])


def _folder() -> Path:
    try:
        from core.paths import data_dir
        return Path(data_dir()) / "shape_studio"
    except Exception:
        return Path(__file__).resolve().parents[1] / "shape_studio_data"


def models_folder() -> Path:
    """Where made models are saved: the folder chosen for 3D files in the
    printer settings, else Documents, else home - in "Shape Studio"."""
    base = None
    try:
        from memory.config_manager import get_plugin_config
        chosen = str(get_plugin_config("printer").get("models_folder") or "").strip()
        if chosen and Path(chosen).expanduser().is_dir():
            base = Path(chosen).expanduser()
    except Exception:
        pass
    if base is None:
        try:
            # the system's own Documents folder, whatever its name in the
            # user's language and wherever it was moved (OneDrive...)
            from core.qt.QtCore import QStandardPaths
            got = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
            if got and Path(got).is_dir():
                base = Path(got)
        except Exception:
            base = None
    if base is None:
        docs = Path.home() / "Documents"
        base = docs if docs.is_dir() else Path.home()
    return base / "Shape Studio"


class StudioPanel(D.Panel):
    kind = "studio"
    title = "Shape Studio"
    size = (640.0, 600.0)
    refresh = -1

    def __init__(self, x, y, **options):
        super().__init__(x, y, **options)
        self.bodies: list[S.Body] = []
        self.chosen = -1                      # the body chosen (quick pinch, the last made)
        self.face = None                      # (body, piece, plane) chosen
        self.tool = "pull"
        self.view = S.View()
        self._fit = None                      # where the view settles (centre, span)
        self.sketch = None                    # {"body", "n", "d", "poly"} drawn on a face
        self.undo_stack: list = []
        self.redo_stack: list = []
        self.hands: dict = {}                 # hand -> what its pinch is doing
        self.preview = None                       # (index, Body) shown while a pinch changes it
        self.hover = None                     # (body, piece, plane) under the finger
        self.note, self.note_at = "", -1e9
        self._img = None
        self._img_key = None
        self._glow = None                     # (key, picture) of the lit face under the hand
        self._buf = None                      # (depth, ids, id list, scale, w, h) of the last picture
        self._edges: dict = {}
        self._ver = 0                         # changes whenever what is shown changes
        self.spin = None                      # [yaw, pitch] rad/s: the view turning on by itself
        self._spin_t = 0.0
        self.data = None
        self._load()

    # ── keeping the model ─────────────────────────────────────────────────
    def _file(self) -> Path:
        return _folder() / "current.json"

    def _load(self) -> None:
        try:
            d = json.loads(self._file().read_text(encoding="utf-8"))
            self.bodies = [b for b in (S.Body.from_dict(x) for x in d.get("bodies", [])) if not b.empty()]
            self.chosen = len(self.bodies) - 1
        except Exception:
            self.bodies = []
        self._refit(now=True)

    def _store(self) -> None:
        try:
            f = self._file()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"bodies": [b.to_dict() for b in self.bodies]}), encoding="utf-8")
        except Exception as e:
            print(f"[ShapeStudio] could not keep the model: {type(e).__name__}: {e}")

    def _commit(self, bodies: list, note: str = "") -> None:
        """A change made: the old model can be taken back."""
        self.undo_stack.append([b.copy() for b in self.bodies])
        del self.undo_stack[:-UNDO_MAX]
        self.redo_stack.clear()
        self.bodies = [b for b in bodies if not b.empty()]
        self.chosen = min(self.chosen, len(self.bodies) - 1)
        self.face = None
        self._ver += 1
        self._store()
        self._refit()
        if note:
            self.say_note(note)

    def undo(self) -> bool:
        if not self.undo_stack:
            self.say_note("Nothing to take back")
            return False
        self.redo_stack.append([b.copy() for b in self.bodies])
        self.bodies = self.undo_stack.pop()
        self._after_history()
        self.say_note("Taken back")
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append([b.copy() for b in self.bodies])
        self.bodies = self.redo_stack.pop()
        self._after_history()
        return True

    def _after_history(self):
        self.chosen = min(self.chosen, len(self.bodies) - 1)
        self.face = self.sketch = None
        self._ver += 1
        self._store()
        self._refit()

    def say_note(self, english: str, **values) -> None:
        self.note, self.note_at = _say(english, **values), time.monotonic()

    # ── what the voice (and the strip) can do ─────────────────────────────
    def add_shape(self, shape: str, **sizes) -> S.Body:
        """A new shape on the plate, beside what is there."""
        x = 0.0
        if self.bodies:
            hi = max(b.bounds()[1][0] for b in self.bodies)
            span = sizes.get("width") or sizes.get("diameter") or NEW_SIZE
            x = hi + 8 + float(span) / 2
        b = S.make(shape, NEW_SIZE, (x, 0.0), **{k: float(v) for k, v in sizes.items() if v})
        b.name = shape
        self._commit(self.bodies + [b])
        self.chosen = len(self.bodies) - 1
        self.say_note("{shape} {size}", shape=_say(dict((k, l) for k, l, _i in ACTIONS).get(shape, shape)),
                      size=self.size_text(b))
        return b

    def resize(self, width=None, depth=None, height=None) -> bool:
        b = self.chosen_body()
        if b is None:
            return False
        self._commit([S.sized(x, width, depth, height) if i == self.chosen else x
                      for i, x in enumerate(self.bodies)])
        self.say_note("{size}", size=self.size_text(self.bodies[self.chosen]))
        return True

    def pull_face(self, mm: float) -> bool:
        if self.face is None or self.face[0] >= len(self.bodies):
            return False
        bi, pi, pid = self.face
        nb = S.pull(self.bodies[bi], pi, pid, float(mm))
        self._commit([nb if i == bi else b for i, b in enumerate(self.bodies)])
        self.chosen = bi
        return True

    def hole(self, diameter: float, depth: float | None = None) -> bool:
        """A round hole into the chosen face's middle (through, without a depth)."""
        if self.face is None or self.face[0] >= len(self.bodies):
            return False
        bi, pi, pid = self.face
        body = self.bodies[bi]
        group = S.face_group(body, pi, pid)
        pts = np.concatenate([dict(body.pieces[i].faces)[p] for i, p in group])
        pl = body.pieces[pi].planes[pid]
        n, d = pl[:3], pl[3]
        c = pts.mean(axis=0)
        u, v = S._basis(n)
        r = float(diameter) / 2
        ring = np.array([c + r * (math.cos(a) * u + math.sin(a) * v) for a in np.linspace(0, 2 * math.pi, 49)[:-1]])
        thick = float(np.ptp(body.verts() @ n)) + 1.0
        nb = S.extrude(body, ring, n, d, -(float(depth) if depth else thick))
        self._commit([nb if i == bi else b for i, b in enumerate(self.bodies)])
        return True

    def cut_through(self, axis: str = "z") -> bool:
        """The chosen body cut in half across x, y or z."""
        b = self.chosen_body()
        if b is None:
            return False
        lo, hi = b.bounds()
        k = "xyz".index(axis) if axis in "xyz" else 2
        n = np.eye(3)[k]
        return self._cut_bodies([self.chosen], n, float((lo[k] + hi[k]) / 2))

    def turn(self, axis: str, degrees: float) -> bool:
        b = self.chosen_body()
        if b is None:
            return False
        self._commit([S.turned(x, axis, degrees) if i == self.chosen else x for i, x in enumerate(self.bodies)])
        return True

    def clear(self) -> None:
        self._commit([], "Cleared")
        self.chosen, self.sketch = -1, None

    def chosen_body(self):
        return self.bodies[self.chosen] if 0 <= self.chosen < len(self.bodies) else None

    @staticmethod
    def size_text(b: S.Body) -> str:
        s = b.size()
        return f"{s[0]:.0f} × {s[1]:.0f} × {s[2]:.0f} mm"

    # ── printing ──────────────────────────────────────────────────────────
    def printable(self) -> bool:
        return bool(self.bodies)

    def save(self, name: str = "") -> Path | None:
        if not self.bodies:
            return None
        pieces = S.merged_for_print(self.bodies)
        folder = models_folder()
        folder.mkdir(parents=True, exist_ok=True)
        stem = "".join(ch if ch.isalnum() or ch in "-_ " else "-" for ch in (name or "").strip())[:40].strip()
        path = folder / f"{stem or 'shape-' + time.strftime('%Y%m%d-%H%M%S')}.stl"
        path.write_bytes(S.stl_bytes(pieces, path.stem))
        # the printer panel shows what it was given
        V, E = [], []
        for p in pieces:
            for _pid, poly in p.faces:
                base = len(V)
                V += list(poly)
                E += [(base + k, base + (k + 1) % len(poly)) for k in range(len(poly))]
        if V:
            V = np.array(V)
            V = (V - (V.min(0) + V.max(0)) / 2) / max(1e-6, float(np.ptp(V, axis=0).max()))
            self.data = {"mesh": (V[:, [0, 2, 1]] * [1, -1, 1], np.array(E))}
        return path

    def printable_path(self) -> str | None:
        p = self.save()
        return str(p) if p else None

    # ── the picture ───────────────────────────────────────────────────────
    def cache_key(self):
        """While no hand works on it, the whole card is one picture the desk
        copies each frame; it is drawn again only when something shown changes."""
        if self.hands or self.preview is not None or self.spin is not None:
            return None
        v = self.view
        noting = time.monotonic() - self.note_at < 4
        return (self._ver, round(v.yaw, 4), round(v.pitch, 4), round(v.zoom, 4), tuple(np.round(v.centre, 3)),
                round(v.span, 3), self.hover, self.tool, self.chosen, id(self.sketch), noting,
                self.note if noting else "")

    def _layout(self):
        body = self.body()
        strip = QRectF(body.left(), body.bottom() - 52, body.width(), 52)
        view = QRectF(body.left(), body.top(), body.width(), body.height() - 60)
        return view, strip

    def _buttons(self):
        _view, strip = self._layout()
        items = [("tool", k, l, i) for k, l, i in TOOLS] + [("act", k, l, i) for k, l, i in ACTIONS]
        gap = 6.0
        w = (strip.width() - gap * (len(items) - 1)) / len(items)
        return [(QRectF(strip.left() + j * (w + gap), strip.top(), w, strip.height()), it)
                for j, it in enumerate(items)]

    def _refit(self, now: bool = False) -> None:
        if self.bodies:
            V = np.concatenate([b.verts() for b in self.bodies])
            lo, hi = V.min(0), V.max(0)
            c = (lo + hi) / 2
            span = max(60.0, float(np.linalg.norm(hi - lo)) * 1.35)
        else:
            c, span = np.array([0.0, 0.0, 10.0]), 90.0
        self._fit = (tuple(c), span)
        if now:
            self.view.centre, self.view.span = self._fit

    def _settle(self) -> None:
        """The view frames the shapes again only when they would leave the
        picture or are lost in it - not after every change (each new frame
        of the view costs a new picture)."""
        if self._fit is None or self.hands or not self.bodies:
            return
        c, span = self._fit
        if tuple(np.round(c, 3)) == tuple(np.round(self.view.centre, 3)) and abs(span - self.view.span) < 1e-3:
            return
        vw, vh = self._view_wh()
        V = np.concatenate([b.verts() for b in self.bodies])
        P = self.view.project(V, vw, vh)
        lo, hi = P[:, :2].min(0), P[:, :2].max(0)
        out = lo[0] < 0.04 * vw or lo[1] < 0.04 * vh or hi[0] > 0.96 * vw or hi[1] > 0.96 * vh
        small = (hi[0] - lo[0]) < 0.25 * vw and (hi[1] - lo[1]) < 0.25 * vh
        if out or small:
            self.view.centre, self.view.span = c, span
            self.view.zoom = 1.0

    def _shown(self) -> list:
        if self.preview is None:
            return self.bodies
        i, b = self.preview
        if i == len(self.bodies):
            return self.bodies + [b]
        return [b if j == i else x for j, x in enumerate(self.bodies)]

    def _render(self, view_r: QRectF) -> None:
        """The model's picture, made again only when something in it changed:
        the plate, the solids and their edges in one image (the hand's hover
        is a light layer on top, so moving over the model costs nothing)."""
        busy = bool(self.hands) or self.spin is not None
        scale = 0.6 if busy else 1.0
        w, h = max(8, int(view_r.width() * scale)), max(8, int(view_r.height() * scale))
        v = self.view
        key = (self._ver, round(v.yaw, 4), round(v.pitch, 4), round(v.zoom, 4),
               tuple(np.round(v.centre, 3)), round(v.span, 3), w, h, self.chosen)
        if key == self._img_key and self._img is not None:
            return
        bodies = self._shown()
        colours = {i: (CHOSEN if i == self.chosen else BODY) for i in range(len(bodies))}
        if self.preview is not None:
            colours[self.preview[0]] = ACTIVE
        edges = []
        for b in bodies:
            got = self._edges.get(id(b))
            if got is None or got[0] is not b:          # (an id can be used again by a new body)
                got = (b, S.edges(b))
                self._edges[id(b)] = got
            edges.append(got[1])
            S._edge_arrays(b, got[1])
        if len(self._edges) > 64:
            live = {id(b) for b in bodies}
            self._edges = {k: e for k, e in self._edges.items() if k in live}
        if self.spin is not None and not self.hands:
            # turning on by itself: a light picture (exact again when it stops)
            img, lines = S.render_quick(bodies, v, w, h, colours)
            depth = ids_buf = None
            ids = []
        else:
            img, depth, ids_buf, ids = S.render(bodies, v, w, h, colours)
            lines = S.visible_edges(bodies, v, w, h, depth, edges)
        scene = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        scene.fill(Qt.GlobalColor.transparent)
        q = QPainter(scene)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_plate(q, w, h)
        model = QImage(np.ascontiguousarray(img).data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
        q.drawImage(0, 0, model)
        groups = {"hidden": [], "chosen": [], "other": []}
        for x0, y0, x1, y1, bi, shown in lines:
            k = "hidden" if not shown else "chosen" if bi == self.chosen else "other"
            groups[k].append(QLineF(x0, y0, x1, y1))
        for k, pen in (("hidden", QPen(QColor(120, 220, 255, 55), 1.0, Qt.PenStyle.DashLine)),
                       ("other", QPen(QColor(190, 240, 255, 190), 1.3 * scale)),
                       ("chosen", QPen(QColor(235, 252, 255, 235), 1.3 * scale))):
            if groups[k]:
                q.setPen(pen)
                q.drawLines(groups[k])
        q.end()
        self._img, self._img_key = (scene, scale), key
        self._buf = (depth, ids_buf, ids, scale, w, h) if ids_buf is not None else None
        self._glow = None

    def _hover_layer(self):
        """The face (Pull, Draw) or shape (Move) under the hand, lit: a mask
        of the picture's own face ids - exact, and quick to make."""
        if self.hover is None or self.preview is not None or self._buf is None:
            return None
        key = (self._img_key, self.hover, self.tool)
        if self._glow is not None and self._glow[0] == key:
            return self._glow[1]
        depth, ids_buf, ids, scale, w, h = self._buf
        bodies = self._shown()
        hb = self.hover[0]
        want = []
        if hb < len(bodies):
            if self.tool == "move":
                want = [k for k, key_ in enumerate(ids) if key_[0] == hb]
            elif self.tool in ("pull", "draw"):
                group = set(S.face_group(bodies[hb], self.hover[1], self.hover[2]))
                want = [k for k, key_ in enumerate(ids) if key_[0] == hb and (key_[1], key_[2]) in group]
        if not want:
            self._glow = (key, None)
            return None
        m = np.isin(ids_buf, want)
        layer = np.zeros((h, w, 4), np.uint8)
        layer[m] = (255, 196, 60, 110)
        img = QImage(layer.data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()
        self._glow = (key, img)
        return img

    def _set_preview(self, pv) -> None:
        self.preview = pv
        self._ver += 1

    def _spin_on(self, now: float) -> None:
        """A view let go while turning fast keeps turning, slower and slower."""
        if self.spin is None or self.hands:
            return
        dt = min(0.05, max(0.0, now - self._spin_t))
        self._spin_t = now
        vy, vp = self.spin
        self.view.yaw += vy * dt
        pitch = self.view.pitch + vp * dt
        if pitch < -0.15 or pitch > 1.5:               # tipping stops at the top and the bottom
            pitch, vp = max(-0.15, min(1.5, pitch)), 0.0
        self.view.pitch = pitch
        k = math.exp(-SPIN_SLOW * dt)
        vy, vp = vy * k, vp * k
        self.spin = None if math.hypot(vy, vp) < 0.08 else [vy, vp]

    def paint_body(self, p, body, t):
        now = time.monotonic()
        self._spin_on(now)
        self._settle()
        view_r, _strip = self._layout()
        p.save()
        p.setClipRect(view_r)
        self._render(view_r)
        scene, _scale = self._img
        p.drawImage(view_r, scene)
        glow = self._hover_layer()
        if glow is not None:
            p.drawImage(view_r, glow)
        self._paint_sketch(p, view_r)
        self._paint_strokes(p, view_r)
        self._paint_readout(p, view_r, now)
        p.restore()
        self._paint_strip(p)

    def _to_px(self, P, view_r: QRectF):
        S_ = self.view.project(np.atleast_2d(P), int(view_r.width()), int(view_r.height()))
        return [QPointF(view_r.left() + s[0], view_r.top() + s[1]) for s in S_]

    def _paint_plate(self, q, w: int, h: int) -> None:
        """The plate: a millimetre grid at z = 0 (into the scene picture)."""
        c = np.asarray(self.view.centre)
        half = self.view.span / max(0.2, self.view.zoom) * 0.75
        step = 10.0 if half < 120 else 20.0
        x0, x1 = math.floor((c[0] - half) / step) * step, math.ceil((c[0] + half) / step) * step
        y0, y1 = math.floor((c[1] - half) / step) * step, math.ceil((c[1] + half) / step) * step
        xs, ys = np.arange(x0, x1 + 1e-6, step), np.arange(y0, y1 + 1e-6, step)
        ends = np.array([[[x, y0, 0], [x, y1, 0]] for x in xs] + [[[x0, y, 0], [x1, y, 0]] for y in ys], float)
        P = self.view.project(ends.reshape(-1, 3), w, h)[:, :2].reshape(-1, 2, 2)
        axis = np.r_[np.abs(xs) < 1e-6, np.abs(ys) < 1e-6]
        for on, alpha in ((False, 30), (True, 70)):
            sel = P[axis == on]
            if len(sel):
                q.setPen(QPen(QColor(0, 212, 255, alpha), 1.0))
                q.drawLines([QLineF(e[0][0], e[0][1], e[1][0], e[1][1]) for e in sel])

    def _paint_sketch(self, p, view_r):
        sk = self.sketch
        if sk is None:
            return
        pts = self._to_px(sk["poly"], view_r)
        poly = QPolygonF(pts + pts[:1])
        path = QPainterPath()
        path.addPolygon(poly)
        p.fillPath(path, QColor(255, 204, 0, 60))
        p.setPen(QPen(D.AMBER, 2.0))
        p.drawPolyline(poly)

    def _paint_strokes(self, p, view_r):
        for st in self.hands.values():
            if st.get("op") == "draw" and len(st.get("pts", [])) >= 2:
                pts = self._to_px(np.array(st["pts"]), view_r)
                p.setPen(QPen(D.AMBER, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPolyline(QPolygonF(pts))
            if st.get("op") == "cut" and st.get("end") is not None:
                a, b = st["start"], st["end"]
                p.setPen(QPen(D.RED, 2.4, Qt.PenStyle.DashLine))
                p.drawLine(a, b)

    def _paint_readout(self, p, view_r, now):
        p.setFont(D._font(10, True))
        b = None
        if self.preview is not None:
            b = self.preview[1]
        elif self.chosen_body() is not None:
            b = self.chosen_body()
        if b is not None and not b.empty():
            p.setPen(D.TEXT)
            p.drawText(QRectF(view_r.left() + 6, view_r.top() + 4, view_r.width() - 12, 20),
                       Qt.AlignmentFlag.AlignLeft, self.size_text(b))
        live = next((st for st in self.hands.values() if st.get("mm") is not None), None)
        if live is not None:
            mm = live["mm"]
            at = live.get("at", QPointF(view_r.center()))
            box = QRectF(at.x() + 16, at.y() - 34, 86, 26)
            pill = QPainterPath()
            pill.addRoundedRect(box, 9, 9)
            p.fillPath(pill, QColor(2, 14, 24, 215))
            p.setPen(QPen(D.GREEN, 1.2))
            p.drawPath(pill)
            p.setFont(D._font(12, True))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, f"{mm:+.0f} mm")
        msg = self.note if now - self.note_at < 4 else _say(HINTS[self.tool])
        p.setFont(D._font(9))
        p.setPen(D.TEXT_DIM if now - self.note_at >= 4 else D.AMBER)
        p.drawText(QRectF(view_r.left() + 6, view_r.bottom() - 22, view_r.width() - 12, 20),
                   Qt.AlignmentFlag.AlignLeft, msg)

    def _paint_strip(self, p):
        for r, (kind, key, label, icon) in self._buttons():
            on = kind == "tool" and key == self.tool
            path = QPainterPath()
            path.addRoundedRect(r, 9, 9)
            p.fillPath(path, QColor(0, 212, 255, 70) if on else QColor(0, 40, 60, 150))
            p.setPen(QPen(D.CYAN if on else D.CYAN_DIM, 1.6 if on else 1.0))
            p.drawPath(path)
            p.setPen(D.TEXT if on else D.TEXT_DIM)
            p.setFont(D._font(14))
            p.drawText(QRectF(r.left(), r.top() + 2, r.width(), r.height() * 0.58),
                       Qt.AlignmentFlag.AlignCenter, icon)
            p.setFont(D._font(7.5, on))
            p.drawText(QRectF(r.left(), r.top() + r.height() * 0.56, r.width(), r.height() * 0.42),
                       Qt.AlignmentFlag.AlignCenter, _say(label))

    # ── what is where ─────────────────────────────────────────────────────
    def pick(self, pt: QPointF):
        """(body, piece, plane) under the panel point `pt`, and the point on it."""
        view_r, _s = self._layout()
        self._render(view_r)
        if self._buf is None:
            return None, None
        depth, ids_buf, ids, scale, w, h = self._buf
        x, y = (pt.x() - view_r.left()) * scale, (pt.y() - view_r.top()) * scale
        xi, yi = int(x), int(y)
        if not (0 <= xi < w and 0 <= yi < h):
            return None, None
        fid = int(ids_buf[yi, xi])
        if fid < 0:
            return None, None
        key = ids[fid]
        bodies = self._shown()
        pl = bodies[key[0]].pieces[key[1]].planes[key[2]]
        world = self._on_plane(pt, pl[:3], pl[3])
        return key, world

    def _on_plane(self, pt: QPointF, n, d):
        view_r, _s = self._layout()
        o, f = self.view.ray(pt.x() - view_r.left(), pt.y() - view_r.top(), int(view_r.width()),
                             int(view_r.height()))
        den = float(np.dot(n, f))
        if abs(den) < 1e-9:
            return None
        t = (d - float(np.dot(n, o))) / den
        return o + f * t

    def _normal_px(self, n, at) -> np.ndarray:
        """How far (panel px) the screen moves per mm along n at world point `at`."""
        view_r, _s = self._layout()
        a, b = self.view.project(np.array([at, at + np.asarray(n) * 1.0]), int(view_r.width()),
                                 int(view_r.height()))[:, :2]
        return b - a

    # ── the hands ─────────────────────────────────────────────────────────
    def grabs(self, pt) -> bool:
        view_r, _strip = self._layout()
        return view_r.contains(pt)

    def point_at(self, pt) -> None:
        if pt is None or self.hands:
            if pt is None:
                self.hover = None
            return
        view_r, _s = self._layout()
        if not view_r.contains(pt):
            self.hover = None
            return
        key, _w = self.pick(pt)
        self.hover = key

    def tap(self, pt) -> None:
        for r, (kind, key, _label, _icon) in self._buttons():
            if r.contains(pt):
                if kind == "tool":
                    self.tool = key
                    self.sketch = None if key == "cut" else self.sketch
                    self.say_note(HINTS[key])
                elif key == "undo":
                    self.undo()
                else:
                    self.add_shape(key)
                return

    def press(self, pt, hand) -> None:
        now = time.monotonic()
        self.spin = None                              # a hand on it holds it still
        live = [h for h in self.hands if h != hand]
        if live:
            # a second hand: both zoom (what the first was doing is let go)
            other = self.hands[live[0]]
            self._set_preview(None)
            at = other.get("pt", pt)
            self.hands = {live[0]: {"op": "zoom", "pt": at, "hist": []},
                          hand: {"op": "zoom", "pt": pt, "hist": []}}
            self._zoom0 = (math.hypot(at.x() - pt.x(), at.y() - pt.y()), self.view.zoom)
            return
        key, world = self.pick(pt)
        st = {"op": "orbit", "start": pt, "pt": pt, "t0": now, "hist": [(now, pt)],
              "yaw0": self.view.yaw, "pitch0": self.view.pitch, "key": key, "world": world}
        bodies = self.bodies
        if self.tool == "cut":
            st.update(op="cut", end=None)
        elif key is not None and world is not None:
            bi, pi, pid = key
            pl = bodies[bi].pieces[pi].planes[pid]
            if self.tool == "pull":
                sk = self.sketch
                if sk is not None and sk["body"] == bi and S.face_key(sk["n"], sk["d"]) == S.face_key(pl[:3], pl[3]) \
                        and _inside(sk, world):
                    st.update(op="extrude", n=np.asarray(sk["n"]), mm=0.0)
                else:
                    st.update(op="pull", n=pl[:3].copy(), mm=0.0)
                st["per_mm"] = self._normal_px(st["n"], world)
            elif self.tool == "move":
                st.update(op="move", z=float(world[2]), delta=np.zeros(3))
            elif self.tool == "draw":
                st.update(op="draw", n=pl[:3].copy(), d=float(pl[3]), pts=[world])
        self.hands[hand] = st

    def drag(self, pt, hand) -> None:
        st = self.hands.get(hand)
        if st is None:
            return
        now = time.monotonic()
        st["pt"] = pt
        st["hist"] = [h for h in st.get("hist", []) if now - h[0] < 0.25] + [(now, pt)]
        op = st["op"]
        if op == "zoom":
            a, b = [s["pt"] for s in self.hands.values()][:2]
            d0, z0 = self._zoom0
            self.view.zoom = max(0.3, min(6.0, z0 * math.hypot(a.x() - b.x(), a.y() - b.y()) / max(8.0, d0)))
            return
        dx, dy = pt.x() - st["start"].x(), pt.y() - st["start"].y()
        if op == "orbit":
            self.view.yaw = st["yaw0"] - dx * 0.012
            self.view.pitch = max(-0.15, min(1.5, st["pitch0"] + dy * 0.01))
            st["turns"] = [h for h in st.get("turns", []) if now - h[0] < 0.12] + \
                [(now, self.view.yaw, self.view.pitch)]
            return
        if op in ("pull", "extrude"):
            v = st["per_mm"]
            L = float(np.hypot(*v))
            ppm = self.view.px_per_mm(*self._view_wh())
            if L > 0.25 * ppm:
                mm = (dx * v[0] + dy * v[1]) / (L * L)
            else:                                   # the face looks at the eye: up = out
                mm = -dy / max(1e-6, ppm)
            mm = round(mm / SNAP_MM) * SNAP_MM
            if mm != st["mm"]:
                st["mm"] = mm
                bi, pi, pid = st["key"]
                try:
                    if op == "pull":
                        nb = S.pull(self.bodies[bi], pi, pid, mm, settle=False) if mm else self.bodies[bi]
                    else:
                        sk = self.sketch
                        nb = S.extrude(self.bodies[bi], sk["poly"], sk["n"], sk["d"], mm) if mm else self.bodies[bi]
                    self._set_preview((bi, nb))
                except Exception as e:
                    print(f"[ShapeStudio] {op}: {type(e).__name__}: {e}")
            st["at"] = pt
            return
        if op == "move":
            w = self._on_plane(pt, np.array([0, 0, 1.0]), st["z"])
            if w is None:
                return
            delta = np.round((w - st["world"]) / SNAP_MM) * SNAP_MM
            delta[2] = 0
            if np.any(delta != st["delta"]):
                st["delta"] = delta
                bi = st["key"][0]
                self._set_preview((bi, S.moved(self.bodies[bi], delta)))
            return
        if op == "draw":
            w = self._on_plane(pt, st["n"], st["d"])
            if w is not None:
                last = self._to_px(st["pts"][-1], self._layout()[0])[0]
                here = self._to_px(w, self._layout()[0])[0]
                if math.hypot(here.x() - last.x(), here.y() - last.y()) > 3:
                    st["pts"].append(w)
            return
        if op == "cut":
            st["end"] = pt

    def release(self, pt, hand, tap) -> None:
        st = self.hands.pop(hand, None)
        if st is None:
            return
        op = st["op"]
        if op == "zoom":
            self.hands = {h: s for h, s in self.hands.items() if s.get("op") != "zoom"}
            return
        if tap:
            self._set_preview(None)
            self._choose(st.get("key"))
            return
        if op == "orbit":
            # let go while turning fast: it spins on (a still hand at the end does not)
            turns = st.get("turns", [])
            if len(turns) >= 2 and turns[-1][0] - turns[0][0] > 0.02 and time.monotonic() - turns[-1][0] < 0.08:
                dt_ = turns[-1][0] - turns[0][0]
                vy, vp = (turns[-1][1] - turns[0][1]) / dt_, (turns[-1][2] - turns[0][2]) / dt_
                if math.hypot(vy, vp) > SPIN_MIN:
                    self.spin, self._spin_t = [vy, vp * 0.5], time.monotonic()
            return
        try:
            if op in ("pull", "extrude") and self.preview is not None and abs(st.get("mm", 0)) >= SNAP_MM / 2:
                bi, nb = self.preview
                if op == "pull":                     # the preview skipped this: exact now
                    nb = S.pull(self.bodies[bi], st["key"][1], st["key"][2], st["mm"])
                self._set_preview(None)
                self._commit([nb if i == bi else b for i, b in enumerate(self.bodies)])
                self.chosen = bi
                if op == "extrude":
                    self.sketch = None
                self.say_note("{mm} mm", mm=f"{st['mm']:+.0f}")
            elif op == "move":
                bi = st["key"][0]
                speed = _speed(st)
                self._set_preview(None)
                if speed > FLING:
                    self._commit([b for i, b in enumerate(self.bodies) if i != bi], "Thrown away")
                    self.chosen = len(self.bodies) - 1
                    if self.sketch is not None and self.sketch["body"] == bi:
                        self.sketch = None
                elif np.any(st["delta"] != 0):
                    self._commit([S.moved(b, st["delta"]) if i == bi else b for i, b in enumerate(self.bodies)])
                    self.chosen = bi
            elif op == "draw":
                self._finish_sketch(st)
            elif op == "cut":
                self._finish_cut(st)
        finally:
            self._set_preview(None)

    def _choose(self, key) -> None:
        if key is None:
            self.chosen, self.face = -1, None
            return
        self.chosen, self.face = key[0], key
        self.say_note("{size}", size=self.size_text(self.bodies[key[0]]))

    def _finish_sketch(self, st) -> None:
        pts = np.array(st["pts"])
        if len(pts) < 6:
            self.say_note("Draw a closed shape on a face")
            return
        n, d = st["n"], st["d"]
        u, v = S._basis(n)
        o = n * d
        P2 = np.c_[(pts - o) @ u, (pts - o) @ v]
        per = float(np.sum(np.linalg.norm(np.diff(P2, axis=0), axis=1)))
        gap = float(np.linalg.norm(P2[-1] - P2[0]))
        if per < 6 or gap > max(0.25 * per, 4.0):
            self.say_note("Draw a closed shape on a face")
            return
        c = P2.mean(axis=0)
        rad = np.linalg.norm(P2 - c, axis=1)
        if rad.std() / max(1e-6, rad.mean()) < 0.12:                 # a circle: made round
            r = float(rad.mean())
            ring = [c + r * np.array([math.cos(a), math.sin(a)]) for a in np.linspace(0, 2 * math.pi, 41)[:-1]]
            out = np.array(ring)
        else:
            out = _simplify(P2, max(0.6, 0.02 * per))
            if len(out) < 3:
                self.say_note("Draw a closed shape on a face")
                return
        poly = o + out[:, :1] * u + out[:, 1:2] * v
        self.sketch = {"body": st["key"][0], "n": n.copy(), "d": d, "poly": poly}
        self.tool = "pull"
        self.say_note("Pinch inside the shape and pull it out or push it in")

    def _finish_cut(self, st) -> None:
        a, b = st["start"], st.get("end")
        if b is None or math.hypot(b.x() - a.x(), b.y() - a.y()) < 20:
            self.say_note("Draw a line across a shape to cut it")
            return
        view_r, _s = self._layout()
        w, h = int(view_r.width()), int(view_r.height())
        o1, f = self.view.ray(a.x() - view_r.left(), a.y() - view_r.top(), w, h)
        o2, _f = self.view.ray(b.x() - view_r.left(), b.y() - view_r.top(), w, h)
        n = S._unit(np.cross(o2 - o1, f))
        d = float(n @ o1)
        # the bodies the line crosses
        if self._buf is None:
            self._render(view_r)
        if self._buf is None:
            self.say_note("Draw a line across a shape to cut it")
            return
        depth, ids_buf, ids, scale, bw, bh = self._buf
        hit = set()
        for t in np.linspace(0, 1, 200):
            x = (a.x() + (b.x() - a.x()) * t - view_r.left()) * scale
            y = (a.y() + (b.y() - a.y()) * t - view_r.top()) * scale
            xi, yi = int(x), int(y)
            if 0 <= xi < bw and 0 <= yi < bh and ids_buf[yi, xi] >= 0:
                hit.add(ids[int(ids_buf[yi, xi])][0])
        if not hit:
            self.say_note("Draw a line across a shape to cut it")
            return
        self._cut_bodies(sorted(hit), n, d)

    def _cut_bodies(self, which, n, d) -> bool:
        out, cut_any = [], False
        for i, b in enumerate(self.bodies):
            if i not in which:
                out.append(b)
                continue
            a, c = S.cut(b, n, d, gap=3.0)
            if a.empty() or c.empty():
                out.append(b)
                continue
            out += [a, c]
            cut_any = True
        if not cut_any:
            self.say_note("The line does not go through it")
            return False
        self._commit(out, "Cut in two")
        self.chosen = len(self.bodies) - 1
        self.sketch = None
        return True

    def _view_wh(self):
        view_r, _s = self._layout()
        return int(view_r.width()), int(view_r.height())

    # ── words ─────────────────────────────────────────────────────────────
    def describe(self) -> str:
        if not self.bodies:
            return "Shape Studio: nothing made yet. A cube, cylinder, ball or cone can be added."
        parts = [f"{b.name or 'shape'} {self.size_text(b)}" for b in self.bodies]
        chosen = self.chosen_body()
        tail = f" The chosen one: {chosen.name or 'shape'} {self.size_text(chosen)}." if chosen else ""
        return (f"Shape Studio: {len(self.bodies)} shape(s): " + "; ".join(parts) + "." + tail +
                f" Tool: {self.tool}.")

    def state(self) -> dict:
        return {}


def _inside(sk: dict, world) -> bool:
    n = np.asarray(sk["n"])
    u, v = S._basis(n)
    P = sk["poly"]
    q = np.array([world @ u, world @ v])
    P2 = np.c_[P @ u, P @ v]
    inside = False
    k = len(P2)
    for i in range(k):
        a, b = P2[i], P2[(i + 1) % k]
        if (a[1] > q[1]) != (b[1] > q[1]):
            x = a[0] + (q[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x > q[0]:
                inside = not inside
    return inside


def _simplify(P: np.ndarray, tol: float) -> np.ndarray:
    """A drawn outline with fewer corners (Douglas-Peucker on the closed line)."""
    def dp(pts):
        if len(pts) < 3:
            return pts
        a, b = pts[0], pts[-1]
        ab = b - a
        L = float(np.linalg.norm(ab))
        if L < 1e-9:
            dist = np.linalg.norm(pts - a, axis=1)
        else:
            dist = np.abs(ab[0] * (pts[:, 1] - a[1]) - ab[1] * (pts[:, 0] - a[0])) / L
        k = int(np.argmax(dist))
        if dist[k] > tol:
            return np.vstack([dp(pts[:k + 1])[:-1], dp(pts[k:])])
        return np.array([a, b])
    far = int(np.argmax(np.linalg.norm(P - P[0], axis=1)))
    half1 = dp(P[:far + 1])
    half2 = dp(np.vstack([P[far:], P[:1]]))
    out = np.vstack([half1[:-1], half2[:-1]])
    keep = [out[0]]
    for q in out[1:]:
        if np.linalg.norm(q - keep[-1]) > 1e-6:
            keep.append(q)
    return np.array(keep)


def _speed(st) -> float:
    hist = st.get("hist", [])
    if len(hist) < 2:
        return 0.0
    recent = [h for h in hist if hist[-1][0] - h[0] <= 0.12]
    if len(recent) < 2:
        recent = hist[-2:]
    (t0, a), (t1, b) = recent[0], recent[-1]
    return math.hypot(b.x() - a.x(), b.y() - a.y()) / max(1e-3, t1 - t0)


def register(register_panel) -> None:
    register_panel("studio", "Shape Studio", "⬢", StudioPanel)
