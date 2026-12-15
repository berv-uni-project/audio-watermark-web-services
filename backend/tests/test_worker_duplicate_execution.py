"""Duplicate execution of worker tasks (Requirements 5.13, 5.15). Real core library, in-memory
SQLite, storage and Redis, shared with ``test_worker_processing``."""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import pytest
from _hypothesis import examples
from api.models import JobStatus, JobType
from api.storage import owner_prefix
from hypothesis import given, settings
from hypothesis import strategies as st
from test_worker_processing import OWNER, Env
from worker import tasks
from worker.processing import Outcome

_FINAL = (JobStatus.FINISHED, JobStatus.FAILED)
_RESULT_PREFIX = owner_prefix("results", OWNER)


# Feature: watermark-platform-modernisation, Property 31: Repeated task execution yields exactly
# one result and one final status
@given(
    job_type=st.sampled_from(list(JobType)),
    runs=st.integers(min_value=2, max_value=6),
    redelivered_while_started=st.booleans(),
    fits=st.booleans(),
    via_celery_task=st.booleans(),
)
@settings(max_examples=max(100, examples()), deadline=None)
def test_repeated_execution_yields_one_result_and_one_final_status(
    job_type: JobType,
    runs: int,
    redelivered_while_started: bool,
    fits: bool,
    via_celery_task: bool,
) -> None:
    """**Validates: Requirements 5.13, 5.15**"""
    with pytest.MonkeyPatch.context() as monkeypatch:
        env = Env(monkeypatch)
        monkeypatch.setattr(tasks, "get_context", lambda: env.ctx)
        # Half a second cannot hold the text, so the embed Job takes the failure path.
        audio = env.audio("a", 60 if fits else 0.5)
        job = env.job(job_type, audio, {"text": "duplicate delivery"})
        if redelivered_while_started:  # a crash after the claim, before the final status
            with env.factory() as session:
                session.get(type(job), job.id).status = JobStatus.STARTED
                session.commit()

        task = tasks.run_embed if job_type is JobType.EMBED else tasks.run_extract
        outcomes: list[str] = []
        for _ in range(runs):
            if via_celery_task:
                outcomes.append(task.apply(args=[str(job.id), OWNER]).get())
            else:
                outcomes.append(env.run(job).value)

        final = env.get(job)
        assert final.status in _FINAL
        assert outcomes[0] == final.status.value
        assert outcomes[1:] == [Outcome.SKIPPED.value] * (runs - 1)

        results = [key for key in env.storage.objects if key.startswith(_RESULT_PREFIX)]
        assert env.storage.puts == results  # at most one write, no stray objects
        if job_type is JobType.EMBED and final.status is JobStatus.FINISHED:
            assert results == [final.result_key]
        else:
            assert results == [] and final.result_key is None
        assert (final.status is JobStatus.FAILED) == (final.error_code is not None)
        assert final.completed_at is not None
