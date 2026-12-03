"""Unit tests for the AlgorithmRegistry and dwt-legacy-v1 (Requirements 6.16 to 6.20)."""

from __future__ import annotations

import numpy as np
import pytest
from watermark_core import (
    AlgorithmNotAvailable,
    AudioBuffer,
    ExtractStatus,
    InsufficientCapacity,
    InvalidPayload,
    LegacyDwtEmbedder,
    LegacyDwtExtractor,
    Payload,
    RobustnessProfile,
    SourceParams,
    SpreadSpectrumEmbedder,
    SpreadSpectrumExtractor,
    UnknownAlgorithm,
    default_algorithm_registry,
    derive,
    encode,
    get_profile,
    legacy_image_size,
)
from watermark_core.codec import ALGORITHM_VERSION

RATE = 8000
KEYS = derive("registry test key")
PROFILE = get_profile("standard")
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")


def _audio(seconds: float, channels: int = 1) -> AudioBuffer:
    rng = np.random.default_rng(7)
    base = rng.normal(0.0, 0.1, int(seconds * RATE))
    return AudioBuffer(np.tile(base, (channels, 1)), RATE, SOURCE)


def test_default_algorithm_is_ss_v1() -> None:
    registry = default_algorithm_registry()
    assert registry.default_id == "ss-v1"
    assert isinstance(registry.get_embedder(), SpreadSpectrumEmbedder)
    assert isinstance(registry.get_embedder(None), SpreadSpectrumEmbedder)
    assert isinstance(registry.get_extractor(), SpreadSpectrumExtractor)


def test_extractor_is_chosen_by_header_version() -> None:
    registry = default_algorithm_registry()
    assert isinstance(registry.get_extractor(ALGORITHM_VERSION), SpreadSpectrumExtractor)


def test_legacy_is_selectable_but_not_default() -> None:
    registry = default_algorithm_registry()
    assert "dwt-legacy-v1" in registry.ids
    assert registry.default_id != "dwt-legacy-v1"
    assert isinstance(registry.get_embedder("dwt-legacy-v1"), LegacyDwtEmbedder)
    assert isinstance(registry.get_extractor("dwt-legacy-v1"), LegacyDwtExtractor)


def test_qim_is_reserved_and_not_implemented() -> None:
    registry = default_algorithm_registry()
    assert "qim-v1" in registry.reserved_ids
    assert "qim-v1" not in registry.ids
    with pytest.raises(AlgorithmNotAvailable):
        registry.get_embedder("qim-v1")
    with pytest.raises(AlgorithmNotAvailable):
        registry.get_extractor("qim-v1")


def test_unknown_algorithm_and_version_raise_typed_errors() -> None:
    registry = default_algorithm_registry()
    with pytest.raises(UnknownAlgorithm):
        registry.get_embedder("nope")
    with pytest.raises(UnknownAlgorithm):
        registry.get_extractor(250)


def test_duplicate_registration_is_rejected() -> None:
    registry = default_algorithm_registry()
    with pytest.raises(ValueError, match="already registered"):
        registry.register("ss-v1", SpreadSpectrumEmbedder, SpreadSpectrumExtractor)


def test_default_registry_ss_v1_round_trip() -> None:
    registry = default_algorithm_registry()
    profile = RobustnessProfile(
        name="registry-test", net_bit_rate=300.0, strength=0.3, spreading_factor=16, ecc_rate=0.5
    )
    bits = encode(Payload.reference(42), KEYS, profile.ecc_rate)
    marked = registry.get_embedder().embed(_audio(8.0), bits, KEYS, profile)
    result = registry.get_extractor(ALGORITHM_VERSION).extract(marked, KEYS, None, profile)
    assert result.status is ExtractStatus.VERIFIED
    assert result.payload is not None


def test_legacy_round_trip_with_original_audio() -> None:
    registry = default_algorithm_registry()
    payload = Payload.text("legacy ok")
    bits = encode(payload, KEYS, PROFILE.ecc_rate)
    audio = _audio(30.0, channels=2)
    marked = registry.get_embedder("dwt-legacy-v1").embed(audio, bits, KEYS, PROFILE)

    assert marked.samples.shape == audio.samples.shape
    assert np.array_equal(marked.samples[1], audio.samples[1])  # only channel 0 changes
    assert not np.array_equal(marked.samples[0], audio.samples[0])

    extractor = registry.get_extractor("dwt-legacy-v1", image_size=legacy_image_size(bits.size))
    result = extractor.extract(marked, KEYS, audio, PROFILE)
    assert result.status is ExtractStatus.VERIFIED
    assert result.payload == "legacy ok"
    assert result.ber_estimate == 0.0


def test_legacy_handles_length_not_multiple_of_four() -> None:
    bits = encode(Payload.reference(9), KEYS, PROFILE.ecc_rate)
    rng = np.random.default_rng(3)
    audio = AudioBuffer(rng.normal(0.0, 0.1, (1, 40001)), RATE, SOURCE)
    marked = LegacyDwtEmbedder().embed(audio, bits, KEYS, PROFILE)
    assert marked.frames == audio.frames
    extractor = LegacyDwtExtractor(image_size=legacy_image_size(bits.size))
    assert extractor.extract(marked, KEYS, audio, PROFILE).status is ExtractStatus.VERIFIED


def test_legacy_wrong_key_is_not_found() -> None:
    bits = encode(Payload.reference(9), KEYS, PROFILE.ecc_rate)
    audio = _audio(30.0)
    marked = LegacyDwtEmbedder().embed(audio, bits, KEYS, PROFILE)
    extractor = LegacyDwtExtractor(image_size=legacy_image_size(bits.size))
    result = extractor.extract(marked, derive("another key"), audio, PROFILE)
    assert result.status is ExtractStatus.NOT_FOUND


def test_legacy_extract_requires_original_and_image_size() -> None:
    audio = _audio(5.0)
    with pytest.raises(InvalidPayload):
        LegacyDwtExtractor(image_size=10).extract(audio, KEYS, None, PROFILE)
    with pytest.raises(InvalidPayload):
        LegacyDwtExtractor().extract(audio, KEYS, audio, PROFILE)


def test_legacy_embed_reports_insufficient_capacity() -> None:
    bits = encode(Payload.text("x" * 100), KEYS, PROFILE.ecc_rate)
    with pytest.raises(InsufficientCapacity) as info:
        LegacyDwtEmbedder().embed(_audio(1.0), bits, KEYS, PROFILE)
    assert info.value.required_bits == bits.size
    assert info.value.min_duration_s > 1.0


def test_legacy_embed_rejects_malformed_bits() -> None:
    with pytest.raises(InvalidPayload):
        LegacyDwtEmbedder().embed(_audio(1.0), np.array([0, 2]), KEYS, PROFILE)
