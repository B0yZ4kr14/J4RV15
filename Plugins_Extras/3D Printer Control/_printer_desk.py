"""
plugins/_printer_desk.py - the 3D printer on the Holo Desk (a helper of
printer_control; the Holo Desk asks printer_control.holo_desk_panels for it).

    3D printer   the printer's own camera, live, with how the print is going.
                 Throw a 3D model panel at it - or put one down on it - and it
                 slices the model for this printer and shows what it will take:
                 pinch PRINT (or say yes) and it prints. Pinch CANCEL to drop it.
    3D files     the user's 3D files, newest first; a pinch on one puts it on
                 the desk as a model you can pick up and throw.

Everything about printing is printer_control's (one flow for voice and desk);
this file only draws it and passes the gestures on.
"""
from __future__ import annotations

import math
import threading
import time
from pathlib import Path

from core.qt.QtCore import QPointF, QRectF, Qt
from core.qt.QtGui import QBrush, QColor, QImage, QPainterPath, QPen

from plugins import _holo_desk_core as D
from plugins import _print_prep as prep

_STATE_WORDS = {"printing": "Printing", "paused": "Paused", "idle": "Ready", "finished": "Finished",
                "failed": "Failed", "offline": "Offline", "unknown": "Connecting…"}
_CAM_FPS = 8
_STARTED_SHOWN = 12.0      # s the "started" card stays before the live status takes over
_ICONS = {".stl": "△", ".3mf": "◆", ".obj": "◇", ".step": "▢", ".stp": "▢"}


def _pc():
    from plugins import printer_control
    return printer_control


def _say_desk(text: str) -> None:
    D.say(text)


class PrinterPanel(D.Panel):
    kind, title, size, refresh = "printer", "3D printer", (560.0, 500.0), 2.0

    def __init__(self, x, y, **options):
        super().__init__(x, y, **options)
        self._cam: QImage | None = None
        self._cam_err = ""
        self._cam_stop = threading.Event()
        self._cam_thread: threading.Thread | None = None
        self._preview = None             # the dropped model's (verts, edges)
        self._yaw = 0.0
        self._buttons: dict[str, QRectF] = {}

    # data (off the window's thread)
    def load(self):
        pc = _pc()
        # Connected: every 2 s. Not reachable (switched off): every 30 s - a
        # retry looks for it on the network and must not run all the time.
        self.refresh = 30.0
        try:
            backend = pc.get_active_backend()
            st = backend.get_status()
            self.refresh = 2.0
            return {"status": st}
        except pc.PrinterConfigError:
            return {"offline": D._say("Set up your printer first: PLUGIN SETTINGS → 3D PRINTER.")}
        except pc.PrinterError as e:
            return {"offline": str(e)}
        except Exception as e:
            return {"offline": f"{type(e).__name__}"}

    def tick(self, now: float) -> None:
        if self.incomplete() and not self._loading and now - self._loaded_at < self.refresh:
            return                                         # offline: wait the long way, not the retry
        super().tick(now)

    def incomplete(self) -> bool:
        return isinstance(self.data, dict) and bool(self.data.get("offline"))

    # the camera (its own thread; frames become pictures there)
    def _camera_loop(self):
        pc = _pc()
        feed = backend = None
        lit_by_us = False
        try:
            feed, backend = pc.open_camera()
            # A dark chamber films as black: light it while it is watched,
            # and put it back the way it was afterwards.
            light = getattr(backend, "light_is_on", None)
            if callable(light) and light() is False:
                try:
                    lit_by_us = bool(backend.set_light(True))
                except Exception:
                    pass
            for jpeg in feed.frames(_CAM_FPS):
                if self._cam_stop.is_set():
                    break
                img = QImage.fromData(jpeg)
                if not img.isNull():
                    self._cam = img
        except Exception as e:
            self._cam_err = str(e)[:120]
        finally:
            if feed is not None:
                try:
                    feed.close()
                except Exception:
                    pass
            if lit_by_us and backend is not None:
                try:
                    backend.set_light(False)
                except Exception:
                    pass

    def _camera_on(self):
        if self._cam_thread is None and not self._cam_err and isinstance(self.data, dict) \
                and self.data.get("status") is not None:
            self._cam_stop.clear()
            self._cam_thread = threading.Thread(target=self._camera_loop, daemon=True, name="holo-printer-cam")
            self._cam_thread.start()

    def close(self):
        self._cam_stop.set()

    # dropping a model on it
    def accepts(self, other) -> bool:
        # a 3D file's panel, or a panel that makes its own model (printable /
        # printable_path: Shape Studio writes what the hands made to a file)
        made = getattr(other, "printable", None)
        if callable(made):
            if not made():
                return False
        elif other.kind != "model":
            return False
        else:
            path = str(other.options.get("path") or "")
            if not path or not prep.is_model(Path(path)):
                return False
        return _pc().flow_state().get("stage") not in ("slicing", "sending", "starting")

    def receive(self, other) -> None:
        mesh = (other.data or {}).get("mesh") if isinstance(other.data, dict) else None
        self._preview = mesh
        maker = getattr(other, "printable_path", None)
        path = maker() if callable(maker) else other.options.get("path")
        if not path:
            _say_desk("Tell the user briefly: there is nothing to print yet.")
            return
        why = _pc().begin_print(str(path), say=_say_desk if D.SAY else None, source="desk")
        if why:
            _say_desk(f"Tell the user briefly: {why}.")

    # drawing
    def paint_body(self, p, body, t):
        self._camera_on()
        flow = _pc().flow_state()
        status = (self.data or {}).get("status") if isinstance(self.data, dict) else None
        offline = (self.data or {}).get("offline") if isinstance(self.data, dict) else None

        cam = QRectF(body.left(), body.top(), body.width(), body.height() * 0.56)
        self._paint_camera(p, cam, status, offline, t)
        remark = flow.get("shown") or flow.get("remark") or ""
        if remark and flow.get("stage") in ("ready", "sending", "starting"):
            self._paint_caption(p, cam, remark)
        line = QRectF(body.left(), cam.bottom() + 8, body.width(), 26)
        self._paint_status(p, line, status, offline)
        card = QRectF(body.left(), line.bottom() + 8, body.width(), body.bottom() - line.bottom() - 8)
        self._buttons = {}
        self._paint_card(p, card, flow, status, t)
        if time.monotonic() - self.invite < 0.2:                       # a model held over it
            p.fillRect(body, QColor(0, 255, 136, 40))
            p.setPen(D.GREEN)
            p.setFont(D._font(16, True))
            p.drawText(body, Qt.AlignmentFlag.AlignCenter, D._say("Let go to print"))

    def _paint_camera(self, p, r, status, offline, t):
        path = QPainterPath()
        path.addRoundedRect(r, 10, 10)
        p.save()
        p.setClipPath(path)
        p.fillRect(r, QColor(0, 10, 16, 220))
        img = self._cam
        if img is not None:
            s = max(r.width() / img.width(), r.height() / img.height())
            w, h = img.width() * s, img.height() * s
            p.drawImage(QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h), img)
        else:
            self._paint_glyph(p, r, t)
            if offline or self._cam_err:
                p.setPen(D.TEXT_DIM)
                p.setFont(D._font(8))
                p.drawText(r.adjusted(10, 0, -10, -8), int(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter)
                           | int(Qt.TextFlag.TextWordWrap), offline or self._cam_err)
        if status is not None and status.state in ("printing", "paused") and status.progress is not None:
            frac = max(0.0, min(1.0, status.progress / 100))
            p.fillRect(QRectF(r.left(), r.bottom() - 5, r.width(), 5), QColor(0, 0, 0, 150))
            p.fillRect(QRectF(r.left(), r.bottom() - 5, r.width() * frac, 5),
                       D.CYAN if status.state == "printing" else D.AMBER)
        p.restore()
        p.setPen(QPen(D.CYAN_DIM, 1))
        p.drawRoundedRect(r, 10, 10)

    @staticmethod
    def _paint_caption(p, r, text):
        """The assistant's own thought about the print, over the picture."""
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter) | int(Qt.TextFlag.TextWordWrap)
        p.setFont(D._font(9))
        box = r.adjusted(12, 0, -12, -12)
        need = p.boundingRect(QRectF(0, 0, box.width() - 24, 400), flags, text)
        h = min(r.height() * 0.6, need.height() + 18)
        cap = QRectF(box.left(), box.bottom() - h, box.width(), h)
        path = QPainterPath()
        path.addRoundedRect(cap, 8, 8)
        p.fillPath(path, QColor(0, 8, 14, 205))
        p.setPen(QPen(D.AMBER, 1.2))
        p.drawPath(path)
        p.fillRect(QRectF(cap.left(), cap.top() + 6, 3, cap.height() - 12), D.AMBER)
        p.setPen(D.TEXT)
        p.drawText(cap.adjusted(14, 4, -10, -4), flags, text)

    def _paint_glyph(self, p, r, t):
        """A printer drawn in lines, its head moving - while there is no picture."""
        c = r.center()
        w, h = min(r.width(), r.height() * 1.2) * 0.42, r.height() * 0.62
        frame = QRectF(c.x() - w / 2, c.y() - h / 2, w, h)
        p.setPen(QPen(D.CYAN_DIM, 2))
        p.drawRect(frame)
        bed_y = frame.bottom() - h * 0.18
        p.drawLine(QPointF(frame.left() + 8, bed_y), QPointF(frame.right() - 8, bed_y))
        hx = frame.left() + 16 + (w - 32) * (0.5 + 0.5 * math.sin(t * 1.3))
        p.setPen(QPen(D.CYAN, 2))
        p.drawLine(QPointF(frame.left() + 4, frame.top() + h * 0.3), QPointF(frame.right() - 4, frame.top() + h * 0.3))
        p.drawRect(QRectF(hx - 9, frame.top() + h * 0.3 - 6, 18, 16))
        p.drawLine(QPointF(hx, frame.top() + h * 0.3 + 10), QPointF(hx, frame.top() + h * 0.3 + 16))

    def _paint_status(self, p, r, status, offline):
        p.setFont(D._font(10, True))
        if status is None:
            p.setPen(D.TEXT_DIM)
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter, D._say("Offline") if offline else D._say("Connecting…"))
            return
        # After a print ends - finished, failed or cancelled - the printer is
        # ready for the next one; how the last one ended is only a note.
        shown_state = status.state if status.busy or status.state in ("offline", "unknown") else "idle"
        state = D._say(_STATE_WORDS.get(shown_state, shown_state.title()))
        bits = [state.upper()]
        if status.state == "failed" and not status.busy:
            bits.append(D._say("last print stopped"))
        if status.state in ("printing", "paused") and status.progress is not None:
            bits.append(f"{status.progress:.0f}%")
            if status.remaining_min:
                h, m = divmod(int(status.remaining_min), 60)
                bits.append(f"{h}:{m:02d}" if h else f"{m} min")
        p.setPen(D.RED if status.live_error else (D.GREEN if status.state == "printing" else D.TEXT))
        p.drawText(r, Qt.AlignmentFlag.AlignVCenter, "  ·  ".join(bits))
        temps = []
        if status.nozzle_temp is not None:
            temps.append(f"▲ {status.nozzle_temp:.0f}°")
        if status.bed_temp is not None:
            temps.append(f"▬ {status.bed_temp:.0f}°")
        p.setPen(D.TEXT_DIM)
        p.setFont(D._font(9))
        p.drawText(r, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), "   ".join(temps))

    def _button(self, p, key, r, label, color):
        self._buttons[key] = r
        fill = QColor(color)
        fill.setAlpha(55)
        p.setBrush(QBrush(fill))
        p.setPen(QPen(color, 2))
        p.drawRoundedRect(r, 10, 10)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setFont(D._font(11, True))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, D._say(label).upper())

    def _paint_preview(self, p, r, t):
        mesh = self._preview
        if not mesh:
            return
        verts, edges = mesh
        self._yaw += 0.012
        D.draw_wire(p, r, verts, edges, self._yaw, -0.25, color=(255, 204, 0))

    def _paint_card(self, p, r, flow, status, t):
        stage = flow.get("stage") or ""
        job = flow.get("job")
        p.setPen(QPen(D.CYAN_DIM, 1))
        p.drawRoundedRect(r, 10, 10)
        inner = r.adjusted(14, 10, -14, -10)
        if stage in ("slicing", "ready", "sending", "starting") or (stage == "started" and
                                                                     time.time() - flow.get("at", 0) < _STARTED_SHOWN):
            prev = QRectF(inner.left(), inner.top(), inner.height(), inner.height())
            self._paint_preview(p, prev, t)
            text_r = inner.adjusted(prev.width() + 12 if self._preview else 0, 0, 0, 0)
        else:
            text_r = inner
        name = job.name if job is not None else prep.display_name(flow.get("file") or "")
        p.setFont(D._font(11, True))
        p.setPen(D.TEXT)
        top = QRectF(text_r.left(), text_r.top(), text_r.width(), 24)
        sub = QRectF(text_r.left(), top.bottom() + 2, text_r.width(), 40)
        if stage == "slicing":
            p.drawText(top, Qt.AlignmentFlag.AlignVCenter, name)
            p.setPen(D.TEXT_DIM)
            p.setFont(D._font(9))
            p.drawText(sub, Qt.AlignmentFlag.AlignTop, D._say("Slicing it for your printer…"))
            self._bar(p, QRectF(text_r.left(), text_r.bottom() - 8, text_r.width(), 6), None, t)
        elif stage == "ready" and job is not None:
            p.drawText(top, Qt.AlignmentFlag.AlignVCenter, name)
            p.setPen(D.TEXT_DIM)
            p.setFont(D._font(9))
            p.drawText(sub, int(Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap), self._job_line(job, flow))
            bw, bh = (text_r.width() - 12) / 2, 40
            y = text_r.bottom() - bh
            self._button(p, "print", QRectF(text_r.left(), y, bw, bh), "Print", D.GREEN)
            self._button(p, "cancel", QRectF(text_r.left() + bw + 12, y, bw, bh), "Cancel", D.RED)
        elif stage == "sending":
            p.drawText(top, Qt.AlignmentFlag.AlignVCenter, name)
            p.setPen(D.TEXT_DIM)
            p.setFont(D._font(9))
            p.drawText(sub, Qt.AlignmentFlag.AlignTop, D._say("Sending it to the printer…"))
            self._bar(p, QRectF(text_r.left(), text_r.bottom() - 8, text_r.width(), 6), flow.get("sent") or 0, t)
        elif stage == "starting":
            p.drawText(top, Qt.AlignmentFlag.AlignVCenter, name)
            p.setPen(D.TEXT_DIM)
            p.setFont(D._font(9))
            p.drawText(sub, Qt.AlignmentFlag.AlignTop, D._say("Waiting for the printer to start…"))
            self._bar(p, QRectF(text_r.left(), text_r.bottom() - 8, text_r.width(), 6), None, t)
        elif stage == "started" and time.time() - flow.get("at", 0) < _STARTED_SHOWN:
            p.setPen(D.GREEN)
            p.drawText(top, Qt.AlignmentFlag.AlignVCenter, D._say("Printing") + f" · {name}")
            p.setPen(D.TEXT_DIM)
            p.setFont(D._font(9))
            p.drawText(sub, Qt.AlignmentFlag.AlignTop, job.summary() if job is not None else "")
        elif stage == "error":
            p.setPen(D.ORANGE)
            p.setFont(D._font(9))
            p.drawText(inner.adjusted(0, 0, 0, -46), int(Qt.AlignmentFlag.AlignTop) | int(Qt.TextFlag.TextWordWrap),
                       str(flow.get("error") or ""))
            self._button(p, "dismiss", QRectF(inner.center().x() - 70, inner.bottom() - 40, 140, 40), "OK", D.CYAN)
        else:
            p.setPen(D.TEXT_DIM)
            p.setFont(D._font(10))
            busy = status is not None and status.state in ("printing", "paused")
            hint = (f"{status.file_name}" if busy and status.file_name else
                    D._say("Throw a 3D model here to print it"))
            p.drawText(inner, int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap), hint)

    @staticmethod
    def _job_line(job, flow) -> str:
        bits = [job.summary()] if job.summary() else []
        slots = flow.get("slots") or []
        if slots and not slots[0].get("external"):
            bits.append(D._say("AMS slot {n}", n=slots[0]["slot_id"] + 1))
        return " · ".join(bits)

    @staticmethod
    def _bar(p, r, frac, t):
        p.fillRect(r, QColor(0, 60, 80, 160))
        if frac is None:                                   # it is working, not measured: a sweep
            x = r.left() + (r.width() - r.width() * 0.25) * (0.5 + 0.5 * math.sin(t * 2.4))
            p.fillRect(QRectF(x, r.top(), r.width() * 0.25, r.height()), D.CYAN)
        else:
            p.fillRect(QRectF(r.left(), r.top(), r.width() * max(0.0, min(1.0, frac)), r.height()), D.CYAN)

    # gestures
    def tap(self, pt):
        pc = _pc()
        for key, r in list(self._buttons.items()):
            if r.adjusted(-10, -10, 10, 10).contains(pt):
                if key == "print":
                    why = pc.confirm_print(say=_say_desk if D.SAY else None)
                    if why:
                        _say_desk(f"Tell the user briefly: {why}.")
                elif key in ("cancel", "dismiss"):
                    pc.cancel_print()
                    self._preview = None
                return

    def describe(self):
        flow = _pc().flow_state()
        status = (self.data or {}).get("status") if isinstance(self.data, dict) else None
        out = [f"The 3D printer: {status.one_line() if status is not None else 'not connected'}."]
        job = flow.get("job")
        if flow.get("stage") == "ready" and job is not None:
            out.append(f'Ready to print "{job.name}" ({job.summary()}), waiting for the user\'s yes.')
        elif flow.get("stage") == "error":
            out.append(f"Last print attempt: {flow.get('error')}")
        return " ".join(out)


class ModelsPanel(D.ListPanel):
    """The user's 3D files; a pinch on one puts it on the desk as a model."""

    kind, title, size, refresh = "models", "3D files", (420.0, 440.0), 60.0
    row_h = 46.0

    def load(self):
        rows = []
        for path in prep.find_models("", limit=40):
            try:
                age = time.time() - path.stat().st_mtime
            except OSError:
                continue
            ext = ".gcode.3mf" if path.name.lower().endswith(".gcode.3mf") else path.suffix.lower()
            rows.append({"name": prep.display_name(path), "path": str(path), "ext": ext, "age": age})
        return {"rows": rows}

    def empty(self):
        return D._say("No 3D files in Downloads, Desktop or Documents yet.")

    def paint_row(self, p, r, row):
        ext = row.get("ext", "")
        p.setPen(D.AMBER if ext == ".gcode.3mf" else D.CYAN)
        p.setFont(D._font(14))
        p.drawText(QRectF(r.left(), r.top(), 34, r.height()), Qt.AlignmentFlag.AlignCenter,
                   _ICONS.get(ext, "◆"))
        p.setPen(D.TEXT)
        p.setFont(D._font(10))
        p.drawText(QRectF(r.left() + 40, r.top() + 4, r.width() - 48, 22), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(row["name"], Qt.TextElideMode.ElideRight, int(r.width() - 48)))
        p.setPen(D.TEXT_DIM)
        p.setFont(D._font(8))
        days = int(row.get("age", 0) // 86400)
        when = D._say("today") if days == 0 else D._say("{n} days ago", n=days)
        p.drawText(QRectF(r.left() + 40, r.top() + 24, r.width() - 48, 18), Qt.AlignmentFlag.AlignVCenter,
                   f"{ext.lstrip('.').upper()} · {when}")

    def row_text(self, row):
        return row.get("name", "")

    def tap(self, pt):
        i = self.row_at(pt)
        rows = self.rows()
        desk = getattr(self, "desk", None)
        if not (0 <= i < len(rows)) or desk is None:
            return
        # it comes out of the row, and lands beside the shelf
        body = self.body()
        ry = body.top() + (i + 0.5) * self.row_h - self.scroll
        r = self.rect()
        s = self.shown_scale
        ox, oy = r.left() + body.center().x() * s, r.top() + ry * s
        side = 1 if self.x < desk.width() / 2 else -1
        tx = self.x + side * (r.width() / 2 + 230)
        desk.add("model", tx, oy, origin=(ox, oy), path=rows[i]["path"])


def register(register_panel) -> None:
    register_panel("printer", "3D printer", "⎙", PrinterPanel)
    register_panel("models", "3D files", "⬢", ModelsPanel)
    if _resolve not in D.RESOLVERS:
        D.RESOLVERS.append(_resolve)


def _resolve(words: str):
    found = prep.find_models(words, limit=1)
    return str(found[0]) if found else None
