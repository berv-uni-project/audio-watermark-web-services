"""Unit tests for core primitives: HKDF vectors, header parsing, and capacity examples.

Validates: Requirements 6.3, 6.10, 16.3, 16.19.
"""

from __future__ import annotations

import numpy as np
import pytest
from watermark_core import capacity
from watermark_core.capacity import PayloadDescription
from watermark_core.codec import (
    _HEADER_CODED_BYTES,
    _HEADER_PLAN,
    ALGORITHM_VERSION,
    MAGIC,
    Payload,
    _bytes_to_bits,
    _crc16,
    _pack_header,
    _rs_encode,
    decode,
    encode,
)
from watermark_core.compressor import PayloadCompressor
from watermark_core.errors import (
    BodyDecodeFailed,
    HeaderDecodeFailed,
    InsufficientCapacity,
)
from watermark_core.key_derivation import derive, hkdf_expand, hkdf_extract
from watermark_core.profiles import get_profile
from watermark_core.types import Image, ImageMode, PayloadType

# --- HKDF: RFC 5869 appendix A, test cases 1 to 3 (SHA-256) -------------------------------

_HKDF_VECTORS = [
    pytest.param(
        bytes.fromhex("0b" * 22),
        bytes(range(0x00, 0x0D)),
        bytes(range(0xF0, 0xFA)),
        42,
        "077709362c2e32df0ddc3f0dc47bba6390b6c73bb50f9c3122ec844ad7c2b3e5",
        "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865",
        id="rfc5869-case1-basic",
    ),
    pytest.param(
        bytes(range(0x00, 0x50)),
        bytes(range(0x60, 0xB0)),
        bytes(range(0xB0, 0x100)),
        82,
        "06a6b88c5853361a06104c9ceb35b45cef760014904671014a193f40c15fc244",
        "b11e398dc80327a1c8e7f78c596a49344f012eda2d4efad8a050cc4c19afa97c"
        "59045a99cac7827271cb41c65e590e09da3275600c2f09b8367793a9aca3db71"
        "cc30c58179ec3e87c14c01d5c1f3434f1d87",
        id="rfc5869-case2-long-inputs",
    ),
    pytest.param(
        bytes.fromhex("0b" * 22),
        b"",
        b"",
        42,
        "19ef24a32c717b167f33a91d6f648bdf96596776afdb6377ac434c1c293ccb04",
        "8da4e775a563c18f715f802a063c5a31b8a11f5c5ee1879ec3454e5f3c738d2d9d201395faa4b61a96c8",
        id="rfc5869-case3-empty-salt-and-info",
    ),
]


@pytest.mark.parametrize(("ikm", "salt", "info", "length", "prk", "okm"), _HKDF_VECTORS)
def test_hkdf_matches_rfc5869_vectors(
    ikm: bytes, salt: bytes, info: bytes, length: int, prk: str, okm: str
) -> None:
    extracted = hkdf_extract(salt, ikm)
    assert extracted.hex() == prk
    assert hkdf_expand(extracted, info, length).hex() == okm


@pytest.mark.parametrize("length", [0, -1, 255 * 32 + 1])
def test_hkdf_expand_rejects_invalid_length(length: int) -> None:
    with pytest.raises(ValueError, match="length"):
        hkdf_expand(bytes(32), b"", length)


def test_derived_keys_are_256_bit_and_independent() -> None:
    keys = derive("correct horse")
    parts = {keys.seed, keys.mac_key, keys.sync_key}
    assert len(parts) == 3
    assert all(len(part) == 32 for part in parts)


def test_derive_rejects_empty_key() -> None:
    with pytest.raises(ValueError, match="empty"):
        derive("")


# --- Header parser and CRC-16 -------------------------------------------------------------

_KEYS = derive("unit-test-key")
_ECC = 0.5


def _header_bits(**overrides: int) -> np.ndarray:
    """RS-coded header bits for a text payload, with optional field overrides and a valid CRC."""
    values = {
        "magic": MAGIC,
        "algorithm_version": ALGORITHM_VERSION,
        "payload_type": 2,
        "payload_length": 5,
        "image_width": 0,
        "image_height": 0,
        "image_mode": 0,
        "header_checksum": 0,
    }
    values.update(overrides)
    packed = _pack_header(values)
    if "header_checksum" not in overrides:
        packed = packed[:-2] + _crc16(packed[:-2]).to_bytes(2, "big")
    return _bytes_to_bits(_rs_encode(packed, _HEADER_PLAN))


def _full_stream(text: str = "hello") -> np.ndarray:
    return encode(Payload.text(text), _KEYS, _ECC)


def _flip_bytes(bits: np.ndarray, byte_indexes: range | list[int]) -> np.ndarray:
    out = bits.copy()
    for index in byte_indexes:
        out[index * 8 : index * 8 + 8] ^= 1
    return out


def test_crc16_is_ccitt_false_check_value() -> None:
    assert _crc16(b"123456789") == 0x29B1


def test_crc16_of_empty_input_is_initial_value() -> None:
    assert _crc16(b"") == 0xFFFF


def test_valid_stream_round_trips_and_verifies() -> None:
    result = decode(_full_stream(), _KEYS, _ECC)
    assert result.data == "hello"
    assert result.verified is True
    assert result.corrected_symbols == 0


def test_bad_magic_is_rejected() -> None:
    with pytest.raises(HeaderDecodeFailed, match="magic"):
        decode(_header_bits(magic=0x1234), _KEYS, _ECC)


def test_bad_version_is_rejected() -> None:
    with pytest.raises(HeaderDecodeFailed, match="version"):
        decode(_header_bits(algorithm_version=ALGORITHM_VERSION + 1), _KEYS, _ECC)


def test_bad_crc_is_rejected() -> None:
    with pytest.raises(HeaderDecodeFailed, match="checksum"):
        decode(_header_bits(header_checksum=0xBEEF), _KEYS, _ECC)


def test_unknown_payload_type_is_rejected() -> None:
    with pytest.raises(HeaderDecodeFailed, match="type or length"):
        decode(_header_bits(payload_type=9), _KEYS, _ECC)


def test_zero_payload_length_is_rejected() -> None:
    with pytest.raises(HeaderDecodeFailed, match="type or length"):
        decode(_header_bits(payload_length=0), _KEYS, _ECC)


@pytest.mark.parametrize("bit_count", [0, 8, _HEADER_CODED_BYTES * 8 - 8])
def test_stream_shorter_than_header_is_rejected(bit_count: int) -> None:
    with pytest.raises(HeaderDecodeFailed, match="too short"):
        decode(_full_stream()[:bit_count], _KEYS, _ECC)


def test_truncated_body_is_rejected_as_body_failure() -> None:
    bits = _full_stream()
    with pytest.raises(BodyDecodeFailed, match="too short"):
        decode(bits[: _HEADER_CODED_BYTES * 8 + 8], _KEYS, _ECC)


def test_non_bit_values_are_rejected() -> None:
    with pytest.raises(HeaderDecodeFailed, match="bits"):
        decode(np.array([0, 1, 2]), _KEYS, _ECC)


def test_corrupted_but_correctable_header_decodes() -> None:
    # The header code has 25 parity symbols over 37 bytes, so it repairs up to 12 bad bytes.
    bits = _flip_bytes(_full_stream(), range(12))
    result = decode(bits, _KEYS, _ECC)
    assert result.data == "hello"
    assert result.verified is True
    assert result.corrected_symbols == 12


def test_uncorrectable_header_is_rejected() -> None:
    bits = _flip_bytes(_full_stream(), range(_HEADER_CODED_BYTES))
    with pytest.raises(HeaderDecodeFailed):
        decode(bits, _KEYS, _ECC)


def test_wrong_key_decodes_but_is_not_verified() -> None:
    result = decode(_full_stream(), derive("another-key"), _ECC)
    assert result.data == "hello"
    assert result.verified is False


def test_trailing_channel_padding_is_ignored() -> None:
    bits = np.concatenate([_full_stream(), np.ones(37, dtype=np.uint8)])
    assert decode(bits, _KEYS, _ECC).data == "hello"


# --- Capacity ------------------------------------------------------------------------------


def _standard() -> capacity.RobustnessProfile:
    return get_profile("standard")


def test_4096_bits_at_100_bps_takes_40_96_seconds() -> None:
    profile = _standard()
    assert profile.net_bit_rate == 100.0
    assert capacity.capacity_bits(40.96, profile) == 4096
    assert capacity.capacity_bits(40.95, profile) == 4095


def test_min_duration_is_exact_time_for_required_bits() -> None:
    profile = _standard()
    payload = PayloadDescription(PayloadType.REFERENCE)
    needed = capacity.required_bits(payload, profile)
    assert capacity.min_duration_s(payload, profile) == pytest.approx(needed / 100.0)


def test_capacity_is_zero_for_zero_duration() -> None:
    assert capacity.capacity_bits(0.0, _standard()) == 0


@pytest.mark.parametrize("duration", [-1.0, float("nan"), float("inf")])
def test_capacity_rejects_invalid_duration(duration: float) -> None:
    with pytest.raises(ValueError, match="duration_s"):
        capacity.capacity_bits(duration, _standard())


@pytest.mark.parametrize("profile_name", ["light", "standard", "robust"])
@pytest.mark.parametrize("text_bytes", [1, 17, 200, 1000])
def test_min_duration_required_bits_and_check_are_consistent(
    profile_name: str, text_bytes: int
) -> None:
    profile = get_profile(profile_name)
    payload = PayloadDescription(PayloadType.TEXT, byte_length=text_bytes)
    needed = capacity.required_bits(payload, profile)
    minimum = capacity.min_duration_s(payload, profile)

    assert capacity.capacity_bits(minimum, profile) >= needed
    just_below = capacity.check(np.nextafter(minimum, 0.0) - 0.02, payload, profile)
    assert just_below.fits is False

    at_minimum = capacity.check(minimum, payload, profile)
    assert at_minimum.fits is True
    assert at_minimum.required_bits == needed
    assert at_minimum.min_duration_s == minimum
    assert capacity.ensure_fits(minimum, payload, profile) == at_minimum


def test_ensure_fits_raises_with_numbers_when_too_short() -> None:
    profile = _standard()
    payload = PayloadDescription(PayloadType.TEXT, byte_length=100)
    with pytest.raises(InsufficientCapacity) as caught:
        capacity.ensure_fits(1.0, payload, profile)
    error = caught.value
    assert error.capacity_bits == 100
    assert error.required_bits == capacity.required_bits(payload, profile)
    assert error.min_duration_s == capacity.min_duration_s(payload, profile)


def test_required_bits_is_header_plus_coded_body() -> None:
    profile = _standard()
    payload = PayloadDescription(PayloadType.REFERENCE)
    header = _HEADER_CODED_BYTES * 8
    body_symbols = (capacity.REFERENCE_BODY_BITS + capacity.TAG_BITS) // 8
    body = capacity.coded_symbols(body_symbols, profile.ecc_rate) * 8
    assert capacity.required_bits(payload, profile) == header + body


@pytest.mark.parametrize("profile_name", ["light", "standard", "robust"])
@pytest.mark.parametrize("text", ["a", "hello world", "x" * 300, "caf\u00e9 \u2603"])
def test_encoded_text_length_equals_required_bits(profile_name: str, text: str) -> None:
    profile = get_profile(profile_name)
    bits = encode(Payload.text(text), _KEYS, profile.ecc_rate)
    description = PayloadDescription(PayloadType.TEXT, byte_length=len(text.encode("utf-8")))
    assert len(bits) == capacity.required_bits(description, profile)


@pytest.mark.parametrize("profile_name", ["light", "standard", "robust"])
def test_encoded_reference_length_equals_required_bits(profile_name: str) -> None:
    profile = get_profile(profile_name)
    bits = encode(Payload.reference(123456789), _KEYS, profile.ecc_rate)
    description = PayloadDescription(PayloadType.REFERENCE)
    assert len(bits) == capacity.required_bits(description, profile)


@pytest.mark.parametrize("profile_name", ["light", "standard", "robust"])
def test_encoded_image_length_equals_required_bits(profile_name: str) -> None:
    profile = get_profile(profile_name)
    pixels = bytes((x * 7 + y * 3) % 256 for y in range(16) for x in range(16))
    image = Image(16, 16, ImageMode.GRAY8, pixels)
    compressed = len(PayloadCompressor.compress(image, image.mode))
    bits = encode(Payload.image(image), _KEYS, profile.ecc_rate)
    description = PayloadDescription(
        PayloadType.IMAGE,
        width=16,
        height=16,
        image_mode=ImageMode.GRAY8,
        compressed_bytes=compressed,
    )
    assert len(bits) == capacity.required_bits(description, profile)
