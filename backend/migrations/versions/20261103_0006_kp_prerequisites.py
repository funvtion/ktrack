"""Add course-scoped knowledge point prerequisite edges.

Parent/child tree edges remain in ``knowledge_points.parent_id``. This table
stores a separate prerequisite graph and protects same-course endpoints,
duplicate edges, and self-edges at the database boundary.

Revision ID: 20261103_0006
Revises: 20261103_0005
Create Date: 2026-11-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261103_0006"
down_revision: str | None = "20261103_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Required as the referenced key for the two same-course composite FKs.
    op.create_unique_constraint(
        "uq_knowledge_points_course_id_id", "knowledge_points", ["course_id", "id"]
    )
    op.create_table(
        "kp_prerequisites",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("knowledge_point_id", sa.Uuid(), nullable=False),
        sa.Column("prerequisite_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "knowledge_point_id <> prerequisite_id",
            name="ck_kp_prerequisites_not_self_prerequisite",
        ),
        sa.ForeignKeyConstraint(
            ["course_id", "knowledge_point_id"],
            ["knowledge_points.course_id", "knowledge_points.id"],
            name="fk_kp_prerequisites_knowledge_point_same_course",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["course_id", "prerequisite_id"],
            ["knowledge_points.course_id", "knowledge_points.id"],
            name="fk_kp_prerequisites_prerequisite_same_course",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "course_id",
            "knowledge_point_id",
            "prerequisite_id",
            name="pk_kp_prerequisites",
        ),
    )
    op.create_index(
        "ix_kp_prerequisites_prerequisite_id",
        "kp_prerequisites",
        ["course_id", "prerequisite_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_kp_prerequisites_prerequisite_id", table_name="kp_prerequisites")
    op.drop_table("kp_prerequisites")
    op.drop_constraint("uq_knowledge_points_course_id_id", "knowledge_points", type_="unique")
