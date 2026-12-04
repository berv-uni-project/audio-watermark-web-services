"""Property test for the verification status of an extraction.

Feature: watermark-platform-modernisation, Property 11: Verification status reflects key correctness and tampering
"""

from __future__ import annotations

import math

import numpy as np
from _hypothesis import examples
from hypothesis import assume, given, settings
from hypothesis import strategies as st
from watermark_core import (
    AudioBuffer,
    ExtractResult,
    ExtractStatus,
    InsufficientCapacity,
    Payload,
    RobustnessProfile,
    SourceParams,
    codec,
    default_algorithm_registry,
    derive,
    encode,
)
from watermark_core.codec import ALGORITHM_VERSION

RATE = 8000
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
# A non-default profile is not SNR-clamped. Short spreading keeps the examples fast.
PROFILE = RobustnessProfile(
    name="status-test", net_bit_rate=300.0, strength=0.3, spreading_factor=16, ecc_rate=0.5
)
_REGISTRY = default_algorithm_registry()

_KEYS = st.text(min_size=8, max_size=32)
_ASCII_TEXT = st.text(
    alphabet=st.characters(min_codepoint=0x20, max_codepoint=0x7E), min_size=1, max_size=12
)
_REFERENCES = st.integers(0, 2**64 - 1).map(Payload.reference)
# Text is limited to ASCII so a flipped low bit in the body still parses as the same type.
_TAMPERABLE = st.one_of(_ASCII_TEXT.map(Payload.text), _REFERENCES)
_PAYLOADS = _TAMPERABLE


def _audio(seconds: float, seed: int) -> AudioBuffer:
    rng = np.random.default_rng(seed)
    return AudioBuffer(rng.normal(0.0, 0.1, (1, int(seconds * RATE))), RATE, SOURCE)


def _embed(bits: np.ndarray, keys, seed: int) -> AudioBuffer:
    """Embed ``bits`` into audio with headroom for several copies; return the marked audio."""
    embedder = _REGISTRY.get_embedder("ss-v1")
    # Headroom over the bare minimum so several copies fit and the sync search is reliable.
    seconds = max(12.0, 0.025 * bits.size)
    for _ in range(4):
        try:
            return embedder.embed(_audio(seconds, seed), bits, keys, PROFILE)
        except InsufficientCapacity as error:
            seconds = math.ceil(max(error.min_duration_s, seconds) * 1.2) + 1
    raise AssertionError("audio could not be sized to the Payload")


def _extract(marked: AudioBuffer, keys) -> ExtractResult:
    extractor = _REGISTRY.get_extractor(ALGORITHM_VERSION)
    return extractor.extract(marked, keys, None, PROFILE)


def _tamper(payload: Payload, keys, *, target: str) -> np.ndarray:
    """Encode ``payload`` with one byte of the body or of the Integrity_Tag altered.

    The Reed-Solomon coding is redone over the altered bytes, so the stream stays decodable
    and only the Integrity_Tag check can notice the change.
    """
    body = codec._body_and_header_fields(payload)[0]  # noqa: SLF001
    raw = np.packbits(encode(payload, keys, PROFILE.ecc_rate)).tobytes()
    header_end = codec._HEADER_CODED_BYTES  # noqa: SLF001
    plan = codec._block_plan(len(body) + codec._TAG_BYTES, PROFILE.ecc_rate)  # noqa: SLF001
    data, _ = codec._rs_decode(raw[header_end:], plan)  # noqa: SLF001
    altered = bytearray(data)
    altered[0 if target == "body" else -1] ^= 0x01
    coded = raw[:header_end] + codec._rs_encode(bytes(altered), plan)  # noqa: SLF001
    return np.unpackbits(np.frombuffer(coded, dtype=np.uint8))


def _check_measures(result: ExtractResult) -> None:
    assert result.ber_estimate is not None
    assert 0.0 <= result.ber_estimate <= 1.0
    assert result.corrected_symbols is not None
    assert result.corrected_symbols >= 0


# **Validates: Requirements 8.1, 8.4**
# Example count comes from the Hypothesis profile (ci = 100, dev = fewer); see tests/_hypothesis.py.
@settings(max_examples=examples(0.3), deadline=None)
@given(payload=_PAYLOADS, key=_KEYS, seed=st.integers(0, 2**16))
def test_correct_key_unmodified_audio_is_verified(payload: Payload, key: str, seed: int) -> None:
    keys = derive(key)
    marked = _embed(encode(payload, keys, PROFILE.ecc_rate), keys, seed)

    result = _extract(marked, keys)

    assert result.status is ExtractStatus.VERIFIED
    assert result.payload == payload.data
    _check_measures(result)


# **Validates: Requirements 8.2, 8.4**
# Example count comes from the Hypothesis profile (ci = 100, dev = fewer); see tests/_hypothesis.py.
@settings(max_examples=examples(0.3), deadline=None)
@given(
    payload=_TAMPERABLE,
    key=_KEYS,
    seed=st.integers(0, 2**16),
    target=st.sampled_from(["body", "tag"]),
)
def test_altered_body_or_tag_is_unverified(
    payload: Payload, key: str, seed: int, target: str
) -> None:
    keys = derive(key)
    marked = _embed(_tamper(payload, keys, target=target), keys, seed)

    result = _extract(marked, keys)

    assert result.status is ExtractStatus.UNVERIFIED
    assert result.status is not ExtractStatus.VERIFIED
    _check_measures(result)


# **Validates: Requirements 8.3, 8.4**
# Example count comes from the Hypothesis profile (ci = 100, dev = fewer); see tests/_hypothesis.py.
@settings(max_examples=examples(0.3), deadline=None)
@given(payload=_PAYLOADS, key=_KEYS, wrong_key=_KEYS, seed=st.integers(0, 2**16))
def test_wrong_key_is_not_found(payload: Payload, key: str, wrong_key: str, seed: int) -> None:
    assume(key != wrong_key)
    keys = derive(key)
    marked = _embed(encode(payload, keys, PROFILE.ecc_rate), keys, seed)

    result = _extract(marked, derive(wrong_key))

    assert result.status is ExtractStatus.NOT_FOUND
    assert result.payload is None
    assert result.payload_type is None
    _check_measures(result)
