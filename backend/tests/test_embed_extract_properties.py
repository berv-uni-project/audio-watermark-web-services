"""Property test for the embed-extract round trip across algorithms.

Feature: watermark-platform-modernisation, Property 2: Embed-extract round trip across algorithms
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
    legacy_image_size,
)
from watermark_core.codec import ALGORITHM_VERSION
from watermark_core.types import Image, ImageMode

RATE = 8000
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
# A non-default profile is not SNR-clamped. Short spreading keeps the examples fast.
PROFILE = RobustnessProfile(
    name="round-trip-test", net_bit_rate=300.0, strength=0.3, spreading_factor=16, ecc_rate=0.5
)
_REGISTRY = default_algorithm_registry()

_KEYS = st.text(min_size=8, max_size=32)
_ALGORITHMS = st.sampled_from(["ss-v1", "dwt-legacy-v1"])


@st.composite
def _images(draw: st.DrawFn) -> Image:
    """Draw a small 1-bit or 8-bit greyscale image."""
    mode = draw(st.sampled_from([ImageMode.BINARY, ImageMode.GRAY8]))
    width, height = draw(st.integers(1, 6)), draw(st.integers(1, 6))
    count = width * height
    top = 1 if mode is ImageMode.BINARY else 255
    pixels = bytes(draw(st.lists(st.integers(0, top), min_size=count, max_size=count)))
    return Image(width, height, mode, pixels)


_PAYLOADS = st.one_of(
    st.text(min_size=1, max_size=12)
    .filter(lambda s: len(s.encode("utf-8")) <= 24)
    .map(Payload.text),  # noqa: E501
    st.integers(0, 2**64 - 1).map(Payload.reference),
    _images().map(Payload.image),
)


def _audio(seconds: float, channels: int, seed: int) -> AudioBuffer:
    rng = np.random.default_rng(seed)
    base = rng.normal(0.0, 0.1, int(seconds * RATE))
    return AudioBuffer(np.tile(base, (channels, 1)), RATE, SOURCE)


def _embed_with_enough_audio(
    algorithm: str, bits: np.ndarray, keys, channels: int, seed: int
) -> tuple[AudioBuffer, AudioBuffer]:
    """Embed into audio long enough to hold the bits; return (original, marked)."""
    embedder = _REGISTRY.get_embedder(algorithm)
    # Leave headroom over the bare minimum so several copies fit. With one or two copies the
    # ss-v1 sync search is unreliable (about 1 in 3 failed at 12 s for 984 bits).
    seconds = max(12.0, 0.025 * bits.size)
    for _ in range(4):
        original = _audio(seconds, channels, seed)
        try:
            return original, embedder.embed(original, bits, keys, PROFILE)
        except InsufficientCapacity as error:
            seconds = math.ceil(max(error.min_duration_s, seconds) * 1.2) + 1
    raise AssertionError("audio could not be sized to the Payload")


# **Validates: Requirements 6.10, 6.11, 6.13, 6.16, 6.17, 6.19**
# Example count comes from the Hypothesis profile (ci = 100, dev = fewer); see tests/_hypothesis.py.
@settings(max_examples=examples(), deadline=None)
@given(
    algorithm=_ALGORITHMS,
    payload=_PAYLOADS,
    key=_KEYS,
    channels=st.integers(1, 2),
    seed=st.integers(0, 2**16),
)
def test_embed_extract_round_trip(
    algorithm: str, payload: Payload, key: str, channels: int, seed: int
) -> None:
    keys = derive(key)
    bits = encode(payload, keys, PROFILE.ecc_rate)
    original, marked = _embed_with_enough_audio(algorithm, bits, keys, channels, seed)

    assert marked.samples.shape == original.samples.shape
    assert marked.sample_rate == original.sample_rate

    if algorithm == "ss-v1":
        # Blind: the Extractor is chosen by the header's algorithm version.
        extractor = _REGISTRY.get_extractor(ALGORITHM_VERSION)
        result = extractor.extract(marked, keys, None, PROFILE)
    else:
        # Non-blind: named in the request, needs the original audio and the image size.
        extractor = _REGISTRY.get_extractor(algorithm, image_size=legacy_image_size(bits.size))
        result = extractor.extract(marked, keys, original, PROFILE)

    assert result.status is ExtractStatus.VERIFIED
    assert result.payload_type is payload.payload_type
    assert result.payload == payload.data
