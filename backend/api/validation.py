"""Size, dimension and format checks that need Settings or the Format_Registry.

Requirements 4.5, 9.5, 16.11, 16.12. Each check raises ``ApiError``. Job creation reuses them.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from api.errors import ApiError
from api.settings import Settings
from watermark_core.formats import FormatInfo, FormatRegistry


def _megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):g} MB"


def check_audio_size(settings: Settings, size: int) -> None:
    """HTTP 413 when an audio file exceeds ``MAX_AUDIO_BYTES`` (Requirement 4.5)."""
    if size > settings.max_audio_bytes:
        raise ApiError(
            413,
            "audio_too_large",
            f"The audio file is larger than the limit of {_megabytes(settings.max_audio_bytes)}.",
            {"max_bytes": settings.max_audio_bytes},
        )


def check_image_size(settings: Settings, size: int, *, reference: bool = False) -> None:
    """HTTP 413 when an image exceeds its cap (Requirement 16.12).

    A Reference_Mode image uses ``MAX_REFERENCE_IMAGE_BYTES`` (Requirement 16.14).
    """
    limit = settings.max_reference_image_bytes if reference else settings.max_image_bytes
    if size > limit:
        raise ApiError(
            413,
            "image_too_large",
            f"The image is larger than the limit of {_megabytes(limit)}.",
            {"max_bytes": limit},
        )


def check_image_dimensions(settings: Settings, width: int, height: int) -> None:
    """HTTP 422 when an image side exceeds ``MAX_IMAGE_DIM`` (Requirement 16.11)."""
    limit = settings.max_image_dim
    if width > limit or height > limit:
        raise ApiError(
            422,
            "image_dimensions_exceeded",
            f"The image is {width} by {height} pixels. The limit is {limit} by {limit}.",
            {"max_dimension": limit},
        )


def unsupported_format_error(registry: FormatRegistry) -> ApiError:
    """HTTP 415 that lists the supported formats (Requirement 9.5)."""
    supported = registry.supported()
    names = ", ".join(info.name for info in supported) or "none"
    return ApiError(
        415,
        "unsupported_format",
        f"The audio format is not supported. Supported formats: {names}.",
        {
            "supported_formats": [
                {
                    "name": info.name,
                    "extensions": list(info.extensions),
                    "mime_types": list(info.mime_types),
                }
                for info in supported
            ]
        },
    )


def match_audio_format(
    registry: FormatRegistry, content_type: str | None, filename: str | None
) -> tuple[FormatInfo, str]:
    """Find the format a declared MIME type or file extension names, or raise HTTP 415.

    This is a check on the declaration made before the upload. The content of the uploaded file
    is detected again when the Job runs (Requirement 9.3). Returns the format and the MIME type
    to sign into the upload URL. The extension is used only when no MIME type is declared.
    """
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    extension = PurePosixPath(filename).suffix.lower() if filename else ""
    for info in registry.supported():
        if mime and mime in info.mime_types:
            return info, mime
        if not mime and extension and extension in info.extensions:
            return info, info.mime_types[0]
    raise unsupported_format_error(registry)
