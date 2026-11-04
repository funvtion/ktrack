"""新增教学班授课关系表 class_teachers（A 授课权限基础批次，MR #10 评审 A-01 修正）。

已确认规则 BR-01/02：教学班与教师多对多，授课课程由教师所教班级的
``classes.course_id`` 推导。课程级关联（初版 course_teachers）不符合该规则，
本 revision（revision 号保持 20261103_0004，未合入 master，按评审重做）改为
班级级关联：一个教学班可有多位授课教师，一位教师可授多个班级。

``courses.owner_id`` 只表示管理归属，``classes.teacher_id`` 是建班初始记录，
均不替代授课证明；本表是课程授课权限的唯一判定依据。复合主键
(class_id, teacher_id) 天然防重复关联。旧数据由一次性回填脚本从
``classes.teacher_id`` 迁入（``services/permissions.py::backfill_class_teachers``），
演示数据由 seed 固定插入。

Revision ID: 20261103_0004
Revises: 20261101_0003
Create Date: 2026-11-04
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


def downgrade() -> None:
    op.drop_index("ix_class_teachers_teacher_id", table_name="class_teachers")
    op.drop_table("class_teachers")
