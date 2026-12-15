"""Property test for Watermark_Key secrecy in observable output (Requirement 8.12)."""

from __future__ import annotations

import io
import json
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
import sqlalchemy as sa
from api.app import create_app
from api.models import Base
from api.settings import load_settings
from api.storage import owner_prefix
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from test_app import ENV, FakeVerifier, _auth, _ok
from test_jobs import FakeQueue, FakeRedis, FakeStorage, _embed, _wav

_LONG_AUDIO = _wav(60)
_SHORT_AUDIO = _wav(0.5)

# The prefix makes every generated key unique enough that a hit is a leak, not a coincidence.
_keys = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=8, max_size=64
).map(lambda body: f"ZK~{body}")
_short_keys = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126), min_size=1, max_size=4
).map(lambda body: f"ZK~{body}")


@contextmanager
def _client() -> Iterator[
    tuple[TestClient, FakeStorage, FakeRedis, FakeQueue, io.StringIO, sa.Engine]
]:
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
        storage, redis, queue, logs = FakeStorage(), FakeRedis(), FakeQueue(), io.StringIO()
        app = create_app(
            load_settings(),
            verifier=FakeVerifier(),  # type: ignore[arg-type]
            redis_client=redis,  # type: ignore[arg-type]
            storage=storage,  # type: ignore[arg-type]
            readiness_checks={"database": _ok},
            log_stream=logs,
            session_factory=sessionmaker(engine, expire_on_commit=False),
            job_queue=queue,
        )
        yield TestClient(app), storage, redis, queue, logs, engine
        engine.dispose()


def _db_dump(engine: sa.Engine) -> str:
    parts: list[str] = []
    with engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            parts.extend(repr(tuple(row)) for row in conn.execute(sa.select(table)))
    return "\n".join(parts)


def _leaks(key: str, text: str) -> bool:
    return key in text or json.dumps(key)[1:-1] in text


# Feature: watermark-platform-modernisation, Property 15: Watermark_Key never appears in observable output  # noqa: E501
# **Validates: Requirements 8.12**
@settings(max_examples=100, deadline=None)
@given(key=_keys, short_key=_short_keys)
def test_watermark_key_never_appears_in_output(key: str, short_key: str) -> None:
    with _client() as (client, storage, redis, queue, logs, engine):
        own = owner_prefix("uploads", "user-a")
        foreign = owner_prefix("uploads", "user-b")
        good = f"{own}{uuid.uuid4().hex}"
        short = f"{own}{uuid.uuid4().hex}"
        other = f"{foreign}{uuid.uuid4().hex}"
        storage.objects[good], storage.objects[short], storage.objects[other] = (
            _LONG_AUDIO,
            _SHORT_AUDIO,
            _LONG_AUDIO,
        )

        def post(body: dict, idem: str) -> object:
            return client.post("/jobs", json=body, headers={**_auth("a"), "Idempotency-Key": idem})

        extract = {
            "job_type": "extract",
            "payload_type": "text",
            "audio_key": good,
            "watermark_key": key,
        }
        responses = [
            post(_embed(good, watermark_key=key), "k1"),
            post(_embed(good, watermark_key=key), "k1"),
            post(extract, "k2"),
            post(_embed(other, watermark_key=key), "k3"),
            post(_embed(f"{own}missing", watermark_key=key), "k4"),
            post(_embed(short, watermark_key=key), "k5"),
            post(_embed(good, watermark_key=key, algorithm="no-such-algorithm"), "k6"),
            post(_embed(good, watermark_key=key, strength="loud"), "k7"),
            post(_embed(good, watermark_key=short_key), "k8"),
            post({**_embed(good, watermark_key=key), "text": None}, "k9"),
        ]
        assert responses[0].status_code == 201  # type: ignore[attr-defined]
        responses.append(client.get("/jobs", headers=_auth("a")))
        for job in {r.json().get("id") for r in responses[:3]} - {None}:  # type: ignore[attr-defined]
            responses.append(client.get(f"/jobs/{job}", headers=_auth("a")))

        observable = [
            *(r.text + repr(dict(r.headers)) for r in responses),  # type: ignore[attr-defined]
            logs.getvalue(),
            _db_dump(engine),
            repr(queue.calls),
            *(repr(value) for value in redis.values.values()),
        ]
        for text in observable:
            assert not _leaks(key, text)
            assert not _leaks(short_key, text)
