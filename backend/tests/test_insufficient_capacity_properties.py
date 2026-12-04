"""Property test for insufficient capacity reporting (Requirement 6.9)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from watermark_core import (
    AudioBuffer,
    ImageMode,
    InsufficientCapacity,
    PayloadDescription,
    PayloadType,
    SourceParams,
    SpreadSpectrumEmbedder,
    capacity_bits,
    check,
    derive,
    get_profile,
)
from watermark_core.capacity import min_duration_s, required_bits

_RATES = [8000, 22050, 44100, 48000]
_KEYS = derive("correct horse battery staple")
_EMBEDDER = SpreadSpectrumEmbedder()

_rates = st.sampled_from(_RATES)
_profiles = st.sampled_from(["light", "standard", "robust"]).map(get_profile)

_payloads = st.one_of(
    st.just(PayloadDescription(PayloadType.REFERENCE)),
    st.integers(min_value=1, max_value=300).map(
        lambda n: PayloadDescription(PayloadType.TEXT, byte_length=n)
    ),
    st.builds(
        PayloadDescription,
        payload_type=st.just(PayloadType.IMAGE),
        width=st.integers(min_value=1, max_value=32),
        height=st.integers(min_value=1, max_value=32),
        image_mode=st.sampled_from([ImageMode.BINARY, ImageMode.GRAY8]),
    ),
)


@st.composite
def _too_short_cases(draw):
    payload = draw(_payloads)
    profile = draw(_profiles)
    rate = draw(_rates)
    needed = required_bits(payload, profile)
    max_frames = math.ceil(min_duration_s(payload, profile, rate) * rate)
    # From a single sample up to the minimum: short audio is limited by the physical slot count,
    # longer audio by the net bit rate.
    frames = draw(st.integers(min_value=1, max_value=max_frames))
    return payload, profile, rate, needed, frames


# Feature: watermark-platform-modernisation, Property 8: Insufficient capacity is reported consistently  # noqa: E501
# **Validates: Requirements 6.9**
@settings(max_examples=100, deadline=None)
@given(case=_too_short_cases())
def test_insufficient_capacity_matches_capacity_estimator(case) -> None:
    payload, profile, rate, needed, frames = case
    audio = AudioBuffer(np.zeros((1, frames)), rate, SourceParams(bit_depth=16, subtype="PCM_16"))
    assume(not check(audio.duration_s, payload, profile, rate).fits)
    bits = np.random.default_rng(needed).integers(0, 2, needed, dtype=np.uint8)

    with pytest.raises(InsufficientCapacity) as caught:
        _EMBEDDER.embed(audio, bits, _KEYS, profile)

    error = caught.value
    assert error.code == "insufficient_capacity"
    assert error.required_bits == needed
    assert error.capacity_bits == capacity_bits(audio.duration_s, profile, rate)
    assert error.min_duration_s == min_duration_s(payload, profile, rate)
    assert error.capacity_bits < error.required_bits
    assert error.min_duration_s > audio.duration_s

