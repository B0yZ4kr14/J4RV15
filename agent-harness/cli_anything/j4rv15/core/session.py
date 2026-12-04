"""The harness session: what was done, and what can be taken back.

A CLI that acts on a desktop has to answer two questions an agent asks
afterwards: "what did you do?" and "can you undo that?". This module keeps
the answer in a small JSON file, written with an exclusive lock so two
agents working at once cannot corrupt it.

WHERE THE FILE LIVES
    `$XDG_STATE_HOME/j4rv15/harness/session.json` — and NOT under the app's
    own prefix. The same reason the emergency stop lives outside the
    installation: a brake that moved with the installation would only brake
    one copy of the program. The session of a source tree and the session of
    the installed copy are two different histories, and both survive.

WHAT IS REVERSIBLE
    Only what the assistant itself can take back. Today that is the
    emergency brake: engaging it can be undone by releasing it. Everything
    else — a tool that acted on the desktop, a plugin that sent a message —
    is recorded as irreversible, and `session undo` says so out loud rather
    than pretending.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = 1
MAX_HISTORY = 200


def state_root() -> Path:
    """`$XDG_STATE_HOME/j4rv15` — the same folder the app's brake uses."""
    raw = os.environ.get("XDG_STATE_HOME", "").strip()
    root = Path(raw) if raw.startswith("/") else Path.home() / ".local" / "state"
    return root / "j4rv15"


def session_file() -> Path:
    return state_root() / "harness" / "session.json"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _locked_save_json(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON under an exclusive lock.

    The file is opened for update, locked, truncated and written INSIDE the
    lock: two processes writing at the same time produce one whole file, not
    two half files.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        handle = open(path, "r+", encoding="utf-8")
    else:
        handle = open(path, "w", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        handle.truncate()
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.flush()
        os.fsync(handle.fileno())
    finally:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def empty_session() -> dict[str, Any]:
    return {
        "version": VERSION,
        "created_at": _now(),
        "updated_at": _now(),
        "history": [],
        "cursor": 0,
    }


def load_session(path: Path | None = None) -> dict[str, Any]:
    """The session, or an empty one when there is none yet."""
    target = path or session_file()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty_session()
    if not isinstance(data, dict) or "history" not in data:
        return empty_session()
    data.setdefault("version", VERSION)
    data.setdefault("cursor", 0)
    return data


def save_session(data: dict[str, Any], path: Path | None = None) -> Path:
    """Write the session under the lock."""
    target = path or session_file()
    data["updated_at"] = _now()
    _locked_save_json(target, data)
    return target


def record(command: str, args: dict[str, Any] | None = None, outcome: str = "",
           reversible: bool = False, inverse: str | None = None,
           path: Path | None = None) -> dict[str, Any]:
    """Append one action to the session and save it."""
    data = load_session(path)
    entry = {
        "seq": len(data["history"]) + 1,
        "at": _now(),
        "command": command,
        "args": args or {},
        "outcome": outcome,
        "reversible": bool(reversible),
        "inverse": inverse,
        "undone": False,
    }
    data["history"].append(entry)
    if len(data["history"]) > MAX_HISTORY:
        dropped = len(data["history"]) - MAX_HISTORY
        data["history"] = data["history"][dropped:]
    data["cursor"] = len(data["history"])
    save_session(data, path)
    return entry


def undoable(path: Path | None = None) -> dict[str, Any] | None:
    """The last action that has not been undone and can be taken back."""
    data = load_session(path)
    for entry in reversed(data["history"]):
        if entry.get("reversible") and not entry.get("undone"):
            return entry
    return None


def mark_undone(entry: dict[str, Any], path: Path | None = None) -> None:
    """Record that an action was taken back."""
    data = load_session(path)
    for item in data["history"]:
        if item.get("seq") == entry.get("seq"):
            item["undone"] = True
            item["undone_at"] = _now()
    save_session(data, path)


def redoable(path: Path | None = None) -> dict[str, Any] | None:
    """The last action that was taken back and can be done again."""
    data = load_session(path)
    for entry in reversed(data["history"]):
        if entry.get("reversible") and entry.get("undone"):
            return entry
    return None


def mark_redone(entry: dict[str, Any], path: Path | None = None) -> None:
    data = load_session(path)
    for item in data["history"]:
        if item.get("seq") == entry.get("seq"):
            item["undone"] = False
            item["redone_at"] = _now()
    save_session(data, path)


def summary(path: Path | None = None) -> dict[str, Any]:
    """The session in a shape an agent can read at a glance."""
    data = load_session(path)
    history = data.get("history", [])
    return {
        "file": str(path or session_file()),
        "version": data.get("version", VERSION),
        "created_at": data.get("created_at"),
        "updated_at": data.get("updated_at"),
        "actions": len(history),
        "reversible": sum(1 for e in history if e.get("reversible")),
        "undone": sum(1 for e in history if e.get("undone")),
        "last": history[-1] if history else None,
    }


def wait_for_unlock(path: Path | None = None, timeout: float = 5.0) -> None:
    """Wait for the session file to be free (the lease of another agent)."""
    target = path or session_file()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not target.exists():
            return
        try:
            handle = open(target, "r", encoding="utf-8")
        except OSError:
            return
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            return
        except OSError:
            time.sleep(0.05)
        finally:
            handle.close()


class Session:
    """The session, as an object.

    The functions above are what the CLI calls; this is the same thing with
    a face, for whoever wants to hold a session while it does several
    things.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or session_file()

    def load(self) -> dict[str, Any]:
        return load_session(self.path)

    def save(self, data: dict[str, Any]) -> Path:
        return save_session(data, self.path)

    def record(self, command: str, args: dict[str, Any] | None = None,
               outcome: str = "", reversible: bool = False,
               inverse: str | None = None) -> dict[str, Any]:
        return record(command, args, outcome, reversible, inverse, self.path)

    def undoable(self) -> dict[str, Any] | None:
        return undoable(self.path)

    def redoable(self) -> dict[str, Any] | None:
        return redoable(self.path)

    def undo(self) -> dict[str, Any] | None:
        """Take back the last reversible action. None when there is none."""
        entry = self.undoable()
        if entry is not None:
            mark_undone(entry, self.path)
        return entry

    def redo(self) -> dict[str, Any] | None:
        """Do again the last action that was taken back."""
        entry = self.redoable()
        if entry is not None:
            mark_redone(entry, self.path)
        return entry

    def snapshot(self) -> dict[str, Any]:
        """The session at a glance."""
        return summary(self.path)

    def history(self, limit: int | None = None) -> list[dict[str, Any]]:
        entries = list(self.load().get("history", []))
        return entries if limit is None else entries[-limit:]
