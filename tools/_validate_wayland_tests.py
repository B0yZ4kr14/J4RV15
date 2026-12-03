"""
Tests for tools/validate_wayland.py — run: python tools/_validate_wayland_tests.py

WHAT THIS FILE IS ABOUT
    A check that passes on the WRONG window is worse than no check: it says
    the app works when nobody proved it.

    The app check used to ask the compositor for a window whose TITLE
    contains "J4RV15" or "JARVIS" — a match on a word. The word turns up
    where the app is not: a browser tab showing this repository's own page
    carries the repository's description in its title, and it matched.

    Measured: the check answered "the app is running" and named a window of
    class=chromium, while the app was not running at all. Every other check
    in that file was honest; this one was the one that flattered itself.

    So the window is found the two ways that cannot lie — by PID (the
    launcher execs the interpreter, so the process the script started IS the
    app) and by CLASS (the compositor shows the app under the name of its own
    executable: class=j4rv15). The title is never used to identify it.

    These tests use FAKE windows: the decoy is a browser carrying the app's
    name in its title, and it must never be picked.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location(
    "j4rv15_validate_wayland", ROOT / "tools/validate_wayland.py")
vw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vw)

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# THE DECOY, AND THE REAL THING
DECOY = {
    "address": "0x1", "class": "chromium", "title":
        "B0yZ4kr14/J4RV15: Fork de Mark LX (FatihMakes/Mark-LVII) por "
        "B0yZ4kr14 — o assistente de voz que ouve, ve, fala e controla o "
        "computador. - Chromium",
    "pid": 1127786, "left": 1283, "top": 57, "width": 1914, "height": 1020,
    "floating": False, "workspace": "1",
}
REAL = {
    "address": "0x2", "class": "j4rv15", "title": "JARVIS — J4RV15",
    "pid": 1978868, "left": 2245, "top": 27, "width": 944, "height": 1042,
    "floating": False, "workspace": "1",
}
OTHER = {
    "address": "0x3", "class": "org.xfce.mousepad", "title":
        "*~/Documents/Odonto.md - Mousepad",
    "pid": 952718, "left": 1291, "top": 27, "width": 1898, "height": 1042,
    "floating": False, "workspace": "1",
}

real_windows = vw.wayland.windows
try:
    # ── THE DECOY IS NEVER THE APP ──────────────────────────────────────────
    vw.wayland.windows = lambda: [dict(DECOY), dict(OTHER)]
    check("a browser carrying the app's name in its title is not the app",
          vw._app_window() is None,
          f"picked {vw._app_window()}")
    check("and a pid that is not the app's does not fall back to the title",
          (vw._app_window(pid=OTHER["pid"]) or {}).get("class") != "chromium")

    # ── THE REAL APP IS FOUND ───────────────────────────────────────────────
    vw.wayland.windows = lambda: [dict(DECOY), dict(REAL), dict(OTHER)]
    found = vw._app_window()
    check("the app's window is found by its class", found is not None)
    check("and it is the right one",
          found is not None and found["class"] == "j4rv15",
          f"picked {found}")

    # ── THE PID IS ENOUGH ON ITS OWN ───────────────────────────────────────
    vw.wayland.windows = lambda: [dict(DECOY), dict(OTHER)]
    check("a window of the process we started is found by its pid",
          vw._app_window(pid=OTHER["pid"]) is not None)
    check("the decoy is still not picked by that path",
          vw._app_window(pid=OTHER["pid"])["class"] != "chromium")

    # ── A REPORT THAT SAYS "NOT FOUND" SAYS WHAT IT SAW ────────────────────
    vw.wayland.windows = lambda: [dict(DECOY), dict(OTHER)]
    classes = vw._window_classes()
    check("the report names the classes the compositor has",
          "chromium" in classes and "org.xfce.mousepad" in classes, classes)

    # ── THE TITLE IS NEVER THE IDENTIFIER ───────────────────────────────────
    source = (ROOT / "tools/validate_wayland.py").read_text(encoding="utf-8")
    check("the code does not match the app by title any more",
          '"J4RV15" in title' not in source and '"JARVIS" in title' not in source)
    check("it matches by pid and by class",
          "APP_CLASS" in source and "_app_window" in source)
finally:
    vw.wayland.windows = real_windows

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
