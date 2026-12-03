"""
core/app_process.py — is the assistant running, and how does it stop?

WHAT THIS IS FOR
    Two things on this machine need to answer the same question about the
    same process:

      * tools/install_marklx.py — an install must refuse to run underneath a
        running instance, because the app writes the API key and the memory
        back to disk while it runs;
      * tools/jarvis_mark.py — the "jarvis-mark --start | --stop" command has
        to say "it is already running" and "it stopped", and it has to stop
        the right process and nobody else's.

    Both asked /proc the same question, and two copies of the same answer
    drift apart: one of them ends up matching the OTHER assistant (JARVIS
    CyberBot, which has a folder of its own) and stops a live session that
    has nothing to do with this project. So there is one implementation here
    and the two callers ask it.

HOW AN INSTANCE IS RECOGNISED
    The launcher runs the install's own interpreter on "main.py" from the app
    folder. The interpreter's own path is in the command line, so the prefix
    is enough to recognise it — and it is the prefix that matters, because
    the other assistant must never be mistaken for this one.

    /proc is read directly. ps and pgrep do not answer "which one is mine"
    cleanly, and this runs on a machine where a wrong answer means
    overwriting somebody's live data.

WHAT IT DOES NOT DO
    It does not kill anything by itself without saying so: stopping is a
    decision, and the decision belongs to whoever asked for it.
"""
from __future__ import annotations

import os
import signal
import time
from pathlib import Path

#: How long a process gets to leave by itself before it is killed. The app
#: closes its window, writes the memory and gives the microphone back; that
#: takes a moment, and a process that will not go is a process that holds
#: the microphone hostage.
DEFAULT_TIMEOUT = 15.0


def running_instances(prefix: Path | str) -> list[int]:
    """The PIDs of the MARK LX instances running from THIS prefix.

    The prefix is the install folder (~/.local/share/JARVIS-MarkLX). Only the
    processes started from it are returned: the other JARVIS has a folder of
    its own and must never be mistaken for this one.
    """
    prefix = Path(prefix)
    venv_bin = str(prefix / "venv" / "bin")
    app_dir = str(prefix / "app")
    me = os.getpid()
    found: list[int] = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid == me:
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as handle:
                cmdline = handle.read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if not cmdline.strip():
            continue
        if venv_bin not in cmdline:
            continue
        if "main.py" not in cmdline:
            continue
        # The cwd confirms it is THIS copy and not another one.
        try:
            cwd = os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            cwd = ""
        if cwd and cwd != app_dir and app_dir not in cwd:
            continue
        found.append(pid)
    return found


def alive(pid: int) -> bool:
    """True when the process with this PID still exists — and is not a zombie.

    WHY THE ZOMBIE COUNTS AS GONE
        A process that has ended but has not been reaped by its parent is
        still in /proc, and `os.kill(pid, 0)` still says it is there. It is
        not: it has finished, it runs no more code, and a signal sent to it
        goes nowhere. Counting it as alive is how a stop that already
        succeeded is reported as a failure.

        The state is the first field after the command name in
        /proc/<pid>/stat: "Z" is the zombie.
    """
    try:
        with open(f"/proc/{pid}/stat", "rb") as handle:
            # "pid (command) state ..." — the command may itself hold a
            # closing parenthesis, so the state is what comes after the
            # LAST one.
            fields = handle.read().rsplit(b")", 1)[-1].split()
    except OSError:
        # No /proc to ask: fall back to the signal that asks.
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False
        return True
    if not fields:
        return False
    return fields[0] != b"Z"


def stop(pid: int, timeout: float = DEFAULT_TIMEOUT) -> str:
    """Ask a process to stop, and make it stop.

    WHAT HAPPENS
        SIGTERM first — the app turns it into the same thing that happens
        when the user closes the window: the window closes, the session
        finishes, the memory is written, the microphone is given back. A
        process that is still there after the timeout is killed, because an
        assistant that will not let go of the microphone is worse than one
        that stops abruptly.

    WHAT IT RETURNS
        "stopped" — it left by itself;
        "killed"  — it had to be killed;
        "gone"    — it was already gone;
        "denied"  — it belongs to another user and cannot be signalled.
    """
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        return "denied"
    except OSError:
        return "gone"

    deadline = time.time() + max(0.0, timeout)
    while time.time() < deadline:
        if not alive(pid):
            return "stopped"
        time.sleep(0.2)

    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return "stopped"
    except PermissionError:
        return "denied"
    except OSError:
        return "gone"
    time.sleep(0.3)
    return "killed" if not alive(pid) else "alive"


def stop_all(prefix: Path | str, timeout: float = DEFAULT_TIMEOUT) -> dict[int, str]:
    """Stop every instance of THIS install. Returns pid -> what happened."""
    outcome: dict[int, str] = {}
    for pid in running_instances(prefix):
        outcome[pid] = stop(pid, timeout=timeout)
    return outcome
