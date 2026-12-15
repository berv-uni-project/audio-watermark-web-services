"""Property test for the reaper: stuck Jobs time out (Requirements 5.7, 5.11)."""

from __future__ import annotations

# ruff sorts `api` with the third-party imports, which pylint reports. Ruff is authoritative.
# pylint: disable=wrong-import-order
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from api.job_secrets import entry_name
from api.models import Base, Job, JobMode, JobStatus, JobType, PayloadKind
from api.settings import load_settings
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from watermark_core.formats import default_registry
from watermark_core.registry import default_algorithm_registry
from worker.processing import WorkerContext
from worker.reaper import CODE_TIMEOUT, reap_stuck_jobs

NOW = datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)
_COLUMNS = [column.key for column in sa.inspect(Job).columns]


class _MemRedis:  # pylint: disable=too-few-public-methods
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def delete(self, name: str) -> None:
        """Drop an entry, as the Redis client does."""
        self.data.pop(name, None)


def _snapshot(factory, job_id: uuid.UUID) -> dict[str, object]:
    with factory() as session:
        job = session.get(Job, job_id)
        return {name: getattr(job, name) for name in _COLUMNS}


@st.composite
def _scenarios(draw):
    """A timeout and a mixed set of ``(status, age in seconds)`` Jobs around its boundary."""
    timeout = draw(st.integers(min_value=1, max_value=3600))
    age = st.one_of(
        st.integers(min_value=0, max_value=3 * timeout),
        st.sampled_from([timeout - 1, timeout, timeout + 1]),
    ).map(lambda value: max(value, 0))
    jobs = draw(st.lists(st.tuples(st.sampled_from(list(JobStatus)), age), min_size=1, max_size=8))
    return timeout, jobs


# Feature: watermark-platform-modernisation, Property 33: Stuck Jobs time out
@given(scenario=_scenarios())
@settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
def test_stuck_jobs_time_out_and_all_others_are_untouched(  # pylint: disable=too-many-locals
    scenario,
) -> None:
    """**Validates: Requirements 5.7, 5.11**"""
    timeout, specs = scenario
    with pytest.MonkeyPatch.context() as patch:
        for name, value in {
            "DATABASE_URL": "postgresql://u:p@localhost/db",
            "REDIS_URL": "redis://localhost:6379/0",
            "SECRET_KEY": "unit-test-secret-" + "x" * 32,
            "TOKEN_ISSUER": "https://tenant.example/",
            "TOKEN_AUDIENCE": "api",
            "TOKEN_JWKS_URL": "https://tenant.example/.well-known/jwks.json",
            "S3_BUCKET": "bucket",
            "JOB_TIMEOUT_SECONDS": str(timeout),
        }.items():
            patch.setenv(name, value)
        engine = sa.create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        try:
            Base.metadata.create_all(engine)
            factory = sessionmaker(engine, expire_on_commit=False)
            redis_client = _MemRedis()
            ctx = WorkerContext(
                settings=load_settings(),
                session_factory=factory,
                storage=None,  # type: ignore[arg-type]
                redis=redis_client,
                formats=default_registry(),
                algorithms=default_algorithm_registry(),
            )

            expected_stuck: set[uuid.UUID] = set()
            before: dict[uuid.UUID, dict[str, object]] = {}
            with factory() as session:
                for status, age in specs:
                    job = Job(
                        id=uuid.uuid4(),
                        owner_id="auth0|u",
                        idempotency_key=str(uuid.uuid4()),
                        job_type=JobType.EMBED,
                        payload_type=PayloadKind.TEXT,
                        algorithm_id="ss-v1",
                        algorithm_version=1,
                        profile="light",
                        mode=JobMode.EMBEDDED,
                        status=status,
                        input_audio_key="uploads/x.wav",
                        started_at=None
                        if status is JobStatus.QUEUED
                        else NOW - timedelta(seconds=age),
                    )
                    session.add(job)
                    redis_client.data[entry_name(job.id)] = b"sealed"
                    if status is JobStatus.STARTED and age > timeout:
                        expected_stuck.add(job.id)
                    before[job.id] = {}
                session.commit()
            for job_id in before:
                before[job_id] = _snapshot(factory, job_id)

            reaped = reap_stuck_jobs(ctx, NOW)

            assert set(reaped) == expected_stuck
            assert len(reaped) == len(expected_stuck)
            for job_id, old in before.items():
                new = _snapshot(factory, job_id)
                if job_id in expected_stuck:
                    assert new["status"] is JobStatus.FAILED
                    assert new["error_code"] == CODE_TIMEOUT
                    assert new["error_message"]
                    assert new["completed_at"] is not None
                    assert entry_name(job_id) not in redis_client.data
                else:
                    assert new == old
                    assert entry_name(job_id) in redis_client.data
        finally:
            engine.dispose()
