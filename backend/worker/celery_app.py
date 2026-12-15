"""Celery application of the Worker (Requirements 5.12, 5.14, 17.8).

Settings come from ``api.settings``. Importing this module reads no environment variable and opens
no connection: ``celery -A worker.celery_app worker -Q default`` builds ``app`` on first access.

* Redis is broker and result backend. The result backend holds short-lived task state only; the
  Job status lives in PostgreSQL (Req 5.2).
* ``task_acks_late`` and ``task_reject_on_worker_lost``: a task is acknowledged after it ends and
  is redelivered when its process dies (Req 5.12). Tasks are idempotent (Req 5.13, 5.15).
* The Redis visibility timeout is ``JOB_TIMEOUT_SECONDS`` plus a margin, so a running Job is never
  redelivered while it is still within its allowed duration (Req 5.14).
* The queue is ``default``, the one ``api.job_queue`` sends to.
* The message carries ``job_id`` and ``owner_id`` only (Req 17.8). :func:`read_key_entry` reads the
  Watermark_Key entry from Redis by ``job_id`` without deleting it, so a redelivered or retried
  task can read it again (Req 5.13, 5.15). :func:`delete_key_entry` removes it on the final state.
* Tasks live in ``worker.tasks`` and are loaded through ``include``.
"""

from __future__ import annotations

import uuid
from typing import Any

# pylint: disable=wrong-import-order
from api.job_queue import QUEUE_NAME
from api.job_secrets import entry_name, open_entry
from api.settings import Settings, get_settings
from celery import Celery
from cryptography.fernet import InvalidToken

#: Seconds added to ``JOB_TIMEOUT_SECONDS`` to get the visibility timeout.
VISIBILITY_MARGIN_SECONDS = 300
#: How long the Redis result backend keeps task state.
RESULT_EXPIRES_SECONDS = 3600
#: Name of the periodic task that fails stuck Jobs (Req 5.7, 5.11).
REAPER_TASK_NAME = "reap_stuck_jobs"


class KeyEntryError(Exception):
    """The Watermark_Key entry of a Job is absent (expired or already read) or unreadable."""


def visibility_timeout(job_timeout_seconds: int) -> int:
    """Visibility timeout in seconds: longer than the maximum Job duration (Req 5.14)."""
    return job_timeout_seconds + VISIBILITY_MARGIN_SECONDS


def create_celery_app(settings: Settings | None = None) -> Celery:
    """Build the Celery app. ``settings`` defaults to the process-wide settings."""
    settings = settings or get_settings()
    celery_app = Celery(
        "worker",
        broker=settings.redis_url,
        backend=settings.redis_url,
        include=["worker.tasks"],
    )
    celery_app.conf.update(
        task_default_queue=QUEUE_NAME,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        broker_transport_options={
            "visibility_timeout": visibility_timeout(settings.job_timeout_seconds)
        },
        result_backend_transport_options={
            "visibility_timeout": visibility_timeout(settings.job_timeout_seconds)
        },
        # SIGTERM stops new work and lets running tasks finish for the grace period, see
        # ``worker.run`` (Req 2.9). Unfinished tasks are redelivered (acks_late) or reaped.
        worker_soft_shutdown_timeout=float(settings.shutdown_grace_seconds),
        worker_enable_soft_shutdown_on_idle=False,
        beat_schedule={
            REAPER_TASK_NAME: {
                "task": REAPER_TASK_NAME,
                "schedule": float(settings.reaper_interval_seconds),
            }
        },
        result_expires=RESULT_EXPIRES_SECONDS,
        broker_connection_retry_on_startup=True,
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
    )
    return celery_app


def read_key_entry(redis_client: Any, secret: str, job_id: uuid.UUID | str) -> dict[str, Any]:
    """Read the Watermark_Key entry of ``job_id`` without deleting it.

    The entry has to survive a redelivered or retried task (Req 5.13, 5.15), so it is removed by
    :func:`delete_key_entry` only when the Job reaches ``finished`` or ``failed``, and otherwise
    by its Redis expiry. ``redis_client`` is a synchronous ``redis.Redis``; ``secret`` is the API
    ``SECRET_KEY``. Raises :class:`KeyEntryError` when the entry is missing or cannot be
    decrypted. The error message holds the Job id only, never entry content.
    """
    raw = redis_client.get(entry_name(job_id))
    if raw is None:
        raise KeyEntryError(f"key entry of job {job_id} is missing or expired")
    try:
        return open_entry(secret, raw)
    except (InvalidToken, ValueError) as exc:
        raise KeyEntryError(f"key entry of job {job_id} is unreadable") from exc


def delete_key_entry(redis_client: Any, job_id: uuid.UUID | str) -> None:
    """Remove the Watermark_Key entry of ``job_id``. Removing a missing entry is not an error."""
    redis_client.delete(entry_name(job_id))


def __getattr__(name: str) -> Any:
    """Build ``app`` on first access so that importing this module needs no environment."""
    if name == "app":
        built = create_celery_app()
        globals()["app"] = built
        return built
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
