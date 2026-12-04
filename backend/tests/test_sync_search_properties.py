"""Property test for the ss-v1 synchronisation search.

Feature: watermark-platform-modernisation, Property 12: Synchronisation search survives cropping and shifting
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

RATE = 8000
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
PROFILE = RobustnessProfile(
    name="sync-test", net_bit_rate=300.0, strength=0.3, spreading_factor=16, ecc_rate=0.5
)
_REGISTRY = default_algorithm_registry()

# The margin: the audio keeps its start within the first second of the sync span.
_MAX_OFFSET = RATE  # up to one second of samples


def _audio(seconds: float, seed: int) -> AudioBuffer:
    rng = np.random.default_rng(seed)
    return AudioBuffer(rng.normal(0.0, 0.1, (1, int(seconds * RATE))), RATE, SOURCE)


def _embed(bits: np.ndarray, keys, seed: int) -> AudioBuffer:
    """Embed into audio with headroom for several copies, so the search is reliable."""
    embedder = _REGISTRY.get_embedder("ss-v1")
    seconds = max(12.0, 0.025 * bits.size) + 2.0
    for _ in range(4):
        try:
            return embedder.embed(_audio(seconds, seed), bits, keys, PROFILE)
        except InsufficientCapacity as error:
            seconds = math.ceil(max(error.min_duration_s, seconds) * 1.2) + 1
    raise AssertionError("audio could not be sized to the Payload")


# **Validates: Requirements 8.8**
# Example count comes from the Hypothesis profile (ci = 100, dev = fewer); see tests/_hypothesis.py.
@settings(max_examples=examples(), deadline=None)
@given(
    text=st.text(min_size=1, max_size=8).filter(lambda s: len(s.encode("utf-8")) <= 16),
    key=st.text(min_size=8, max_size=32),
    seed=st.integers(0, 2**16),
    crop=st.integers(0, _MAX_OFFSET),
    pad=st.integers(0, _MAX_OFFSET),
)
def test_sync_search_survives_crop_and_shift(
    text: str, key: str, seed: int, crop: int, pad: int
) -> None:
    payload = Payload.text(text)
    keys = derive(key)
    bits = encode(payload, keys, PROFILE.ecc_rate)
    marked = _embed(bits, keys, seed)

    # Crop the start, then prepend silence: the frame grid moves by an unknown amount.
    samples = marked.samples[:, crop:]
    samples = np.concatenate([np.zeros((samples.shape[0], pad)), samples], axis=1)
    moved = AudioBuffer(samples, marked.sample_rate, marked.source)

    extractor = _REGISTRY.get_extractor(ALGORITHM_VERSION)
    result = extractor.extract(moved, keys, None, PROFILE)

    assert result.status is ExtractStatus.VERIFIED
    assert result.payload == payload.data
