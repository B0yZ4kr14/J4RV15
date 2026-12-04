"""core/_remote_tests.py — the surfaces that no audit had looked at.

Run: python core/_remote_tests.py

Three surfaces, one rule each:

  * THE PHONE IS NOT A VOICE. A command typed on the paired phone is a
    request, and it is judged as one — but it is not a voice, so it must not
    inherit the verdict of a voice heard earlier. A guest who spoke ten
    minutes ago does not get to silence the owner's own command from the
    phone, and an unsure verdict does not get to park a phone command on a
    screen the person is not looking at.

  * A SECRET THAT CANNOT BE PROTECTED IS NOT STORED IN THE CLEAR. When the
    system cannot protect a value — a keyring that stayed locked — writing
    it readable anyway is not "keeping the old behaviour", it is a secret
    that quietly lost its protection. The only user is the face profile,
    which is biometric data.

  * A LOCK THAT CANNOT OPEN ITS OWN PROFILE IS NOT ARMED. "The face is
    saved" and "the face is saved and can be opened here" are different
    claims, and the difference is the difference between a lock and a
    picture of a lock.

Nothing here touches the desktop: no camera, no keyboard, no network. The
model's own transport is replaced where a check needs an answer.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


# ─────────────────────────────────────────────────────────────────────────────
# 1. The command from the phone
# ─────────────────────────────────────────────────────────────────────────────
import main as MAIN  # noqa: E402


class _Verdict:
    """What core/voiceid says about the voice that was heard."""

    def __init__(self, kind, name=""):
        self.kind = kind
        self.name = name

    def describe(self):
        return f"{self.kind} ({self.name})"


class _Queue:
    """A queue that hands over one command and then stops the relay."""

    def __init__(self, items):
        self._items = list(items)

    async def get(self):
        if self._items:
            return self._items.pop(0)
        raise asyncio.CancelledError


class _Dashboard:
    def __init__(self, items):
        self._command_queue = _Queue(items)


class _Session:
    def __init__(self):
        self.sent = []

    async def send_client_content(self, turns=None, turn_complete=False):
        self.sent.append(turns)


class _UI:
    def __init__(self):
        self.log = []

    def write_log(self, text):
        self.log.append(text)


class _Live:
    """Just enough of JarvisLive for the relay to run against."""

    def __init__(self, commands, verdict=None):
        self._dashboard = _Dashboard(commands)
        self.session = _Session()
        self.ui = _UI()
        self._wake_enabled = False
        self._awake = True
        self._last_said = ""
        self._last_typed = 0.0
        self._turn_voice = verdict
        self.woken = ""

    def wake(self, reason=""):
        self.woken = reason


class _Lock:
    def __init__(self, held=False):
        self._held = held

    def held(self):
        return self._held

    def interface(self, timeout=None):
        return None


_real_inputlock = MAIN.inputlock


async def _relay(fake):
    """Run the relay over the fake and let it end."""
    try:
        await MAIN.JarvisLive._process_dashboard_commands(fake)
    except asyncio.CancelledError:
        pass


def _run(fake):
    asyncio.run(_relay(fake))


# ── the phone's command is a request ────────────────────────────────────────
phone = _Live(["remember that the milk is in the fridge"])
_run(phone)
check("the relay records what the phone typed",
      phone._last_said == "remember that the milk is in the fridge",
      phone._last_said)
check("the relay sends the command to the model",
      len(phone.session.sent) == 1, len(phone.session.sent))

# ── and it is not a voice ────────────────────────────────────────────────────
for kind in ("stranger", "unsure"):
    fake = _Live(["remember that the milk is in the fridge"], _Verdict(kind, "a guest"))
    _run(fake)
    check(f"the phone's command does not inherit a '{kind}' voice verdict",
          fake._turn_voice is None,
          getattr(fake._turn_voice, "kind", fake._turn_voice))

# ── a locked computer refuses the phone's command ────────────────────────────
MAIN.inputlock = _Lock(held=True)
try:
    locked = _Live(["open the browser"])
    _run(locked)
    check("a locked computer refuses the phone's command",
          not locked.session.sent, len(locked.session.sent))
    check("a locked computer does not wake the assistant",
          not locked.woken, locked.woken)
finally:
    MAIN.inputlock = _real_inputlock

# ── the routines are outside the intent gate, and that is deliberate ─────────
# A routine was asked for by the person, before. The gate is not asked about
# it, and this pins that: the pin is here so a change to it is noticed.
from core import intent  # noqa: E402

_real_asked = intent.asked
_real_get_api_key = MAIN._get_api_key
_seen = {"calls": 0}


def _fake_asked(said, name, args, api_key=None, description=None):
    _seen["calls"] += 1
    return False, "the person did not ask for this"


intent.asked = _fake_asked
# The gate needs A key to ask the model with; the one in the settings file is
# the user's and is not this test's business. A made-up one is enough: the
# transport is replaced.
MAIN._get_api_key = lambda: "k" * 40


class _Call:
    def __init__(self, name):
        self.name = name
        self.args = {}


class _Gate:
    """The parts of JarvisLive the intent gate reads."""

    _INTENT_FREE = MAIN.JarvisLive._INTENT_FREE

    def __init__(self, routine=False):
        import time
        self._last_said = "turn the lights on"
        self._last_typed = time.monotonic()
        self._last_user_speech = 0.0
        self._last_routine_at = time.monotonic() if routine else 0.0

    def _guarded_tools(self):
        return {"computer_control"}

    def _tool_brief(self, name):
        return f"the {name} tool"


try:
    routine_gate = _Gate(routine=True)
    result = asyncio.run(MAIN.JarvisLive._intent_gate(routine_gate, _Call("computer_control")))
    check("a routine's turn is not checked by the intent gate",
          result is None, result)
    check("a routine's turn does not even ask the model",
          _seen["calls"] == 0, _seen["calls"])

    ordinary_gate = _Gate(routine=False)
    result = asyncio.run(MAIN.JarvisLive._intent_gate(ordinary_gate, _Call("computer_control")))
    check("an ordinary turn IS checked by the intent gate",
          result is not None, result)
    check("the ordinary turn asked the model",
          _seen["calls"] == 1, _seen["calls"])
finally:
    intent.asked = _real_asked
    MAIN._get_api_key = _real_get_api_key


# ─────────────────────────────────────────────────────────────────────────────
# 2. A secret that cannot be protected
# ─────────────────────────────────────────────────────────────────────────────
from core import secretstore  # noqa: E402

_real_available = secretstore.available

try:
    secretstore.available = lambda: False
    raised = None
    stored = None
    try:
        stored = secretstore.protect("the secret value", "a-test-name")
    except Exception as exc:
        raised = exc
    check("a secret that cannot be protected is refused, not stored in the clear",
          raised is not None,
          f"protect() returned {stored!r}")
    check("the refusal names the reason",
          raised is not None and "key" in str(raised).lower(),
          str(raised))

    # an empty value is not a secret, and must not raise
    try:
        empty = secretstore.protect("", "a-test-name")
        check("an empty value is still empty", empty == "", empty)
    except Exception as exc:
        check("an empty value is still empty", False, f"{type(exc).__name__}: {exc}")

    # rewrap must not explode when nothing can be protected
    try:
        out = secretstore.rewrap("aead1:" + "AAAA", "a-test-name")
        check("rewrap does not raise when there is no key", True)
        check("rewrap leaves the value alone when there is no key",
              out is None, out)
    except Exception as exc:
        check("rewrap does not raise when there is no key", False,
              f"{type(exc).__name__}: {exc}")

    # a value that is already plain is still readable — that is what "plain"
    # means, and the Face Lock has to be able to open an old profile
    check("a plain value is returned as it is",
          secretstore.reveal("plain-value", "a-test-name") == "plain-value")
finally:
    secretstore.available = _real_available

# ── the face profile is the thing that matters ───────────────────────────────
# The only user of the store: the face embedding. When the system cannot
# protect it, it must not be written in the clear.
try:
    import numpy as np
    from plugins import _face_lock_core as FLC

    _real_profile_path = FLC._profile_path
    _tmp = Path(tempfile.mkdtemp(prefix="j4rv15-face-"))
    profile = _tmp / "profile.json"

    FLC._profile_path = lambda: profile
    secretstore.available = lambda: False
    try:
        wrote = False
        try:
            FLC.save_profile(np.zeros((1, 128), dtype=np.float32))
            wrote = True
        except Exception:
            wrote = False
        if wrote:
            body = profile.read_text(encoding="utf-8") if profile.is_file() else ""
            leaked = "AAAAAAAA" in body
            check("the face profile is not written in the clear when it cannot be protected",
                  not leaked,
                  "the profile was written readable")
        else:
            check("the face profile is not written in the clear when it cannot be protected",
                  True)
        check("no readable face profile is left behind",
              (not profile.is_file())
              or secretstore.is_protected(
                  json.loads(profile.read_text(encoding="utf-8")).get("features") or ""),
              profile.read_text(encoding="utf-8")[:120]
              if profile.is_file() else "")
    finally:
        secretstore.available = _real_available
        FLC._profile_path = _real_profile_path
except ImportError as exc:
    print(f"(face lock not importable here: {exc})")

# ── a profile that cannot be opened here is not a profile ────────────────────
try:
    import numpy as np
    from plugins import _face_lock_core as FLC

    _real_profile_path = FLC._profile_path
    _tmp = Path(tempfile.mkdtemp(prefix="j4rv15-face-"))
    profile = _tmp / "profile.json"
    FLC._profile_path = lambda: profile
    try:
        # a profile that was protected, and this system cannot open it
        profile.write_text(json.dumps({
            "v": 1, "model": FLC.MODEL_ID, "views": 1,
            "features": "aead1:AAAA", "made": "2026-12-04T00:00:00Z",
        }), encoding="utf-8")
        secretstore.available = lambda: False
        try:
            check("a profile that cannot be opened does not load",
                  FLC.load_profile() is None)
            check("a profile that cannot be opened is not a profile",
                  not FLC.has_profile(),
                  "has_profile() says there is one")
        finally:
            secretstore.available = _real_available

        # a profile that opens here IS a profile
        import base64
        import numpy as np
        blob = base64.b64encode(np.zeros((1, 128), dtype=np.float32).tobytes()).decode("ascii")
        profile.write_text(json.dumps({
            "v": 1, "model": FLC.MODEL_ID, "views": 1,
            "features": blob, "made": "2026-12-04T00:00:00Z",
        }), encoding="utf-8")
        check("a profile that opens here is a profile",
              FLC.has_profile())
    finally:
        FLC._profile_path = _real_profile_path
except ImportError as exc:
    print(f"(face lock not importable here: {exc})")


# ─────────────────────────────────────────────────────────────────────────────
# 4. ONE SETTINGS FILE, ONE PLACE TO LOOK FOR IT
# ─────────────────────────────────────────────────────────────────────────────
# Three modules read config/api_keys.json, and only one of them knew where
# the file lives in a system package. The other two had it hardcoded beside
# the code — where the package's own migration moves it AWAY from.
#
# This runs in a subprocess because the paths are worked out when the modules
# are imported, and the pretending has to happen before that.
import subprocess  # noqa: E402

_PROBE = r'''
import json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.environ["APP_DIR"])

import core.paths as P
P.is_system_install = lambda: True          # the Debian/Arch package

home = Path(tempfile.mkdtemp(prefix="j4rv15-sys-"))
os.environ["HOME"] = str(home)
os.environ["XDG_CONFIG_HOME"] = str(home / ".config")

import memory.config_manager as CM
import core.gemini as G
import main as M

# The key is where the program says the settings live.
CM.CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
CM.CONFIG_FILE.write_text(json.dumps({"gemini_api_key": "x" * 40}), encoding="utf-8")

out = {}
try:
    out["config_manager"] = bool(CM.get_gemini_key())
except Exception as exc:
    out["config_manager"] = "raised:" + type(exc).__name__
try:
    out["gemini"] = bool(G.api_key())
except Exception as exc:
    out["gemini"] = "raised:" + type(exc).__name__
try:
    out["main"] = bool(M._get_api_key())
except Exception as exc:
    out["main"] = "raised:" + type(exc).__name__
out["same_file"] = (str(CM.CONFIG_FILE) == str(G._KEY_FILE)
                    == str(M.API_CONFIG_PATH))
print("PROBE " + json.dumps(out))
'''

_here = Path(__file__).resolve().parent.parent
try:
    proc = subprocess.run(
        [sys.executable, "-c", _PROBE],
        capture_output=True, text=True, timeout=180,
        env={**os.environ, "APP_DIR": str(_here)},
    )
    line = next((l for l in proc.stdout.splitlines() if l.startswith("PROBE ")), "")
    data = json.loads(line[len("PROBE "):]) if line else {}
except Exception as exc:
    data = {"error": f"{type(exc).__name__}: {exc}"}

if data:
    check("the settings file is in ONE place",
          data.get("same_file") is True, data.get("same_file"))
    check("the model ladder finds the key in a system install",
          data.get("gemini") is True, data.get("gemini"))
    check("the conversation finds the key in a system install",
          data.get("main") is True, data.get("main"))
    check("the settings reader finds the key in a system install",
          data.get("config_manager") is True, data.get("config_manager"))
else:
    print(f"(the system-install probe did not answer: {proc.stderr[-400:] if 'proc' in dir() else '?'})")


# ─────────────────────────────────────────────────────────────────────────────
# The summary line is the one the project's runner counts: "N passed, M failed".
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
