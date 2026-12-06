"""Official submissions and their versioned knowledge-tracing state."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql.functions import now

from .base import Base
from .models import UUIDPrimaryKeyMixin


class OfficialPracticeSession(Base):
    """Records entry into an official paper across tabs and devices."""

    __tablename__ = "official_practice_sessions"

    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    publication_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("publications.id", ondelete="CASCADE"), primary_key=True
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=now())


class OfficialAttempt(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "official_attempts"
    __table_args__ = (
        UniqueConstraint("user_id", "publication_id", name="uq_official_attempt_user_publication"),
        UniqueConstraint("user_id", "idempotency_key", name="uq_official_attempt_user_key"),
        CheckConstraint("total_score >= 0", name="official_attempt_score_nonnegative"),
        Index("ix_official_attempt_user_submitted", "user_id", "submitted_at", "id"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    publication_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("publications.id", ondelete="RESTRICT"), index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128))
    digest_version: Mapped[str] = mapped_column(String(16))
    request_digest: Mapped[str] = mapped_column(String(64))
    total_score: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=now())


class OfficialAttemptItem(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "official_attempt_items"
    __table_args__ = (
        UniqueConstraint("attempt_id", "publication_item_id", name="uq_official_attempt_item"),
        CheckConstraint(
            "status IN ('correct', 'incorrect', 'unanswered')", name="official_item_status"
        ),
        CheckConstraint("score >= 0", name="official_item_score_nonnegative"),
    )

    attempt_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("official_attempts.id", ondelete="RESTRICT")
    )
    publication_item_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("publication_items.id", ondelete="RESTRICT"), index=True
    )
    answer: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    status: Mapped[str] = mapped_column(String(16))
    score: Mapped[Decimal] = mapped_column(Numeric(8, 2))


class BKTParameterVersion(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "bkt_parameter_versions"
    __table_args__ = (
        UniqueConstraint("course_id", "version", name="uq_bkt_parameter_course_version"),
        CheckConstraint("version >= 1", name="bkt_parameter_version_positive"),
    )

    course_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("courses.id", ondelete="RESTRICT"))
    version: Mapped[int] = mapped_column(Integer)
    params: Mapped[dict[str, float]] = mapped_column(JSON)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=now())


class BKTEvent(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "bkt_events"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "knowledge_point_id", "event_seq", name="uq_bkt_event_sequence"
        ),
        UniqueConstraint("attempt_item_id", name="uq_bkt_event_attempt_item"),
        UniqueConstraint("retry_id", name="uq_bkt_event_retry"),
        CheckConstraint(
            "(attempt_item_id IS NOT NULL) <> (retry_id IS NOT NULL)",
            name="bkt_event_one_source",
        ),
        CheckConstraint("event_seq >= 1", name="bkt_event_sequence_positive"),
        Index("ix_bkt_event_course_user", "course_id", "user_id"),
    )

    course_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("courses.id", ondelete="RESTRICT"))
    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    knowledge_point_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("knowledge_points.id", ondelete="RESTRICT"), index=True
    )
    attempt_item_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("official_attempt_items.id", ondelete="RESTRICT")
    )
    retry_id: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("wrong_question_retries.id", ondelete="RESTRICT")
    )
    parameter_version_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("bkt_parameter_versions.id", ondelete="RESTRICT"), index=True
    )
    event_seq: Mapped[int] = mapped_column(BigInteger)
    algorithm_version: Mapped[str] = mapped_column(String(32))
    correct: Mapped[bool] = mapped_column(Boolean)


class OfficialMasterySnapshot(Base):
    __tablename__ = "official_mastery_snapshots"
    __table_args__ = (
        CheckConstraint("mastery BETWEEN 0 AND 1", name="official_mastery_probability"),
    )

    event_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("bkt_events.id", ondelete="RESTRICT"), primary_key=True
    )
    mastery: Mapped[Decimal] = mapped_column(Numeric(8, 7))
