"""KTrack 的 W1 持久化模型。

一次 ``attempt`` 表示一名用户对一道题的一次提交。试卷与试卷题目将在 W2
组卷语义冻结后通过后续迁移加入，避免首个迁移提前固化尚未实现的聚合边界。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base

# ORM 实体主要承载字段声明，不以公共方法数量衡量职责。
# SQLAlchemy 的声明式多继承与 func 动态属性会触发静态分析误报。
# pylint: disable=too-few-public-methods,too-many-ancestors,not-callable


class RoleName(StrEnum):
    """系统内固定的三种角色。"""

    STUDENT = "student"
    TEACHER = "teacher"
    ADMIN = "admin"


class QuestionType(StrEnum):
    SINGLE_CHOICE = "single_choice"
    MULTIPLE_CHOICE = "multiple_choice"
    TRUE_FALSE = "true_false"
    FILL_BLANK = "fill_blank"


class QuestionStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    RETIRED = "retired"


class WrongQuestionStatus(StrEnum):
    OPEN = "open"
    CORRECTED = "corrected"


class RecommendationStatus(StrEnum):
    ACTIVE = "active"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    EXPIRED = "expired"


class UUIDPrimaryKeyMixin:
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TimestampMixin(CreatedAtMixin):
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")


class UserRole(CreatedAtMixin, Base):
    __tablename__ = "user_roles"
    __table_args__ = (
        CheckConstraint("role IN ('student', 'teacher', 'admin')", name="role_allowed"),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(20), primary_key=True)


class Course(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "courses"

    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    semester: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )


class ClassGroup(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "classes"
    __table_args__ = (UniqueConstraint("course_id", "name"),)

    course_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    teacher_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)


class InviteCode(CreatedAtMixin, Base):
    __tablename__ = "invite_codes"

    code: Mapped[str] = mapped_column(String(6), primary_key=True)
    class_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("classes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")


class ClassMember(Base):
    __tablename__ = "class_members"

    class_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("classes.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ClassTeacher(Base):
    """教学班授课关系（MR #10 评审 A-01 修正）：一个教学班可有多位授课教师。

    已确认规则 BR-01/02：教学班与教师多对多，授课课程由教师所教班级的
    ``classes.course_id`` 推导。本表是课程授课权限的唯一判定依据；
    ``courses.owner_id`` 只表示管理归属，``classes.teacher_id`` 是建班时的
    初始记录，均不能替代授课证明。复合主键天然防重复关联。
    """

    __tablename__ = "class_teachers"

    class_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("classes.id", ondelete="CASCADE"), primary_key=True
    )
    teacher_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,  # 与迁移 0004 的 ix_class_teachers_teacher_id 一致（alembic check）
    )
    created_by: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class KnowledgePoint(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "knowledge_points"
    __table_args__ = (
        UniqueConstraint("course_id", "code"),
        # Composite FK targets use this key to enforce same-course graph edges.
        UniqueConstraint("course_id", "id", name="uq_knowledge_points_course_id_id"),
        CheckConstraint("parent_id IS NULL OR parent_id <> id", name="not_own_parent"),
    )

    course_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("knowledge_points.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class KnowledgePointPrerequisite(Base):
    """有向前驱边；与 ``KnowledgePoint.parent_id`` 知识点树关系分离。"""

    __tablename__ = "kp_prerequisites"
    __table_args__ = (
        PrimaryKeyConstraint(
            "course_id",
            "knowledge_point_id",
            "prerequisite_id",
            name="pk_kp_prerequisites",
        ),
        ForeignKeyConstraint(
            ["course_id", "knowledge_point_id"],
            ["knowledge_points.course_id", "knowledge_points.id"],
            name="fk_kp_prerequisites_knowledge_point_same_course",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["course_id", "prerequisite_id"],
            ["knowledge_points.course_id", "knowledge_points.id"],
            name="fk_kp_prerequisites_prerequisite_same_course",
            ondelete="CASCADE",
        ),
        CheckConstraint("knowledge_point_id <> prerequisite_id", name="not_self_prerequisite"),
        Index("ix_kp_prerequisites_prerequisite_id", "course_id", "prerequisite_id"),
    )

    course_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    knowledge_point_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    prerequisite_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Question(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "questions"
    __table_args__ = (
        UniqueConstraint("course_id", "code"),
        CheckConstraint("difficulty BETWEEN 1 AND 5", name="difficulty_range"),
        CheckConstraint(
            "question_type IN ('single_choice', 'multiple_choice', 'true_false', 'fill_blank')",
            name="type_allowed",
        ),
        CheckConstraint("status IN ('draft', 'published', 'retired')", name="status_allowed"),
    )

    course_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    knowledge_point_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("knowledge_points.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    question_type: Mapped[str] = mapped_column(String(24), nullable=False)
    stem: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    correct_answer: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    difficulty: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")
    # 注意：必须用 false() 而非字符串 "false"——SQLite 下字符串 "false" 为 truthy，
    # Boolean 读回会变成 True，导致新题目被误判为已删除（W2 修复的 SQLite 兼容问题）。
    is_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())


class Attempt(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "attempts"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key"),
        CheckConstraint("score >= 0", name="score_non_negative"),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("questions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    answer: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    answered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )


class MasterySnapshot(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "mastery_snapshots"
    __table_args__ = (
        UniqueConstraint("user_id", "knowledge_point_id", "attempt_id"),
        CheckConstraint("mastery >= 0 AND mastery <= 1", name="mastery_probability"),
        Index(
            "ix_mastery_snapshots_user_knowledge_created",
            "user_id",
            "knowledge_point_id",
            "created_at",
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    knowledge_point_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_points.id", ondelete="CASCADE"), nullable=False
    )
    attempt_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False
    )
    mastery: Mapped[Decimal] = mapped_column(Numeric(8, 7), nullable=False)


class WrongQuestion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "wrong_questions"
    __table_args__ = (
        UniqueConstraint("user_id", "question_id"),
        CheckConstraint("status IN ('open', 'corrected')", name="status_allowed"),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False
    )
    last_attempt_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False
    )
    cause: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="open")


class Recommendation(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "recommendations"
    __table_args__ = (
        CheckConstraint("score >= 0 AND score <= 1", name="score_probability"),
        CheckConstraint(
            "status IN ('active', 'accepted', 'dismissed', 'expired')",
            name="status_allowed",
        ),
        Index("ix_recommendations_user_created", "user_id", "created_at"),
    )

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("questions.id", ondelete="CASCADE"), nullable=False
    )
    knowledge_point_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_points.id", ondelete="CASCADE"), nullable=False
    )
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False)
    reason_text: Mapped[str] = mapped_column(Text, nullable=False)
    score: Mapped[Decimal] = mapped_column(Numeric(8, 7), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExplanationCache(CreatedAtMixin, Base):
    __tablename__ = "explanation_cache"

    request_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    request_summary: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    response_text: Mapped[str] = mapped_column(Text, nullable=False)
    response_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_actor_created", "actor_user_id", "created_at"),
        Index("ix_audit_logs_action_created", "action", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor_user_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Test(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """W2 由成员 A（M3）经新迁移加入：组卷语义冻结后的试卷聚合。"""

    __tablename__ = "tests"

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    teacher_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    total_score: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    question_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")


class TestQuestion(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "test_questions"
    __table_args__ = (UniqueConstraint("test_id", "question_id", name="uq_test_question"),)

    test_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("tests.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("questions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
