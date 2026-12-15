"""Property test for idempotent Job creation (Requirement 5.10)."""

from __future__ import annotations

import io
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
import sqlalchemy as sa
from api.app import create_app
from api.models import Base, Job
from api.settings import load_settings
from api.storage import owner_prefix
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from test_app import ENV, FakeVerifier, _auth, _ok
from test_jobs import FakeQueue, FakeRedis, FakeStorage, _embed, _wav

_AUDIO = _wav(60)

_keys = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=1, max_size=64
)


@contextmanager
def _client() -> Iterator[tuple[TestClient, FakeStorage, FakeQueue, sessionmaker]]:
    with pytest.MonkeyPatch.context() as patch:
        for name, value in {
            **ENV,
            "RATE_LIMIT_ANON_PER_MIN": "100000",
            "RATE_LIMIT_USER_PER_MIN": "100000",
        }.items():
            patch.setenv(name, value)
        engine = sa.create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(engine)
        factory = sessionmaker(engine, expire_on_commit=False)
        storage, queue = FakeStorage(), FakeQueue()
        app = create_app(
            load_settings(),
            verifier=FakeVerifier(),  # type: ignore[arg-type]
            redis_client=FakeRedis(),  # type: ignore[arg-type]
            storage=storage,  # type: ignore[arg-type]
            readiness_checks={"database": _ok},
            log_stream=io.StringIO(),
            session_factory=factory,
            job_queue=queue,
        )
        yield TestClient(app), storage, queue, factory
        engine.dispose()


# Feature: watermark-platform-modernisation, Property 30: Idempotent Job creation returns the first Job  # noqa: E501
# **Validates: Requirements 5.10**
@settings(max_examples=100, deadline=None)
@given(key=_keys, repeats=st.integers(min_value=2, max_value=5))
def test_repeated_idempotency_key_yields_one_job(key: str, repeats: int) -> None:
    with _client() as (client, storage, queue, factory):
        audio_key = f"{owner_prefix('uploads', 'user-a')}{uuid.uuid4().hex}"
        storage.objects[audio_key] = _AUDIO
        responses = [
            client.post(
                "/jobs",
                json=_embed(audio_key),
                headers={**_auth("a"), "Idempotency-Key": key},
            )
            for _ in range(repeats)
        ]
        assert responses[0].status_code == 201
        assert all(r.status_code == 200 for r in responses[1:])
        ids = {r.json()["id"] for r in responses}
        assert len(ids) == 1
        with factory() as session:
            rows = list(session.scalars(sa.select(Job)))
        assert [str(row.id) for row in rows] == list(ids)
        assert len(queue.calls) == 1
