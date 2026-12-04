"""
core/guard.py — the three brakes around the assistant's hands.

THE IDEA
    An assistant that sees the screen and can type has a way of ruining
    somebody's afternoon that no amount of care in the click itself prevents:
    it types into the wrong window, it types while the user is typing, it
    types a password into a chat window. Each of those is a decision the user
    would make differently if they were making it.

    So the desktop gets three brakes, and this module is where they live:

        THE EMERGENCY STOP   a file whose existence means "hands off". The user
                            can create it with `touch`, bind a hotkey to it, or
                            ask the assistant to do it in words. While it
                            exists, nothing here touches the desktop.

        THE DESKTOP LEASE   an exclusive hold, so two agents do not drive the
                            same keyboard at the same time. Whoever holds it
                            drives; the others wait, and then say so.

        THE AUDIT LOG        one line per mutating action, in JSON, with the
                            secrets taken out.

WHY THESE THREE AND NOT A PERMISSION SYSTEM
    A permission system asks the user about every action, and a user who is
    asked about everything stops answering. These three are the ones that do
    not interrupt a normal conversation: the stop is silent until it is
    pressed, the lease only ever matters when a second agent is involved, and
    the audit log is written whether anybody reads it or not.

WHERE THE FILES ARE
    The stop and the audit live in the STATE directory — $XDG_STATE_HOME,
    which is where a Linux system keeps what is neither configuration nor
    data — and the lease lives in the RUNTIME directory, which the session
    owns and the system clears when the user logs out.

    The state directory is computed here and not through core/paths.py,
    deliberately. paths.state_dir() follows the program's own layout: for a
    program installed as a system package it is $XDG_STATE_HOME/j4rv15, and
    for one running from a source tree it is the source tree itself. That is
    right for a log and wrong for a brake: the brake has to be in the same
    place for every copy of the program, or the assistant would read one
    STOP file and the user's hotkey would write another. So the path here is
    the one a person can type without knowing how the program was installed:

        ~/.local/state/j4rv15/STOP

    main.py:_shutdown_trace() computes its folder the same way, for the same
    reason.

WHAT THE STOP DOES NOT STOP
    Looking. The assistant may still take a picture and read the screen while
    the stop is engaged — that is how it tells the user what it can see, and
    what is on the screen is often the answer to "why did it stop?". What it
    may not do is move the pointer, press a key, click a control, close a
    window or change the focus.

WHAT THE LEASE DOES NOT DO
    It is a courtesy between agents, not a security boundary. A program that
    does not want to take the lease can type anyway; this one takes it, and
    the other J4RV15 instance on the same machine takes it too, so the two of
    them take turns. The STOP is the hard brake; this is the queue.

WHAT THE AUDIT LOG NEVER RECORDS
    The contents of the clipboard, the text that was typed, and anything that
    looks like a secret. The log records the SHAPE of an action — which tool,
    which action, which target, how it ended — because the shape is what
    answers "what did the assistant do at 14:32?", and the content is the
    user's business. A key that was typed once is a key forever in a file
    nobody remembers writing.
"""
from __future__ import annotations

import errno
import fcntl
import functools
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from core import paths
from core import stopfile as _stopfile

# The name of the program's state folder and the sentence the user hears.
# Both live in core/stopfile.py, which is the one place the path is computed:
# a brake that moved with the installation would only brake one copy of the
# program, and two definitions of the same path is one definition too many.
PRODUCT = _stopfile.PRODUCT

# How long a mutating action waits for the lease before giving up. Long
# enough for the agent that holds it to finish the click it is in the middle
# of; short enough that the user is not told "wait" for half a minute.
LEASE_WAIT_S = 5.0

# The audit log is rotated when it passes this size. One old file is kept:
# enough to look at yesterday, not enough to fill a disk.
AUDIT_MAX_BYTES = 2 * 1024 * 1024

STOP_REASON = _stopfile.STOP_REASON

LEASE_REASON = ("another agent is driving this desktop right now (the desktop "
                "lease is held) - wait for it to let go")


class BrakeEngaged(RuntimeError):
    """Something tried to move the desktop while the brake was on.

    It is raised, not returned, because the libraries that move the desktop
    have no way of saying "I did not": pyautogui's functions answer `None`
    whether they moved the pointer or not, and a caller that cannot tell the
    two apart goes on believing it clicked something it never clicked.

    The message is the reason, in words the user can act on.
    """


# The pyautogui functions that MOVE something. The ones that only read - the
# size of the screen, where the pointer is, what the screen looks like - are
# not in this list: the brake says "hands off the desktop", and looking is not
# touching. The AGENTS.md says the same: while the brake is on the assistant
# may still LOOK and still talk.
_MOVING_FUNCTIONS = (
    "click", "doubleClick", "tripleClick", "rightClick", "middleClick",
    "mouseDown", "mouseUp", "drag", "dragTo", "dragRel", "moveTo", "moveRel",
    "scroll", "hscroll", "vscroll", "typewrite", "write", "press",
    "keyDown", "keyUp", "hotkey",
)


def brake_pyautogui(module: Any) -> None:
    """Put the brake on a pyautogui module, once.

    WHY HERE, AND NOT IN EVERY CALLER
        The actions in `core/screenact.py` all ask the brake before they
        touch anything, and that is the wall for them. But pyautogui is a
        library: a plugin that reaches for the mouse directly never comes
        through `screenact`, and it was not asking. Measured: with the brake
        engaged, `actions/computer_control.py` pressed a key through its
        pyautogui fallback, and the WhatsApp and Netflix plugins typed into
        other people's windows the same way.

        So the brake is put where the movement actually happens - in the
        library itself. One wrapping covers every caller, today and the one
        written tomorrow, and a plugin cannot forget the check because there
        is no check to forget.

    THE WRAPPING IS IDEMPOTENT
        `core/lazyimport.py` resolves the same module object again and again,
        and the module object is shared by every file in the process. The
        wrap is therefore marked on the module itself, so the second call is
        a no-op and the functions are not wrapped twice (a double wrap would
        make the refusal twice as slow and the trace twice as long).

    THE READS ARE LEFT ALONE
        `size()`, `position()` and `screenshot()` are not wrapped: the brake
        stops the hands, not the eyes.
    """
    if module is None or getattr(module, "_j4rv15_braked", False):
        return
    try:
        for name in _MOVING_FUNCTIONS:
            func = getattr(module, name, None)
            if func is None or not callable(func):
                continue
            setattr(module, name, _braked(func))
        module._j4rv15_braked = True
    except Exception:
        # A module that cannot be wrapped is a module that cannot be
        # braked, and that is worth saying out loud rather than failing
        # quietly at the first click.
        print("[guard] pyautogui could not be put under the emergency brake")


def _braked(func):
    """A function that refuses while the brake is on."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if stopped():
            raise BrakeEngaged(STOP_REASON)
        return func(*args, **kwargs)

    return wrapper


def _braked_async(func):
    """The same, for a coroutine function."""
    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        if stopped():
            raise BrakeEngaged(STOP_REASON)
        return await func(*args, **kwargs)

    return wrapper


# The Playwright methods that MOVE something. The same line the brake draws
# for pyautogui: no pointer moves, no key is pressed, no control is activated,
# no window is raised. Navigation is not in this list — loading a page is
# LOOKING, and the brake stops the hands, not the eyes.
_PLAYWRIGHT_MOVING = {
    "Mouse": ("click", "dblclick", "move", "down", "up", "wheel"),
    "Keyboard": ("press", "type", "down", "up"),
    "Locator": ("click", "dblclick", "tap", "hover", "fill", "type", "press",
                "check", "uncheck", "select_option", "set_input_files",
                "scroll_into_view_if_needed"),
    "Page": ("click", "dblclick", "tap", "hover", "fill", "type", "press",
             "check", "uncheck", "select_option", "set_input_files",
             "scroll_into_view_if_needed", "bring_to_front"),
}


def brake_playwright(module: Any) -> None:
    """Put the brake on a Playwright API module, once.

    WHY THIS EXISTS
        pyautogui is not the only library that acts on the desktop. Playwright
        drives a REAL browser window — headed, on the user's screen — and can
        click, type and press keys in it. Measured: with the brake engaged,
        `actions/browser_control.py` clicked and typed in a visible Chromium
        and `plugins/_whatsapp_core.py` sent a WhatsApp message, both without
        the brake ever being asked.

        The brake has to be on the library, not on the call sites, or the next
        caller writes a path around it. So the classes themselves are wrapped:
        every page, every locator, present and future.

    BOTH APIs ARE COVERED
        `playwright.sync_api` and `playwright.async_api` are separate classes
        with separate methods, and this project uses both — the browser action
        is async, the WhatsApp plugin is sync. The async methods are coroutine
        functions and are wrapped with an async wrapper, or awaiting them
        would return a coroutine where a value was expected.

    THE WRAPPING IS IDEMPOTENT
        Same as the pyautogui wrap: the second call finds the mark and does
        nothing, so the functions are not wrapped twice.
    """
    if module is None or getattr(module, "_j4rv15_braked", False):
        return
    try:
        for class_name, names in _PLAYWRIGHT_MOVING.items():
            klass = getattr(module, class_name, None)
            if klass is None:
                continue
            for name in names:
                func = getattr(klass, name, None)
                if func is None or not callable(func):
                    continue
                # A class can answer to two of these names, and wrapping it
                # twice would make the refusal twice as slow and the trace
                # twice as long. The mark is on the function itself, so this
                # holds however the module is laid out.
                if getattr(func, "_j4rv15_braked", False):
                    continue
                wrapped = _braked_async(func) if _is_coroutine(func) else _braked(func)
                wrapped._j4rv15_braked = True
                setattr(klass, name, wrapped)
        module._j4rv15_braked = True
    except Exception:
        # A library that cannot be wrapped is a library that cannot be
        # braked, and that is worth saying out loud rather than failing
        # quietly at the first click.
        print("[guard] playwright could not be put under the emergency brake")


def _is_coroutine(func: Any) -> bool:
    """Is this function one that has to be awaited?"""
    import inspect

    return inspect.iscoroutinefunction(func)


# ─────────────────────────────────────────────────────────────────────────────
#  Where the files are
# ─────────────────────────────────────────────────────────────────────────────
def state_dir() -> Path:
    """$XDG_STATE_HOME/j4rv15 - the same folder main.py writes its trace to."""
    return _stopfile.state_dir()


def stop_file() -> Path:
    """The sentinel whose existence stops the hands: ~/.local/state/j4rv15/STOP"""
    return _stopfile.stop_file()


def audit_file() -> Path:
    """The audit log: ~/.local/state/j4rv15/audit.jsonl"""
    return state_dir() / "audit.jsonl"


def lock_file() -> Path:
    """The lease: $XDG_RUNTIME_DIR/j4rv15/desktop.lock"""
    return paths.runtime_dir() / "desktop.lock"


# ─────────────────────────────────────────────────────────────────────────────
#  The emergency stop
# ─────────────────────────────────────────────────────────────────────────────
def stopped() -> bool:
    """Is the brake on? One stat call, asked on every input action.

    The question itself lives in core/stopfile.py, which depends on nothing
    but the standard library and never raises. It used to be asked HERE, and
    every caller wrapped it in `except Exception: pass` — which meant that a
    broken install, exactly when the brake matters most, turned the brake
    off without saying so.
    """
    return _stopfile.stopped()


def engage(reason: str = "") -> dict:
    """Put the brake on, and say why.

    The file holds a small JSON payload so the reason survives until somebody
    asks. A bare `touch` also works - a file with no content is a stop all the
    same, and that is the shape a hotkey can create.
    """
    payload = {
        "reason": str(reason or "").strip() or "the emergency stop was engaged",
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "pid": os.getpid(),
    }
    try:
        path = stop_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        print(f"[guard] the emergency stop could not be written: {exc}")
        raise
    print(f"[guard] emergency stop engaged: {payload['reason']}")
    return payload


def release() -> bool:
    """Take the brake off. True when there was a brake to take off."""
    try:
        stop_file().unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        print(f"[guard] the emergency stop could not be removed: {exc}")
        return False
    print("[guard] emergency stop released")
    return True


def stop_status() -> dict:
    """What the brake says, for the user who asks."""
    path = stop_file()
    info: dict[str, Any] = {"stopped": False, "reason": "", "since": "", "file": str(path)}
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return info
    except OSError as exc:
        info["error"] = f"the stop file could not be read ({exc})"
        return info
    info["stopped"] = True
    if not raw.strip():
        # A file made by `touch` has no content and no JSON in it. It is
        # still a stop, and it is still worth saying that it is on.
        info["reason"] = "engaged (no reason given)"
        return info
    try:
        payload = json.loads(raw)
        if isinstance(payload, dict):
            info["reason"] = str(payload.get("reason") or "")
            info["since"] = str(payload.get("at") or "")
    except ValueError:
        info["reason"] = "engaged (the file is not one of ours)"
    return info


# ─────────────────────────────────────────────────────────────────────────────
#  The desktop lease
# ─────────────────────────────────────────────────────────────────────────────
# flock() belongs to the open file description, not to the process, so a
# second flock() from the SAME process on a different descriptor would block
# against itself. Nested actions are therefore counted here instead: the
# second one is free, and the lease is really taken once.
#
# The count is per PROCESS and not per thread, on purpose. The lease exists
# to keep two AGENTS from driving the same keyboard, and two threads inside
# one assistant are one agent: a screen agent that types in one thread and
# clicks in another is still one pair of hands, and making the second thread
# wait five seconds for the first one would be the lease working against the
# thing it is for.
_depth = 0
_depth_lock = threading.Lock()


def _depth_now() -> int:
    with _depth_lock:
        return _depth


def _take(timeout: float, action: str):
    """Take the lease. Returns a handle, or None when somebody else holds it."""
    global _depth
    with _depth_lock:
        if _depth:
            _depth += 1
            return ("nested", -1)
    try:
        path = lock_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        # Fail OPEN here, and say so. The lease is a queue between agents, not
        # a wall: a machine whose runtime directory cannot be written must
        # still be usable. The emergency stop is the hard brake, and it does
        # not depend on this file.
        print(f"[guard] the desktop lease could not be opened ({exc}); "
              f"the action goes ahead without it")
        return ("none", -1)

    deadline = time.monotonic() + max(0.0, timeout)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError as exc:
            if exc.errno not in (errno.EWOULDBLOCK, errno.EACCES, errno.EAGAIN):
                os.close(fd)
                return None
            if time.monotonic() >= deadline:
                os.close(fd)
                return None
            time.sleep(0.1)

    with _depth_lock:
        _depth = 1
    _write_holder(fd, action)
    return ("held", fd)


def _drop(handle) -> None:
    global _depth
    if not handle:
        return
    kind, fd = handle
    if kind == "nested":
        with _depth_lock:
            _depth = max(0, _depth - 1)
        return
    if kind == "none":
        return
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        os.close(fd)
    except OSError:
        pass
    with _depth_lock:
        _depth = 0
    _clear_holder()


def _write_holder(fd: int, action: str) -> None:
    """Say who holds the lease, inside the lock file itself."""
    payload = {
        "pid": os.getpid(),
        "action": str(action or ""),
        "since": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    try:
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, json.dumps(payload).encode("utf-8"))
    except OSError:
        pass


def _clear_holder() -> None:
    try:
        path = lock_file()
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            os.ftruncate(fd, 0)
        finally:
            os.close(fd)
    except OSError:
        pass


def holder() -> dict:
    """Who holds the lease right now: pid, action, since. {} when nobody does."""
    try:
        raw = lock_file().read_text(encoding="utf-8")
    except (OSError, ValueError):
        return {}
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


@contextmanager
def lease(timeout: float = LEASE_WAIT_S, action: str = "") -> Iterator[bool]:
    """Hold the desktop while something mutates it. True when it was ours.

    The lease is held for the length of the `with` block, and that is the
    whole point: a sequence of actions (look, check, click, verify) is one
    turn of the wheel, and another agent waits for the sequence and not for
    each click inside it.
    """
    handle = _take(timeout, action)
    ok = handle is not None and handle[0] in ("held", "nested", "none")
    try:
        yield ok
    finally:
        _drop(handle)


# ─────────────────────────────────────────────────────────────────────────────
#  The audit log
# ─────────────────────────────────────────────────────────────────────────────
# What looks like a secret. The patterns are deliberately broad: a line that
# says "[redacted]" when it did not have to costs nothing, and a line that
# carries a token costs the user their account.
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(api[-_ ]?key|access[-_ ]?token|auth[-_ ]?token|refresh[-_ ]?token|"
    r"token|secret|password|passwd|passphrase|authorization|bearer|cookie|"
    r"session[-_ ]?id|client[-_ ]?secret)\b\s*[:=]\s*(\"[^\"]*\"|'[^']*'|\S+)"
)
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{8,}")
_TOKENISH = re.compile(
    r"\b(?:sk|pk|rk|ghp|gho|ghu|ghs|ghr|github_pat|glpat|xox[baprs]|AKIA|AIza|"
    r"eyJ)[-_][A-Za-z0-9._\-]{8,}\b"
)
_LONG_OPAQUE = re.compile(r"\b[A-Za-z0-9+/=_\-]{40,}\b")


def redact(text: str) -> str:
    """Take the secrets out of a string that is about to be written down.

    THE ORDER MATTERS, AND IT WAS MEASURED
        "Authorization: Bearer eyJhbGciOi..." has to lose the token, and the
        assignment rule alone does not: it reads "Bearer" as the value of
        "Authorization" and leaves the token standing next to it. So the
        bearer rule goes first, and what it leaves behind is already
        "[redacted]".
    """
    if not text:
        return ""
    out = str(text)
    out = _BEARER.sub("Bearer [redacted]", out)
    out = _SECRET_ASSIGNMENT.sub(lambda m: f"{m.group(1)}=[redacted]", out)
    out = _TOKENISH.sub("[redacted]", out)
    out = _LONG_OPAQUE.sub("[redacted]", out)
    return out


def _clean(value: Any) -> Any:
    if isinstance(value, bool) or isinstance(value, (int, float)) or value is None:
        return value
    if isinstance(value, str):
        return redact(value)
    return redact(str(value))


def _rotate_if_big(path: Path) -> None:
    """Keep one old log and drop the rest. A log that fills a disk is a bug."""
    try:
        if path.stat().st_size <= AUDIT_MAX_BYTES:
            return
        old = path.with_suffix(path.suffix + ".1")
        if old.exists():
            old.unlink()
        path.rename(old)
    except OSError:
        pass


def record(tool: str, action: str, **facts: Any) -> None:
    """Write one line of the audit log. Never raises.

    The line is JSON, one object per line: a log that a person can read with
    `tail` and a program can read with `jq`, and that keeps its shape when
    two lines are interleaved.
    """
    line: dict[str, Any] = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tool": str(tool or ""),
        "action": str(action or ""),
    }
    for key, value in facts.items():
        if value is None:
            continue
        line[str(key)] = _clean(value)
    try:
        path = audit_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        _rotate_if_big(path)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"[guard] the audit line could not be written: {exc}")


def read(limit: int = 50) -> list[dict]:
    """The last lines of the audit log, newest last. For the user who asks."""
    out: list[dict] = []
    try:
        with audit_file().open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    out.append(item)
    except OSError:
        return []
    return out[-max(1, int(limit)):]


# ─────────────────────────────────────────────────────────────────────────────
#  The permit: stop, lease and log in one movement
# ─────────────────────────────────────────────────────────────────────────────
class Permit:
    """Whether an action may touch the desktop, and what it did.

    `allowed` is the answer; `reason` says why not, in words a user can act
    on. The facts are what the audit line will carry.
    """

    def __init__(self, tool: str, action: str, facts: dict[str, Any]):
        self.tool = tool
        self.action = action
        self.facts: dict[str, Any] = dict(facts)
        self.allowed = False
        self.reason = ""
        self.status = "refused"
        self.nested = False

    def note(self, **facts: Any) -> None:
        """Add a fact to the audit line."""
        self.facts.update({k: v for k, v in facts.items() if v is not None})

    def result(self, status: str = "ok", **facts: Any) -> None:
        """Say how the action ended."""
        self.status = str(status or "ok")
        self.note(**facts)


@contextmanager
def mutation(tool: str, action: str, timeout: float = LEASE_WAIT_S,
             **facts: Any) -> Iterator[Permit]:
    """Run a mutating action under the brake, the lease and the log.

    Yields a Permit. The caller checks `permit.allowed` before touching
    anything; the audit line is written either way, because "the assistant
    tried and was refused" is exactly what a log is for.
    """
    permit = Permit(tool, action, facts)
    handle = None
    try:
        if stopped():
            permit.reason = STOP_REASON
        else:
            handle = _take(timeout, action)
            if handle is None:
                permit.reason = LEASE_REASON
            else:
                permit.allowed = True
                permit.nested = handle[0] == "nested"
        yield permit
    finally:
        if handle is not None:
            _drop(handle)
        if not permit.nested:
            record(tool, action, **permit.facts, result=permit.status)


def permitted() -> tuple[bool, str]:
    """May the desktop be touched right now? (True, "") when it may."""
    if stopped():
        return False, STOP_REASON
    return True, ""
