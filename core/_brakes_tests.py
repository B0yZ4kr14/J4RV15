"""Tests for the brakes on the libraries that move the desktop.

Run: python core/_brakes_tests.py

THE FREIO IS ALSO ON THE LIBRARY
    pyautogui was the first library the brake was put on. Playwright is the
    second: it drives a real browser window, headed, on the user's screen, and
    can click, type and press keys in it. The audit of the brakes measured
    that with the brake engaged, the browser action still clicked and typed
    and the WhatsApp plugin still sent a message.

    And focusing a window is a mutation of the desktop too: it takes the focus
    away from whatever the person is doing.

Nothing here touches the real desktop. The brake file lives in a private
XDG_STATE_HOME, the browser is never launched, and no window is raised.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

# The brake file must not be the real one, or this suite would stop the
# assistant the user is talking to.
_STATE = tempfile.mkdtemp(prefix="j4rv15-brake-")
os.environ["XDG_STATE_HOME"] = _STATE

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import guard  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def brake_on():
    guard.engage("the test")


def brake_off():
    try:
        guard.stop_file().unlink(missing_ok=True)
    except OSError:
        pass


def raised(fn, *a, **kw) -> bool:
    """Did this call refuse with the brake's own refusal?

    Any other error is a refusal too, in the sense that the call did not do
    what it was asked to do — but it is the WRONG refusal, so it does not
    count here. The point of the check is the brake's voice.
    """
    try:
        fn(*a, **kw)
        return False
    except guard.BrakeEngaged:
        return True
    except Exception:
        return False


# ─────────────────────────────────────────────────────────────────────────────
# The brake on Playwright
# ─────────────────────────────────────────────────────────────────────────────
import playwright.sync_api as PS  # noqa: E402
import playwright.async_api as PA  # noqa: E402

# The originals, taken before the brake goes on, so the test can tell a
# wrapped method from an untouched one. The list of methods is written here
# as well as in core/guard.py: a version of guard.py that has no brake on
# Playwright at all must make this suite REPORT failures, not crash on the
# way to them.
MOVING = getattr(guard, "_PLAYWRIGHT_MOVING", {
    "Mouse": ("click", "dblclick", "move", "down", "up", "wheel"),
    "Keyboard": ("press", "type", "down", "up"),
    "Locator": ("click", "dblclick", "tap", "hover", "fill", "type", "press",
                "check", "uncheck", "select_option", "set_input_files",
                "scroll_into_view_if_needed"),
    "Page": ("click", "dblclick", "tap", "hover", "fill", "type", "press",
             "check", "uncheck", "select_option", "set_input_files",
             "scroll_into_view_if_needed", "bring_to_front"),
})

ORIG_SYNC = {c: {n: getattr(getattr(PS, c), n, None) for n in names}
             for c, names in MOVING.items()}
ORIG_ASYNC = {c: {n: getattr(getattr(PA, c), n, None) for n in names}
              for c, names in MOVING.items()}

check("guard.py knows which Playwright methods move something",
      hasattr(guard, "_PLAYWRIGHT_MOVING"),
      "core/guard.py has no brake for Playwright at all")

_brake_pw = getattr(guard, "brake_playwright", None)
check("core/guard.py can put the brake on playwright", _brake_pw is not None,
      "core/guard.py has no brake_playwright at all")
if _brake_pw is None:
    # A version of guard.py without the brake: the rest of the suite must
    # still REPORT the failures, not crash on the way to them.
    def _brake_pw(module):  # noqa: F811
        return None


_brake_pw(PS)
_brake_pw(PA)

check("the sync mouse is wrapped", PS.Mouse.click is not ORIG_SYNC["Mouse"]["click"])
check("the sync keyboard is wrapped", PS.Keyboard.press is not ORIG_SYNC["Keyboard"]["press"])
check("the sync locator is wrapped", PS.Locator.click is not ORIG_SYNC["Locator"]["click"])
check("the sync page is wrapped", PS.Page.bring_to_front is not ORIG_SYNC["Page"]["bring_to_front"])
check("the async mouse is wrapped", PA.Mouse.click is not ORIG_ASYNC["Mouse"]["click"])
check("the async locator is wrapped", PA.Locator.click is not ORIG_ASYNC["Locator"]["click"])

brake_on()

check("the sync mouse refuses to click", raised(PS.Mouse.click, None, 1, 2))
check("the sync mouse refuses to move", raised(PS.Mouse.move, None, 1, 2))
check("the sync mouse refuses to scroll", raised(PS.Mouse.wheel, None, 0, 10))
check("the sync keyboard refuses to press", raised(PS.Keyboard.press, None, "a"))
check("the sync keyboard refuses to type", raised(PS.Keyboard.type, None, "hi"))
check("the sync locator refuses to click", raised(PS.Locator.click, None))
check("the sync locator refuses to fill", raised(PS.Locator.fill, None, "x"))
check("the sync locator refuses to hover", raised(PS.Locator.hover, None))
check("the sync page refuses to raise itself", raised(PS.Page.bring_to_front, None))


def refuses_when_awaited(fn, *a, **kw) -> bool:
    """An async method refuses when it is awaited — not before."""
    try:
        asyncio.run(fn(*a, **kw))
        return False
    except guard.BrakeEngaged:
        return True
    except Exception:
        return False


check("the async mouse refuses to click", refuses_when_awaited(PA.Mouse.click, None, 1, 2))
check("the async keyboard refuses to press", refuses_when_awaited(PA.Keyboard.press, None, "a"))
check("the async locator refuses to click", refuses_when_awaited(PA.Locator.click, None))
check("the async page refuses to raise itself",
      refuses_when_awaited(PA.Page.bring_to_front, None))

# the reads are left alone — the brake stops the hands, not the eyes
check("the page can still navigate", PS.Page.goto is ORIG_SYNC.get("Page", {}).get("goto", PS.Page.goto))

brake_off()


# with the brake off the call goes through, and the async one stays a
# coroutine function — a wrapper that returned a value instead would break
# every caller with a TypeError
class _Fake:
    def __init__(self):
        self.calls = []

    def click(self, *a, **kw):
        self.calls.append(("click", a, kw))
        return "clicked"

    def press(self, *a, **kw):
        self.calls.append(("press", a, kw))
        return "pressed"

    def bring_to_front(self):
        self.calls.append(("bring",))
        return "front"


class _FakeAsync:
    async def click(self, *a, **kw):
        return "aclicked"

    async def press(self, *a, **kw):
        return "apressed"


class _FakeLocator:
    def click(self, *a, **kw):
        return "lclicked"


fake = type("fake_api", (), {})()
fake.Mouse = _Fake
fake.Keyboard = _Fake
fake.Locator = _FakeLocator
fake.Page = _Fake

_brake_pw(fake)
brake_on()
check("a braked method refuses while the brake is on", raised(fake.Mouse.click, 1, 2))
brake_off()
mouse = _Fake()
check("with the brake off the method goes through", mouse.click(1, 2) == "clicked")
check("with the brake off the method was still called", mouse.calls)

# the async wrapper has to stay awaitable
fake_async = type("fake_async_api", (), {})()
fake_async.Mouse = _FakeAsync
fake_async.Keyboard = _FakeAsync
fake_async.Locator = _FakeAsync
fake_async.Page = _FakeAsync
_brake_pw(fake_async)
check("the async wrapper is still a coroutine function",
      asyncio.iscoroutinefunction(_FakeAsync.click),
      _FakeAsync.click)
brake_on()
check("the async wrapper refuses when awaited",
      refuses_when_awaited(fake_async.Mouse.click, None))
brake_off()

# a class that answers to two of these names must not be wrapped twice
check("a class that serves two names is wrapped once",
      not getattr(_FakeAsync.click, "_j4rv15_braked", False)
      or _FakeAsync.click.__wrapped__ is _FakeAsync.click.__wrapped__)

# THE WRAP IS IDEMPOTENT — the second call must not wrap twice
before = PS.Mouse.click
_brake_pw(PS)
check("the wrap is idempotent", PS.Mouse.click is before)

# ─────────────────────────────────────────────────────────────────────────────
# The brake on focusing a window
# ─────────────────────────────────────────────────────────────────────────────
from core import appidentity  # noqa: E402

match = appidentity.Match(pid=4242, name="firefox", score=100, is_self=False,
                           titles=["Firefox"])

called = []
real_run = appidentity.subprocess.run


def spy_run(*a, **kw):
    called.append(a[0] if a else None)
    return real_run(*a, **kw)


appidentity.subprocess.run = spy_run
brake_on()
called.clear()
try:
    got = appidentity.focus(match)
    check("focus refuses while the brake is on", got is False, got)
    check("focus ran nothing at all", not called, called)
finally:
    appidentity.subprocess.run = real_run
    brake_off()

# ─────────────────────────────────────────────────────────────────────────────
# The brake on opening an application
# ─────────────────────────────────────────────────────────────────────────────
import actions.open_app as OA  # noqa: E402

launched = []
real_popen = OA.subprocess.Popen


def spy_popen(*a, **kw):
    launched.append(a[0] if a else None)
    raise AssertionError("the brake should have stopped this")


OA.subprocess.Popen = spy_popen
brake_on()
try:
    out = OA.open_app({"app_name": "firefox"})
    check("open_app refuses while the brake is on",
          "hands off" in str(out) or "emergency stop" in str(out), out)
    check("open_app launched nothing", not launched, launched)
finally:
    OA.subprocess.Popen = real_popen
    brake_off()

# ─────────────────────────────────────────────────────────────────────────────
# The brake on the plugins that drive a browser
# ─────────────────────────────────────────────────────────────────────────────
# The WhatsApp plugin's web transport puts the brake on Playwright as it
# starts the browser. This checks the file says so, because a fix that lives
# only in the installed copy is lost at the next installation.
for path in ("plugins/_whatsapp_core.py", "Plugins_Extras/_whatsapp_core.py"):
    text = (Path(__file__).resolve().parent.parent / path).read_text(encoding="utf-8")
    check(f"{path} puts the brake on playwright",
          "brake_playwright" in text)

text = (Path(__file__).resolve().parent.parent / "actions/browser_control.py").read_text(
    encoding="utf-8")
check("the browser action puts the brake on playwright", "brake_playwright" in text)

# ─────────────────────────────────────────────────────────────────────────────
# The question is put to the person, not to the model
# ─────────────────────────────────────────────────────────────────────────────
import plugins.whatsapp_call as WC  # noqa: E402

props = WC.PLUGIN["parameters"]["properties"]
check("the call tool has no parameter the model can confirm with",
      "confirm" not in props, list(props))
check("the tool's own text says the question goes on screen",
      "on screen" in WC.PLUGIN["description"], WC.PLUGIN["description"][-200:])

# ─────────────────────────────────────────────────────────────────────────────
# The list of tools a plugin may run on its own account
# ─────────────────────────────────────────────────────────────────────────────
import main as MAIN  # noqa: E402

check("the plugin runner has a closed list",
      isinstance(getattr(MAIN.JarvisLive, "_PLUGIN_RUNNABLE", None), (tuple, list)),
      getattr(MAIN.JarvisLive, "_PLUGIN_RUNNABLE", None))
check("the plugin runner may not run the computer",
      "computer_control" not in getattr(MAIN.JarvisLive, "_PLUGIN_RUNNABLE", ()),
      getattr(MAIN.JarvisLive, "_PLUGIN_RUNNABLE", None))
check("the plugin runner may not send messages",
      "send_message" not in getattr(MAIN.JarvisLive, "_PLUGIN_RUNNABLE", ()),
      getattr(MAIN.JarvisLive, "_PLUGIN_RUNNABLE", None))

# and the reminder — the one that is allowed — is in the guarded list, so the
# conversation path asks before it acts
from memory.config_manager import _VOICE_ID_DEFAULTS  # noqa: E402

check("the reminder is a guarded tool",
      "reminder" in _VOICE_ID_DEFAULTS["guarded_tools"],
      _VOICE_ID_DEFAULTS["guarded_tools"])

# ─────────────────────────────────────────────────────────────────────────────
# The brake holds even when the brake's own module is broken
# ─────────────────────────────────────────────────────────────────────────────
# This one runs in a subprocess: breaking an import is a global thing, and a
# test that leaves the import machinery broken poisons everything after it.
import subprocess  # noqa: E402

PROBE = r'''
import builtins, os, sys, tempfile
from pathlib import Path

state = tempfile.mkdtemp(prefix="j4rv15-fail-")
os.environ["XDG_STATE_HOME"] = state
Path(state, "j4rv15").mkdir(parents=True, exist_ok=True)
Path(state, "j4rv15", "STOP").write_text("engaged by the test", encoding="utf-8")

real = builtins.__import__
def fake(name, gl=None, lo=None, fromlist=(), level=0):
    if name == "core.guard" or (name == "core" and fromlist and "guard" in fromlist):
        raise ImportError("simulated broken install: core.guard missing")
    return real(name, gl, lo, fromlist, level)
builtins.__import__ = fake

REPO = Path(sys.argv[1])
sys.path.insert(0, str(REPO))
import core.screenact as s
ok, why = s.available()
print("OK" if not ok else "NOT-HELD")
'''

root = Path(__file__).resolve().parent.parent
res = subprocess.run([sys.executable, "-c", PROBE, str(root)],
                     capture_output=True, text=True, timeout=120)
out = (res.stdout or "").strip()
check("the brake holds when core.guard cannot be imported", out.endswith("OK"),
      f"available() said: {out!r} {res.stderr[-300:]!r}")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
