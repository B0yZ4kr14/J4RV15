"""Tests for the mask over the assistant's own windows - run: python core/_mask_tests.py

WHAT THIS IS FOR
    The assistant's window shows the goal, the plan and a running log of what
    it believes it did. A model asked "was this done" that can READ that log
    is being asked a leading question — the answer is already written on the
    screen, in the assistant's own words, saying "done".

    So a picture sent to a model has the assistant's own windows painted over.
    The functions that know where those windows are have been in the project
    since the first commit — `own_window_rects()` and `own_visible_regions()`
    — and NOTHING painted anything. The docstrings described a behaviour that
    did not exist, and on Wayland the functions did not even find the window:
    they went through Xlib, and the assistant's window is a NATIVE Wayland
    one, so it was not an X client and was not in the list.

    Measured on this desktop (2026-12-04): with the assistant running,
    `own_window_rects()` returned [] and `own_visible_regions()` returned [].

THE RULE THIS FILE HOLDS
    1. The picture that goes to a MODEL is masked. The picture the USER asks
       for is not: "take a screenshot" is a request for what is on the
       screen, and hiding a corner of it would be a lie.
    2. The mask is drawn where the assistant's window is VISIBLE. Painting
       the whole rectangle when something else is on top of it hid the middle
       of a web page once, and the model scrolled for a dozen steps looking
       for a comment field that was under the paint.
    3. On Wayland, "what is on top" cannot be read from the compositor — the
       client list is in creation order, not stacking order — so it is
       approximated from the one thing the compositor does say, and the
       approximation errs towards PAINTING: leaving the assistant's own log
       readable is the one failure this whole thing exists to prevent.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from core import screenview as S  # noqa: E402
from core import wayland as W  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


class patched:
    """Replace attributes on a module (or on this one) for the block."""

    def __init__(self, target, **changes):
        self.target = target
        self.changes = changes
        self.saved = {}

    def __enter__(self):
        for name, value in self.changes.items():
            self.saved[name] = getattr(self.target, name)
            setattr(self.target, name, value)
        return self

    def __exit__(self, *exc):
        for name, value in self.saved.items():
            setattr(self.target, name, value)
        return False


def picture(width=100, height=60, colour=(10, 20, 30)):
    import PIL.Image
    return PIL.Image.new("RGB", (width, height), colour)


# ── THE MASK IS DRAWN ──────────────────────────────────────────────────────
# The picture is 200x120 pixels of a monitor whose logical size is 100x60: the
# factor is 2, so one logical unit is two pixels.
SHOT = picture(200, 120)
MONITOR = {"left": 0, "top": 0, "width": 100, "height": 60}
REGION = (10, 5, 20, 10)          # logical: x 10..30, y 5..15

with patched(S, own_visible_regions=lambda *a, **k: [REGION]):
    painted = S.paint_own_windows(SHOT, MONITOR, 2.0)

check("the mask says how much it painted", painted == 1, str(painted))
check("the middle of the window is covered",
      SHOT.getpixel((40, 20)) == S.MASK_COLOUR, str(SHOT.getpixel((40, 20))))
check("the window's own edge is covered",
      SHOT.getpixel((20, 10)) == S.MASK_COLOUR, str(SHOT.getpixel((20, 10))))
check("what is outside the window is left alone",
      SHOT.getpixel((5, 5)) == (10, 20, 30), str(SHOT.getpixel((5, 5))))
check("what is beyond the window's right edge is left alone",
      SHOT.getpixel((70, 20)) == (10, 20, 30), str(SHOT.getpixel((70, 20))))

# The picture is of ONE output, and that output does not start at (0, 0).
OFFSCREEN = {"left": 1280, "top": 0, "width": 100, "height": 60}
SHOT2 = picture(200, 120)
with patched(S, own_visible_regions=lambda *a, **k: [(1290, 5, 20, 10)]):
    painted2 = S.paint_own_windows(SHOT2, OFFSCREEN, 2.0)
check("the output's corner is taken into account", painted2 == 1, str(painted2))
check("the window is covered where it really is",
      SHOT2.getpixel((40, 20)) == S.MASK_COLOUR, str(SHOT2.getpixel((40, 20))))
check("the same window on the first output is not painted",
      SHOT2.getpixel((100, 20)) == (10, 20, 30), str(SHOT2.getpixel((100, 20))))

# A window that is not in this picture at all is not painted.
SHOT3 = picture(200, 120)
with patched(S, own_visible_regions=lambda *a, **k: [(9000, 9000, 20, 10)]):
    painted3 = S.paint_own_windows(SHOT3, MONITOR, 2.0)
check("a window outside the picture paints nothing", painted3 == 0, str(painted3))
check("and the picture is untouched", SHOT3.getpixel((10, 10)) == (10, 20, 30))

# ── THE MASKED PICTURE ─────────────────────────────────────────────────────
SEEN = {}


def fake_capture(monitor=None):
    SEEN["monitor"] = monitor
    return picture(200, 120), dict(MONITOR), 2.0


with patched(S, capture=fake_capture,
             own_visible_regions=lambda *a, **k: [REGION]):
    image, monitor, px = S.masked_capture()

check("the masked capture returns a picture", image is not None)
check("the masked capture paints the assistant's window",
      image.getpixel((40, 20)) == S.MASK_COLOUR, str(image.getpixel((40, 20))))
check("the masked capture keeps the rest of the picture",
      image.getpixel((5, 5)) == (10, 20, 30))

# A capture that fails must not take the caller down.
with patched(S, capture=lambda monitor=None: (_ for _ in ()).throw(RuntimeError("no screen")),
             own_visible_regions=lambda *a, **k: [REGION]):
    try:
        S.masked_capture()
        ok = False
    except RuntimeError:
        ok = True
check("the masked capture lets a capture failure through", ok)

# ── WHO GETS THE MASKED PICTURE ───────────────────────────────────────────
cc = Path(__file__).resolve().parent.parent / "actions" / "computer_control.py"
sp = Path(__file__).resolve().parent.parent / "actions" / "screen_processor.py"
cc_text = cc.read_text(encoding="utf-8")
sp_text = sp.read_text(encoding="utf-8")

check("the vision path asks for the masked picture",
      "masked_capture" in cc_text,
      "the picture the model reads must have the assistant's window painted over")
check("the screenshot the user asks for is NOT masked",
      cc_text.count("masked_capture") == 1,
      "only the picture that goes to the model is masked")
check("the screen processor asks for the masked picture",
      "masked_capture" in sp_text,
      "the picture the model reads must have the assistant's window painted over")

# The third path: the plugin that reads a diagram off the screen and sends
# it to the model. And its ORIGIN — Plugins_Extras/, because a fix made
# only in plugins/ is deleted by the next installation.
for where in (Path(__file__).resolve().parent.parent / "plugins" / "build_guide.py",
               Path(__file__).resolve().parent.parent / "Plugins_Extras" /
               "Build Diagram" / "build_guide.py"):
    text = where.read_text(encoding="utf-8")
    check(f"the diagram plugin asks for the masked picture: {where.name}",
          "masked_capture" in text,
          "the picture the model reads must have the assistant's window painted over")
    check(f"the diagram plugin takes no raw capture: {where.name}",
          "screenview.capture()" not in text)

# ── THE WAYLAND WINDOW IS FOUND ───────────────────────────────────────────
# The window is a NATIVE Wayland one: it is not an X client, so the Xlib
# path cannot see it. This is the measurement that started all of it.
ME = os.getpid()
CLIENTS = [
    {"address": "0xa", "class": "brave-browser", "pid": 111, "left": 1291,
     "top": 27, "width": 1898, "height": 1042, "workspace": "12", "monitor": 1},
    {"address": "0xb", "class": "j4rv15", "pid": ME, "left": 11, "top": 27,
     "width": 1258, "height": 682, "workspace": "1", "monitor": 0},
]


def fake_windows():
    return [dict(c) for c in CLIENTS]


def fake_active():
    return {"address": "0xb", "class": "j4rv15", "pid": ME, "left": 11,
            "top": 27, "width": 1258, "height": 682}


# EACH OUTPUT HAS ITS OWN ACTIVE WORKSPACE. Measured on this desktop: the
# eDP-1 showed workspace 1 — where the assistant's window was — while the
# FOCUSED HDMI-A-1 showed workspace 14. A window is on the screen when it
# is on ITS output's active workspace, so the answer has to be per output.
def fake_workspaces():
    return {0: {"id": 1, "name": "1", "monitor": "eDP-1"},
            1: {"id": 14, "name": "14", "monitor": "HDMI-A-1"}}


with patched(S, _WAYLAND_BACKEND=True, _OS="linux"), \
        patched(W, windows=fake_windows, active_window=fake_active,
                active_workspaces=fake_workspaces):
    rects = S.own_window_rects()

check("the assistant's own Wayland window is found",
      rects == [(11, 27, 1258, 682)], str(rects))
check("the window is found even when the FOCUSED output shows another workspace",
      rects == [(11, 27, 1258, 682)],
      "the answer is per output, not per focused output")


# THE OTHER WAY ROUND, WHICH IS THE ONE THAT PROVES IT. The FOCUSED output
# shows the window's own workspace, and the window's OWN output shows another
# one. A global answer — the focused output's workspace — would paint the
# window here; the per-output answer must not.
def fake_workspaces_global():
    return {0: {"id": 12, "name": "12", "monitor": "eDP-1"},
            1: {"id": 1, "name": "1", "monitor": "HDMI-A-1"}}


with patched(S, _WAYLAND_BACKEND=True, _OS="linux"), \
        patched(W, windows=fake_windows, active_window=fake_active,
                active_workspaces=fake_workspaces_global):
    rects_global = S.own_window_rects()
check("the focused output's workspace does not decide it",
      rects_global == [], str(rects_global))

# Another application's window is not ours.
with patched(S, _WAYLAND_BACKEND=True, _OS="linux"), \
        patched(W, windows=fake_windows, active_window=fake_active,
                active_workspaces=fake_workspaces):
    regions = S.own_visible_regions()
check("the visible region of the Wayland window is found",
      bool(regions), str(regions))
for left, top, width, height in regions:
    check("the region is inside the assistant's window",
          left >= 11 and top >= 27
          and left + width <= 11 + 1258 and top + height <= 27 + 682,
          str((left, top, width, height)))

# A window on another workspace is not on the screen: painting it would put
# a grey box where the user is working.
def fake_workspaces_other():
    """The eDP-1 is showing another workspace now."""
    return {0: {"id": 12, "name": "12", "monitor": "eDP-1"},
            1: {"id": 14, "name": "14", "monitor": "HDMI-A-1"}}


with patched(S, _WAYLAND_BACKEND=True, _OS="linux"), \
        patched(W, windows=fake_windows, active_window=fake_active,
                active_workspaces=fake_workspaces_other):
    rects_other = S.own_window_rects()
check("a window on another workspace is not painted",
      rects_other == [], str(rects_other))

# ── WHAT IS IN FRONT ───────────────────────────────────────────────────────
# The assistant's window is behind the focused one: the part the focused
# window covers is the focused window's, and the model must see it.
#
# The rule the grid uses is the CENTRE of the cell — the same rule the X11
# path has always used — so a cell that straddles the edge is painted. What
# must not happen is a cell whose centre is under the focused window being
# painted: that would hide the window the user is actually looking at.
FRONT = {"left": 0, "top": 0, "width": 300, "height": 300}


def clients_with_a_window_in_front():
    out = [dict(c) for c in CLIENTS]
    out.insert(0, {"address": "0xc", "class": "foot", "pid": 222,
                   "left": FRONT["left"], "top": FRONT["top"],
                   "width": FRONT["width"], "height": FRONT["height"],
                   "workspace": {"id": 1, "name": "1"}})
    return out


def active_is_the_other_window():
    return {"address": "0xc", "class": "foot", "pid": 222,
            "left": FRONT["left"], "top": FRONT["top"],
            "width": FRONT["width"], "height": FRONT["height"]}


with patched(S, _WAYLAND_BACKEND=True, _OS="linux"), \
        patched(W, windows=clients_with_a_window_in_front,
                active_window=active_is_the_other_window,
                active_workspaces=fake_workspaces):
    regions_front = S.own_visible_regions()


def _first_cell_centre(rect):
    """The centre of the FIRST cell of a run — the cell the grid asked about.

    The grid is 16 logical pixels wide and it asks about one point per cell,
    so this is the point the rule was applied to.
    """
    return rect[0] + 8, rect[1] + 8


covered = [r for r in regions_front
           if FRONT["left"] <= _first_cell_centre(r)[0] < FRONT["left"] + FRONT["width"]
           and FRONT["top"] <= _first_cell_centre(r)[1] < FRONT["top"] + FRONT["height"]]
check("the part another window is on top of is not painted",
      not covered, str(covered[:4]))
check("the rest of the assistant's window is still painted",
      bool(regions_front), str(regions_front[:4]))
check("the painted part starts BELOW the window in front",
      all(r[0] + 8 >= FRONT["left"] + FRONT["width"] or r[1] + 8 >= FRONT["top"] + FRONT["height"]
          for r in regions_front),
      str(regions_front[:4]))

# ── THE MASK IS NOT A SECRET ──────────────────────────────────────────────
# The colour is grey: the model must be able to see that something is there,
# and must not be able to read what was written under it.
check("the mask colour is a plain grey", S.MASK_COLOUR == (128, 128, 128),
      str(S.MASK_COLOUR))


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
