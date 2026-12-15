"""Transient-failure retries in the Celery tasks (Requirement 5.6).

Runs the real ``run_embed`` task through Celery's eager ``apply`` (retries re-run the task
in-process) against the real core library, in-memory SQLite and in-memory storage.
"""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import pytest
from api.models import JobStatus, JobType
from api.storage import StorageUnavailable
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from tests.test_worker_processing import OWNER, Env
from worker import tasks
from worker.processing import MAX_RETRIES


# Feature: watermark-platform-modernisation, Property 32: Transient failures retry up to the configured limit  # noqa: E501  # pylint: disable=line-too-long
@given(failures=st.integers(min_value=0, max_value=MAX_RETRIES + 3))
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
def test_transient_failures_retry_up_to_the_limit(failures: int) -> None:
    """**Validates: Requirements 5.6**"""
    with pytest.MonkeyPatch.context() as patch:
        env = Env(patch)
        patch.setattr(tasks, "get_context", lambda: env.ctx)

        attempts = 0
        real_put = env.storage.put

        def flaky_put(key: str, data: bytes, content_type: str | None = None) -> None:
            nonlocal attempts
            attempts += 1
            if attempts <= failures:
                raise StorageUnavailable("down")
            real_put(key, data, content_type)

        patch.setattr(env.storage, "put", flaky_put)
        job = env.job(JobType.EMBED, env.audio("a", 40), {"text": "retry"})

        # Backoff countdowns are ignored by eager execution; their values are covered in
        # test_worker_processing.
        tasks.run_embed.apply(args=(str(job.id), OWNER), throw=False)

        stored = env.get(job)
        if failures <= MAX_RETRIES:
            assert attempts == failures + 1
            assert stored.status is JobStatus.FINISHED
            assert stored.result_key is not None
        else:
            assert attempts == MAX_RETRIES + 1  # the first run plus exactly 3 retries
            assert stored.status is JobStatus.FAILED
            assert stored.error_code == "service_unavailable"
            assert stored.result_key is None
