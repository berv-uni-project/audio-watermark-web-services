"""``POST /jobs``, ``GET /jobs`` and ``GET /jobs/{id}`` (Requirements 3.5, 4.8, 5.8 to 5.10, 16.6).

A new Job answers 201 before any audio processing starts. A repeat of the same
``Idempotency-Key`` answers 200 with the first Job and creates nothing.
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import logging
import uuid
from typing import Annotated

from api import jobs
from api.auth import UserIdentity, get_current_user
from api.deps import (
    get_algorithms,
    get_app_settings,
    get_db_session,
    get_job_queue,
    get_key_store,
    get_registry,
    get_storage,
)
from api.errors import (
    ApiError,
    ErrorResponse,
    UnsupportedFormatResponse,
    ValidationErrorResponse,
)
from api.job_queue import JobQueue
from api.job_secrets import KeyEntryStore
from api.models import Job
from api.schemas import CreateJobRequest, JobListResponse, JobResponse
from api.settings import Settings
from api.storage import Storage
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from redis.exceptions import RedisError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from watermark_core.formats import FormatRegistry
from watermark_core.registry import AlgorithmRegistry

logger = logging.getLogger("api")

router = APIRouter(tags=["jobs"])

IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=1,
        max_length=255,
        description="Client-chosen key. A repeat returns the first Job.",
    ),
]


def _status_url(request: Request, job: Job) -> str:
    return request.app.url_path_for("get_job", job_id=str(job.id))


@router.post(
    "/jobs",
    status_code=201,
    response_model=JobResponse,
    responses={
        200: {"model": JobResponse, "description": "The first Job of a repeated Idempotency-Key."},
        403: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        415: {"model": UnsupportedFormatResponse},
        422: {"model": ValidationErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def create_job(  # pylint: disable=too-many-arguments,too-many-positional-arguments,too-many-locals
    body: CreateJobRequest,
    idempotency_key: IdempotencyKey,
    request: Request,
    response: Response,
    user: Annotated[UserIdentity, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[Storage, Depends(get_storage)],
    formats: Annotated[FormatRegistry, Depends(get_registry)],
    algorithms: Annotated[AlgorithmRegistry, Depends(get_algorithms)],
    key_store: Annotated[KeyEntryStore, Depends(get_key_store)],
    queue: Annotated[JobQueue, Depends(get_job_queue)],
) -> JobResponse:
    """Create an embed or extract Job and queue it."""
    result = await run_in_threadpool(
        lambda: jobs.create_job(
            session,
            settings=settings,
            storage=storage,
            formats=formats,
            algorithms=algorithms,
            owner_id=user.sub,
            idempotency_key=idempotency_key,
            body=body,
        )
    )
    job = result.job
    url = _status_url(request, job)
    if result.created:
        try:
            await key_store.put(job.id, result.secrets)
            await run_in_threadpool(queue.enqueue, job.job_type, job.id, user.sub)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.error("could not queue job", extra={"job_id": str(job.id)}, exc_info=True)
            try:
                await key_store.delete(job.id)
            except (RedisError, OSError):
                logger.warning("could not remove key entry", extra={"job_id": str(job.id)})
            await run_in_threadpool(
                jobs.discard_job, session, job, result.secrets.get("reference_id")
            )
            raise ApiError(
                503, "queue_unavailable", "The job could not be queued. Retry."
            ) from None
        response.headers["Location"] = url
    else:
        response.status_code = 200
    return jobs.to_response(job, url, storage, settings.presign_ttl_seconds, session)


@router.get("/jobs", response_model=JobListResponse, responses={422: {"model": ErrorResponse}})
def list_jobs(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    request: Request,
    user: Annotated[UserIdentity, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[Storage, Depends(get_storage)],
    limit: Annotated[int, Query(ge=1, le=jobs.MAX_PAGE_SIZE)] = jobs.DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> JobListResponse:
    """The caller's Jobs, newest first."""
    rows = jobs.list_owned_jobs(session, user.sub, limit, offset)
    return JobListResponse(
        items=[
            jobs.to_response(
                row, _status_url(request, row), storage, settings.presign_ttl_seconds, session
            )
            for row in rows
        ],
        limit=limit,
        offset=offset,
    )


@router.get(
    "/jobs/{job_id}",
    name="get_job",
    response_model=JobResponse,
    responses={404: {"model": ErrorResponse}},
)
def get_job(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    job_id: uuid.UUID,
    request: Request,
    user: Annotated[UserIdentity, Depends(get_current_user)],
    session: Annotated[Session, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    storage: Annotated[Storage, Depends(get_storage)],
) -> JobResponse:
    """One Job. Another owner's Job answers 404, like a missing one."""
    job = jobs.get_owned_job(session, user.sub, job_id)
    return jobs.to_response(
        job, _status_url(request, job), storage, settings.presign_ttl_seconds, session
    )
