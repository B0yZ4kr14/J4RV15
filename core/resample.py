"""
core/resample.py — change the rate of a block of audio, with the filter that
keeps the change honest.

WHY THIS EXISTS
    The assistant speaks 16 kHz to the model, and it used to OPEN THE
    MICROPHONE at 16 kHz whatever the hardware said. On a machine whose
    microphone only runs at 44.1 kHz that is not a conversion, it is a
    refusal: PortAudio answers "Invalid sample rate" and the microphone is
    never opened.

    And the refusal is quiet, which is the worst kind. The fallback is the
    system default, which on that machine DOES open at 16 kHz — and records
    pure silence, because the sound server owns the real device and the
    ALSA bridge sees nothing. The assistant then listens, hears nothing, and
    says nothing, with no error anywhere: an assistant that is deaf.

    So the microphone is opened at the rate the hardware really runs at, and
    the audio is converted here, once, on the way to the model.

WHY THE FILTER IS HERE
    Dropping 44 100 samples per second down to 16 000 without a filter
    folds everything above 8 kHz back into the speech band: the result is
    not quieter, it is wrong, and the model hears a different voice than
    the one in the room. A windowed sinc — the textbook low-pass — is what
    keeps what is above the new Nyquist out.

WHY THE STATE IS KEPT
    A microphone is a STREAM: block after block, forever. Filtering and
    interpolating each block on its own would put a discontinuity at every
    boundary — a small click every 20 milliseconds — and would restart the
    filter's history each time. So this keeps the filter's tail and the
    fractional position between blocks, and the stream stays continuous.
"""
from __future__ import annotations

import numpy as np

# The filter's length, in samples, and the history kept between blocks.
# A longer filter is a sharper cut-off; the length grows with how much is
# being thrown away, because a filter that removes a lot needs more taps to
# do it cleanly.
_MIN_TAPS = 17
_MAX_TAPS = 129

_filter_cache: dict[tuple[int, int], np.ndarray] = {}


def _lowpass(src_rate: int, dst_rate: int) -> np.ndarray:
    """A windowed-sinc low-pass for this rate change, normalised to unity.

    The cut-off is half the NEW rate: everything above it is beyond the
    point where the new stream could carry it, so it is removed rather
    than folded back.
    """
    key = (int(src_rate), int(dst_rate))
    cached = _filter_cache.get(key)
    if cached is not None:
        return cached
    ratio = src_rate / float(dst_rate) if dst_rate else 1.0
    taps = int(np.clip(round(_MIN_TAPS * ratio), _MIN_TAPS, _MAX_TAPS))
    if taps % 2 == 0:
        taps += 1
    # The cut-off, as a fraction of the sample rate (0.5 is Nyquist).
    cutoff = 0.5 * min(1.0, dst_rate / float(src_rate))
    n = np.arange(taps, dtype=np.float64) - (taps - 1) / 2.0
    h = np.sinc(2.0 * cutoff * n) * np.hanning(taps)
    total = float(np.sum(h))
    if abs(total) < 1e-9:
        h = np.zeros(taps, dtype=np.float64)
        h[taps // 2] = 1.0
    else:
        h = h / total
    out = h.astype(np.float32)
    _filter_cache[key] = out
    return out


class Resampler:
    """int16 mono PCM from one rate to another, block after block.

    The state — the filter's tail and the fractional position — belongs to
    the instance, so a stream resampled through it has no seams.
    """

    def __init__(self, src_rate: int, dst_rate: int):
        self.src_rate = int(src_rate)
        self.dst_rate = int(dst_rate)
        self._step = (self.src_rate / float(self.dst_rate)) if self.dst_rate else 1.0
        self._h = _lowpass(self.src_rate, self.dst_rate)
        self._tail = np.zeros(len(self._h) - 1, dtype=np.float32)
        self._buf = np.zeros(0, dtype=np.float32)
        self._total = 0          # filtered samples produced so far
        self._pos = 0.0          # where the next output sample is wanted
        self._carry = b""        # a half sample left over from the last block

    @property
    def active(self) -> bool:
        """Is there anything to do? False when the rates already agree."""
        return self.src_rate != self.dst_rate and self.src_rate > 0

    def process(self, pcm: bytes) -> bytes:
        """One block of int16 mono PCM at the source rate, at the target rate."""
        if not pcm or not self.active:
            return pcm
        # A sample is two bytes. A block that ends in the middle of one is
        # kept for the next block rather than refused — this module is on
        # the audio path, and nothing here may raise.
        data = self._carry + pcm
        whole = len(data) - (len(data) % 2)
        self._carry = data[whole:]
        data = data[:whole]
        if not data:
            return b""
        x = np.frombuffer(data, dtype=np.int16).astype(np.float32)
        if x.size == 0:
            return b""

        # Filter. The tail is prepended so the filter sees the samples
        # before this block, and the new tail is kept for the next one.
        joined = np.concatenate([self._tail, x])
        filtered = np.convolve(joined, self._h, mode="valid").astype(np.float32)
        self._tail = joined[-(len(self._h) - 1):]

        # The filtered history, and the global index of its first sample.
        base = self._total - len(self._buf)
        self._buf = np.concatenate([self._buf, filtered])
        self._total += filtered.size

        # Take the samples that are wanted, interpolating between the two
        # neighbours of each position.
        out: list[float] = []
        while self._pos + 1.0 < self._total:
            index = int(self._pos)
            frac = self._pos - index
            j = index - base
            if j < 0 or j + 1 >= self._buf.size:
                break
            out.append(float(self._buf[j] * (1.0 - frac) + self._buf[j + 1] * frac))
            self._pos += self._step

        # Keep only what the next block can still need.
        keep_from = int(self._pos) - base - 1
        if keep_from > 0:
            self._buf = self._buf[keep_from:]

        if not out:
            return b""
        return np.asarray(out, dtype=np.float32).astype(np.int16).tobytes()


def resample_int16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """One block, converted, without any state between blocks.

    For a single buffer this is exact enough. For a STREAM use Resampler:
    it is the same work with the filter's memory kept, and a stream needs
    that memory.
    """
    if not pcm or src_rate == dst_rate or src_rate <= 0 or dst_rate <= 0:
        return pcm
    return Resampler(src_rate, dst_rate).process(pcm)
