"""Property test for strength validation (Requirement 6.8)."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core import (
    AudioBuffer,
    InvalidStrength,
    SourceParams,
    SpreadSpectrumEmbedder,
    derive,
    get_profile,
    validate_strength,
)
from watermark_core.profiles import MAX_STRENGTH, MIN_STRENGTH

_RATE = 44100
_KEYS = derive("correct horse battery staple")
_AUDIO = AudioBuffer(
    np.random.default_rng(1).normal(0.0, 0.1, (1, 8 * _RATE)),
    _RATE,
    SourceParams(bit_depth=16, subtype="PCM_16"),
)
_BITS = np.random.default_rng(2).integers(0, 2, 16, dtype=np.uint8)

_in_range = st.floats(min_value=MIN_STRENGTH, max_value=MAX_STRENGTH)
_out_of_range = st.one_of(
    st.floats(max_value=MIN_STRENGTH, exclude_max=True, allow_nan=False),
    st.floats(min_value=MAX_STRENGTH, exclude_min=True, allow_nan=False),
    st.just(math.nan),
)
_any_strength = st.one_of(_in_range, _out_of_range)


def _in_documented_range(strength: float) -> bool:
    return math.isfinite(strength) and MIN_STRENGTH <= strength <= MAX_STRENGTH


# Feature: watermark-platform-modernisation, Property 7: Strength validation matches the documented range  # noqa: E501
# **Validates: Requirements 6.8**
@settings(max_examples=200, deadline=None)
@given(strength=_any_strength)
def test_strength_validation_matches_documented_range(strength: float) -> None:
    expected_ok = _in_documented_range(strength)
    base = get_profile("standard")

    if expected_ok:
        assert validate_strength(strength) == strength
        assert base.with_strength(strength).strength == strength
    else:
        with pytest.raises(InvalidStrength):
            validate_strength(strength)
        with pytest.raises(InvalidStrength):
            base.with_strength(strength)


# Feature: watermark-platform-modernisation, Property 7: Strength validation matches the documented range  # noqa: E501
# **Validates: Requirements 6.8**
@settings(max_examples=100, deadline=None)
@given(strength=_any_strength)
def test_embedder_accepts_strength_if_and_only_if_in_range(strength: float) -> None:
    embedder = SpreadSpectrumEmbedder()
    base = get_profile("standard")

    if _in_documented_range(strength):
        profile = replace(base, strength=strength)
        out = embedder.embed(_AUDIO, _BITS, _KEYS, profile)
        assert out.samples.shape == _AUDIO.samples.shape
    else:
        with pytest.raises(InvalidStrength):
            embedder.embed(_AUDIO, _BITS, _KEYS, replace(base, strength=strength))
