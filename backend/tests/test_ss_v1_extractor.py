"""Unit tests for the ss-v1 Extractor (Requirements 6.11, 6.12, 8.1 to 8.4, 8.8, 8.9)."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from watermark_core import (
    AudioBuffer,
    ExtractStatus,
    Payload,
    PayloadType,
    ReferenceId,
    RobustnessProfile,
    SourceParams,
    SpreadSpectrumEmbedder,
    SpreadSpectrumExtractor,
    derive,
    encode,
)

RATE = 8000
KEYS = derive("correct horse battery staple")
SOURCE = SourceParams(bit_depth=16, subtype="PCM_16")
# A non-default profile is not SNR-clamped. Short spreading keeps the tests fast.
PROFILE = RobustnessProfile(
    name="extractor-test",
    net_bit_rate=300.0,
    strength=0.3,
    spreading_factor=16,
    ecc_rate=0.5,
)


def _audio(seconds: float, channels: int = 1, seed: int = 1) -> AudioBuffer:
    rng = np.random.default_rng(seed)
    base = rng.normal(0.0, 0.1, int(seconds * RATE))
    return AudioBuffer(np.tile(base, (channels, 1)), RATE, SOURCE)


def _embed(
    audio: AudioBuffer, payload: Payload, profile: RobustnessProfile = PROFILE, keys=KEYS
) -> AudioBuffer:
    bits = encode(payload, keys, profile.ecc_rate)
    return SpreadSpectrumEmbedder().embed(audio, bits, keys, profile)


def _crop(audio: AudioBuffer, start: int) -> AudioBuffer:
    return AudioBuffer(audio.samples[:, start:], audio.sample_rate, audio.source)


def _extract(audio: AudioBuffer, keys=KEYS, original: AudioBuffer | None = None):
    return SpreadSpectrumExtractor().extract(audio, keys, original, PROFILE)


def test_text_round_trip_is_verified_with_ber_and_corrected_symbols() -> None:
    marked = _embed(_audio(8.0), Payload.text("Grüße, 世界"))
    result = _extract(marked)
    assert result.status is ExtractStatus.VERIFIED
    assert result.payload_type is PayloadType.TEXT
    assert result.payload == "Grüße, 世界"
    assert result.ber_estimate is not None
    assert 0.0 <= result.ber_estimate < 0.05
    assert result.corrected_symbols is not None
    assert result.corrected_symbols >= 0


def test_reference_round_trip_with_stereo_audio() -> None:
    marked = _embed(_audio(8.0, channels=2), Payload.reference(2**63 + 5))
    result = _extract(marked)
    assert result.status is ExtractStatus.VERIFIED
    assert result.payload == ReferenceId(2**63 + 5)


def test_wrong_key_reports_not_found_without_a_payload() -> None:
    marked = _embed(_audio(8.0), Payload.text("secret"))
    result = _extract(marked, keys=derive("another key entirely"))
    assert result.status is ExtractStatus.NOT_FOUND
    assert result.payload is None
    assert result.payload_type is None
    assert result.ber_estimate is not None
    assert 0.0 <= result.ber_estimate <= 1.0
    assert result.corrected_symbols == 0


def test_unmarked_audio_reports_not_found() -> None:
    result = _extract(_audio(8.0))
    assert result.status is ExtractStatus.NOT_FOUND
    assert result.payload is None


def test_integrity_tag_mismatch_reports_unverified() -> None:
    forged = replace(KEYS, mac_key=derive("a different mac key").mac_key)
    marked = _embed(_audio(8.0), Payload.text("tampered"), keys=forged)
    result = _extract(marked)
    assert result.status is ExtractStatus.UNVERIFIED
    assert result.payload == "tampered"
    assert result.ber_estimate is not None
    assert 0.0 <= result.ber_estimate <= 1.0


def test_synchronisation_search_survives_cropping() -> None:
    marked = _embed(_audio(9.0), Payload.text("cropped"))
    result = _extract(_crop(marked, 1237))
    assert result.status is ExtractStatus.VERIFIED
    assert result.payload == "cropped"


def test_original_audio_recovers_a_watermark_that_blind_extraction_misses() -> None:
    weak = replace(PROFILE, strength=0.05)
    original = _audio(8.0)
    marked = _embed(original, Payload.text("faint"), weak)
    blind = SpreadSpectrumExtractor().extract(marked, KEYS, None, weak)
    assisted = SpreadSpectrumExtractor().extract(marked, KEYS, original, weak)
    assert blind.status is ExtractStatus.NOT_FOUND
    assert assisted.status is ExtractStatus.VERIFIED
    assert assisted.payload == "faint"


def test_original_audio_handles_cropping_and_gain() -> None:
    original = _audio(8.0)
    marked = _embed(original, Payload.text("aligned"))
    attacked = _crop(marked, 777)
    attacked = AudioBuffer(attacked.samples * 0.5, RATE, SOURCE)
    result = _extract(attacked, original=original)
    assert result.status is ExtractStatus.VERIFIED
    assert result.payload == "aligned"


def test_audio_shorter_than_one_frame_reports_not_found() -> None:
    result = _extract(_audio(0.01))
    assert result.status is ExtractStatus.NOT_FOUND
    assert result.ber_estimate is not None
    assert 0.0 <= result.ber_estimate <= 1.0


def test_extraction_is_deterministic() -> None:
    marked = _embed(_audio(8.0), Payload.text("same"))
    assert _extract(marked) == _extract(marked)


def test_invalid_sync_span_is_rejected() -> None:
    with pytest.raises(ValueError, match="sync_span_s"):
        SpreadSpectrumExtractor(sync_span_s=0.0)
