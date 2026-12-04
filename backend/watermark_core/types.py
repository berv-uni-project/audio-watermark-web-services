"""Core value types shared by the codec, embedders, and extractors."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from .errors import InvalidPayload

_MAX_REFERENCE_ID = 2**64 - 1


class PayloadType(StrEnum):
    """Kind of data carried by a watermark."""

    IMAGE = "image"
    TEXT = "text"
    REFERENCE = "reference"


class ImageMode(StrEnum):
    """Pixel format of an image Payload."""

    BINARY = "1bit"
    PALETTE = "palette"
    GRAY8 = "gray8"


class ExtractStatus(StrEnum):
    """Outcome of an extraction (Requirements 8.1 to 8.3)."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class SourceParams:
    """Properties of the source file that are needed to re-encode a processed buffer."""

    bit_depth: int
    subtype: str
    lossy: bool = False


@dataclass(frozen=True)
class AudioBuffer:
    """Decoded audio.

    ``samples`` has shape ``(channels, frames)`` and holds float64 values in [-1, 1].
    """

    samples: np.ndarray
    sample_rate: int
    source: SourceParams

    def __post_init__(self) -> None:
        if self.samples.ndim != 2:
            raise ValueError("samples must have shape (channels, frames)")
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")

    @property
    def channels(self) -> int:
        """Number of channels."""
        return int(self.samples.shape[0])

    @property
    def frames(self) -> int:
        """Number of frames per channel."""
        return int(self.samples.shape[1])

    @property
    def duration_s(self) -> float:
        """Duration in seconds."""
        return self.frames / self.sample_rate


@dataclass(frozen=True)
class Image:
    """A raw image Payload. ``pixels`` holds one byte per pixel (palette index for PALETTE)."""

    width: int
    height: int
    mode: ImageMode
    pixels: bytes
    palette: tuple[tuple[int, int, int], ...] = ()

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("image dimensions must be positive")
        if len(self.pixels) != self.width * self.height:
            raise ValueError("pixels length must equal width * height")


@dataclass(frozen=True)
class ReferenceId:
    """A 64-bit identifier used by Reference_Mode."""

    value: int

    def __post_init__(self) -> None:
        if not 0 <= self.value <= _MAX_REFERENCE_ID:
            raise ValueError("reference id must fit in 64 bits")


@dataclass(frozen=True)
class ExtractResult:
    """Result of an extraction."""

    status: ExtractStatus
    payload_type: PayloadType | None
    payload: bytes | str | Image | ReferenceId | None
    ber_estimate: float | None
    corrected_symbols: int | None


def validate_bits(bits: np.ndarray) -> np.ndarray:
    """Return ``bits`` as a ``uint8`` array, or raise ``InvalidPayload`` if it is not 0/1 1-D."""
    array = np.asarray(bits)
    if array.ndim != 1 or array.size == 0:
        raise InvalidPayload("The bit sequence must be a non-empty one-dimensional array.")
    if array.min() < 0 or array.max() > 1:
        raise InvalidPayload("The bit sequence must contain only 0 and 1.")
    return array.astype(np.uint8)
