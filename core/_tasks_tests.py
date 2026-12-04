"""Tests for core/tasks/tools.py - run: python core/_tasks_tests.py

A background agent is a model with a folder. The folder is the whole of its
world, and this is the wall: a path that leaves the folder is refused, and a
refusal is a refusal, not a crash and not a quiet success.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import outcome  # noqa: E402
from core.tasks import tools as T  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def refused(fn, *a, **kw) -> bool:
    """The call raised PermissionError rather than returning something."""
    try:
        fn(*a, **kw)
        return False
    except PermissionError:
        return True


ROOT = Path(tempfile.mkdtemp(prefix="j4rv15-tasks-"))
WORK = ROOT / "work"
OUTSIDE = ROOT / "outside"
OUTSIDE.mkdir(parents=True)
(WORK / "files").mkdir(parents=True)

# ── the wall itself ─────────────────────────────────────────────────────────
check("a path inside the folder is allowed",
      T._inside(WORK, "notes.md") == (WORK / "notes.md").resolve())
check("a path in a subfolder is allowed",
      T._inside(WORK, "inputs/data.csv") == (WORK / "inputs" / "data.csv").resolve())
check("the folder itself is allowed", T._inside(WORK, ".") == WORK.resolve())
check("a path that climbs out is refused", refused(T._inside, WORK, "../outside/x.txt"))
check("a path that climbs far out is refused", refused(T._inside, WORK, "../../etc/passwd"))
check("a climb that comes back down is still refused",
      refused(T._inside, WORK, "sub/../../outside"))
check("an absolute path outside is refused",
      refused(T._inside, WORK, str(OUTSIDE / "x.txt")))
check("an absolute path inside is allowed",
      T._inside(WORK, str(WORK / "y.txt")) == (WORK / "y.txt").resolve())

# a symlink inside the folder that points out of it
link = WORK / "escape"
try:
    os.symlink(OUTSIDE, link)
    check("a symlink that leaves the folder is refused", refused(T._inside, WORK, "escape/x.txt"))
except OSError:
    check("a symlink that leaves the folder is refused", True, "(symlinks unavailable here)")

# ── the tools a background agent gets ───────────────────────────────────────
tools = T.TaskTools(WORK, ["write_file", "notes", "file_processor"], log=lambda *a: None)
check("the agent gets the tools it asked for", "write_file" in tools.names)
check("an unknown tool is not handed over", "definitely_not_a_tool" not in tools.names)

# ── write_file ──────────────────────────────────────────────────────────────
out = tools.execute("write_file", {"path": "result.txt", "content": "olá"})
check("write_file writes inside the folder", (WORK / "files" / "result.txt").exists())
check("write_file says where it wrote", "result.txt" in out, out)
check("write_file says it is done", outcome.is_problem(out) is False, out)

out = tools.execute("write_file", {"path": "../escaped.txt", "content": "x"})
check("write_file refuses to climb out", outcome.is_problem(out), out)
check("write_file refused it out loud", "outside" in out.lower() or "PermissionError" in out, out)
check("write_file wrote nothing outside", not (OUTSIDE / "escaped.txt").exists())
check("write_file wrote nothing into the parent's files",
      not (WORK / "escaped.txt").exists())

out = tools.execute("write_file", {"path": str(OUTSIDE / "abs.txt"), "content": "x"})
check("write_file refuses an absolute path outside", outcome.is_problem(out), out)
check("write_file left the absolute path alone", not (OUTSIDE / "abs.txt").exists())

out = tools.execute("write_file", {"path": "big.txt", "content": "x" * (2_000_001)})
check("write_file refuses more than 2 MB", outcome.is_problem(out), out)
check("write_file wrote nothing over the limit", not (WORK / "files" / "big.txt").exists())

out = tools.execute("write_file", {"path": "atlimit.txt", "content": "x" * 2_000_000})
check("write_file accepts exactly 2 MB", not outcome.is_problem(out), out)

# ── file_processor: read but never run ──────────────────────────────────────
out = tools.execute("file_processor", {"action": "run", "file_path": "x.py"})
check("a background agent cannot run code", outcome.is_problem(out), out)
check("the refusal says the code did not run", "not available" in out, out)
out = tools.execute("file_processor", {"action": "test", "file_path": "x.py"})
check("a background agent cannot test code either", outcome.is_problem(out), out)

out = tools.execute("file_processor", {"file_path": "../outside/secret.txt"})
check("file_processor needs a file path", outcome.is_problem(out), out)

# the path that reaches the handler is the one INSIDE the folder, not the
# one that was asked for
seen = {}
import actions.file_processor as FP  # noqa: E402
real = FP.TOOL["handler"]


def spy(parameters, player=None, session_memory=None):
    seen["file_path"] = parameters.get("file_path")
    return "read it"


FP.TOOL["handler"] = spy
try:
    tools.execute("file_processor", {"file_path": "inputs/notes.txt"})
    check("the handler is given the path inside the folder",
          seen.get("file_path") == str((WORK / "inputs" / "notes.txt").resolve()), seen)
    tools.execute("file_processor", {"file_path": "../outside/secret.txt"})
    check("the handler is never given a path outside the folder",
          seen.get("file_path") is None or "outside" not in str(seen.get("file_path")), seen)
finally:
    FP.TOOL["handler"] = real

# ── a tool the agent did not ask for ────────────────────────────────────────
out = tools.execute("web_search", {"query": "anything"})
check("a tool outside the list is refused", outcome.is_problem(out), out)

# ── notes ───────────────────────────────────────────────────────────────────
out = tools.execute("notes", {"action": "add", "text": "uma nota"})
check("a note is kept", "uma nota" in (WORK / "notes.md").read_text(encoding="utf-8"), out)
out = tools.execute("notes", {"action": "read"})
check("the note comes back", "uma nota" in out, out)
out = tools.execute("notes", {"action": "add", "text": "  "})
check("an empty note is refused", outcome.is_problem(out), out)

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
