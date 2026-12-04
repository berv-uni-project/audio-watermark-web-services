"""Reference_Mode: stored full-resolution images addressed by a random 64-bit Reference_ID.

Requirements 16.13 to 16.18. The image is uploaded to the owner's prefix first (``POST /uploads``
with kind ``reference_image``). ``create_reference`` checks that object, records it and returns a
row whose ``reference_id`` is the only value the Embedder writes into the audio. The stored image
is returned only after an extraction with status ``verified`` (Requirements 16.15, 16.16).

Reference_Mode images keep their own retention (``REFERENCE_RETENTION_DAYS``, default 365 days)
and the owner can delete one at any time (Requirement 16.17). Extraction in Reference_Mode needs
this platform, because the audio holds only the identifier (Requirement 16.18).
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from api.errors import ApiError
from api.models import Reference
from api.routes_uploads import REFERENCE_ROOT
from api.settings import Settings
from api.storage import Storage, owner_prefix
from api.validation import check_image_size
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from watermark_core.types import ExtractStatus, ReferenceId

_MAX_ID_ATTEMPTS = 8


def new_reference_id() -> ReferenceId:
    """A random 64-bit Reference_ID from the operating system's CSPRNG."""
    return ReferenceId(secrets.randbits(64))


def _now() -> datetime:
    return datetime.now(UTC)


def create_reference(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    session: Session,
    storage: Storage,
    settings: Settings,
    owner_id: str,
    image_key: str,
    *,
    now: datetime | None = None,
) -> Reference:
    """Record an uploaded image as a Reference and return it with a fresh Reference_ID.

    Raises ``ApiError`` 403 when the key is outside the owner's reference prefix, 404 when the
    object does not exist and 413 when it exceeds ``MAX_REFERENCE_IMAGE_BYTES`` (Req 16.14). No
    pixel dimension cap applies in this mode.
    """
    if not image_key.startswith(owner_prefix(REFERENCE_ROOT, owner_id)):
        raise ApiError(403, "forbidden_key", "The image is not under your storage prefix.")
    info = storage.head(image_key)
    if info is None:
        raise ApiError(404, "object_not_found", "The uploaded image does not exist.")
    check_image_size(settings, info.size, reference=True)

    created = now or _now()
    expires = created + timedelta(days=settings.reference_retention_days)
    for _ in range(_MAX_ID_ATTEMPTS):
        row = Reference(
            reference_id=new_reference_id().value,
            owner_id=owner_id,
            image_key=image_key,
            created_at=created,
            expires_at=expires,
        )
        session.add(row)
        try:
            session.commit()
        except IntegrityError:  # the random id collided with an existing one
            session.rollback()
            continue
        return row
    raise ApiError(500, "reference_id_unavailable", "Could not allocate a Reference_ID.")


def find_by_reference_id(
    session: Session, reference_id: int, *, now: datetime | None = None
) -> Reference | None:
    """The live (not expired) Reference for an extracted Reference_ID, or None."""
    row = session.scalars(select(Reference).where(Reference.reference_id == reference_id)).first()
    if row is None or _is_expired(row, now or _now()):
        return None
    return row


def _is_expired(row: Reference, now: datetime) -> bool:
    expires = row.expires_at
    if expires is None:
        return False
    if expires.tzinfo is None:  # SQLite returns naive datetimes
        expires = expires.replace(tzinfo=UTC)
    return expires <= now


def reference_download_url(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    session: Session,
    storage: Storage,
    owner_id: str,
    status: ExtractStatus,
    reference_id: int,
    *,
    expires_in: int | None = None,
    now: datetime | None = None,
) -> str | None:
    """Pre-signed download URL of the stored image, only for a ``verified`` extraction.

    Returns None for any other status (Req 16.16), for an unknown or expired Reference_ID, and
    for a Reference that belongs to another owner (Req 16.15).
    """
    if status is not ExtractStatus.VERIFIED:
        return None
    row = find_by_reference_id(session, reference_id, now=now)
    if row is None or row.owner_id != owner_id:
        return None
    return storage.presign_get(row.image_key, expires_in=expires_in)


def delete_reference(
    session: Session, storage: Storage, owner_id: str, reference_uuid: uuid.UUID
) -> None:
    """Delete the stored image and its record. 404 when it does not exist or is not the owner's.

    The object is removed first, so a storage failure leaves the row in place for a retry.
    """
    row = session.get(Reference, reference_uuid)
    if row is None or row.owner_id != owner_id:
        raise ApiError(404, "reference_not_found", "The reference does not exist.")
    storage.delete(row.image_key)
    session.delete(row)
    session.commit()


def purge_expired(session: Session, storage: Storage, *, now: datetime | None = None) -> int:
    """Delete every expired Reference and its image. Returns the number removed."""
    current = now or _now()
    removed = 0
    for row in session.scalars(select(Reference).where(Reference.expires_at.is_not(None))).all():
        if _is_expired(row, current):
            storage.delete(row.image_key)
            session.delete(row)
            removed += 1
    session.commit()
    return removed
