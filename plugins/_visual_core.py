"""
Visual panel's core — anything the assistant has to show, drawn where the
avatar sits, from a description written as plain data.

WHY ONE BOARD FOR EVERYTHING
    The live panels (system, weather) are drawn by hand, one board each: a new
    kind of thing to show was a new board. Here the assistant writes WHAT is to
    be seen - a few blocks, each a kind it names (numbers, a table, a chart, a
    picture...) with its data - and this file decides how it looks. Nothing
    here knows weather from flights from football: a comparison of phones and
    a plan for the week are the same blocks with other words in them. A plugin
    installed tomorrow can be shown the same way, unchanged.

THE BLOCKS (type: what it shows - the data it reads)
    text       a paragraph                    - text
    stats      big numbers side by side       - items[label, value, detail]
    list       rows, a picture each if given  - items[label, detail, value, image, url]
    table      a comparison or a timetable    - columns, rows ("a | b | c")
    bars       a bar chart                    - items[label, value]
    line       a line chart                   - points, labels
    pie        shares of a whole              - items[label, value]
    progress   how far along                  - items[label, value, max]
    image      one picture                    - url | query (searched), caption
    gallery    several pictures               - items[image, label] | query
    checklist  things to tick off (clickable) - items[label, done]
    countdown  time left, ticking             - seconds | until "HH:MM", text
    callout    one sentence that matters      - text
    Each block may have a title, and span "full" to take the whole width.

    The blocks are laid out in two columns, top to bottom; what does not fit
    scrolls with the mouse wheel. Numbers count up and bars grow when a board
    opens. Pictures load behind the board (a search for `query` included) and
    appear when they arrive. A row with a url opens it when clicked.

Everything is drawn on the live panels' 1600 x 1000 canvas with their frame
(_live_panels_core.Board): the same look, fade, × and scaling, and the same
place in the HUD's centre - one board there at a time.
"""
from __future__ import annotations

import math
import re
import threading
import time
import urllib.request
from typing import Any, Optional

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QFontMetricsF, QImage, QPainter, QPainterPath, QPen, QPixmap

try:
    from plugins import _live_panels_core as L
except ImportError:                      # loaded outside the package
    import _live_panels_core as L        # type: ignore

W, H = L.W, L.H
BG, TEXT, DIM, WARN, HOT = L.BG, L.TEXT, L.DIM, L.WARN, L.HOT
_q, _mix = L._q, L._mix

TOP = 190.0                  # below the header's line
BOTTOM = 965.0
LEFT, RIGHT = 70.0, 1530.0
GAP = 28.0
MAX_ITEMS = 24
MAX_ROWS = 40
KINDS = ("text", "stats", "list", "table", "bars", "line", "pie", "progress", "image",
         "gallery", "checklist", "countdown", "callout")

# Series colours after the accent: told apart, none of them the warning red.
_SERIES = ((92, 214, 255), (255, 196, 64), (140, 255, 170), (210, 140, 255), (255, 140, 90),
           (120, 170, 255), (255, 120, 190), (180, 230, 120))


# ── data: tolerant reading of what the assistant wrote ───────────────────────
def number(value) -> Optional[float]:
    """The first number in a value: 21.5 from "21.5°C", 1499 from "$1,499"."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", str(value or ""))
    if not m:
        return None
    raw = m.group(0)
    if raw.count(",") and "." not in raw and re.fullmatch(r"-?\d{1,3}(,\d{3})+", raw) is None:
        raw = raw.replace(",", ".")          # 21,5 -> 21.5
    try:
        return float(raw.replace(",", ""))
    except ValueError:
        return None


def nice(v: float) -> str:
    """A number for a scale or a tag: 68,170 - 3.25 - 0.004."""
    a = abs(v)
    if a >= 1000:
        return f"{v:,.0f}"
    if a >= 10:
        return f"{v:.1f}".rstrip("0").rstrip(".")
    return f"{v:.3g}"


def _s(v, limit: int = 300) -> str:
    return " ".join(str(v if v is not None else "").split())[:limit]


def clean(blocks) -> list[dict]:
    """The blocks as drawn: unknown kinds dropped, sizes capped, items as dicts."""
    out = []
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        kind = _s(b.get("type"), 20).lower()
        if kind not in KINDS:
            continue
        items = []
        for it in (b.get("items") or [])[:MAX_ITEMS]:
            if isinstance(it, dict):
                items.append({k: it.get(k) for k in ("label", "value", "detail", "image", "url", "done", "max")})
            elif it not in (None, ""):
                items.append({"label": _s(it)})
        rows = []
        for r in (b.get("rows") or [])[:MAX_ROWS]:
            cells = r if isinstance(r, list) else str(r).split("|")
            rows.append([_s(c, 80) for c in cells])
        out.append({
            "type": kind, "title": _s(b.get("title"), 80), "text": _s(b.get("text"), 900),
            "items": items, "columns": [_s(c, 40) for c in (b.get("columns") or [])][:8], "rows": rows,
            "points": [n for n in (number(x) for x in (b.get("points") or [])[:200]) if n is not None],
            "labels": [_s(x, 24) for x in (b.get("labels") or [])][:200],
            "url": _s(b.get("url"), 1000), "query": _s(b.get("query"), 200),
            "caption": _s(b.get("caption"), 160), "unit": _s(b.get("unit"), 12),
            "seconds": number(b.get("seconds")), "until": _s(b.get("until"), 20),
            "span": "full" if str(b.get("span") or "").lower() == "full" else "",
        })
    return out[:12]


def describe(blocks: list[dict]) -> str:
    """What is on the board, in a line, for the assistant to speak from."""
    parts = []
    for b in blocks:
        n = len(b["items"]) or len(b["rows"]) or len(b["points"])
        parts.append(f"{b['type']}{' ' + repr(b['title']) if b['title'] else ''}"
                     + (f" ({n})" if n else ""))
    return ", ".join(parts)


# ── pictures, loaded off the GUI thread ──────────────────────────────────────
_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
_MAX_BYTES = 8 * 1024 * 1024


def _load_image(src: str) -> Optional[QImage]:
    try:
        if re.match(r"^https?://", src, re.I):
            req = urllib.request.Request(src, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = r.read(_MAX_BYTES + 1)
            if len(data) > _MAX_BYTES:
                return None
            img = QImage()
            return img if img.loadFromData(data) and not img.isNull() else None
        img = QImage(src)
        return None if img.isNull() else img
    except Exception:
        return None


def _search_images(query: str, n: int) -> list[str]:
    try:
        from actions import web_search
        return [r["image"] for r in web_search.image_results(query, max_results=max(n * 3, 6))
                if r.get("image")]
    except Exception as exc:
        L._once("image search", exc)
        return []


class Pictures:
    """url -> QImage, filled by background threads; the board asks each frame."""

    def __init__(self):
        self.images: dict[str, Optional[QImage]] = {}
        self.pending: set[str] = set()
        self.found: dict[str, list[str]] = {}       # query -> the urls that loaded
        self.searching: set[str] = set()
        self._lock = threading.Lock()

    def busy(self) -> bool:
        return bool(self.pending or self.searching)

    def want(self, src: str) -> None:
        src = (src or "").strip()
        with self._lock:
            if not src or src in self.images or src in self.pending:
                return
            self.pending.add(src)
        threading.Thread(target=self._fetch, args=(src,), daemon=True).start()

    def _fetch(self, src: str) -> None:
        img = _load_image(src)
        with self._lock:
            self.images[src] = img
            self.pending.discard(src)

    def search(self, query: str, n: int) -> None:
        with self._lock:
            if not query or query in self.found or query in self.searching:
                return
            self.searching.add(query)
        threading.Thread(target=self._search, args=(query, n), daemon=True).start()

    def _search(self, query: str, n: int) -> None:
        got = []
        for url in _search_images(query, n):
            img = _load_image(url)
            if img is not None:
                with self._lock:
                    self.images[url] = img
                got.append(url)
                if len(got) >= n:
                    break
        with self._lock:
            self.found[query] = got
            self.searching.discard(query)

    def get(self, src: str) -> Optional[QImage]:
        with self._lock:
            return self.images.get(src)


# ── the board ────────────────────────────────────────────────────────────────
def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


class VisualBoard(L.Board):
    def __init__(self, acc, parent=None):
        super().__init__(acc, parent)
        self.head, self.sub = "", ""
        self.blocks: list[dict] = []
        self.opened = time.time()
        self.scroll = 0.0
        self.content_h = 0.0
        self.pics = Pictures()
        self._pix: dict = {}                       # (src, w, h) -> scaled QPixmap

    # data in
    def set_spec(self, title: str, subtitle: str, blocks: list[dict], keep_time: bool = False) -> None:
        self.head, self.sub = _s(title, 60), _s(subtitle, 120)
        self.blocks = blocks
        if not keep_time:
            self.opened = time.time()
            self.scroll = 0.0
        for b in blocks:
            if b["type"] in ("image", "gallery"):
                if b["url"]:
                    self.pics.want(b["url"])
                for it in b["items"]:
                    if it.get("image"):
                        self.pics.want(str(it["image"]))
                if b["query"] and not b["url"] and not any(it.get("image") for it in b["items"]):
                    self.pics.search(b["query"], 1 if b["type"] == "image" else 6)
            elif b["type"] == "list":
                for it in b["items"]:
                    if it.get("image"):
                        self.pics.want(str(it["image"]))
        self.update()

    def title(self):
        return self.head or "", self.sub

    def animating(self) -> bool:
        return (time.time() - self.opened < 1.4 or self.pics.busy()
                or any(b["type"] == "countdown" for b in self.blocks))

    def clicked(self, key: str) -> None:
        kind, _, rest = key.partition(":")
        if kind == "url" and rest:
            import webbrowser
            webbrowser.open(rest)
        elif kind == "check":
            bi, ii = (int(x) for x in rest.split(","))
            it = self.blocks[bi]["items"][ii]
            it["done"] = not bool(it.get("done"))

    def wheelEvent(self, e) -> None:
        try:
            room = max(0.0, self.content_h - (BOTTOM - TOP))
            self.scroll = max(0.0, min(room, self.scroll - e.angleDelta().y() * 0.6))
            self.last_input = time.time()
            self.update()
        except Exception as exc:
            L._once("wheel", exc)

    # ── layout ───────────────────────────────────────────────────────────────
    def _height(self, b: dict, w: float) -> float:
        head = 52.0 if b["title"] else 20.0
        k, n = b["type"], len(b["items"])
        if k == "text":
            return head + 20 + 36 * len(self._wrap(b["text"], self.font("body", 26), w - 48))
        if k == "callout":
            return 20 + 50 * len(self._wrap(b["text"], self.font("display", 38), w - 70))
        if k == "stats":
            per = max(1, min(n, 4 if w > 900 else 2))
            return head + 150 * math.ceil(max(n, 1) / per) + 10
        if k == "list":
            return head + 76 * max(n, 1) + 10
        if k == "table":
            return head + 50 * (len(b["rows"]) + 1) + 14
        if k in ("bars", "progress"):
            return head + (58 if k == "progress" else 46) * max(n, 1) + 14
        if k in ("line", "pie"):
            return head + 330
        if k == "image":
            return head + (470 if w > 900 else 360)
        if k == "gallery":
            per = 4 if w > 900 else 2
            cnt = max(len(b["items"]), 6 if b["query"] else 1)
            return head + 230 * math.ceil(cnt / per) + 10
        if k == "checklist":
            return head + 54 * max(n, 1) + 10
        if k == "countdown":
            return head + 200
        return head + 100

    def _layout(self) -> list[tuple[dict, QRectF]]:
        half = (RIGHT - LEFT - GAP) / 2
        cols = [TOP, TOP]
        placed = []
        wide = {"table", "line", "gallery"}
        lone = len(self.blocks) == 1
        for b in self.blocks:
            full = (lone or b["span"] == "full" or b["type"] in wide
                    or (b["type"] == "stats" and len(b["items"]) > 2))
            if full:
                y = max(cols)
                h = self._height(b, RIGHT - LEFT)
                placed.append((b, QRectF(LEFT, y, RIGHT - LEFT, h)))
                cols = [y + h + GAP, y + h + GAP]
            else:
                c = 0 if cols[0] <= cols[1] else 1
                h = self._height(b, half)
                placed.append((b, QRectF(LEFT + c * (half + GAP), cols[c], half, h)))
                cols[c] += h + GAP
        self.content_h = max(cols) - TOP - GAP
        return placed

    # ── drawing ──────────────────────────────────────────────────────────────
    def _wrap(self, text: str, font, width: float) -> list[str]:
        fm = QFontMetricsF(font)
        out = []
        for para in str(text or "").split("\n"):
            line = ""
            for word in para.split():
                cand = f"{line} {word}".strip()
                if fm.horizontalAdvance(cand) <= width or not line:
                    line = cand
                else:
                    out.append(line)
                    line = word
            out.append(line)
        return [ln for ln in out if ln is not None] or [""]

    def _fit(self, text: str, font, width: float) -> str:
        fm = QFontMetricsF(font)
        if fm.horizontalAdvance(text) <= width:
            return text
        while text and fm.horizontalAdvance(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def draw(self, p: QPainter, dt: float, now: float) -> None:
        if not self.blocks:
            self.text(p, W / 2, H / 2, "…", self.font("display", 40), DIM, align="c", valign="mid")
            return
        grow = _ease((now - self.opened) / 0.9)
        p.save()
        p.setClipRect(QRectF(0, TOP - 6, W, BOTTOM - TOP + 12))
        p.translate(0, -self.scroll)
        for i, (b, r) in enumerate(self._layout()):
            if r.bottom() < self.scroll + TOP - 20 or r.top() > self.scroll + BOTTOM + 20:
                continue
            appear = _ease((now - self.opened - i * 0.07) / 0.5)
            p.save()
            p.setOpacity(p.opacity() * appear)
            p.translate(0, (1 - appear) * 24)
            try:
                self._block(p, i, b, r, grow, now)
            except Exception as exc:
                L._once(f"block {b['type']}", exc)
            p.restore()
        p.restore()
        if self.content_h > BOTTOM - TOP:                       # a scroll hint
            room = self.content_h - (BOTTOM - TOP)
            frac = self.scroll / room if room else 0
            bar_h = (BOTTOM - TOP) * (BOTTOM - TOP) / self.content_h
            y = TOP + frac * ((BOTTOM - TOP) - bar_h)
            p.fillRect(QRectF(RIGHT + 22, y, 5, bar_h), _q(self.acc, 150))

    def _block(self, p: QPainter, i: int, b: dict, r: QRectF, grow: float, now: float) -> None:
        if b["type"] == "callout":
            p.fillRect(QRectF(r.left(), r.top(), 6, r.height()), _q(self.acc))
            p.fillRect(QRectF(r.left() + 6, r.top(), r.width() - 6, r.height()), _q(_mix(BG, self.acc, 0.10)))
            y = r.top() + 18
            for ln in self._wrap(b["text"], self.font("display", 38), r.width() - 70):
                self.text(p, r.left() + 36, y, ln, self.font("display", 38), TEXT, glow=True)
                y += 50
            return
        self.panel(p, r, 0.07)
        y0 = r.top() + 20
        if b["title"]:
            self.text(p, r.left() + 24, r.top() + 16, b["title"].upper(), self.font("mono", 22), DIM)
            y0 = r.top() + 52
        inner = QRectF(r.left() + 24, y0, r.width() - 48, r.bottom() - y0 - 14)
        getattr(self, "_draw_" + b["type"])(p, i, b, inner, grow, now)

    def _draw_text(self, p, i, b, r, grow, now):
        y = r.top() + 8
        for ln in self._wrap(b["text"], self.font("body", 26), r.width()):
            self.text(p, r.left(), y, ln, self.font("body", 26), TEXT)
            y += 36

    def _draw_stats(self, p, i, b, r, grow, now):
        items = b["items"] or [{"label": b["text"] or "", "value": ""}]
        per = max(1, min(len(items), 4 if r.width() > 900 else 2))
        tw = (r.width() - (per - 1) * 20) / per
        for k, it in enumerate(items):
            col, row = k % per, k // per
            box = QRectF(r.left() + col * (tw + 20), r.top() + row * 150, tw, 136)
            p.fillRect(box, _q(_mix(BG, self.acc, 0.12)))
            p.fillRect(QRectF(box.left(), box.top(), 4, box.height()), _q(_SERIES[k % len(_SERIES)] if k else self.acc))
            val = str(it.get("value") if it.get("value") is not None else "")
            num = number(val)
            if num is not None and grow < 1:                    # count up as it opens
                shown = num * grow
                digits = len(val.split(".")[1]) if "." in val and val.split(".")[1][:1].isdigit() else 0
                val = re.sub(r"-?\d[\d,]*(?:\.\d+)?", f"{shown:,.{min(digits, 2)}f}", val, count=1)
            self.text(p, box.left() + 22, box.top() + 14,
                      self._fit(val or "—", self.font("display", 54), tw - 40), self.font("display", 54),
                      TEXT, glow=True)
            self.text(p, box.left() + 24, box.top() + 82, self._fit(_s(it.get("label")).upper(), self.font("mono", 20), tw - 44),
                      self.font("mono", 20), DIM)
            if it.get("detail"):
                self.text(p, box.left() + 24, box.top() + 108, self._fit(_s(it.get("detail")), self.font("body", 18), tw - 44),
                          self.font("body", 18), _mix(DIM, TEXT, 0.4))

    def _thumb(self, p, src: str, box: QRectF, cover: bool = True) -> bool:
        img = self.pics.get(src) if src else None
        if img is None:
            shimmer = 0.10 + 0.06 * math.sin(time.time() * 4)
            p.fillRect(box, _q(_mix(BG, self.acc, shimmer)))
            return False
        key = (src, int(box.width()), int(box.height()), cover, round(p.transform().m11(), 2))
        pix = self._pix.get(key)
        if pix is None:
            sc = p.transform().m11()
            mode = (Qt.AspectRatioMode.KeepAspectRatioByExpanding if cover else Qt.AspectRatioMode.KeepAspectRatio)
            pix = QPixmap.fromImage(img.scaled(int(box.width() * sc), int(box.height() * sc), mode,
                                               Qt.TransformationMode.SmoothTransformation))
            if len(self._pix) > 80:
                self._pix.clear()
            self._pix[key] = pix
        sc = p.transform().m11()
        pw, ph = pix.width() / sc, pix.height() / sc
        target = QRectF(box.center().x() - pw / 2, box.center().y() - ph / 2, pw, ph)
        p.save()
        p.setClipRect(box, Qt.ClipOperation.IntersectClip)
        p.drawPixmap(target, pix, QRectF(0, 0, pix.width(), pix.height()))
        p.restore()
        return True

    def _draw_list(self, p, i, b, r, grow, now):
        y = r.top()
        for k, it in enumerate(b["items"]):
            row = QRectF(r.left() - 8, y, r.width() + 16, 68)
            url = _s(it.get("url"), 1000)
            over = (self.hit(QRectF(row.left(), row.top() - self.scroll, row.width(), row.height()),
                             f"url:{url}") if url else False)
            if over:
                p.fillRect(row, _q(_mix(BG, self.acc, 0.16)))
            x = r.left()
            if it.get("image"):
                self._thumb(p, str(it["image"]), QRectF(x, y + 6, 56, 56))
                x += 72
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(_q(_SERIES[k % len(_SERIES)] if k else self.acc))
                p.drawEllipse(QPointF(x + 8, y + 26), 5, 5)
                x += 28
            value = _s(it.get("value"), 40)
            vw = QFontMetricsF(self.font("display", 30)).horizontalAdvance(value) if value else 0
            room = r.right() - x - (vw + 24 if value else 0)
            self.text(p, x, y + 8, self._fit(_s(it.get("label")), self.font("body", 26), room), self.font("body", 26), TEXT)
            if it.get("detail"):
                self.text(p, x, y + 40, self._fit(_s(it.get("detail")), self.font("body", 19), room), self.font("body", 19), DIM)
            if value:
                self.text(p, r.right(), y + 14, value, self.font("display", 30), self.acc, align="r")
            y += 76

    def _draw_table(self, p, i, b, r, grow, now):
        cols = b["columns"] or ([""] * max((len(x) for x in b["rows"]), default=1))
        n = max(len(cols), max((len(x) for x in b["rows"]), default=1))
        first = min(r.width() * 0.32, 360) if n > 2 else r.width() / n
        rest = (r.width() - first) / max(1, n - 1)
        xs = [r.left()] + [r.left() + first + k * rest for k in range(n - 1)]
        widths = [first] + [rest] * (n - 1)
        for c in range(n):
            label = cols[c] if c < len(cols) else ""
            self.text(p, xs[c] + 10, r.top() + 10, self._fit(label.upper(), self.font("mono", 20), widths[c] - 20),
                      self.font("mono", 20), self.acc)
        y = r.top() + 50
        p.setPen(QPen(_q(_mix(BG, self.acc, 0.5)), 1))
        p.drawLine(QPointF(r.left(), y - 4), QPointF(r.right(), y - 4))
        for k, row in enumerate(b["rows"]):
            band = QRectF(r.left(), y, r.width(), 50)
            if k % 2 == 0:
                p.fillRect(band, _q(_mix(BG, self.acc, 0.06)))
            if band.contains(self.mouse + QPointF(0, self.scroll)):
                p.fillRect(band, _q(_mix(BG, self.acc, 0.16)))
            for c in range(n):
                cell = row[c] if c < len(row) else ""
                f = self.font("body", 23)
                self.text(p, xs[c] + 10, y + 11, self._fit(cell, f, widths[c] - 20), f,
                          TEXT if c else _mix(TEXT, self.acc, 0.25))
            y += 50

    def _draw_bars(self, p, i, b, r, grow, now):
        vals = [number(it.get("value")) or 0.0 for it in b["items"]]
        top = max([abs(v) for v in vals] + [1e-9])
        lab_w = min(r.width() * 0.36, 300)
        for k, (it, v) in enumerate(zip(b["items"], vals)):
            y = r.top() + k * 46
            self.text(p, r.left(), y + 8, self._fit(_s(it.get("label")), self.font("body", 22), lab_w - 12),
                      self.font("body", 22), TEXT)
            full = r.width() - lab_w - 120
            w = max(2.0, full * abs(v) / top * grow)
            bar = QRectF(r.left() + lab_w, y + 8, w, 26)
            p.fillRect(QRectF(r.left() + lab_w, y + 8, full, 26), _q(_mix(BG, self.acc, 0.07)))
            p.fillRect(bar, _q(_SERIES[k % len(_SERIES)] if len(b["items"]) <= 6 and k else self.acc))
            shown = _s(it.get("value"), 20) or f"{v:g}"
            self.text(p, bar.right() + 12, y + 8, shown + (b["unit"] if b["unit"] and not shown.endswith(b["unit"]) else ""),
                      self.font("mono", 22), TEXT)

    def _draw_progress(self, p, i, b, r, grow, now):
        for k, it in enumerate(b["items"]):
            y = r.top() + k * 58
            v = number(it.get("value")) or 0.0
            mx = number(it.get("max")) or (100.0 if v <= 100 else v)
            frac = max(0.0, min(1.0, v / mx if mx else 0)) * grow
            self.text(p, r.left(), y, self._fit(_s(it.get("label")), self.font("body", 22), r.width() - 120),
                      self.font("body", 22), TEXT)
            self.text(p, r.right(), y, f"{frac * 100:.0f}%", self.font("mono", 22), self.acc, align="r")
            p.fillRect(QRectF(r.left(), y + 34, r.width(), 10), _q(_mix(BG, self.acc, 0.10)))
            p.fillRect(QRectF(r.left(), y + 34, r.width() * frac, 10), _q(L._level(frac * 100, self.acc)
                                                                         if it.get("max") == "warn" else self.acc))

    def _draw_line(self, p, i, b, r, grow, now):
        pts = b["points"]
        if len(pts) < 2:
            self.text(p, r.left(), r.top(), "—", self.font("display", 40), DIM)
            return
        lo, hi = min(pts), max(pts)
        if hi - lo < 1e-9:
            hi, lo = hi + 1, lo - 1
        pad = (hi - lo) * 0.12
        lo, hi = lo - pad, hi + pad
        area = QRectF(r.left() + 96, r.top() + 10, r.width() - 106, r.height() - 56)
        for t in range(5):                                    # grid and scale
            yy = area.bottom() - area.height() * t / 4
            p.setPen(QPen(_q(_mix(BG, self.acc, 0.12)), 1))
            p.drawLine(QPointF(area.left(), yy), QPointF(area.right(), yy))
            self.text(p, area.left() - 12, yy, nice(lo + (hi - lo) * t / 4), self.font("mono", 16), DIM,
                      align="r", valign="mid")
        n = len(pts)
        shown = max(2, int(math.ceil(n * grow)))
        path = QPainterPath()
        for k in range(shown):
            x = area.left() + area.width() * k / (n - 1)
            yv = area.bottom() - area.height() * (pts[k] - lo) / (hi - lo)
            path.moveTo(x, yv) if k == 0 else path.lineTo(x, yv)
        fill = QPainterPath(path)
        fill.lineTo(area.left() + area.width() * (shown - 1) / (n - 1), area.bottom())
        fill.lineTo(area.left(), area.bottom())
        p.fillPath(fill, _q(self.acc, 40))
        self.stroke(p, lambda: p.drawPath(path), self.acc, 3)
        labels = b["labels"]
        if labels:
            step = max(1, len(labels) // 8)
            for k in range(0, min(len(labels), n), step):
                x = area.left() + area.width() * k / (n - 1)
                self.text(p, x, area.bottom() + 12, labels[k], self.font("mono", 16), DIM, align="c")
        # hover: read the value under the mouse
        m = self.mouse + QPointF(0, self.scroll)
        if area.contains(m):
            k = round((m.x() - area.left()) / area.width() * (n - 1))
            k = max(0, min(n - 1, k))
            x = area.left() + area.width() * k / (n - 1)
            yv = area.bottom() - area.height() * (pts[k] - lo) / (hi - lo)
            p.setPen(QPen(_q(TEXT, 120), 1))
            p.drawLine(QPointF(x, area.top()), QPointF(x, area.bottom()))
            tag = f"{(labels[k] + '  ') if k < len(labels) else ''}{nice(pts[k])}{b['unit']}"
            self.text(p, x + 10, yv - 34, tag, self.font("mono", 20), TEXT, glow=True)

    def _draw_pie(self, p, i, b, r, grow, now):
        vals = [max(0.0, number(it.get("value")) or 0.0) for it in b["items"]]
        total = sum(vals) or 1.0
        d = min(r.height() - 10, r.width() * 0.45)
        box = QRectF(r.left() + 10, r.top() + (r.height() - d) / 2, d, d)
        start = 90 * 16
        for k, v in enumerate(vals):
            span = -int(360 * 16 * v / total * grow)
            p.setPen(QPen(_q(BG), 3))
            p.setBrush(_q(_SERIES[k % len(_SERIES)] if k else self.acc))
            p.drawPie(box, start, span)
            start += span
        p.setBrush(_q(BG))
        p.drawEllipse(box.center(), d * 0.28, d * 0.28)
        lx, ly = box.right() + 30, r.top() + 10
        for k, (it, v) in enumerate(zip(b["items"], vals)):
            p.fillRect(QRectF(lx, ly + 8, 16, 16), _q(_SERIES[k % len(_SERIES)] if k else self.acc))
            label = f"{_s(it.get('label'))}  {v / total * 100:.0f}%"
            self.text(p, lx + 28, ly + 2, self._fit(label, self.font("body", 22), r.right() - lx - 30),
                      self.font("body", 22), TEXT)
            ly += 38
            if ly > r.bottom() - 30:
                break

    def _draw_image(self, p, i, b, r, grow, now):
        src = b["url"] or (self.pics.found.get(b["query"]) or [""])[0]
        cap_h = 34 if b["caption"] else 0
        box = QRectF(r.left(), r.top(), r.width(), r.height() - cap_h)
        if not self._thumb(p, src, box, cover=False) and b["query"] and b["query"] in self.pics.found \
                and not self.pics.found[b["query"]]:
            self.text(p, box.center().x(), box.center().y(), "no picture found", self.font("mono", 22), DIM,
                      align="c", valign="mid")
        if b["caption"]:
            self.text(p, r.left(), r.bottom() - 28, self._fit(b["caption"], self.font("body", 21), r.width()),
                      self.font("body", 21), DIM)

    def _draw_gallery(self, p, i, b, r, grow, now):
        srcs = [str(it.get("image")) for it in b["items"] if it.get("image")]
        labels = [_s(it.get("label")) for it in b["items"] if it.get("image")]
        if not srcs and b["query"]:
            srcs = self.pics.found.get(b["query"]) or ([""] * 6 if b["query"] in self.pics.searching else [])
            labels = []
        per = 4 if r.width() > 900 else 2
        tw = (r.width() - (per - 1) * 16) / per
        for k, src in enumerate(srcs):
            col, row = k % per, k // per
            box = QRectF(r.left() + col * (tw + 16), r.top() + row * 230, tw, 196)
            self._thumb(p, src, box)
            if k < len(labels) and labels[k]:
                self.text(p, box.left(), box.bottom() + 6, self._fit(labels[k], self.font("body", 18), tw),
                          self.font("body", 18), DIM)

    def _draw_checklist(self, p, i, b, r, grow, now):
        for k, it in enumerate(b["items"]):
            y = r.top() + k * 54
            row = QRectF(r.left() - 8, y, r.width() + 16, 46)
            over = self.hit(QRectF(row.left(), row.top() - self.scroll, row.width(), row.height()), f"check:{i},{k}")
            done = bool(it.get("done"))
            box = QRectF(r.left(), y + 8, 30, 30)
            p.setPen(QPen(_q(self.acc if done or over else DIM), 2))
            p.setBrush(_q(self.acc, 200) if done else _q(BG, 0))
            p.drawRect(box)
            if done:
                self.stroke(p, lambda box=box: (p.drawLine(QPointF(box.left() + 7, box.center().y()),
                                                           QPointF(box.left() + 13, box.bottom() - 7)),
                                                p.drawLine(QPointF(box.left() + 13, box.bottom() - 7),
                                                           QPointF(box.right() - 6, box.top() + 7))), BG, 3, glow=False)
            self.text(p, r.left() + 48, y + 9, self._fit(_s(it.get("label")), self.font("body", 25), r.width() - 60),
                      self.font("body", 25), DIM if done else TEXT)
            if done:
                fm = QFontMetricsF(self.font("body", 25))
                wtxt = min(fm.horizontalAdvance(_s(it.get("label"))), r.width() - 60)
                p.setPen(QPen(_q(DIM), 2))
                p.drawLine(QPointF(r.left() + 48, y + 25), QPointF(r.left() + 48 + wtxt, y + 25))

    def _draw_countdown(self, p, i, b, r, grow, now):
        left = self._left(b, now)
        hrs, rem = divmod(int(max(0, left)), 3600)
        mins, secs = divmod(rem, 60)
        clock = f"{hrs}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"
        self.text(p, r.center().x(), r.top() + 6, clock, self.font("display", 96),
                  HOT if 0 < left <= 60 else TEXT, align="c", glow=True)
        if b["text"]:
            self.text(p, r.center().x(), r.top() + 120, self._fit(b["text"], self.font("mono", 22), r.width()),
                      self.font("mono", 22), DIM, align="c")

    def _left(self, b: dict, now: float) -> float:
        if b.get("seconds"):
            return b["seconds"] - (now - self.opened)
        m = re.match(r"^(\d{1,2})[:.](\d{2})$", b.get("until") or "")
        if m:
            t = time.localtime(now)
            target = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, int(m.group(1)), int(m.group(2)), 0,
                                  t.tm_wday, t.tm_yday, t.tm_isdst))
            if target < now:
                target += 86400
            return target - now
        return 0.0


# ── opening and closing (any thread) ─────────────────────────────────────────
def show(player, title: str, subtitle: str, blocks: list[dict], update: bool = False) -> bool:
    """Open the visual board with these blocks, or change the open one. Safe from any thread."""
    def setup(b: VisualBoard) -> None:
        b.set_spec(title, subtitle, blocks, keep_time=update and b.isVisible())
    return bool(L._gui(lambda: L._open(player, "visual", VisualBoard, setup)))


def is_open() -> bool:
    b = L._boards.get("visual")
    try:
        return bool(b is not None and not L.sip.isdeleted(b) and b.isVisible() and b.fade_to != 0.0)
    except Exception:
        return False


def close() -> None:
    """Close the visual board. Safe from any thread."""
    def job():
        b = L._boards.get("visual")
        if b is not None and not L.sip.isdeleted(b) and b.isVisible():
            b.close_view()
    L._gui(job, timeout=3.0)
