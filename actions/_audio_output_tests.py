"""
Tests for actions/audio_output.py — run: python actions/_audio_output_tests.py

WHAT THIS FILE IS ABOUT
    A voice assistant that speaks into a hole is not an assistant that speaks.
    The failure is silent in the worst way: the stream opens, the bytes are
    written, the app says it spoke, and nothing came out. Measured on this
    machine, the sound server's default output was "auto_null" — the Dummy
    Output — and the assistant spoke into it with no error anywhere and
    nothing on any screen to say so.

    So the tool answers two questions in words: where does the sound go, and
    how does it come back. These hold that in place:

      * "status" says WHERE the sound is going — and says so when there is
        nowhere for it to go;
      * "repair" restarts the sound services the way Omarchy documents it, on
        a thread, so the conversation does not wait for it;
      * and neither of them ever raises: a tool that dies is a tool that
        leaves the user with nothing.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from actions import audio_output  # noqa: E402
from core import audio_devices, outcome  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ── THE TOOL IS REGISTERED ───────────────────────────────────────────────────
check("the tool describes itself",
      audio_output.TOOL.get("name") == "audio_output"
      and callable(audio_output.TOOL.get("handler")),
      str(audio_output.TOOL.get("name")))
check("and it says what it does",
      bool(audio_output.TOOL.get("description"))
      and "repair" in str(audio_output.TOOL.get("description")))
check("and the action is one of two",
      set(audio_output.TOOL["parameters"]["properties"]["action"]["enum"])
      == {"status", "repair"})

# ── STATUS: WHERE THE SOUND GOES ─────────────────────────────────────────────
# The real answer, on this machine, is the sound server's default sink.
_real = audio_devices.sound_server_default_sink()
if not _real:
    print("SKIP status on a live sink — no sound server on this machine")
else:
    answer = audio_output.audio_output({"action": "status"})
    check("status answers", bool(answer), answer)
    check("and it names the sink the sound goes to",
          _real in answer, answer)

# The interesting answer is the bad one, and it cannot be produced by a
# machine whose default sink happens to be broken — so the sink is swapped
# under the tool's feet for the length of the check.
_real_fn = audio_devices.sound_server_default_sink
try:
    audio_devices.sound_server_default_sink = lambda: "auto_null"
    answer = audio_output.audio_output({"action": "status"})
    check("a null sink is reported as a failure", outcome.is_problem(answer),
          answer)
    check("and the report names the repair",
          "omarchy-restart-audio" in answer, answer)
finally:
    audio_devices.sound_server_default_sink = _real_fn

# ── REPAIR: IT DOES NOT BLOCK, AND IT NEVER RAISES ──────────────────────────
# The repair is a real restart of the sound services — which the whole
# machine would feel, and which the rest of the suite would run against. So
# the command is stood in for here: the tool's own code path is exercised,
# and nothing on this machine is touched.
class _Ran:
    def __init__(self):
        self.command = None

    def __call__(self, command, timeout=90):
        self.command = command
        return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()


_ran = _Ran()
_real_run = audio_output._run
_real_settle = audio_output._SETTLE_SECONDS
try:
    audio_output._run = _ran
    audio_output._SETTLE_SECONDS = 0.0
    answer = audio_output.audio_output({"action": "repair"})
    thread = audio_output._repair_thread
    if thread is not None:
        thread.join(timeout=10)
finally:
    audio_output._run = _real_run
    audio_output._SETTLE_SECONDS = _real_settle

check("repair answers at once", bool(answer), answer)
check("and says it is under way rather than done",
      "started" in answer or "UNDER WAY" in answer, answer)
check("and it does not claim the sound is back",
      "status=done" not in answer, answer)
check("and the command it ran is the one Omarchy documents",
      bool(_ran.command) and "omarchy-restart-audio" in " ".join(_ran.command),
      str(_ran.command))

answer = audio_output.audio_output({"action": "not-a-thing"})
check("an action it cannot do is refused, not guessed",
      outcome.is_problem(answer), answer)

# A player that does not exist must not take the tool down — the phone
# dashboard calls it without one.
answer = audio_output.audio_output({"action": "status"}, player=None)
check("it works with no player at all", bool(answer), answer)


print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
