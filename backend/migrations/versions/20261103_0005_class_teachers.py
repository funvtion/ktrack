"""教学班授课关系表 class_teachers（A-R1/A-R2 复审追加，兼容旧 0004）。

旧 0004（course_teachers，已共享/可能已应用）按 owner 回填产生错误授权；
本迁移不动已共享的 0004，追加完成旧结构到新结构的转换：

1. 新建 ``class_teachers(class_id, teacher_id)``（教学班—教师多对多，
   已确认规则 BR-01/02：授课课程由教师所教班级的 ``classes.course_id`` 推导）。
2. 从旧 ``classes.teacher_id`` 一次性回填真实班级教师（ON CONFLICT 幂等）；
   旧库执行 ``upgrade head`` 即完成升级回填，无需额外脚本。
   ``courses.owner_id`` 不参与回填——owner 不能自动成为授课教师。
3. 删除旧 ``course_teachers`` 表：其数据是按 owner 的错误授权，不沿用。

downgrade 建回空 ``course_teachers``（旧结构）并删除 class_teachers；
旧 course_teachers 中的历史数据在 upgrade 时已按新规则弃用，无法恢复。

Revision ID: 20261103_0005
Revises: 20261103_0004
Create Date: 2026-11-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261103_0005"
down_revision: str | None = "20261103_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "class_teachers",
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["class_id"],
            ["classes.id"],
            name="fk_class_teachers_class_id_classes",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["teacher_id"],
            ["users.id"],
            name="fk_class_teachers_teacher_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_class_teachers_created_by_users",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("class_id", "teacher_id", name="pk_class_teachers"),
    )
    op.create_index("ix_class_teachers_teacher_id", "class_teachers", ["teacher_id"], unique=False)
    # 一次性升级回填：旧建班教师迁入授课关系；owner 不参与；幂等。
    op.execute("""
        INSERT INTO class_teachers (class_id, teacher_id, created_by)
        SELECT id, teacher_id, teacher_id FROM classes
        WHERE teacher_id IS NOT NULL
        ON CONFLICT (class_id, teacher_id) DO NOTHING
        """)
    # 旧 course_teachers 为 owner 错误授权，弃用（不迁移其数据）。
    op.drop_index("ix_course_teachers_teacher_id", table_name="course_teachers")
    op.drop_table("course_teachers")


def downgrade() -> None:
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
    op.drop_index("ix_class_teachers_teacher_id", table_name="class_teachers")
    op.drop_table("class_teachers")
