"""M4 official submissions and persisted BKT events.

Revision ID: 20261123_0008
Revises: 20261123_0007
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261123_0008"
down_revision: str | None = "20261123_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "bkt_parameter_versions",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column(
            "effective_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "version >= 1", name=op.f("ck_bkt_parameter_versions_bkt_parameter_version_positive")
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_bkt_parameter_versions_course_id_courses"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bkt_parameter_versions")),
        sa.UniqueConstraint("course_id", "version", name="uq_bkt_parameter_course_version"),
    )
    op.create_table(
        "official_attempts",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("digest_version", sa.String(length=16), nullable=False),
        sa.Column("request_digest", sa.String(length=64), nullable=False),
        sa.Column("total_score", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "submitted_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "total_score >= 0", name=op.f("ck_official_attempts_official_attempt_score_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["publication_id"],
            ["publications.id"],
            name=op.f("fk_official_attempts_publication_id_publications"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_official_attempts_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_official_attempts")),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_official_attempt_user_key"),
        sa.UniqueConstraint(
            "user_id", "publication_id", name="uq_official_attempt_user_publication"
        ),
    )
    op.create_index(
        "ix_official_attempt_user_submitted",
        "official_attempts",
        ["user_id", "submitted_at", "id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_official_attempts_publication_id"),
        "official_attempts",
        ["publication_id"],
        unique=False,
    )
    op.create_table(
        "official_attempt_items",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("publication_item_id", sa.Uuid(), nullable=False),
        sa.Column("answer", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("score", sa.Numeric(precision=8, scale=2), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "status IN ('correct', 'incorrect', 'unanswered')",
            name=op.f("ck_official_attempt_items_official_item_status"),
        ),
        sa.CheckConstraint(
            "score >= 0", name=op.f("ck_official_attempt_items_official_item_score_nonnegative")
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["official_attempts.id"],
            name=op.f("fk_official_attempt_items_attempt_id_official_attempts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["publication_item_id"],
            ["publication_items.id"],
            name=op.f("fk_official_attempt_items_publication_item_id_publication_items"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_official_attempt_items")),
        sa.UniqueConstraint("attempt_id", "publication_item_id", name="uq_official_attempt_item"),
    )
    op.create_index(
        op.f("ix_official_attempt_items_publication_item_id"),
        "official_attempt_items",
        ["publication_item_id"],
        unique=False,
    )
    op.create_table(
        "bkt_events",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_point_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_item_id", sa.Uuid(), nullable=False),
        sa.Column("parameter_version_id", sa.Uuid(), nullable=False),
        sa.Column("event_seq", sa.BigInteger(), nullable=False),
        sa.Column("algorithm_version", sa.String(length=32), nullable=False),
        sa.Column("correct", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "event_seq >= 1", name=op.f("ck_bkt_events_bkt_event_sequence_positive")
        ),
        sa.ForeignKeyConstraint(
            ["attempt_item_id"],
            ["official_attempt_items.id"],
            name=op.f("fk_bkt_events_attempt_item_id_official_attempt_items"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name=op.f("fk_bkt_events_course_id_courses"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_point_id"],
            ["knowledge_points.id"],
            name=op.f("fk_bkt_events_knowledge_point_id_knowledge_points"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["parameter_version_id"],
            ["bkt_parameter_versions.id"],
            name=op.f("fk_bkt_events_parameter_version_id_bkt_parameter_versions"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_bkt_events_user_id_users"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bkt_events")),
        sa.UniqueConstraint("attempt_item_id", name="uq_bkt_event_attempt_item"),
        sa.UniqueConstraint(
            "user_id", "knowledge_point_id", "event_seq", name="uq_bkt_event_sequence"
        ),
    )
    op.create_index(
        "ix_bkt_event_course_user", "bkt_events", ["course_id", "user_id"], unique=False
    )
    op.create_index(
        op.f("ix_bkt_events_knowledge_point_id"), "bkt_events", ["knowledge_point_id"], unique=False
    )
    op.create_index(
        op.f("ix_bkt_events_parameter_version_id"),
        "bkt_events",
        ["parameter_version_id"],
        unique=False,
    )
    op.create_table(
        "official_mastery_snapshots",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("mastery", sa.Numeric(precision=8, scale=7), nullable=False),
        sa.CheckConstraint(
            "mastery BETWEEN 0 AND 1",
            name=op.f("ck_official_mastery_snapshots_official_mastery_probability"),
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["bkt_events.id"],
            name=op.f("fk_official_mastery_snapshots_event_id_bkt_events"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("event_id", name=op.f("pk_official_mastery_snapshots")),
    )
    # ### end Alembic commands ###


def downgrade() -> None:
    op.drop_table("official_mastery_snapshots")
    op.drop_index(op.f("ix_bkt_events_parameter_version_id"), table_name="bkt_events")
    op.drop_index(op.f("ix_bkt_events_knowledge_point_id"), table_name="bkt_events")
    op.drop_index("ix_bkt_event_course_user", table_name="bkt_events")
    op.drop_table("bkt_events")
    op.drop_index(
        op.f("ix_official_attempt_items_publication_item_id"), table_name="official_attempt_items"
    )
    op.drop_table("official_attempt_items")
    op.drop_index(op.f("ix_official_attempts_publication_id"), table_name="official_attempts")
    op.drop_index("ix_official_attempt_user_submitted", table_name="official_attempts")
    op.drop_table("official_attempts")
    op.drop_table("bkt_parameter_versions")
    # ### end Alembic commands ###
