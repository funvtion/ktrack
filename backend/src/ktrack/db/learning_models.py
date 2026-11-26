"""Official wrong-book entries, practice retries and independent analytics archives."""

# pylint: disable=too-many-ancestors

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base
from .models import CreatedAtMixin, UUIDPrimaryKeyMixin


class OfficialWrongQuestion(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "official_wrong_questions"
    __table_args__ = (
        UniqueConstraint("user_id", "question_id", name="uq_official_wrong_user_question"),
        CheckConstraint("status IN ('open', 'corrected')", name="official_wrong_status"),
        Index("ix_official_wrong_user_time", "user_id", "wrong_at", "id"),
    )

    user_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    question_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("questions.id", ondelete="RESTRICT"))
    source_attempt_item_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("official_attempt_items.id", ondelete="RESTRICT"), unique=True
    )
    cause: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20))
    wrong_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WrongQuestionRetry(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "wrong_question_retries"
    __table_args__ = (
        UniqueConstraint("wrong_question_id", "idempotency_key", name="uq_wrong_retry_key"),
    )

    wrong_question_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("official_wrong_questions.id", ondelete="RESTRICT")
    )
    source_attempt_item_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("official_attempt_items.id", ondelete="RESTRICT")
    )
    idempotency_key: Mapped[str] = mapped_column(String(128))
    answer: Mapped[dict] = mapped_column(JSON)
    correct: Mapped[bool] = mapped_column(Boolean)


class LearningArchive(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "learning_archives"
    __table_args__ = (
        UniqueConstraint("class_id", "content_hash", name="uq_learning_archive_class_hash"),
        Index("ix_learning_archive_class_created", "class_id", "created_at"),
    )

    class_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("classes.id", ondelete="CASCADE"))
    imported_by: Mapped[UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="RESTRICT"))
    content_hash: Mapped[str] = mapped_column(String(64))
    csv_text: Mapped[str] = mapped_column(Text)
