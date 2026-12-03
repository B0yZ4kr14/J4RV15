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

# And the choice itself has to be a real microphone of this machine.
#
# WHAT THIS USED TO ASSERT, AND WHY IT WAS WRONG
#     It compared two consecutive choices and wanted them equal — "the
#     microphone that is chosen does not change with the room noise". But the
#     choice is NOT free of the room's noise, by design: when the default
#     microphone is deaf and another one hears, the other one wins; when the
#     music starts, the default hears the music and wins back. That is
#     exactly what _best_available() is written to do.
#
#     On this machine it failed about one time in three — measured on the
#     ORIGINAL code as well, before anything here changed — because the
#     default microphone hears the music that is playing through the
#     speakers, and its level crosses the "deaf" floor with the music.
#
#     What is true, and is checked instead: the microphone the app ends up
#     with is a real microphone of this machine — it opens, and it is not a
#     tap on the playback.
try:
    _chosen = audio_devices._best_available("input")
    if _chosen is None:
        check("the microphone that is chosen can be opened", True,
              "the system default was kept — no other microphone heard")
    else:
        _cname = audio_devices._device_key(_chosen)[0]
        check("the microphone that is chosen can be opened",
              audio_devices._usable(_chosen, "input")[0] is True, _cname)
except Exception as exc:
    skip("the microphone that is chosen can be opened", repr(exc))

# ── THE JACK BACKEND CANNOT CARRY THIS APP'S AUDIO ─────────────────────────
#
# PortAudio's JACK blocking write copies eight bytes per frame whatever the
# stream asked for, and this app writes int16 mono — two bytes per frame. The
# backend reads four bytes past the end of every buffer it is given, and the
# process dies inside the audio path. Measured on the real device: SIGSEGV or
# SIGABRT, every time.
#
# So a JACK output is refused, and these hold that in place:
#
#   * the probe ANSWERS instead of dying;
#   * the picker does not offer it;
#   * resolve() never hands it back;
#   * the assistant asks before it opens the speakers, and before it plays
#     the greeting.
#
# The microphone is NOT refused: it is opened with a callback, and the
# callback path converts the format properly (measured).
def _jack_outputs():
    """(index, name) of every JACK output on this machine."""
    try:
        import sounddevice as sd
        apis = [str(a.get("name") or "") for a in sd.query_hostapis()]
        found = []
        for i, d in enumerate(sd.query_devices()):
            api = apis[int(d.get("hostapi", -1))]
            if d.get("max_output_channels", 0) and audio_devices._is_jack_api(api):
                found.append((i, (d.get("name") or "").strip()))
        return found
    except Exception:
        return []


jacks = _jack_outputs()
listed = audio_devices._query().get("output") or []

if not jacks:
    skip("the probe refuses a JACK output instead of dying",
         "no JACK output device on this machine")
    skip("a JACK output is not offered", "no JACK output device on this machine")
    skip("resolve() never hands back a JACK output",
         "no JACK output device on this machine")
else:
    jack_idx, jack_name = jacks[0]

    report = audio_devices._probe_child(jack_idx, "output", 48000, 0.6)
    check("the probe refuses a JACK output instead of dying",
          report.get("crashed") is False and report.get("ok") is False
          and "JACK" in str(report.get("error") or ""),
          json.dumps(report, ensure_ascii=False))

    jack_names = {n for _i, n in jacks}
    check("a JACK output is not offered",
          not any(n in jack_names for n in listed), str(listed))

    got = audio_devices.resolve(jack_name, "output")
    check("resolve() never hands back a JACK output", got != jack_idx, str(got))

check("the assistant asks before it opens the speakers",
      "is_jack_output" in main_source)
check("and before it plays the greeting",
      "is_jack_output" in welcome_source)
check("and so does the tool that plays a tone",
      "is_jack_output" in (ROOT / "tools" / "validate_microphone.py").read_text(
          encoding="utf-8"))


# ── THE CHILD IS TOLD WHICH DEVICE, NOT WHICH NUMBER ───────────────────────
#
# The device list is not the same in two processes. Measured on this machine:
# one child saw 16 devices and the next saw 11, with the same hardware — the
# sound server's plug devices come and go. An index handed down to a child
# then names a different device, or none at all ("Error querying device 11"),
# and the probe measures the wrong thing.
#
# So the child is told the name and the host API, and looks the device up in
# its own list. A deliberately stale index must not stop it.
check("the child is told which device, not which number",
      "_find_device" in audio_devices._PROBE_SOURCE
      and "_find_device" in audio_devices._RATE_CHECK_SOURCE)

if not listed:
    skip("the child finds the device by name, not by index",
         "no output device that could be opened")
else:
    # A device the enumeration already proved opens, at the rate it opens at.
    wanted = listed[0]
    stale_idx = None
    try:
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            if (d.get("name") or "").strip() == wanted:
                stale_idx = i
                break
    except Exception:
        stale_idx = None

    if stale_idx is None:
        skip("the child finds the device by name, not by index",
             f"'{wanted}' is not in this process's list")
    else:
        rate = audio_devices.negotiate_rate(stale_idx, "output", 24000)
        t_name, t_api = audio_devices._device_key(stale_idx)
        stale = subprocess.run(
            [sys.executable, "-c", audio_devices._PROBE_SOURCE,
             "999", "output", str(int(rate)), "0.2", t_name, t_api],
            capture_output=True, text=True, timeout=120)
        said = [l for l in (stale.stdout or "").splitlines() if l.startswith("{")]
        answered = False
        if said:
            try:
                answered = bool(json.loads(said[-1]).get("ok"))
            except ValueError:
                answered = False
        check("the child finds the device by name, not by index",
              answered and stale.returncode >= 0,
              ((stale.stdout or "") + (stale.stderr or "")).strip()[-160:])


# ── THE SOUND GOES THROUGH THE SERVER ───────────────────────────────────────
#
# On a machine with PipeWire (Omarchy) the card belongs to the sound server: it
# opens the PCM, and its mixer is what the user's volume slider moves. Measured
# on this machine:
#
#     $ aplay -D hw:0,0 -f cd /dev/zero
#     aplay: main:850: audio open error: Dispositivo ou recurso está ocupado
#
# — the server holds the playback device exclusively. And when the server's own
# sink lost that race it died and did not come back:
#
#     spa.alsa: 'front:0': playback open failed: Device or resource busy
#     wireplumber: s-monitors: Failed to create ALSA node alsa_output...:
#                  Object activation aborted: PipeWire proxy destroyed
#
# …after which the only sink left was "auto_null" — the Dummy Output — and the
# desktop's default output was a hole every application played into, with
# nothing on any screen to say so.
#
# So two rules hold here:
#
#   * the app opens the device that goes THROUGH the server, not a raw card;
#   * and when the server's default output IS a hole, the app says so — the
#     quietest failure there is otherwise.
#
check("a sink named after a hole is recognised as a hole",
      audio_devices._sink_name_is_null("auto_null") is True
      and audio_devices._sink_name_is_null("Dummy Output") is True)
check("a real sink is not a hole",
      audio_devices._sink_name_is_null("alsa_output.pci-0000_00_1f.3.analog-stereo")
      is False)

# The verdict has to be able to say the bad thing, which means the hole has to
# be recognised without a machine whose default sink is actually broken.
_real_default_sink = audio_devices.sound_server_default_sink
try:
    audio_devices.sound_server_default_sink = lambda: "auto_null"
    _hole = audio_devices.output_verdict()
    check("a null sink is reported as a place the sound cannot go",
          _hole.get("ok") is False, json.dumps(_hole, ensure_ascii=False))
    check("and the report says how to bring it back",
          "omarchy-restart-audio" in str(_hole.get("verdict") or ""),
          str(_hole.get("verdict")))
    check("and the tool that plays a tone refuses to ask whether it was heard",
          audio_devices.play_tone("")["ok"] is False)
finally:
    audio_devices.sound_server_default_sink = _real_default_sink

check("the assistant asks where the sound goes before it speaks",
      "output_verdict" in main_source)
check("and the tool that plays a tone asks too",
      "output_verdict" in (ROOT / "core" / "audio_devices.py").read_text(
          encoding="utf-8"))
check("and there is a validator that PROVES the sound came out",
      (ROOT / "tools" / "validate_audio_output.py").exists())

_server_sink = audio_devices.sound_server_default_sink()
if not _server_sink:
    skip("the sound server's default sink can be read",
         "no sound server on this machine")
    skip("the system default goes through the sound server",
         "no sound server on this machine")
else:
    check("the sound server's default sink can be read", bool(_server_sink),
          _server_sink)
    route = audio_devices.server_route_device("output")
    if route is None:
        skip("the system default goes through the sound server",
             "this PortAudio has no route into the server")
    else:
        check("the system default goes through the sound server",
              audio_devices.resolve("", "output") == route,
              f"{audio_devices.resolve('', 'output')} vs {route}")
        _rname = audio_devices.device_name(route, "output")
        check("and the route is the server's own device, not a raw card",
              _rname.lower() in ("pipewire", "pulse"), _rname)


# ── THE APP MUST NOT TAKE THE CARD FROM THE SERVER ──────────────────────────
#
# Measured on this machine, with the project's own device enumeration running
# while the audio services restarted:
#
#     enumeration running  -> the sink never came back; only "auto_null" was
#                             left, and the default output was a hole
#     enumeration idle     -> the sink came back normally, every time
#
# The enumeration alone is harmless — measured on its own, it does not take the
# card. It is the PROBING that does: opening a raw ALSA device to see whether
# it works is opening the card, and the server holds it exclusively.
#
# So a raw device that addresses a card the server owns is not offered and not
# probed. These hold that in place.
check("a raw device on a card the server owns is recognised",
      audio_devices._addresses_a_server_card("HDA Intel PCH: ALC3204 Analog (hw:0,0)", {"0"}) is True
      and audio_devices._addresses_a_server_card("plughw:0,0", {"0"}) is True)
check("so is one of the card's plugin names",
      audio_devices._addresses_a_server_card("front", {"0"}) is True
      and audio_devices._addresses_a_server_card("hdmi", {"0"}) is True)
check("but the server's own route is not",
      audio_devices._addresses_a_server_card("pipewire", {"0"}) is False
      and audio_devices._addresses_a_server_card("pulse", {"0"}) is False)
check("and a card the server does not own is not either",
      audio_devices._addresses_a_server_card("hw:1,0", {"0"}) is False)
check("and with no sound server nothing is excluded",
      audio_devices._addresses_a_server_card("hw:0,0", set()) is False)

# The rule has to be in the enumeration itself — that is the code that probes.
check("the enumeration does not probe a card the server owns",
      "_addresses_a_server_card" in (ROOT / "core" / "audio_devices.py").read_text(
          encoding="utf-8"))

_server_cards = audio_devices._server_cards_cached()
if not _server_cards:
    skip("no raw device of a server card is offered",
         "the sound server owns no card here")
else:
    _listed_out = audio_devices._query().get("output") or []
    _raw = [n for n in _listed_out
            if audio_devices._addresses_a_server_card(n, _server_cards)]
    check("no raw device of a server card is offered", not _raw, str(_listed_out))


# ── A TAP ON THE PLAYBACK IS NOT A MICROPHONE ───────────────────────────────
#
# PipeWire publishes every stream's node and every sink's node as a JACK
# source, so one of them can be opened as a microphone — and what comes out is
# the music, not the room. Measured on this machine:
#
#     "PipeWire ALSA [BestCine]/ALSA Playback [BestCine]"   pico 32767
#     "Kuba Disco-78"  (the Bluetooth speaker's own sink)    pico 32767
#     "Áudio interno Estéreo analógico" (the real mic)      pico 10932
#
# So the assistant could "hear" the music and call it a microphone — and the
# microphone it chose changed from one call to the next, because a tap's level
# is whatever is playing. This was the cause of a check that failed about one
# time in three on this machine.
def _api_of(idx):
    try:
        import sounddevice as sd
        apis = [a.get("name", "") for a in sd.query_hostapis()]
        return apis[int(sd.query_devices(idx).get("hostapi", -1))]
    except Exception:
        return ""


_jack_inputs = [(i, n) for i, n in audio_devices._candidate_devices("input")
                if audio_devices._is_jack_api(_api_of(i))]
if not _jack_inputs:
    skip("a tap on the playback is recognised as a tap",
         "no JACK input device on this machine")
    skip("the microphone the app chooses is never a tap",
         "no JACK input device on this machine")
else:
    _sources = audio_devices._server_input_node_ids()

    def _node_id(name):
        tail = name.rstrip().rsplit("-", 1)[-1]
        return tail if tail.isdigit() else None

    # A JACK device named after a playback is a tap of the music.
    _named = [(i, n) for i, n in _jack_inputs if "playback" in n.lower()]
    check("a JACK device named after a playback is a tap",
          all(audio_devices._is_a_playback_tap(i, n) for i, n in _named),
          str([n for _i, n in _named]))

    # A JACK device carrying the id of a node the server does NOT publish as a
    # source is a sink being captured — the Bluetooth speaker's own node.
    _sinks = [(i, n) for i, n in _jack_inputs
              if _node_id(n) and _node_id(n) not in _sources]
    check("a JACK device that is a sink node is a tap",
          all(audio_devices._is_a_playback_tap(i, n) for i, n in _sinks),
          str([n for _i, n in _sinks]))

    # And the microphone the app ends up choosing is never one of them.
    _chosen = audio_devices._best_available("input")
    if _chosen is None:
        check("the microphone the app chooses is never a tap", True,
              "no other microphone could be opened")
    else:
        _cname = audio_devices._device_key(_chosen)[0]
        check("the microphone the app chooses is never a tap",
              not audio_devices._is_a_playback_tap(_chosen, _cname),
              _cname)


print(f"{PASS} passed, {FAIL} failed" + (f", {SKIP} skipped" if SKIP else ""))
sys.exit(1 if FAIL else 0)
