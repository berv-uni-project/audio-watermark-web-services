"""SQLAlchemy 2 models for Jobs and References (Requirements 5.1, 5.2, 13.8, 17.6).

The Watermark_Key is never stored here (Requirements 3.6, 8.12, 17.9). It reaches the Worker
through a short-lived Redis entry, and ``result_meta`` must never hold it.
"""

from __future__ import annotations

# ORM models hold columns only, and TypeDecorator has a deep base-class chain.
# pylint: disable=too-few-public-methods,too-many-ancestors
import enum
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Enum,
    Index,
    Integer,
    String,
    TypeDecorator,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

_INT64_OFFSET = 2**63
_MAX_UINT64 = 2**64 - 1


def _utcnow() -> datetime:
    return datetime.now(UTC)


class JobType(enum.StrEnum):
    """Operation a Job performs."""

    EMBED = "embed"
    EXTRACT = "extract"


class PayloadKind(enum.StrEnum):
    """Payload type of a Job. Values match ``watermark_core.types.PayloadType``."""

    IMAGE = "image"
    TEXT = "text"
    REFERENCE = "reference"


class JobMode(enum.StrEnum):
    """Whether the Payload is embedded directly or by Reference_ID."""

    EMBEDDED = "embedded"
    REFERENCE = "reference"


class JobStatus(enum.StrEnum):
    """Job life cycle. Transitions are compare-and-set updates."""

    QUEUED = "queued"
    STARTED = "started"
    FINISHED = "finished"
    FAILED = "failed"


def _enum_column(enum_class: type[enum.StrEnum], name: str) -> Enum:
    """Store the enum value as a string with a CHECK constraint, not a native database enum."""
    return Enum(
        enum_class,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=16,
        values_callable=lambda members: [member.value for member in members],
        validate_strings=True,
    )


class UInt64(TypeDecorator[int]):
    """Unsigned 64-bit integer kept in a signed BIGINT column.

    Values are shifted by 2**63, so the order of the stored numbers matches the order of the
    Python values and the full 64-bit range of a Reference_ID fits.
    """

    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value: int | None, dialect: Any) -> int | None:
        if value is None:
            return None
        if not 0 <= value <= _MAX_UINT64:
            raise ValueError("value does not fit in an unsigned 64-bit integer")
        return value - _INT64_OFFSET

    def process_literal_param(self, value: int | None, dialect: Any) -> str:
        return "NULL" if value is None else str(self.process_bind_param(value, dialect))

    def process_result_value(self, value: int | None, dialect: Any) -> int | None:
        return None if value is None else value + _INT64_OFFSET


class Base(DeclarativeBase):
    """Declarative base. ``Base.metadata`` is the Alembic target."""


class Job(Base):
    """One embed or extract request and its outcome."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("owner_id", "idempotency_key", name="uq_jobs_owner_idempotency"),
        Index("ix_jobs_status_started", "status", "started_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(255), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    job_type: Mapped[JobType] = mapped_column(_enum_column(JobType, "job_type"), nullable=False)
    payload_type: Mapped[PayloadKind] = mapped_column(
        _enum_column(PayloadKind, "payload_type"), nullable=False
    )
    algorithm_id: Mapped[str] = mapped_column(String(64), nullable=False)
    algorithm_version: Mapped[int] = mapped_column(Integer, nullable=False)
    profile: Mapped[str] = mapped_column(String(64), nullable=False)
    mode: Mapped[JobMode] = mapped_column(_enum_column(JobMode, "job_mode"), nullable=False)
    audio_format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[JobStatus] = mapped_column(
        _enum_column(JobStatus, "job_status"), nullable=False, default=JobStatus.QUEUED
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    input_audio_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    payload_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    result_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    input_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    output_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    required_bits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    capacity_bits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result_meta: Mapped[dict[str, Any] | None] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


#: Newest-first listing of a user's Jobs.
Index("ix_jobs_owner_created", Job.owner_id, Job.created_at.desc())


class Reference(Base):
    """A stored image addressed by a 64-bit Reference_ID (Reference_Mode)."""

    __tablename__ = "references"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    reference_id: Mapped[int] = mapped_column(UInt64, nullable=False, unique=True)
    owner_id: Mapped[str] = mapped_column(String(255), nullable=False)
    image_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
