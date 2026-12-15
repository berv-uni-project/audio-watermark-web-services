"""Job creation, listing and retrieval (Requirements 3.4, 3.5, 4.3, 4.4, 4.8, 5.1, 5.8 to 5.10,
8.11, 16.6, 16.7).

``create_job`` is blocking and runs in a worker thread. In order it:

1. returns the first Job when the owner already used the ``Idempotency-Key`` (Req 5.10);
2. checks that every storage key lies under the owner's prefix (403), then that each object
   exists (404) and is within its size cap (413) (Req 4.3, 4.4, 4.5);
3. for an embed Job, checks that the Payload fits the audio and answers 422
   ``insufficient_capacity`` when it does not (Req 16.7);
4. inserts the Job as ``queued``.

The route then stores the Watermark_Key entry and enqueues ``job_id`` and ``owner_id``. The
Watermark_Key is never written to the database (Req 8.12). The Job row carries no result until the
Worker finishes: the SHA-256 hashes of input and output audio (Req 8.11) are set by the Worker in
the same compare-and-set update that sets ``finished``, and are returned by ``to_response``.

Reference_Mode (``mode`` ``reference``, Req 16.13 to 16.18): the image must already be under the
owner's ``references/`` prefix. After the capacity check (a Reference_ID is 64 bits) the API records
a Reference with a fresh Reference_ID. Only that ID goes to the Worker, which embeds it. For an
extract Job whose result holds a Reference_ID, ``to_response`` adds a download URL for the stored
image if and only if the extraction status is ``verified`` (Req 16.15, 16.16).
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import struct
import uuid
from dataclasses import dataclass
from typing import Any

from api.errors import ApiError
from api.models import Job, JobMode, JobStatus, JobType, PayloadKind, Reference
from api.references import create_reference, reference_download_url
from api.routes_capacity import stored_audio_properties
from api.routes_uploads import REFERENCE_ROOT, UPLOAD_ROOT
from api.schemas import EmbedRequest, ExtractRequest, JobResponse
from api.settings import Settings
from api.storage import Storage, owner_prefix
from api.validation import check_image_dimensions, check_image_size
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from watermark_core import capacity, codec
from watermark_core.errors import WatermarkError
from watermark_core.formats import FormatRegistry
from watermark_core.profiles import get_profile
from watermark_core.registry import AlgorithmRegistry
from watermark_core.types import ExtractStatus, PayloadType

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_HEADER_BYTES = 24
_ALGORITHM_VERSIONS = {"ss-v1": codec.ALGORITHM_VERSION}
MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 50


@dataclass(frozen=True)
class CreatedJob:
    """Outcome of ``create_job``. ``secrets`` is what the Worker needs besides the Job row."""

    job: Job
    created: bool
    secrets: dict[str, Any]


def _unprocessable(code: str, message: str, extra: dict[str, Any] | None = None) -> ApiError:
    return ApiError(422, code, message, extra)


def _check_algorithm(algorithms: AlgorithmRegistry, algorithm: str | None) -> str:
    algorithm_id = algorithm or algorithms.default_id
    if algorithm_id in algorithms.ids:
        return algorithm_id
    if algorithm_id in algorithms.reserved_ids:
        raise _unprocessable(
            "algorithm_not_available", f"The algorithm {algorithm_id} is reserved."
        )
    raise _unprocessable("unknown_algorithm", f"The algorithm {algorithm_id} is not known.")


def _require_prefix(key: str, root: str, owner_id: str) -> None:
    if not key.startswith(owner_prefix(root, owner_id)):
        raise ApiError(403, "forbidden_key", "The storage key is not under your prefix.")


def _png_dimensions(header: bytes) -> tuple[int, int]:
    """Width and height from the first 24 bytes of a PNG file."""
    if len(header) < _PNG_HEADER_BYTES or header[:8] != _PNG_SIGNATURE or header[12:16] != b"IHDR":
        raise _unprocessable("unsupported_image_format", "The image must be a PNG file.")
    width, height = struct.unpack(">II", header[16:24])
    return width, height


def _image_size(settings: Settings, storage: Storage, key: str) -> tuple[int, int]:
    """Check an uploaded image (existence, size cap, dimensions) and return its width, height."""
    info = storage.head(key)
    if info is None:
        raise ApiError(404, "object_not_found", "The uploaded image does not exist.")
    check_image_size(settings, info.size)
    width, height = _png_dimensions(storage.read_prefix(key, _PNG_HEADER_BYTES))
    check_image_dimensions(settings, width, height)
    return width, height


def find_job(session: Session, owner_id: str, idempotency_key: str) -> Job | None:
    """The owner's Job for an idempotency key, if any."""
    return session.scalars(
        select(Job).where(Job.owner_id == owner_id, Job.idempotency_key == idempotency_key)
    ).first()


def _embed_checks(  # pylint: disable=too-many-locals
    body: EmbedRequest,
    owner_id: str,
    context: _Context,
) -> tuple[dict[str, Any], int, int, str]:
    """Validate an embed request. Returns secrets, required bits, capacity bits, audio format."""
    settings = context.settings
    reference = body.mode == "reference"
    if reference and body.payload_type is PayloadType.TEXT:
        raise _unprocessable("invalid_payload_type", "Reference mode stores an image, not text.")
    if body.payload_type is PayloadType.REFERENCE and not reference:
        raise _unprocessable("invalid_payload_type", "A reference payload needs mode reference.")
    if body.image_key is not None:
        _require_prefix(body.image_key, REFERENCE_ROOT if reference else UPLOAD_ROOT, owner_id)
    _require_prefix(body.audio_key, UPLOAD_ROOT, owner_id)

    secrets: dict[str, Any] = {"strength": body.strength}
    if reference:
        description = capacity.PayloadDescription(payload_type=PayloadType.REFERENCE)
    elif body.payload_type is PayloadType.IMAGE:
        width, height = _image_size(settings, context.storage, body.image_key or "")
        secrets.update(image_mode=body.image_mode, image_width=width, image_height=height)
        description = capacity.PayloadDescription(
            payload_type=PayloadType.IMAGE, width=width, height=height, image_mode=body.image_mode
        )
    else:
        text = body.text or ""
        secrets["text"] = text
        description = capacity.PayloadDescription(
            payload_type=PayloadType.TEXT, byte_length=len(text.encode("utf-8"))
        )

    audio = stored_audio_properties(
        body.audio_key, owner_id, settings, context.storage, context.formats
    )
    try:
        profile = get_profile(body.profile, settings.profiles)
        result = capacity.check(audio.duration_s, description, profile, audio.sample_rate)
    except WatermarkError as exc:
        raise _unprocessable(exc.code, exc.user_message) from None
    if not result.fits:
        raise _unprocessable(
            "insufficient_capacity",
            f"The audio is {audio.duration_s:.1f} s long. "
            f"The payload needs at least {result.min_duration_s:.1f} s.",
            {
                "capacity_bits": result.capacity_bits,
                "required_bits": result.required_bits,
                "min_duration_s": result.min_duration_s,
                "duration_s": audio.duration_s,
            },
        )
    return secrets, result.required_bits, result.capacity_bits, audio.format_name


def _extract_checks(
    body: ExtractRequest, owner_id: str, context: _Context
) -> tuple[dict[str, Any], str]:
    """Validate an extract request. Returns secrets and the audio format."""
    _require_prefix(body.audio_key, UPLOAD_ROOT, owner_id)
    audio = stored_audio_properties(
        body.audio_key, owner_id, context.settings, context.storage, context.formats
    )
    try:
        get_profile(body.profile, context.settings.profiles)
    except WatermarkError as exc:
        raise _unprocessable(exc.code, exc.user_message) from None
    return {"image_size": body.image_size}, audio.format_name


@dataclass(frozen=True)
class _Context:
    settings: Settings
    storage: Storage
    formats: FormatRegistry


def create_job(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    session: Session,
    *,
    settings: Settings,
    storage: Storage,
    formats: FormatRegistry,
    algorithms: AlgorithmRegistry,
    owner_id: str,
    idempotency_key: str,
    body: EmbedRequest | ExtractRequest,
) -> CreatedJob:
    """Validate the request and insert a queued Job, or return the owner's first Job."""
    existing = find_job(session, owner_id, idempotency_key)
    if existing is not None:
        return CreatedJob(existing, False, {})

    algorithm_id = _check_algorithm(algorithms, body.algorithm)
    context = _Context(settings, storage, formats)
    required: int | None = None
    capacity_bits: int | None = None
    if isinstance(body, EmbedRequest):
        secrets, required, capacity_bits, audio_format = _embed_checks(body, owner_id, context)
        job_type, payload_key = JobType.EMBED, body.image_key
        if body.mode == "reference":
            row = create_reference(session, storage, settings, owner_id, body.image_key or "")
            secrets["reference_id"] = row.reference_id
    else:
        secrets, audio_format = _extract_checks(body, owner_id, context)
        job_type, payload_key = JobType.EXTRACT, None
    secrets["watermark_key"] = body.watermark_key.get_secret_value()
    reference_mode = isinstance(body, EmbedRequest) and body.mode == "reference"
    mode = JobMode.REFERENCE if reference_mode else JobMode.EMBEDDED
    payload_kind = PayloadKind.REFERENCE if reference_mode else PayloadKind(body.payload_type.value)

    job = Job(
        id=uuid.uuid4(),
        owner_id=owner_id,
        idempotency_key=idempotency_key,
        job_type=job_type,
        payload_type=payload_kind,
        algorithm_id=algorithm_id,
        algorithm_version=_ALGORITHM_VERSIONS.get(algorithm_id, 0),
        profile=body.profile,
        mode=mode,
        audio_format=audio_format,
        status=JobStatus.QUEUED,
        input_audio_key=body.audio_key,
        payload_key=payload_key,
        required_bits=required,
        capacity_bits=capacity_bits,
    )
    session.add(job)
    try:
        session.commit()
    except IntegrityError:  # a concurrent request with the same key won
        session.rollback()
        _drop_reference(session, secrets.get("reference_id"))
        session.commit()
        winner = find_job(session, owner_id, idempotency_key)
        if winner is None:
            raise
        return CreatedJob(winner, False, {})
    return CreatedJob(job, True, secrets)


def _drop_reference(session: Session, reference_id: int | None) -> None:
    """Remove the Reference record of a Job that was not kept. The stored image stays."""
    if reference_id is not None:
        session.execute(delete(Reference).where(Reference.reference_id == reference_id))


def discard_job(session: Session, job: Job, reference_id: int | None = None) -> None:
    """Remove a Job that could not be queued, so the client can retry with the same key."""
    session.delete(job)
    _drop_reference(session, reference_id)
    session.commit()


def get_owned_job(session: Session, owner_id: str, job_id: uuid.UUID) -> Job:
    """The Job, or 404 when it does not exist or belongs to another owner (Req 3.5, 5.9)."""
    job = session.get(Job, job_id)
    if job is None or job.owner_id != owner_id:
        raise ApiError(404, "job_not_found", "The job does not exist.")
    return job


def list_owned_jobs(session: Session, owner_id: str, limit: int, offset: int) -> list[Job]:
    """The owner's Jobs, newest first."""
    return list(
        session.scalars(
            select(Job)
            .where(Job.owner_id == owner_id)
            .order_by(Job.created_at.desc(), Job.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )


def _stored_image_url(session: Session, job: Job, storage: Storage, ttl_seconds: int) -> str | None:
    """Download URL of the Reference_Mode image for a finished extract Job (Req 16.15, 16.16).

    Present if and only if the result holds a Reference_ID, the status is ``verified`` and the
    Reference is live and belongs to the Job's owner.
    """
    meta = job.result_meta or {}
    reference_id, raw_status = meta.get("reference_id"), meta.get("extract_status")
    if not isinstance(reference_id, int) or isinstance(reference_id, bool):
        return None
    try:
        status = ExtractStatus(raw_status)
    except ValueError:
        return None
    return reference_download_url(
        session, storage, job.owner_id, status, reference_id, expires_in=ttl_seconds
    )


def to_response(
    job: Job, status_url: str, storage: Storage, ttl_seconds: int, session: Session | None = None
) -> JobResponse:
    """Build the API view of a Job. Adds a download URL once the Job has finished (Req 4.8).

    An extract Job gets the stored Reference_Mode image URL when ``session`` is given and the
    extraction was ``verified``.
    """
    download_url = None
    if job.status is JobStatus.FINISHED and job.job_type is JobType.EMBED and job.result_key:
        download_url = storage.presign_get(job.result_key, expires_in=ttl_seconds)
    elif job.status is JobStatus.FINISHED and job.job_type is JobType.EXTRACT and session:
        download_url = _stored_image_url(session, job, storage, ttl_seconds)
    fits = None
    if job.required_bits is not None and job.capacity_bits is not None:
        fits = job.required_bits <= job.capacity_bits
    return JobResponse(
        id=job.id,
        job_type=job.job_type,
        status=job.status,
        status_url=status_url,
        payload_type=job.payload_type,
        mode=job.mode,
        profile=job.profile,
        algorithm_id=job.algorithm_id,
        algorithm_version=job.algorithm_version,
        audio_format=job.audio_format,
        error_code=job.error_code,
        error_message=job.error_message,
        required_bits=job.required_bits,
        capacity_bits=job.capacity_bits,
        fits=fits,
        input_sha256=job.input_sha256,
        output_sha256=job.output_sha256,
        result=job.result_meta,
        download_url=download_url,
        created_at=job.created_at,
        started_at=job.started_at,
        completed_at=job.completed_at,
    )
