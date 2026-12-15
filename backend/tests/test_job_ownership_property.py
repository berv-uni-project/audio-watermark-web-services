"""Property test for Job ownership filtering.

Feature: watermark-platform-modernisation, Property 27: Job ownership filtering

**Validates: Requirements 3.5**

For any set of Jobs with varying owners and any authenticated user, ``GET /jobs`` returns exactly
the Jobs that user owns, and ``GET /jobs/{id}`` of a Job owned by someone else answers 404.
"""

from __future__ import annotations

import io
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
import sqlalchemy as sa
from api import jobs as jobs_module
from api.app import create_app
from api.models import Base, Job, JobMode, JobStatus, JobType, PayloadKind
from api.settings import load_settings
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from test_app import ENV, FakeVerifier, MemoryRedis, _auth, _ok

OWNERS = ["a", "b", "c", "d"]


@dataclass
class Harness:
    client: TestClient
    factory: sessionmaker[Session]


class _Storage:
    ttl_seconds = 900

    def presign_get(self, key: str, *, expires_in: int | None = None) -> str:
        return f"https://store.invalid/{key}?exp={expires_in}"


@pytest.fixture(scope="module")
def harness() -> Iterator[Harness]:
    with pytest.MonkeyPatch.context() as patch:
        for name, value in {
            **ENV,
            "RATE_LIMIT_ANON_PER_MIN": "100000000",
            "RATE_LIMIT_USER_PER_MIN": "100000000",
        }.items():
            patch.setenv(name, value)
        engine = sa.create_engine(
            "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
        )
        Base.metadata.create_all(engine)
        factory = sessionmaker(engine, expire_on_commit=False)
        app = create_app(
            load_settings(),
            verifier=FakeVerifier(),  # type: ignore[arg-type]
            redis_client=MemoryRedis(),  # type: ignore[arg-type]
            storage=_Storage(),  # type: ignore[arg-type]
            readiness_checks={"database": _ok},
            log_stream=io.StringIO(),
            session_factory=factory,
        )
        yield Harness(TestClient(app), factory)


def _seed(factory: sessionmaker[Session], owners: list[str]) -> list[tuple[str, uuid.UUID]]:
    """Replace all Jobs with one per entry of ``owners``. Returns (owner_id, job id) pairs."""
    rows = [
        Job(
            id=uuid.uuid4(),
            owner_id=f"user-{owner}",
            idempotency_key=f"key-{index}",
            job_type=JobType.EMBED,
            payload_type=PayloadKind.TEXT,
            algorithm_id="ss_v1",
            algorithm_version=1,
            profile="default",
            mode=JobMode.EMBEDDED,
            status=JobStatus.QUEUED,
        )
        for index, owner in enumerate(owners)
    ]
    with factory() as session:
        session.execute(sa.delete(Job))
        session.add_all(rows)
        session.commit()
    return [(row.owner_id, row.id) for row in rows]


# Feature: watermark-platform-modernisation, Property 27: Job ownership filtering
@settings(max_examples=100, deadline=None)
@given(
    owners=st.lists(st.sampled_from(OWNERS), max_size=12),
    caller=st.sampled_from(OWNERS + ["nobody"]),
)
def test_listing_returns_only_own_jobs_and_other_owners_jobs_are_404(
    harness: Harness, owners: list[str], caller: str
) -> None:
    seeded = _seed(harness.factory, owners)
    me = f"user-{caller}"
    mine = {job_id for owner, job_id in seeded if owner == me}
    headers = _auth(caller)

    listing = harness.client.get(
        "/jobs", params={"limit": jobs_module.MAX_PAGE_SIZE}, headers=headers
    )
    assert listing.status_code == 200
    listed = [uuid.UUID(item["id"]) for item in listing.json()["items"]]
    assert len(listed) == len(set(listed))
    assert set(listed) == mine

    for owner, job_id in seeded:
        response = harness.client.get(f"/jobs/{job_id}", headers=headers)
        if owner == me:
            assert response.status_code == 200
            assert response.json()["id"] == str(job_id)
        else:
            assert response.status_code == 404
