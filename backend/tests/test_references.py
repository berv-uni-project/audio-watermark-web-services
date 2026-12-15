"""Reference_Mode service and ``DELETE /references/{id}`` (Req 16.13 to 16.18)."""

import io
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from api.app import create_app
from api.errors import ApiError
from api.models import Base, Reference
from api.references import (
    create_reference,
    delete_reference,
    new_reference_id,
    purge_expired,
    reference_download_url,
)
from api.settings import load_settings
from api.storage import ObjectInfo, owner_prefix
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from test_app import ENV, FakeVerifier, MemoryRedis, _auth, _ok
from watermark_core.types import ExtractStatus


class FakeStorage:
    ttl_seconds = 900

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def head(self, key: str) -> ObjectInfo | None:
        data = self.objects.get(key)
        return None if data is None else ObjectInfo(len(data), None, None)

    def presign_get(self, key: str, *, expires_in: int | None = None) -> str:
        return f"https://store.invalid/{key}?exp={expires_in}"

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {**ENV, "MAX_REFERENCE_IMAGE_BYTES": "100"}.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def factory() -> sessionmaker[Session]:
    engine = sa.create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


def _stored(storage: FakeStorage, owner: str, size: int = 10) -> str:
    key = f"{owner_prefix('references', owner)}{uuid.uuid4().hex}"
    storage.objects[key] = b"x" * size
    return key


def test_reference_ids_are_64_bit_and_vary() -> None:
    values = {new_reference_id().value for _ in range(50)}
    assert len(values) > 1 and all(0 <= v < 2**64 for v in values)


def test_create_checks_prefix_existence_and_size(env, factory) -> None:  # noqa: ANN001
    settings, storage = load_settings(), FakeStorage()
    with factory() as session:
        other = _stored(storage, "someone-else")
        with pytest.raises(ApiError) as exc:
            create_reference(session, storage, settings, "me", other)  # type: ignore[arg-type]
        assert exc.value.status_code == 403
        missing = f"{owner_prefix('references', 'me')}nothing"
        with pytest.raises(ApiError) as exc:
            create_reference(session, storage, settings, "me", missing)  # type: ignore[arg-type]
        assert exc.value.status_code == 404
        big = _stored(storage, "me", size=101)
        with pytest.raises(ApiError) as exc:
            create_reference(session, storage, settings, "me", big)  # type: ignore[arg-type]
        assert exc.value.status_code == 413


def test_download_url_only_when_verified_and_owner_and_live(env, factory) -> None:  # noqa: ANN001
    settings, storage = load_settings(), FakeStorage()
    now = datetime.now(UTC)
    with factory() as session:
        key = _stored(storage, "me")
        row = create_reference(session, storage, settings, "me", key, now=now)  # type: ignore[arg-type]
        assert row.expires_at == now + timedelta(days=365)

        def url(status: ExtractStatus, owner: str = "me", at: datetime = now) -> str | None:
            return reference_download_url(
                session,
                storage,
                owner,
                status,
                row.reference_id,
                now=at,  # type: ignore[arg-type]
            )

        assert url(ExtractStatus.VERIFIED) == f"https://store.invalid/{key}?exp=None"
        assert url(ExtractStatus.UNVERIFIED) is None
        assert url(ExtractStatus.NOT_FOUND) is None
        assert url(ExtractStatus.VERIFIED, owner="you") is None
        assert url(ExtractStatus.VERIFIED, at=now + timedelta(days=366)) is None


def test_delete_removes_object_and_row_for_owner_only(env, factory) -> None:  # noqa: ANN001
    settings, storage = load_settings(), FakeStorage()
    with factory() as session:
        key = _stored(storage, "me")
        row = create_reference(session, storage, settings, "me", key)  # type: ignore[arg-type]
        with pytest.raises(ApiError) as exc:
            delete_reference(session, storage, "you", row.id)  # type: ignore[arg-type]
        assert exc.value.status_code == 404 and key in storage.objects
        delete_reference(session, storage, "me", row.id)  # type: ignore[arg-type]
        assert key not in storage.objects
        assert session.get(Reference, row.id) is None


def test_purge_expired_deletes_only_expired(env, factory) -> None:  # noqa: ANN001
    settings, storage = load_settings(), FakeStorage()
    now = datetime.now(UTC)
    with factory() as session:
        old = create_reference(
            session,
            storage,
            settings,
            "me",
            _stored(storage, "me"),
            now=now - timedelta(days=400),  # type: ignore[arg-type]
        )
        fresh = create_reference(session, storage, settings, "me", _stored(storage, "me"))  # type: ignore[arg-type]
        assert purge_expired(session, storage, now=now) == 1  # type: ignore[arg-type]
        assert session.get(Reference, old.id) is None
        assert session.get(Reference, fresh.id) is not None


def test_delete_endpoint(env, factory) -> None:  # noqa: ANN001
    settings, storage = load_settings(), FakeStorage()
    with factory() as session:
        row = create_reference(
            session,
            storage,
            settings,
            "user-user-1",
            _stored(storage, "user-user-1"),  # type: ignore[arg-type]
        )
        ref_uuid = row.id
    app = create_app(
        settings,
        verifier=FakeVerifier(),  # type: ignore[arg-type]
        redis_client=MemoryRedis(),  # type: ignore[arg-type]
        storage=storage,  # type: ignore[arg-type]
        readiness_checks={"database": _ok},
        log_stream=io.StringIO(),
        session_factory=factory,
    )
    client = TestClient(app)
    assert client.delete(f"/references/{ref_uuid}").status_code == 401
    assert client.delete(f"/references/{ref_uuid}", headers=_auth("user-2")).status_code == 404
    assert client.delete(f"/references/{ref_uuid}", headers=_auth("user-1")).status_code == 204
    assert client.delete(f"/references/{ref_uuid}", headers=_auth("user-1")).status_code == 404
