"""``run_embed`` and ``run_extract`` processing (Requirements 5.3 to 5.6, 5.13, 5.15, 8.4, 8.11,
16.8). Real core library, in-memory SQLite, storage and Redis."""

from __future__ import annotations

import struct
import uuid
import zlib

import numpy as np
import pytest
import sqlalchemy as sa
from api.job_secrets import entry_name, seal_entry
from api.models import Base, Job, JobMode, JobStatus, JobType, PayloadKind
from api.settings import load_settings
from api.storage import ObjectNotFound, StorageUnavailable, owner_prefix
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from watermark_core.errors import InvalidPayload
from watermark_core.formats import WavHandler, default_registry
from watermark_core.registry import default_algorithm_registry
from watermark_core.types import AudioBuffer, Image, ImageMode, SourceParams
from worker.png_codec import decode_png, encode_png
from worker.processing import (
    MAX_RETRIES,
    Outcome,
    TransientError,
    WorkerContext,
    backoff_seconds,
    process_job,
    result_key,
    sha256_hex,
)

SECRET = "unit-test-secret-" + "x" * 32
WM_KEY = "correct horse battery"
OWNER = "auth0|user-1"


class MemStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.puts: list[str] = []
        self.fail_put = False

    def fetch(self, key: str, max_bytes: int) -> bytes:
        if key not in self.objects:
            raise ObjectNotFound(key)
        if len(self.objects[key]) > max_bytes:
            raise ValueError("too large")
        return self.objects[key]

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        if self.fail_put:
            raise StorageUnavailable("down")
        self.puts.append(key)
        self.objects[key] = data


class MemRedis:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def get(self, name: str) -> bytes | None:
        return self.data.get(name)

    def delete(self, name: str) -> None:
        self.data.pop(name, None)


class Env:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for name, value in {
            "DATABASE_URL": "postgresql://u:p@localhost/db",
            "REDIS_URL": "redis://localhost:6379/0",
            "SECRET_KEY": SECRET,
            "TOKEN_ISSUER": "https://tenant.example/",
            "TOKEN_AUDIENCE": "api",
            "TOKEN_JWKS_URL": "https://tenant.example/.well-known/jwks.json",
            "S3_BUCKET": "bucket",
        }.items():
            monkeypatch.setenv(name, value)
        engine = sa.create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(engine)
        self.factory = sessionmaker(engine, expire_on_commit=False)
        self.storage = MemStorage()
        self.redis = MemRedis()
        self.ctx = WorkerContext(
            settings=load_settings(),
            session_factory=self.factory,
            storage=self.storage,  # type: ignore[arg-type]
            redis=self.redis,
            formats=default_registry(),
            algorithms=default_algorithm_registry(),
        )

    def audio(self, name: str, seconds: float, rate: int = 8000) -> str:
        rng = np.random.default_rng(7)
        samples = rng.normal(0, 0.1, (1, int(seconds * rate)))
        data = WavHandler().encode(AudioBuffer(samples, rate, SourceParams(16, "PCM_16")))
        key = f"{owner_prefix('uploads', OWNER)}{name}.wav"
        self.storage.objects[key] = data
        return key

    def job(self, job_type: JobType, audio_key: str, entry: dict, **kw: object) -> Job:
        fields: dict = {
            "id": uuid.uuid4(),
            "owner_id": OWNER,
            "idempotency_key": str(uuid.uuid4()),
            "job_type": job_type,
            "payload_type": PayloadKind.TEXT,
            "algorithm_id": "ss-v1",
            "algorithm_version": 1,
            "profile": "light",
            "mode": JobMode.EMBEDDED,
            "status": JobStatus.QUEUED,
            "input_audio_key": audio_key,
        }
        fields.update(kw)
        job = Job(**fields)
        with self.factory() as session:
            session.add(job)
            session.commit()
        sealed = {"watermark_key": WM_KEY, "strength": 0.3, **entry}
        self.redis.data[entry_name(job.id)] = seal_entry(SECRET, sealed)
        return job

    def get(self, job: Job) -> Job:
        with self.factory() as session:
            return session.get(Job, job.id)

    def run(self, job: Job, **kw: object) -> Outcome:
        return process_job(self.ctx, job.job_type, str(job.id), OWNER, **kw)  # type: ignore[arg-type]


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Env:
    return Env(monkeypatch)


def test_embed_then_extract_round_trip_with_hashes_and_metadata(env: Env) -> None:
    """**Validates: Requirements 5.13, 8.4, 8.11**"""
    audio = env.audio("a", 60)
    embed = env.job(JobType.EMBED, audio, {"text": "héllo"})
    assert env.run(embed) is Outcome.FINISHED
    done = env.get(embed)
    assert done.status is JobStatus.FINISHED
    assert done.result_key == result_key(OWNER, embed.id, ".wav")
    assert done.result_key.startswith(owner_prefix("results", OWNER))
    output = env.storage.objects[done.result_key]
    assert done.output_sha256 == sha256_hex(output)
    assert done.input_sha256 == sha256_hex(env.storage.objects[audio])
    assert 0 < done.required_bits <= done.capacity_bits
    assert entry_name(embed.id) not in env.redis.data

    marked = f"{owner_prefix('uploads', OWNER)}marked.wav"
    env.storage.objects[marked] = output
    extract = env.job(JobType.EXTRACT, marked, {})
    assert env.run(extract) is Outcome.FINISHED
    meta = env.get(extract).result_meta
    assert meta["extract_status"] == "verified"
    assert meta["text"] == "héllo"
    assert meta["payload_type"] == "text"
    assert meta["ber_estimate"] is not None and meta["corrected_symbols"] is not None
    assert WM_KEY not in str(meta)


def test_reference_payload_is_stored_as_integer_in_result(env: Env) -> None:
    audio = env.audio("a", 60)
    embed = env.job(
        JobType.EMBED,
        audio,
        {"reference_id": 2**64 - 5},
        payload_type=PayloadKind.REFERENCE,
        mode=JobMode.REFERENCE,
    )
    assert env.run(embed) is Outcome.FINISHED
    marked = f"{owner_prefix('uploads', OWNER)}m.wav"
    env.storage.objects[marked] = env.storage.objects[env.get(embed).result_key]
    extract = env.job(JobType.EXTRACT, marked, {}, payload_type=PayloadKind.REFERENCE)
    env.run(extract)
    assert env.get(extract).result_meta["reference_id"] == 2**64 - 5


def test_wrong_key_does_not_verify(env: Env) -> None:
    """**Validates: Requirements 8.4**"""
    embed = env.job(JobType.EMBED, env.audio("a", 60), {"text": "secret text"})
    env.run(embed)
    marked = f"{owner_prefix('uploads', OWNER)}m.wav"
    env.storage.objects[marked] = env.storage.objects[env.get(embed).result_key]
    extract = env.job(JobType.EXTRACT, marked, {})
    other = {"watermark_key": "another key!", "strength": 0.3}
    env.redis.data[entry_name(extract.id)] = seal_entry(SECRET, other)
    env.run(extract)
    assert env.get(extract).result_meta["extract_status"] != "verified"


def test_repeated_execution_yields_one_result_and_status(env: Env) -> None:
    """**Validates: Requirements 5.13, 5.15**"""
    embed = env.job(JobType.EMBED, env.audio("a", 60), {"text": "once"})
    assert env.run(embed) is Outcome.FINISHED
    first = env.get(embed)
    assert env.run(embed) is Outcome.SKIPPED
    assert env.run(embed) is Outcome.SKIPPED
    again = env.get(embed)
    assert (again.status, again.completed_at, again.output_sha256) == (
        first.status,
        first.completed_at,
        first.output_sha256,
    )
    assert env.storage.puts == [first.result_key]


def test_redelivery_of_a_started_job_resumes_and_reads_the_entry_again(env: Env) -> None:
    """**Validates: Requirements 5.13, 5.15**"""
    embed = env.job(JobType.EMBED, env.audio("a", 60), {"text": "again"})
    with env.factory() as session:
        session.get(Job, embed.id).status = JobStatus.STARTED
        session.commit()
    assert env.run(embed) is Outcome.FINISHED
    assert env.get(embed).status is JobStatus.FINISHED


def test_key_entry_survives_a_transient_failure(env: Env) -> None:
    """**Validates: Requirements 5.6, 5.15**"""
    embed = env.job(JobType.EMBED, env.audio("a", 60), {"text": "retry"})
    env.storage.fail_put = True
    with pytest.raises(TransientError):
        env.run(embed)
    assert env.get(embed).status is JobStatus.STARTED
    assert entry_name(embed.id) in env.redis.data
    env.storage.fail_put = False
    assert env.run(embed, final_attempt=True) is Outcome.FINISHED


def test_transient_failure_on_the_final_attempt_fails_the_job(env: Env) -> None:
    """**Validates: Requirements 5.6**"""
    embed = env.job(JobType.EMBED, env.audio("a", 60), {"text": "down"})
    env.storage.fail_put = True
    assert env.run(embed, final_attempt=True) is Outcome.FAILED
    failed = env.get(embed)
    assert (failed.status, failed.error_code) == (JobStatus.FAILED, "service_unavailable")
    assert entry_name(embed.id) not in env.redis.data


def test_insufficient_capacity_on_decoded_audio_is_a_typed_failure(env: Env) -> None:
    """**Validates: Requirements 5.3, 5.4, 16.8**"""
    embed = env.job(JobType.EMBED, env.audio("short", 0.5), {"text": "too long for half a second"})
    assert env.run(embed) is Outcome.FAILED
    failed = env.get(embed)
    assert failed.error_code == "insufficient_capacity"
    assert "seconds" in failed.error_message
    assert failed.result_key is None
    assert entry_name(embed.id) not in env.redis.data


def test_unexpected_error_is_logged_with_trace_but_not_exposed(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    """**Validates: Requirements 5.3, 5.5**"""
    broken = f"{owner_prefix('uploads', OWNER)}bad.wav"
    env.storage.objects[broken] = b"RIFF\x00\x00\x00\x00WAVEnonsense"
    embed = env.job(JobType.EMBED, broken, {"text": "x"})
    with caplog.at_level("WARNING", logger="worker.processing"):
        assert env.run(embed) is Outcome.FAILED
    failed = env.get(embed)
    assert failed.error_code and "Traceback" not in (failed.error_message or "")
    assert any(record.exc_info for record in caplog.records)


def test_missing_input_and_missing_key_entry_fail_with_codes(env: Env) -> None:
    gone = env.job(JobType.EMBED, "uploads/none.wav", {"text": "x"})
    env.run(gone)
    assert env.get(gone).error_code == "input_not_found"
    lost = env.job(JobType.EMBED, env.audio("a", 60), {"text": "x"})
    del env.redis.data[entry_name(lost.id)]
    env.run(lost)
    assert env.get(lost).error_code == "key_unavailable"


def test_task_for_another_owner_or_type_is_ignored(env: Env) -> None:
    embed = env.job(JobType.EMBED, env.audio("a", 60), {"text": "x"})
    assert process_job(env.ctx, JobType.EMBED, str(embed.id), "someone-else") is Outcome.IGNORED
    assert process_job(env.ctx, JobType.EXTRACT, str(embed.id), OWNER) is Outcome.IGNORED
    assert process_job(env.ctx, JobType.EMBED, "not-a-uuid", OWNER) is Outcome.IGNORED
    assert env.get(embed).status is JobStatus.QUEUED


@given(st.integers(min_value=0, max_value=50))
@settings(max_examples=100)
def test_backoff_is_exponential_and_capped(retries: int) -> None:
    """**Validates: Requirements 5.6**"""
    assert backoff_seconds(retries) <= backoff_seconds(retries + 1)
    assert backoff_seconds(0) < backoff_seconds(MAX_RETRIES)
    assert backoff_seconds(retries) <= 300


@given(st.integers(1, 20), st.integers(1, 20), st.sampled_from(list(ImageMode)), st.randoms())
@settings(max_examples=100)
def test_png_round_trip(width: int, height: int, mode: ImageMode, rnd) -> None:
    levels = 2 if mode is ImageMode.BINARY else 4 if mode is ImageMode.PALETTE else 256
    pixels = bytes(rnd.randrange(levels) for _ in range(width * height))
    colours = tuple((i * 10, i * 20 % 256, 255 - i) for i in range(4))
    palette = colours if mode is ImageMode.PALETTE else ()
    image = Image(width, height, mode, pixels, palette)
    back = decode_png(encode_png(image), mode)
    if mode is ImageMode.BINARY:
        assert back.pixels == pixels
    else:
        assert back == image


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def test_png_with_sub_byte_grey_samples_and_filters_is_read() -> None:
    """A 2-bit grey PNG with the Sub filter: the reader must unpack and unfilter it."""
    header = struct.pack(">IIBBBBB", 4, 1, 2, 0, 0, 0, 0)
    row = bytes([1, 0b00_01_10_11])  # filter Sub, samples 0 1 2 3 (first byte is unchanged)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(row))
        + _chunk(b"IEND", b"")
    )
    image = decode_png(png, ImageMode.GRAY8)
    assert image.pixels == bytes([0, 85, 170, 255])


def test_corrupt_png_is_a_typed_error() -> None:
    with pytest.raises(InvalidPayload):
        decode_png(b"not a png", ImageMode.GRAY8)
