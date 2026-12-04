"""Capacity_Estimator (Requirements 16.3 and 16.4).

Capacity is ``floor(duration * net_bit_rate) - overhead``. When the sample rate is known, it is
also limited by the physical slot count of the ``ss-v1`` layout (:mod:`.ss_v1_layout`), and the
Embedder and the estimator share that one definition. The bits that a Payload needs are
the Reed-Solomon coded length of header, body, and Integrity_Tag, using the ``ss-v1`` layout
from the design document ("Binary payload layout").

The layout constants below are the single source of truth for sizes. The Watermark_Codec
should import them, and a codec test should assert that its encoded length equals
:func:`required_bits` so that the two cannot drift apart.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction

from .errors import InsufficientCapacity, InvalidPayload
from .profiles import RobustnessProfile
from .ss_v1_layout import min_frames_for_bits, physical_capacity_bits
from .types import ImageMode, PayloadType

#: Header fields in order, as ``(name, size in bits)``. The sizes match the design table.
HEADER_FIELDS: tuple[tuple[str, int], ...] = (
    ("magic", 16),
    ("algorithm_version", 8),
    ("payload_type", 4),
    ("payload_length", 24),
    ("image_width", 12),
    ("image_height", 12),
    ("image_mode", 4),
    ("header_checksum", 16),
)
HEADER_BITS: int = sum(size for _, size in HEADER_FIELDS)

#: Truncated HMAC-SHA256 Integrity_Tag.
TAG_BITS = 64

#: Reed-Solomon symbol size. Both ECC rates apply to whole symbols (bytes).
SYMBOL_BITS = 8

#: The header uses a stronger code than the body (design document).
HEADER_ECC_RATE = 0.33

#: Bits of the Reference_ID carried as the body in Reference_Mode.
REFERENCE_BODY_BITS = 64

#: Bits that the channel needs on top of the coded stream and that carry no Payload data. The
#: synchronisation pattern is not part of the layout table, so it is zero until the embedder
#: defines it. Set it there and the capacity formula picks it up.
CAPACITY_OVERHEAD_BITS = 0

_FRAME_EPSILON = 1e-6

_PALETTE_ENTRY_BITS = 24
_MAX_PALETTE_COLOURS = 256
_BITS_PER_PIXEL = {ImageMode.BINARY: 1, ImageMode.PALETTE: 8, ImageMode.GRAY8: 8}
_MAX_DIMENSION = 4095  # 12-bit header fields
_MAX_PAYLOAD_BYTES = 2**24 - 1  # 24-bit length field


@dataclass(frozen=True)
class PayloadDescription:
    """What a Payload looks like, without its data.

    For images, ``width``, ``height``, and ``image_mode`` are required. The body size is the
    uncompressed size unless ``compressed_bytes`` gives the size after the Payload_Compressor.
    For text, ``byte_length`` is the UTF-8 length. A Reference_ID needs no extra fields.
    """

    payload_type: PayloadType
    width: int = 0
    height: int = 0
    image_mode: ImageMode | None = None
    byte_length: int = 0
    compressed_bytes: int | None = None
    palette_colours: int = _MAX_PALETTE_COLOURS


@dataclass(frozen=True)
class CapacityResult:
    """Outcome of a capacity check."""

    duration_s: float
    capacity_bits: int
    required_bits: int
    min_duration_s: float
    fits: bool


def coded_symbols(data_symbols: int, ecc_rate: float) -> int:
    """Reed-Solomon coded length in symbols (bytes) of ``data_symbols`` data symbols.

    The Watermark_Codec uses this same function, so the encoded length equals
    :func:`required_bits` by construction.
    """
    rate = Fraction(ecc_rate).limit_denominator(10_000)
    return math.ceil(Fraction(data_symbols) / rate)


def _coded_bits(data_bits: int, ecc_rate: float) -> int:
    """Reed-Solomon coded length of ``data_bits``, rounded up to whole symbols."""
    return coded_symbols(-(-data_bits // SYMBOL_BITS), ecc_rate) * SYMBOL_BITS


def body_bits(payload: PayloadDescription) -> int:
    """Return the uncoded body size in bits, or raise ``InvalidPayload`` for a bad description."""
    kind = payload.payload_type
    if kind is PayloadType.REFERENCE:
        return REFERENCE_BODY_BITS
    if kind is PayloadType.TEXT:
        if not 0 < payload.byte_length <= _MAX_PAYLOAD_BYTES:
            raise InvalidPayload("The text length is not valid.")
        return payload.byte_length * 8
    if kind is PayloadType.IMAGE:
        return _image_body_bits(payload)
    raise InvalidPayload("The payload type is not known.")


def _image_body_bits(payload: PayloadDescription) -> int:
    if payload.image_mode not in _BITS_PER_PIXEL:
        raise InvalidPayload("The image mode is not known.")
    if not 0 < payload.width <= _MAX_DIMENSION or not 0 < payload.height <= _MAX_DIMENSION:
        raise InvalidPayload("The image dimensions are not valid.")
    if payload.compressed_bytes is not None:
        if not 0 < payload.compressed_bytes <= _MAX_PAYLOAD_BYTES:
            raise InvalidPayload("The compressed image size is not valid.")
        return payload.compressed_bytes * 8
    bits = payload.width * payload.height * _BITS_PER_PIXEL[payload.image_mode]
    bits = -(-bits // 8) * 8
    if payload.image_mode is ImageMode.PALETTE:
        if not 0 < payload.palette_colours <= _MAX_PALETTE_COLOURS:
            raise InvalidPayload("The palette size is not valid.")
        bits += payload.palette_colours * _PALETTE_ENTRY_BITS
    return bits


def _frames(duration_s: float, sample_rate: int) -> int:
    """Whole samples in ``duration_s`` seconds. The epsilon absorbs ``frames / rate * rate``."""
    return math.floor(duration_s * sample_rate + _FRAME_EPSILON)


def capacity_bits(
    duration_s: float, profile: RobustnessProfile, sample_rate: int | None = None
) -> int:
    """Return the bits that ``duration_s`` seconds of audio can carry, never below zero.

    The rate-based figure is ``floor(duration * net_bit_rate) - overhead``. When ``sample_rate``
    is given, the ``ss-v1`` slot count of the signal is a second limit, and the smaller of the
    two is returned. The Embedder passes the sample rate, so what it accepts and what it reports
    equal what the estimator computes. Without a sample rate only the rate-based figure applies.
    """
    if not math.isfinite(duration_s) or duration_s < 0:
        raise ValueError("duration_s must be a non-negative finite number")
    rate_based = max(0, math.floor(duration_s * profile.net_bit_rate) - CAPACITY_OVERHEAD_BITS)
    if sample_rate is None:
        return rate_based
    physical = physical_capacity_bits(
        sample_rate, _frames(duration_s, sample_rate), profile.spreading_factor
    )
    return min(rate_based, physical)


def min_duration_for_bits(
    needed: int, profile: RobustnessProfile, sample_rate: int | None = None
) -> float:
    """Return the shortest duration in seconds whose capacity holds ``needed`` bits.

    This is the capacity for one copy of the encoded Payload (Requirements 6.9 and 16.4). It does
    not include extra copies: Requirement 8.9 repeats copies only where the audio is longer
    than one copy, so a single copy is the valid minimum. Extra copies raise the recovery rate
    after attacks, and the Robustness_Suite reports that rate.
    """
    duration = (needed + CAPACITY_OVERHEAD_BITS) / profile.net_bit_rate
    if sample_rate is not None:
        frames = min_frames_for_bits(sample_rate, needed, profile.spreading_factor)
        duration = max(duration, frames / sample_rate)
    # Floating-point division can land just under the exact value, so step up until it fits.
    while capacity_bits(duration, profile, sample_rate) < needed:
        duration = math.nextafter(duration, math.inf)
    return duration


def required_bits(payload: PayloadDescription, profile: RobustnessProfile) -> int:
    """Return the coded bits for header, body, Integrity_Tag, and ECC expansion."""
    header = _coded_bits(HEADER_BITS, HEADER_ECC_RATE)
    body_and_tag = _coded_bits(body_bits(payload) + TAG_BITS, profile.ecc_rate)
    return header + body_and_tag


def min_duration_s(
    payload: PayloadDescription, profile: RobustnessProfile, sample_rate: int | None = None
) -> float:
    """Return the shortest duration in seconds whose capacity holds the Payload."""
    return min_duration_for_bits(required_bits(payload, profile), profile, sample_rate)


def check(
    duration_s: float,
    payload: PayloadDescription,
    profile: RobustnessProfile,
    sample_rate: int | None = None,
) -> CapacityResult:
    """Compare the capacity of ``duration_s`` seconds of audio with the Payload's needs."""
    capacity = capacity_bits(duration_s, profile, sample_rate)
    needed = required_bits(payload, profile)
    return CapacityResult(
        duration_s=duration_s,
        capacity_bits=capacity,
        required_bits=needed,
        min_duration_s=min_duration_for_bits(needed, profile, sample_rate),
        fits=needed <= capacity,
    )


def ensure_fits(
    duration_s: float,
    payload: PayloadDescription,
    profile: RobustnessProfile,
    sample_rate: int | None = None,
) -> CapacityResult:
    """Return the check result, or raise ``InsufficientCapacity`` when the Payload does not fit."""
    result = check(duration_s, payload, profile, sample_rate)
    if not result.fits:
        raise InsufficientCapacity(
            result.capacity_bits, result.required_bits, result.min_duration_s
        )
    return result
