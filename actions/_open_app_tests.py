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
from core import appidentity  # noqa: E402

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
tmp = tempfile.mkdtemp(prefix="marklx-openapp-")
app_path = Path(tmp) / "marklx-fake-app"
app_path.write_text("#!/bin/sh\nexec /bin/sleep 60\n", encoding="utf-8")
app_path.chmod(app_path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

old_path = os.environ.get("PATH", "")
os.environ["PATH"] = f"{tmp}:{old_path}"

started = []
try:
    before = set(appidentity._OPENED_BY_US)
    try:
        launched = open_app._launch_linux("marklx-fake-app")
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
        match = appidentity.Match(pid=pid, name="marklx-fake-app", score=100,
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

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
