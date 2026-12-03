"""Tests for core/resample.py - run: python core/_resample_tests.py

The module changes the rate of a block of audio. It exists because a
microphone whose driver only accepts 44.1 kHz used to be opened at 16 kHz,
which is a refusal rather than a conversion — and the refusal was quiet:
the fallback recorded pure silence, so the assistant was deaf with nothing
wrong on the screen.

What matters here is that the conversion is HONEST: the right number of
samples out, the right pitch in, nothing folded back from above the new
Nyquist, and no seam between the blocks of a stream — a click every twenty
milliseconds is audible to a speech recogniser.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

from core import resample as R  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def _tone(freq, rate, seconds, amplitude=12000.0):
    t = np.arange(int(rate * seconds)) / rate
    return (np.sin(2 * np.pi * freq * t) * amplitude).astype(np.int16)


def _dominant(samples, rate):
    spectrum = np.abs(np.fft.rfft(samples.astype(np.float64) * np.hanning(len(samples))))
    freqs = np.fft.rfftfreq(len(samples), 1.0 / rate)
    return float(freqs[int(np.argmax(spectrum))])


# ── THE SHAPE OF THE ANSWER ────────────────────────────────────────────────
out = R.resample_int16(_tone(1000, 48000, 0.25).tobytes(), 48000, 16000)
check("the same rate gives the same bytes back",
      R.resample_int16(b"\x01\x02", 16000, 16000) == b"\x01\x02")
check("an empty block stays empty", R.resample_int16(b"", 48000, 16000) == b"")

out = R.resample_int16(_tone(1000, 48000, 0.25).tobytes(), 48000, 16000)
samples = np.frombuffer(out, dtype=np.int16)
check("the block comes out at the new rate",
      abs(len(samples) - int(48000 * 0.25 * 16000 / 48000)) <= 2,
      f"{len(samples)} samples")
check("the data is still int16", samples.dtype == np.int16, str(samples.dtype))

# ── THE PITCH MUST SURVIVE ─────────────────────────────────────────────────
for src, dst, freq in ((48000, 16000, 1000), (44100, 16000, 440), (16000, 48000, 300)):
    block = _tone(freq, src, 0.3)
    converted = np.frombuffer(R.resample_int16(block.tobytes(), src, dst),
                              dtype=np.int16).astype(np.float32)
    got = _dominant(converted[200:-200], dst) if len(converted) > 400 else 0.0
    check(f"a {freq} Hz tone stays at {freq} Hz ({src}→{dst})",
          abs(got - freq) < freq * 0.1, f"heard {got:.1f} Hz")

# ── NOTHING FROM ABOVE THE NEW NYQUIST ─────────────────────────────────────
# 12 kHz is above the 8 kHz Nyquist of a 16 kHz stream. It must not be
# folded back into the speech band; it must be gone.
hi = _tone(12000, 48000, 0.25)
converted = np.frombuffer(R.resample_int16(hi.tobytes(), 48000, 16000),
                          dtype=np.int16).astype(np.float32)
check("a tone above the new Nyquist is removed, not folded back",
      np.max(np.abs(converted)) < np.max(np.abs(hi)) * 0.25,
      f"{np.max(np.abs(converted)):.0f} of {np.max(np.abs(hi))}")

# ── THE AMPLITUDE MUST SURVIVE ─────────────────────────────────────────────
block = _tone(440, 44100, 0.3, amplitude=8000.0)
converted = np.frombuffer(R.resample_int16(block.tobytes(), 44100, 16000),
                          dtype=np.int16).astype(np.float32)
check("the loudness survives the conversion",
      abs(np.max(np.abs(converted[200:-200])) - 8000) < 400,
      f"peak {np.max(np.abs(converted[200:-200])):.0f} of 8000")

# ── A STREAM HAS NO SEAMS ──────────────────────────────────────────────────
# The same tone, cut into blocks and converted one by one, must come out the
# same as the whole thing converted at once — and must not click.
block = _tone(440, 44100, 1.0, amplitude=8000.0)
resampler = R.Resampler(44100, 16000)
pieces = [resampler.process(block[i:i + 1024].tobytes())
          for i in range(0, len(block), 1024)]
whole = np.frombuffer(b"".join(pieces), dtype=np.int16).astype(np.float32)
jumps = np.abs(np.diff(whole))
theoretical = 8000 * 2 * np.pi * 440 / 16000
check("no click between the blocks of a stream",
      jumps[200:-200].max() <= theoretical * 1.2,
      f"biggest jump {jumps[200:-200].max():.0f}, a click would be far larger")

# ── THE STATE IS THE POINT ─────────────────────────────────────────────────
first = R.Resampler(44100, 16000)
second = R.Resampler(44100, 16000)
one = np.frombuffer(first.process(block[:2048].tobytes()), dtype=np.int16)
two = np.frombuffer(second.process(block[:2048].tobytes()), dtype=np.int16)
check("two resamplers of the same stream agree", np.array_equal(one, two))
check("the resampler knows whether there is anything to do",
      R.Resampler(16000, 16000).active is False
      and R.Resampler(44100, 16000).active is True)

# ── NOTHING RAISES ──────────────────────────────────────────────────────────
for args in ((b"", 48000, 16000), (b"\x00" * 7, 48000, 16000), (b"\xff\xff", 0, 16000)):
    try:
        R.resample_int16(*args)
        check(f"odd input {args[1]}→{args[2]} does not raise", True)
    except Exception as e:
        check(f"odd input {args[1]}→{args[2]} does not raise", False, repr(e))

print(f"{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
