"""The ``ss-v1`` keyed spread-spectrum Embedder (Requirements 6.1, 6.4, 6.5, 6.7 to 6.9, 6.15).

Layout, shared with the Extractor:

* Each channel is cut into non-overlapping frames of ``frame_len`` samples. A real FFT with
  orthonormal scaling moves each frame into the frequency domain. The tail that does not fill
  a frame is left unchanged.
* The mid-frequency band (``BAND_LOW_HZ`` up to ``BAND_HIGH_HZ``, below ``0.45`` of the sample
  rate) is selected. The real and imaginary parts of its bins, frame after frame, form one
  *coefficient stream*.
* The stream is cut into *slots* of ``spreading_factor`` coefficients. One slot carries one bit.
* One *copy* is the keyed sync preamble followed by the encoded bits. Slot ``j`` of a copy is
  spread with the keyed chip sequence of position ``j``. Whole copies repeat along the timeline
  while slots remain (Requirement 8.9).
* A bit ``b`` adds ``amplitude * (2b - 1) * chips`` to its slot. The amplitude is
  ``strength`` times the RMS of the channel's band coefficients, so the watermark follows the
  loudness of the host. In the default profile the amplitude is reduced when needed so that the
  SNR stays at or above ``MIN_SNR_DB`` (Requirement 6.7).
* Every channel receives the same bits and the same chips (Requirement 6.5).

The function is pure: the only inputs are the audio, the bits, the keys, and the profile.
"""

from __future__ import annotations

import math

import numpy as np

from .capacity import capacity_bits, min_duration_for_bits
from .errors import InsufficientCapacity, InvalidPayload
from .key_derivation import DerivedKeys, hkdf_expand
from .profiles import DEFAULT_PROFILE_NAME, RobustnessProfile, validate_strength
from .ss_v1_layout import PREAMBLE_BITS, Layout, make_layout
from .types import AudioBuffer

ALGORITHM_ID = "ss-v1"

#: Lower bound of the SNR between original and watermarked audio in the default profile.
MIN_SNR_DB = 30.0
_SNR_MARGIN_DB = 0.05

#: RMS floor for the amplitude, so that near-silent audio still carries the watermark.
_MIN_REFERENCE_RMS = 2.0**-12


def preamble_bits(keys: DerivedKeys) -> np.ndarray:
    """Return the keyed synchronisation preamble as a ``uint8`` 0/1 array."""
    material = hkdf_expand(keys.sync_key, b"watermark-core/ss-v1/preamble", 32)
    rng = np.random.Generator(np.random.PCG64(int.from_bytes(material, "big")))
    return rng.integers(0, 2, PREAMBLE_BITS, dtype=np.uint8)


def chip_matrix(keys: DerivedKeys, positions: int, spreading_factor: int) -> np.ndarray:
    """Return the ``(positions, spreading_factor)`` matrix of keyed +1/-1 chips.

    Row ``j`` depends only on the key and ``j``, so the Extractor can rebuild any prefix
    without knowing the total length.
    """
    rows = [
        keys.generator(b"ss-v1/chip/" + str(j).encode()).integers(
            0, 2, spreading_factor, dtype=np.int8
        )
        for j in range(positions)
    ]
    return np.asarray(rows, dtype=np.float64) * 2.0 - 1.0


def _validate_bits(bits: np.ndarray) -> np.ndarray:
    array = np.asarray(bits)
    if array.ndim != 1 or array.size == 0:
        raise InvalidPayload("The bit sequence must be a non-empty one-dimensional array.")
    if array.min() < 0 or array.max() > 1:
        raise InvalidPayload("The bit sequence must contain only 0 and 1.")
    return array.astype(np.uint8)


class SpreadSpectrumEmbedder:  # pylint: disable=too-few-public-methods
    """``ss-v1`` Embedder."""

    algorithm_id = ALGORITHM_ID

    def embed(
        self,
        audio: AudioBuffer,
        bits: np.ndarray,
        keys: DerivedKeys,
        profile: RobustnessProfile,
    ) -> AudioBuffer:
        """Return a watermarked copy of ``audio``.

        Raises ``InvalidStrength`` for a strength outside the documented range, ``InvalidPayload``
        for a malformed bit sequence, and ``InsufficientCapacity`` when the bits do not fit.
        """
        validate_strength(profile.strength)
        payload_bits = _validate_bits(bits)
        layout = make_layout(audio.sample_rate, audio.frames, profile.spreading_factor)
        self._check_capacity(audio, payload_bits.size, profile)

        sequence = np.concatenate([preamble_bits(keys), payload_bits])
        pattern = self._pattern(sequence, keys, layout)
        samples = np.array(audio.samples, dtype=np.float64, copy=True)
        covered = layout.frame_count * layout.frame_len
        for channel in range(audio.channels):
            samples[channel, :covered] += self._noise(
                audio.samples[channel, :covered], pattern, layout, profile
            )
        np.clip(samples, -1.0, 1.0, out=samples)
        return AudioBuffer(samples, audio.sample_rate, audio.source)

    @staticmethod
    def _check_capacity(audio: AudioBuffer, bit_count: int, profile: RobustnessProfile) -> None:
        capacity = capacity_bits(audio.duration_s, profile, audio.sample_rate)
        if bit_count <= capacity:
            return
        minimum = min_duration_for_bits(bit_count, profile, audio.sample_rate)
        raise InsufficientCapacity(capacity, bit_count, minimum)

    @staticmethod
    def _pattern(sequence: np.ndarray, keys: DerivedKeys, layout: Layout) -> np.ndarray:
        """Return the unit-amplitude coefficient pattern, shape ``(frame_count, coeffs)``."""
        length = sequence.size
        copies = layout.slots // length
        chips = chip_matrix(keys, length, layout.spreading_factor)
        one_copy = ((sequence.astype(np.float64) * 2.0 - 1.0)[:, None] * chips).ravel()
        stream = np.zeros(layout.frame_count * layout.coeffs_per_frame)
        used = np.tile(one_copy, copies)
        stream[: used.size] = used
        return stream.reshape(layout.frame_count, layout.coeffs_per_frame)

    @staticmethod
    def _noise(
        channel: np.ndarray, pattern: np.ndarray, layout: Layout, profile: RobustnessProfile
    ) -> np.ndarray:
        """Return the time-domain watermark signal for the covered part of one channel."""
        frames = channel.reshape(layout.frame_count, layout.frame_len)
        spectrum = np.fft.rfft(frames, axis=1, norm="ortho")
        band = spectrum[:, layout.bin_low : layout.bin_high]
        rms = max(float(np.sqrt(np.mean(band.real**2 + band.imag**2) / 2.0)), _MIN_REFERENCE_RMS)

        delta = np.zeros_like(spectrum)
        bins = layout.band_bins
        delta[:, layout.bin_low : layout.bin_high] = pattern[:, :bins] + 1j * pattern[:, bins:]
        noise = np.fft.irfft(delta, n=layout.frame_len, axis=1, norm="ortho").ravel()
        noise *= profile.strength * rms

        if profile.name == DEFAULT_PROFILE_NAME:
            noise = _clamp_snr(channel, noise)
        return noise


def _clamp_snr(signal: np.ndarray, noise: np.ndarray) -> np.ndarray:
    """Scale ``noise`` down so that the SNR against ``signal`` is at least ``MIN_SNR_DB``."""
    signal_energy = float(np.sum(signal**2))
    noise_energy = float(np.sum(noise**2))
    if noise_energy <= 0.0:
        return noise
    limit = signal_energy / 10.0 ** ((MIN_SNR_DB + _SNR_MARGIN_DB) / 10.0)
    if noise_energy <= limit:
        return noise
    return noise * math.sqrt(limit / noise_energy)
