"""Tests for core/guard.py - run: python core/_guard_tests.py

The brakes around the assistant's hands are only worth anything if they are
measured, so this file measures them:

  * the emergency stop really stops the hands, and really lets them go again;
  * the lease really excludes a second process, and really lets a nested
    action through (a lease that deadlocks the assistant is worse than none);
  * the audit log really records the shape of an action and really does not
    record a secret.

Nothing here touches the user's own state: the tests point XDG_STATE_HOME and
XDG_RUNTIME_DIR at a temporary folder, and the brake is engaged and released
inside it.
"""
from __future__ import annotations

import importlib.machinery
import json
import os
import shutil
import subprocess
import sys
import threading
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_TMP = Path(tempfile.mkdtemp(prefix="j4rv15-guard-tests-"))
os.environ["XDG_STATE_HOME"] = str(_TMP / "state")
os.environ["XDG_RUNTIME_DIR"] = str(_TMP / "run")

from core import guard, installed_apps, screenact  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ── THE EMERGENCY STOP ───────────────────────────────────────────────────────
check("the brake is off to begin with", not guard.stopped())
check("the stop file is where the user can find it",
      guard.stop_file() == _TMP / "state" / "j4rv15" / "STOP",
      str(guard.stop_file()))

payload = guard.engage("the test asked for it")
check("the brake is on", guard.stopped())
check("the brake says why", guard.stop_status().get("reason") == "the test asked for it",
      str(guard.stop_status()))
check("the brake says when", bool(guard.stop_status().get("since")))

# The hands must actually be off. available() is the question every action
# asks before it touches anything.
ok, why = screenact.available()
check("the platform is not available while the brake is on", not ok)
check("and it says the brake is the reason", "emergency stop" in why.lower(), why)

refused = screenact.click(screenact.Point(10, 10, origin="vision", label="a spot"))
check("a click is refused", getattr(refused, "ok", None) is False, str(refused))
check("and the refusal is an Act, not nothing", isinstance(refused, screenact.Act))
check("the refusal names the brake",
      "emergency stop" in str(getattr(refused, "error", "")).lower(), str(refused))

# A refused action is still written down: "the assistant tried and was
# refused" is exactly what a log is for.
lines = guard.read(50)
check("the refusal was logged", any(line.get("result") == "refused" for line in lines),
      str(lines[-3:]))

# The file on disk is the brake, so a `touch` has to work as well.
guard.release()
check("the brake comes off", not guard.stopped())
check("releasing twice says there was nothing to release", guard.release() is False)
guard.stop_file().parent.mkdir(parents=True, exist_ok=True)
guard.stop_file().write_text("", encoding="utf-8")
check("an empty file made by touch is a brake too", guard.stopped())
check("and it is reported without a reason",
      guard.stop_status().get("reason", "").startswith("engaged"),
      str(guard.stop_status()))
guard.release()

# ── THE LEASE ────────────────────────────────────────────────────────────────
with guard.lease(action="the test") as got:
    check("the lease can be taken", got)
    # The same process taking it again must not deadlock: flock() belongs to
    # the open file description, so a second descriptor in this process would
    # block against itself.
    with guard.lease(action="the test, nested") as nested:
        check("a nested lease is free", nested)
    # WHO holds it is only a question while somebody holds it.
    holder = guard.holder()
    check("the lease says who holds it", holder.get("pid") == os.getpid(), str(holder))
    check("and what it was taken for", holder.get("action") == "the test", str(holder))

    # Two THREADS in one process are one agent, not two: a screen agent that
    # types in one thread and clicks in another is still one pair of hands.
    # The lease is there to keep other PROCESSES out, and making the second
    # thread of this one wait would be the lease working against its purpose.
    second: dict = {}

    def _other_thread():
        with guard.lease(timeout=0.5, action="the test, other thread") as got:
            second["got"] = got

    with guard.lease(action="the test"):
        thread = threading.Thread(target=_other_thread)
        thread.start()
        thread.join(timeout=5)
    check("a second thread of the same process is not kept out",
          second.get("got") is True, str(second))

# Another PROCESS must be kept out. That is the whole point of the lease:
# two agents, one keyboard.
_HOLDER = """
import os, sys, time
sys.path.insert(0, %r)
os.environ["XDG_RUNTIME_DIR"] = %r
from core import guard
with guard.lease(action="another agent"):
    print("held", flush=True)
    time.sleep(6)
""" % (str(Path(__file__).resolve().parent.parent), str(_TMP / "run"))

child = subprocess.Popen([sys.executable, "-c", _HOLDER], stdout=subprocess.PIPE,
                         text=True, env={**os.environ})
try:
    ready = child.stdout.readline().strip() if child.stdout else ""
    check("the other process took the lease", ready == "held", ready)
    start = guard.mutation("test", "click")
    with start as permit:
        check("this process is kept out of the desktop", not permit.allowed)
        check("and it is told why", "lease" in permit.reason.lower(), permit.reason)
    with guard.lease(timeout=0.3, action="click") as got:
        check("the lease itself is refused too", not got)
finally:
    child.terminate()
    child.wait(timeout=10)

with guard.lease(timeout=1.0, action="click") as got:
    check("the lease comes back when the other process is gone", got)

# ── THE AUDIT LOG ────────────────────────────────────────────────────────────
audit = guard.audit_file()
before = len(guard.read(1000))
guard.record("test", "an_action", target="a button", result="ok")
after = guard.read(1000)
check("the audit log grew", len(after) == before + 1)
check("the line is JSON", isinstance(after[-1], dict))
check("the line says what happened", after[-1].get("action") == "an_action", str(after[-1]))

# The secrets. A log that keeps a token keeps it forever.
check("an api key is taken out",
      "secretvalue" not in guard.redact("api_key=secretvalue"), guard.redact("api_key=secretvalue"))
check("a bearer token is taken out",
      "eyJhbGciOi" not in guard.redact("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9"),
      guard.redact("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9"))
check("a github token is taken out",
      "ghp_" not in guard.redact("ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"),
      guard.redact("ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"))
check("a long opaque string is taken out",
      "a1b2c3d4e5f6" not in guard.redact("the secret is a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0"),
      guard.redact("the secret is a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0"))
check("ordinary text is left alone",
      guard.redact("the Save button") == "the Save button")

# The typed text itself is never written down - only how much of it there was.
guard.record("test", "type", chars=5, result="ok")
written = json.dumps(guard.read(1000)[-1])
check("the length of what was typed is recorded", '"chars": 5' in written, written)
check("and no text was", "hunter2" not in written)

# ── THE DESKTOP'S OWN LIST OF PROGRAMS ───────────────────────────────────────
# A wrapper's name is not the program's name. This is the bug that made
# "terminal" mean "Docker" on this machine.
entry = {"Exec": "xdg-terminal-exec --app-id=TUI.tile -e omarchy-launch-docker-tui"}
identity = installed_apps._exec_identity(entry)
check("the runner's own name is not the program's identity",
      "xdgterminalexec" not in identity and "exec" not in identity, str(identity))
check("the program the runner was told to run is the identity",
      "docker" in identity, str(identity))

plain = {"Exec": "foot"}
check("a plain program still is its own identity",
      "foot" in installed_apps._exec_identity(plain),
      str(installed_apps._exec_identity(plain)))

terminals = installed_apps.by_category("terminalemulator")
check("the terminals are found by their category", bool(terminals),
      "no TerminalEmulator entry in the system's list")
check("and they say so in their categories",
      all("terminalemulator" in t.categories for t in terminals))

# ── THE BRAKE IS ALSO ON THE LIBRARY ─────────────────────────────────────────
# The actions in core/screenact.py all ask the brake before they touch
# anything, and that is the wall for them. But pyautogui is a LIBRARY: a
# caller that reaches for the mouse directly never comes through there, and
# it was not asking. Measured, with the brake engaged,
# actions/computer_control.py pressed a key through its pyautogui fallback
# and the WhatsApp plugin typed into another person's window the same way.
#
# So the brake is put on the library itself. This is what that means, and it
# is measured with a FAKE pyautogui: nothing here moves a real mouse.
import types

_moved = []


def _recorder(name):
    def call(*args, **kwargs):
        _moved.append(name)
        return None
    return call


fake = types.ModuleType("pyautogui")
fake.__spec__ = importlib.machinery.ModuleSpec("pyautogui", None)
fake.FAILSAFE = True
fake.PAUSE = 0.0
for _name in ("click", "typewrite", "write", "press", "hotkey", "moveTo",
              "dragTo", "scroll", "keyDown", "keyUp"):
    setattr(fake, _name, _recorder(_name))
for _name in ("size", "position", "screenshot"):
    setattr(fake, _name, _recorder(_name))
fake.FailSafeException = type("FailSafeException", (Exception,), {})

guard.brake_pyautogui(fake)
check("the moving functions are wrapped",
      getattr(getattr(fake, "click"), "__wrapped__", None) is not None)
check("the reading ones are not",
      getattr(getattr(fake, "size"), "__wrapped__", None) is None)
check("wrapping twice changes nothing",
      guard.brake_pyautogui(fake) is None
      and getattr(getattr(fake, "click"), "__wrapped__", None) is not None)

guard.engage("the test asked for it")
try:
    fake.click(1, 2)
    check("a click while the brake is on is refused", False, "it went through")
except guard.BrakeEngaged as exc:
    check("a click while the brake is on is refused", True)
    check("the refusal names the brake", "emergency stop" in str(exc).lower(), str(exc))
check("and the desktop was not touched", not _moved, str(_moved))

guard.release()
fake.click(1, 2)
check("the mouse moves again once the brake is released", _moved == ["click"], str(_moved))

# THE PROJECT'S OWN DOOR
#     Every file in this project that reaches for pyautogui comes through
#     core/lazyimport.py, so that is where the brake goes on. The fake is put
#     in sys.modules for the moment it takes to resolve it.
from core.lazyimport import LazyModule  # noqa: E402

_real_pyautogui = sys.modules.get("pyautogui")
sys.modules["pyautogui"] = fake
try:
    _door = LazyModule("pyautogui")
    _door.click           # touching an attribute resolves it
    check("the project's own door brakes what it loads",
          getattr(getattr(fake, "click"), "__wrapped__", None) is not None)
finally:
    if _real_pyautogui is not None:
        sys.modules["pyautogui"] = _real_pyautogui
    else:
        sys.modules.pop("pyautogui", None)

# THE ACTION LAYER
#     The tool the model calls to drive the computer. Its pyautogui fallback
#     is the path that got through the brake, so that is the path that is
#     measured here: screenact is made unavailable on purpose, and the
#     pyautogui is the fake above.
#
#     screenact STAYS unavailable for the whole of this block. It is the real
#     thing — it drives the real desktop — and a test that reached it would
#     press a key into whatever window the person is using. The brake is
#     checked on the fake, and the fake is the only thing that can move.
from actions import computer_control  # noqa: E402

_real_act = computer_control._act
computer_control._act = lambda: None
sys.modules["pyautogui"] = fake
try:
    _moved.clear()
    guard.engage("the test asked for it")
    _said = computer_control.computer_control({"action": "press", "key": "a"})
    check("the action layer does not touch the desktop while the brake is on",
          not _moved, str(_moved))
    check("and it says the brake is the reason",
          "emergency stop" in _said.lower(), _said)

    guard.release()
    _moved.clear()
    computer_control.computer_control({"action": "press", "key": "a"})
    check("and it works again once the brake is released", _moved == ["press"], str(_moved))
finally:
    guard.release()
    computer_control._act = _real_act
    if _real_pyautogui is not None:
        sys.modules["pyautogui"] = _real_pyautogui

# THE WINDOW ACTIONS
#     The tools that move the user's windows: the one the model calls, and
#     the three window branches of the settings tool that do NOT go through
#     pyautogui (on Linux they ask wmctrl, on macOS System Events). Those
#     reach the desktop without passing the library, so they ask the brake
#     themselves.
from actions import computer_settings, window_control  # noqa: E402

sys.modules["pyautogui"] = fake
_ran = []
_real_run = subprocess.run


def _spy(cmd, *args, **kwargs):
    _ran.append(cmd)
    return _real_run(cmd, *args, **kwargs)


try:
    guard.engage("the test asked for it")
    _said = window_control.window_control({"action": "minimize", "app": "nothing"})
    check("the window tool does not move a window while the brake is on",
          "emergency stop" in _said.lower(), _said)

    subprocess.run = _spy
    try:
        computer_settings.maximize_window()
        computer_settings.snap_left()
        computer_settings.snap_right()
    finally:
        subprocess.run = _real_run
    check("and the settings tool does not either", not _ran, str(_ran))
finally:
    guard.release()
    if _real_pyautogui is not None:
        sys.modules["pyautogui"] = _real_pyautogui

# ── THE FILE ITSELF SAYS WHAT IT DOES ────────────────────────────────────────
source = Path(guard.__file__).read_text(encoding="utf-8")
check("the module explains the stop", "STOP" in source)
check("the module explains the lease", "flock" in source)
check("the module explains the log", "audit.jsonl" in source)
check("the module explains the brake on the library", "brake_pyautogui" in source)

shutil.rmtree(_TMP, ignore_errors=True)
print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
