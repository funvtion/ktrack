"""Count existing references before deleting a knowledge point."""

# SQLAlchemy func generates callable SQL expressions dynamically.
# pylint: disable=not-callable

from __future__ import annotations

from typing import TypedDict
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.m4_models import BKTEvent
from ..db.models import (
    Attempt,
    KnowledgePoint,
    MasterySnapshot,
    PublicationItem,
    Question,
    QuestionVersion,
    Recommendation,
    TestDraftItem,
    TestQuestion,
)


class ReferenceCount(TypedDict):
    code: str
    count: int


async def kp_references(session: AsyncSession, kp_id: UUID) -> list[ReferenceCount]:
    """Return nonzero reference counts; caller handles authorization, locking and transaction.

    Categories can overlap: attempts and test_questions are linked through questions.
    Direct mastery snapshots are checked separately because their FK cascades.
    """
    queries = (
        (
            "children",
            select(func.count())
            .select_from(KnowledgePoint)
            .where(KnowledgePoint.parent_id == kp_id),
        ),
        (
            "questions",
            select(func.count()).select_from(Question).where(Question.knowledge_point_id == kp_id),
        ),
        (
            "attempts",
            select(func.count())
            .select_from(Attempt)
            .join(Question, Attempt.question_id == Question.id)
            .where(Question.knowledge_point_id == kp_id),
        ),
        (
            "test_questions",
            select(func.count())
            .select_from(TestQuestion)
            .join(Question, TestQuestion.question_id == Question.id)
            .where(Question.knowledge_point_id == kp_id),
        ),
        (
            "mastery_snapshots",
            select(func.count())
            .select_from(MasterySnapshot)
            .where(MasterySnapshot.knowledge_point_id == kp_id),
        ),
        (
            "recommendations",
            select(func.count())
            .select_from(Recommendation)
            .where(Recommendation.knowledge_point_id == kp_id),
        ),
        (
            "question_versions",
            select(func.count())
            .select_from(QuestionVersion)
            .where(QuestionVersion.knowledge_point_id == kp_id),
        ),
        (
            "test_draft_items",
            select(func.count())
            .select_from(TestDraftItem)
            .where(TestDraftItem.knowledge_point_id == kp_id),
        ),
        (
            "publication_items",
            select(func.count())
            .select_from(PublicationItem)
            .where(PublicationItem.knowledge_point_id == kp_id),
        ),
        (
            "bkt_events",
            select(func.count()).select_from(BKTEvent).where(BKTEvent.knowledge_point_id == kp_id),
        ),
    )
    result: list[ReferenceCount] = []
    for code, query in queries:
        count = int(await session.scalar(query) or 0)
        if count:
            result.append({"code": code, "count": count})
    return result
