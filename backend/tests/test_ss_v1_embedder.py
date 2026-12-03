"""Unit tests for the ss-v1 Embedder (Requirements 6.1, 6.5, 6.7 to 6.9, 6.15, 8.9)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from watermark_core import (
    AudioBuffer,
    InsufficientCapacity,
    InvalidStrength,
    SourceParams,
    SpreadSpectrumEmbedder,
    derive,
    get_profile,
)
from watermark_core.ss_v1 import MIN_SNR_DB, PREAMBLE_BITS, chip_matrix, make_layout, preamble_bits

RATE = 44100
KEYS = derive("correct horse battery staple")
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")


def _audio(seconds: float, channels: int = 1, seed: int = 1) -> AudioBuffer:
    rng = np.random.default_rng(seed)
    base = rng.normal(0.0, 0.1, int(seconds * RATE))
    samples = np.tile(base, (channels, 1))
    return AudioBuffer(samples, RATE, SOURCE)


def _bits(count: int, seed: int = 2) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 2, count, dtype=np.uint8)


def _snr_db(original: np.ndarray, marked: np.ndarray) -> float:
    return 10 * np.log10(np.sum(original**2) / np.sum((marked - original) ** 2))


def _soft_values(audio: AudioBuffer, length: int, profile_sf: int) -> np.ndarray:
    """Correlate the first copy of a watermarked channel with the keyed chips."""
    layout = make_layout(audio.sample_rate, audio.frames, profile_sf)
    covered = layout.frame_count * layout.frame_len
    frames = audio.samples[0, :covered].reshape(layout.frame_count, layout.frame_len)
    spectrum = np.fft.rfft(frames, axis=1, norm="ortho")[:, layout.bin_low : layout.bin_high]
    stream = np.concatenate([spectrum.real, spectrum.imag], axis=1).ravel()
    slots = stream[: length * profile_sf].reshape(length, profile_sf)
    return np.sum(slots * chip_matrix(KEYS, length, profile_sf), axis=1)


def test_embedding_is_deterministic() -> None:
    profile = get_profile("standard")
    audio, bits = _audio(8.0), _bits(200)
    first = SpreadSpectrumEmbedder().embed(audio, bits, KEYS, profile)
    second = SpreadSpectrumEmbedder().embed(audio, bits, KEYS, profile)
    assert np.array_equal(first.samples, second.samples)


def test_embedding_keeps_format_and_does_not_modify_input() -> None:
    profile = get_profile("standard")
    audio = _audio(8.0, channels=2)
    before = audio.samples.copy()
    out = SpreadSpectrumEmbedder().embed(audio, _bits(200), KEYS, profile)
    assert out.samples.shape == audio.samples.shape
    assert out.sample_rate == audio.sample_rate
    assert out.source == audio.source
    assert np.array_equal(audio.samples, before)
    assert not np.array_equal(out.samples, before)


def test_default_profile_snr_is_at_least_30_db_even_at_max_strength() -> None:
    profile = get_profile("standard").with_strength(0.5)
    audio = _audio(8.0)
    out = SpreadSpectrumEmbedder().embed(audio, _bits(200), KEYS, profile)
    assert _snr_db(audio.samples, out.samples) >= MIN_SNR_DB


def test_every_channel_carries_the_same_bits() -> None:
    profile = get_profile("standard")
    audio = _audio(8.0, channels=2)
    out = SpreadSpectrumEmbedder().embed(audio, _bits(200), KEYS, profile)
    assert np.array_equal(out.samples[0], out.samples[1])


def test_preamble_and_bits_are_recoverable_by_correlation() -> None:
    # A non-default profile is not SNR-clamped, so one copy is strong enough to read exactly.
    profile = replace(get_profile("standard"), name="strong-test", strength=0.5)
    bits = _bits(200)
    out = SpreadSpectrumEmbedder().embed(_audio(8.0), bits, KEYS, profile)
    sequence = np.concatenate([preamble_bits(KEYS), bits])
    soft = _soft_values(out, sequence.size, profile.spreading_factor)
    assert np.array_equal((soft > 0).astype(np.uint8), sequence)


def test_copies_repeat_along_the_timeline() -> None:
    profile = get_profile("standard")
    bits = _bits(100)
    out = SpreadSpectrumEmbedder().embed(_audio(20.0), bits, KEYS, profile)
    layout = make_layout(RATE, out.frames, profile.spreading_factor)
    length = PREAMBLE_BITS + bits.size
    assert layout.slots // length >= 2


@pytest.mark.parametrize("strength", [0.0, 0.0001, 0.6, float("nan")])
def test_strength_outside_range_is_rejected(strength: float) -> None:
    profile = get_profile("standard")
    object.__setattr__(profile, "strength", strength)
    with pytest.raises(InvalidStrength):
        SpreadSpectrumEmbedder().embed(_audio(8.0), _bits(100), KEYS, profile)


def test_insufficient_capacity_reports_capacity_and_minimum_duration() -> None:
    profile = get_profile("standard")
    audio = _audio(2.0)
    bits = _bits(1000)
    with pytest.raises(InsufficientCapacity) as caught:
        SpreadSpectrumEmbedder().embed(audio, bits, KEYS, profile)
    error = caught.value
    assert error.code == "insufficient_capacity"
    assert error.capacity_bits < bits.size
    assert error.required_bits == bits.size
    assert error.min_duration_s >= bits.size / profile.net_bit_rate

    longer = _audio(error.min_duration_s + 0.1)
    SpreadSpectrumEmbedder().embed(longer, bits, KEYS, profile)
