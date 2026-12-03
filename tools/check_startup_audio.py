"""
tools/check_startup_audio.py — does the audio path of a startup make a noise?

WHAT THIS IS
    The assistant opens a microphone and a pair of speakers when a session
    starts. PortAudio reports a REFUSED device in C, on stderr, in its own
    words — "Expression 'AlsaOpen( ... )' failed" — and a refusal is the
    normal answer from a device that will not take the rate that was asked
    for. Every startup used to carry a handful of those lines, on a log whose
    whole purpose is to say what actually went wrong.

    This walks the same path a startup walks — resolve the device, negotiate
    the rate, open the stream — and reports every line that came out of it.

    It is a diagnostic, not a test: the answer depends on the machine's
    sound server, so it says what it saw rather than passing or failing.

    python tools/check_startup_audio.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CHILD = r'''
import sys
sys.path.insert(0, {root!r})
import sounddevice as sd
from core import audio_devices
from memory.config_manager import get_input_device, get_output_device

def open_mic():
    dev = audio_devices.resolve(get_input_device(), "input")
    rate = audio_devices.capture_rate(dev)
    print("mic device:", dev, "rate:", rate)
    with audio_devices.quiet():
        st = sd.InputStream(samplerate=rate, channels=1, dtype="int16",
                            blocksize=max(64, int(1024 * rate / 16000)),
                            device=dev)
    st.close()
    print("mic opened")

def open_speakers():
    dev = audio_devices.resolve(get_output_device(), "output")
    # The assistant refuses a JACK output, and this tool walks the assistant's
    # startup path — so it refuses it too, and says why.
    if audio_devices.is_jack_output(dev):
        print("speaker device: refused (JACK cannot carry this app's audio)")
        return
    rate = audio_devices.negotiate_rate(
        dev if dev is not None
        else int(sd.query_devices(kind="output").get("index") or 0),
        "output", 24000)
    print("speaker device:", dev, "rate:", rate)
    with audio_devices.quiet():
        st = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16",
                                 blocksize=1024, device=dev)
    st.close()
    print("speakers opened")

open_mic()
open_speakers()
'''


def main() -> int:
    print("── walking the startup audio path ─────────────────────────────")
    result = subprocess.run(
        [sys.executable, "-c", CHILD.format(root=str(ROOT))],
        capture_output=True, text=True, timeout=600)
    for line in (result.stdout or "").splitlines():
        print("   ", line)
    err = (result.stderr or "").strip()
    print("── what came out of it ────────────────────────────────────────")
    if not err:
        print("    nothing. No noise.")
    else:
        for line in err.splitlines():
            print("   ", line)
    noisy = "Expression" in err or "AlsaOpen" in err
    print("── verdict ────────────────────────────────────────────────────")
    print("    NOISY — PortAudio's complaints reached the terminal"
          if noisy else
          "    QUIET — the refusal, if there was one, stayed where it belongs.")
    return 1 if noisy else 0


if __name__ == "__main__":
    sys.exit(main())
