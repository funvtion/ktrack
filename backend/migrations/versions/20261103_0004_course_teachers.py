"""新增课程授课关系表 course_teachers（A 授课权限基础批次）。

多教师授课关联：一课可有多位授课教师、一位教师可授多门课。
``courses.owner_id`` 只表示管理归属，不能替代授课证明；本表是课程
授课权限的唯一判定依据。复合主键 (course_id, teacher_id) 天然防重复
关联；旧数据由幂等 seed 回填（每个课程的 owner 自动获得授课关系）。

Revision ID: 20261103_0004
Revises: 20261101_0003
Create Date: 2026-11-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261103_0004"
down_revision: str | None = "20261101_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "course_teachers",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["course_id"],
            ["courses.id"],
            name="fk_course_teachers_course_id_courses",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["teacher_id"],
            ["users.id"],
            name="fk_course_teachers_teacher_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_course_teachers_created_by_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("course_id", "teacher_id", name="pk_course_teachers"),
    )
    op.create_index(
        "ix_course_teachers_teacher_id", "course_teachers", ["teacher_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_course_teachers_teacher_id", table_name="course_teachers")
    op.drop_table("course_teachers")
