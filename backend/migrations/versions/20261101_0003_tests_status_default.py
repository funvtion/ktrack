"""统一 tests.status 的 server_default，与 ORM 声明一致（PG 保存试卷修复）。

0002 建列时未带 server_default，而 models.py 声明 server_default="draft"；
SQLite create_all 直接用 ORM 建表掩盖了差异，真实 PostgreSQL 下 Test 未赋
status 时 NOT NULL 约束报错（全量测试 D-01）。本 revision 只追加数据库默认值，
不修改已应用的 0001/0002。

Revision ID: 20261101_0003
Revises: 20261026_0002
Create Date: 2026-11-01
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261101_0003"
down_revision: str | None = "20261026_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "tests",
        "status",
        server_default=sa.text("'draft'"),
        existing_type=sa.String(length=20),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "tests",
        "status",
        server_default=None,
        existing_type=sa.String(length=20),
        existing_nullable=False,
    )
