"""Official M4 submissions, idempotent retries and scoped result reads."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, false, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from ..core.security import CurrentUser
from ..db.m4_models import OfficialAttempt, OfficialAttemptItem
from ..db.models import ClassMember, ClassTeacher, Publication, PublicationTarget, User, UserRole
from ..engine.grading import InvalidGradingSnapshot
from ..engine.submission_grading import (
    DIGEST_VERSION,
    GradedSubmission,
    GradingItem,
    SubmissionAnswerError,
    SubmittedAnswer,
    grade_submission_g1,
)
from .errors import ServiceError
from .knowledge_tracing import record_observations
from .m4_access import forbidden, lock_m4_course, lock_student, teacher_can_view_attempt
from .practice_sessions import ended_at
from .publication_snapshot import (
    PublicationSnapshot,
    load_for_grading,
    load_for_result,
    resolve_publication_course,
)
from .wrong_book import record_wrong_questions


def _grade(snapshot: PublicationSnapshot, answers: list[SubmittedAnswer]) -> GradedSubmission:
    try:
        if snapshot.grading_version != "g1":
            raise InvalidGradingSnapshot("unsupported grading version")
        return grade_submission_g1(
            publication_id=snapshot.publication_id,
            items=[
                GradingItem(
                    item.item_id,
                    item.position,
                    item.question_type,
                    item.options,
                    item.correct_answer,
                    item.score,
                )
                for item in snapshot.items
            ],
            answers=answers,
        )
    except SubmissionAnswerError as exc:
        raise ServiceError(
            422,
            "invalid_format",
            "invalid submitted answer",
            item_id=exc.item_id,
            answer_index=exc.answer_index,
            field="answer",
            reason=str(exc),
        ) from exc
    except InvalidGradingSnapshot as exc:
        raise ServiceError(409, "invalid_grading_snapshot", "publication cannot be graded") from exc


async def _by_key(session: AsyncSession, user_id: UUID, key: str) -> OfficialAttempt | None:
    return await session.scalar(
        select(OfficialAttempt).where(
            OfficialAttempt.user_id == user_id, OfficialAttempt.idempotency_key == key
        )
    )


def _utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


async def _result_data(
    session: AsyncSession, attempt: OfficialAttempt, snapshot: PublicationSnapshot
) -> dict[str, Any]:
    rows = await session.scalars(
        select(OfficialAttemptItem).where(OfficialAttemptItem.attempt_id == attempt.id)
    )
    by_id = {row.publication_item_id: row for row in rows}
    return {
        "attempt_id": attempt.id,
        "publication_id": snapshot.publication_id,
        "course_id": snapshot.course_id,
        "title": snapshot.title,
        "total_score": attempt.total_score,
        "submitted_at": _utc(attempt.submitted_at),
        "items": [
            {
                "item_id": item.item_id,
                "position": item.position,
                "question_type": item.question_type,
                "stem": item.stem,
                "options": item.options,
                "correct_answer": item.correct_answer,
                "explanation": item.explanation,
                "max_score": item.score,
                "answer": by_id[item.item_id].answer,
                "status": by_id[item.item_id].status,
                "score": by_id[item.item_id].score,
            }
            for item in snapshot.items
        ],
    }


async def _existing_result(
    session: AsyncSession,
    attempt: OfficialAttempt,
    publication_id: UUID,
    answers: list[SubmittedAnswer],
) -> dict[str, Any]:
    if attempt.publication_id != publication_id:
        raise ServiceError(409, "idempotency_conflict", "idempotency key has different content")
    course_id = await resolve_publication_course(session, publication_id=attempt.publication_id)
    await lock_m4_course(session, course_id)
    snapshot = await load_for_result(
        session, publication_id=attempt.publication_id, user_id=attempt.user_id
    )
    if attempt.digest_version != DIGEST_VERSION:
        raise RuntimeError("unsupported submission digest version")
    if _grade(snapshot, answers).digest != attempt.request_digest:
        raise ServiceError(409, "idempotency_conflict", "idempotency key has different content")
    return await _result_data(session, attempt, snapshot)


async def _save_submission(
    session: AsyncSession,
    *,
    user_id: UUID,
    snapshot: PublicationSnapshot,
    graded: GradedSubmission,
    idempotency_key: str,
) -> OfficialAttempt:
    attempt = OfficialAttempt(
        user_id=user_id,
        publication_id=snapshot.publication_id,
        idempotency_key=idempotency_key,
        digest_version=DIGEST_VERSION,
        request_digest=graded.digest,
        total_score=graded.total_score,
    )
    session.add(attempt)
    await session.flush()
    items = [
        OfficialAttemptItem(
            attempt_id=attempt.id,
            publication_item_id=item.item_id,
            answer=item.answer,
            status=item.status,
            score=item.score,
        )
        for item in graded.items
    ]
    session.add_all(items)
    await session.flush()
    point_by_item = {item.item_id: item.knowledge_point_id for item in snapshot.items}
    await record_observations(
        session,
        course_id=snapshot.course_id,
        user_id=user_id,
        observations=[
            (row.id, point_by_item[row.publication_item_id], row.status == "correct")
            for row in items
            if row.status != "unanswered"
        ],
    )
    question_by_item = {item.item_id: item.source_question_id for item in snapshot.items}
    await record_wrong_questions(
        session,
        user_id,
        attempt.submitted_at,
        [
            (question_by_item[row.publication_item_id], row.id)
            for row in items
            if row.status != "correct"
        ],
    )
    await session.flush()
    return attempt


async def submit(
    session: AsyncSession,
    *,
    user_id: UUID,
    publication_id: UUID,
    idempotency_key: str,
    answers: list[SubmittedAnswer],
) -> tuple[dict[str, Any], bool]:
    existing = await _by_key(session, user_id, idempotency_key)
    if existing is not None:
        return await _existing_result(session, existing, publication_id, answers), True

    course_id = await resolve_publication_course(session, publication_id=publication_id)
    await lock_m4_course(session, course_id)
    await lock_student(session, user_id)
    existing = await _by_key(session, user_id, idempotency_key)
    if existing is not None:
        return await _existing_result(session, existing, publication_id, answers), True

    if await ended_at(session, publication_id):
        raise ServiceError(409, "publication_ended", "该试卷已结束作答")
    snapshot = await load_for_grading(session, publication_id=publication_id, user_id=user_id)
    if snapshot.course_id != course_id:
        raise forbidden()
    previous = await session.scalar(
        select(OfficialAttempt.id).where(
            OfficialAttempt.publication_id == publication_id,
            OfficialAttempt.user_id == user_id,
        )
    )
    if previous is not None:
        raise ServiceError(409, "publication_already_submitted", "publication already submitted")
    graded = _grade(snapshot, answers)
    attempt = await _save_submission(
        session,
        user_id=user_id,
        snapshot=snapshot,
        graded=graded,
        idempotency_key=idempotency_key,
    )
    return await _result_data(session, attempt, snapshot), False


async def result(session: AsyncSession, *, actor: CurrentUser, attempt_id: UUID) -> dict[str, Any]:
    query = select(OfficialAttempt).where(OfficialAttempt.id == attempt_id)
    if "admin" not in actor.roles:
        own = OfficialAttempt.user_id == actor.user_id if "student" in actor.roles else false()
        if "teacher" in actor.roles:
            query = query.where(
                teacher_can_view_attempt(
                    actor.user_id, OfficialAttempt.publication_id, OfficialAttempt.user_id
                )
                | own
            )
        else:
            query = query.where(own)
    attempt = await session.scalar(query)
    if attempt is None:
        raise forbidden()
    course_id = await resolve_publication_course(session, publication_id=attempt.publication_id)
    await lock_m4_course(session, course_id)
    attempt = await session.scalar(query.execution_options(populate_existing=True))
    if attempt is None:
        raise forbidden()
    snapshot = await load_for_result(
        session, publication_id=attempt.publication_id, user_id=attempt.user_id
    )
    return await _result_data(session, attempt, snapshot)


async def history(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    student_id: UUID,
    page: int,
    page_size: int,
    course_id: UUID | None = None,
) -> dict[str, Any]:
    query = (
        select(OfficialAttempt, Publication)
        .join(Publication, Publication.id == OfficialAttempt.publication_id)
        .where(OfficialAttempt.user_id == student_id)
    )
    if course_id is not None:
        query = query.where(Publication.course_id == course_id)
    teacher_scope = "admin" not in actor.roles and not (
        "student" in actor.roles and actor.user_id == student_id
    )
    if teacher_scope:
        if "teacher" not in actor.roles:
            raise forbidden()
        query = query.where(
            teacher_can_view_attempt(actor.user_id, OfficialAttempt.publication_id, student_id)
        )
    elif await session.get(User, student_id) is None:
        raise forbidden()
    total = await session.scalar(select(count()).select_from(query.subquery())) or 0
    if teacher_scope and not total:
        # Allow an empty history for students in a current class taught by this teacher.
        related = await session.scalar(
            select(ClassMember.class_id)
            .join(ClassTeacher, ClassTeacher.class_id == ClassMember.class_id)
            .where(
                ClassMember.user_id == student_id,
                ClassTeacher.teacher_id == actor.user_id,
            )
            .limit(1)
        )
        if related is None:
            raise forbidden()
    rows = (
        await session.execute(
            query.order_by(OfficialAttempt.submitted_at.desc(), OfficialAttempt.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    item_counts: dict[UUID, tuple[int, int]] = {}
    if rows:
        counts = await session.execute(
            select(
                OfficialAttemptItem.attempt_id,
                count(OfficialAttemptItem.id),
                count(OfficialAttemptItem.id).filter(OfficialAttemptItem.status == "correct"),
            )
            .where(OfficialAttemptItem.attempt_id.in_([attempt.id for attempt, _ in rows]))
            .group_by(OfficialAttemptItem.attempt_id)
        )
        item_counts = {
            attempt_id: (questions, correct) for attempt_id, questions, correct in counts
        }
    return {
        "items": [
            {
                "attempt_id": attempt.id,
                "publication_id": publication.id,
                "course_id": publication.course_id,
                "title": publication.title,
                "total_score": attempt.total_score,
                "max_score": publication.total_score,
                "question_count": item_counts.get(attempt.id, (0, 0))[0],
                "correct_count": item_counts.get(attempt.id, (0, 0))[1],
                "submitted_at": _utc(attempt.submitted_at),
            }
            for attempt, publication in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


async def publication_results(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    publication_id: UUID,
    class_id: UUID,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    target = select(PublicationTarget.class_id).where(
        PublicationTarget.publication_id == publication_id,
        PublicationTarget.class_id == class_id,
    )
    if "admin" not in actor.roles:
        if "teacher" not in actor.roles:
            raise forbidden()
        target = target.join(
            ClassTeacher, ClassTeacher.class_id == PublicationTarget.class_id
        ).where(ClassTeacher.teacher_id == actor.user_id)
    if await session.scalar(target) is None:
        raise forbidden()
    query = (
        select(User, OfficialAttempt)
        .join(ClassMember, ClassMember.user_id == User.id)
        .join(UserRole, and_(UserRole.user_id == User.id, UserRole.role == "student"))
        .outerjoin(
            OfficialAttempt,
            and_(
                OfficialAttempt.user_id == User.id, OfficialAttempt.publication_id == publication_id
            ),
        )
        .where(ClassMember.class_id == class_id, target.exists())
    )
    total = await session.scalar(select(count()).select_from(query.subquery())) or 0
    rows = await session.execute(
        query.order_by(User.display_name, User.id).offset((page - 1) * page_size).limit(page_size)
    )
    return {
        "publication_id": publication_id,
        "class_id": class_id,
        "items": [
            {
                "student_id": user.id,
                "display_name": user.display_name,
                "attempt_id": attempt.id if attempt else None,
                "total_score": attempt.total_score if attempt else None,
                "submitted_at": _utc(attempt.submitted_at) if attempt else None,
            }
            for user, attempt in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


async def list_submission_status(
    session: AsyncSession, *, user_id: UUID, publication_ids: list[UUID]
) -> dict[UUID, dict[str, Any]]:
    """Batch status for A's authorized student publication list and detail."""
    if not publication_ids:
        return {}
    rows = await session.scalars(
        select(OfficialAttempt).where(
            OfficialAttempt.user_id == user_id, OfficialAttempt.publication_id.in_(publication_ids)
        )
    )
    attempts = {row.publication_id: row for row in rows}
    eligible = set(
        await session.scalars(
            select(PublicationTarget.publication_id)
            .join(ClassMember, ClassMember.class_id == PublicationTarget.class_id)
            .where(
                ClassMember.user_id == user_id,
                PublicationTarget.publication_id.in_(publication_ids),
            )
            .distinct()
        )
    )
    return {
        publication_id: {
            "submitted": publication_id in attempts,
            "can_submit": publication_id in eligible and publication_id not in attempts,
            "attempt_id": attempts[publication_id].id if publication_id in attempts else None,
        }
        for publication_id in publication_ids
    }
