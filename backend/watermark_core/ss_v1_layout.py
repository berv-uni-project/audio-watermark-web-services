"""Slot layout of the ``ss-v1`` watermark (Requirements 6.9, 8.9, 16.3).

The Embedder, the Extractor, and the Capacity_Estimator all read the layout from here, so the
physical number of bit slots in a signal has one definition. See :mod:`watermark_core.ss_v1`
for the description of frames, band, coefficient stream, slots, and copies.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

#: Length of the keyed synchronisation preamble that starts each copy, in bits.
PREAMBLE_BITS = 32

BAND_LOW_HZ = 1000.0
BAND_HIGH_HZ = 12000.0
_BAND_NYQUIST_FRACTION = 0.45

_MIN_FRAME_LEN = 256
_MAX_FRAME_LEN = 8192
_REFERENCE_FRAME_LEN = 2048
_REFERENCE_RATE = 44100


@dataclass(frozen=True)
class Layout:
    """Where the slots of an ``ss-v1`` watermark sit in an audio signal of a given size."""

    frame_len: int
    frame_count: int
    bin_low: int
    bin_high: int
    spreading_factor: int

    @property
    def band_bins(self) -> int:
        """Number of FFT bins in the band."""
        return self.bin_high - self.bin_low

    @property
    def coeffs_per_frame(self) -> int:
        """Real coefficients per frame (real and imaginary parts of the band bins)."""
        return 2 * self.band_bins

    @property
    def slots(self) -> int:
        """Number of bit slots in the whole signal."""
        return (self.frame_count * self.coeffs_per_frame) // self.spreading_factor


def make_layout(sample_rate: int, frames: int, spreading_factor: int) -> Layout:
    """Compute the slot layout for ``frames`` samples per channel at ``sample_rate``."""
    scaled = _REFERENCE_FRAME_LEN * sample_rate / _REFERENCE_RATE
    frame_len = 2 ** round(math.log2(max(scaled, 1.0)))
    frame_len = min(max(frame_len, _MIN_FRAME_LEN), _MAX_FRAME_LEN)
    high_hz = min(BAND_HIGH_HZ, _BAND_NYQUIST_FRACTION * sample_rate)
    bin_low = max(1, math.ceil(BAND_LOW_HZ * frame_len / sample_rate))
    bin_high = max(bin_low, math.floor(high_hz * frame_len / sample_rate) + 1)
    return Layout(frame_len, frames // frame_len, bin_low, bin_high, spreading_factor)


def physical_capacity_bits(sample_rate: int, frames: int, spreading_factor: int) -> int:
    """Return the payload bits that fit in ``frames`` samples, after the preamble."""
    layout = make_layout(sample_rate, frames, spreading_factor)
    return max(0, layout.slots - PREAMBLE_BITS)


def min_frames_for_bits(sample_rate: int, bit_count: int, spreading_factor: int) -> int:
    """Return the fewest samples per channel whose physical capacity is ``bit_count`` bits."""
    layout = make_layout(sample_rate, 0, spreading_factor)
    coeffs_needed = (PREAMBLE_BITS + bit_count) * spreading_factor
    frame_count = -(-coeffs_needed // max(layout.coeffs_per_frame, 1))
    return frame_count * layout.frame_len
