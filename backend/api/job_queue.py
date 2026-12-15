"""Hand a Job to the Worker (Requirements 3.6, 17.8, 17.9).

The message holds the Job identifier and the verified owner only: no token, no Watermark_Key, no
storage key. The task names match the Worker design: ``run_embed`` and ``run_extract``.
"""

from __future__ import annotations

import uuid
from typing import Any, Protocol

from api.models import JobType

#: Celery queue the Worker listens on.
QUEUE_NAME = "default"


class JobQueue(Protocol):  # pylint: disable=too-few-public-methods
    """Anything that can enqueue a Job. Blocking, so call it from a thread."""

    def enqueue(self, job_type: JobType, job_id: uuid.UUID, owner_id: str) -> None:
        """Queue the Job. Raises when the broker cannot be reached."""


def task_name(job_type: JobType) -> str:
    """Celery task name of a Job type."""
    return f"run_{job_type.value}"


class CeleryJobQueue:  # pylint: disable=too-few-public-methods
    """Sends tasks to the Worker through the Redis broker. Nothing connects until first use."""

    def __init__(self, broker_url: str) -> None:
        self._broker_url = broker_url
        self._app: Any = None

    def enqueue(self, job_type: JobType, job_id: uuid.UUID, owner_id: str) -> None:
        """Send ``run_embed`` or ``run_extract`` with the two identifiers."""
        if self._app is None:
            from celery import Celery  # noqa: PLC0415  # pylint: disable=import-outside-toplevel

            self._app = Celery("api", broker=self._broker_url)
        self._app.send_task(task_name(job_type), args=[str(job_id), owner_id], queue=QUEUE_NAME)
