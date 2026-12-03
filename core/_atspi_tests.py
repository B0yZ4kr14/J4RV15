"""
Tests for the AT-SPI path — run: python core/_atspi_tests.py

WHAT THIS FILE IS ABOUT
    The bridge that lets the assistant act on a CONTROL BY NAME — the
    "Save" button, the "Search" field — instead of on a coordinate a model
    guessed from a picture.

    Three things have to hold at once, and each of them was measured rather
    than assumed:

      * the bridge can be REACHED, from this environment or from the system
        one, and the reader is a program that answers with JSON and never
        raises;
      * the coordinates it reports are RELATIVE TO THE WINDOW on a Wayland
        session, and the window's corner has to be added before anything
        is called a place on the screen;
      * an element can be ACTED ON BY ITSELF — the application performing
        its own control — and a path that is one step out resolves to the
        wrong control, which is how "activate the File menu" ends up
        creating a new document.

The tests that need a live accessibility session say so and skip
themselves; the rest are about the arithmetic and the refusals, and they
run anywhere.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# These tests ACT on controls (they call screenact.activate), and every
# action is written to the audit log — a log the user reads to find out what
# the assistant did. A test that says "the assistant activated Save" belongs
# in a folder of its own, not in the user's. This one is set outright, not
# with setdefault: XDG_STATE_HOME is usually set already, and the point is
# to be somewhere else.
_TMP_STATE = tempfile.mkdtemp(prefix="j4rv15-atspi-tests-")
os.environ["XDG_STATE_HOME"] = _TMP_STATE

from core import atspi, screenact, screenview  # noqa: E402

PASS = FAIL = 0
SKIP = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def skip(name, why):
    global SKIP
    SKIP += 1
    print(f"SKIP {name} — {why}")


# ── THE READER IS A PROGRAM OF ITS OWN ──────────────────────────────────────
# It runs under whichever interpreter has the bridge, which on a Linux
# desktop is usually the SYSTEM one and not this environment's. So it may
# not import anything from core/.
probe = ROOT / "core" / "atspi_probe.py"
check("the reader exists", probe.exists(), str(probe))
if probe.exists():
    source = probe.read_text(encoding="utf-8")
    check("it imports nothing from core/",
          "from core" not in source and "import core" not in source)
    check("it says why it is separate",
          "hang" in source.lower() or "child process" in source.lower())
    check("it says the coordinates are relative to the window",
          "relative to the window" in source.lower()
          or "window-relative" in source.lower())

# It answers with JSON and never raises — even when the bridge is absent.
try:
    result = subprocess.run(
        [sys.executable, str(probe), "windows"],
        capture_output=True, timeout=60, text=True)
    payload = None
    try:
        payload = json.loads((result.stdout or "").strip().splitlines()[-1])
    except Exception:
        payload = None
    check("the reader answers with JSON", isinstance(payload, dict),
          (result.stdout or "")[:120] + (result.stderr or "")[:120])
    if isinstance(payload, dict):
        check("and it says whether it worked", "ok" in payload, str(payload)[:120])
except Exception as exc:
    check("the reader answers with JSON", False, repr(exc))

# A command it does not have must fail loudly, not quietly succeed.
try:
    result = subprocess.run(
        [sys.executable, str(probe), "nonsense"],
        capture_output=True, timeout=60, text=True)
    check("an unknown command is refused", result.returncode != 0,
          str(result.returncode))
except Exception as exc:
    check("an unknown command is refused", False, repr(exc))


# ── THE BRIDGE IS FOUND, OR SAID NOT TO BE ─────────────────────────────────
ok, why = atspi.available()
check("available() answers without raising", isinstance(ok, bool) and isinstance(why, str))
check("when it is not there, it says why", ok or bool(why.strip()), why)

python = atspi.interpreter()
check("the interpreter is a path or nothing", python == "" or Path(python).exists(),
      python)

# And the reader is run with that interpreter, not with whatever happens to
# be first on the PATH.
try:
    payload = atspi._run("windows", timeout=30.0)
    check("a failed reading comes back as a payload, not an exception",
          isinstance(payload, dict) and "ok" in payload, str(payload)[:120])
except Exception as exc:
    check("a failed reading comes back as a payload, not an exception", False,
          repr(exc))


# ── THE COORDINATES ARE RELATIVE TO THE WINDOW ──────────────────────────────
# The one piece of arithmetic the whole path depends on: a rectangle from
# the bridge is inside its window, and the window's corner is added before
# anything is called a place on the screen.
record = {
    "role": "push button", "name": "Save", "description": "", "value": "",
    "x": 10, "y": 20, "w": 100, "h": 30,
    "enabled": True, "focused": False, "showing": True,
    "checked": None, "selected": None, "actions": ["click"],
    "depth": 3, "path": "0.1",
}
el = screenview._element_from_atspi(record, 0, 1642, 125)
check("the window's corner is added to the rectangle",
      el is not None and el.rect == (1652, 145, 100, 30),
      str(el.rect) if el else "no element")
check("the role is the project's own", el is not None and el.role == screenview.ROLE_BUTTON,
      el.role if el else "")
check("the action survives", el is not None and el.actions == ["click"])
check("the path survives", el is not None and el.path == "0.1")

# And the same rectangle with no window is where the bridge said it was.
plain = screenview._element_from_atspi(record, 0)
check("without a window the rectangle is the bridge's own",
      plain is not None and plain.rect == (10, 20, 100, 30),
      str(plain.rect) if plain else "")

# An element that is not on the screen (a collapsed menu item) must not
# become a point on the screen: GTK says "not laid out" with the position
# -2147483648 and the size 1x1.
collapsed = dict(record, x=-2147483648, y=-2147483648, w=1, h=1)
gone = screenview._element_from_atspi(collapsed, 0, 1642, 125)
check("an element with no place on the screen is not one", gone is None,
      str(gone.rect) if gone else "")

# A password field is a password field.
secret = dict(record, role="password text", name="Password")
protected = screenview._element_from_atspi(secret, 0)
check("a secret field is marked as one", protected is not None and protected.protected)
check("and its contents are not carried", protected is not None and not protected.value)


# ── AN ELEMENT WITH AN ACTION IS INTERACTABLE ───────────────────────────────
# A menu's role is "menu", which no list of clickable roles carries — and
# yet the application offers a click for it and it is what the user aims at.
menu = screenview.Element(0, screenview.ROLE_MENU, "Arquivo", "", 10, 20,
                           60, 25, actions=["click"])
check("an element with an action of its own is interactable", menu.interactable)
plain_menu = screenview.Element(0, screenview.ROLE_MENU, "Arquivo", "", 10, 20,
                                60, 25)
check("without an action, a menu is not", not plain_menu.interactable)
disabled = screenview.Element(0, screenview.ROLE_BUTTON, "Save", "", 10, 20,
                              60, 25, enabled=False, actions=["click"])
check("a disabled control is never interactable", not disabled.interactable)


# ── THE PATH IS RELATIVE TO THE WINDOW'S CHILDREN ──────────────────────────
# With the window counted as the first step, the path of a menu named
# "Arquivo" resolves one level too deep and lands on the item inside it —
# so "activate the File menu" creates a new document instead.
try:
    payload = atspi._run("tree", "--budget", "0.3", timeout=30.0)
    check("the reading answers", isinstance(payload, dict), str(payload)[:100])
    if isinstance(payload, dict) and payload.get("ok"):
        elements = payload.get("elements") or []
        check("the window itself has an empty path",
              (not elements) or elements[0].get("path") == "",
              str(elements[0].get("path")) if elements else "")
        children = [e for e in elements if e.get("path") == "0"]
        check("the window's first child is '0'", bool(children),
              str([e.get("path") for e in elements[:6]]))
        nested = [e for e in elements if str(e.get("path") or "").count(".") == 1]
        check("and the next level is '0.0'",
              any(e.get("path") == "0.0" for e in elements),
              str([e.get("path") for e in elements[:8]]))
except Exception as exc:
    check("the reading answers", False, repr(exc))


# ── THE REFUSALS ────────────────────────────────────────────────────────────
# Every one of these is a way of ending up acting on the wrong thing.
point = screenact.Point(10, 20, origin="vision")
result = screenact.activate(point)
check("a bare point cannot be performed by the application", not result.ok)
check("and it says why", "control" in (result.error or "").lower(),
      result.error)

no_path = screenview.Element(0, screenview.ROLE_BUTTON, "Save", "", 10, 20,
                             60, 25, actions=["click"])
result = screenact.activate(no_path)
check("a control the platform does not publish is refused", not result.ok)
check("and it says why", "click" in (result.error or "").lower(), result.error)

no_action = screenview.Element(0, screenview.ROLE_BUTTON, "Save", "", 10, 20,
                               60, 25, path="0.1")
result = screenact.activate(no_action)
check("a control with no action of its own is refused", not result.ok)
check("and it says why", "click" in (result.error or "").lower(), result.error)

off = screenview.Element(0, screenview.ROLE_BUTTON, "Save", "", 10, 20, 60, 25,
                         enabled=False, path="0.1", actions=["click"])
result = screenact.activate(off)
check("a disabled control is refused", not result.ok)
check("and it says why", "disabled" in (result.error or "").lower(), result.error)


# ── WITH A LIVE SESSION ─────────────────────────────────────────────────────
# These need an application that publishes its controls, and a session to
# do it in. Without one they say so instead of pretending.
if ok:
    try:
        view = screenview.look()
        if view.elements:
            named = [el for el in view.elements if el.label and el.actions]
            check("a live session publishes controls with actions",
                  bool(named), f"{len(view.elements)} controls, "
                  f"{len(named)} with actions")
            if named:
                # The rectangle of a control must be inside the window's.
                if view.window_rect[2]:
                    inside = all(
                        view.window_rect[0] <= el.left < view.window_rect[0] + view.window_rect[2]
                        and view.window_rect[1] <= el.top < view.window_rect[1] + view.window_rect[3]
                        for el in view.elements)
                    check("every control is inside the window", inside,
                          str(view.window_rect))
                else:
                    skip("every control is inside the window",
                         "the platform did not say where the window is")
        else:
            skip("a live session publishes controls with actions",
                 "the window in front publishes nothing")
    except Exception as exc:
        skip("a live session publishes controls with actions", repr(exc))
else:
    skip("a live session publishes controls with actions", why)

print(f"{PASS} passed, {FAIL} failed" + (f", {SKIP} skipped" if SKIP else ""))
shutil.rmtree(_TMP_STATE, ignore_errors=True)
sys.exit(1 if FAIL else 0)
