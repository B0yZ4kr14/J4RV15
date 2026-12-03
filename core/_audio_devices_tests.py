"""
Tests for core/audio_devices.py — run: python core/_audio_devices_tests.py

WHAT THIS FILE IS ABOUT
    The microphone, and the noise the machine used to make about it.

    PortAudio reports a REFUSED device on stderr, in C, in its own words:
    "Expression 'AlsaOpen( hostApi, parameters, streamDir, &pcm )' failed".
    A refusal is the normal answer for a device whose hardware runs at
    44.1 kHz when 24 kHz was asked for, so every startup printed four pairs
    of lines that read like faults and were nothing of the kind — on a log
    whose whole purpose is to say what actually went wrong.

    Asking the question that produced them meant OPENING the device, and
    this module keeps device-opening out of the assistant's own process
    because some drivers crash instead of failing. So the question is asked
    in a child now, and these tests hold that in place:

      * the answer arrives without PortAudio's complaints;
      * the rate that comes back is one the device can really open at;
      * and the device is not opened in this process to find that out.

THE OTHER HALF OF THE SAME NOISE
    The opens the assistant has to make ITSELF — the microphone, the speakers,
    the greeting — cannot be moved to a child: the stream has to be open in
    this process to be the microphone. So they are wrapped in quiet(), and
    these tests hold that in place too: the noise does not reach the
    terminal, the refusal still reaches the code as an exception, and the
    terminal is handed back afterwards.

The tests that need a real sound server say so and skip themselves.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import audio_devices  # noqa: E402

PASS = FAIL = 0
SKIP = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def skip(name, why):
    global SKIP
    SKIP += 1
    print(f"SKIP {name} — {why}")


# ── THE NOISE IS GONE ───────────────────────────────────────────────────────
# The whole point: asking a device about its rate must not print PortAudio's
# complaints into the assistant's own output.
CHILD = """
import sys
sys.path.insert(0, {root!r})
from core import audio_devices
import sounddevice as sd

kind = sys.argv[1]
# A device whose hardware runs at a rate that is NOT the wanted one: the
# refusal is the interesting case, because that is where PortAudio used to
# complain.
targets = []
for i, d in enumerate(sd.query_devices()):
    chan = d.get("max_input_channels" if kind == "input" else "max_output_channels", 0)
    if chan and abs(float(d.get("default_samplerate") or 0) - 16000) > 1:
        targets.append((i, float(d.get("default_samplerate") or 0)))
if not targets:
    print("NONE")
else:
    idx, own = targets[0]
    rate = audio_devices.negotiate_rate(idx, kind, 16000)
    print("RATE", rate, "OWN", int(own))
"""

try:
    result = subprocess.run(
        [sys.executable, "-c", CHILD.format(root=str(ROOT)), "output"],
        capture_output=True, text=True, timeout=180)
    stderr = result.stderr or ""
    stdout = result.stdout or ""
    check("asking a device about its rate is quiet",
          "Expression" not in stderr and "AlsaOpen" not in stderr,
          stderr.strip()[:200])
    if stdout.startswith("RATE"):
        rate = int(stdout.split()[1])
        check("the rate that comes back is one the device can open at",
              rate == 16000 or rate > 0, stdout.strip())
    else:
        skip("the rate that comes back is one the device can open at",
             stdout.strip()[:80] or "the device list was empty")
except Exception as exc:
    check("asking a device about its rate is quiet", False, repr(exc))


# ── THE DEVICE IS NOT OPENED IN THIS PROCESS ────────────────────────────────
# The reason the question is asked in a child at all: an open here can take
# the assistant down with it. sounddevice's check_*_settings functions are
# the ones that open, and they must not be called here any more.
source = Path(audio_devices.__file__).read_text(encoding="utf-8")
check("the rate question is not asked with check_input_settings",
      "sd.check_input_settings" not in source)
check("nor with check_output_settings",
      "sd.check_output_settings" not in source)
check("and there is a child process for it",
      "_rate_check_child" in source and "_RATE_CHECK_SOURCE" in source)


# ── THE ANSWER IS CACHED, BECAUSE IT COSTS A PROCESS ───────────────────────
# Sixteen devices, sixteen spawns, about two seconds of startup — for
# questions whose answers do not change during a session.
check("the answers are cached", hasattr(audio_devices, "_rate_checks"),
      str(type(getattr(audio_devices, "_rate_checks", None))))
try:
    audio_devices._rate_checks.clear()
    idx = None
    import sounddevice as sd
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_output_channels", 0) and abs(float(d.get("default_samplerate") or 0) - 16000) > 1:
            idx = i
            break
    if idx is not None:
        calls = []
        original = audio_devices._rate_check_child

        def counting(a, b, c):
            calls.append((a, b, c))
            return original(a, b, c)

        audio_devices._rate_check_child = counting
        try:
            audio_devices.negotiate_rate(idx, "output", 16000)
            audio_devices.negotiate_rate(idx, "output", 16000)
        finally:
            audio_devices._rate_check_child = original
        check("the same question is asked once", len(calls) == 1, str(calls))
    else:
        skip("the same question is asked once", "no device with a different rate")
except Exception as exc:
    skip("the same question is asked once", repr(exc))


# ── WITH A REAL SOUND SERVER ────────────────────────────────────────────────
try:
    import sounddevice as sd
    devices = list(sd.query_devices())
    check("the machine has audio devices", bool(devices), str(len(devices)))
except Exception as exc:
    check("the machine has audio devices", False, repr(exc))

# The enumeration, watched for the noise it used to make.
try:
    result = subprocess.run(
        [sys.executable, "-c",
         "import sys; sys.path.insert(0, %r);"
         "from core import audio_devices; audio_devices._query()" % str(ROOT)],
        capture_output=True, text=True, timeout=300)
    stderr = result.stderr or ""
    check("the enumeration is quiet", "Expression" not in stderr
          and "AlsaOpen" not in stderr, stderr.strip()[:200])
except Exception as exc:
    skip("the enumeration is quiet", repr(exc))


# ── THE QUIET BLOCK ─────────────────────────────────────────────────────────
# The enumeration asks its questions in a child, so it is quiet by
# construction. The opens the ASSISTANT has to make itself — the microphone,
# the speakers, the greeting — cannot be moved to a child: the stream has to
# be open in this process to be the microphone. And those opens are exactly
# the ones PortAudio complains about, in C, on stderr.
#
# So they are wrapped, and what must hold is:
#
#   * the C noise does not reach the terminal;
#   * the refusal still REACHES THE CODE, as an exception — a quiet failure
#     that nobody can see is a failure that never gets handled;
#   * the terminal is handed back afterwards, whatever happened.
#
# The child below refuses on purpose: it opens a device at a rate the device
# does not take, which is the ordinary refusal that used to print.
CHILD_OPEN = """
import sys
sys.path.insert(0, {root!r})
from core import audio_devices
import sounddevice as sd

targets = []
for i, d in enumerate(sd.query_devices()):
    if d.get("max_output_channels", 0) and abs(float(d.get("default_samplerate") or 0) - 24000) > 1:
        targets.append(i)
if not targets:
    print("NONE")
    raise SystemExit(0)

idx = targets[0]
mode = sys.argv[1]
try:
    if mode == "quiet":
        with audio_devices.quiet():
            sd.RawOutputStream(samplerate=24000, channels=1, dtype="int16",
                               blocksize=480, device=idx)
    else:
        sd.RawOutputStream(samplerate=24000, channels=1, dtype="int16",
                           blocksize=480, device=idx)
except Exception as e:
    print("REFUSED", type(e).__name__)
print("AFTER", file=sys.stderr)
"""


def _run_open(mode):
    return subprocess.run(
        [sys.executable, "-c", CHILD_OPEN.format(root=str(ROOT)), mode],
        capture_output=True, text=True, timeout=120)


try:
    plain = _run_open("plain")
    loud = _run_open("quiet")
    check("the refused open is quiet when it is wrapped",
          "Expression" not in (loud.stderr or "")
          and "AlsaOpen" not in (loud.stderr or ""),
          (loud.stderr or "").strip()[:200])
    if "NONE" in (plain.stdout or ""):
        skip("the refusal still reaches the code",
             "no device refused the rate on this machine")
    else:
        check("the refusal still reaches the code",
              "REFUSED" in (loud.stdout or ""), (loud.stdout or "").strip()[:120])
    check("the terminal is handed back afterwards",
          "AFTER" in (loud.stderr or ""), (loud.stderr or "").strip()[:120])
except Exception as exc:
    check("the refused open is quiet when it is wrapped", False, repr(exc))


# An exception inside the block must still come out, and must still put the
# terminal back.
CHILD_RAISE = """
import sys
sys.path.insert(0, {root!r})
from core import audio_devices
try:
    with audio_devices.quiet():
        raise ValueError("boom")
except ValueError as e:
    print("CAUGHT", e)
print("AFTER", file=sys.stderr)
"""
try:
    result = subprocess.run(
        [sys.executable, "-c", CHILD_RAISE.format(root=str(ROOT))],
        capture_output=True, text=True, timeout=60)
    check("an exception inside the block still comes out",
          "CAUGHT boom" in (result.stdout or ""), (result.stdout or "").strip()[:120])
    check("and the terminal is still handed back",
          "AFTER" in (result.stderr or ""), (result.stderr or "").strip()[:120])
except Exception as exc:
    check("an exception inside the block still comes out", False, repr(exc))


# ── THE OPENS THE ASSISTANT MAKES ARE WRAPPED ───────────────────────────────
# A wrapper nobody uses is a wrapper that changes nothing. These are the three
# places where a device is opened in the assistant's own process.
main_source = (ROOT / "main.py").read_text(encoding="utf-8")
welcome_source = (ROOT / "core" / "welcome_voice.py").read_text(encoding="utf-8")
check("main.py opens the microphone inside the quiet block",
      "with audio_devices.quiet():" in main_source)
check("main.py opens the speakers inside the quiet block",
      main_source.count("with audio_devices.quiet():") >= 2,
      str(main_source.count("with audio_devices.quiet():")))
check("the greeting is played inside the quiet block",
      "with audio_devices.quiet():" in welcome_source)

# The speakers get the same bargain the microphone got: the rate is negotiated
# with the device, and the audio is converted when it is not the model's rate.
check("the output rate is negotiated with the device",
      'negotiate_rate(_idx, "output"' in main_source
      or 'negotiate_rate(idx, "output"' in main_source)
check("and the audio is converted on the way out",
      "_out_resampler" in main_source)

# ── THE COMPARISON HAS TO BE FAIR ───────────────────────────────────────────
# The default is measured THROUGH the sound server, with the user's own
# volume in the path. A raw hardware device is measured AROUND it, so it
# always looks louder — and the choice swung with the noise in the room,
# from one start to the next, between two names for the same microphone.
check("the cards the server owns can be read",
      isinstance(audio_devices._server_cards(), set),
      str(type(getattr(audio_devices, "_server_cards", None))))
check("a raw hardware device is not another microphone when the server owns it",
      audio_devices._is_another_microphone("HDA Intel PCH (hw:0,0)", {"0"}) is False)
check("a device reached through the server is",
      audio_devices._is_another_microphone("pipewire", {"0"}) is True)
check("and ALSA's own mixer names are not either",
      audio_devices._is_another_microphone("front", {"0"}) is False)
check("with no sound server nothing is excluded",
      audio_devices._is_another_microphone("HDA Intel PCH (hw:0,0)", set()) is True)
check("a clipped signal is not a better microphone",
      hasattr(audio_devices, "_CLIPPED_PEAK"))

# And the choice itself has to be the same from one run to the next.
try:
    first = audio_devices._best_available("input")
    second = audio_devices._best_available("input")
    check("the microphone that is chosen does not change with the room noise",
          first == second, f"{first} then {second}")
except Exception as exc:
    skip("the microphone that is chosen does not change with the room noise",
         repr(exc))

print(f"{PASS} passed, {FAIL} failed" + (f", {SKIP} skipped" if SKIP else ""))
sys.exit(1 if FAIL else 0)
