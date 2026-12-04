"""Property test for the SNR floor of the default Robustness_Profile (Requirement 6.7)."""

from __future__ import annotations

import numpy as np
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from watermark_core import (
    DEFAULT_PROFILE_NAME,
    AudioBuffer,
    SourceParams,
    SpreadSpectrumEmbedder,
    derive,
    get_profile,
)
from watermark_core.profiles import MAX_STRENGTH, MIN_STRENGTH
from watermark_core.ss_v1 import MIN_SNR_DB

SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
DURATION_S = 5.0


def _snr_db(original: np.ndarray, marked: np.ndarray) -> float:
    return 10.0 * np.log10(np.sum(original**2) / np.sum((marked - original) ** 2))


@st.composite
def _audio_buffers(draw: st.DrawFn) -> AudioBuffer:
    """Draw a valid audio buffer: varied rate, channel count, level, and signal shape."""
    rate = draw(st.sampled_from([22050, 44100, 48000]))
    channels = draw(st.integers(min_value=1, max_value=2))
    level = draw(st.floats(min_value=0.001, max_value=0.9))
    seed = draw(st.integers(min_value=0, max_value=2**32 - 1))
    tone_hz = draw(st.floats(min_value=50.0, max_value=5000.0))
    tone_share = draw(st.floats(min_value=0.0, max_value=1.0))

    frames = int(DURATION_S * rate)
    rng = np.random.default_rng(seed)
    time = np.arange(frames) / rate
    mono = tone_share * np.sin(2 * np.pi * tone_hz * time)
    mono = mono + (1.0 - tone_share) * rng.standard_normal(frames) * 0.3
    mono = np.clip(mono, -1.0, 1.0)
    peak = float(np.max(np.abs(mono)))
    mono = mono / peak * level if peak > 0 else mono
    return AudioBuffer(np.tile(mono, (channels, 1)), rate, SOURCE)


@st.composite
def _bit_sequences(draw: st.DrawFn) -> np.ndarray:
    """Draw a payload bit sequence that fits the default profile capacity of the audio."""
    count = draw(st.integers(min_value=1, max_value=64))
    seed = draw(st.integers(min_value=0, max_value=2**32 - 1))
    return np.random.default_rng(seed).integers(0, 2, count, dtype=np.uint8)


# Feature: watermark-platform-modernisation, Property 6: Default profile meets the SNR floor
# **Validates: Requirements 6.7**
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
@given(
    audio=_audio_buffers(),
    bits=_bit_sequences(),
    strength=st.floats(min_value=MIN_STRENGTH, max_value=MAX_STRENGTH),
    passphrase=st.text(min_size=1, max_size=32),
)
def test_default_profile_meets_snr_floor(
    audio: AudioBuffer, bits: np.ndarray, strength: float, passphrase: str
) -> None:
    """For any valid audio and Payload bits, the default profile keeps SNR >= 30 dB."""
    profile = get_profile(DEFAULT_PROFILE_NAME).with_strength(strength)
    marked = SpreadSpectrumEmbedder().embed(audio, bits, derive(passphrase), profile)

    assert not np.array_equal(marked.samples, audio.samples)
    assert _snr_db(audio.samples, marked.samples) >= MIN_SNR_DB
