"""Job and Reference models and the initial Alembic migration (Req 5.1, 5.2, 13.8, 17.6).

The migration runs against SQLite, so the checks cover structure and the model/migration match,
not PostgreSQL-specific behaviour.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from api.models import Base, Job, JobMode, JobStatus, JobType, PayloadKind, Reference
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy.orm import Session

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def migrated_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(BACKEND / "alembic.ini"))
    command.upgrade(config, "head")
    return url


def _job(**overrides: object) -> Job:
    values: dict[str, object] = {
        "owner_id": "auth0|u1",
        "idempotency_key": "k1",
        "job_type": JobType.EMBED,
        "payload_type": PayloadKind.TEXT,
        "algorithm_id": "ss-v1",
        "algorithm_version": 1,
        "profile": "standard",
        "mode": JobMode.EMBEDDED,
    }
    values.update(overrides)
    return Job(**values)


def test_no_watermark_key_column() -> None:
    for table in Base.metadata.tables.values():
        assert not [name for name in table.columns.keys() if "watermark" in name]


def test_migration_matches_models(migrated_url: str) -> None:
    engine = sa.create_engine(migrated_url)
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert diff == []


def test_migration_creates_indexes_and_unique_constraint(migrated_url: str) -> None:
    inspector = sa.inspect(sa.create_engine(migrated_url))
    indexes = {i["name"]: i["column_names"] for i in inspector.get_indexes("jobs")}
    assert indexes["ix_jobs_status_started"] == ["status", "started_at"]
    assert "ix_jobs_owner_created" in indexes
    uniques = inspector.get_unique_constraints("jobs")
    assert [u["column_names"] for u in uniques] == [["owner_id", "idempotency_key"]]


def test_downgrade_removes_tables(migrated_url: str) -> None:
    command.downgrade(Config(str(BACKEND / "alembic.ini")), "base")
    tables = set(sa.inspect(sa.create_engine(migrated_url)).get_table_names())
    assert not tables & {"jobs", "references"}


def test_idempotency_key_is_unique_per_owner(migrated_url: str) -> None:
    engine = sa.create_engine(migrated_url)
    with Session(engine) as session:
        session.add_all([_job(), _job(owner_id="auth0|u2")])
        session.commit()
        session.add(_job())
        with pytest.raises(sa.exc.IntegrityError):
            session.commit()


def test_job_defaults_and_invalid_status(migrated_url: str) -> None:
    engine = sa.create_engine(migrated_url)
    with Session(engine) as session:
        job = _job()
        session.add(job)
        session.commit()
        assert job.status is JobStatus.QUEUED
        assert job.created_at is not None
    with engine.begin() as connection, pytest.raises(sa.exc.IntegrityError):
        connection.execute(sa.text("UPDATE jobs SET status = 'bogus'"))


@given(st.integers(min_value=0, max_value=2**64 - 1))
def test_reference_id_round_trips_full_64_bit_range(reference_id: int) -> None:
    engine = sa.create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        row = Reference(reference_id=reference_id, owner_id="u", image_key="refs/u/x.png")
        session.add(row)
        session.commit()
        session.expire_all()
        assert session.scalars(sa.select(Reference.reference_id)).one() == reference_id


def test_reference_id_must_be_unique_and_in_range(migrated_url: str) -> None:
    engine = sa.create_engine(migrated_url)
    with Session(engine) as session:
        session.add(Reference(reference_id=5, owner_id="u", image_key="a"))
        session.commit()
        session.add(Reference(reference_id=5, owner_id="u", image_key="b"))
        with pytest.raises(sa.exc.IntegrityError):
            session.commit()
        session.rollback()
        session.add(Reference(reference_id=2**64, owner_id="u", image_key="c"))
        with pytest.raises(sa.exc.StatementError):
            session.commit()
