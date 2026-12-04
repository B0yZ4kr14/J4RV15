"""Tests for core/confirm.py - run: python core/_confirm_tests.py

The confirmation gate is the one thing in this project that the MODEL cannot
forge: the token is issued by the interface, not by the tool call. That makes
it worth measuring, because a gate that is only believed to work is the kind
of thing that looks right and does nothing.

What is measured here:

  * the action runs ONLY after the user pressed CONFIRM, and never when the
    question was cancelled, expired or withdrawn;
  * a question that is REPLACED by another one tells its asker, instead of
    leaving it waiting for an answer that is never coming;
  * the outcome reaches the model — the assistant asks the user to confirm and
    then has to say what happened;
  * with no interface bound, nothing irreversible happens.

Nothing here touches the user's desktop: the actions under test are lambdas
that set a flag, and the interface is a fake.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import confirm  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ── THE INTERFACE IS A FAKE ──────────────────────────────────────────────────
shown: list[str] = []
hidden: list[bool] = []
logs: list[str] = []
said: list[str] = []

confirm.bind(lambda title, detail: shown.append(title),
             lambda: hidden.append(True),
             lambda msg: logs.append(msg),
             lambda text: said.append(text))


def _reset():
    shown.clear()
    hidden.clear()
    logs.clear()
    said.clear()
    confirm._pending = None


# ── NOTHING RUNS WITHOUT A CONFIRM ──────────────────────────────────────────
_reset()
ran: list[str] = []
cancelled: list[str] = []

say = confirm.request(key="k1", title="delete the tax form", detail="the 2025 one",
                      run=lambda: ran.append("deleted") or "deleted",
                      on_cancel=lambda: cancelled.append("k1"))
check("the question is announced to the model", "CONFIRMATION_PENDING" in say, say)
check("and the interface was asked", shown == ["delete the tax form"], str(shown))
check("and nothing ran yet", not ran, str(ran))
check("and the model was told not to claim it is done", "Do not claim" in say, say)

confirm.resolve(False)
time.sleep(0.2)
check("a CANCEL does not run the action", not ran, str(ran))
check("and the asker is told it was cancelled", cancelled == ["k1"], str(cancelled))
check("and the model is told too", any("nothing was done" in s for s in said), str(said))

# ── CONFIRM RUNS IT, AND THE OUTCOME IS SPOKEN ───────────────────────────────
_reset()
ran.clear()
cancelled.clear()
said.clear()
confirm.request(key="k2", title="turn off the kitchen light", detail="now",
                run=lambda: ran.append("off") or "the light is off")
confirm.resolve(True)
time.sleep(0.3)
check("a CONFIRM runs the action", ran == ["off"], str(ran))
check("and the model learns the outcome",
      any("the light is off" in s for s in said), str(said))
check("and the banner came down", hidden, str(hidden))

# ── A QUESTION REPLACED BY ANOTHER ONE ───────────────────────────────────────
# The interface shows ONE banner (gui/window.py:_show_confirm_banner hides the
# old one before showing the new), so a second question replaces the first.
# The replaced one has to be told: its asker was waiting for an answer.
_reset()
ran.clear()
cancelled.clear()
said.clear()
confirm.request(key="a", title="send the message", detail="to the boss",
                run=lambda: ran.append("A"),
                on_cancel=lambda: cancelled.append("A"))
confirm.request(key="b", title="turn off the light", detail="kitchen",
                run=lambda: ran.append("B"),
                on_cancel=lambda: cancelled.append("B"))
check("the replaced question told its asker", cancelled == ["A"], str(cancelled))
confirm.resolve(True)
time.sleep(0.3)
check("and only the newest question ran", ran == ["B"], str(ran))

# ── A QUESTION THAT EXPIRES ──────────────────────────────────────────────────
# The timeout used to be passive: the question stopped answering, and the
# CONFIRM button stayed on the HUD for the rest of the day.
_reset()
ran.clear()
cancelled.clear()
said.clear()
_hidden_before = len(hidden)
_old_timeout = confirm.TIMEOUT_SECONDS
confirm.TIMEOUT_SECONDS = 0.05
confirm.request(key="k3", title="shut down", detail="now",
                run=lambda: ran.append("ran"),
                on_cancel=lambda: cancelled.append("k3"))
time.sleep(0.4)
check("the expired question is not waiting any more",
      confirm.pending_title() == "", repr(confirm.pending_title()))
check("and its banner came off the screen", len(hidden) > _hidden_before, str(hidden))
check("and the asker was told", cancelled == ["k3"], str(cancelled))
confirm.resolve(True)
time.sleep(0.2)
check("and a late CONFIRM runs nothing", not ran, str(ran))
confirm.TIMEOUT_SECONDS = _old_timeout

# ── A QUESTION THAT IS WITHDRAWN ────────────────────────────────────────────
# Its asker stopped - but it may be holding a promise, and a promise that is
# never settled is the same silence.
_reset()
ran.clear()
cancelled.clear()
confirm.request(key="k4", title="delete the file", detail="the draft",
                run=lambda: ran.append("ran"),
                on_cancel=lambda: cancelled.append("k4"))
check("a question can be withdrawn", confirm.withdraw("k4") is True)
check("and its asker is released", cancelled == ["k4"], str(cancelled))
check("and nothing ran", not ran, str(ran))
check("and withdrawing again says there was none", confirm.withdraw("k4") is False)

# ── NO INTERFACE, NO IRREVERSIBLE ACTION ────────────────────────────────────
# A headless run, or a call that arrives before the HUD is wired, must refuse
# rather than perform something irreversible in silence.
_saved_show = confirm._show_cb
confirm._show_cb = None
try:
    _ran = []
    _said = confirm.request(key="k5", title="shut down", detail="now",
                             run=lambda: _ran.append("ran"))
    check("with no interface the action does not happen", not _ran, str(_ran))
    check("and the model is told why", "not available" in _said.lower(), _said)
finally:
    confirm._show_cb = _saved_show

# ── THE FILE ITSELF SAYS WHAT IT DOES ───────────────────────────────────────
source = Path(confirm.__file__).read_text(encoding="utf-8")
check("the module explains the design", "cannot forge" in source)
check("the module explains the one banner", "one banner" in source.lower())
check("the module explains the outcome", "report" in source)

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
