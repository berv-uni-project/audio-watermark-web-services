"""Property test: a Reference_Mode image is downloadable only after a verified extraction.

Feature: watermark-platform-modernisation, Property 24: Reference download is gated on verified
status
"""

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from api.jobs import to_response
from api.models import Base, Job, JobMode, JobStatus, JobType, PayloadKind, Reference
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from watermark_core.types import ExtractStatus

OWNER = "user-1"
IMAGE_KEY = f"references/{OWNER}/stored.png"


class FakeStorage:
    ttl_seconds = 900

    def presign_get(self, key: str, *, expires_in: int | None = None) -> str:
        return f"https://store.invalid/{key}?exp={expires_in}"


def _factory() -> sessionmaker:
    engine = sa.create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


_FACTORY = _factory()


def _job(result_meta: dict) -> Job:
    return Job(
        id=uuid.uuid4(),
        owner_id=OWNER,
        idempotency_key="k",
        job_type=JobType.EXTRACT,
        payload_type=PayloadKind.REFERENCE,
        algorithm_id="ss_v1",
        algorithm_version=1,
        profile="default",
        mode=JobMode.REFERENCE,
        status=JobStatus.FINISHED,
        created_at=datetime.now(UTC),
        result_meta=result_meta,
    )


# Feature: watermark-platform-modernisation, Property 24: Reference download is gated on verified
# status
# **Validates: Requirements 16.15, 16.16**
@settings(max_examples=100, deadline=None)
@given(
    status=st.sampled_from(list(ExtractStatus)),
    reference_id=st.integers(min_value=0, max_value=2**64 - 1),
)
def test_reference_download_url_iff_verified(status: ExtractStatus, reference_id: int) -> None:
    with _FACTORY() as session:
        session.add(Reference(reference_id=reference_id, owner_id=OWNER, image_key=IMAGE_KEY))
        session.commit()
        try:
            job = _job({"reference_id": reference_id, "extract_status": status.value})
            response = to_response(job, "/jobs/x", FakeStorage(), 900, session)  # type: ignore[arg-type]
        finally:
            session.query(Reference).delete()
            session.commit()
    if status is ExtractStatus.VERIFIED:
        assert response.download_url == f"https://store.invalid/{IMAGE_KEY}?exp=900"
    else:
        assert response.download_url is None
