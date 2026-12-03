"""Tests for core/appidentity.py - run: python core/_appidentity_tests.py

This module decides what may be closed on this machine. It is the one place
where a wrong answer loses something the user cannot get back: the assistant
closing ITSELF, or a helper it drives, while the user meant an application.

Two things have to hold at once:

  * the assistant's own body, the launcher that owns it and the helpers it
    drives are never a target;
  * an application the assistant OPENED at the user's request IS a target —
    "open the editor" and then "close the editor" are two ordinary requests,
    and refusing the second one with "that process belongs to the assistant"
    is nonsense to the person hearing it.

The processes are real ones: a process tree cannot be written to /proc, so
the children are started here and their pids are what the code reads.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import appidentity  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def _child(seconds: int = 30) -> subprocess.Popen:
    """A process of our own: a child, and therefore in our tree.

    It is NOT a python: a child running the same executable as the assistant
    is protected by the executable rule whatever the registry says, and this
    test is about the registry. An application is another program.
    """
    return subprocess.Popen(["/bin/sleep", str(seconds)])


# ── THE LIST OF WHAT WE OPENED ──────────────────────────────────────────────
check("nothing is remembered at the start", not appidentity.opened_by_us(1))
appidentity.remember_opened(4242)
check("a remembered process is ours", appidentity.opened_by_us(4242))
check("another one is not", not appidentity.opened_by_us(4243))
check("a nonsense pid does not raise", appidentity.opened_by_us("x") is False)

# ── A PROCESS WE STARTED IS A DESCENDANT ────────────────────────────────────
child = _child()
try:
    time.sleep(0.3)
    check("the child is alive", child.poll() is None)
    check("the child is in our own tree", child.pid in appidentity.own_pids(),
          str(appidentity.own_pids()))

    # The search finds it either way: "running" is about IDENTITY, not
    # protection. What differs is the guard that ENDS the process.
    matches = appidentity.running("sleep")
    found = [m for m in matches if m.pid == child.pid]
    check("the child is found by name", bool(found), str([m.pid for m in found]))

    # A helper the assistant drives — a child it did not open — is refused.
    appidentity._OPENED_BY_US.discard(child.pid)
    gone, detail = appidentity.request_close(found[0])
    check("a helper is not closed", not gone, detail)
    check("and it says why", "assistant" in detail.lower(), detail)
    check("and it is still running", child.poll() is None)

    # An application the assistant OPENED for the user is a target.
    appidentity.remember_opened(child.pid)
    matches = appidentity.running("sleep")
    found = [m for m in matches if m.pid == child.pid]
    gone, detail = appidentity.request_close(found[0])
    check("an application we opened can be closed", gone, detail)
    time.sleep(0.3)
    check("and it is really gone", child.poll() is not None)
finally:
    child.kill()
    child.wait()

# ── THE GUARD THAT ENDS PROCESSES ───────────────────────────────────────────
class _Match:
    def __init__(self, pid: int, is_self: bool = False):
        self.pid = pid
        self.is_self = is_self
        self.name = "fake"
        self.score = 1
        self.label = "fake"
        self.titles: list[str] = []


# A process that does not exist: the guard must not pretend it closed it.
gone, detail = appidentity.request_close(_Match(999999999))
check("a process that is not there is not closed", not gone, detail)
check("and it says so", "already exited" in detail or "nothing was done" in detail,
      detail)

# ── THE ASSISTANT IS STILL UNTOUCHABLE ──────────────────────────────────────
check("this process is in our own tree", __import__("os").getpid() in appidentity.own_pids())
gone, detail = appidentity.request_close(_Match(__import__("os").getpid()))
check("the assistant is never closed", not gone, detail)
check("and it says why", "assistant" in detail.lower(), detail)

# ── THE COMPOSITOR'S OWN WINDOWS ─────────────────────────────────────────────
# On a Wayland session the compositor owns the windows, and the X11 tools
# (xdotool, wmctrl) cannot see a native Wayland window at all. These checks
# cover the lookup that replaced them: the window of a process, found by its
# pid, and — when the window belongs to a CHILD of that process — by its class.
from core import wayland  # noqa: E402

_real_windows = wayland.windows
_real_active = wayland.active_window
_real_focus = wayland.focus_window
_real_active_session = wayland.active
_real_have_tools = wayland.have_wayland_tools

_FAKE = [
    {"address": "0xaaa", "class": "org.xfce.mousepad", "title": "notes",
     "pid": 111, "left": 0, "top": 0, "width": 10, "height": 10},
    {"address": "0xbbb", "class": "foot", "title": "terminal", "pid": 222,
     "left": 0, "top": 0, "width": 10, "height": 10},
]


class _WaylandMatch:
    def __init__(self, pid: int, label: str):
        self.pid = pid
        self.label = label
        self.name = label
        self.score = 100
        self.is_self = False
        self.titles: list[str] = []


try:
    wayland.windows = lambda: list(_FAKE)
    wayland.active = lambda: True
    wayland.have_wayland_tools = lambda: True

    by_pid = appidentity._wayland_window_for(_WaylandMatch(111, "mousepad"))
    check("the window of a process is found by its pid",
          by_pid.get("address") == "0xaaa", str(by_pid))

    # The window belongs to a CHILD of the process we matched: the pid does
    # not match anything, but the class still answers to the name.
    by_class = appidentity._wayland_window_for(_WaylandMatch(999, "mousepad"))
    check("and by its class when the pid belongs to a child",
          by_class.get("address") == "0xaaa", str(by_class))

    check("a process with no window gets none",
          not appidentity._wayland_window_for(_WaylandMatch(999, "nothinghere")))

    # Focusing: the request must be ACCEPTED and then CONFIRMED. A compositor
    # that takes the request but leaves another window in front has not
    # focused anything, and the caller has to hear about that.
    wayland.focus_window = lambda address: True
    wayland.active_window = lambda: dict(_FAKE[0])
    check("the window comes to the front", appidentity._wayland_focus(_WaylandMatch(111, "mousepad")))

    wayland.active_window = lambda: dict(_FAKE[1])
    check("a request that leaves another window in front is not a success",
          not appidentity._wayland_focus(_WaylandMatch(111, "mousepad")))

    wayland.focus_window = lambda address: False
    wayland.active_window = lambda: dict(_FAKE[0])
    check("a refused request is not a success",
          not appidentity._wayland_focus(_WaylandMatch(111, "mousepad")))

    wayland.have_wayland_tools = lambda: False
    check("a session without the compositor's tools is not a crash",
          not appidentity._wayland_focus(_WaylandMatch(111, "mousepad")))
    wayland.have_wayland_tools = lambda: True

    wayland.active = lambda: False
    check("a session that is not Wayland is not a crash",
          not appidentity._wayland_focus(_WaylandMatch(111, "mousepad")))
finally:
    wayland.windows = _real_windows
    wayland.active_window = _real_active
    wayland.focus_window = _real_focus
    wayland.active = _real_active_session
    wayland.have_wayland_tools = _real_have_tools

# ── THE FILE ITSELF SAYS WHAT IT DOES ───────────────────────────────────────
source = Path(appidentity.__file__).read_text(encoding="utf-8")
check("the registry is explained", "opened" in source.lower())
check("the guard asks the registry", "opened_by_us" in source)

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
