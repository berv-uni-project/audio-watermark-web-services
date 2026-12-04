"""``POST /uploads``: a pre-signed PUT URL under the caller's prefix (Requirements 4.1, 4.2, 4.5,
9.5, 16.12).

The size is the one the client declares. S3 does not enforce it on a pre-signed PUT, so job
creation checks the stored object again (task 7.14, Requirement 4.5).
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import uuid
from typing import Annotated

from api.auth import UserIdentity, get_current_user
from api.deps import get_app_settings, get_registry, get_storage
from api.errors import ErrorResponse, UnsupportedFormatResponse, ValidationErrorResponse
from api.schemas import UploadKind, UploadRequest, UploadResponse
from api.settings import Settings
from api.storage import Storage, owner_prefix
from api.validation import check_audio_size, check_image_size, match_audio_format
from fastapi import APIRouter, Depends
from watermark_core.formats import FormatRegistry

#: Key roots. Reference_Mode images keep a longer retention, so they stay out of ``uploads/``.
UPLOAD_ROOT = "uploads"
REFERENCE_ROOT = "references"

router = APIRouter(tags=["uploads"])


@router.post(
    "/uploads",
    response_model=UploadResponse,
    responses={
        413: {"model": ErrorResponse},
        415: {"model": UnsupportedFormatResponse},
        422: {"model": ValidationErrorResponse},
    },
)
async def create_upload(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    body: UploadRequest,
    user: Annotated[UserIdentity, Depends(get_current_user)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[Storage, Depends(get_storage)],
    registry: Annotated[FormatRegistry, Depends(get_registry)],
) -> UploadResponse:
    """Return a time-limited pre-signed PUT URL for a key under the caller's prefix."""
    suffix = ""
    if body.kind is UploadKind.AUDIO:
        check_audio_size(settings, body.size)
        info, content_type = match_audio_format(registry, body.content_type, body.filename)
        suffix = info.extensions[0] if info.extensions else ""
        root = UPLOAD_ROOT
    else:
        reference = body.kind is UploadKind.REFERENCE_IMAGE
        check_image_size(settings, body.size, reference=reference)
        content_type = body.content_type or "application/octet-stream"
        root = REFERENCE_ROOT if reference else UPLOAD_ROOT

    key = f"{owner_prefix(root, user.sub)}{uuid.uuid4().hex}{suffix}"
    ttl = settings.presign_ttl_seconds
    url = storage.presign_put(key, content_type=content_type, expires_in=ttl)
    return UploadResponse(
        key=key, upload_url=url, headers={"Content-Type": content_type}, expires_in=ttl
    )
