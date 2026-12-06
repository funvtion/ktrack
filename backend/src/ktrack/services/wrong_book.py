"""Wrong answers from official submissions and separately recorded corrections."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import false, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from ..core.security import CurrentUser
from ..db.learning_models import OfficialWrongQuestion, WrongQuestionRetry
from ..db.m4_models import (
    BKTEvent,
    BKTParameterVersion,
    OfficialAttemptItem,
    OfficialMasterySnapshot,
)
from ..db.models import (
    ClassGroup,
    ClassMember,
    KnowledgePoint,
    PublicationItem,
    PublicationTarget,
    Question,
)
from ..engine.grading import InvalidGradingSnapshot, InvalidStudentAnswer, grade_g1
from ..engine.mastery import classify
from .errors import ServiceError
from .knowledge_tracing import record_observations
from .learning_access import student_scope
from .m4_access import forbidden, lock_m4_course, lock_student, teacher_can_view_attempt


async def record_wrong_questions(
    session: AsyncSession,
    user_id: UUID,
    wrong_at: datetime,
    sources: Sequence[tuple[UUID, UUID]],
) -> None:
    if not sources:
        return
    entries = {
        row.question_id: row
        for row in await session.scalars(
            select(OfficialWrongQuestion).where(
                OfficialWrongQuestion.user_id == user_id,
                OfficialWrongQuestion.question_id.in_([question_id for question_id, _ in sources]),
            )
        )
    }
    for question_id, item_id in sources:
        row = entries.get(question_id)
        if row is None:
            session.add(
                OfficialWrongQuestion(
                    user_id=user_id,
                    question_id=question_id,
                    source_attempt_item_id=item_id,
                    wrong_at=wrong_at,
                    status="open",
                )
            )
        else:
            row.source_attempt_item_id = item_id
            row.wrong_at = wrong_at
            row.status = "open"


def utc_time(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def public_question(question: Question, item: PublicationItem | None = None) -> dict[str, Any]:
    content = item if item is not None else question
    options = (content.options or {}).get("choices", [])
    return {
        "id": question.id,
        "course_id": question.course_id,
        "knowledge_point_id": content.knowledge_point_id,
        "code": question.code,
        "question_type": content.question_type,
        "stem": content.stem,
        "options": [{"key": text, "text": text} for text in options] or None,
        "difficulty": content.difficulty,
        "status": question.status,
        "created_at": utc_time(content.created_at),
    }


_WRONG = OfficialWrongQuestion
_ITEM = PublicationItem


def _wrong_rows() -> Any:
    retry_count = (
        select(count())
        .select_from(WrongQuestionRetry)
        .where(WrongQuestionRetry.wrong_question_id == _WRONG.id)
        .correlate(_WRONG)
        .scalar_subquery()
    )
    latest = (
        select(OfficialMasterySnapshot.mastery)
        .join(BKTEvent, BKTEvent.id == OfficialMasterySnapshot.event_id)
        .where(
            BKTEvent.user_id == _WRONG.user_id,
            BKTEvent.knowledge_point_id == _ITEM.knowledge_point_id,
        )
        .order_by(BKTEvent.event_seq.desc())
        .limit(1)
        .correlate(_WRONG, _ITEM)
        .scalar_subquery()
    )
    return (
        select(_WRONG, Question, _ITEM, KnowledgePoint.name, retry_count, latest)
        .join(Question, Question.id == _WRONG.question_id)
        .join(OfficialAttemptItem, OfficialAttemptItem.id == _WRONG.source_attempt_item_id)
        .join(_ITEM, _ITEM.id == OfficialAttemptItem.publication_item_id)
        .join(KnowledgePoint, KnowledgePoint.id == _ITEM.knowledge_point_id)
    )


def _wrong_out(row: Any) -> dict[str, Any]:
    entry, question, item, point_name, retry_count, mastery = row
    return {
        "id": entry.id,
        "question": public_question(question, item),
        "knowledge_id": item.knowledge_point_id,
        "knowledge_name": point_name,
        "cause": entry.cause,
        "status": entry.status,
        "wrong_at": utc_time(entry.wrong_at),
        "mastery": float(mastery) if mastery is not None else None,
        "retry_count": retry_count,
    }


async def list_wrong(
    session: AsyncSession,
    user_id: UUID,
    *,
    page: int,
    size: int,
    knowledge_id: UUID | None,
    cause: str | None,
    status: str | None,
    teacher_id: UUID | None = None,
    class_id: UUID | None = None,
) -> dict[str, Any]:
    query = _wrong_rows().where(_WRONG.user_id == user_id)
    if teacher_id is not None:
        query = query.where(teacher_can_view_attempt(teacher_id, _ITEM.publication_id, user_id))
    if class_id is not None:
        query = query.where(
            select(PublicationTarget.class_id)
            .where(
                PublicationTarget.class_id == class_id,
                PublicationTarget.publication_id == _ITEM.publication_id,
            )
            .correlate(_ITEM)
            .exists()
        )
    if knowledge_id is not None:
        query = query.where(_ITEM.knowledge_point_id == knowledge_id)
    if cause is not None:
        query = query.where(_WRONG.cause == cause)
    if status is not None:
        query = query.where(_WRONG.status == status)
    total = await session.scalar(select(count()).select_from(query.subquery()))
    rows = await session.execute(
        query.order_by(_WRONG.wrong_at.desc(), _WRONG.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    return {
        "items": [_wrong_out(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": size,
    }


async def _visible_entry(session: AsyncSession, actor: CurrentUser, entry_id: UUID) -> Any:
    query = _wrong_rows().where(_WRONG.id == entry_id)
    own = _WRONG.user_id == actor.user_id if "student" in actor.roles else false()
    if "teacher" in actor.roles:
        own = own | teacher_can_view_attempt(actor.user_id, _ITEM.publication_id, _WRONG.user_id)
    row = (
        await session.execute(query.where(own).execution_options(populate_existing=True))
    ).one_or_none()
    if row is None:
        raise forbidden()
    return row


async def set_cause(
    session: AsyncSession, actor: CurrentUser, entry_id: UUID, cause: str
) -> dict[str, Any]:
    entry, question, *_ = await _visible_entry(session, actor, entry_id)
    await lock_m4_course(session, question.course_id)
    await lock_student(session, entry.user_id)
    row = await _visible_entry(session, actor, entry_id)
    row[0].cause = cause
    return _wrong_out(row)


async def error_stats(
    session: AsyncSession,
    actor: CurrentUser,
    student_id: UUID,
    *,
    course_id: UUID | None = None,
) -> dict[str, Any]:
    await student_scope(session, actor, student_id)
    query = _wrong_rows().where(_WRONG.user_id == student_id)
    if course_id is not None:
        query = query.where(KnowledgePoint.course_id == course_id)
    if actor.user_id != student_id or "student" not in actor.roles:
        query = query.where(
            teacher_can_view_attempt(actor.user_id, _ITEM.publication_id, student_id)
        )
    causes: dict[str, int] = {}
    points: dict[tuple[UUID, str], int] = {}
    rows = (await session.execute(query)).all()
    for entry, _, item, name, *_ in rows:
        if entry.cause is not None:
            causes[entry.cause] = causes.get(entry.cause, 0) + 1
        point = (item.knowledge_point_id, name)
        points[point] = points.get(point, 0) + 1
    return {
        "total": len(rows),
        "by_cause": [
            {"cause": cause, "count": count, "ratio": count / len(rows)}
            for cause, count in sorted(causes.items())
        ],
        "by_knowledge": [
            {"knowledge_id": point_id, "knowledge_name": name, "count": count}
            for (point_id, name), count in sorted(
                points.items(), key=lambda pair: (-pair[1], pair[0])
            )
        ],
    }


def _parse_answer(item: PublicationItem, parts: list[str]) -> dict[str, Any]:
    if item.question_type == "multiple_choice":
        return {"choices": sorted(parts)}
    if len(parts) != 1:
        raise ServiceError(422, "invalid_format", "expected one answer")
    if item.question_type == "single_choice":
        return {"choice": parts[0]}
    if item.question_type == "true_false":
        if parts[0] not in ("true", "false"):
            raise ServiceError(422, "invalid_format", "expected true or false")
        return {"answer": parts[0] == "true"}
    return {"text": parts[0]}


async def _retry_out(session: AsyncSession, retry_row: WrongQuestionRetry) -> dict[str, Any]:
    result = await session.execute(
        select(
            BKTEvent,
            OfficialMasterySnapshot.mastery,
            BKTParameterVersion.params,
            _ITEM,
            KnowledgePoint.name,
        )
        .join(OfficialMasterySnapshot, OfficialMasterySnapshot.event_id == BKTEvent.id)
        .join(BKTParameterVersion, BKTParameterVersion.id == BKTEvent.parameter_version_id)
        .join(OfficialAttemptItem, OfficialAttemptItem.id == retry_row.source_attempt_item_id)
        .join(_ITEM, _ITEM.id == OfficialAttemptItem.publication_item_id)
        .join(KnowledgePoint, KnowledgePoint.id == BKTEvent.knowledge_point_id)
        .where(BKTEvent.retry_id == retry_row.id)
    )
    event, after, params, item, name = result.one()
    before = await session.scalar(
        select(OfficialMasterySnapshot.mastery)
        .join(BKTEvent, BKTEvent.id == OfficialMasterySnapshot.event_id)
        .where(
            BKTEvent.user_id == event.user_id,
            BKTEvent.knowledge_point_id == event.knowledge_point_id,
            BKTEvent.event_seq == event.event_seq - 1,
        )
    )
    return {
        "is_correct": retry_row.correct,
        "correct_answer": item.correct_answer if retry_row.correct else {},
        "mastery_change": {
            "knowledge_id": event.knowledge_point_id,
            "knowledge_name": name,
            "before": float(params["p_init"] if before is None else before),
            "after": float(after),
            "level": classify(float(after)),
        },
    }


async def retry(  # pylint: disable=too-many-locals
    session: AsyncSession, actor: CurrentUser, entry_id: UUID, key: str, parts: list[str]
) -> dict[str, Any]:
    entry, question, *_ = await _visible_entry(session, actor, entry_id)
    if entry.user_id != actor.user_id:
        raise forbidden()
    await lock_m4_course(session, question.course_id)
    await lock_student(session, actor.user_id)
    query = _wrong_rows().where(_WRONG.id == entry_id, _WRONG.user_id == actor.user_id)
    entry, _, item, *_ = (
        await session.execute(query.execution_options(populate_existing=True))
    ).one()
    previous = await session.scalar(
        select(WrongQuestionRetry).where(
            WrongQuestionRetry.wrong_question_id == entry.id,
            WrongQuestionRetry.idempotency_key == key,
        )
    )
    if previous is not None:
        source = await session.get(OfficialAttemptItem, previous.source_attempt_item_id)
        previous_item = (
            await session.get(PublicationItem, source.publication_item_id) if source else None
        )
        if previous_item is None or previous.answer != _parse_answer(previous_item, parts):
            raise ServiceError(409, "idempotency_conflict", "retry key was used for another answer")
        return await _retry_out(session, previous)
    member = await session.scalar(
        select(ClassMember.user_id)
        .join(ClassGroup, ClassGroup.id == ClassMember.class_id)
        .where(ClassMember.user_id == actor.user_id, ClassGroup.course_id == question.course_id)
        .limit(1)
    )
    if member is None:
        raise forbidden()
    if entry.status != "open":
        raise ServiceError(409, "already_corrected", "question is already corrected")
    answer = _parse_answer(item, parts)
    try:
        graded = grade_g1(
            question_type=item.question_type,
            options=item.options,
            correct_answer=item.correct_answer,
            answer=answer,
            max_score=Decimal(item.score),
        )
    except InvalidStudentAnswer as exc:
        raise ServiceError(422, "invalid_format", str(exc)) from exc
    except InvalidGradingSnapshot as exc:
        raise ServiceError(409, "invalid_grading_snapshot", "question cannot be graded") from exc
    corrected = graded.status == "correct"
    replay = WrongQuestionRetry(
        wrong_question_id=entry.id,
        source_attempt_item_id=entry.source_attempt_item_id,
        idempotency_key=key,
        answer=answer,
        correct=corrected,
    )
    if corrected:
        entry.status = "corrected"
    session.add(replay)
    await session.flush()
    await record_observations(
        session,
        course_id=question.course_id,
        user_id=actor.user_id,
        observations=[(replay.id, item.knowledge_point_id, corrected)],
        from_retry=True,
    )
    await session.flush()
    return await _retry_out(session, replay)
