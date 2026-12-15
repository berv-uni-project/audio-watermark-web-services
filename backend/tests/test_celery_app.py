"""Celery app configuration and Watermark_Key entry reads (Requirements 5.12, 5.14, 17.8)."""

import uuid

import pytest
from api.job_secrets import entry_name, seal_entry
from api.settings import load_settings
from hypothesis import given
from hypothesis import strategies as st
from worker.celery_app import (
    VISIBILITY_MARGIN_SECONDS,
    KeyEntryError,
    create_celery_app,
    delete_key_entry,
    read_key_entry,
    visibility_timeout,
)

SECRET = "unit-test-secret-" + "x" * 32


class FakeRedis:
    """Minimal in-memory stand-in with the one call used."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def get(self, name: str) -> bytes | None:
        return self.data.get(name)

    def delete(self, name: str) -> None:
        self.data.pop(name, None)


def _settings(monkeypatch, timeout: int = 900):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost/db")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("SECRET_KEY", SECRET)
    monkeypatch.setenv("JOB_TIMEOUT_SECONDS", str(timeout))
    monkeypatch.setenv("TOKEN_ISSUER", "https://tenant.example/")
    monkeypatch.setenv("TOKEN_AUDIENCE", "api")
    monkeypatch.setenv("TOKEN_JWKS_URL", "https://tenant.example/.well-known/jwks.json")
    monkeypatch.setenv("S3_BUCKET", "bucket-from-env")
    return load_settings()


def test_app_configuration(monkeypatch):
    settings = _settings(monkeypatch)
    conf = create_celery_app(settings).conf
    assert conf.broker_url == settings.redis_url
    assert conf.result_backend == settings.redis_url
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True
    assert conf.task_default_queue == "default"
    assert conf.broker_transport_options["visibility_timeout"] == 900 + VISIBILITY_MARGIN_SECONDS


@given(st.integers(min_value=1, max_value=10**6))
def test_visibility_timeout_exceeds_job_timeout(job_timeout):
    """**Validates: Requirements 5.14**"""
    assert visibility_timeout(job_timeout) > job_timeout


def test_read_key_entry_is_non_destructive_and_delete_removes_it():
    """**Validates: Requirements 5.13, 5.15**"""
    redis = FakeRedis()
    job_id = uuid.uuid4()
    redis.data[entry_name(job_id)] = seal_entry(SECRET, {"watermark_key": "k" * 16})
    for _ in range(2):  # a redelivered task reads the same entry again
        assert read_key_entry(redis, SECRET, job_id)["watermark_key"] == "k" * 16
    delete_key_entry(redis, job_id)
    assert entry_name(job_id) not in redis.data
    delete_key_entry(redis, job_id)  # a missing entry is not an error
    with pytest.raises(KeyEntryError):
        read_key_entry(redis, SECRET, job_id)


def test_read_key_entry_unreadable_hides_content():
    redis = FakeRedis()
    job_id = uuid.uuid4()
    other = "another-secret-" + "y" * 32
    redis.data[entry_name(job_id)] = seal_entry(other, {"watermark_key": "k"})
    with pytest.raises(KeyEntryError) as info:
        read_key_entry(redis, SECRET, job_id)
    assert "watermark_key" not in str(info.value)
