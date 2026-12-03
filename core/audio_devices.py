"""
core/audio_devices.py — pick which microphone and which speakers JARVIS uses.

WHY
    Both audio streams in main.py were opened without a `device=` argument, so
    they always took whatever the operating system called "default". On a laptop
    with a built-in mic, a webcam mic and a headset that is a coin toss — and on
    Windows the default *moves on its own* the moment you plug a headset in.
    "JARVIS can't hear me" almost always means "JARVIS is listening to the
    monitor's microphone".

WHY NAMES, NOT INDICES
    sounddevice identifies devices by integer index, and those indices shift
    whenever a device appears or disappears. Storing index 3 means that after
    unplugging a USB interface the saved setting silently points at something
    else. We store the device *name* and resolve it to an index at open time.

WHY THIS IS CACHED
    `sd.query_devices()` talks to the host audio API and can take a few hundred
    milliseconds on a Windows machine with many endpoints. Mark LV learned this
    lesson the expensive way — a 2.1-second `openwakeword` import on the Qt
    thread made the settings drawer look like it was broken. So the list is
    fetched once on a background thread at startup and served from cache.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Optional

# The label shown for "let the OS decide", and the value stored in config for
# it. Empty string, so an untouched install and a deliberately-default install
# are the same thing — nothing changes for anyone who never opens the picker.
DEFAULT_LABEL = "System default"
DEFAULT_VALUE = ""

_cache: dict[str, list[str]] | None = None
_cache_lock = threading.Lock()

# Which host API each direction settled on, so resolve() opens the same endpoint
# the picker listed. Filled in by _query().
_chosen_api: dict = {"input": None, "output": None}

# The devices that were PROVEN to open, with the rate each one opens at:
# [(index, name, rate)]. Filled in by _query(), used by _best_available().
_usable_index: dict = {"input": [], "output": []}

# The cards the sound server owns, and when they were read. A card can appear
# (a USB speaker plugged in) and one can disappear, so the answer is not kept
# forever — but it is not asked again for every device either.
_server_cards_cache: Optional[set] = None
_server_cards_cache_at: float = 0.0

# The PipeWire node ids that are real inputs, and when they were read.
_server_inputs_cache: Optional[set] = None
_server_inputs_cache_at: float = 0.0

# A microphone that hears a person at arm's length delivers samples well above
# this. Below it, what arrived is silence. The number is the same one the
# settings panel uses to tell "nothing arrived" from "something arrived".
_HEARD_FLOOR = 150


# ── Keeping PortAudio's own complaints out of the log ─────────────────────────
#
# WHY
#     PortAudio reports a refusal in C, on stderr, in its own words:
#
#         Expression 'ret' failed in 'src/hostapi/alsa/pa_linux_alsa.c', line: 1742
#         Expression 'AlsaOpen( hostApi, parameters, streamDir, &pcm )' failed ...
#
#     and the refusal is very often the NORMAL answer. A device whose hardware
#     runs at 44.1 kHz, asked for 24 kHz, says no — and "no" is a fact to use,
#     not a fault to print. Reading the log, a person sees a fault list that
#     means nothing, and stops trusting the log.
#
#     It is also, in this project's own terms, a lie: the code that caused it
#     handles the refusal perfectly well (it falls back to the system default
#     and says so in plain words). What printed was the C library repeating
#     what Python had already raised as an exception.
#
# WHAT sounddevice DOES AND DOES NOT DO
#     sounddevice silences the same stream while it initialises PortAudio:
#     _initialize() redirects fd 2 to /dev/null around Pa_Initialize() and puts
#     it back afterwards. From that moment on, every refusal reaches the
#     terminal — which is why the noise appeared with every startup and never
#     with the import.
#
# WHAT THIS DOES
#     The same trick, applied to the calls that can be refused: the microphone
#     open, the speaker open, the greeting. What the block RAISES is still
#     raised, and the caller still reports it in words that mean something.
#
# THE LIMIT, STATED PLAINLY
#     The redirection is on the file descriptor, so it covers the C library as
#     well as Python — and it is process-wide: a message written by another
#     thread inside the block is lost with it. The blocks here last
#     milliseconds, and the alternative is a startup log that reads like a
#     fault list. Where a whole conversation may be printed, the block must
#     not be used; that is why this is a context manager and not a flag.
#
# WHY NOT A CHILD PROCESS
#     For the probes, a child process is the answer: some drivers CRASH instead
#     of failing, and a crash in the parent takes the assistant with it. But a
#     child cannot hold the stream open — the microphone has to be opened HERE,
#     in this process, to be the microphone. So the crash-safety of the probes
#     and the quietness of the opens are two different problems, and they are
#     solved in two different places: the probes run in a child, and the opens
#     that must happen here are wrapped in quiet().
import contextlib
import os


@contextlib.contextmanager
def quiet():
    """Hold PortAudio's stderr for the length of the block.

    Nothing inside is silenced but the chatter: an exception raised inside
    still leaves the block, and the caller still prints it in words that say
    what happened. See the note above for the limits of this.
    """
    saved = None
    devnull = None
    try:
        saved = os.dup(2)
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 2)
    except OSError:
        # A platform that will not let the descriptor be moved is a platform
        # where the noise stays. Not a reason to fail the audio.
        saved = None
    try:
        yield
    finally:
        if saved is not None:
            try:
                os.dup2(saved, 2)
            finally:
                os.close(saved)
        if devnull is not None:
            try:
                os.close(devnull)
            except OSError:
                pass


# ── Why the raw list is unusable, and what is filtered out ───────────────────
#
# `sd.query_devices()` returns one entry per (device × host API), not one per
# device. Measured on a normal Windows machine: 41 entries for what the Windows
# sound settings show as 4 microphones and 4 speakers. The same Realtek
# microphone appears four times — once each under MME, DirectSound, WASAPI and
# WDM-KS — and none of the four is labelled to say which is which.
#
# Handing that to a person is not a choice, it is a quiz. So the list is reduced
# the way the operating system's own settings panel does it:
#
#   1. ONE host API per direction — chosen by measurement, not by reasoning.
#      See the preference note below.
#   2. No pseudo-devices. "Microsoft Sound Mapper", "Primary Sound Driver",
#      ALSA's "default"/"sysdefault"/"dmix" are aliases for "whatever the OS
#      picks" — which is precisely the "System default" entry already at the top
#      of the list. Offering them again as if they were hardware is noise.
#   3. No zero-channel or unnamed entries (WASAPI reports one of each).
#   4. Deduplicated by name.
#
# Nothing is hidden that a person could actually want: the same hardware is
# still there, listed once, under the name their operating system uses for it.

# ── Preference order, which is only a starting point ─────────────────────────
#
# Two earlier versions of this file were wrong in the same way: they decided
# which host API to use by reasoning about it instead of measuring it.
#
#   v1 ranked APIs by how clean their device names were and picked WASAPI.
#      WASAPI in shared mode does not resample — the hardware runs at 48 kHz,
#      this app streams 16 kHz in and 24 kHz out, and every open failed with
#      "Invalid sample rate". The picker looked right and did nothing.
#
#   v2 added a rate check and picked DirectSound, which passes that check on
#      both sides. PortAudio's DirectSound *output* is a silent sink: the
#      stream opens, every write returns success in ~0 ms, and nothing is ever
#      heard. Same failure, one layer deeper.
#
# So this list is a preference, not a promise. Which API actually gets used is
# decided below by _usable() (open it for real) and _transport_works() (does
# audio actually move), per direction. On this platform that lands on
# DirectSound for the microphone and MME for the speakers — a split that no
# amount of reasoning would have produced.
_PREFERRED_APIS = {
    "Windows": ("directsound", "mme", "wasapi"),
    # macOS has only Core Audio, so there is nothing to disambiguate.
    "Darwin":  ("core audio",),
    # PulseAudio/PipeWire present one clean endpoint per device; raw ALSA
    # presents dozens of routing permutations of the same card.
    "Linux":   ("pulse", "pipewire", "jack", "alsa"),
}


# ── The JACK backend cannot carry this app's audio ──────────────────────────
#
# WHY
#     PortAudio's JACK host API has a blocking-write path that does not honour
#     the format the client asked for. In src/hostapi/jack/pa_jack.c:
#
#         stream->samplesPerFrame = 2;
#         stream->bytesPerFrame = sizeof(float) * stream->samplesPerFrame;
#
#     Eight bytes per frame, whatever was requested — and the FIFO it copies
#     into is a BYTE FIFO, so the length of the copy comes from that number
#     and not from the client's. This app writes int16 mono: two bytes per
#     frame. The backend reads eight. Four times the buffer.
#
# MEASURED, on this machine, against the real device
#     blocking write, int16 mono     -> SIGSEGV (11) or SIGABRT (6), every time
#     blocking write, float32 stereo -> survives, and consumes in real time
#     callback, int16 mono           -> survives
#     open and close, never writing  -> survives
#
#     The same overrun happens on the other side of the same call: the JACK
#     process callback copies eight bytes per frame into the client's buffer,
#     which is two bytes per frame wide. So the heap is corrupted as soon as
#     the stream runs — whether or not anything is ever written to it.
#
# WHY THE APP REFUSES A JACK OUTPUT INSTEAD OF ADAPTING TO IT
#     Adapting is possible — float32 stereo is the one shape the backend
#     handles correctly — but it would mean a second audio format in the
#     playback path, the greeting and the test tone, for a device that is the
#     SAME physical card this machine already reaches through ALSA and
#     PipeWire. The refusal is one rule, in one place, and every path that
#     could open a JACK output goes through it.
#
#     It is NOT the sound server's fault and not a JACK limitation: the audio
#     itself is fine on JACK. It is this PortAudio backend's blocking-write
#     path, and the app's audio does not fit it.
#
#     Nothing about the microphone is affected: the input path is a callback,
#     and the callback path converts the format properly (measured above).
#
# WHAT IS REFUSED
#     An OUTPUT device on the JACK host API. The microphone stays available:
#     it is opened with a callback, which the backend handles.


# ── The sound server owns the hardware ───────────────────────────────────────
#
# WHY
#     On a machine with PipeWire (Omarchy) or PulseAudio, the card belongs to
#     the sound server: it opens the PCM, and its mixer is what the user's
#     volume slider moves. An application that addresses the card directly —
#     "hw:0,0", "front", "plughw:0,0" — plays outside that mixer, and it
#     takes the device away from the server.
#
# MEASURED, on this machine (PipeWire 1.6.9, WirePlumber, Hyprland)
#     The server holds the playback PCM exclusively:
#         $ aplay -D hw:0,0 -f cd /dev/zero
#         aplay: main:850: audio open error: Dispositivo ou recurso está ocupado
#     and when that exclusive open happened while the server was reopening its
#     own sink, the sink died and did not come back:
#         spa.alsa: 'front:0': playback open failed: Device or resource busy
#         pw.node: (alsa_output.pci-0000_00_1f.3.analog-stereo) suspended -> error
#         wireplumber: s-monitors: Failed to create ALSA node alsa_output...:
#                      Object activation aborted: PipeWire proxy destroyed
#     After that the only sink left was "auto_null" — the Dummy Output — and
#     the desktop's default output was a hole every application played into.
#     `omarchy-restart-audio` (WirePlumber + PipeWire + pipewire-pulse) is
#     what brought the sink back.
#
# THE ROUTE THAT GOES THROUGH THE SERVER
#     PortAudio in this build has no PulseAudio host API (measured: the host
#     APIs are ALSA, OSS and JACK), so the server route is the ALSA device
#     named "pipewire" — ALSA's own plugin, which hands the stream to PipeWire
#     instead of opening the card. Measured: a tone written to it appears on
#     the monitor of the server's sink, which is how one proves the sound went
#     THROUGH the server rather than around it.
#
# WHY IT MATTERS
#     Two things change when the sound goes through the server: the user's
#     volume is in the path (the slider that moves the music moves the
#     assistant), and the application no longer competes with the server for
#     the card. That is the difference between an assistant people can hear and
#     an assistant nobody hears.

# A sink whose name says it is a hole rather than a speaker.
_NULL_SINK_NAMES = ("auto_null", "null", "dummy")


def sound_server_default_sink() -> str:
    """The sound server's default output sink. "" when there is no server.

    Asked with `pactl get-default-sink`, the same question the desktop's own
    audio panel asks — so the answer here is the answer the user sees.
    """
    if _platform_is() != "Linux":
        return ""
    import shutil
    import subprocess
    if not shutil.which("pactl"):
        return ""
    try:
        r = subprocess.run(["pactl", "get-default-sink"],
                           capture_output=True, text=True, timeout=10)
    except Exception:
        return ""
    if r.returncode != 0:
        return ""
    return (r.stdout or "").strip()


def _sink_name_is_null(name: str) -> bool:
    """Does this sink name say "a hole" rather than "a speaker"?

    Split out from default_sink_is_null() so the rule can be tested without a
    machine whose default sink happens to be broken.
    """
    low = (name or "").lower()
    return any(tok in low for tok in _NULL_SINK_NAMES)


def default_sink_is_null() -> bool:
    """Is the server's default output a hole — the sound has nowhere to go?

    THE FAILURE THIS CATCHES IS SILENT IN THE WORST WAY
        The stream opens, the bytes are written, the app says it spoke, and
        nothing came out. Measured on this machine after the sink died: the
        default was "auto_null", the Dummy Output, and every application on
        the desktop played into it without a word.

    False when there is no server to ask — a machine without one has no hole.
    """
    return _sink_name_is_null(sound_server_default_sink())


def server_route_device(kind: str) -> Optional[int]:
    """The PortAudio device that plays THROUGH the sound server.

    None when there is no server, or when the host API that reaches it is not
    there — and then the caller uses the system default, which is what it did
    before this existed.

    A host API of its own is the cleanest route (PulseAudio's, when PortAudio
    was built with it). Otherwise the route is ALSA's own plugin device, which
    is named after the server it hands the stream to.
    """
    if _platform_is() != "Linux":
        return None
    if not sound_server_default_sink():
        return None
    try:
        import sounddevice as sd
        devices = list(sd.query_devices())
        apis = [str(a.get("name") or "") for a in sd.query_hostapis()]
    except Exception:
        return None

    chan = "max_input_channels" if kind == "input" else "max_output_channels"

    for idx, dev in enumerate(devices):
        if "pulse" in _host_api_name(dev, apis).lower() and dev.get(chan, 0) > 0:
            return idx

    for idx, dev in enumerate(devices):
        if _host_api_name(dev, apis).lower() != "alsa":
            continue
        name = (dev.get("name") or "").strip().lower()
        if name in ("pipewire", "pulse") and dev.get(chan, 0) > 0:
            return idx
    return None


def output_verdict() -> dict:
    """Where does the sound go? -> {"ok", "sink", "verdict"}.

    Never raises: the answer is for the person in front of the panel, and a
    question that raises is a question with no answer.
    """
    sink = sound_server_default_sink()
    if not sink:
        return {"ok": True, "sink": "",
                "verdict": "This platform has no sound server to ask."}
    if default_sink_is_null():
        return {"ok": False, "sink": sink,
                "verdict": ("The default output is a null sink — the sound has "
                            "nowhere to go. On Omarchy: omarchy-restart-audio")}
    return {"ok": True, "sink": sink,
            "verdict": f"The sound goes to {sink}."}


def _default_alsa_card() -> str:
    """The ALSA card the plugin names ("front", "hdmi") point at.

    Read from /proc/asound/cards, where the kernel lists them in the order the
    plugins resolve them — the first one is the default. "0" is the answer on
    every machine that has a card at all, but a card that answers differently
    is a card that answers differently.
    """
    try:
        with open("/proc/asound/cards", "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and line[0].isdigit():
                    return line.split()[0]
    except Exception:
        pass
    return "0"


def _addresses_a_server_card(name: str, server_cards: set[str]) -> bool:
    """Does this device open a card the sound server already owns?

    WHY THIS IS ASKED AT ALL
        The server holds the playback device exclusively — a second open gets
        "Device or resource busy" — so a process that grabs the card first
        takes it from the server, and the server's sink is never created.

    MEASURED, on this machine, with the project's own device enumeration
    running while the audio services restarted:

        enumeration running  -> the sink never came back; only "auto_null"
                                was left, and the default output was a hole
        enumeration idle     -> the sink came back normally, every time

        And that hole is the state the desktop was found in: the default output
        was the Dummy Output, and the assistant spoke into it with nothing on
        any screen to say so.

        The enumeration itself is harmless — measured, on its own, it does not
        take the card. It is the PROBING that does: opening a raw ALSA device
        to see whether it works is opening the card.

    THE NAMES
        "hw:0,0" and "plughw:0,0" carry the card number. The plugin names
        ("front", "hdmi") do not: they are the DEFAULT card, which on a machine
        with a built-in sound card is the card the server owns.
    """
    if not server_cards:
        return False
    low = (name or "").strip().lower()
    found = re.search(r"(?:plu)?hw:(\d+)", low)
    if found:
        return found.group(1) in server_cards
    if low.startswith(_ALSA_DIRECT_NAMES):
        return _default_alsa_card() in server_cards
    return False


def _server_cards_cached(ttl: float = 5.0) -> set[str]:
    """The cards the sound server owns, remembered for a few seconds.

    The enumeration asks this once per host API per direction, and the answer
    costs a subprocess — so it is remembered, briefly. The cards do not change
    from one second to the next, but a card that appears (a USB speaker plugged
    in) has to be noticed before the next answer is wrong.
    """
    global _server_cards_cache, _server_cards_cache_at
    now = time.monotonic()
    if _server_cards_cache is not None and (now - _server_cards_cache_at) < ttl:
        return _server_cards_cache
    _server_cards_cache = _server_cards()
    _server_cards_cache_at = now
    return _server_cards_cache


def _host_api_name(dev, apis) -> str:
    """The host API a device belongs to: "ALSA", "JACK Audio Connection Kit".

    `apis` is the list of host API NAMES, in the order the host lists them —
    the same list the device's own "hostapi" index points into.
    """
    try:
        api = int(dev.get("hostapi", -1))
        if 0 <= api < len(apis):
            return str(apis[api] or "")
    except Exception:
        pass
    return ""


def _is_jack_api(name: str) -> bool:
    """Is this the JACK host API? PortAudio calls it "JACK Audio Connection Kit"."""
    return (name or "").strip().lower().startswith("jack")


def is_jack_output(idx: int | None) -> bool:
    """Is this output device on the JACK host API? None means the system default.

    The one question every path that opens a speaker asks before it opens one.
    A JACK output is refused rather than opened: PortAudio's JACK blocking
    write reads four bytes past the end of every buffer this app writes (see
    the note above), and a process that dies inside the audio path takes the
    assistant with it.
    """
    try:
        import sounddevice as sd
        if idx is None:
            idx = int(sd.query_devices(kind="output").get("index") or 0)
        dev = sd.query_devices(idx)
        apis = [str(a.get("name") or "") for a in sd.query_hostapis()]
        return _is_jack_api(_host_api_name(dev, apis))
    except Exception:
        return False


def _device_key(idx: int) -> tuple[str, str]:
    """(name, host API name) of a device — the pair that identifies it in
    ANOTHER process.

    WHY THE PAIR, AND NOT THE INDEX
        The device list is not the same in two processes. Measured on this
        machine: one child saw 16 devices and the next saw 11, with the same
        hardware — the sound server's plug devices come and go. An index
        handed down to a child then names a different device, or none at all
        ("Error querying device 11"), and the probe measures the wrong thing.

        The name and the host API are the same in both processes; the index
        is not. So the child is told WHICH device, and looks it up in its own
        list.
    """
    try:
        import sounddevice as sd
        dev = sd.query_devices(idx)
        apis = [str(a.get("name") or "") for a in sd.query_hostapis()]
        return ((dev.get("name") or "").strip(), _host_api_name(dev, apis))
    except Exception:
        return ("", "")


# ── "It opens" is not "it works" ─────────────────────────────────────────────
#
# Opening a stream successfully proves nothing. Measured, writing 2.0 s of audio:
#
#     device=None (MME)                    2.02 s   consumed in real time
#     DirectSound, any output device       0.00 s   swallowed instantly
#
# No flag or capability field reports this. The only thing that separates a real
# sink from a fake one is whether it consumes audio at the rate audio is
# consumed at — so that is what gets measured, once per host API per direction,
# on the background thread at startup, using silence.
#
# Each direction is probed **the way main.py actually uses it**. That is not a
# detail: DirectSound input passes a callback stream and fails a blocking read,
# so an earlier version of this probe rejected a microphone that works perfectly
# in the app. Probe the mode you ship, not the mode that is easier to write.
_PROBE_SECONDS = {"output": 0.6, "input": 0.35}

# Cache: {(api_name_or_None, kind): bool}
_probe_results: dict = {}


# The rate question, as a child program.
#
# WHY NOT ASK IT HERE
#     "Will this driver take 24 kHz?" is answered by sounddevice's
#     check_input_settings() / check_output_settings(), and answering it
#     OPENS the device. Two things follow from that, and both were measured
#     here:
#
#     1. IT PRINTS. PortAudio reports a refusal on stderr, in C, in its own
#        words — "Expression 'AlsaOpen( hostApi, parameters, streamDir, &pcm
#        )' failed". A refusal is the NORMAL answer for a device whose
#        hardware runs at 44.1 kHz when 24 kHz was asked for, so every
#        startup printed four pairs of lines that looked like faults and
#        were nothing of the kind. The log said "Expression 'ret' failed"
#        and a person reading it had every reason to think the sound was
#        broken.
#
#     2. IT IS UNSAFE. This module exists because some drivers crash
#        instead of failing, and the whole reason the probe below is a
#        child process is that opening such a device must not be able to
#        take the assistant with it. Asking the rate question in the
#        parent put the OPEN back into the parent — the one place where a
#        crashing driver is fatal.
#
#     So the question is asked in a child, where the answer arrives as JSON
#     and PortAudio's complaints go into a pipe nobody reads.
# ── The children are told WHICH device, not which number ────────────────────
#
# WHY
#     The device list is not the same in two processes. Measured on this
#     machine: one child saw 16 devices and the next saw 11, with the same
#     hardware — the sound server's plug devices come and go. An index handed
#     down to a child then names a different device, or none at all
#     ("Error querying device 11"), and the probe measures the wrong thing.
#
#     The NAME and the HOST API are the same in both processes; the index is
#     not. So the child is told which device, and looks it up in its own list.
#
#     Both keys are needed: the same name appears under more than one host API
#     on Windows (the same microphone under MME, DirectSound, WASAPI and
#     WDM-KS), and the name alone would not say which one was meant.
_CHILD_DEVICE = '''
def _find_device(index, wanted_name, wanted_api):
    """This device, in THIS process's list. -1 when it is not here at all."""
    if wanted_name:
        try:
            apis = [str(a.get("name") or "") for a in sd.query_hostapis()]
            for i, d in enumerate(sd.query_devices()):
                if (d.get("name") or "").strip() != wanted_name:
                    continue
                if wanted_api and apis[int(d.get("hostapi", -1))] != wanted_api:
                    continue
                return i
        except Exception:
            pass
        return -1
    return index


def _on_jack(device_index):
    """Is this device on the JACK host API?

    A JACK OUTPUT is never opened. PortAudio's JACK blocking write copies
    eight bytes per frame whatever the stream asked for, and this project
    writes int16 mono — two bytes per frame. Measured on the real device:
    SIGSEGV or SIGABRT, every time.

    The microphone is not refused: it is opened with a callback, and the
    callback path converts the format properly.
    """
    try:
        apis = [str(a.get("name") or "") for a in sd.query_hostapis()]
        dev = sd.query_devices(device_index)
        api = int(dev.get("hostapi", -1))
        if 0 <= api < len(apis):
            return apis[api].strip().lower().startswith("jack")
    except Exception:
        pass
    return False
'''

_RATE_CHECK_SOURCE = '''
import json, sys
import sounddevice as sd

idx, kind, rate = int(sys.argv[1]), sys.argv[2], int(sys.argv[3])
name = sys.argv[4] if len(sys.argv) > 4 else ""
api = sys.argv[5] if len(sys.argv) > 5 else ""
''' + _CHILD_DEVICE + '''

try:
    idx = _find_device(idx, name, api)
    if idx < 0:
        print(json.dumps({"ok": False, "error": "the device is not in this list"}))
    elif kind == "output" and _on_jack(idx):
        # The rate a JACK device runs at is the one it reports, and that is
        # also the only rate JACK has — so refusing the question costs
        # nothing.
        print(json.dumps({"ok": False, "error": "the JACK backend cannot carry this app's audio"}))
    elif kind == "input":
        st = sd.InputStream(samplerate=rate, channels=1, dtype="int16",
                            blocksize=1024, device=idx)
    else:
        st = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16",
                                blocksize=1024, device=idx)
    st.close()
    print(json.dumps({"ok": True}))
except Exception as e:
    print(json.dumps({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}))
'''

# The probe, as a child program.
#
# WHY A CHILD PROCESS
#     Some drivers do not fail — they crash. On a machine with a phantom USB
#     microphone, merely OPENING that device took PortAudio's heap with it:
#     "malloc(): invalid size (unsorted)", the process gone, and no Python
#     traceback to say which device did it. The assistant died at startup,
#     and the log said nothing a person could act on.
#
#     A question that can kill the asker has to be asked somewhere the
#     answer cannot take the assistant down. So the device is opened in a
#     child process: if the child dies, the device is unusable and the
#     assistant lives.
#
# The child is asked the question the way main.py really uses the device —
# a callback stream for the microphone, a blocking write for the speakers —
# and reports what it measured.
_PROBE_SOURCE = '''
import json, sys, time
import numpy as np
import sounddevice as sd

idx, kind, rate = int(sys.argv[1]), sys.argv[2], int(sys.argv[3])
secs = float(sys.argv[4])
name = sys.argv[5] if len(sys.argv) > 5 else ""
api = sys.argv[6] if len(sys.argv) > 6 else ""
frames = [0]
peak = [0]
''' + _CHILD_DEVICE + '''

def _cb(indata, n, *_a):
    frames[0] += n
    block = np.abs(np.frombuffer(indata, dtype=np.int16)).max() if len(indata) else 0
    if block > peak[0]:
        peak[0] = int(block)


try:
    idx = _find_device(idx, name, api)
    if idx < 0:
        print(json.dumps({"ok": False, "frames": 0, "peak": 0, "elapsed": 0.0,
                          "error": "the device is not in this list"}))
    elif kind == "output" and _on_jack(idx):
        print(json.dumps({"ok": False, "frames": 0, "peak": 0, "elapsed": 0.0,
                          "error": "the JACK backend cannot carry this app's audio"}))
    elif kind == "input":
        st = sd.InputStream(samplerate=rate, channels=1, dtype="int16",
                            blocksize=1024, device=idx, callback=_cb)
        st.start()
        time.sleep(secs)
        st.stop(); st.close()
        print(json.dumps({"ok": True, "frames": frames[0], "peak": peak[0],
                          "elapsed": secs}))
    else:
        st = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16",
                                blocksize=1024, device=idx)
        st.start()
        t0 = time.monotonic()
        st.write(bytes(int(rate * secs) * 2))      # silence — inaudible
        elapsed = time.monotonic() - t0
        st.stop(); st.close()
        print(json.dumps({"ok": True, "frames": 0, "peak": 0, "elapsed": elapsed}))
except Exception as e:
    print(json.dumps({"ok": False, "error": "%s: %s" % (type(e).__name__, e)}))
'''


def _probe_child(idx: int, kind: str, rate: int, secs: float) -> dict:
    """Ask one device a question, in a child process.

    Returns {"ok", "frames", "elapsed", "error", "crashed"}. A child that
    dies of its own accord — a signal, not an exit code — is a crash, and
    that is the answer: the device takes the driver down with it.
    """
    import json as _json
    import subprocess as _subprocess
    import sys as _sys
    # The child is told WHICH device, because an index means different things
    # in two processes (see _CHILD_DEVICE).
    name, api = _device_key(idx)
    try:
        result = _subprocess.run(
            [_sys.executable, "-c", _PROBE_SOURCE, str(int(idx)), str(kind),
             str(int(rate)), str(float(secs)), name, api],
            capture_output=True, text=True, timeout=30)
    except Exception as e:
        return {"ok": False, "frames": 0, "elapsed": 0.0,
                "error": f"the probe could not be run: {e}", "crashed": False}
    if result.returncode < 0:
        return {"ok": False, "frames": 0, "elapsed": 0.0,
                "error": f"the driver crashed (signal {-result.returncode})",
                "crashed": True}
    out = (result.stdout or "").strip().splitlines()
    for line in reversed(out):
        if line.startswith("{"):
            try:
                data = _json.loads(line)
            except ValueError:
                continue
            data.setdefault("crashed", False)
            data.setdefault("frames", 0)
            data.setdefault("elapsed", 0.0)
            data.setdefault("peak", 0)
            return data
    return {"ok": False, "frames": 0, "elapsed": 0.0, "peak": 0,
            "error": "the probe said nothing", "crashed": False}


def _transport_works(idx: int, kind: str, api_key) -> bool:
    """Does this host API actually move audio, or only pretend to?

    Probed once per API per direction and cached. Output writes silence, so the
    probe is inaudible; input reads and discards.

    The probe runs in a child process: see _PROBE_SOURCE for why a device that
    takes the driver down must not be able to take the assistant with it."""
    if api_key in _probe_results:
        return _probe_results[api_key]

    ok = False
    try:
        rate = negotiate_rate(idx, kind, _RATES.get(kind, 16000))
        secs = _PROBE_SECONDS.get(kind, 0.5)
        report = _probe_child(idx, kind, rate, secs)
        if not report.get("ok"):
            print(f"[Audio] {kind} probe of device {idx} failed: "
                  f"{report.get('error')}")
            ok = False
        elif kind == "output":
            # main.py writes with stream.write() — a real sink is rate-limited
            # by the hardware clock, a fake one swallows the buffer instantly.
            elapsed = float(report.get("elapsed") or 0.0)
            ok = elapsed > secs * 0.5
            if not ok:
                print(f"[Audio] output: host API reports success but moves no "
                      f"audio ({elapsed*1000:.0f} ms for {secs*1000:.0f} ms) "
                      f"— skipping it")
        else:
            # main.py reads through a callback — count what arrives.
            got = int(report.get("frames") or 0)
            ok = got > rate * secs * 0.3
            if not ok:
                print(f"[Audio] input: host API delivered {got} frames in "
                      f"{secs*1000:.0f} ms — skipping it")
    except Exception as e:
        print(f"[Audio] {kind} transport probe failed: {e}")
        ok = False

    _probe_results[api_key] = ok
    return ok


def _display_name(name: str, devices) -> str:
    """MME truncates device names to 31 characters, so the API that actually
    carries the audio may not be the one that can spell. If another host API
    knows a longer name that starts with this one, show that instead — the user
    reads 'Realtek HD Audio 2nd output (Realtek(R) Audio)' while the stream runs
    on the endpoint called 'Realtek HD Audio 2nd output (Re'."""
    if len(name) < 30:
        return name
    best = name
    for dev in devices:
        other = (dev.get("name") or "").strip()
        if len(other) > len(best) and other.startswith(name):
            best = other
    return best

# The rates the app opens its streams at. Defaults match main.py; main.py calls
# configure() at startup with its own constants so the two can never drift apart
# and silently reintroduce the bug above.
_RATES = {"input": 16000, "output": 24000}


def configure(input_rate: int, output_rate: int) -> None:
    """Tell this module the sample rates the audio streams will use, so the
    picker can rule out devices that cannot be opened at them.

    Drops any cached list: which devices are usable depends on the rate, so a
    list built under the old rates would be stale."""
    global _cache
    if _RATES.get("input") == int(input_rate) and _RATES.get("output") == int(output_rate):
        # Same rates: the list is still right. Dropping it anyway threw away
        # the clap launcher's standby work and made the session probe every
        # host API again (~3 s) before it could open the speakers.
        return
    _RATES["input"]  = int(input_rate)
    _RATES["output"] = int(output_rate)
    with _cache_lock:
        _cache = None


def _rate_check_child(idx: int, kind: str, rate: int) -> bool:
    """Will this driver open the device at this rate? -> yes or no.

    Asked in a CHILD PROCESS, and the answer is a boolean, because the
    refusal is the interesting part: a device whose hardware runs at 44.1
    kHz will not take 24 kHz, and that is a fact to be used, not an error
    to be printed. In the parent, PortAudio printed that refusal as a
    failure of its own ("Expression 'AlsaOpen ... failed") and every
    startup carried four pairs of lines that looked like faults.

    The child is also where the open has to be: some drivers crash instead
    of failing, and the whole reason this module probes in a child is that
    such a device must not be able to take the assistant down.
    """
    import json as _json
    import subprocess as _subprocess
    import sys as _sys
    # The child is told WHICH device, because an index means different things
    # in two processes (see _CHILD_DEVICE).
    name, api = _device_key(idx)
    try:
        result = _subprocess.run(
            [_sys.executable, "-c", _RATE_CHECK_SOURCE, str(int(idx)),
             str(kind), str(int(rate)), name, api],
            capture_output=True, text=True, timeout=20)
    except Exception:
        return False
    for line in reversed((result.stdout or "").strip().splitlines()):
        if line.startswith("{"):
            try:
                return bool(_json.loads(line).get("ok"))
            except ValueError:
                continue
    return False


# The answer to "will it take this rate?" for one device. The question is
# asked once per device and rate: it costs a child process, and the
# devices do not change their minds during a session.
_rate_checks: dict[tuple[int, str, int], bool] = {}


def _rate_check(idx: int, kind: str, rate: int) -> bool:
    key = (int(idx), str(kind), int(rate))
    if key not in _rate_checks:
        _rate_checks[key] = _rate_check_child(idx, kind, rate)
    return _rate_checks[key]


def negotiate_rate(idx: int, kind: str, wanted: int) -> int:
    """The rate this device will really open at.

    WHY THIS IS ASKED OF THE DEVICE
        The app speaks 16 kHz to the model, and it used to open the
        microphone at 16 kHz whatever the hardware said. On a machine whose
        microphone only runs at 44.1 kHz that is not a conversion, it is a
        refusal: PortAudio answers "Invalid sample rate" and the microphone
        is never opened.

        And the refusal is quiet, which is the worst kind. The fallback is
        the system default, which on that machine DOES open at 16 kHz — and
        records pure silence, because the sound server owns the real device
        and the ALSA bridge sees nothing. The assistant then listens, hears
        nothing and says nothing, with no error anywhere: an assistant that
        is deaf.

        So the rate is negotiated: the wanted one if the driver will take
        it, and the device's own rate if it will not. The audio is then
        converted on the way to the model (core/resample.py).

    The device's own rate is the answer rather than a list of guesses
    because it is the rate the driver says the device runs at — and a
    device that runs at 48 kHz will usually open at 48 kHz and at nothing
    else.

    THE QUESTION IS ASKED IN A CHILD PROCESS
        Asking it here means opening the device here, and two things come
        of that: PortAudio prints the refusal on stderr in C ("Expression
        'AlsaOpen ... failed"), which put four pairs of what looked like
        faults in every startup log; and an open in the parent is exactly
        the thing this module keeps out of the parent, because some drivers
        crash instead of failing. See _rate_check_child().
    """
    wanted = int(wanted)
    try:
        import sounddevice as sd
        info = sd.query_devices(idx)
        own = int(float(info.get("default_samplerate") or 0) or 0)
    except Exception:
        return wanted
    if own <= 0:
        return wanted
    if abs(own - wanted) < 1:
        return wanted
    # Ask the driver whether it will take the wanted rate after all — a
    # device can support more than the rate it defaults to.
    if _rate_check(idx, kind, wanted):
        return wanted
    return own


def capture_rate(device: Optional[int] = None) -> int:
    """The rate the microphone must really be opened at.

    The rate the model speaks (16 kHz) when the device will take it, and the
    device's own rate when it will not — in which case the audio is converted
    on the way in (core/resample.py). `device` None means "the system
    default", which is asked about as such.
    """
    wanted = _RATES.get("input", 16000)
    try:
        import sounddevice as sd
        if device is None:
            info = sd.query_devices(kind="input")
            idx = int(info.get("index") or 0)
        else:
            idx = int(device)
    except Exception:
        return wanted
    return negotiate_rate(idx, "input", wanted)


def _usable(idx: int, kind: str) -> tuple[bool, int]:
    """Can this device actually be opened at the rate we need? -> (yes, rate).

    The rate comes back with the answer because it was negotiated on the way
    to it, and a caller that has just PROVED a device works at a rate is
    the only caller that should then use that rate.

    Deliberately opens a real stream rather than asking
    `check_output_settings`, because that function lies: it passed for an MME
    endpoint that then failed to open with "The specified format is not
    supported or cannot be translated" [MME error 32]. Opening and immediately
    closing costs milliseconds and is the only answer that holds.

    The rate is negotiated first (negotiate_rate), because a device that
    only runs at 44.1 kHz is perfectly usable — the audio is converted on
    the way to the model — and refusing it here is what left the assistant
    deaf on that machine.

    The opening happens in a CHILD PROCESS: some drivers crash instead of
    failing, and a crash here would take the whole assistant with it.

    The probe LISTENS for as long as the real probe does, and that matters:
    a driver that corrupts its heap while the stream runs shows nothing at
    the open and dies a second later, so a probe that only opened the device
    would pass a microphone that is about to take the assistant down."""
    try:
        rate = negotiate_rate(idx, kind, _RATES.get(kind, 16000))
    except Exception:
        return False, _RATES.get(kind, 16000)
    report = _probe_child(idx, kind, rate, _PROBE_SECONDS.get(kind, 0.35))
    if report.get("crashed"):
        print(f"[Audio] device {idx} takes the driver down with it — skipped")
    return bool(report.get("ok")), rate


# Aliases for "the default device" and internal routing endpoints. Matched
# case-insensitively as substrings against the device name.
_PSEUDO_DEVICES = (
    "sound mapper",        # Windows MME
    "primary sound",       # Windows DirectSound ("Primary Sound Capture Driver")
    "sysdefault",          # ALSA
    "default",             # ALSA / PulseAudio alias
    "dmix", "dsnoop",      # ALSA software mixing plugins
    "surround",            # ALSA channel-layout permutations of one card
    "samplerate", "speexrate", "upmix", "vdownmix", "null",
)


def _is_pseudo(name: str) -> bool:
    low = name.lower()
    return any(tok in low for tok in _PSEUDO_DEVICES)


def _query() -> dict[str, list[str]]:
    """Return {'input': [names...], 'output': [names...]}. Never raises.

    Only real, selectable devices — see the note above."""
    out: dict[str, list[str]] = {"input": [], "output": []}
    try:
        import platform
        import sounddevice as sd

        devices = list(sd.query_devices())
        try:
            apis = [a.get("name", "") for a in sd.query_hostapis()]
        except Exception:
            apis = []

        preferred = _PREFERRED_APIS.get(platform.system(), ())
        server_cards = _server_cards_cached()

        def _collect(api_filter, kind) -> list[tuple[int, str, int]]:
            """(index, name, rate) for named, non-pseudo devices on one side
            that can be opened at the rate that side runs at."""
            chan = "max_input_channels" if kind == "input" else "max_output_channels"
            found, seen = [], set()
            for idx, dev in enumerate(devices):
                name = (dev.get("name") or "").strip()
                if not name or _is_pseudo(name) or name in seen:
                    continue
                if dev.get(chan, 0) <= 0:
                    continue
                # A JACK output cannot carry this app's audio: PortAudio's JACK
                # blocking write reads four bytes past the end of every buffer
                # it is given (measured — see the note on the JACK backend).
                # Refused here, so such a device is neither listed nor probed.
                # The microphone is not affected: it is opened with a callback.
                if kind == "output" and _is_jack_api(_host_api_name(dev, apis)):
                    continue
                if kind == "output" and _addresses_a_server_card(
                        name, server_cards):
                    # Opening a raw card to see whether it works is TAKING the
                    # card from the server — measured: with this probing, the
                    # server's sink never came back (see the note above).
                    continue
                if api_filter is not None:
                    api = apis[dev["hostapi"]].lower() if dev.get("hostapi", -1) < len(apis) else ""
                    if api_filter not in api:
                        continue
                seen.add(name)
                found.append((idx, name))
            # The devices are probed in PARALLEL, and each probe is a child
            # process. One after another they would take seconds — and the
            # settings drawer asks for this list on the Qt thread, so a
            # frozen window would be the price of a slow answer.
            #
            # THE RATE IS NEGOTIATED IN HERE TOO, AND THAT IS THE POINT
            #     Negotiating means asking the driver whether it will take
            #     the wanted rate, and that question is asked in a child
            #     process of its own (see _rate_check_child). Asked here,
            #     in the collection loop, those children came one after
            #     another: sixteen devices, sixteen process spawns, about
            #     two seconds of startup spent waiting for answers about
            #     rates that the probe immediately after would have
            #     answered anyway.
            #
            #     So the negotiation happens inside the worker, in parallel
            #     with the other devices' probes, and the rate comes back
            #     with the answer — proved, not guessed.
            if not found:
                return []
            try:
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=6) as pool:
                    usable = list(pool.map(lambda item: _usable(item[0], kind), found))
            except Exception:
                usable = [_usable(idx, kind) for idx, _n in found]
            return [(idx, name, rate) for (idx, name), (good, rate)
                    in zip(found, usable) if good]

        # Each direction picks its own host API. They are genuinely different
        # problems — on Windows the microphone works on DirectSound while the
        # speakers only work on MME — and a single global choice cannot be right
        # for both.
        for kind in ("input", "output"):
            for api_filter in list(preferred) + [None]:
                found = _collect(api_filter, kind)
                if not found:
                    continue
                # One probe per API per direction, cached, on this thread.
                if not _transport_works(found[0][0], kind, (api_filter, kind)):
                    continue
                _chosen_api[kind] = api_filter
                out[kind] = [_display_name(n, devices) for _i, n, _r in found]
                _usable_index[kind] = [(i, n, r) for i, n, r in found]
                break
            if out[kind]:
                print(f"[Audio] {kind}: using "
                      f"{_chosen_api[kind] or 'any host API'} "
                      f"({len(out[kind])} devices)")
        return out

    except Exception as e:
        print(f"[Audio] Device enumeration failed: {e}")
    return out


def prefetch() -> None:
    """Warm the cache on a background thread. Called once at startup so the
    settings drawer never pays for enumeration on the Qt thread."""
    def _work():
        global _cache
        result = _query()
        with _cache_lock:
            _cache = result
        print(f"[Audio] {len(result['input'])} input / "
              f"{len(result['output'])} output devices found")
    threading.Thread(target=_work, daemon=True, name="audio-devices").start()


def list_devices(kind: str, refresh: bool = False) -> list[str]:
    """Device names for 'input' or 'output'. Falls back to a synchronous query
    if the prefetch has not landed yet — correctness over the cache."""
    global _cache
    with _cache_lock:
        cached = None if refresh else _cache
    if cached is None:
        cached = _query()
        with _cache_lock:
            _cache = cached
    return list(cached.get(kind, []))


def device_name(idx: int, kind: str = "input") -> str:
    """The name of a device, for the messages the user and the log read."""
    return _name_of(idx, kind)


def _name_of(idx: int, kind: str) -> str:
    """The name of a device, for the messages the user reads."""
    for _i, name in _candidate_devices(kind):
        if _i == idx:
            return name
    return f"device {idx}"


def _candidate_devices(kind: str) -> list[tuple[int, str]]:
    """Every real device of this side, as the host itself lists them."""
    try:
        import sounddevice as sd
        devices = list(sd.query_devices())
    except Exception:
        return []
    chan = "max_input_channels" if kind == "input" else "max_output_channels"
    out: list[tuple[int, str]] = []
    seen: set[str] = set()
    for idx, dev in enumerate(devices):
        name = (dev.get("name") or "").strip()
        if not name or _is_pseudo(name) or name in seen:
            continue
        if dev.get(chan, 0) <= 0:
            continue
        seen.add(name)
        out.append((idx, name))
    return out


def _server_cards() -> set[str]:
    """The ALSA cards the sound server has taken, on Linux.

    The server publishes its sources with the ALSA card behind them
    ("alsa.card"), so the cards it owns can be read rather than guessed.

    WHY THIS IS NEEDED
        A PortAudio device named "hw:0,0" is card 0 — and when the server
        owns card 0, that device is the SAME microphone the default already
        is, reached the wrong way: without the server's mixer, without its
        processing, and in competition with it for the hardware.

        So it is not "another microphone that hears better". It is the same
        microphone, louder on the meter because the user's own volume setting
        is not in the path, and — the part that bites — refusing to open
        while the server holds it ("Device unavailable"), which is how the
        assistant ended up choosing a device it could not use.

    Nothing is excluded on a machine without a sound server: there the
    default IS the card, and the two are the same route, so comparing them
    is fair.
    """
    if _platform_is() != "Linux":
        return set()
    import shutil
    import subprocess
    if not shutil.which("pactl"):
        return set()
    try:
        r = subprocess.run(["pactl", "-f", "json", "list", "sources"],
                           capture_output=True, text=True, timeout=10)
        if r.returncode != 0:
            return set()
        sources = json.loads(r.stdout or "[]")
    except Exception:
        return set()
    cards: set[str] = set()
    for src in sources or []:
        props = src.get("properties") or {}
        card = props.get("alsa.card") or props.get("api.alsa.pcm.card")
        if card is not None:
            cards.add(str(card))
    return cards


# ALSA's own plugin names. They open a card's mixer directly — without the
# sound server in the path — so their level is not comparable with the
# default's either.
_ALSA_DIRECT_NAMES = ("front", "rear", "center", "centre", "side", "surround",
                      "hdmi", "iec958", "spdif")


def _is_another_microphone(name: str, server_cards: set[str]) -> bool:
    """Is this device reached THROUGH the sound server?

    The raw ALSA names ("hw:0,0", "plughw:0,0", "front") name the card
    itself. When a server owns the hardware, those are the same microphone
    as the default, reached around the server: no mixer, no processing, and
    in competition with the server for the device. Their level says nothing
    about the default's, so they are not candidates for "another microphone
    that hears".

    With no server there is nothing to reach around, and the default IS the
    card — so the comparison is fair and nothing is excluded.
    """
    if not server_cards:
        return True
    low = (name or "").strip().lower()
    if re.search(r"(?:plu)?hw:\d+", low):
        return False
    if low.startswith(_ALSA_DIRECT_NAMES):
        return False
    return True


# A signal that reaches the top of the range is a signal that is being
# clipped, and a clipped voice is a broken voice — not a better one.
_CLIPPED_PEAK = 32700


def _server_input_node_ids() -> set[str]:
    """The PipeWire node ids that are real inputs.

    Read from `pw-dump` — the whole graph in one JSON document, about 20 ms —
    and remembered for a few seconds, because it is asked once per candidate.

    A node is a real input when its media class says so: "Audio/Source" is a
    microphone or a line input, "Stream/Input/Audio/…" is a capture stream.
    "Audio/Sink" and "Stream/Output/Audio" are the PLAYBACK, and opening one
    of those as a microphone captures the music.

    MEASURED, on this machine (PipeWire 1.6.9), the whole node list:

        id= 63 Audio/Sink            'Áudio interno Estéreo analógico'
        id= 64 Audio/Source          'Áudio interno Estéreo analógico'
        id= 76 Audio/Source          'Kuba Disco'
        id= 77 Stream/Input/Audio/…  'Bluetooth internal capture stream…'
        id= 78 Audio/Sink            'Kuba Disco'
        id= 87 Audio/Source          'Microphone Effects'
        id= 38 Stream/Output/Audio   'ALSA Playback [BestCine]'
    """
    global _server_inputs_cache, _server_inputs_cache_at
    now = time.monotonic()
    if _server_inputs_cache is not None and (now - _server_inputs_cache_at) < 5.0:
        return _server_inputs_cache
    ids: set[str] = set()
    try:
        import shutil
        import subprocess
        if shutil.which("pw-dump"):
            r = subprocess.run(["pw-dump"], capture_output=True, text=True,
                               timeout=15)
            if r.returncode == 0 and r.stdout:
                for obj in json.loads(r.stdout):
                    if not str(obj.get("type") or "").endswith(":Node"):
                        continue
                    info = obj.get("info") or {}
                    props = obj.get("props") or info.get("props") or {}
                    media = str(props.get("media.class") or "")
                    if media.startswith("Audio/Source") or media.startswith(
                            "Stream/Input/Audio"):
                        ids.add(str(obj.get("id")))
    except Exception:
        pass
    _server_inputs_cache = ids
    _server_inputs_cache_at = now
    return ids


def _is_a_playback_tap(idx: int, name: str) -> bool:
    """Is this "microphone" really the system playing, captured by mistake?

    PipeWire publishes every stream's node and every sink's node as a JACK
    source, so one of them can be opened as a microphone — and what comes out
    is the music, not the room. Measured on this machine:

        "PipeWire ALSA [BestCine]/ALSA Playback [BestCine]"   pico 32767
        "Kuba Disco-78"  (the Bluetooth speaker's own sink)    pico 32767
        "Áudio interno Estéreo analógico" (the real mic)      pico 10932

    So the assistant could "hear" the music and call it a microphone — and the
    microphone it chose changed from one call to the next, because a tap's
    level is whatever is playing.

    HOW A TAP IS RECOGNISED
        A JACK device that names a playback is one of them. And a JACK device
        that carries the node id of a node the server does NOT publish as an
        input is a sink being captured. The id is in the name because the
        description was already taken by another node of the same card — which
        is why "Kuba Disco" is the microphone and "Kuba Disco-78" is the
        speaker.
    """
    try:
        import sounddevice as sd
        dev = sd.query_devices(idx)
        apis = [str(a.get("name") or "") for a in sd.query_hostapis()]
        if not _is_jack_api(_host_api_name(dev, apis)):
            return False
    except Exception:
        return False
    low = (name or "").strip().lower()
    if "playback" in low:
        return True
    found = re.search(r"-(\d+)$", low)
    if found:
        return found.group(1) not in _server_input_node_ids()
    return False


def _best_available(kind: str) -> Optional[int]:
    """A microphone that not only OPENS but actually HEARS.

    WHY THIS IS NEEDED
        On a machine where a sound server owns the hardware, the SYSTEM
        DEFAULT can open and record pure silence: the assistant listens,
        hears nothing, says nothing, and no error appears anywhere. That is
        the worst kind of failure, because from the outside it looks like a
        person who is not talking.

        So when the default is deaf and another microphone is there with a
        signal, the one that hears is the better answer — and the user is
        told, because a silent choice made FOR someone is worse than no
        choice at all.

    THE MEASURING IS DONE IN CHILD PROCESSES
        Like every other question asked of a device: a driver that crashes
        while it listens must not take the assistant down while it is being
        polite. The devices are measured in parallel, because this runs on
        the way to opening the microphone and a person waiting for the
        assistant to listen does not want to wait.

    THE CHOICE IS COMPARATIVE, NOT ABSOLUTE
        A microphone is judged against the one the system would have used,
        and only a clear margin wins. An absolute threshold would be wrong
        in a quiet room — where EVERY microphone is quiet, and a threshold
        would pick a worse one for the crime of being quieter than some
        number that a quiet room never reaches. Three times the default's
        own level is a margin that means something: the other microphone is
        not slightly better, it is another microphone.

    AND THE COMPARISON HAS TO BE FAIR
        The first version of this compared the default (measured THROUGH the
        sound server, with the user's own volume in the path) against a raw
        hardware device (measured around the server, without it). Those are
        two different signals, and the raw one always looks louder — it was
        measuring the same microphone at the card's own gain. The choice then
        swung with the noise in the room, and the assistant alternated between
        the two devices from one start to the next.

        So the cards the server owns are not candidates: they are the same
        microphone as the default, reached the wrong way. What is left is
        compared with the default like with like, and a candidate that
        saturates the range is not a better microphone but a broken one.
    """
    if kind != "input":
        return None
    server_cards = _server_cards()
    candidates = [c for c in _candidate_devices(kind)
                   if _is_another_microphone(c[1], server_cards)
                   and not _is_a_playback_tap(c[0], c[1])]
    if not candidates:
        return None

    def _measure(item: tuple[int, str]) -> tuple[int, int]:
        idx = item[0]
        try:
            rate = negotiate_rate(idx, "input", _RATES.get("input", 16000))
            report = _probe_child(idx, "input", rate,
                                  _PROBE_SECONDS.get("input", 0.35))
        except Exception:
            return idx, 0
        return idx, (int(report.get("peak") or 0) if report.get("ok") else 0)

    # The system default, measured the same way, is the yardstick.
    try:
        import sounddevice as sd
        default_idx = int(sd.query_devices(kind="input").get("index") or 0)
    except Exception:
        default_idx = None

    try:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=6) as pool:
            measured = list(pool.map(_measure, candidates))
            if default_idx is not None:
                default_peak = pool.submit(_measure, (default_idx, "")).result()[1]
            else:
                default_peak = 0
    except Exception:
        measured = [_measure(c) for c in candidates]
        default_peak = 0

    best: Optional[int] = None
    best_peak = 0
    for idx, peak in measured:
        if idx == default_idx:
            continue
        if peak >= _CLIPPED_PEAK:
            # A signal at the top of the range is a clipped one. The model
            # would hear a distorted voice, so this is not a better
            # microphone — it is a broken one.
            continue
        if peak > best_peak:
            best, best_peak = idx, peak
    if best is None:
        return None
    if default_peak >= _HEARD_FLOOR:
        # The default hears. Another microphone has to be clearly better, not
        # just louder on the meter.
        margin = max(_HEARD_FLOOR, default_peak * 3)
        if best_peak >= margin:
            return best
        return None
    # The default is deaf — the failure this whole function exists for. Any
    # microphone that hears is the better answer.
    if best_peak >= _HEARD_FLOOR:
        return best
    return None


def _server_route_fallback(kind: str) -> Optional[int]:
    """The route into the sound server, for when the chosen device is refused.

    The same answer as for "System default": the sound goes through the server
    or it does not go through anything the user chose. Leaving it to PortAudio's
    default index is how the app ends up on a raw card — outside the server's
    mixer, where the user's volume is not in the path.
    """
    if kind != "output":
        return None
    route = server_route_device("output")
    if route is not None:
        print(f"[Audio] The system default output goes through the sound "
              f"server — using '{_name_of(route, kind)}'")
    return route


def resolve(name: str, kind: str):
    """Turn a saved device name into something sounddevice accepts.

    Returns None for "system default" — which is also what we return when the
    saved device is gone, because a missing headset must degrade to the built-in
    speakers, not to a crash on startup.

    Candidates are walked in the same host-API order the picker used, so a name
    the user chose from the WASAPI list resolves to the WASAPI endpoint. Without
    that ordering a full name would fall through to MME's truncated copy of the
    same device — which happens to work, but means the setting quietly refers to
    a different endpoint than the one on screen."""
    wanted = (name or "").strip()
    if not wanted or wanted == DEFAULT_LABEL:
        # "System default" is what the OS routes to — but on a machine where
        # a sound server owns the hardware, that default can open and record
        # pure silence. When there is a microphone that demonstrably hears,
        # it is the better answer, and the user is told about it.
        best = _best_available(kind)
        if best is not None:
            name = _name_of(best, kind)
            print(f"[Audio] The system default {kind} hears nothing while "
                  f"'{name}' does — using it instead")
            return best
        if kind == "output":
            # The system default is whatever the sound server routes to, and
            # the route to it is a device of its own. Leaving it to PortAudio's
            # default index is how the app ends up on a raw card — outside the
            # server's mixer, where the user's volume is not in the path.
            route = _server_route_fallback(kind)
            if route is not None:
                return route
        return None

    try:
        import platform
        import sounddevice as sd

        devices = list(sd.query_devices())
        try:
            apis = [a.get("name", "") for a in sd.query_hostapis()]
        except Exception:
            apis = []

        want_in  = (kind == "input")
        chan_key = "max_input_channels" if want_in else "max_output_channels"

        # The server owns the cards it holds, and opening one of those cards
        # behind its back takes the hardware away from it (measured). But when
        # the server is NOT working — its default output is a hole — the raw
        # card is the only route left to any sound at all, so it stays.
        server_cards = _server_cards_cached()
        server_is_healthy = (bool(sound_server_default_sink())
                              and not default_sink_is_null())

        # The JACK outputs, by name. A saved choice that points at one cannot
        # be honoured — PortAudio's JACK blocking write reads past the end of
        # every buffer (measured) — and the user deserves to be told WHY
        # rather than being told the device "is not available".
        jack_outputs = set()
        if not want_in:
            for dev in devices:
                if dev.get(chan_key, 0) > 0 and _is_jack_api(_host_api_name(dev, apis)):
                    jack_outputs.add((dev.get("name") or "").strip())
        if wanted in jack_outputs:
            print(f"[Audio] Saved output device '{wanted}' is on JACK — "
                  f"PortAudio's JACK backend cannot carry this app's audio")

        def _candidates(api_filter):
            for idx, dev in enumerate(devices):
                if dev.get(chan_key, 0) <= 0:
                    continue
                if not want_in and _is_jack_api(_host_api_name(dev, apis)):
                    continue
                if (not want_in and server_is_healthy
                        and _addresses_a_server_card(
                            (dev.get("name") or "").strip(), server_cards)):
                    # The server owns this card and is working: opening the raw
                    # device behind its back is taking the hardware away from
                    # it (measured — see _addresses_a_server_card). When the
                    # server is NOT working, the raw device is the only route
                    # to a sound, so it stays.
                    continue
                if api_filter is not None:
                    api = apis[dev["hostapi"]].lower() if dev.get("hostapi", -1) < len(apis) else ""
                    if api_filter not in api:
                        continue
                yield idx, (dev.get("name") or "").strip()

        # The API the picker settled on for this direction comes first — the
        # endpoint that was listed must be the endpoint that gets opened, or the
        # setting means something different from what it says. The picker's own
        # enumeration is NOT triggered from here: it probes every device on
        # every API and takes seconds, and this runs on the way to opening the
        # microphone. What is needed is one device, and that one is probed
        # here.
        chosen = _chosen_api.get(kind)
        orders = ([chosen] if chosen is not None else []) \
            + [a for a in _PREFERRED_APIS.get(platform.system(), ()) if a != chosen] \
            + [None]

        # A candidate only counts if it can be opened at the rate this side runs
        # at. The prefix match matters because the API that carries the audio is
        # not always the one that can spell: MME truncates names to 31 characters
        # while DirectSound and WASAPI do not, so the name shown in the picker
        # can be longer than the name of the endpoint it actually opens.
        for api_filter in orders:
            partial = None
            for idx, dev_name in _candidates(api_filter):
                if dev_name == wanted:
                    if _usable(idx, kind)[0]:
                        return idx
                    continue
                if partial is None and (dev_name.startswith(wanted[:24])
                                        or wanted.startswith(dev_name[:24])):
                    if _usable(idx, kind)[0]:
                        partial = idx
            if partial is not None:
                return partial

        # The saved device is gone — unplugged, renamed, or a driver that
        # crashes when it is opened.
        #
        # Falling back to the system default sounds safe and is not: on a
        # machine where a sound server owns the hardware, the default can
        # OPEN and record pure silence — an assistant that is deaf with
        # nothing wrong on the screen. So a device that was PROVEN to hear
        # is preferred over a default that was never tested.
        best = _best_available(kind)
        if best is not None:
            print(f"[Audio] Saved {kind} device '{wanted}' is not available — "
                  f"using '{_name_of(best, kind)}' instead")
            return best

        print(f"[Audio] Saved {kind} device '{wanted}' is not available and no "
              f"other device could be opened — using the system default")
        route = _server_route_fallback(kind)
        return route
    except Exception as e:
        print(f"[Audio] resolve({kind}) failed: {e} — using system default")
        return None


# ─────────────────────────────────────────────────────────────────────────────
#  The one question automation cannot answer: is it hearing YOU?
# ─────────────────────────────────────────────────────────────────────────────
#
# Everything above decides whether a device can be OPENED and whether it moves
# audio, and it does that with silence so it can run at startup without anyone
# noticing. That is not the same question as "is my microphone picking up my
# voice", and it never will be: a muted mic, a level slider at zero, a headset
# boom pointing at the ceiling and a privacy shutter all pass every automated
# probe in this file and deliver nothing but a flat line.
#
# Only a person can answer that, by speaking. These two functions are what a
# TEST button in the settings panel calls — measure what actually arrives, and
# play something the user can confirm they heard.
#
# This began life as `ses_testi.py`, a loose script in the project root that
# nobody would ever find. It is here because the moment somebody needs it is
# the moment they have opened AUDIO DEVICES wondering why JARVIS cannot hear
# them.

# Below this peak, nothing usable arrived; below the second, speech is present
# but so quiet that recognition will struggle. Both are int16 sample values,
# taken from the levels a normal speaking voice produces at arm's length.
_SILENT_PEAK = 100
_QUIET_PEAK = 1500


def measure_input(name: str, seconds: float = 3.0, on_level=None) -> dict:
    """Record from one microphone and report what actually arrived.

    -> {"ok", "peak", "level", "verdict"} — `level` is 0.0-1.0 for a meter,
    `verdict` a short English sentence for the panel. Never raises: a device
    that cannot be opened is a result, not an exception, because the user is
    standing in front of the panel waiting for an answer either way.

    `on_level(0.0-1.0)` is called as the audio arrives, roughly twenty times a
    second, so the caller can move a meter WHILE the user is speaking.

    THE METER IS NOT DECORATION.
        The first version recorded for three seconds and then printed a
        verdict. Reported as "I saw no sign of anything, no level, no
        movement" — which is exactly right: three seconds of a static label
        reading "Speak now" is indistinguishable from a test that has hung.
        A person needs to see the thing respond to their voice to believe it
        is listening, and that is the entire point of the button.
    """
    idx = resolve(name, "input")
    peak_seen = [0]
    try:
        import numpy as np
        import sounddevice as sd

        rate = negotiate_rate(idx, "input", _RATES.get("input", 16000))

        def _cb(indata, _frames, _t, _status):
            block = int(np.abs(np.frombuffer(indata, dtype="int16")).max())                 if len(indata) else 0
            if block > peak_seen[0]:
                peak_seen[0] = block
            if on_level is not None:
                try:
                    on_level(min(1.0, block / 12000.0))
                except Exception:
                    pass

        # The open can be refused, and PortAudio prints the refusal in C.
        # The exception is what this function reports; the noise is not.
        with quiet():
            stream = sd.RawInputStream(samplerate=rate, channels=1, dtype="int16",
                                       blocksize=int(rate / 20), device=idx,
                                       callback=_cb)
        with stream:
            time.sleep(max(0.5, float(seconds)))
        peak = peak_seen[0]
    except Exception as e:
        return {"ok": False, "peak": 0, "level": 0.0,
                "verdict": f"This microphone could not be opened: {e}"}

    if peak < _SILENT_PEAK:
        verdict = ("Nothing arrived. The microphone is muted, its level is at "
                   "zero, or this is not the device you are speaking into.")
    elif peak < _QUIET_PEAK:
        verdict = ("Very quiet. Speech recognition will struggle — raise the "
                   "input level in the system sound settings.")
    else:
        verdict = "Working. Your voice is coming through clearly."

    return {"ok": peak >= _QUIET_PEAK, "peak": peak,
            "level": min(1.0, peak / 12000.0), "verdict": verdict}


def play_tone(name: str, seconds: float = 0.6) -> dict:
    """Play a short tone through one output so the user can confirm they hear it.

    -> {"ok", "verdict"}. There is no way to check this from software — the
    silent-sink probe above proves audio was CONSUMED, not that a speaker made
    a sound — so the answer comes from the person, and this only makes the
    sound for them to answer about.
    """
    idx = resolve(name, "output")
    if is_jack_output(idx):
        # sd.play() writes through the same blocking write as everything else,
        # so the rule is the rule here too: a JACK output is not opened.
        return {"ok": False,
                "verdict": "This output is on JACK, and PortAudio's JACK backend "
                           "cannot carry this app's audio."}
    verdict = output_verdict()
    if not verdict.get("ok"):
        # Asking "did you hear it?" when the sound has nowhere to go is a
        # question with a cruel answer. Say where the sound went instead.
        return verdict
    try:
        import numpy as np
        import sounddevice as sd

        rate = _RATES.get("output", 24000)
        t = np.linspace(0, seconds, int(rate * seconds), endpoint=False)
        # 660 Hz, well inside every speaker's range and unmistakable against
        # room noise. Quiet enough not to startle somebody wearing headphones.
        tone = (np.sin(2 * np.pi * 660 * t) * 6000).astype(np.int16)
        with quiet():
            sd.play(tone, samplerate=rate, device=idx)
        sd.wait()
    except Exception as e:
        return {"ok": False, "verdict": f"This output could not be played: {e}"}
    return {"ok": True, "verdict": "Tone played. Did you hear it?"}


# ─────────────────────────────────────────────────────────────────────────────
#  Output volume, so the panel can set it where the device is chosen
# ─────────────────────────────────────────────────────────────────────────────
#
# Choosing "Realtek(R) Audio" in this panel and then finding it far too quiet
# means going to the system sound settings, finding the same endpoint again and
# moving a slider there — reported as exactly that annoyance. The volume
# belongs beside the device it applies to.
#
# These delegate to actions/computer_settings, which already owns the
# per-platform volume plumbing and had a real bug in it (see
# _win_endpoint_volume there). One implementation, not two.

def _endpoint_for(name: str):
    """The Windows volume interface for ONE named output, or None.

    WHY THIS IS NOT JUST THE DEFAULT DEVICE
        The first version set the system's default endpoint, so moving the
        slider in this panel changed the volume of whichever output Windows
        happened to consider default — not the one chosen two lines above it.

        That is wrong in a way that matters to how people actually use this:
        somebody puts the assistant on their speakers and keeps everything else
        in their headphones, and a slider labelled with one device silently
        moving the other is worse than having no slider.

        It also explains a complaint that looked separate. The selected output
        here was sitting at 10% while the default endpoint was at 100% — so the
        assistant was almost inaudible, and the slider "fixed" it by turning up
        something the user could not hear either.

    Matching is by the name Windows itself reports, which is the same string
    sounddevice lists, folded so case and punctuation cannot separate them.
    """
    if _platform_is() != "Windows" or not name:
        return None
    try:
        from pycaw.pycaw import AudioUtilities
        wanted = _fold(name)
        if not wanted:
            return None

        # Collect first, decide after. An earlier version returned the first
        # candidate that matched on a PREFIX, which meant a loosely-similar
        # name could win over the exact one simply by coming first in the
        # enumeration — and the slider then moved a device the user had not
        # chosen. Exact wins, always; the prefix pass exists only because MME
        # truncates long names to 31 characters.
        exact, partial = None, None
        for dev in AudioUtilities.GetAllDevices():
            # ONLY ACTIVE ENDPOINTS, AND THIS IS NOT A TIDINESS FILTER.
            #
            # Windows keeps a record of hardware that is no longer here, and it
            # keeps the SAME FRIENDLY NAME. Measured on this machine, two
            # devices answered to "Hoparlör (Realtek(R) Audio)": one
            # NotPresent sitting at 100%, and the real one, Active, at 10%.
            # Matching by name alone returned whichever came first — so the
            # panel read 100% for a speaker that was actually at 10%, and
            # setting it moved a device that does not exist.
            try:
                if str(getattr(dev, "state", "")) != "AudioDeviceState.Active":
                    continue
            except Exception:
                continue
            try:
                # Reading this property activates a COM interface and raises
                # for devices that are unplugged or disabled — normal, and not
                # worth a line in the log for each one.
                endpoint = dev.EndpointVolume
            except Exception:
                continue
            if endpoint is None:
                continue
            try:
                friendly = _fold(getattr(dev, "FriendlyName", "") or "")
            except Exception:
                continue
            if not friendly:
                continue
            if friendly == wanted:
                exact = endpoint
                break
            if partial is None and (friendly.startswith(wanted[:24])
                                    or wanted.startswith(friendly[:24])):
                partial = endpoint
        return exact or partial
    except Exception as e:
        print(f"[Audio] per-device volume unavailable: {e}")
    return None


def _platform_is() -> str:
    import platform
    return platform.system()


def _fold(text: str) -> str:
    """Same reduction core/appidentity uses for application names — imported
    lazily so this module keeps working if that one is ever absent."""
    try:
        from core.appidentity import fold
        return fold(text)
    except Exception:
        return "".join(c for c in str(text or "").lower() if c.isalnum())


def get_input_volume() -> Optional[int]:
    """The microphone's volume, 0-100, or None where it cannot be read.

    THE INPUT HAS A VOLUME OF ITS OWN, AND IT IS A SEPARATE THING
        The output volume says nothing about the input. A machine can have
        the speakers at 100% and the microphone at 2%, and the assistant
        then records pure silence while every frame arrives on time and
        nothing on the screen says why. That is the "deaf assistant" this
        module's own comments keep warning about, and the one number that
        explains it was not readable from here at all.
    """
    try:
        from actions.computer_settings import mic_volume_get
        return mic_volume_get()
    except Exception as e:
        print(f"[Audio] could not read the microphone volume: {e}")
        return None


def input_muted() -> Optional[bool]:
    """Is the microphone muted? None where the platform will not say."""
    try:
        from actions.computer_settings import mic_mute_get
        return mic_mute_get()
    except Exception:
        return None


def set_input_volume(percent: int) -> bool:
    """Set the microphone's volume, 0-100. -> did it take."""
    percent = max(0, min(100, int(percent)))
    try:
        from actions.computer_settings import mic_volume_set
        return bool(mic_volume_set(percent))
    except Exception as e:
        print(f"[Audio] could not set the microphone volume: {e}")
        return False


def get_output_volume(name: str = "") -> Optional[int]:
    """Volume 0-100 of ONE output, or of the system default when unnamed.

    None where the platform will not report it — macOS and Linux have no
    per-device volume through this plumbing, so a name there falls back to the
    master level rather than silently answering about the wrong device.
    """
    endpoint = _endpoint_for(name)
    if endpoint is not None:
        try:
            return max(0, min(100, round(
                endpoint.GetMasterVolumeLevelScalar() * 100)))
        except Exception as e:
            print(f"[Audio] could not read '{name}' volume: {e}")
    try:
        from actions.computer_settings import volume_get
        return volume_get()
    except Exception as e:
        print(f"[Audio] could not read the output volume: {e}")
        return None


def set_output_volume(percent: int, name: str = "") -> bool:
    """Set ONE output's volume 0-100. -> did it take.

    Falls back to the system master only when the named device cannot be
    reached, and says so, because silently moving a different device's volume
    is the bug this function exists to fix.
    """
    percent = max(0, min(100, int(percent)))
    endpoint = _endpoint_for(name)
    if endpoint is not None:
        try:
            endpoint.SetMasterVolumeLevelScalar(percent / 100.0, None)
            return True
        except Exception as e:
            print(f"[Audio] could not set '{name}' volume: {e}")
    if name:
        print(f"[Audio] '{name}' has no separate volume control here — "
              f"setting the system level instead.")
    try:
        from actions.computer_settings import volume_set, volume_get
        volume_set(percent)
        now = volume_get()
        return now is None or abs(now - percent) <= 3
    except Exception as e:
        print(f"[Audio] could not set the output volume: {e}")
        return False
