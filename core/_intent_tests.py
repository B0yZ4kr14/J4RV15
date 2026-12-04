"""Tests for core/intent.py - run: python core/_intent_tests.py

The gate that asks "did the user actually ask for this?" is the one place
where a wrong reading runs the action: it is not a gate the user presses, it
is a judgement, and a judgement that is misread is a gate that lets
everything through.

What is measured here:

  * the answer is read in every shape it arrives in — a boolean, a string, a
    JSON inside a markdown fence, a JSON that is not in the first part;
  * a "no" is never turned into a "yes" by the shape of the answer;
  * the whole check has a BUDGET: a gate that holds the conversation is a
    gate that makes the assistant slower than it was before the gate;
  * when the check cannot answer, it fails OPEN — the action goes ahead and
    the assistant works as it did before.

Nothing here touches the network: the transport is replaced.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import intent  # noqa: E402

PASS = FAIL = 0

_real_urlopen = urllib.request.urlopen


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _answer(payload):
    """Make the next call answer with this payload."""
    def fake(req, timeout=None):
        return _Resp(payload)
    urllib.request.urlopen = fake


def _parts(*texts):
    return {"candidates": [{"content": {"parts": [{"text": t} for t in texts]}}]}


def _judgement(*texts):
    return _parts(*texts)


# ── THE ANSWER, IN THE SHAPE IT ARRIVES ──────────────────────────────────────
_answer(_judgement('{"asked": false, "why": "she was talking to somebody else"}'))
ok, why = intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
check("a boolean answer is honoured", ok is False, f"asked={ok} why={why}")
check("and the reason comes with it", "talking" in why, why)

_answer(_judgement('{"asked": true, "why": "she asked for it"}'))
ok, _ = intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
check("a true answer lets the action through", ok is True)

# THE STRING "false" IS A NO
_answer(_judgement('{"asked": "false", "why": "not a request"}'))
ok, _ = intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
check('a string "false" is a no, not a yes', ok is False, f"asked={ok}")

_answer(_judgement('{"asked": "no", "why": "not a request"}'))
ok, _ = intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
check('a string "no" is a no', ok is False, f"asked={ok}")

_answer(_judgement('{"asked": "true", "why": "she asked"}'))
ok, _ = intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
check('a string "true" is a yes', ok is True, f"asked={ok}")

_answer(_judgement('```json\n{"asked": false, "why": "not a request"}\n```'))
ok, _ = intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
check("a markdown fence around the answer is read", ok is False, f"asked={ok}")

_answer(_judgement("Here is the JSON you asked for:",
                   '{"asked": false, "why": "not a request"}'))
ok, _ = intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
check("an answer that is not in the first part is read", ok is False, f"asked={ok}")

# ── WHEN THE CHECK CANNOT ANSWER, IT FAILS OPEN ─────────────────────────────
_answer({"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]})
ok, why = intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
check("an answer that is not there fails open", ok is True, f"asked={ok}")
check("and says so", "unavailable" in why, why)

ok, why = intent.asked("open the door", "open_app", {"app": "x"}, api_key="", model="m")
check("with no key it fails open", ok is True, f"asked={ok}")

ok, why = intent.asked("", "open_app", {"app": "x"}, api_key="k", model="m")
check("with nothing said it fails open", ok is True, f"asked={ok}")

# A transport that raises: the check must never take the conversation down.
def _broken(req, timeout=None):
    raise OSError("the network is down")


urllib.request.urlopen = _broken
try:
    ok, why = intent.asked("open the door", "open_app", {"app": "x"},
                           api_key="k", model="m")
    check("a dead network fails open", ok is True, f"asked={ok}")
    check("and does not raise", True)
except Exception as e:
    check("a dead network does not raise", False, f"{type(e).__name__}: {e}")

# ── THE CHECK HAS A BUDGET ───────────────────────────────────────────────────
class _Hanging:
    def read(self):
        return b"{}"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _hanging(req, timeout=None):
    time.sleep(float(timeout) + 0.2)      # a server that never answers
    return _Hanging()


urllib.request.urlopen = _hanging
_t0 = time.monotonic()
intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m")
_took = time.monotonic() - _t0
check("the gate does not hold the conversation for long", _took < 6.0,
      f"{_took:.1f} s")
check("and it is the budget that decides, not the number of models",
      _took < (len(intent.MODELS) * 2 * 4.0), f"{_took:.1f} s")

# ── THE DESCRIPTION REACHES THE PROMPT ───────────────────────────────────────
_seen = {}


def _spy(req, timeout=None):
    _seen["body"] = json.loads(req.data.decode("utf-8"))
    return _Resp(_parts('{"asked": true, "why": "ok"}'))


urllib.request.urlopen = _spy
intent.asked("open the door", "open_app", {"app": "x"}, api_key="k", model="m",
             description="Opens an application on this computer")
_text = json.dumps(_seen.get("body", {}))
check("the prompt says what the tool does", "what it does" in _text, _text[:200])
check("and what it says is the description",
      "Opens an application" in _text, _text[:200])

urllib.request.urlopen = _real_urlopen

# ── THE FILE ITSELF SAYS WHAT IT DOES ────────────────────────────────────────
source = Path(intent.__file__).read_text(encoding="utf-8")
check("the module explains the design", "never worse" in source)
check("the module explains the budget", "budget" in source.lower())
check("the module explains the string answer", "inverted" in source.lower())

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
