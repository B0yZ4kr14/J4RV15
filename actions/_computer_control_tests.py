"""Tests for actions/computer_control.py - run: python actions/_computer_control_tests.py

This module drives the computer, so the tests do not drive one: the input
layer, the compositor's clipboard and the vision model are replaced by fakes
that answer the way the real ones do.

WHAT IS CHECKED, AND WHY IT IS WORTH CHECKING
    Five things went wrong that a syntax check cannot see and that the code
    reads perfectly well:

    * a clipboard write that waited five seconds for a pipe that never
      closed, and then reported failure although the text was there;
    * a click that screenact had REFUSED being reported to the model as a
      click that happened;
    * coordinates that come back from the model in the picture's pixels and
      were used in the mouse's — the same numbers only on an unscaled
      display;
    * a field that was not emptied although the tool said "Smart-typed";
    * a scroll that reported the amount that was asked for rather than the
      amount that was scrolled.

    Each of those is a false success, and a false success is the one thing
    this project is built to end.
"""
from __future__ import annotations

import contextlib
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import computer_control as CC  # noqa: E402
# THESE TWO ARE IMPORTED FOR THEIR SIDE EFFECT
#     `patched_others` replaces an attribute on a module that has to be in
#     sys.modules already, and `core.screenview` is only imported INSIDE the
#     functions that use it. Importing it here is what puts it there.
#     The names are never used, so a lint that flags "imported but unused"
#     wants this line gone — and the test then fails with a KeyError.
from core import gemini, screenview  # noqa: E402, F401

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


@contextlib.contextmanager
def patched(**changes):
    """Replace names on the module under test, and put them back afterwards."""
    saved = {name: getattr(CC, name) for name in changes}
    for name, value in changes.items():
        setattr(CC, name, value)
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(CC, name, value)


@contextlib.contextmanager
def patched_others(**changes):
    """Replace attributes on other modules (screenview.capture, gemini.call...)."""
    saved = []
    for dotted, value in changes.items():
        module_name, _, attr = dotted.rpartition(".")
        module = sys.modules[module_name]
        saved.append((module, attr, getattr(module, attr)))
        setattr(module, attr, value)
    try:
        yield
    finally:
        for module, attr, value in saved:
            setattr(module, attr, value)


# ── a fake machine ─────────────────────────────────────────────────────────
class _Result:
    """What screenact answers with: ok, and what went wrong when it did not."""

    def __init__(self, ok, error="", detail=""):
        self.ok = ok
        self.error = error
        self.detail = detail


class FakeAct:
    """The input layer, with every call recorded."""

    def __init__(self, click_ok=True, press_ok=True, type_ok=True):
        self.calls = []
        self.click_ok = click_ok
        self.press_ok = press_ok
        self.type_ok = type_ok

    def Point(self, x, y, origin="vision", label=""):
        return ("point", int(x), int(y), origin)

    def click(self, point, button="left", clicks=1, **kw):
        self.calls.append(("click", point, button, clicks))
        return _Result(self.click_ok, error="" if self.click_ok
                       else "that spot is on the assistant's own window")

    def press(self, keys, **kw):
        self.calls.append(("press", keys))
        return _Result(self.press_ok, error="" if self.press_ok
                       else "the assistant's own window has the keyboard")

    def type_text(self, text, **kw):
        self.calls.append(("type_text", text, kw))
        return _Result(self.type_ok)

    def scroll(self, direction, amount, **kw):
        self.calls.append(("scroll", direction, amount))
        return _Result(True)

    def hover(self, point):
        self.calls.append(("hover", point))
        return _Result(True)

    def drag(self, start, end, **kw):
        self.calls.append(("drag", start, end))
        return _Result(True)

    def pressed(self):
        return [c[1] for c in self.calls if c[0] == "press"]

    def kinds(self):
        return [c[0] for c in self.calls]


class FakeShutil:
    """shutil, with a say in which tools this machine has."""

    def __init__(self, tools=("wl-copy", "wl-paste")):
        self.tools = set(tools)

    def which(self, name):
        return f"/usr/bin/{name}" if name in self.tools else None


class FakePopen:
    """wl-copy, which forks into the background and keeps the pipes it inherited.

    A captured stdout therefore never reaches EOF for it, and the call has to
    be made with no pipes at all. A fake that refuses to be given one is the
    point of this test: the hang was silent, and it cost five seconds on
    every single paste.
    """

    instances: list = []

    def __init__(self, cmd, stdin=None, stdout=None, stderr=None, **kw):
        if stdout is not None or stderr is not None:
            raise AssertionError(
                "wl-copy must not be given pipes: it forks and keeps them, "
                "so the write waits for the timeout")
        FakePopen.instances.append(self)
        self.cmd = cmd
        self.stdin = stdin
        self.returncode = 0
        self.written = b""
        self.killed = False

    def communicate(self, input=None, timeout=None):
        self.written = input or b""
        return (self.written, None)

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return self.returncode


class FakeSubprocess:
    """subprocess, with the parts a clipboard write needs."""

    PIPE = subprocess.PIPE
    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, popen_class=FakePopen):
        self.popen_class = popen_class
        self.calls = []

    def Popen(self, cmd, **kw):
        self.calls.append(("Popen", list(cmd), kw))
        return self.popen_class(cmd, **kw)

    def run(self, cmd, **kw):
        self.calls.append(("run", list(cmd), kw))
        raise AssertionError(
            "a captured pipe is what made the clipboard write hang")


# ── the clipboard write ────────────────────────────────────────────────────
FakePopen.instances = []
fake_sub = FakeSubprocess()
with patched(_wayland_session=lambda: True,
             shutil=FakeShutil(),
             subprocess=fake_sub,
             _require_pyperclip=lambda: False):
    wrote = CC._clipboard_write("hello")

check("the clipboard write succeeds", wrote is True)
check("wl-copy is started once", len(FakePopen.instances) == 1)
check("wl-copy is started with no pipes",
      all(kw.get("stdout") is None and kw.get("stderr") is None
          for _, _, kw in fake_sub.calls if _ == "Popen"))
check("the text reaches wl-copy",
      bool(FakePopen.instances) and FakePopen.instances[0].written == b"hello")
check("nothing was captured",
      all(call[0] != "run" for call in fake_sub.calls), str(fake_sub.calls))

# The write must not touch the user's clipboard when wl-copy is missing.
FakePopen.instances = []
with patched(_wayland_session=lambda: True,
             shutil=FakeShutil(tools=()),
             subprocess=FakeSubprocess(),
             _require_pyperclip=lambda: False):
    wrote = CC._clipboard_write("hello")
check("without wl-copy there is no write", wrote is False)

# And the read side is still a plain wl-paste.
class _PasteProc:
    returncode = 0
    stdout = b"on the clipboard"


class PasteSubprocess(FakeSubprocess):
    def run(self, cmd, **kw):
        self.calls.append(("run", list(cmd), kw))
        return _PasteProc()


with patched(_wayland_session=lambda: True,
             shutil=FakeShutil(),
             subprocess=PasteSubprocess(),
             _require_pyperclip=lambda: False):
    read = CC._clipboard_read()
check("the clipboard is read with wl-paste", read == "on the clipboard", read)


# ── a click that was refused ───────────────────────────────────────────────
refused = FakeAct(click_ok=False)
with patched(_act=lambda: refused, _screen_find=lambda description: (100, 200)):
    said = CC.computer_control({"action": "screen_click",
                                "description": "the send button"})
check("a refused click is not reported as a click", "Clicked" not in said, said)
check("the refusal is reported", "did not happen" in said, said)

done_act = FakeAct()
with patched(_act=lambda: done_act, _screen_find=lambda description: (100, 200)):
    said = CC.computer_control({"action": "screen_click",
                                "description": "the send button"})
check("a click that happened is reported", said.startswith("Clicked"), said)

with patched(_act=lambda: FakeAct(), _screen_find=lambda description: None):
    said = CC.computer_control({"action": "screen_click",
                                "description": "the send button"})
check("an element that was not found says so", "not found" in said, said)

# The plain click actions say what happened, too.
with patched(_act=lambda: FakeAct(click_ok=False)):
    said = CC.computer_control({"action": "click", "x": 10, "y": 20})
check("a refused click says so", "did not happen" in said, said)


# ── the two coordinate spaces ──────────────────────────────────────────────
import PIL.Image  # noqa: E402

# A picture twice the size of the logical screen: the display is scaled 2.
PICTURE = PIL.Image.new("RGB", (400, 200), (12, 12, 12))
MONITOR = {"left": 0, "top": 0, "width": 200, "height": 100}
FACTOR = 2.0
seen = []


class FakeResponse:
    def __init__(self, text):
        self.text = text


def fake_call(parts, tier=None, timeout_ms=None):
    seen.append(parts)
    return FakeResponse("300, 150")


def fake_capture(monitor=None):
    return PICTURE, dict(MONITOR), FACTOR


# The mask is switched off here: it would ask the compositor for the real
# windows of this desktop, and a test must not depend on what is on the
# screen. The mask has its own suite (core/_mask_tests.py).
with patched_others(**{"core.screenview.capture": fake_capture,
                       "core.screenview.own_visible_regions":
                           lambda *a, **k: [],
                       "core.gemini.call": fake_call}):
    with patched(_get_api_key=lambda: "test-key-not-a-real-one"):
        coords = CC._screen_find("the send button")
    w, h, png, px, origin = CC._screen_png()

check("the coordinates come back in mouse units", coords == (150, 75), str(coords))
prompt = seen[0][1] if seen and len(seen[0]) > 1 else ""
check("the prompt names the picture's real size", "400×200" in prompt, prompt[:140])
check("the prompt does not name the logical size", "200×100" not in prompt,
      prompt[:140])

# THE SECOND MONITOR IS NOT AT x=0
#     A picture is of ONE output, and the mouse is driven in the whole
#     desktop's space. On a second monitor that output does not start at
#     (0, 0) — on this desktop it starts at x=1280 — so a point that forgets
#     the corner lands on the FIRST monitor, 1280 pixels to the left of the
#     thing that was found. Measured here: every click through the vision
#     path missed by exactly the width of the first monitor.
OFFSCREEN = {"left": 1280, "top": 0, "width": 200, "height": 100}
seen.clear()
with patched_others(**{"core.screenview.capture":
                       lambda monitor=None: (PICTURE, dict(OFFSCREEN), FACTOR),
                       "core.screenview.own_visible_regions":
                           lambda *a, **k: [],
                       "core.gemini.call": fake_call}):
    with patched(_get_api_key=lambda: "test-key-not-a-real-one"):
        coords = CC._screen_find("the send button")
check("the output's corner is added to the point",
      coords == (1280 + 150, 75), str(coords))

# On an unscaled display the factor is one and nothing changes.
seen.clear()
with patched_others(**{"core.screenview.capture":
                       lambda monitor=None: (PICTURE, dict(MONITOR), 1.0),
                       "core.screenview.own_visible_regions":
                           lambda *a, **k: [],
                       "core.gemini.call": fake_call}):
    with patched(_get_api_key=lambda: "test-key-not-a-real-one"):
        coords = CC._screen_find("the send button")
check("an unscaled display keeps the coordinates",
      coords == (300, 150), str(coords))

check("the picture comes back with its factor", px == FACTOR, str(px))
check("the picture is the one that was captured", bool(png))


# ── a field that was emptied ───────────────────────────────────────────────
act = FakeAct()
with patched(_act=lambda: act):
    said = CC._smart_type("hello", clear_first=True)
pressed = act.pressed()
check("the field is emptied first",
      any(p.endswith("+a") for p in pressed) and "delete" in pressed,
      str(pressed))
check("the text is typed after the clear",
      act.kinds()[:3] == ["press", "press", "type_text"], str(act.calls))
check("a clean replace says so", said.startswith("Smart-typed: hello"), said)

act = FakeAct(press_ok=False)
with patched(_act=lambda: act):
    said = CC._smart_type("hello", clear_first=True)
check("a field that was not cleared is said so",
      "could not be cleared" in said, said)

act = FakeAct()
with patched(_act=lambda: act):
    said = CC._smart_type("hello", clear_first=False)
check("without clear_first nothing is emptied",
      act.pressed() == [], str(act.pressed()))


# ── the amount that was scrolled ───────────────────────────────────────────
act = FakeAct()
with patched(_act=lambda: act):
    said = CC._scroll("down", 60)
check("the amount scrolled is the one reported", "×20" in said, said)
check("the wheel was turned as many times as reported",
      ("scroll", "down", 20) in act.calls, str(act.calls))

act = FakeAct()
with patched(_act=lambda: act):
    said = CC._scroll("up", 5)
check("a small scroll is reported as asked", "×5" in said, said)


# ── the tool still declares itself ──────────────────────────────────────────
check("the tool declares its name", CC.TOOL.get("name") == "computer_control")
check("the handler is the dispatcher",
      CC.TOOL.get("handler") is CC.computer_control)


print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
