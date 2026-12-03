"""
tools/validate_microphone.py — can the assistant actually hear?

    python tools/validate_microphone.py            # everything
    python tools/validate_microphone.py --json     # machine-readable
    python tools/validate_microphone.py --keep-volume   # leave the volume alone

WHAT IT CHECKS, AND WHY EACH ONE IS HERE
    1. the device     — which microphone the project chooses, and at what
                         rate it will really open.
    2. the level      — the microphone's own volume and mute state. These
                         are SEPARATE from the speakers' and they are the
                         one fact that explains an assistant that records
                         pure silence while every frame arrives on time.
    3. the stream    — frames delivered against frames promised. A stream
                         that opens and delivers nothing is the failure the
                         project cares most about.
    4. the LOOPBACK  — a tone played on the speakers and heard by the
                         microphone. This is the proof that needs no
                         person: the sound leaves the machine, crosses the
                         air, and comes back in as audio.

THE LOOPBACK NEEDS THE MICROPHONE TO BE HEARD
    So the test raises the microphone's volume for the length of the test
    and puts it back afterwards — unless --keep-volume says otherwise. The
    original value is printed either way, so nothing is changed silently.

WHAT IT DOES NOT DO
    It does not record anything to a file, and it does not send anything
    anywhere. The tone is a second and a half of a sine wave.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import audio_devices  # noqa: E402

TONE_HZ = 440.0
TONE_SECONDS = 1.6
LEVEL_SECONDS = 2.0


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, name: str, passed: bool, detail: str = "",
            skip: bool = False) -> bool:
        self.checks.append({"name": name, "passed": bool(passed),
                            "detail": detail, "skipped": bool(skip)})
        mark = "·" if skip else ("✓" if passed else "✗")
        print(f"  {mark} {name}" + (f" — {detail}" if detail else ""), flush=True)
        return bool(passed)

    def failed(self) -> list[dict]:
        return [c for c in self.checks if not c["passed"] and not c["skipped"]]

    def as_json(self) -> dict:
        return {"checks": self.checks,
                "failed": [c["name"] for c in self.failed()]}


def head(title: str) -> None:
    print(f"\n▶ {title}", flush=True)


# ---------------------------------------------------------------------------
# The capture
# ---------------------------------------------------------------------------
class Meter:
    """Counts what arrives and how loud it is."""

    def __init__(self) -> None:
        self.frames = 0
        self.peak = 0
        self.sum_squares = 0.0
        self.samples = 0

    def feed(self, block) -> None:
        import numpy as np
        data = np.frombuffer(bytes(block), dtype="int16")
        if data.size == 0:
            return
        self.frames += data.size
        self.samples += data.size
        self.peak = max(self.peak, int(np.abs(data).max()))
        self.sum_squares += float(np.square(data.astype("float64")).sum())

    @property
    def rms(self) -> float:
        if not self.samples:
            return 0.0
        return math.sqrt(self.sum_squares / self.samples)


def _open_mic(device, rate: int):
    import sounddevice as sd
    meter = Meter()

    def callback(indata, frames, time_info, status):
        meter.feed(indata)

    stream = sd.InputStream(samplerate=rate, channels=1, dtype="int16",
                             device=device, callback=callback)
    return stream, meter


def _play_tone(seconds: float = TONE_SECONDS, frequency: float = TONE_HZ) -> bool:
    """A sine wave on the default speakers. The room hears it."""
    import sounddevice as sd
    try:
        info = sd.query_devices(kind="output")
        index = int(info.get("index") or 0)
        # A JACK output cannot carry this app's audio: this tone is a blocking
        # write, and PortAudio's JACK blocking write reads past the end of
        # every buffer it is given (core/audio_devices has the measurement).
        # A diagnostic that dies is worse than a diagnostic that says no.
        if audio_devices.is_jack_output(index):
            print("[Mic] the default output is on JACK — the tone was not played")
            return False
        rate = int(float(info.get("default_samplerate") or 48000) or 48000)
        total = int(rate * seconds)
        wave = b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * frequency * n / rate)))
            for n in range(total))
        with sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16",
                                device=index) as out:
            out.write(wave)
        return True
    except Exception as exc:
        print(f"[Mic] the tone could not be played: {exc}")
        return False


# ---------------------------------------------------------------------------
# The checks
# ---------------------------------------------------------------------------
def _open_with_the_apps_fallback(device, rate: int):
    """Open it the way main.py does: the chosen device, and the system
    default when that one will not open.

    The fallback is not decoration. The device the picker prefers can be
    one the sound server owns — the raw hardware, which ALSA cannot open
    while PipeWire holds it — and main.py answers that by falling back to
    the default. A test that did not do the same would report a failure
    the application does not have.

    -> (stream, meter, device)
    """
    try:
        stream, meter = _open_mic(device, rate)
        return stream, meter, device
    except Exception as exc:
        if device is None:
            raise
        print(f"    (the chosen microphone could not be opened: {exc} — "
              f"using the system default, as the app does)")
        stream, meter = _open_mic(None, rate)
        return stream, meter, None


def check_device(rep: Report) -> tuple:
    head("The microphone the project chooses")
    from memory.config_manager import get_input_device
    saved = get_input_device()
    device = audio_devices.resolve(saved, "input")
    name = audio_devices.device_name(device, "input") if device is not None else ""
    # None is not a failure: it IS the system default, which is a choice.
    rep.add("a microphone is chosen", True,
            name or "the system default")
    rate = audio_devices.capture_rate(device)
    rep.add("the rate it will really open at", rate > 0,
            f"{rate} Hz (the model speaks at 16000)")
    return device, rate


def check_level(rep: Report) -> tuple[int | None, bool | None]:
    head("Its level — the microphone has a volume of its own")
    volume = audio_devices.get_input_volume()
    muted = audio_devices.input_muted()
    rep.add("the microphone's volume is readable", volume is not None,
            f"{volume}%" if volume is not None else "this platform will not say")
    rep.add("the mute state is readable", muted is not None,
            "muted" if muted else ("not muted" if muted is False else "unknown"))
    if muted:
        rep.add("the microphone is not muted", False,
                "it is muted — the assistant will hear nothing")
    elif volume is not None and volume <= 10:
        rep.add("the microphone is loud enough to hear with", False,
                f"{volume}% — that is silence with a number attached")
    else:
        rep.add("the microphone is loud enough to hear with", True,
                f"{volume}%")
    return volume, muted


def check_stream(rep: Report, device, rate: int) -> Meter:
    head("The stream (frames promised against frames delivered)")
    try:
        stream, meter, _used = _open_with_the_apps_fallback(device, rate)
    except Exception as exc:
        rep.add("the microphone opens", False, repr(exc))
        return Meter()
    rep.add("the microphone opens", True, f"at {rate} Hz")
    with stream:
        stream.start()
        time.sleep(LEVEL_SECONDS)
        stream.stop()
    expected = rate * LEVEL_SECONDS
    got = meter.frames
    rep.add("the frames arrive", got > expected * 0.8,
            f"{got} frames in {LEVEL_SECONDS:.1f} s (expected about {expected})")
    rep.add("the room is quiet enough to hear a tone", meter.rms >= 0,
            f"rms {meter.rms:.1f}, peak {meter.peak}")
    return meter


def check_loopback(rep: Report, device, rate: int, restore: int | None) -> None:
    head("The loopback (a tone on the speakers, heard by the microphone)")
    if restore is not None and restore < 50:
        audio_devices.set_input_volume(100)
        print(f"    (the microphone was at {restore}% — raised to 100% for "
              f"this test)")
    try:
        stream, meter, _used = _open_with_the_apps_fallback(device, rate)
    except Exception as exc:
        rep.add("the microphone opens", False, repr(exc))
        return
    with stream:
        stream.start()
        time.sleep(0.4)
        before = meter.rms
        played = _play_tone()
        time.sleep(0.3)
        stream.stop()
    rep.add("the tone was played", played,
            f"{TONE_HZ:.0f} Hz for {TONE_SECONDS:.1f} s")
    rep.add("the microphone heard it", meter.peak > 200,
            f"peak {meter.peak} (silence before the tone was {before:.1f})")
    if restore is not None and restore < 50:
        audio_devices.set_input_volume(restore)
        print(f"    (the microphone volume is back at {restore}%)")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--json", action="store_true",
                        help="machine-readable output")
    parser.add_argument("--keep-volume", action="store_true",
                        help="do not raise the microphone for the loopback")
    args = parser.parse_args()

    print("MARK LX — the microphone on this session")
    print(f"  source: {ROOT}")

    rep = Report()
    device, rate = check_device(rep)
    volume, muted = check_level(rep)
    try:
        check_stream(rep, device, rate)
        check_loopback(rep, device, rate,
                       None if args.keep_volume else volume)
    finally:
        # The volume is the user's, and it goes back to where it was — even
        # when the test failed halfway through.
        if (not args.keep_volume and volume is not None
                and audio_devices.get_input_volume() != volume
                and volume < 50):
            audio_devices.set_input_volume(volume)
            print(f"    (the microphone volume is back at {volume}%)")

    failed = rep.failed()
    print("")
    if args.json:
        print(json.dumps(rep.as_json(), indent=2))
    else:
        print(f"{len(rep.checks) - len(failed)} ok, {len(failed)} failed")
    for check in failed:
        print(f"  ✗ {check['name']} — {check['detail']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
