"""``POST /capacity``: does a Payload fit in the audio, and how long must the audio be
(Requirements 16.5, 16.11, 7.2).

The arithmetic is in ``watermark_core.capacity``. This module checks the request, finds the audio
duration, and maps core errors to HTTP.
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
from typing import Annotated, NamedTuple

from api.auth import UserIdentity, get_current_user
from api.deps import get_app_settings, get_registry, get_storage
from api.errors import (
    ApiError,
    ErrorResponse,
    UnsupportedFormatResponse,
    ValidationErrorResponse,
)
from api.routes_uploads import UPLOAD_ROOT
from api.schemas import CapacityPayload, CapacityRequest, CapacityResponse
from api.settings import Settings
from api.storage import Storage, owner_prefix
from api.validation import check_audio_size, check_image_dimensions, unsupported_format_error
from fastapi import APIRouter, Depends
from starlette.concurrency import run_in_threadpool
from watermark_core import capacity
from watermark_core.errors import DecodeFailed, UnsupportedFormat, WatermarkError
from watermark_core.formats import FormatRegistry
from watermark_core.profiles import get_profile
from watermark_core.types import PayloadType

router = APIRouter(tags=["capacity"])


def _description(settings: Settings, payload: CapacityPayload) -> capacity.PayloadDescription:
    if payload.payload_type is PayloadType.IMAGE:
        # The schema guarantees these three fields for an image.
        width, height = payload.width or 0, payload.height or 0
        check_image_dimensions(settings, width, height)
        return capacity.PayloadDescription(
            payload_type=payload.payload_type,
            width=width,
            height=height,
            image_mode=payload.image_mode,
            compressed_bytes=payload.compressed_bytes,
        )
    return capacity.PayloadDescription(
        payload_type=payload.payload_type, byte_length=payload.byte_length or 0
    )


class StoredAudio(NamedTuple):
    """Properties of an uploaded audio file."""

    duration_s: float
    sample_rate: int
    format_name: str


def stored_audio_properties(
    key: str, owner: str, settings: Settings, storage: Storage, registry: FormatRegistry
) -> StoredAudio:
    """Return the duration, sample rate and format of an uploaded audio file (blocking).

    Raises ``ApiError``: 403 outside the owner's prefix, 404 when missing, 413 over the cap,
    415 for an unknown format and 422 for a file that cannot be decoded. Job creation uses it too.
    """
    if not key.startswith(owner_prefix(UPLOAD_ROOT, owner)):
        raise ApiError(403, "forbidden_key", "The storage key is not under your prefix.")
    info = storage.head(key)
    if info is None:
        raise ApiError(404, "object_not_found", "The audio file has not been uploaded.")
    check_audio_size(settings, info.size)
    try:
        data = storage.get(key, settings.max_audio_bytes)
        handler, buffer = registry.decode(data)
    except ValueError:  # the object grew past the cap after the head call
        raise ApiError(413, "audio_too_large", "The audio file is larger than the limit.") from None
    except UnsupportedFormat:
        raise unsupported_format_error(registry) from None
    except DecodeFailed as exc:
        raise ApiError(422, exc.code, exc.user_message) from None
    return StoredAudio(buffer.duration_s, buffer.sample_rate, handler.name)


@router.post(
    "/capacity",
    response_model=CapacityResponse,
    responses={
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        415: {"model": UnsupportedFormatResponse},
        422: {"model": ValidationErrorResponse},
    },
)
async def estimate_capacity(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    body: CapacityRequest,
    user: Annotated[UserIdentity, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[Storage, Depends(get_storage)],
    registry: Annotated[FormatRegistry, Depends(get_registry)],
) -> CapacityResponse:
    """Return capacity, required bits, the fits flag and the minimum audio duration."""
    try:
        profile = get_profile(body.profile, settings.profiles)
        description = _description(settings, body.payload)
        sample_rate = body.sample_rate
        if body.audio_key is not None:
            stored = await run_in_threadpool(
                stored_audio_properties, body.audio_key, user.sub, settings, storage, registry
            )
            duration_s, sample_rate = stored.duration_s, stored.sample_rate
        else:
            duration_s = body.audio_duration_s or 0.0
        result = capacity.check(duration_s, description, profile, sample_rate)
    except WatermarkError as exc:
        raise ApiError(422, exc.code, exc.user_message) from None
    return CapacityResponse(
        profile=profile.name,
        duration_s=result.duration_s,
        capacity_bits=result.capacity_bits,
        required_bits=result.required_bits,
        fits=result.fits,
        min_duration_s=result.min_duration_s,
    )
