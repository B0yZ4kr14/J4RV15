"""
Tests for actions/undo.py — run: python actions/_undo_tests.py

THE PROBLEM
    The computer_settings tool's own description ends with "Volume, mute,
    brightness and dark mode can be reversed with the `undo` tool." — the
    model is pointed at a tool that was never written.

    The stack behind it existed: five actions push onto it (files moved,
    written, created; settings changed; the persona changed). Nothing ever
    POPPED it: `undo_last()` had no caller, `history()` had no caller, and
    the "undo" inside computer_settings is Ctrl+Z sent to the app in front.

    So the readme's promise — "Say 'undo' and it reverses its own last
    action" — was not true. Measured 2026-12-04.

WHAT IS MEASURED HERE
  * the tool the description names exists, and the loader discovers it;
  * it reverses what was pushed, and says what it reversed;
  * an empty stack says so instead of pretending;
  * a failing undo is reported, not swallowed;
  * the description's promise and the registry agree — this is the check
    that would have caught it.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import undo as U  # noqa: E402
from core.action_loader import discover_actions, _validate  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ── the tool ────────────────────────────────────────────────────────────────
from actions import undo as A  # noqa: E402

rec = _validate(A, "undo.py")
check("the action passes the loader's validation", rec.valid, rec.error)
check("the action is named undo", rec.name == "undo", rec.name)

registry = discover_actions(ROOT / "actions", logger=lambda m: None)
names = {d["name"] for d in registry.get_tool_declarations()}
check("the loader discovers it", "undo" in names, sorted(names))

# The promise in the OTHER tool's description: the model is told to call a
# tool called "undo". It has to exist.
from actions import computer_settings as CS  # noqa: E402

description = str(CS.TOOL.get("description") or "")
check("computer_settings tells the model to use the undo tool",
      "`undo` tool" in description, description[-160:])
check("and the tool it names is in the registry",
      "undo" in names, sorted(names))

# ── what it does ────────────────────────────────────────────────────────────
U.clear()
U.push_undo("moved ~/Desktop/a.txt to ~/Documents", lambda: "the file is back")

check("the stack knows there is something to undo", U.can_undo())
check("and it says what", U.peek() == "moved ~/Desktop/a.txt to ~/Documents", U.peek())

answer = A.undo_action({"action": "list"})
check("the list mode answers", "status=done" in answer, answer[:160])
check("and it names what can be taken back",
      "moved" in answer, answer[:200])

answer = A.undo_action({"action": "undo"})
check("the undo succeeds", "status=done" in answer, answer[:200])
check("and it says what it reversed", "moved" in answer, answer[:200])
check("and the detail the undo returned", "back" in answer, answer[:200])
check("the stack is empty afterwards", not U.can_undo())

# ── an empty stack ──────────────────────────────────────────────────────────
answer = A.undo_action({"action": "undo"})
check("with nothing to undo it does not pretend", "status=failed" in answer, answer[:200])
check("and it says there is nothing", "nothing" in answer.lower(), answer[:200])

# ── a failing undo is reported, not swallowed ───────────────────────────────
U.clear()


def _boom():
    raise RuntimeError("the file is gone")


U.push_undo("wrote ~/notes.txt", _boom)
answer = A.undo_action({"action": "undo"})
check("a failing undo is reported", "status=failed" in answer, answer[:200])
check("and it says why", "gone" in answer, answer[:200])

# ── an unknown action ───────────────────────────────────────────────────────
answer = A.undo_action({"action": "sideways"})
check("an unknown action is refused", "status=failed" in answer, answer[:160])

U.clear()

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
