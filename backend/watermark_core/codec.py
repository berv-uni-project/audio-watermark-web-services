"""Watermark_Codec: Payload <-> bit stream in the ``ss-v1`` layout (Requirements 6.1, 6.10,
6.14, 7.1, 7.6).

Layout (design document, "Binary payload layout")::

    header (96 bits, RS coded at HEADER_ECC_RATE) | body + Integrity_Tag (RS coded at ecc_rate)

* Header: magic 16, version 8, type 4, body length in bytes 24, width 12, height 12, mode 4,
  CRC-16/CCITT-FALSE over the first 80 bits. Written most significant bit first.
* Body: compressed image, UTF-8 text, or the 64-bit Reference_ID (big-endian).
* Integrity_Tag: the first 64 bits of HMAC-SHA256(mac_key, header || body).

The header is one Reed-Solomon block. Body and tag are split into as few blocks as the
255-symbol limit allows. The total coded length comes from ``capacity.coded_symbols``, so
``len(encode(...))`` equals ``capacity.required_bits`` for the same Payload and ``ecc_rate``.
The decoder must be given the same ``ecc_rate`` as the encoder (it is a profile setting, not
stored in the stream). Bits after the coded stream (channel padding) are ignored.

Failure modes:

* ``HeaderDecodeFailed`` (a ``DecodeFailed``): header uncorrectable, bad magic, version, type,
  or CRC. Nothing was found.
* ``BodyDecodeFailed`` (a ``DecodeFailed``): too few bits, body uncorrectable, or the body does
  not parse as the declared type.
* Tag mismatch: not an error. ``decode`` returns the Payload with ``verified=False``.
"""

from __future__ import annotations

import binascii
import functools
import hmac
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from reedsolo import ReedSolomonError, RSCodec

from .capacity import HEADER_BITS, HEADER_ECC_RATE, HEADER_FIELDS, TAG_BITS
from .capacity import coded_symbols as _coded_symbols
from .compressor import PayloadCompressor
from .errors import BodyDecodeFailed, HeaderDecodeFailed, InvalidPayload
from .key_derivation import DerivedKeys
from .types import Image, ImageMode, PayloadType, ReferenceId

MAGIC = 0x5753  # "WS"
ALGORITHM_VERSION = 1
DEFAULT_ECC_RATE = 0.5  # the "standard" profile

_HEADER_BYTES = HEADER_BITS // 8
_TAG_BYTES = TAG_BITS // 8
_RS_MAX_BLOCK = 255
_SIZES = dict(HEADER_FIELDS)
_MAX_LENGTH = (1 << _SIZES["payload_length"]) - 1
_MAX_DIMENSION = (1 << _SIZES["image_width"]) - 1

_TYPE_CODES = {PayloadType.IMAGE: 1, PayloadType.TEXT: 2, PayloadType.REFERENCE: 3}
_CODE_TYPES = {code: kind for kind, code in _TYPE_CODES.items()}
_MODE_CODES = {ImageMode.BINARY: 1, ImageMode.PALETTE: 2, ImageMode.GRAY8: 3}
_CODE_MODES = {code: mode for mode, code in _MODE_CODES.items()}

_DATA_TYPES: dict[PayloadType, type] = {
    PayloadType.IMAGE: Image,
    PayloadType.TEXT: str,
    PayloadType.REFERENCE: ReferenceId,
}


@dataclass(frozen=True)
class Payload:
    """A watermark Payload.

    ``data`` is an ``Image``, a ``str``, or a ``ReferenceId`` matching ``payload_type``. The
    last two fields are set by :func:`decode` and ignored in comparisons: ``verified`` is False
    when the Integrity_Tag did not match, and ``corrected_symbols`` counts the Reed-Solomon
    symbols that were repaired.
    """

    payload_type: PayloadType
    data: Image | str | ReferenceId
    verified: bool = field(default=True, compare=False)
    corrected_symbols: int = field(default=0, compare=False)

    def __post_init__(self) -> None:
        expected = _DATA_TYPES.get(self.payload_type)
        if expected is None or not isinstance(self.data, expected):
            raise InvalidPayload("The payload data does not match the payload type.")

    @classmethod
    def image(cls, image: Image) -> Payload:
        """Build an image Payload."""
        return cls(PayloadType.IMAGE, image)

    @classmethod
    def text(cls, text: str) -> Payload:
        """Build a text Payload."""
        return cls(PayloadType.TEXT, text)

    @classmethod
    def reference(cls, reference_id: ReferenceId | int) -> Payload:
        """Build a Reference_Mode Payload."""
        if isinstance(reference_id, int):
            reference_id = ReferenceId(reference_id)
        return cls(PayloadType.REFERENCE, reference_id)


@functools.lru_cache(maxsize=64)
def _rs(parity: int) -> RSCodec:
    return RSCodec(parity)


def _crc16(data: bytes) -> int:
    return binascii.crc_hqx(data, 0xFFFF)


def _pack_header(values: dict[str, int]) -> bytes:
    word = 0
    for name, size in HEADER_FIELDS:
        word = (word << size) | values[name]
    return word.to_bytes(_HEADER_BYTES, "big")


def _unpack_header(raw: bytes) -> dict[str, int]:
    word = int.from_bytes(raw, "big")
    values: dict[str, int] = {}
    shift = HEADER_BITS
    for name, size in HEADER_FIELDS:
        shift -= size
        values[name] = (word >> shift) & ((1 << size) - 1)
    return values


def _split(total: int, parts: int) -> list[int]:
    base, extra = divmod(total, parts)
    return [base + (1 if i < extra else 0) for i in range(parts)]


def _block_plan(data_symbols: int, ecc_rate: float) -> list[tuple[int, int]]:
    """Return ``(data, parity)`` symbol counts per block for ``data_symbols`` of data."""
    total = _coded_symbols(data_symbols, ecc_rate)
    blocks = -(-total // _RS_MAX_BLOCK)
    plan = [
        (k, n - k) for k, n in zip(_split(data_symbols, blocks), _split(total, blocks), strict=True)
    ]
    if any(k < 1 or p < 0 for k, p in plan):
        raise InvalidPayload("The ECC rate cannot be applied to this payload size.")
    return plan


_HEADER_PLAN = _block_plan(_HEADER_BYTES, HEADER_ECC_RATE)
_HEADER_CODED_BYTES = sum(k + p for k, p in _HEADER_PLAN)


def _rs_encode(data: bytes, plan: list[tuple[int, int]]) -> bytes:
    out = bytearray()
    pos = 0
    for k, parity in plan:
        chunk = data[pos : pos + k]
        pos += k
        out += _rs(parity).encode(chunk) if parity else chunk
    return bytes(out)


def _rs_decode(coded: bytes, plan: list[tuple[int, int]]) -> tuple[bytes, int]:
    """Decode all blocks. Raises ``ReedSolomonError`` when a block is uncorrectable."""
    out = bytearray()
    corrected = 0
    pos = 0
    for k, parity in plan:
        block = coded[pos : pos + k + parity]
        pos += k + parity
        if parity == 0:
            out += block
            continue
        message, _, errata = _rs(parity).decode(block)
        out += message
        corrected += len(errata)
    return bytes(out), corrected


def _tag(keys: DerivedKeys, header: bytes, body: bytes) -> bytes:
    return hmac.new(keys.mac_key, header + body, "sha256").digest()[:_TAG_BYTES]


def _bytes_to_bits(data: bytes) -> np.ndarray:
    return np.unpackbits(np.frombuffer(data, dtype=np.uint8))


def _body_and_header_fields(payload: Payload) -> tuple[bytes, dict[str, int]]:
    """Return the body bytes and the type-specific header fields."""
    fields = {"image_width": 0, "image_height": 0, "image_mode": 0}
    data = payload.data
    if isinstance(data, Image):
        if data.width > _MAX_DIMENSION or data.height > _MAX_DIMENSION:
            raise InvalidPayload("The image is larger than 4095 pixels in one dimension.")
        body = PayloadCompressor.compress(data, data.mode)
        fields = {
            "image_width": data.width,
            "image_height": data.height,
            "image_mode": _MODE_CODES[data.mode],
        }
    elif isinstance(data, str):
        body = data.encode("utf-8")
    else:
        body = data.value.to_bytes(8, "big")
    if not 0 < len(body) <= _MAX_LENGTH:
        raise InvalidPayload("The payload is empty or too large.")
    return body, fields


def encode(payload: Payload, keys: DerivedKeys, ecc_rate: float = DEFAULT_ECC_RATE) -> np.ndarray:
    """Encode ``payload`` into a ``uint8`` array of 0/1 bits.

    ``ecc_rate`` is the body ECC rate (data share of the coded stream), normally the
    ``ecc_rate`` of the Robustness_Profile.
    """
    body, fields = _body_and_header_fields(payload)
    values = {
        "magic": MAGIC,
        "algorithm_version": ALGORITHM_VERSION,
        "payload_type": _TYPE_CODES[payload.payload_type],
        "payload_length": len(body),
        "header_checksum": 0,
        **fields,
    }
    header = _pack_header(values)
    crc = _crc16(header[:-2])
    header = header[:-2] + crc.to_bytes(2, "big")

    header_coded = _rs_encode(header, _HEADER_PLAN)
    body_data = body + _tag(keys, header, body)
    body_coded = _rs_encode(body_data, _block_plan(len(body_data), ecc_rate))
    return _bytes_to_bits(header_coded + body_coded)


def _to_bytes(bits: Sequence[int] | np.ndarray) -> bytes:
    array = np.asarray(bits)
    if array.ndim != 1 or (array.size and (array.min() < 0 or array.max() > 1)):
        raise HeaderDecodeFailed("The bit stream is not a one-dimensional sequence of bits.")
    return np.packbits(array.astype(np.uint8)).tobytes()


def _read_header(raw: bytes) -> tuple[bytes, dict[str, int], int]:
    if len(raw) < _HEADER_CODED_BYTES:
        raise HeaderDecodeFailed("The bit stream is too short to hold a header.")
    try:
        header, corrected = _rs_decode(raw[:_HEADER_CODED_BYTES], _HEADER_PLAN)
    except ReedSolomonError:
        raise HeaderDecodeFailed("The header could not be error-corrected.") from None
    if _crc16(header[:-2]) != int.from_bytes(header[-2:], "big"):
        raise HeaderDecodeFailed("The header checksum does not match.")
    values = _unpack_header(header)
    if values["magic"] != MAGIC or values["algorithm_version"] != ALGORITHM_VERSION:
        raise HeaderDecodeFailed("The header has an unknown magic number or version.")
    if values["payload_type"] not in _CODE_TYPES or values["payload_length"] == 0:
        raise HeaderDecodeFailed("The header holds an invalid payload type or length.")
    return header, values, corrected


#: Coded header length in bits. Callers that slice a bit stream use it to find the header.
HEADER_CODED_BITS = _HEADER_CODED_BYTES * 8


def stream_length_bits(bits: Sequence[int] | np.ndarray, ecc_rate: float = DEFAULT_ECC_RATE) -> int:
    """Return the total coded length in bits of the stream whose first bits are ``bits``.

    Only the header is read, so ``bits`` needs to hold at least ``HEADER_CODED_BITS`` bits.
    Raises ``HeaderDecodeFailed`` when the header cannot be recovered.
    """
    array = np.asarray(bits)
    _, values, _ = _read_header(_to_bytes(array[:HEADER_CODED_BITS]))
    plan = _block_plan(values["payload_length"] + _TAG_BYTES, ecc_rate)
    return HEADER_CODED_BITS + 8 * sum(k + p for k, p in plan)


def _build_payload(values: dict[str, int], body: bytes, verified: bool, corrected: int) -> Payload:
    kind = _CODE_TYPES[values["payload_type"]]
    data: Image | str | ReferenceId
    try:
        if kind is PayloadType.TEXT:
            data = body.decode("utf-8")
        elif kind is PayloadType.REFERENCE:
            if len(body) != 8:
                raise ValueError("reference body length")
            data = ReferenceId(int.from_bytes(body, "big"))
        else:
            data = PayloadCompressor.decompress(body)
            if (
                _MODE_CODES[data.mode] != values["image_mode"]
                or data.width != values["image_width"]
                or data.height != values["image_height"]
            ):
                raise ValueError("image fields")
    except (ValueError, KeyError, InvalidPayload):
        raise BodyDecodeFailed("The body does not match the declared payload type.") from None
    return Payload(kind, data, verified=verified, corrected_symbols=corrected)


def decode(
    bits: Sequence[int] | np.ndarray, keys: DerivedKeys, ecc_rate: float = DEFAULT_ECC_RATE
) -> Payload:
    """Decode a bit stream produced by :func:`encode`.

    Returns the Payload with ``verified=True`` when the Integrity_Tag matches and
    ``verified=False`` when it does not. Raises ``HeaderDecodeFailed`` or ``BodyDecodeFailed``
    (both ``DecodeFailed``) when nothing usable can be recovered.
    """
    raw = _to_bytes(bits)
    header, values, header_corrected = _read_header(raw)

    plan = _block_plan(values["payload_length"] + _TAG_BYTES, ecc_rate)
    body_size = sum(k + p for k, p in plan)
    coded = raw[_HEADER_CODED_BYTES : _HEADER_CODED_BYTES + body_size]
    if len(coded) < body_size:
        raise BodyDecodeFailed("The bit stream is too short for the declared body length.")
    try:
        data, body_corrected = _rs_decode(coded, plan)
    except ReedSolomonError:
        raise BodyDecodeFailed("The body could not be error-corrected.") from None

    body, tag = data[:-_TAG_BYTES], data[-_TAG_BYTES:]
    verified = hmac.compare_digest(tag, _tag(keys, header, body))
    return _build_payload(values, body, verified, header_corrected + body_corrected)


__all__ = [
    "ALGORITHM_VERSION",
    "DEFAULT_ECC_RATE",
    "HEADER_CODED_BITS",
    "MAGIC",
    "Payload",
    "decode",
    "encode",
    "stream_length_bits",
]
