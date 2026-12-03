"""The Mark LX wiring in main.py, without starting the app - run:
    python -m core._mark60_tests

A JarvisLive is made without __init__ and given only what the pieces under
test touch: the voice decision for a sentence, the on-screen gate for a
guarded tool, habit recording, and that the new tools are discovered.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
import types as _pytypes
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main as M                       # noqa: E402
from core import voiceid as V           # noqa: E402
from core import habits as H            # noqa: E402
from core import confirm                # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


class FakeUI:
    muted = False

    def __init__(self):
        self.lines = []

    def write_log(self, t):
        self.lines.append(t)

    def set_state(self, s):
        pass


class FakeVID:
    def __init__(self, cfg):
        self.cfg = cfg
        self.learned = []
        self._enrolling = None

    def settings(self):
        return self.cfg

    def enrolling(self):
        return self._enrolling

    def learn(self, v):
        self.learned.append(v)


def make():
    j = M.JarvisLive.__new__(M.JarvisLive)
    j.ui = FakeUI()
    j._turn_voice = None
    j._guest_open_until = 0.0
    j._voiceid = FakeVID({"enabled": True, "strangers": "name", "own_voice": True,
                          "guarded_tools": ["send_message", "file_controller"]})
    j._plugin_registry = _pytypes.SimpleNamespace(guarded=lambda: {"my_plugin"})
    j.session = _pytypes.SimpleNamespace(voice_reason="")
    j._last_typed = 0.0
    j._last_routine_at = 0.0
    j._last_user_speech = time.monotonic()
    import threading as _th
    from collections import deque as _dq
    j._speaking_lock = _th.Lock()
    j._is_speaking = False
    j._spoke_until = 0.0
    j._said_recent = _dq(maxlen=60)
    return j


# ── the voice decision for one sentence ─────────────────────────────────────
j = make()
known = V.Verdict("known", name="Fatih", role="owner", score=0.8)
uns = V.Verdict("unsure", name="Fatih", role="owner", score=0.45, person_id="p1")
stg = V.Verdict("stranger", score=0.1)
own = V.Verdict("self", self_score=0.9)
check("owner answered, no note", j._voice_decide("open spotify", known) == (False, ""))
check("own voice dropped", j._voice_decide("hello", own)[0] is True)
check("drop reason given", j.session.voice_reason == "my own voice", j.session.voice_reason)
check("stranger without the name dropped", j._voice_decide("what's on tv", stg)[0] is True)
d, note = j._voice_decide("Jarvis, what time is it", stg)
check("stranger with the name answered as guest", not d and "guest" in note)
check("guest's follow-up needs no name", j._voice_decide("and tomorrow?", stg)[0] is False)
check("turn voice remembered", j._turn_voice is stg)
j._guest_open_until = 0.0
j._voiceid.cfg["enabled"] = False
check("off: a stranger is not filtered", j._voice_decide("hi", stg) == (False, ""))
check("off: own voice still caught", j._voice_decide("hi", own)[0] is True)
j._voiceid.cfg["enabled"] = True
j._voiceid._enrolling = {"name": "x"}
check("while enrolling: nobody is doubted", j._voice_decide("hi", stg) == (False, ""))
j._voiceid._enrolling = None

# ── its own words coming back are dropped, the user's are not ──────────────
j = make()
j._said_recent.append((time.monotonic(), "Let me know if you need anything else, sir."))
j._spoke_until = time.monotonic()
check("own tail echo dropped", j._voice_decide("Sir.", None)[0] is True)
check("own words dropped", j._voice_decide("Let me know if you-", None)[0] is True)
check("reason given", j.session.voice_reason == "my own words", j.session.voice_reason)
check("the user's reply kept", j._voice_decide("Yes, open Spotify", None)[0] is False)
j._spoke_until = time.monotonic() - 30
check("long after it spoke: not treated as echo", j._voice_decide("Sir.", None)[0] is False)

# ── the on-screen gate ───────────────────────────────────────────────────────
shown = []
confirm.bind(lambda t, d: shown.append((t, d)), lambda: None)
j = make()
fc = _pytypes.SimpleNamespace(name="send_message", args={"to": "Ali", "text": "hi"}, id="1")
j._turn_voice = known
check("known voice: guarded tool runs", j._voice_gate(fc) is None)
j._turn_voice = None
check("typed: runs", j._voice_gate(fc) is None)
j._turn_voice = uns
loop = asyncio.new_event_loop()
j._loop = loop
said = []
j._say_now = said.append
ran = []


async def fake_exec(fc_, voice_ok=False):
    ran.append(voice_ok)
    return _pytypes.SimpleNamespace(response={"result": "sent"})


j._execute_tool = fake_exec
reply = j._voice_gate(fc)
check("unsure voice: held for confirmation", reply and "CONFIRMATION_PENDING" in reply, reply)
check("banner shown", shown and "send_message" in shown[-1][0], shown)
check("plain tool not gated", j._voice_gate(_pytypes.SimpleNamespace(name="weather_report", args={}, id="2")) is None)
check("plugin's own guard respected",
      j._voice_gate(_pytypes.SimpleNamespace(name="my_plugin", args={}, id="3")) is not None)
confirm.resolve(False)              # cancel the plugin's
reply = j._voice_gate(fc)


def pump():
    end = time.time() + 3
    while time.time() < end and not said:
        loop.run_until_complete(asyncio.sleep(0.05))


import threading  # noqa: E402
t = threading.Thread(target=lambda: confirm.resolve(True))
t.start()
pump()
t.join()
check("confirmed: ran for real", ran == [True], ran)
check("confirmed: result reported", said and "sent" in said[-1], said)
check("confirmed: the unsure voice is learned", j._voiceid.learned == [uns])

# ── habits ───────────────────────────────────────────────────────────────────
j = make()
d = Path(tempfile.mkdtemp())
j._habits = H.Habits(lambda: {"enabled": True}, d / "h.jsonl", d / "s.json")
calls = [_pytypes.SimpleNamespace(name="open_app", args={"app_name": "Spotify"})]
j._note_habits(calls, [])
check("user's request recorded", len(j._habits._rows()) == 1)
j._last_routine_at = time.monotonic()
j._note_habits(calls, [])
check("a routine's action is not a habit", len(j._habits._rows()) == 1)
j._last_routine_at = 0.0
j._turn_voice = stg
j._note_habits(calls, [])
check("a guest's request is not a habit", len(j._habits._rows()) == 1)
j._turn_voice = None
j._last_user_speech = time.monotonic() - 300
j._note_habits(calls, [])
check("nobody asked recently: not recorded", len(j._habits._rows()) == 1)

# ── the new tools are found ─────────────────────────────────────────────────
from core.action_loader import discover_actions  # noqa: E402
reg = discover_actions(Path(M.__file__).resolve().parent / "actions", logger=lambda m: None)
names = {d["name"] for d in reg.get_tool_declarations()}
check("voice_id tool discovered", "voice_id" in names)
check("habits tool discovered", "habits" in names)
check("language tool discovered", "language" in names)

# ── a request to change the language, spoken ────────────────────────────────
# The answer to "fala ingles a partir de agora" must be in the new language,
# even when the model never calls the tool. The answer being prepared is cut
# and the request is answered again - so the microphone queue must NOT be
# drained: the rest of what was said is still the command.
j = M.JarvisLive.__new__(M.JarvisLive)
j.ui = FakeUI()
j._interrupted = False
j._flush_out = False
j.audio_in_queue = _pytypes.SimpleNamespace(
    get_nowait=lambda: None)
j._engine = None
j._turn_done_event = _pytypes.SimpleNamespace(clear=lambda: None)
j._visemes = _pytypes.SimpleNamespace(reset=lambda: None)
j._play_cursor = 0.0
j.set_speaking = lambda v: None


class _Queue:
    def __init__(self, items):
        self.items = list(items)

    def get_nowait(self):
        if not self.items:
            raise Exception("empty")
        return self.items.pop(0)

    def __bool__(self):
        return bool(self.items)


j.audio_in_queue = _Queue([b"a", b"b"])
j.interrupt(keep_microphone=True)
check("the microphone queue survives a language cut", len(j.audio_in_queue.items) == 2,
      j.audio_in_queue.items)
check("the answer is cut", j._interrupted is True)
check("the speakers are flushed", j._flush_out is True)

j.audio_in_queue = _Queue([b"a", b"b"])
j.interrupt()
check("a person interrupting still drains the queue", not j.audio_in_queue.items)

# the request is read in the user's own words, and the setting is written
from memory.config_manager import (get_speaking_language,  # noqa: E402
                                   save_speaking_language)
_saved = get_speaking_language()
try:
    tag = j._language_switch("fala ingles a partir de agora e abre o Spotify")
    check("the request is caught", tag == "en", tag)
    check("the setting is written", get_speaking_language() == "en",
          get_speaking_language())
    check("a second reading does nothing", j._language_switch("fala ingles a partir de agora") == "")

    directive = j._language_directive("fala ingles a partir de agora e abre o Spotify", tag)
    check("the directive names the language", "English" in directive, directive[:120])
    check("the directive quotes the whole request",
          "abre o Spotify" in directive, directive[:160])
    check("the directive asks for the request to be answered again",
          "Answer that request" in directive, directive[:160])

    check("no request, no tag", j._language_switch("abre o Spotify") == "")
finally:
    save_speaking_language(_saved)

# ── the end of a session is not a fault ──────────────────────────────────────
# The Live API closes a session when its time is up and says so with a GoAway
# and the code 1008. The app reconnects and carries the conversation over, so
# sixty lines of traceback for it is noise that teaches the reader to ignore
# tracebacks — and the ones that matter are ignored too.
_goaway = ("websockets.exceptions.ConnectionClosedError: received 1008 "
           "(policy violation) Connection aborted because the client failed "
           "to close the connection after receiving a GoAway signal")
check("the end of a session is recognised",
      M._is_server_closed_session(Exception(_goaway)))
check("it is recognised inside a group",
      M._is_server_closed_session(
          BaseExceptionGroup("group", [Exception(_goaway)])))
check("a real fault is not mistaken for it",
      not M._is_server_closed_session(Exception("API key not valid")))
check("a network error is not mistaken for it",
      not M._is_server_closed_session(Exception("ConnectionRefusedError")))
check("a plain error is not mistaken for it",
      not M._is_server_closed_session(ValueError("something else")))

# ── being stopped is not being killed ───────────────────────────────────────
# The app is stopped from a terminal ("jarvis-mark --stop"), by systemd, or by
# a window manager closing the session. A process that is killed outright
# never writes the session summary and never gives the microphone back, so
# the signal has to end the event loop instead.
#
# AND IT MUST NOT SEGFAULT
#   The first version called QApplication.quit() from the signal handler
#   itself, and the app died with exit 139 (SIGSEGV) every single time it
#   was stopped. A handler that touches Qt corrupts the event loop, so the
#   handler only sets a flag and a timer inside the loop does the asking.
import signal as _signal  # noqa: E402

import core.qt.QtCore as _qtc  # noqa: E402
from ui import JarvisUI  # noqa: E402


class _FakeApp:
    def __init__(self):
        self.quit_calls = 0

    def quit(self):
        self.quit_calls += 1


class _FakeSignal:
    """The slot a QTimer's timeout signal carries."""

    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)


class _FakeTimer:
    """A QTimer that does not need a QApplication to exist."""

    def __init__(self):
        self.timeout = _FakeSignal()
        self.interval = None

    def start(self, ms):
        self.interval = ms

    def stop(self):
        pass


_fake_ui = JarvisUI.__new__(JarvisUI)      # no __init__: no window, no Qt
_fake_ui._app = _FakeApp()
_fake_ui._stop_requested = False

_real_timer = _qtc.QTimer
_previous = _signal.getsignal(_signal.SIGTERM)
try:
    _qtc.QTimer = _FakeTimer
    armed = JarvisUI.install_stop_signals(_fake_ui)
    check("the stop signals are armed", armed is True)
    _handler = _signal.getsignal(_signal.SIGTERM)
    check("the handler is the one that only sets a flag",
          getattr(_handler, "__func__", None) is JarvisUI._on_stop_signal,
          str(_handler))
    check("the tick is on the event loop's timer",
          _fake_ui._stop_timer.timeout.slots, str(_fake_ui._stop_timer.timeout.slots))

    # The signal itself: it must not touch Qt.
    os.kill(os.getpid(), _signal.SIGTERM)
    time.sleep(0.1)
    check("the signal only sets a flag",
          _fake_ui._stop_requested is True)
    check("and Qt was not touched by the handler",
          _fake_ui._app.quit_calls == 0, str(_fake_ui._app.quit_calls))

    # The tick: that is where Qt is asked, from inside the loop.
    JarvisUI._on_stop_tick(_fake_ui)
    check("the tick asks Qt to leave", _fake_ui._app.quit_calls == 1,
          str(_fake_ui._app.quit_calls))
    check("and the flag is cleared",
          _fake_ui._stop_requested is False)
finally:
    _qtc.QTimer = _real_timer
    _signal.signal(_signal.SIGTERM, _previous)

print(f"\n{PASS} passed, {FAIL} failed")
sys.stdout.flush()
os._exit(1 if FAIL else 0)
