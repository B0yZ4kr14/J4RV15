"""
plugins/_snapshot.py - one good photo from the webcam, for plugins that look at
something the user holds up (a paper, a fridge, a plate).

The camera the user chose (core/cameras; else the first), at its best size,
watched for a few seconds while the HUD shows the live view with a frame and a
sweeping line ("hold it here"); the SHARPEST frame is kept, with the later
half counting more (by then the user has settled what they hold). Returns
(jpeg bytes, "") or (None, why) - a reason a person can act on.
"""
from __future__ import annotations

import math
import time

from core.lazyimport import LazyModule, installed

_FPS = 20

def _camera():
    if not installed("cv2"):
        return None
    try:
        from core import cameras
        idx = cameras.chosen()
        cap = cameras.open_index(idx if idx is not None else 0)
    except Exception:
        cap = None
    if cap is None:
        return None
    cv2 = LazyModule("cv2")
    try:                                   # text needs pixels: ask for the camera's best
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
    except Exception:
        pass
    for _ in range(5):
        cap.read()
    return cap


def _sharpness(frame) -> float:
    cv2 = LazyModule("cv2")
    try:
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return float(cv2.Laplacian(grey, cv2.CV_64F).var())
    except Exception:
        return 0.0


def _with_frame(frame, phase: float):
    """A copy with a thin frame and a sweeping line: "hold it here"."""
    cv2 = LazyModule("cv2")
    out = frame.copy()
    h, w = out.shape[:2]
    m = int(min(w, h) * 0.08)
    cv2.rectangle(out, (m, m), (w - m, h - m), (255, 212, 0), 2)
    y = m + int((h - 2 * m) * (0.5 + 0.5 * math.sin(phase)))
    cv2.line(out, (m, y), (w - m, y), (255, 212, 0), 1)
    return out


def photo(player, seconds: float = 3.0, max_width: int = 1920) -> tuple[bytes | None, str]:
    cv2 = LazyModule("cv2")
    win = getattr(player, "_win", None) if player else None
    frame_sig, stream_sig = getattr(win, "_cam_frame_sig", None), getattr(win, "_cam_stream_sig", None)
    cap = _camera()
    if cap is None:
        return None, "the camera could not be opened (none connected, or another app is using it)"
    best, best_score = None, -1.0
    try:
        if stream_sig:
            stream_sig.emit(True)
        t0 = time.time()
        while time.time() - t0 < seconds:
            ok, frm = cap.read()
            if ok and frm is not None:
                score = _sharpness(frm)
                # The later half counts more: the user has settled the paper by then.
                if time.time() - t0 > seconds / 2:
                    score *= 1.15
                if score > best_score:
                    best, best_score = frm, score
                if frame_sig:
                    ok2, buf = cv2.imencode(".jpg", _with_frame(frm, (time.time() - t0) * 2.0),
                                            [cv2.IMWRITE_JPEG_QUALITY, 70])
                    if ok2:
                        frame_sig.emit(buf.tobytes())
            time.sleep(1.0 / _FPS)
    finally:
        try:
            cap.release()
        except Exception:
            pass
        if stream_sig:
            try:
                stream_sig.emit(False)
            except Exception:
                pass
    if best is None:
        return None, "no picture came from the camera"
    h, w = best.shape[:2]
    if w > max_width:
        best = cv2.resize(best, (max_width, int(h * max_width / w)), interpolation=cv2.INTER_AREA)
    ok, jpg = cv2.imencode(".jpg", best, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return (jpg.tobytes(), "") if ok else (None, "the picture could not be encoded")
