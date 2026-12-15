"""Job processing of the Worker (Requirements 5.3 to 5.6, 5.13, 5.15, 8.4, 8.11, 16.8).

``process_job`` runs one embed or extract Job. It takes only ``job_id`` and ``owner_id``
(Req 17.8). The Watermark_Key and the request parameters come from the short-lived Redis entry.

Idempotency (Req 5.13, 5.15):

* ``queued -> started`` is a compare-and-set. A task that finds the Job ``finished`` or ``failed``
  does nothing. A task that finds it ``started`` resumes it: that is a retry of this task or a
  redelivery after a crash, and the result key is fixed, so a re-run overwrites the same object.
* ``started -> finished`` and ``started -> failed`` are compare-and-set updates too, so a Job gets
  exactly one final status. The Watermark_Key entry is read without deleting it and is removed
  when the Job reaches a final state.

Errors:

* ``WatermarkError`` maps to ``failed`` with the error's ``code`` and safe ``user_message``
  (Req 5.3, 5.4). Any other unexpected exception maps to ``failed`` with code ``internal_error``.
  The full trace goes to the log, never to the Job (Req 5.5).
* Storage, Redis and database outages raise :class:`TransientError`, which the Celery task retries
  up to ``MAX_RETRIES`` times with exponential backoff (Req 5.6). On the last attempt the Job
  becomes ``failed`` with code ``service_unavailable``.
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import enum
import hashlib
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import redis.exceptions
import sqlalchemy.exc
from api.json_logging import job_id_var
from api.models import Job, JobStatus, JobType, PayloadKind
from api.settings import Settings
from api.storage import ObjectNotFound, Storage, StorageUnavailable, owner_prefix
from sqlalchemy import update
from sqlalchemy.orm import Session
from watermark_core import capacity, codec, key_derivation
from watermark_core.errors import InsufficientCapacity, WatermarkError
from watermark_core.formats import AudioFormatHandler, FormatRegistry
from watermark_core.profiles import RobustnessProfile, get_profile
from watermark_core.registry import LEGACY_ALGORITHM_ID, AlgorithmRegistry
from watermark_core.types import AudioBuffer, ExtractResult, Image, ImageMode, ReferenceId
from worker.celery_app import KeyEntryError, delete_key_entry, read_key_entry
from worker.png_codec import decode_png, encode_png

LOGGER = logging.getLogger("worker.processing")

#: Retries after the first attempt (Req 5.6).
MAX_RETRIES = 3
#: First retry delay and the cap of the exponential backoff, in seconds.
BACKOFF_BASE_SECONDS = 5
BACKOFF_MAX_SECONDS = 300

RESULT_ROOT = "results"
_MAX_MESSAGE_LENGTH = 1024
_PNG_MIME = "image/png"

#: Failure codes that are not ``WatermarkError`` codes.
CODE_INTERNAL = "internal_error"
CODE_UNAVAILABLE = "service_unavailable"
CODE_KEY_UNAVAILABLE = "key_unavailable"
CODE_INPUT_MISSING = "input_not_found"
CODE_INPUT_TOO_LARGE = "input_too_large"

_SAFE_MESSAGES = {
    CODE_INTERNAL: "The job could not be completed because of an internal error.",
    CODE_UNAVAILABLE: "A temporary problem prevented processing. Please try again.",
    CODE_KEY_UNAVAILABLE: "The Watermark_Key is no longer available. Please submit the job again.",
    CODE_INPUT_MISSING: "An uploaded file for this job does not exist.",
    CODE_INPUT_TOO_LARGE: "An uploaded file is larger than the limit.",
}

#: Infrastructure failures that a retry can fix.
_INFRASTRUCTURE_ERRORS: tuple[type[BaseException], ...] = (
    StorageUnavailable,
    redis.exceptions.ConnectionError,
    redis.exceptions.TimeoutError,
    sqlalchemy.exc.OperationalError,
    sqlalchemy.exc.InterfaceError,
    ConnectionError,
    TimeoutError,
)


class TransientError(Exception):
    """A failure that a retry may fix (storage, Redis or database outage)."""


class Outcome(enum.StrEnum):
    """What one call of ``process_job`` did."""

    FINISHED = "finished"
    FAILED = "failed"
    SKIPPED = "skipped"  # the Job was already finished or failed
    IGNORED = "ignored"  # no such Job for this owner and type


def backoff_seconds(retries: int) -> int:
    """Delay before the next attempt after ``retries`` earlier retries: 5, 10, 20 ... capped."""
    return min(BACKOFF_BASE_SECONDS * 2 ** max(retries, 0), BACKOFF_MAX_SECONDS)


@dataclass(frozen=True)
class WorkerContext:
    """Collaborators of the Worker. ``redis`` is a synchronous ``redis.Redis``."""

    settings: Settings
    session_factory: Callable[[], Session]
    storage: Storage
    redis: Any
    formats: FormatRegistry
    algorithms: AlgorithmRegistry

    @property
    def secret(self) -> str:
        """The API secret that protects the Watermark_Key entries."""
        return self.settings.secret_key.get_secret_value()


@dataclass(frozen=True)
class _Result:
    """What a successful run writes to the Job."""

    values: dict[str, Any]


class _JobFailure(Exception):
    """A permanent failure with a code and a message that is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


def result_key(owner_id: str, job_id: uuid.UUID, extension: str) -> str:
    """Deterministic key of a Job's result: ``results/<owner>/<job_id><extension>`` (Req 5.13)."""
    return f"{owner_prefix(RESULT_ROOT, owner_id)}{job_id}{extension}"


def sha256_hex(data: bytes) -> str:
    """SHA-256 of ``data`` as lowercase hex (Req 8.11)."""
    return hashlib.sha256(data).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


# -- status transitions -------------------------------------------------------------------------


def _transition(
    session: Session, job_id: uuid.UUID, expected: JobStatus, values: dict[str, Any]
) -> bool:
    """Compare-and-set: apply ``values`` only while the status is ``expected``."""
    result = session.execute(
        update(Job).where(Job.id == job_id, Job.status == expected).values(**values)
    )
    session.commit()
    return result.rowcount == 1  # type: ignore[attr-defined]


def _fail(ctx: WorkerContext, job: Job, code: str, message: str) -> Outcome:
    """Move ``started`` to ``failed`` and drop the Watermark_Key entry."""
    values = {
        "status": JobStatus.FAILED,
        "error_code": code[:64],
        "error_message": message[:_MAX_MESSAGE_LENGTH],
        "completed_at": _now(),
    }
    with ctx.session_factory() as session:
        applied = _transition(session, job.id, JobStatus.STARTED, values)
    LOGGER.info("job failed", extra={"job_id": str(job.id), "error_code": code, "applied": applied})
    _drop_entry(ctx, job.id)
    return Outcome.FAILED


def _drop_entry(ctx: WorkerContext, job_id: uuid.UUID) -> None:
    try:
        delete_key_entry(ctx.redis, job_id)
    except redis.exceptions.RedisError:
        LOGGER.warning("key entry not deleted, it expires by itself", extra={"job_id": str(job_id)})


# -- shared steps -------------------------------------------------------------------------------


def _fetch(ctx: WorkerContext, key: str | None, limit: int) -> bytes:
    if not key:
        raise _JobFailure(CODE_INPUT_MISSING, _SAFE_MESSAGES[CODE_INPUT_MISSING])
    try:
        return ctx.storage.fetch(key, limit)
    except ObjectNotFound:
        raise _JobFailure(CODE_INPUT_MISSING, _SAFE_MESSAGES[CODE_INPUT_MISSING]) from None
    except ValueError:
        raise _JobFailure(CODE_INPUT_TOO_LARGE, _SAFE_MESSAGES[CODE_INPUT_TOO_LARGE]) from None


def _profile(ctx: WorkerContext, job: Job, entry: dict[str, Any]) -> RobustnessProfile:
    profile = get_profile(job.profile, ctx.settings.profiles)
    strength = entry.get("strength")
    return profile if strength is None else profile.with_strength(float(strength))


def _decode_audio(ctx: WorkerContext, data: bytes) -> tuple[AudioFormatHandler, AudioBuffer]:
    return ctx.formats.decode(data)


def _payload_for(ctx: WorkerContext, job: Job, entry: dict[str, Any]) -> codec.Payload:
    if job.payload_type is PayloadKind.TEXT:
        return codec.Payload.text(str(entry["text"]))
    if job.payload_type is PayloadKind.REFERENCE:
        return codec.Payload.reference(int(entry["reference_id"]))
    raw = _fetch(ctx, job.payload_key, ctx.settings.max_image_bytes)
    return codec.Payload.image(decode_png(raw, ImageMode(entry["image_mode"])))


# -- embed and extract --------------------------------------------------------------------------


def _embed(ctx: WorkerContext, job: Job, entry: dict[str, Any]) -> _Result:
    audio_bytes = _fetch(ctx, job.input_audio_key, ctx.settings.max_audio_bytes)
    handler, buffer = _decode_audio(ctx, audio_bytes)
    profile = _profile(ctx, job, entry)
    keys = key_derivation.derive(str(entry["watermark_key"]))
    bits = codec.encode(_payload_for(ctx, job, entry), keys, profile.ecc_rate)

    # Re-check the capacity on the decoded audio (Req 16.8): the API only saw the file header.
    available = capacity.capacity_bits(buffer.duration_s, profile, buffer.sample_rate)
    if bits.size > available:
        raise InsufficientCapacity(
            available,
            int(bits.size),
            capacity.min_duration_for_bits(int(bits.size), profile, buffer.sample_rate),
        )

    embedder = ctx.algorithms.get_embedder(job.algorithm_id)
    encoded = handler.encode(embedder.embed(buffer, bits, keys, profile))
    key = result_key(job.owner_id, job.id, handler.extensions[0])
    ctx.storage.put(key, encoded, handler.mime_types[0])
    return _Result(
        {
            "result_key": key,
            "input_sha256": sha256_hex(audio_bytes),
            "output_sha256": sha256_hex(encoded),
            "required_bits": int(bits.size),
            "capacity_bits": available,
        }
    )


def _extract_meta(result: ExtractResult) -> dict[str, Any]:
    """The ``result_meta`` of an extraction. It never holds the Watermark_Key."""
    meta: dict[str, Any] = {
        "extract_status": result.status.value,
        "ber_estimate": None if result.ber_estimate is None else float(result.ber_estimate),
        "corrected_symbols": (
            None if result.corrected_symbols is None else int(result.corrected_symbols)
        ),
        "payload_type": result.payload_type.value if result.payload_type else None,
    }
    payload = result.payload
    if isinstance(payload, str):
        meta["text"] = payload
    elif isinstance(payload, ReferenceId):
        meta["reference_id"] = payload.value
    elif isinstance(payload, Image):
        meta["image_width"], meta["image_height"] = payload.width, payload.height
        meta["image_mode"] = payload.mode.value
    return meta


def _extract(ctx: WorkerContext, job: Job, entry: dict[str, Any]) -> _Result:
    audio_bytes = _fetch(ctx, job.input_audio_key, ctx.settings.max_audio_bytes)
    _handler, buffer = _decode_audio(ctx, audio_bytes)
    profile = _profile(ctx, job, entry)
    keys = key_derivation.derive(str(entry["watermark_key"]))
    options: dict[str, Any] = {}
    if job.algorithm_id == LEGACY_ALGORITHM_ID:
        options["image_size"] = entry.get("image_size")
    extractor = ctx.algorithms.get_extractor(job.algorithm_id, **options)
    result = extractor.extract(buffer, keys, None, profile)

    values: dict[str, Any] = {
        "input_sha256": sha256_hex(audio_bytes),
        "result_meta": _extract_meta(result),
    }
    if isinstance(result.payload, Image):
        png = encode_png(result.payload)
        key = result_key(job.owner_id, job.id, ".png")
        ctx.storage.put(key, png, _PNG_MIME)
        values["result_key"] = key
        values["output_sha256"] = sha256_hex(png)
    return _Result(values)


# -- entry point --------------------------------------------------------------------------------


def _load_job(session: Session, job_id: uuid.UUID, owner_id: str) -> Job | None:
    job = session.get(Job, job_id)
    if job is None or job.owner_id != owner_id:
        return None
    return job


def process_job(
    ctx: WorkerContext,
    job_type: JobType,
    job_id: str,
    owner_id: str,
    *,
    final_attempt: bool = False,
) -> Outcome:
    """Run one Job. Raises :class:`TransientError` when a retry should follow.

    ``final_attempt`` is True on the last allowed attempt: an infrastructure failure then fails
    the Job instead of raising.
    """
    try:
        return _process(ctx, job_type, job_id, owner_id, final_attempt)
    except _INFRASTRUCTURE_ERRORS as exc:
        raise TransientError(type(exc).__name__) from exc


def _process(  # pylint: disable=too-many-return-statements
    ctx: WorkerContext, job_type: JobType, job_id: str, owner_id: str, final_attempt: bool
) -> Outcome:
    try:
        parsed = uuid.UUID(job_id)
    except ValueError:
        LOGGER.error("task with a malformed job id ignored")
        return Outcome.IGNORED
    token = job_id_var.set(str(parsed))
    try:
        with ctx.session_factory() as session:
            job = _load_job(session, parsed, owner_id)
            if job is None or job.job_type is not job_type:
                LOGGER.error("task for an unknown job ignored")
                return Outcome.IGNORED
            if job.status in (JobStatus.FINISHED, JobStatus.FAILED):
                LOGGER.info("task skipped, job already %s", job.status.value)
                _drop_entry(ctx, parsed)
                return Outcome.SKIPPED
            claimed = _transition(
                session,
                parsed,
                JobStatus.QUEUED,
                {"status": JobStatus.STARTED, "started_at": _now()},
            )
            session.refresh(job)
            if not claimed and job.status in (JobStatus.FINISHED, JobStatus.FAILED):
                return Outcome.SKIPPED
            LOGGER.info("job started" if claimed else "job resumed after a retry or redelivery")
            session.expunge(job)
        return _run_started(ctx, job, final_attempt)
    finally:
        job_id_var.reset(token)


def _run_started(ctx: WorkerContext, job: Job, final_attempt: bool) -> Outcome:
    """Do the work of a Job that is ``started`` and write its final state."""
    try:
        entry = read_key_entry(ctx.redis, ctx.secret, job.id)
        work = _embed if job.job_type is JobType.EMBED else _extract
        result = work(ctx, job, entry)
    except _JobFailure as failure:
        return _fail(ctx, job, failure.code, failure.message)
    except KeyEntryError:
        LOGGER.warning("watermark key entry unavailable")
        return _fail(ctx, job, CODE_KEY_UNAVAILABLE, _SAFE_MESSAGES[CODE_KEY_UNAVAILABLE])
    except WatermarkError as exc:
        LOGGER.warning("job failed with %s", exc.code, exc_info=True)
        return _fail(ctx, job, exc.code, exc.user_message)
    except _INFRASTRUCTURE_ERRORS as exc:
        LOGGER.warning("transient failure: %s", type(exc).__name__, exc_info=True)
        if not final_attempt:
            raise TransientError(type(exc).__name__) from exc
        return _fail(ctx, job, CODE_UNAVAILABLE, _SAFE_MESSAGES[CODE_UNAVAILABLE])
    except Exception:  # noqa: BLE001  # pylint: disable=broad-exception-caught
        LOGGER.exception("job failed with an unexpected error")
        return _fail(ctx, job, CODE_INTERNAL, _SAFE_MESSAGES[CODE_INTERNAL])

    values = {"status": JobStatus.FINISHED, "completed_at": _now(), **result.values}
    with ctx.session_factory() as session:
        applied = _transition(session, job.id, JobStatus.STARTED, values)
    LOGGER.info("job finished", extra={"applied": applied})
    _drop_entry(ctx, job.id)
    return Outcome.FINISHED


__all__ = [
    "MAX_RETRIES",
    "Outcome",
    "TransientError",
    "WorkerContext",
    "backoff_seconds",
    "process_job",
    "result_key",
    "sha256_hex",
]
