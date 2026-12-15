"""Property 26: storage key ownership is enforced on ``POST /jobs`` (Req 4.3, 4.4)."""

import io
import uuid
from collections.abc import Iterator
from typing import Any

import numpy as np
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
from test_app import ENV, FakeVerifier, _ok
from test_jobs import FakeQueue, FakeRedis, FakeStorage
from watermark_core.formats import WavHandler
from watermark_core.types import AudioBuffer, SourceParams

SECRET = "super-secret-watermark-key"  # noqa: S105
WAV = WavHandler().encode(AudioBuffer(np.zeros((1, 8000 * 60)), 8000, SourceParams(16, "PCM_16")))

_names = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-_.", min_size=1, max_size=12)
_roots = st.sampled_from(["uploads", "results", "references", "other"])


class _Rig:
    def __init__(self, client: TestClient, storage: FakeStorage, factory: Any) -> None:
        self.client, self.storage, self.factory = client, storage, factory

    def jobs(self) -> int:
        with self.factory() as session:
            return len(list(session.scalars(sa.select(Job))))

    def post(self, owner: str, audio_key: str) -> Any:
        body = {
            "payload_type": "text",
            "text": "hi",
            "audio_key": audio_key,
            "watermark_key": SECRET,
        }
        headers = {"Authorization": f"Bearer {owner}", "Idempotency-Key": uuid.uuid4().hex}
        return self.client.post("/jobs", json=body, headers=headers)


@pytest.fixture(scope="module")
def rig() -> Iterator[_Rig]:
    patch = pytest.MonkeyPatch()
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
    storage = FakeStorage()
    app = create_app(
        load_settings(),
        verifier=FakeVerifier(),  # type: ignore[arg-type]
        redis_client=FakeRedis(),  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        readiness_checks={"database": _ok},
        log_stream=io.StringIO(),
        session_factory=factory,
        job_queue=FakeQueue(),
    )
    yield _Rig(TestClient(app), storage, factory)
    patch.undo()


# Feature: watermark-platform-modernisation, Property 26: Storage key ownership is enforced
# **Validates: Requirements 4.3, 4.4**
@settings(max_examples=100, deadline=None)
@given(
    me=_names,
    other=_names,
    root=_roots,
    exists=st.booleans(),
    name=st.uuids().map(str),
)
def test_storage_key_ownership_is_enforced(
    rig: _Rig,
    me: str,
    other: str,
    root: str,
    exists: bool,
    name: str,  # noqa: FBT001
) -> None:
    owner, stranger = f"user-{me}", f"user-{other}"
    before = rig.jobs()

    foreign = f"{owner_prefix(root, stranger)}{name}"
    if stranger == owner:
        foreign = f"{owner_prefix(root, 'user-x' + other)}{name}"
    if exists:
        rig.storage.objects[foreign] = WAV
    response = rig.post(owner, foreign)
    assert response.status_code == 403
    assert rig.jobs() == before

    own = f"{owner_prefix('uploads', owner)}{name}"
    rig.storage.objects.pop(own, None)
    missing = rig.post(owner, own)
    assert missing.status_code == 404
    assert rig.jobs() == before

    rig.storage.objects[own] = WAV
    accepted = rig.post(owner, own)
    assert accepted.status_code == 201
    assert rig.jobs() == before + 1
