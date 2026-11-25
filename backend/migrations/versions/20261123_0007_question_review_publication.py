"""M4 题库审核、组卷草稿与不可变发布（A 侧迁移）。

新增 7 张表：

- ``question_change_requests``：教师提交的题库变更申请（create/update/delete/
  set_status/import_batch），管理员审核后才写正式题。
- ``question_versions``：题目内容版本快照，正式写入口逐次追加。
- ``test_drafts`` / ``test_draft_items``：组卷草稿；草稿项持久化完整基准内容，
  供差异展示与发布前比对。
- ``publications`` / ``publication_items`` / ``publication_targets``：不可变发布
  快照与目标班；一次发布对应一个 publication 与多个目标班。

旧 ``tests`` / ``test_questions`` / ``attempts`` / ``mastery_snapshots`` 结构不改。

Revision ID: 20261123_0007
Revises: 20261103_0006
Create Date: 2026-11-23
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261123_0007"
down_revision: str | None = "20261103_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_QUESTION_TYPE_CHECK = (
    "question_type IN ('single_choice', 'multiple_choice', 'true_false', 'fill_blank')"
)


def upgrade() -> None:
    op.create_table(
        "question_change_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("request_type", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("target_question_id", sa.Uuid(), nullable=True),
        sa.Column("base_version_no", sa.Integer(), nullable=True),
        sa.Column("base_content_hash", sa.String(length=64), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("result_question_id", sa.Uuid(), nullable=True),
        sa.Column("reviewer_id", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reject_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "request_type IN ('create', 'update', 'delete', 'set_status', 'import_batch')",
            name="ck_question_change_requests_request_type_allowed",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'withdrawn')",
            name="ck_question_change_requests_status_allowed",
        ),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requester_id"], ["users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["target_question_id"], ["questions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["result_question_id"], ["questions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_question_change_requests_course_id", "question_change_requests", ["course_id"]
    )
    op.create_index(
        "ix_question_change_requests_requester_id", "question_change_requests", ["requester_id"]
    )
    op.create_index(
        "ix_question_change_requests_course_status",
        "question_change_requests",
        ["course_id", "status", "created_at"],
    )

    op.create_table(
        "question_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("question_type", sa.String(length=24), nullable=False),
        sa.Column("stem", sa.Text(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("correct_answer", sa.JSON(), nullable=False),
        sa.Column("difficulty", sa.SmallInteger(), nullable=False),
        sa.Column("knowledge_point_id", sa.Uuid(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("changed_fields", sa.JSON(), nullable=False),
        sa.Column("source_request_id", sa.Uuid(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "difficulty BETWEEN 1 AND 5",
            name="ck_question_versions_difficulty_range",
        ),
        sa.CheckConstraint(_QUESTION_TYPE_CHECK, name="ck_question_versions_type_allowed"),
        sa.ForeignKeyConstraint(["question_id"], ["questions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["knowledge_point_id"], ["knowledge_points.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["source_request_id"], ["question_change_requests.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("question_id", "version_no", name="uq_question_versions_version_no"),
    )
    op.create_index("ix_question_versions_question_id", "question_versions", ["question_id"])
    op.create_index(
        "ix_question_versions_knowledge_point_id", "question_versions", ["knowledge_point_id"]
    )
    op.create_index("ix_question_versions_course_id", "question_versions", ["course_id"])

    op.create_table(
        "test_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("quota_spec", sa.JSON(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name="ck_test_drafts_status_allowed",
        ),
        sa.CheckConstraint("revision >= 0", name="ck_test_drafts_revision_non_negative"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_test_drafts_course_id", "test_drafts", ["course_id"])
    op.create_index("ix_test_drafts_owner_id", "test_drafts", ["owner_id"])
    op.create_index(
        "ix_test_drafts_course_status", "test_drafts", ["course_id", "status", "created_at"]
    )

    op.create_table(
        "test_draft_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source_question_id", sa.Uuid(), nullable=False),
        sa.Column("base_version_no", sa.Integer(), nullable=True),
        sa.Column("base_content_hash", sa.String(length=64), nullable=False),
        sa.Column("question_type", sa.String(length=24), nullable=False),
        sa.Column("stem", sa.Text(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("correct_answer", sa.JSON(), nullable=False),
        sa.Column("difficulty", sa.SmallInteger(), nullable=False),
        sa.Column("knowledge_point_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Numeric(precision=8, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("score >= 0", name="ck_test_draft_items_score_non_negative"),
        sa.CheckConstraint(
            "difficulty BETWEEN 1 AND 5", name="ck_test_draft_items_difficulty_range"
        ),
        sa.CheckConstraint(_QUESTION_TYPE_CHECK, name="ck_test_draft_items_type_allowed"),
        sa.ForeignKeyConstraint(["draft_id"], ["test_drafts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_question_id"], ["questions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["knowledge_point_id"], ["knowledge_points.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("draft_id", "position", name="uq_test_draft_items_position"),
        sa.UniqueConstraint("draft_id", "source_question_id", name="uq_test_draft_items_source"),
    )
    op.create_index("ix_test_draft_items_draft_id", "test_draft_items", ["draft_id"])
    op.create_index(
        "ix_test_draft_items_source_question_id", "test_draft_items", ["source_question_id"]
    )
    op.create_index(
        "ix_test_draft_items_knowledge_point_id", "test_draft_items", ["knowledge_point_id"]
    )

    op.create_table(
        "publications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("publisher_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("question_count", sa.Integer(), nullable=False),
        sa.Column("total_score", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("grading_version", sa.String(length=32), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "published_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "question_count >= 0", name="ck_publications_question_count_non_negative"
        ),
        sa.CheckConstraint("total_score >= 0", name="ck_publications_total_score_non_negative"),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["draft_id"], ["test_drafts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["publisher_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("course_id", "version_no", name="uq_publications_course_version_no"),
    )
    op.create_index("ix_publications_course_id", "publications", ["course_id"])
    op.create_index("ix_publications_draft_id", "publications", ["draft_id"])
    op.create_index("ix_publications_publisher_id", "publications", ["publisher_id"])
    op.create_index(
        "ix_publications_course_published_at", "publications", ["course_id", "published_at"]
    )

    op.create_table(
        "publication_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("source_question_id", sa.Uuid(), nullable=False),
        sa.Column("source_version_id", sa.Uuid(), nullable=True),
        sa.Column("source_content_hash", sa.String(length=64), nullable=False),
        sa.Column("knowledge_point_id", sa.Uuid(), nullable=False),
        sa.Column("question_type", sa.String(length=24), nullable=False),
        sa.Column("stem", sa.Text(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=True),
        sa.Column("correct_answer", sa.JSON(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("difficulty", sa.SmallInteger(), nullable=False),
        sa.Column("score", sa.Numeric(precision=8, scale=2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("score >= 0", name="ck_publication_items_score_non_negative"),
        sa.CheckConstraint(
            "difficulty BETWEEN 1 AND 5", name="ck_publication_items_difficulty_range"
        ),
        sa.CheckConstraint(_QUESTION_TYPE_CHECK, name="ck_publication_items_type_allowed"),
        sa.ForeignKeyConstraint(["publication_id"], ["publications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_question_id"], ["questions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["source_version_id"], ["question_versions.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["knowledge_point_id"], ["knowledge_points.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("publication_id", "position", name="uq_publication_items_position"),
        sa.UniqueConstraint(
            "publication_id", "source_question_id", name="uq_publication_items_source"
        ),
    )
    op.create_index("ix_publication_items_publication_id", "publication_items", ["publication_id"])
    op.create_index(
        "ix_publication_items_source_question_id", "publication_items", ["source_question_id"]
    )
    op.create_index(
        "ix_publication_items_knowledge_point_id", "publication_items", ["knowledge_point_id"]
    )

    op.create_table(
        "publication_targets",
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["publication_id"], ["publications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["class_id"], ["classes.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("publication_id", "class_id"),
    )
    op.create_index("ix_publication_targets_class_id", "publication_targets", ["class_id"])


def downgrade() -> None:
    op.drop_index("ix_publication_targets_class_id", table_name="publication_targets")
    op.drop_table("publication_targets")
    op.drop_index("ix_publication_items_knowledge_point_id", table_name="publication_items")
    op.drop_index("ix_publication_items_source_question_id", table_name="publication_items")
    op.drop_index("ix_publication_items_publication_id", table_name="publication_items")
    op.drop_table("publication_items")
    op.drop_index("ix_publications_course_published_at", table_name="publications")
    op.drop_index("ix_publications_publisher_id", table_name="publications")
    op.drop_index("ix_publications_draft_id", table_name="publications")
    op.drop_index("ix_publications_course_id", table_name="publications")
    op.drop_table("publications")
    op.drop_index("ix_test_draft_items_knowledge_point_id", table_name="test_draft_items")
    op.drop_index("ix_test_draft_items_source_question_id", table_name="test_draft_items")
    op.drop_index("ix_test_draft_items_draft_id", table_name="test_draft_items")
    op.drop_table("test_draft_items")
    op.drop_index("ix_test_drafts_course_status", table_name="test_drafts")
    op.drop_index("ix_test_drafts_owner_id", table_name="test_drafts")
    op.drop_index("ix_test_drafts_course_id", table_name="test_drafts")
    op.drop_table("test_drafts")
    op.drop_index("ix_question_versions_course_id", table_name="question_versions")
    op.drop_index("ix_question_versions_knowledge_point_id", table_name="question_versions")
    op.drop_index("ix_question_versions_question_id", table_name="question_versions")
    op.drop_table("question_versions")
    op.drop_index(
        "ix_question_change_requests_course_status", table_name="question_change_requests"
    )
    op.drop_index("ix_question_change_requests_requester_id", table_name="question_change_requests")
    op.drop_index("ix_question_change_requests_course_id", table_name="question_change_requests")
    op.drop_table("question_change_requests")
