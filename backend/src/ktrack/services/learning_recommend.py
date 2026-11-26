"""Scoped next-question ranking and offline explanations."""

import hashlib
import logging
from collections import defaultdict
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.security import CurrentUser
from ..db.learning_models import OfficialWrongQuestion
from ..db.m4_models import BKTEvent, OfficialAttempt, OfficialAttemptItem
from ..db.models import (
    ExplanationCache,
    KnowledgePoint,
    KnowledgePointPrerequisite,
    PublicationItem,
    Question,
)
from ..engine.recommend import is_unlocked
from .courses import visible_course_ids
from .learning_analytics import latest_mastery_query
from .llm import CassetteProvider, ExplanationContext, TemplateProvider
from .m4_access import forbidden
from .wrong_book import _visible_entry, public_question

logger = logging.getLogger(__name__)


def _offline_text(context: ExplanationContext, *, record: bool = False) -> tuple[str, str]:
    settings = get_settings()
    mode = settings.llm_provider.strip().lower()
    template = TemplateProvider()
    if mode in {"template", "cassette", "replay", "record"}:
        try:
            cassette = CassetteProvider(Path(settings.llm_cassette_path))
            if cassette.contains(context):
                return cassette.explain(context), "cassette"
            if mode == "record" and record:
                cassette.record(context, template)
        except (OSError, ValueError, KeyError, TypeError):
            logger.warning("Explanation cassette unavailable; using offline templates")
    return template.explain(context), "template"


async def explain(session: AsyncSession, actor: CurrentUser, wrong_id: UUID) -> dict[str, Any]:
    entry, _, item, name, _, mastery = await _visible_entry(session, actor, wrong_id)
    context = ExplanationContext(
        cause=entry.cause or "unmastered",
        knowledge=name,
        mastery=float(mastery) if mastery is not None else 0.0,
        item_id=str(item.id),
    )
    settings = get_settings()
    key = hashlib.sha256(
        f"m5-v1:{settings.llm_provider}:{settings.llm_cassette_path}:{context.cache_key()}".encode()
    ).hexdigest()
    existing = await session.get(ExplanationCache, key)
    if existing is None:
        text, provider = _offline_text(context, record=True)
        try:
            async with session.begin_nested():
                existing = ExplanationCache(
                    request_hash=key,
                    provider=provider,
                    request_summary={"cause": context.cause},
                    response_text=text,
                    response_metadata={},
                )
                session.add(existing)
                await session.flush()
        except IntegrityError:
            existing = await session.get(ExplanationCache, key)
            if existing is None:
                raise
    return {
        "text": existing.response_text,
        "reference_explanation": item.explanation,
        "provider": existing.provider,
        "request_hash": key,
    }


async def recommend(  # pylint: disable=too-many-locals
    session: AsyncSession, actor: CurrentUser, limit: int, course_id: UUID | None
) -> list[dict[str, Any]]:
    allowed = await visible_course_ids(session, user_id=actor.user_id, roles=["student"])
    assert allowed is not None
    if course_id is not None:
        if course_id not in allowed:
            raise forbidden()
        allowed = {course_id}
    latest = latest_mastery_query().where(BKTEvent.user_id == actor.user_id).subquery()
    mastery = {
        point.int: float(value)
        for point, value in await session.execute(
            select(latest.c.knowledge_point_id, latest.c.mastery).where(latest.c.rank == 1)
        )
    }
    prereqs: dict[int, list[int]] = defaultdict(list)
    edges = await session.execute(
        select(
            KnowledgePointPrerequisite.knowledge_point_id,
            KnowledgePointPrerequisite.prerequisite_id,
        ).where(KnowledgePointPrerequisite.course_id.in_(allowed))
    )
    for point, prerequisite in edges:
        prereqs[point.int].append(prerequisite.int)
    seen = (
        select(OfficialAttemptItem.id)
        .join(OfficialAttempt, OfficialAttempt.id == OfficialAttemptItem.attempt_id)
        .join(PublicationItem, PublicationItem.id == OfficialAttemptItem.publication_item_id)
        .where(
            OfficialAttempt.user_id == actor.user_id,
            PublicationItem.source_question_id == Question.id,
            OfficialAttemptItem.status != "unanswered",
        )
        .correlate(Question)
        .exists()
    )
    causes: dict[UUID, str] = {}
    cause_rows = await session.execute(
        select(PublicationItem.knowledge_point_id, OfficialWrongQuestion.cause)
        .join(OfficialAttemptItem, OfficialAttemptItem.publication_item_id == PublicationItem.id)
        .join(
            OfficialWrongQuestion,
            OfficialWrongQuestion.source_attempt_item_id == OfficialAttemptItem.id,
        )
        .where(
            OfficialWrongQuestion.user_id == actor.user_id, OfficialWrongQuestion.status == "open"
        )
        .order_by(OfficialWrongQuestion.wrong_at.desc(), OfficialWrongQuestion.id.desc())
    )
    for point_id, cause in cause_rows:
        causes.setdefault(point_id, cause or "unmastered")
    rows = await session.execute(
        select(Question, KnowledgePoint.name)
        .join(KnowledgePoint, KnowledgePoint.id == Question.knowledge_point_id)
        .where(
            Question.course_id.in_(allowed),
            Question.status == "published",
            Question.is_deleted.is_(False),
            ~seen,
        )
    )
    ranked = []
    for question, name in rows:
        point_id = question.knowledge_point_id
        current = mastery.get(point_id.int, 0.0)
        if current >= 0.60 or not is_unlocked(point_id.int, mastery, prereqs):
            continue
        cause = causes.get(point_id, "unmastered")
        target = 1 if current < 0.20 or cause in {"unmastered", "prerequisite_gap"} else 2
        ranked.append(
            (current, abs(question.difficulty - target), question.id, question, name, cause)
        )
    ranked.sort(key=lambda item: item[:3])
    results = []
    for current, _, _, question, name, cause in ranked[:limit]:
        context = ExplanationContext(
            cause=cause, knowledge=name, mastery=current, item_id=str(question.id)
        )
        reason, provider = _offline_text(context)
        results.append(
            {
                "question": public_question(question),
                "knowledge_id": question.knowledge_point_id,
                "knowledge_name": name,
                "mastery": current,
                "difficulty": question.difficulty,
                "reason_code": cause,
                "reason": reason,
                "provider": provider,
                "score": round(1 - current, 7),
            }
        )
    return results
