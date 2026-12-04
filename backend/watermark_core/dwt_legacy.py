"""The ``dwt-legacy-v1`` algorithm, a port of the legacy additive DWT scheme (6.17, 6.19).

The legacy code in ``web_services/embedder.py`` and ``embedder_fix.py`` works like this:

* The first channel is cut with a two-level Haar DWT. The level-2 detail coefficients ``cD2``
  are the host of the watermark.
* The watermark is a square picture, scrambled by the Arnold cat map. The number of rounds
  comes from the key. Each pixel (scaled to 0..1) is *added* to one ``cD2`` coefficient.
* Extraction is *non-blind*: it needs the original audio and the side length of the square.
  It subtracts the original ``cD2`` from the watermarked ``cD2``, then undoes the Arnold map.

Differences from the legacy code, all needed by the core library:

* The Haar transform is written in numpy. ``pywt`` and ``cv2`` are not core dependencies.
* The input is the bit stream of the Watermark_Codec. The bits are the pixels of a square
  1-bit picture of side ``legacy_image_size(len(bits))``, padded with zeros. The extractor
  trims the padding with the codec header and runs ECC and the Integrity_Tag check as usual.
* The Arnold rounds come from the derived key (HKDF), not from a sum of character codes.
* The coefficient step is a constant. Legacy added 0..1 in 16-bit integer units, which the
  integer truncation of the legacy output destroyed. Samples here are floats in [-1, 1].
* A signal whose length is not a multiple of 4 is padded with zeros for the transform, and the
  padding is cut again afterwards.

The scheme is fragile (no spreading, no sync, needs the original). It is selectable, never the
default.
"""

from __future__ import annotations

import math

import numpy as np

from .codec import DEFAULT_ECC_RATE, Payload, decode, encode, stream_length_bits
from .errors import InsufficientCapacity, InvalidPayload, WatermarkError
from .key_derivation import DerivedKeys
from .profiles import RobustnessProfile
from .types import AudioBuffer, ExtractResult, ExtractStatus, validate_bits

ALGORITHM_ID = "dwt-legacy-v1"

#: Added to a ``cD2`` coefficient for a 1 pixel. About -66 dB per sample after the inverse DWT.
COEFFICIENT_STEP = 2.0**-10

_ROUNDS_MIN = 10
_ROUNDS_SPAN = 21  # rounds are 10..30, as in the legacy code
_NO_SIGNAL_BER = 0.5
_SQRT2 = math.sqrt(2.0)
_LEVEL_FACTOR = 4  # two Haar levels shrink the signal by 4


def legacy_image_size(bit_count: int) -> int:
    """Return the side of the smallest square picture that holds ``bit_count`` bits."""
    if bit_count <= 0:
        raise InvalidPayload("The bit sequence must be non-empty.")
    return math.isqrt(bit_count - 1) + 1


def _rounds(keys: DerivedKeys) -> int:
    return _ROUNDS_MIN + int.from_bytes(keys.seed[:4], "big") % _ROUNDS_SPAN


def _arnold(image: np.ndarray, rounds: int) -> np.ndarray:
    """Arnold cat map, ``rounds`` times: pixel (i, j) moves to ((2i + j) mod n, (i + j) mod n)."""
    size = image.shape[0]
    rows, cols = np.indices((size, size))
    target_rows, target_cols = (2 * rows + cols) % size, (rows + cols) % size
    out = image
    for _ in range(rounds):
        moved = np.empty_like(out)
        moved[target_rows, target_cols] = out
        out = moved
    return out


def _anti_arnold(image: np.ndarray, rounds: int) -> np.ndarray:
    """Inverse of :func:`_arnold`."""
    size = image.shape[0]
    rows, cols = np.indices((size, size))
    target_rows, target_cols = (rows - cols) % size, (2 * cols - rows) % size
    out = image
    for _ in range(rounds):
        moved = np.empty_like(out)
        moved[target_rows, target_cols] = out
        out = moved
    return out


def _padded(channel: np.ndarray) -> np.ndarray:
    extra = -channel.size % _LEVEL_FACTOR
    return np.concatenate([channel, np.zeros(extra)]) if extra else channel


def _haar(data: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return (data[0::2] + data[1::2]) / _SQRT2, (data[0::2] - data[1::2]) / _SQRT2


def _ihaar(approx: np.ndarray, detail: np.ndarray) -> np.ndarray:
    out = np.empty(approx.size * 2)
    out[0::2] = (approx + detail) / _SQRT2
    out[1::2] = (approx - detail) / _SQRT2
    return out


def _two_level(channel: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return ``(cD1, cA2, cD2)`` of a channel padded to a multiple of 4."""
    approx1, detail1 = _haar(_padded(channel))
    approx2, detail2 = _haar(approx1)
    return detail1, approx2, detail2


class LegacyDwtEmbedder:  # pylint: disable=too-few-public-methods  # Embedder interface

    """``dwt-legacy-v1`` Embedder. Only the first channel is changed, as in the legacy code."""

    algorithm_id = ALGORITHM_ID

    def embed(
        self,
        audio: AudioBuffer,
        bits: np.ndarray,
        keys: DerivedKeys,
        profile: RobustnessProfile,  # noqa: ARG002  # pylint: disable=unused-argument  # required by Embedder; fixed step
    ) -> AudioBuffer:
        """Return a watermarked copy of ``audio``.

        Raises ``InvalidPayload`` for a malformed bit sequence and ``InsufficientCapacity`` when
        the square picture has more pixels than the audio has ``cD2`` coefficients.
        """
        payload_bits = validate_bits(bits)
        side = legacy_image_size(payload_bits.size)
        capacity_side = math.isqrt(-(-audio.frames // _LEVEL_FACTOR))
        if side > capacity_side:
            raise InsufficientCapacity(
                capacity_side**2, payload_bits.size, side * side * _LEVEL_FACTOR / audio.sample_rate
            )
        picture = np.zeros(side * side)
        picture[: payload_bits.size] = payload_bits
        scrambled = _arnold(picture.reshape(side, side), _rounds(keys)).ravel()

        samples = np.array(audio.samples, dtype=np.float64, copy=True)
        detail1, approx2, detail2 = _two_level(samples[0])
        detail2[: scrambled.size] += COEFFICIENT_STEP * scrambled
        rebuilt = _ihaar(_ihaar(approx2, detail2), detail1)
        samples[0] = np.clip(rebuilt[: audio.frames], -1.0, 1.0)
        return AudioBuffer(samples, audio.sample_rate, audio.source)


class LegacyDwtExtractor:  # pylint: disable=too-few-public-methods  # Extractor interface
    """``dwt-legacy-v1`` Extractor. Non-blind: needs the original audio and the image size.

    ``image_size`` is the side of the square picture, ``legacy_image_size(len(bits))`` for the
    bits that were embedded.
    """

    algorithm_id = ALGORITHM_ID

    def __init__(self, image_size: int | None = None) -> None:
        if image_size is not None and image_size <= 0:
            raise InvalidPayload("The image size must be positive.")
        self._image_size = image_size

    def extract(
        self,
        audio: AudioBuffer,
        keys: DerivedKeys,
        original: AudioBuffer | None = None,
        profile: RobustnessProfile | None = None,
    ) -> ExtractResult:
        """Extract the Payload by comparing ``audio`` with ``original``.

        Raises ``InvalidPayload`` when the original audio or the image size is missing, or when
        the two audio buffers do not match in channels or sample rate. A picture that does not
        decode gives status ``not_found``.
        """
        if original is None:
            raise InvalidPayload("The legacy algorithm needs the original audio.")
        if self._image_size is None:
            raise InvalidPayload("The legacy algorithm needs the image size.")
        if original.channels != audio.channels or original.sample_rate != audio.sample_rate:
            raise InvalidPayload("The original audio must have the same channels and sample rate.")

        bits = _recovered_bits(audio, original, self._image_size, keys)
        if bits is None:
            return _not_found()

        ecc_rate = profile.ecc_rate if profile is not None else DEFAULT_ECC_RATE
        try:
            total = stream_length_bits(bits, ecc_rate)
            payload = decode(bits[:total], keys, ecc_rate)
        except WatermarkError:
            return _not_found()
        status = ExtractStatus.VERIFIED if payload.verified else ExtractStatus.UNVERIFIED
        return ExtractResult(
            status,
            payload.payload_type,
            payload.data,
            _ber(bits, payload, keys, ecc_rate),
            payload.corrected_symbols,
        )


def _recovered_bits(
    audio: AudioBuffer, original: AudioBuffer, size: int, keys: DerivedKeys
) -> np.ndarray | None:
    """Return the hard bits of the picture, or None when the audio has too few ``cD2`` values."""
    detail_marked = _two_level(audio.samples[0])[2]
    detail_original = _two_level(original.samples[0])[2]
    pixels = size * size
    if min(detail_marked.size, detail_original.size) < pixels:
        return None
    difference = (detail_marked[:pixels] - detail_original[:pixels]) / COEFFICIENT_STEP
    picture = _anti_arnold(difference.reshape(size, size), _rounds(keys)).ravel()
    return (picture > 0.5).astype(np.uint8)  # noqa: PLR2004


def _ber(bits: np.ndarray, payload: Payload, keys: DerivedKeys, ecc_rate: float) -> float | None:
    """Bit error rate of the recovered bits against the re-encoded Payload."""
    try:
        expected = encode(Payload(payload.payload_type, payload.data), keys, ecc_rate)
    except WatermarkError:
        return None
    count = min(expected.size, bits.size)
    if count == 0:
        return None
    return int(np.count_nonzero(bits[:count] != expected[:count])) / count


def _not_found() -> ExtractResult:
    return ExtractResult(ExtractStatus.NOT_FOUND, None, None, _NO_SIGNAL_BER, 0)
