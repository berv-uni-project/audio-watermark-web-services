"""Reaper, health check and shutdown settings of the Worker (Requirements 2.3, 2.9, 5.7, 5.11)."""

from __future__ import annotations

import socket
import threading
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
from worker import health, run
from worker.celery_app import REAPER_TASK_NAME, create_celery_app
from worker.processing import WorkerContext
from worker.reaper import CODE_TIMEOUT, reap_stuck_jobs

TIMEOUT = 900
NOW = datetime(2030, 1, 1, 12, 0, 0, tzinfo=UTC)


class MemRedis:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def delete(self, name: str) -> None:
        self.data.pop(name, None)


@pytest.fixture(name="env")
def env_fixture(monkeypatch: pytest.MonkeyPatch):
    for name, value in {
        "DATABASE_URL": "postgresql://u:p@localhost/db",
        "REDIS_URL": "redis://localhost:6379/0",
        "SECRET_KEY": "unit-test-secret-" + "x" * 32,
        "TOKEN_ISSUER": "https://tenant.example/",
        "TOKEN_AUDIENCE": "api",
        "TOKEN_JWKS_URL": "https://tenant.example/.well-known/jwks.json",
        "S3_BUCKET": "bucket",
        "JOB_TIMEOUT_SECONDS": str(TIMEOUT),
    }.items():
        monkeypatch.setenv(name, value)
    engine = sa.create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    redis_client = MemRedis()
    ctx = WorkerContext(
        settings=load_settings(),
        session_factory=factory,
        storage=None,  # type: ignore[arg-type]
        redis=redis_client,
        formats=default_registry(),
        algorithms=default_algorithm_registry(),
    )
    return ctx, factory, redis_client


def _add_job(factory, status: JobStatus, started_at: datetime | None) -> uuid.UUID:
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
        started_at=started_at,
    )
    with factory() as session:
        session.add(job)
        session.commit()
    return job.id


def _get(factory, job_id: uuid.UUID) -> Job:
    with factory() as session:
        return session.get(Job, job_id)


def test_stuck_job_fails_with_timeout_and_key_entry_is_deleted(env):
    ctx, factory, redis_client = env
    job_id = _add_job(factory, JobStatus.STARTED, NOW - timedelta(seconds=TIMEOUT + 1))
    redis_client.data[entry_name(job_id)] = b"sealed"

    assert reap_stuck_jobs(ctx, NOW) == [job_id]

    job = _get(factory, job_id)
    assert (job.status, job.error_code) == (JobStatus.FAILED, CODE_TIMEOUT)
    assert job.error_message and job.completed_at is not None
    assert entry_name(job_id) not in redis_client.data


def test_reaping_twice_changes_nothing_the_second_time(env):
    ctx, factory, _ = env
    _add_job(factory, JobStatus.STARTED, NOW - timedelta(seconds=TIMEOUT + 5))
    assert len(reap_stuck_jobs(ctx, NOW)) == 1
    assert reap_stuck_jobs(ctx, NOW) == []


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    status=st.sampled_from(list(JobStatus)),
    age=st.integers(min_value=0, max_value=3 * TIMEOUT),
)
def test_only_started_jobs_older_than_the_timeout_are_reaped(env, status, age):
    """**Validates: Requirements 5.7, 5.11**"""
    ctx, factory, _ = env
    started = None if status is JobStatus.QUEUED else NOW - timedelta(seconds=age)
    job_id = _add_job(factory, status, started)

    reaped = reap_stuck_jobs(ctx, NOW)

    stuck = status is JobStatus.STARTED and age > TIMEOUT
    assert (job_id in reaped) is stuck
    assert _get(factory, job_id).status is (JobStatus.FAILED if stuck else status)


def test_celery_app_schedules_reaper_and_bounds_shutdown(env):
    conf = create_celery_app(env[0].settings).conf
    assert conf.beat_schedule[REAPER_TASK_NAME]["task"] == REAPER_TASK_NAME
    assert conf.beat_schedule[REAPER_TASK_NAME]["schedule"] == 60.0
    assert conf.worker_soft_shutdown_timeout == 30.0


def test_shutdown_grace_is_configurable(env, monkeypatch):
    monkeypatch.setenv("SHUTDOWN_GRACE_SECONDS", "7")
    conf = create_celery_app(load_settings()).conf
    assert conf.worker_soft_shutdown_timeout == 7.0


def test_launcher_command_line():
    assert run.build_argv(["--concurrency=2"]) == [
        "celery",
        "-A",
        "worker.celery_app",
        "worker",
        "-Q",
        "default",
        "--concurrency=2",
    ]


def _serve_pong() -> tuple[int, socket.socket]:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(5)

    def loop() -> None:
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            with conn:
                while data := conn.recv(4096):
                    # Refuse HELLO so the client falls back to RESP2, answer the rest.
                    conn.sendall(
                        b"".join(
                            b"-ERR unknown command\r\n" if b"HELLO" in part else b"+PONG\r\n"
                            for part in data.split(b"*")[1:]
                        )
                    )

    threading.Thread(target=loop, daemon=True).start()
    return server.getsockname()[1], server


def test_health_check_succeeds_while_broker_answers():
    port, server = _serve_pong()
    try:
        assert health.broker_is_reachable(f"redis://127.0.0.1:{port}/0", timeout=2) is True
    finally:
        server.close()


def test_health_check_fails_when_broker_is_down(monkeypatch, capsys):
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    monkeypatch.setenv("REDIS_URL", f"redis://127.0.0.1:{port}/0")
    assert health.main() == 1
    assert "unhealthy" in capsys.readouterr().err


def test_health_check_fails_without_redis_url(monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert health.main() == 1
