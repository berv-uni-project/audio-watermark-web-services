"""Celery tasks ``run_embed`` and ``run_extract`` (Requirements 3.6, 5.6, 5.12, 17.8, 17.9).

Both tasks take ``job_id`` and ``owner_id`` only. The work is in :mod:`worker.processing`. A
:class:`~worker.processing.TransientError` is retried up to ``MAX_RETRIES`` times with exponential
backoff. Nothing here connects to a service at import time: the context is built on first use.
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
from functools import lru_cache
from typing import Any

import redis
from api.models import JobType
from api.settings import get_settings
from api.storage import storage_from_settings
from celery import shared_task
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from watermark_core.formats import default_registry
from watermark_core.registry import default_algorithm_registry
from worker.celery_app import REAPER_TASK_NAME
from worker.processing import (
    MAX_RETRIES,
    TransientError,
    WorkerContext,
    backoff_seconds,
    process_job,
)
from worker.reaper import reap_stuck_jobs


@lru_cache(maxsize=1)
def get_context() -> WorkerContext:
    """The Worker's collaborators, built once per process from the Settings_Loader values."""
    settings = get_settings()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    return WorkerContext(
        settings=settings,
        session_factory=sessionmaker(engine),
        storage=storage_from_settings(settings),
        redis=redis.Redis.from_url(settings.redis_url),
        formats=default_registry(),
        algorithms=default_algorithm_registry(),
    )


def _run(task: Any, job_type: JobType, job_id: str, owner_id: str) -> str:
    final_attempt = task.request.retries >= MAX_RETRIES
    try:
        outcome = process_job(
            get_context(), job_type, job_id, owner_id, final_attempt=final_attempt
        )
    except TransientError as exc:
        raise task.retry(exc=exc, countdown=backoff_seconds(task.request.retries)) from exc
    return outcome.value


@shared_task(name=REAPER_TASK_NAME)
def reap_stuck_jobs_task() -> list[str]:
    """Periodic task (Celery beat): fail Jobs stuck in ``started`` with code ``timeout``."""
    return [str(job_id) for job_id in reap_stuck_jobs(get_context())]


@shared_task(name="run_embed", bind=True, max_retries=MAX_RETRIES)
def run_embed(self: Any, job_id: str, owner_id: str) -> str:
    """Embed the Job's Payload into its audio."""
    return _run(self, JobType.EMBED, job_id, owner_id)


@shared_task(name="run_extract", bind=True, max_retries=MAX_RETRIES)
def run_extract(self: Any, job_id: str, owner_id: str) -> str:
    """Extract a Payload from the Job's audio."""
    return _run(self, JobType.EXTRACT, job_id, owner_id)
