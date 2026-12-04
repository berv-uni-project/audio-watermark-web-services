"""Property test for the text round trip with non-ASCII content.

Feature: watermark-platform-modernisation, Property 10: Text round trip preserves non-ASCII content
"""

from __future__ import annotations

import math

import numpy as np
from _hypothesis import examples
from hypothesis import given, settings
from hypothesis import strategies as st
from watermark_core import (
    AudioBuffer,
    ExtractStatus,
    InsufficientCapacity,
    Payload,
    RobustnessProfile,
    SourceParams,
    default_algorithm_registry,
    derive,
    encode,
)
from watermark_core.codec import ALGORITHM_VERSION
from watermark_core.types import PayloadType

RATE = 8000
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
PROFILE = RobustnessProfile(
    name="text-round-trip-test", net_bit_rate=300.0, strength=0.3, spreading_factor=16, ecc_rate=0.5
)
_REGISTRY = default_algorithm_registry()

_KEYS = st.text(min_size=8, max_size=32)
_NON_ASCII = st.characters(min_codepoint=0x80, blacklist_categories=("Cs",))
_ANY_CHAR = st.characters(blacklist_categories=("Cs",))


@st.composite
def _texts(draw: st.DrawFn) -> str:
    """Draw 1-12 characters, at least one of them outside ASCII, at most 24 UTF-8 bytes."""
    text = draw(st.text(_ANY_CHAR, max_size=11)) + draw(_NON_ASCII)
    chars = list(text)
    draw(st.randoms(use_true_random=False)).shuffle(chars)
    text = "".join(chars)
    while len(text.encode("utf-8")) > 24:
        text = text[:-1]
    if text.isascii():
        text = draw(_NON_ASCII)
    return text


def _audio(seconds: float, seed: int) -> AudioBuffer:
    rng = np.random.default_rng(seed)
    return AudioBuffer(rng.normal(0.0, 0.1, (1, int(seconds * RATE))), RATE, SOURCE)


# **Validates: Requirements 7.4**
# Example count comes from the Hypothesis profile (ci = 100, dev = fewer); see tests/_hypothesis.py.
@settings(max_examples=examples(), deadline=None)
@given(text=_texts(), key=_KEYS, seed=st.integers(0, 2**16))
def test_text_round_trip_preserves_non_ascii(text: str, key: str, seed: int) -> None:
    keys = derive(key)
    bits = encode(Payload.text(text), keys, PROFILE.ecc_rate)
    embedder = _REGISTRY.get_embedder("ss-v1")

    # Headroom so several copies fit; with one or two ss-v1 extraction is unreliable.
    seconds = max(12.0, 0.025 * bits.size)
    marked = None
    for _ in range(4):
        try:
            marked = embedder.embed(_audio(seconds, seed), bits, keys, PROFILE)
            break
        except InsufficientCapacity as error:
            seconds = math.ceil(max(error.min_duration_s, seconds) * 1.2) + 1
    assert marked is not None, "audio could not be sized to the Payload"

    result = _REGISTRY.get_extractor(ALGORITHM_VERSION).extract(marked, keys, None, PROFILE)

    assert result.status is ExtractStatus.VERIFIED
    assert result.payload_type is PayloadType.TEXT
    assert result.payload == text
