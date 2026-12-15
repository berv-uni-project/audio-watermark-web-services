"""``POST /jobs``, ``GET /jobs``, ``GET /jobs/{id}`` (Req 3.4 to 3.6, 4.3, 4.4, 4.8, 5.1, 5.8 to
5.10, 8.11, 8.12, 16.6, 16.7, 17.8, 17.9)."""

import io
import struct
import uuid
from datetime import UTC, datetime

import numpy as np
import pytest
import sqlalchemy as sa
from api.app import create_app
from api.job_secrets import entry_name, open_entry
from api.models import Base, Job, JobStatus, JobType, Reference
from api.settings import load_settings
from api.storage import ObjectInfo, owner_prefix
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from test_app import ENV, FakeVerifier, _auth, _ok
from watermark_core.formats import WavHandler
from watermark_core.types import AudioBuffer, SourceParams

SECRET = "super-secret-watermark-key"  # noqa: S105
HEX64 = "ab" * 32


class FakeStorage:
    ttl_seconds = 900

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def head(self, key: str) -> ObjectInfo | None:
        data = self.objects.get(key)
        return None if data is None else ObjectInfo(len(data), None, None)

    def get(self, key: str, max_bytes: int) -> bytes:
        return self.objects[key][:max_bytes]

    def read_prefix(self, key: str, length: int) -> bytes:
        return self.objects[key][:length]

    def presign_get(self, key: str, *, expires_in: int | None = None) -> str:
        return f"https://store.invalid/{key}?exp={expires_in}"


class FakeRedis:
    def __init__(self) -> None:
        self.values: dict[str, tuple[bytes, int | None]] = {}
        self.counts: dict[str, int] = {}

    async def incr(self, name: str) -> int:
        self.counts[name] = self.counts.get(name, 0) + 1
        return self.counts[name]

    async def expire(self, name: str, time: int) -> bool:  # noqa: ARG002
        return True

    async def set(self, name: str, value: bytes, ex: int | None = None) -> bool:
        self.values[name] = (value, ex)
        return True

    async def delete(self, name: str) -> int:
        return int(self.values.pop(name, None) is not None)


class FakeQueue:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple[JobType, uuid.UUID, str]] = []
        self.fail = fail

    def enqueue(self, job_type: JobType, job_id: uuid.UUID, owner_id: str) -> None:
        if self.fail:
            raise ConnectionError("broker down")
        self.calls.append((job_type, job_id, owner_id))


class Env:
    def __init__(
        self,
        client: TestClient,
        storage: FakeStorage,
        redis: FakeRedis,
        queue: FakeQueue,
        factory: sessionmaker[Session],
    ) -> None:
        self.client, self.storage, self.redis = client, storage, redis
        self.queue, self.factory = queue, factory

    def upload(self, owner: str, data: bytes, root: str = "uploads") -> str:
        key = f"{owner_prefix(root, f'user-{owner}')}{uuid.uuid4().hex}"
        self.storage.objects[key] = data
        return key

    def post(self, body: dict, key: str = "k1", user: str = "a"):  # noqa: ANN201
        return self.client.post("/jobs", json=body, headers={**_auth(user), "Idempotency-Key": key})

    def rows(self) -> list[Job]:
        with self.factory() as session:
            return list(session.scalars(sa.select(Job)))


def _wav(seconds: float, rate: int = 8000) -> bytes:
    samples = np.zeros((1, int(seconds * rate)))
    return WavHandler().encode(AudioBuffer(samples, rate, SourceParams(16, "PCM_16")))


def _png(width: int, height: int) -> bytes:
    ihdr = b"IHDR" + struct.pack(">II", width, height)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + ihdr


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Env:
    for name, value in {
        **ENV,
        "RATE_LIMIT_ANON_PER_MIN": "1000",
        "RATE_LIMIT_USER_PER_MIN": "1000",
        "MAX_IMAGE_DIM": "64",
    }.items():
        monkeypatch.setenv(name, value)
    engine = sa.create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    storage, redis, queue = FakeStorage(), FakeRedis(), FakeQueue()
    app = create_app(
        load_settings(),
        verifier=FakeVerifier(),  # type: ignore[arg-type]
        redis_client=redis,  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        readiness_checks={"database": _ok},
        log_stream=io.StringIO(),
        session_factory=factory,
        job_queue=queue,
    )
    return Env(TestClient(app), storage, redis, queue, factory)


def _embed(audio_key: str, **extra: object) -> dict:
    return {
        "payload_type": "text",
        "text": "hello",
        "audio_key": audio_key,
        "watermark_key": SECRET,
        **extra,
    }


def test_create_embed_job_returns_201_and_queues_only_identifiers(env: Env) -> None:
    audio = env.upload("a", _wav(60))
    response = env.post(_embed(audio))
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "queued" and body["job_type"] == "embed"
    assert body["status_url"] == f"/jobs/{body['id']}"
    assert response.headers["Location"] == body["status_url"]
    assert body["fits"] is True and body["required_bits"] <= body["capacity_bits"]
    assert env.queue.calls == [(JobType.EMBED, uuid.UUID(body["id"]), "user-a")]
    assert SECRET not in response.text
    row = env.rows()[0]
    assert row.owner_id == "user-a" and row.input_audio_key == audio
    assert SECRET not in repr([getattr(row, c.name) for c in Job.__table__.columns])


def test_watermark_key_goes_to_a_short_lived_encrypted_redis_entry(env: Env) -> None:
    job_id = env.post(_embed(env.upload("a", _wav(60)))).json()["id"]
    value, ttl = env.redis.values[entry_name(job_id)]
    assert ttl == 3600 and SECRET.encode() not in value
    data = open_entry(load_settings().secret_key.get_secret_value(), value)
    assert data["watermark_key"] == SECRET and data["text"] == "hello"


def test_repeated_idempotency_key_returns_first_job(env: Env) -> None:
    audio = env.upload("a", _wav(60))
    first = env.post(_embed(audio), key="same")
    second = env.post(_embed(audio), key="same")
    assert first.status_code == 201 and second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert len(env.rows()) == 1 and len(env.queue.calls) == 1
    other_owner = env.post(_embed(env.upload("b", _wav(60))), key="same", user="b")
    assert other_owner.status_code == 201 and other_owner.json()["id"] != first.json()["id"]


def test_unknown_payload_type_is_422(env: Env) -> None:
    response = env.post(_embed(env.upload("a", _wav(60)), payload_type="video"))
    assert response.status_code == 422
    assert env.rows() == [] and env.queue.calls == []


def test_idempotency_key_header_is_required(env: Env) -> None:
    response = env.client.post("/jobs", json=_embed(env.upload("a", _wav(60))), headers=_auth())
    assert response.status_code == 422


def test_key_outside_user_prefix_is_403_and_missing_object_is_404(env: Env) -> None:
    foreign = env.upload("b", _wav(60))
    response = env.post(_embed(foreign))
    assert response.status_code == 403 and response.json()["code"] == "forbidden_key"
    image_foreign = env.upload("b", _png(8, 8))
    image = {
        "payload_type": "image",
        "image_mode": "1bit",
        "image_key": image_foreign,
        "audio_key": env.upload("a", _wav(60)),
        "watermark_key": SECRET,
    }
    assert env.post(image).status_code == 403
    missing = f"{owner_prefix('uploads', 'user-a')}nothing"
    assert env.post(_embed(missing)).status_code == 404
    assert env.rows() == [] and env.queue.calls == []


def test_insufficient_capacity_is_422_with_minimum_duration(env: Env) -> None:
    response = env.post(_embed(env.upload("a", _wav(0.5))))
    body = response.json()
    assert response.status_code == 422 and body["code"] == "insufficient_capacity"
    assert body["min_duration_s"] > body["duration_s"]
    assert "at least" in body["message"] and env.rows() == []


def test_image_job_checks_dimensions_and_capacity(env: Env) -> None:
    audio = env.upload("a", _wav(120))
    ok = {
        "payload_type": "image",
        "image_mode": "1bit",
        "audio_key": audio,
        "image_key": env.upload("a", _png(16, 16)),
        "watermark_key": SECRET,
    }
    assert env.post(ok).status_code == 201
    big = {**ok, "image_key": env.upload("a", _png(65, 8))}
    response = env.post(big, key="k2")
    assert response.status_code == 422 and response.json()["code"] == "image_dimensions_exceeded"
    not_png = {**ok, "image_key": env.upload("a", b"x" * 40)}
    assert env.post(not_png, key="k3").json()["code"] == "unsupported_image_format"


def test_extract_job_is_queued(env: Env) -> None:
    body = {
        "job_type": "extract",
        "payload_type": "text",
        "watermark_key": SECRET,
        "audio_key": env.upload("a", _wav(5)),
    }
    response = env.post(body)
    assert response.status_code == 201
    assert response.json()["job_type"] == "extract" and response.json()["fits"] is None
    assert env.queue.calls[0][0] is JobType.EXTRACT


def test_short_watermark_key_and_unknown_algorithm_are_422(env: Env) -> None:
    audio = env.upload("a", _wav(60))
    assert env.post({**_embed(audio), "watermark_key": "short"}).status_code == 422
    response = env.post(_embed(audio, algorithm="nope"), key="k2")
    assert response.status_code == 422 and response.json()["code"] == "unknown_algorithm"


def test_other_owners_job_is_404_and_list_is_filtered(env: Env) -> None:
    mine = env.post(_embed(env.upload("a", _wav(60)))).json()["id"]
    theirs = env.post(_embed(env.upload("b", _wav(60))), user="b").json()["id"]
    assert env.client.get(f"/jobs/{mine}", headers=_auth("a")).status_code == 200
    forbidden = env.client.get(f"/jobs/{theirs}", headers=_auth("a"))
    assert forbidden.status_code == 404
    assert env.client.get(f"/jobs/{uuid.uuid4()}", headers=_auth("a")).status_code == 404
    listing = env.client.get("/jobs", headers=_auth("a")).json()
    assert [item["id"] for item in listing["items"]] == [mine]


def test_finished_job_has_download_url_and_hashes(env: Env) -> None:
    job_id = env.post(_embed(env.upload("a", _wav(60)))).json()["id"]
    queued = env.client.get(f"/jobs/{job_id}", headers=_auth("a")).json()
    assert queued["download_url"] is None
    with env.factory() as session:
        job = session.get(Job, uuid.UUID(job_id))
        job.status, job.result_key = JobStatus.FINISHED, f"results/user-a/{job_id}.wav"
        job.input_sha256 = job.output_sha256 = HEX64
        job.completed_at = datetime.now(UTC)
        session.commit()
    done = env.client.get(f"/jobs/{job_id}", headers=_auth("a")).json()
    assert done["download_url"] == f"https://store.invalid/results/user-a/{job_id}.wav?exp=900"
    assert done["input_sha256"] == done["output_sha256"] == HEX64


def test_queue_failure_is_503_and_leaves_no_job_or_key(env: Env) -> None:
    env.queue.fail = True
    response = env.post(_embed(env.upload("a", _wav(60))))
    assert response.status_code == 503 and response.json()["code"] == "queue_unavailable"
    assert env.rows() == [] and env.redis.values == {}
    env.queue.fail = False
    assert env.post(_embed(env.upload("a", _wav(60)))).status_code == 201


def test_jobs_require_a_token(env: Env) -> None:
    assert env.client.get("/jobs").status_code == 401
    assert env.client.post("/jobs", json={}).status_code == 401


def _reference_embed(audio_key: str, image_key: str, **extra: object) -> dict:
    return {
        "payload_type": "image",
        "mode": "reference",
        "image_key": image_key,
        "audio_key": audio_key,
        "watermark_key": SECRET,
        **extra,
    }


def _references(env: Env) -> list[Reference]:
    with env.factory() as session:
        return list(session.scalars(sa.select(Reference)))


def test_reference_mode_job_stores_only_the_id_for_the_worker(env: Env) -> None:
    """Req 16.13, 16.14: a large image is accepted and only the Reference_ID is handed on."""
    env.upload("a", b"x" * 100, root="references")
    image = env.upload("a", b"\x89PNG" + b"x" * 200_000, root="references")
    response = env.post(_reference_embed(env.upload("a", _wav(30)), image))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["mode"] == "reference" and body["payload_type"] == "reference"
    (row,) = [r for r in _references(env) if r.image_key == image]
    (value, _) = env.redis.values[entry_name(body["id"])]
    secrets = open_entry(load_settings().secret_key.get_secret_value(), value)
    assert secrets["reference_id"] == row.reference_id and "image_key" not in secrets


def test_reference_mode_rejects_text_foreign_prefix_and_short_audio(env: Env) -> None:
    audio = env.upload("a", _wav(30))
    image = env.upload("a", b"x" * 10, root="references")
    assert (
        env.post(
            {**_reference_embed(audio, image), "payload_type": "text", "text": "hi"}, key="t"
        ).status_code
        == 422
    )
    uploads_image = env.upload("a", b"x" * 10)
    assert env.post(_reference_embed(audio, uploads_image), key="u").status_code == 403
    foreign = env.upload("b", b"x" * 10, root="references")
    assert env.post(_reference_embed(audio, foreign), key="f").status_code == 403
    short = env.post(_reference_embed(env.upload("a", _wav(0.2)), image), key="s")
    assert short.status_code == 422 and short.json()["code"] == "insufficient_capacity"
    assert _references(env) == []


def test_queue_failure_removes_the_reference_record(env: Env) -> None:
    image = env.upload("a", b"x" * 10, root="references")
    env.queue.fail = True
    assert env.post(_reference_embed(env.upload("a", _wav(30)), image)).status_code == 503
    assert _references(env) == [] and env.rows() == []


def test_extract_result_links_stored_image_only_when_verified(env: Env) -> None:
    """Req 16.15, 16.16."""
    image = env.upload("a", b"x" * 10, root="references")
    env.post(_reference_embed(env.upload("a", _wav(30)), image))
    (row,) = _references(env)
    extract = {
        "job_type": "extract",
        "payload_type": "reference",
        "watermark_key": SECRET,
        "audio_key": env.upload("a", _wav(30)),
    }
    job_id = env.post(extract, key="x").json()["id"]

    def finish(status: str) -> dict:
        with env.factory() as session:
            job = session.get(Job, uuid.UUID(job_id))
            job.status = JobStatus.FINISHED
            job.result_meta = {"extract_status": status, "reference_id": row.reference_id}
            session.commit()
        return env.client.get(f"/jobs/{job_id}", headers=_auth("a")).json()

    assert finish("unverified")["download_url"] is None
    assert finish("not_found")["download_url"] is None
    assert finish("verified")["download_url"] == f"https://store.invalid/{image}?exp=900"
