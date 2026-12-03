"""Typed errors raised by the core library (Requirement 5.4).

Every error carries a stable machine-readable ``code`` and a ``user_message`` that is safe to
show to a user: it holds no stack trace and no file path (Requirement 5.3).
"""

from __future__ import annotations


class WatermarkError(Exception):
    """Base class for all domain errors raised by ``watermark_core``."""

    code: str = "watermark_error"
    default_message: str = "The watermark operation could not be completed."

    def __init__(self, user_message: str | None = None) -> None:
        self.user_message: str = user_message or self.default_message
        super().__init__(self.user_message)


class InsufficientCapacity(WatermarkError):  # noqa: N818
    """The encoded Payload needs more bits than the audio can carry (Requirement 6.9)."""

    code = "insufficient_capacity"
    default_message = "The audio is too short for this payload."

    def __init__(self, capacity_bits: int, required_bits: int, min_duration_s: float) -> None:
        self.capacity_bits = capacity_bits
        self.required_bits = required_bits
        self.min_duration_s = min_duration_s
        super().__init__(
            f"The audio can carry {capacity_bits} bits but the payload needs {required_bits} "
            f"bits. The audio must be at least {min_duration_s:.1f} seconds long."
        )


class UnsupportedFormat(WatermarkError):  # noqa: N818
    """The audio container or encoding is not supported."""

    code = "unsupported_format"
    default_message = "The audio format is not supported."


class InvalidPayload(WatermarkError):  # noqa: N818
    """The Payload is empty, too large, malformed, or of an unknown type."""

    code = "invalid_payload"
    default_message = "The payload is not valid."


class InvalidStrength(WatermarkError):  # noqa: N818
    """The embedding strength is outside the documented range (Requirement 6.8)."""

    code = "invalid_strength"
    default_message = "The embedding strength is outside the allowed range."


class DecodeFailed(WatermarkError):  # noqa: N818
    """The bit stream or audio could not be decoded into a Payload."""

    code = "decode_failed"
    default_message = "The watermark could not be decoded."


class HeaderDecodeFailed(DecodeFailed):  # noqa: N818
    """The header is missing, uncorrectable, or fails its magic, version, or CRC check."""

    code = "header_decode_failed"
    default_message = "No watermark header could be recovered."


class BodyDecodeFailed(DecodeFailed):  # noqa: N818
    """The body is truncated, uncorrectable, or does not parse as the declared Payload type."""

    code = "body_decode_failed"
    default_message = "The watermark body could not be recovered."
