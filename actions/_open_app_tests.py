"""
Tests for actions/open_app.py — run: python actions/_open_app_tests.py

WHAT THIS FILE IS ABOUT
    One question, asked twice: "open this" and then "close this".

    An application the assistant starts is a CHILD of the assistant, and the
    guard that ends processes protects everything in the assistant's own tree.
    That protection is right for the helpers the assistant drives and wrong
    for an application the user asked to open — so the tool that opens it
    notes the process it started, and the guard asks that note before it
    refuses.

    The note was in place for the terminal launcher and for macOS, and MISSING
    from the plain Linux path — the path every ordinary application takes.
    Measured on this machine: opening a text editor and then closing it
    answered "that process belongs to the assistant, so nothing was closed",
    because the process had never been noted.

THE PROCESSES ARE REAL
    A process tree cannot be written to /proc, so the application is started
    here and its pid is what the code reads.
"""
from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import open_app  # noqa: E402
from core import appidentity, installed_apps  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ── A FAKE APPLICATION, ON THE PATH ─────────────────────────────────────────
# A SCRIPT THAT EXECS A REAL PROGRAM.
#
#     `exec` keeps the PID, so the process the launcher started is the very
#     process that is still alive afterwards — which is what makes the note
#     worth checking.
#
#     The kernel's own name for a process (comm) is the interpreter's name
#     for a script, so this one is called "sh" and not the name it was
#     started under; that is a fact about the kernel, and the test does not
#     pretend otherwise. What it checks is the NOTE, and the close that the
#     note allows.
tmp = tempfile.mkdtemp(prefix="j4rv15-openapp-")
app_path = Path(tmp) / "j4rv15-fake-app"
app_path.write_text("#!/bin/sh\nexec /bin/sleep 60\n", encoding="utf-8")
app_path.chmod(app_path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

old_path = os.environ.get("PATH", "")
os.environ["PATH"] = f"{tmp}:{old_path}"

started = []
try:
    before = set(appidentity._OPENED_BY_US)
    try:
        launched = open_app._launch_linux("j4rv15-fake-app")
    except Exception as exc:            # a launcher must never raise
        launched = False
        print(f"[test] the launcher raised: {exc!r}")
    check("the launcher starts the application", launched)

    after = set(appidentity._OPENED_BY_US)
    new = sorted(after - before)
    check("and the process it started is noted", bool(new),
          f"noted: {sorted(after)}")
    if new:
        pid = new[0]
        check("the noted process is the one that is running",
              appidentity.is_running(pid), f"pid {pid}")

        # And that note is what makes "close it" work: the process is in the
        # assistant's own tree, so without the note the guard refuses it —
        # which is exactly what happened on Linux, where the plain launcher
        # path never noted anything.
        match = appidentity.Match(pid=pid, name="j4rv15-fake-app", score=100,
                                   is_self=False)
        gone, detail = appidentity.request_close(match)
        check("an application the assistant opened can be closed",
              gone, detail)
        time.sleep(0.3)
        check("and it is really gone", not appidentity.is_running(pid))
        started.extend(new)
finally:
    os.environ["PATH"] = old_path
    for pid in started:
        try:
            os.kill(pid, 9)
        except Exception:
            pass
    try:
        os.unlink(app_path)
        os.rmdir(tmp)
    except Exception:
        pass

# ── A NOTE THAT IS NOT A PID IS NOT A NOTE ───────────────────────────────────
appidentity.remember_opened("not a pid")
check("a nonsense pid does not raise", appidentity.opened_by_us("not a pid") is False)

# ── THE FILE ITSELF SAYS WHAT IT DOES ────────────────────────────────────────
source = Path(open_app.__file__).read_text(encoding="utf-8")
check("the launcher notes the process it started", "_remember(proc)" in source)
check("and says why", "belongs to" in source or "the assistant" in source)

# ── A TERMINAL IS NOT REUSED — IT IS OPENED FRESH ───────────────────────────
# A terminal is a window onto a shell. The one that is open may be running an
# editor, an ssh session, a build — and whatever is typed into it goes into
# THAT program's standard input. So the assistant may not type into the
# terminal the person already has.
#
# Measured on this desktop: "open the terminal" brought the terminal that was
# already running THIS session, and the command meant for the shell was typed
# into the chat instead. The command was not wrong; the window was.
#
# Everything else keeps the rule it always had: an application that is already
# running is brought to the front, and a SECOND copy is not started.
from core.installed_apps import App as _App

FAKE_TERMINAL = _App(name="Foot", launch="foot", kind="desktop",
                      ids=["foot"], path="/x/foot.desktop",
                      categories=["system", "terminalemulator"])
FAKE_EDITOR = _App(name="Mousepad", launch="mousepad", kind="desktop",
                    ids=["mousepad"], path="/x/mousepad.desktop",
                    categories=["system", "texteditor"])


def _run_open_app(target: _App, launcher_name: str):
    """open_app with every side effect faked. -> (launched, focused, result)

    Two different processes are faked, because the question is WHICH one was
    focused: the one that was already running (the user's) or the one that
    was just started (the assistant's own).
    """
    launched: list[str] = []
    focused: list[str] = []
    real = {
        "find": open_app.installed_apps.find,
        "terminal": open_app.installed_apps.terminal,
        "launcher_name": open_app.appidentity.launcher_name,
        "running": open_app.appidentity.running,
        "focus": open_app.appidentity.focus,
        "snapshot": open_app.appidentity.snapshot,
        "wait_for_launch": open_app.appidentity.wait_for_launch,
        "launchers": open_app._LAUNCHERS,
        "front_is": open_app._front_is,
    }
    existing = open_app.appidentity.Match(pid=4242, name=target.name, score=100,
                                          is_self=False)
    appeared = open_app.appidentity.Match(pid=5555, name=target.name, score=100,
                                           is_self=False)
    try:
        open_app.installed_apps.find = lambda q: target
        # The system's terminal is the system's terminal, whatever is being
        # opened — it is what "terminal" means on this machine.
        open_app.installed_apps.terminal = lambda: FAKE_TERMINAL
        open_app.appidentity.launcher_name = lambda s: launcher_name
        open_app.appidentity.running = lambda s, include_self=False: [existing]
        open_app.appidentity.focus = lambda m: (focused.append(m.pid), True)[1]
        open_app.appidentity.snapshot = lambda: set()
        open_app.appidentity.wait_for_launch = lambda s, b, timeout=12.0: appeared
        open_app._LAUNCHERS = {open_app._SYSTEM: lambda n: (launched.append(n), True)[1]}
        open_app._front_is = lambda pid: True
        result = open_app.open_app({"app_name": target.name})
    finally:
        open_app.installed_apps.find = real["find"]
        open_app.installed_apps.terminal = real["terminal"]
        open_app.appidentity.launcher_name = real["launcher_name"]
        open_app.appidentity.running = real["running"]
        open_app.appidentity.focus = real["focus"]
        open_app.appidentity.snapshot = real["snapshot"]
        open_app.appidentity.wait_for_launch = real["wait_for_launch"]
        open_app._LAUNCHERS = real["launchers"]
        open_app._front_is = real["front_is"]
    return launched, focused, result


launched, focused, result = _run_open_app(FAKE_TERMINAL, "foot")
check("a terminal that is already open is NOT reused",
      4242 not in focused, f"it focused the running one {focused}")
check("a NEW terminal is started instead", bool(launched), f"launched {launched}")
check("and the answer says it is not the one that was already running",
      "already_running=false" in result, result[:200])

launched, focused, result = _run_open_app(FAKE_EDITOR, "mousepad")
check("an ordinary application that is already open IS brought to the front",
      4242 in focused, f"focused {focused}")
check("and no second copy is started", not launched, f"launched {launched}")
check("and the answer says it was already running",
      "already_running=true" in result, result[:200])

# ── AND THE QUESTION "IS THIS A TERMINAL" HAS AN ANSWER ──────────────────────
check("a terminal is a terminal", installed_apps.is_terminal(FAKE_TERMINAL))
check("a text editor is not", not installed_apps.is_terminal(FAKE_EDITOR))
check("and nothing at all is not", not installed_apps.is_terminal(None))

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
