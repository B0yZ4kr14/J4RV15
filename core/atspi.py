"""
core/atspi.py — the accessibility bridge, as this project uses it.

WHAT IT IS
    The way the assistant reads a window as a TREE OF CONTROLS — a button
    named "Save", a field called "Search", a menu called "File" — instead of
    a picture it has to guess at. And the way it acts on one of those
    controls by name.

TWO FACTS THAT DECIDE EVERYTHING ELSE HERE

    1. ON A WAYLAND SESSION, AT-SPI'S COORDINATES ARE RELATIVE TO THE
       WINDOW, NOT TO THE SCREEN.

       Measured on this machine (Hyprland): the compositor puts a text
       editor at x=1642, y=125, and AT-SPI reports that same window at
       x=0, y=0 — the size is right and the origin is gone. On X11 the
       same call returns the root window's coordinates, which ARE the
       desktop's.

       So a rectangle from AT-SPI is not a place to click until the
       window's own corner is added, and `window_origin()` is the one
       place that knows whether it has to be added.

    2. THE BRIDGE LIVES IN THE SYSTEM PYTHON, NOT NECESSARILY IN OURS.

       The AT-SPI bridge is `gi` plus the `Atspi` typelib. On a stock
       Linux desktop that pair belongs to the SYSTEM python — it is what
       GNOME and every GTK application already use. In this project's
       virtual environment PyGObject has to be COMPILED against headers
       that most machines do not carry, and no wheel exists for it.

       So the reading is done by `core/atspi_probe.py`, a self-contained
       program that runs under whichever interpreter can reach the
       bridge: this project's python when PyGObject is here, the system's
       when it is not. Both were checked against each other on this
       machine and they returned the same 318 elements, to the pixel.

WHY A CHILD PROCESS
    An AT-SPI query is answered by the target application's own event
    loop. If that application is busy, the query waits with it — and a
    thread of the assistant waits with it too, and cannot be interrupted.
    In a child process the wait can be killed. `core/audio_devices.py`
    learned the same thing about audio devices and does the same thing.

WHAT IT DOES NOT DO
    It does not read a window it did not open on purpose, and it does not
    act on anything the caller did not name. It reads the window in front
    and reports what is in it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parent.parent
PROBE = ROOT / "core" / "atspi_probe.py"

# The system interpreters worth trying, in order. `/usr/bin/python3` is the
# one that carries `gi` on a desktop; the others are there for the
# distributions that put it somewhere else.
_SYSTEM_PYTHONS = ("/usr/bin/python3", "/usr/bin/python3.13", "/usr/bin/python3.12",
                   "/usr/bin/python3.11", "/usr/local/bin/python3")

_lock = threading.Lock()
_interpreter: Optional[str] = None        # None = not looked for yet
_bridge: str = ""                         # "pyatspi" | "gir" | ""


def _can_run(python: str) -> bool:
    """Does this interpreter have a bridge? Checked by asking it, not by
    importing here — the whole point is that the bridge may not be in THIS
    interpreter."""
    if not python or not os.path.exists(python):
        return False
    try:
        result = subprocess.run(
            [python, "-c",
             "import gi; gi.require_version('Atspi','2.0'); "
             "from gi.repository import Atspi; print('ok')"],
            capture_output=True, timeout=15, text=True)
        return result.returncode == 0
    except Exception:
        return False


def interpreter() -> str:
    """The interpreter that can reach the bridge, or "".

    This project's own python comes first when it can — it is already
    loaded, already has the packages, and its PyGObject gives the better
    `pyatspi` binding. The system's is the fallback, and it is a good
    one: the bridge belongs to the system anyway.
    """
    global _interpreter
    with _lock:
        if _interpreter is not None:
            return _interpreter
        candidates = [sys.executable]
        for path in _SYSTEM_PYTHONS:
            if path not in candidates:
                candidates.append(path)
        for candidate in candidates:
            if _can_run(candidate):
                _interpreter = candidate
                return _interpreter
        _interpreter = ""
        return _interpreter


def available() -> tuple[bool, str]:
    """Can this machine read controls by name? ((True, "") when it can.)"""
    if os.name != "posix":
        return False, "the accessibility bridge is a Linux thing"
    python = interpreter()
    if not python:
        return False, ("no interpreter here can reach the AT-SPI bridge "
                       "(gi and the Atspi typelib); the screen will be read "
                       "as a picture instead")
    return True, ""


def bridge() -> str:
    """Which bridge the last reading used: "pyatspi", "gir" or ""."""
    return _bridge


def _run(command: str, *args: str, timeout: float = 20.0) -> dict:
    """One probe call. Never raises; a failure comes back as a payload."""
    global _bridge
    python = interpreter()
    if not python:
        return {"ok": False, "error": "there is no interpreter with the AT-SPI "
                                      "bridge on this machine"}
    try:
        result = subprocess.run(
            [python, str(PROBE), command, *args],
            capture_output=True, timeout=timeout, text=True, errors="replace")
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "the accessibility bridge did not answer "
                                      "in time"}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    text = (result.stdout or "").strip()
    if not text:
        detail = (result.stderr or "").strip().splitlines()
        return {"ok": False,
                "error": detail[-1] if detail else
                "the accessibility bridge said nothing"}
    try:
        payload = json.loads(text.splitlines()[-1])
    except ValueError:
        return {"ok": False, "error": "the accessibility bridge answered with "
                                      "something that is not JSON"}
    if payload.get("ok") and payload.get("bridge"):
        _bridge = str(payload["bridge"])
    return payload


def windows() -> list[dict]:
    """Every window AT-SPI knows: [{app, title, pid}]."""
    payload = _run("windows", timeout=15.0)
    if not payload.get("ok"):
        return []
    return list(payload.get("windows") or [])


def active_window() -> dict:
    """The window in front, without walking its tree.

    Cheap on purpose: the assistant decides whether to read a window at all
    — and refuses to read its OWN — before any tree walk happens.
    """
    payload = _run("windows", timeout=15.0)
    if not payload.get("ok"):
        return {}
    active = payload.get("active")
    return dict(active) if isinstance(active, dict) else {}


def read(budget_s: float = 1.2, title: str = "", app: str = "") -> dict:
    """The tree of the window in front. -> the probe's payload."""
    args = ["--budget", str(max(0.2, float(budget_s)))]
    if title:
        args += ["--title", title]
    if app:
        args += ["--app", app]
    return _run("tree", *args, timeout=max(10.0, float(budget_s) * 8))


def activate(path: str, action: int = 0) -> dict:
    """Make an element perform its OWN action.

    This is the part that is not a coordinate at all: the application is
    asked to press its own button, and no pointer is involved. `path` is
    the element's path in the tree, as the reading reported it.
    """
    return _run("activate", "--path", str(path), "--action", str(int(action)),
                timeout=20.0)


def window_origin(pid: int = 0, title: str = "") -> tuple[int, int]:
    """Where the window is on the desktop, in mouse units.

    (0, 0) on X11, where AT-SPI's coordinates are already the desktop's.
    The window's own corner on Wayland, where they are not.
    """
    try:
        from core import wayland
        if not wayland.active():
            return (0, 0)
        windows_now = wayland.windows()
    except Exception:
        return (0, 0)
    if not windows_now:
        return (0, 0)
    for win in windows_now:
        if pid and int(win.get("pid") or 0) == int(pid):
            return (int(win.get("left") or 0), int(win.get("top") or 0))
    if title:
        for win in windows_now:
            if title and title.lower() in str(win.get("title") or "").lower():
                return (int(win.get("left") or 0), int(win.get("top") or 0))
    return (0, 0)
