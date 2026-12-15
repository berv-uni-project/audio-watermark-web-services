"""Reaper: fails Jobs stuck in ``started`` (Requirements 5.7, 5.11).

A Job stays in ``started`` when its Worker dies and the broker does not redeliver it, or when it
runs longer than ``JOB_TIMEOUT_SECONDS``. Each run of :func:`reap_stuck_jobs` finds those Jobs and
moves each one to ``failed`` with the error code ``timeout``. The move is a compare-and-set on
``status = started`` and ``started_at`` older than the cutoff, so a Job that a Worker finished in
the meantime is left alone. The Watermark_Key entry of a reaped Job is deleted.
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import logging
import uuid
from datetime import UTC, datetime, timedelta

from api.models import Job, JobStatus
from sqlalchemy import select, update
from worker.processing import WorkerContext, _drop_entry

LOGGER = logging.getLogger("worker.reaper")

CODE_TIMEOUT = "timeout"
TIMEOUT_MESSAGE = "The job took too long and was stopped. Please submit it again."
#: Jobs handled per run. The next run takes the rest.
BATCH_SIZE = 200


def reap_stuck_jobs(ctx: WorkerContext, now: datetime | None = None) -> list[uuid.UUID]:
    """Fail every Job that has been ``started`` for longer than ``JOB_TIMEOUT_SECONDS``.

    Returns the ids of the Jobs this call moved to ``failed``.
    """
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(seconds=ctx.settings.job_timeout_seconds)
    with ctx.session_factory() as session:
        stuck = list(
            session.scalars(
                select(Job.id)
                .where(Job.status == JobStatus.STARTED, Job.started_at < cutoff)
                .order_by(Job.started_at)
                .limit(BATCH_SIZE)
            )
        )
    reaped: list[uuid.UUID] = []
    for job_id in stuck:
        with ctx.session_factory() as session:
            result = session.execute(
                update(Job)
                .where(
                    Job.id == job_id,
                    Job.status == JobStatus.STARTED,
                    Job.started_at < cutoff,
                )
                .values(
                    status=JobStatus.FAILED,
                    error_code=CODE_TIMEOUT,
                    error_message=TIMEOUT_MESSAGE,
                    completed_at=now,
                )
            )
            session.commit()
            applied = result.rowcount == 1  # type: ignore[attr-defined]
        if applied:
            LOGGER.warning(
                "job timed out", extra={"job_id": str(job_id), "error_code": CODE_TIMEOUT}
            )
            _drop_entry(ctx, job_id)
            reaped.append(job_id)
    return reaped
