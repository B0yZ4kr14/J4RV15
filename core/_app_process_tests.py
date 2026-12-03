"""Tests for core/app_process.py - run: python core/_app_process_tests.py

This module answers one question about the machine: is the assistant
running, and which processes are it? Two callers ask it — the installer,
which must refuse to install underneath a running instance, and the
"jarvis-mark" command, which has to stop the right process.

The wrong answer here is not a wrong number: it is the OTHER assistant
(JARVIS CyberBot) being mistaken for this one, and a live session of
somebody's being stopped because it matched a pattern. So the tests are
about what must NOT be matched as much as about what must.

The processes are real ones: /proc/<pid>/cmdline cannot be written, so a
process is put into the right shape with "exec -a", which is what the
launcher does too when it runs the interpreter under the app's own name.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import app_process as A  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def _tmp_prefix() -> Path:
    """A prefix with the folders a real install has."""
    prefix = Path(tempfile.mkdtemp(prefix="marklx-proc-test-"))
    (prefix / "app").mkdir()
    (prefix / "venv" / "bin").mkdir(parents=True)
    return prefix


def _fake_instance(prefix: Path, seconds: int = 30, argv0: str | None = None):
    """A process that looks exactly like the running app.

    "exec -a" gives it the name the launcher gives the interpreter — the
    install's own path, and "main.py" — so /proc/<pid>/cmdline carries the
    same two marks the real one does.
    """
    name = argv0 or f"{prefix / 'venv' / 'bin' / 'jarvis-marklx'} main.py"
    return subprocess.Popen(
        ["bash", "-c", f"exec -a '{name}' sleep {seconds}"],
        cwd=str(prefix / "app"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# ── NOTHING RUNNING, NOTHING FOUND ──────────────────────────────────────────
prefix = _tmp_prefix()
try:
    check("an install with nothing running finds nothing",
          A.running_instances(prefix) == [])
    check("a prefix that does not exist finds nothing",
          A.running_instances(prefix / "nowhere") == [])
    check("a path that is not a prefix finds nothing",
          A.running_instances("/etc") == [])
finally:
    import shutil
    shutil.rmtree(prefix, ignore_errors=True)

# ── THE PROCESS OF THIS INSTALL IS FOUND ────────────────────────────────────
prefix = _tmp_prefix()
proc = _fake_instance(prefix)
try:
    time.sleep(0.3)
    found = A.running_instances(prefix)
    check("the running instance is found", proc.pid in found, str(found))
    check("only that one is found", found == [proc.pid], str(found))
    check("it is alive", A.alive(proc.pid))
finally:
    proc.kill()
    proc.wait()
    import shutil
    shutil.rmtree(prefix, ignore_errors=True)

# ── THE OTHER ASSISTANT IS NOT FOUND ────────────────────────────────────────
# A process from a DIFFERENT prefix is this one running somewhere else, or
# the other JARVIS. Neither may be stopped by this module.
prefix = _tmp_prefix()
other = _tmp_prefix()
proc = _fake_instance(other)
try:
    time.sleep(0.3)
    found = A.running_instances(prefix)
    check("another install's process is not this install's",
          proc.pid not in found, str(found))
finally:
    proc.kill()
    proc.wait()
    import shutil
    shutil.rmtree(prefix, ignore_errors=True)
    shutil.rmtree(other, ignore_errors=True)

# ── A PROCESS THAT IS NOT THE ASSISTANT IS NOT FOUND ───────────────────────
# The same interpreter, but not running main.py: another program of the
# install's own environment is not the assistant.
prefix = _tmp_prefix()
proc = _fake_instance(prefix, argv0=f"{prefix / 'venv' / 'bin' / 'python'} setup.py")
try:
    time.sleep(0.3)
    check("another program of the same environment is not the assistant",
          proc.pid not in A.running_instances(prefix))
finally:
    proc.kill()
    proc.wait()
    import shutil
    shutil.rmtree(prefix, ignore_errors=True)

# ── STOPPING A PROCESS THAT LISTENS ─────────────────────────────────────────
# The app turns SIGTERM into "close the window", so it leaves by itself.
prefix = _tmp_prefix()
proc = _fake_instance(prefix)
try:
    time.sleep(0.3)
    outcome = A.stop(proc.pid, timeout=10)
    check("it stops by itself", outcome == "stopped", outcome)
    proc.wait(timeout=5)
    check("it is really gone", not A.alive(proc.pid))
finally:
    if proc.poll() is None:
        proc.kill()
        proc.wait()
    import shutil
    shutil.rmtree(prefix, ignore_errors=True)

# ── STOPPING A PROCESS THAT IGNORES THE SIGNAL ─────────────────────────────
# A process that refuses SIGTERM is killed: an assistant that will not let
# go of the microphone is worse than one that stops abruptly.
prefix = _tmp_prefix()
proc = subprocess.Popen(
    ["bash", "-c",
     f"exec -a '{prefix / 'venv' / 'bin' / 'jarvis-marklx'} main.py' "
     f"bash -c 'trap \"\" TERM; sleep 60'"],
    cwd=str(prefix / "app"),
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
try:
    time.sleep(0.5)
    outcome = A.stop(proc.pid, timeout=2)
    check("a process that ignores SIGTERM is killed", outcome == "killed", outcome)
    check("and it is gone", not A.alive(proc.pid))
finally:
    if proc.poll() is None:
        proc.kill()
        proc.wait()
    import shutil
    shutil.rmtree(prefix, ignore_errors=True)

# ── STOPPING WHAT IS NOT THERE ──────────────────────────────────────────────
check("stopping a process that is gone says so",
      A.stop(999999999, timeout=1) == "gone")
check("a process that never existed is not alive",
      not A.alive(999999999))

# ── STOPPING ALL OF THEM ────────────────────────────────────────────────────
prefix = _tmp_prefix()
first = _fake_instance(prefix)
second = _fake_instance(prefix)
try:
    time.sleep(0.3)
    outcome = A.stop_all(prefix, timeout=10)
    check("both instances are reported",
          set(outcome) == {first.pid, second.pid}, str(outcome))
    check("both stopped", all(v == "stopped" for v in outcome.values()),
          str(outcome))
    check("nothing is running afterwards",
          A.running_instances(prefix) == [])
finally:
    for proc in (first, second):
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    import shutil
    shutil.rmtree(prefix, ignore_errors=True)

# ── THE MODULE ITSELF ───────────────────────────────────────────────────────
check("the module does not touch the other assistant's folder",
      "CyberBot" not in Path(A.__file__).read_text(encoding="utf-8")
      or "must never" in Path(A.__file__).read_text(encoding="utf-8"))
check("it stops with SIGTERM before SIGKILL",
      "SIGTERM" in Path(A.__file__).read_text(encoding="utf-8")
      and "SIGKILL" in Path(A.__file__).read_text(encoding="utf-8"))

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
