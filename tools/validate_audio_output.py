"""
tools/validate_audio_output.py — does the assistant's voice come out of the speakers?

    python tools/validate_audio_output.py            # everything
    python tools/validate_audio_output.py --json     # machine-readable
    python tools/validate_audio_output.py --quiet    # do not play the tone

WHAT IT CHECKS, AND WHY EACH ONE IS HERE
    1. THE SOUND SERVER    — which sink the system routes to, and whether that
                             sink is a real one. The failure this exists for is
                             silent in the worst way: the server's default was
                             "auto_null" (the Dummy Output), so the assistant
                             spoke into a hole and nothing on the screen was
                             wrong.
    2. THE DEVICE          — which output the project actually opens, and
                             whether it goes THROUGH the sound server. A device
                             that addresses the card directly plays outside the
                             server's mixer, where the user's volume is not in
                             the path — and it competes with the server for the
                             hardware.
    3. THE RATE            — the rate that device will really take. The model
                             speaks at 24 kHz and the device may run at 44.1.
    4. THE PROOF           — a tone written through the very device the project
                             opens, and the sound MEASURED on the monitor of the
                             server's sink. That is the difference between "the
                             bytes were written" and "the sound came out": the
                             monitor is the sink's own copy of what it played.

WHAT IT DOES NOT DO
    It does not record a file, and it sends nothing anywhere. The tone is a
    second and a half of a sine wave — and the person in front of the machine
    WILL hear it, which is the point of check 4.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import audio_devices  # noqa: E402

TONE_HZ = 660.0
TONE_SECONDS = 1.5
# A tone that reached the monitor comes back as a real signal. The tone is
# written at 10000, so anything under 1000 is silence with a stream open.
PEAK_FLOOR = 1000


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
# The sound server
# ---------------------------------------------------------------------------
def _server_sinks() -> list[str]:
    try:
        r = subprocess.run(["pactl", "list", "sinks", "short"],
                           capture_output=True, text=True, timeout=10)
    except Exception:
        return []
    if r.returncode != 0:
        return []
    out = []
    for line in (r.stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            out.append(parts[1])
    return out


def check_server(rep: Report) -> str:
    head("The sound server")
    sink = audio_devices.sound_server_default_sink()
    if not sink:
        rep.add("the sound server answers", False,
                "no sound server here — this platform has none to ask")
        return ""
    rep.add("the sound server answers", True, sink)
    sinks = _server_sinks()
    rep.add("the server publishes its sinks", len(sinks) >= 1,
            ", ".join(sinks) if sinks else "none")
    if audio_devices.default_sink_is_null():
        rep.add("the default output is a real sink", False,
                f"'{sink}' is a null sink — the sound has nowhere to go. "
                f"On Omarchy: omarchy-restart-audio")
    else:
        rep.add("the default output is a real sink", True, sink)
    return sink


# ---------------------------------------------------------------------------
# The device the project opens
# ---------------------------------------------------------------------------
def check_device(rep: Report) -> tuple:
    head("The output the project opens")
    from memory.config_manager import get_output_device
    saved = get_output_device()
    device = audio_devices.resolve(saved, "output")
    name = audio_devices.device_name(device, "output") if device is not None else ""
    rep.add("an output is chosen", True, name or "the system default")

    route = audio_devices.server_route_device("output")
    if route is None:
        rep.add("the chosen output goes through the sound server", True,
                "no server route on this platform — the default is the route")
    else:
        same = (device == route)
        rep.add("the chosen output goes through the sound server", same,
                audio_devices.device_name(route, "output") if same else
                f"'{name or 'the default'}' bypasses the sound server")

    rate = 0
    try:
        rate = audio_devices.negotiate_rate(device, "output", 24000)
    except Exception as exc:
        rep.add("the rate it will really open at", False, repr(exc))
    if rate:
        rep.add("the rate it will really open at", True,
                f"{rate} Hz (the model speaks at 24000)")
    return device, rate


# ---------------------------------------------------------------------------
# The proof: the sound comes out of the sink
# ---------------------------------------------------------------------------
def _measure_on_monitor(monitor: str, play, seconds: float = 4.0) -> int:
    """Record the sink's monitor while `play()` writes the tone. -> peak."""
    import numpy as np

    path = "/tmp/j4rv15_audio_monitor.raw"
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass

    proc = subprocess.Popen(
        ["parec", f"--device={monitor}", "--format=s16le",
         "--rate=48000", "--channels=2", path],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(0.8)
        play()
        time.sleep(seconds)
    finally:
        try:
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    try:
        data = np.fromfile(path, dtype=np.int16)
    except Exception:
        return 0
    if data.size == 0:
        return 0
    return int(np.abs(data).max())


def check_the_sound(rep: Report, device, rate: int, quiet: bool) -> None:
    head("The proof (a tone written through the project's own device)")
    sink = audio_devices.sound_server_default_sink()
    if not sink:
        rep.add("the sound has somewhere to go", False,
                "there is no sound server on this platform")
        return
    if audio_devices.default_sink_is_null():
        rep.add("the sound has somewhere to go", False,
                f"the default output is '{sink}', a null sink — the sound goes "
                f"into a hole. On Omarchy: omarchy-restart-audio")
        return

    monitor = f"{sink}.monitor"
    try:
        r = subprocess.run(["pactl", "list", "short", "sources"],
                           capture_output=True, text=True, timeout=10)
        if monitor not in (r.stdout or ""):
            rep.add("the sink's own monitor is there", False,
                    f"'{monitor}' is not published — the sound cannot be proved "
                    f"from software")
            return
    except Exception:
        pass

    def play() -> None:
        import numpy as np
        import sounddevice as sd
        tone = (np.sin(2 * math.pi * TONE_HZ *
                       np.arange(int(rate * TONE_SECONDS)) / rate) * 10000
                ).astype(np.int16)
        with sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16",
                                device=device) as out:
            out.write(tone)

    if quiet:
        rep.add("the tone was played", True, "skipped (--quiet)")
        rep.add("the sound came out of the sink", True, "skipped (--quiet)")
        return

    try:
        peak = _measure_on_monitor(monitor, play)
    except Exception as exc:
        rep.add("the tone was played", False, repr(exc))
        return
    rep.add("the tone was played", True,
            f"{TONE_HZ:.0f} Hz for {TONE_SECONDS:.1f} s")
    rep.add("the sound came out of the sink", peak > PEAK_FLOOR,
            f"peak {peak} on {monitor}"
            + ("" if peak > PEAK_FLOOR else " — the sink played silence"))


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--json", action="store_true",
                        help="machine-readable output")
    parser.add_argument("--quiet", action="store_true",
                        help="do not play the tone")
    args = parser.parse_args()

    print("J4RV15 — the speakers on this session")
    print(f"  source: {ROOT}")

    rep = Report()
    check_server(rep)
    device, rate = check_device(rep)
    check_the_sound(rep, device, rate, args.quiet)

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
