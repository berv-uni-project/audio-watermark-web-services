"""Create the jobs and references tables.

Revision ID: 0001
Revises:
Create Date: 2025-01-01 00:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str, *values: str) -> sa.Enum:
    return sa.Enum(
        *values, name=name, native_enum=False, create_constraint=True, length=16,
        validate_strings=True,
    )  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=255), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("job_type", _enum("job_type", "embed", "extract"), nullable=False),
        sa.Column(
            "payload_type", _enum("payload_type", "image", "text", "reference"), nullable=False
        ),
        sa.Column("algorithm_id", sa.String(length=64), nullable=False),
        sa.Column("algorithm_version", sa.Integer(), nullable=False),
        sa.Column("profile", sa.String(length=64), nullable=False),
        sa.Column("mode", _enum("job_mode", "embedded", "reference"), nullable=False),
        sa.Column("audio_format", sa.String(length=32), nullable=True),
        sa.Column(
            "status",
            _enum("job_status", "queued", "started", "finished", "failed"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=1024), nullable=True),
        sa.Column("input_audio_key", sa.String(length=1024), nullable=True),
        sa.Column("payload_key", sa.String(length=1024), nullable=True),
        sa.Column("result_key", sa.String(length=1024), nullable=True),
        sa.Column("input_sha256", sa.String(length=64), nullable=True),
        sa.Column("output_sha256", sa.String(length=64), nullable=True),
        sa.Column("required_bits", sa.Integer(), nullable=True),
        sa.Column("capacity_bits", sa.Integer(), nullable=True),
        sa.Column(
            "result_meta",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_jobs_owner_idempotency"),
    )
    op.create_index(
        "ix_jobs_owner_created", "jobs", ["owner_id", sa.text("created_at DESC")], unique=False
    )
    op.create_index("ix_jobs_status_started", "jobs", ["status", "started_at"], unique=False)

    op.create_table(
        "references",
        sa.Column("id", sa.Uuid(), nullable=False),
        # Unsigned 64-bit Reference_ID, shifted by 2**63 into a signed BIGINT (api.models.UInt64).
        sa.Column("reference_id", sa.BigInteger(), nullable=False),
        sa.Column("owner_id", sa.String(length=255), nullable=False),
        sa.Column("image_key", sa.String(length=1024), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference_id"),
    )


def downgrade() -> None:
    op.drop_table("references")
    op.drop_index("ix_jobs_status_started", table_name="jobs")
    op.drop_index("ix_jobs_owner_created", table_name="jobs")
    op.drop_table("jobs")
