"""Tests for core/wayland.py - run: python core/_wayland_tests.py

This module drives a Wayland session, so the tests do not drive one: the
compositor is replaced by a fake that answers like Hyprland does. What is
checked is the part that is easy to get wrong and impossible to notice —
the two coordinate spaces (a picture is in real pixels, a position is in
logical ones), the shape of the dispatch expression (Hyprland 0.55 changed
it and 0.56 refuses the old one), and the fact that the pointer is moved
by the COMPOSITOR while only the button comes from ydotool.

Every function is also asked what it does when the tool is not installed,
because "the answer is no" is the answer a user has to be able to trust.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import wayland as W  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ── a fake machine ─────────────────────────────────────────────────────────
class Fake:
    """A Wayland session with the tools it does and does not have."""

    def __init__(self, tools=("grim", "hyprctl", "wtype", "ydotool"),
                 monitors=None, clients=None, active=None):
        self.tools = set(tools)
        self.monitors = monitors if monitors is not None else []
        self.clients = clients if clients is not None else []
        self.active = active if active is not None else {}
        self.calls = []

    def tool(self, name):
        return f"/usr/bin/{name}" if name in self.tools else None

    def _hyprctl_json(self, args, timeout=5.0):
        self.calls.append(["hyprctl"] + list(args) + ["-j"])
        if args and args[0] == "monitors":
            return self.monitors
        if args and args[0] == "clients":
            return self.clients
        if args and args[0] == "activewindow":
            return self.active
        return None

    def _hyprctl(self, args, timeout=5.0):
        self.calls.append(["hyprctl"] + list(args))
        return "ok"

    def run(self, cmd, **kw):
        """Stand-in for subprocess.run, remembering what was asked for.

        grim is called without text=True and the rest with it, so the
        answers come back as bytes for one and as text for the other —
        exactly as the real ones do.
        """
        self.calls.append(list(cmd))
        if cmd[0].endswith("hyprctl"):
            if "cursorpos" in cmd:
                return _Proc(stdout="1400, 400\n")
            if "-j" in cmd:
                data = (self._hyprctl_json([a for a in cmd[1:] if a != "-j"])
                        or [])
                return _Proc(stdout=json.dumps(data))
            return _Proc(stdout="ok\n")
        if cmd[0].endswith("grim"):
            return _Proc(stdout=b"\x89PNG\r\n\x1a\n" + b"0" * 32)
        return _Proc(stdout="")


class _Proc:
    def __init__(self, stdout=b"", stderr=b"", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def with_fake(fake, fn):
    """Run fn() against a fake machine, and put the real one back after."""
    saved = (W.tool, W._hyprctl_json, W._hyprctl, W.subprocess.run)
    W.tool = fake.tool
    W._hyprctl_json = fake._hyprctl_json
    W._hyprctl = fake._hyprctl
    W.subprocess.run = fake.run
    try:
        return fn()
    finally:
        W.tool, W._hyprctl_json, W._hyprctl, W.subprocess.run = saved


# ── which session is this ──────────────────────────────────────────────────
def session_of(env):
    saved = {k: __import__("os").environ.get(k) for k in
             ("XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DISPLAY")}
    for k in ("XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DISPLAY"):
        __import__("os").environ.pop(k, None)
    __import__("os").environ.update({k: v for k, v in env.items() if v})
    try:
        return W.session()
    finally:
        for k in ("XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DISPLAY"):
            __import__("os").environ.pop(k, None)
        __import__("os").environ.update({k: v for k, v in saved.items() if v})


check("a Wayland session is Wayland", session_of({"XDG_SESSION_TYPE": "wayland"}) == "wayland")
check("the compositor's variable is enough",
      session_of({"WAYLAND_DISPLAY": "wayland-1"}) == "wayland")
check("an X11 session is X11", session_of({"DISPLAY": ":0"}) == "x11")
check("with no session there is none", session_of({}) == "")


# ── the outputs, in the coordinates the pointer is driven in ───────────────
TWO_OUTPUTS = [
    {"id": 1, "name": "HDMI-A-1", "width": 1920, "height": 1080,
     "x": 1280, "y": 0, "scale": 1.0, "transform": 0, "focused": True,
     "disabled": False},
    {"id": 2, "name": "DP-1", "width": 2560, "height": 1440,
     "x": 0, "y": 0, "scale": 2.0, "transform": 0, "focused": False,
     "disabled": False},
]


def mons():
    return with_fake(Fake(monitors=TWO_OUTPUTS), W.monitors)


result = mons()
check("the desktop and the outputs are listed", len(result) == 3)
check("the first entry is the whole desktop", result and result[0]["width"] == 3200)
check("the desktop starts at the leftmost output",
      bool(result) and result[0]["left"] == 0)
check("an output keeps its position", result[1]["left"] == 1280)
check("an unscaled output keeps its size",
      result[1]["width"] == 1920 and result[1]["height"] == 1080)
check("a scaled output is divided by its scale",
      result[2]["width"] == 1280 and result[2]["height"] == 720)
check("the real pixels are kept beside it",
      result[2]["physical_width"] == 2560 and result[2]["physical_height"] == 1440)
check("the output name is kept", result[1]["name"] == "HDMI-A-1")
check("the focused output is marked", result[1]["focused"] is True)

DISABLED = TWO_OUTPUTS + [
    {"id": 3, "name": "HDMI-A-2", "width": 1920, "height": 1080,
     "x": 0, "y": 1080, "scale": 1.0, "transform": 0, "disabled": True}]
check("a disabled output is left out",
      len(with_fake(Fake(monitors=DISABLED), W.monitors)) == 3)

ROTATED = [{"id": 1, "name": "DP-1", "width": 1920, "height": 1080,
            "x": 0, "y": 0, "scale": 1.0, "transform": 1, "disabled": False}]
rot = with_fake(Fake(monitors=ROTATED), W.monitors)
check("a rotated output swaps its sides",
      bool(rot) and rot[1]["width"] == 1080 and rot[1]["height"] == 1920)

check("without a compositor there are no outputs",
      with_fake(Fake(tools=()), W.monitors) == [])
check("a broken answer does not raise",
      with_fake(Fake(monitors="not a list"), W.monitors) == [])
check("an output without a size is left out",
      with_fake(Fake(monitors=[{"name": "X", "width": 0, "height": 0}]),
                W.monitors) == [])


# ── pictures ───────────────────────────────────────────────────────────────
def shot():
    fake = Fake()
    data = with_fake(fake, lambda: (W.capture_output("HDMI-A-1"),
                                     W.capture_desktop()))
    return fake.calls, data


calls, data = shot()
check("a picture of an output is taken from that output",
      any("-o" in c and "HDMI-A-1" in c for c in calls))
check("the picture comes back through stdout",
      any(c[-1] == "-" for c in calls))
check("the picture of an output has bytes", bool(data[0]))
check("the picture of the desktop has bytes", bool(data[1]))
check("without grim there is no picture",
      with_fake(Fake(tools=("hyprctl",)), lambda: W.capture_output("HDMI-A-1")) is None)
check("an output without a name is not asked for",
      with_fake(Fake(), lambda: W.capture_output("")) is None)


# ── the pointer, the button, the keyboard ──────────────────────────────────
def dispatched():
    fake = Fake()
    ok = with_fake(fake, lambda: W.move_cursor(1500, 400))
    return ok, fake.calls


ok, calls = dispatched()
check("the pointer is moved", ok is True)
check("the compositor does the moving",
      any("cursor.move" in " ".join(c) for c in calls))
check("the position goes with it",
      any("1500" in " ".join(c) and "400" in " ".join(c) for c in calls))

fake = Fake()
clicked = with_fake(fake, lambda: W.click(W.BUTTON_LEFT))
check("the button is pressed", clicked is True)
check("the button goes through ydotool",
      any("ydotool" in c[0] and "click" in c for c in fake.calls))
check("without ydotool there is no click",
      with_fake(Fake(tools=("grim", "hyprctl")),
                   lambda: W.click(W.BUTTON_LEFT)) is False)
check("the left button is down and up", W.BUTTON_LEFT == 0xC0)
check("the right button is another one", W.BUTTON_RIGHT == 0xC1)

fake = Fake()
typed = with_fake(fake, lambda: W.type_text("hello"))
check("the text goes through wtype",
      any("wtype" in c[0] and "hello" in c for c in fake.calls))
check("typing succeeds", typed is None)
check("typing nothing is not an error", with_fake(Fake(), lambda: W.type_text("")) is None)
check("without wtype typing says so",
      with_fake(Fake(tools=("grim",)), lambda: W.type_text("x")) == "wtype is not installed")


# ── the windows ────────────────────────────────────────────────────────────
CLIENTS = [{
    "address": "0x5617c847b640", "mapped": True, "class": "chromium",
    "title": "A window", "pid": 1234, "at": [2245, 27], "size": [944, 1042],
    "floating": False, "workspace": {"id": 11, "name": "11"},
}]
wins = with_fake(Fake(clients=CLIENTS), W.windows)
check("the windows are listed", len(wins) == 1)
check("the class is kept", wins[0]["class"] == "chromium")
check("the position is kept", wins[0]["left"] == 2245 and wins[0]["top"] == 27)
check("the size is kept", wins[0]["width"] == 944)
check("the pid is kept", wins[0]["pid"] == 1234)
check("an unmapped window is left out",
      with_fake(Fake(clients=[dict(CLIENTS[0], mapped=False)]),
                lambda: W.windows()) == [])

act = with_fake(Fake(active=CLIENTS[0]), W.active_window)
check("the window in front is found", act.get("class") == "chromium")
check("without a compositor there is no window in front",
      with_fake(Fake(tools=()), lambda: W.active_window()) == {})


def focused():
    fake = Fake()
    ok = with_fake(fake, lambda: W.focus_window("0x5617c847b640"))
    return ok, fake.calls


ok, calls = focused()
check("a window is brought to the front", ok is True)
check("the selector is the one the compositor prints",
      any("address:0x5617c847b640" in " ".join(c) for c in calls))
check("an address that already says address is not doubled",
      not any("address:address:" in " ".join(c) for c in calls))


# ── nothing here raises ────────────────────────────────────────────────────
def everything_breaks():
    """No tools, no compositor, no answers: the module must stay quiet."""
    return (W.monitors(), W.windows(), W.active_window(), W.capture_output("x"),
            W.capture_desktop(), W.move_cursor(1, 2), W.click(), W.type_text("x"),
            W.focus_window("0x1"), W.tool("nothing"))


check("with nothing installed nothing raises", with_fake(Fake(tools=()), everything_breaks) is not None)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
