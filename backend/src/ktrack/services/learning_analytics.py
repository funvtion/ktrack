"""Class and student analytics over official submissions and BKT observations."""

from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Row, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import coalesce, count

from ..core.security import CurrentUser
from ..db.learning_models import WrongQuestionRetry
from ..db.m4_models import BKTEvent, OfficialAttempt, OfficialMasterySnapshot
from ..db.models import (
    ClassGroup,
    ClassMember,
    KnowledgePoint,
    Publication,
    PublicationTarget,
    User,
)
from .knowledge_tracing import with_observation_source
from .learning_access import class_scope, class_students, student_scope
from .m4_access import teacher_can_view_attempt
from .wrong_book import utc_time

SHANGHAI = timezone(timedelta(hours=8))


def latest_mastery_query() -> Any:
    return select(
        BKTEvent.user_id,
        BKTEvent.knowledge_point_id,
        OfficialMasterySnapshot.mastery,
        func.row_number()
        .over(
            partition_by=(BKTEvent.user_id, BKTEvent.knowledge_point_id),
            order_by=BKTEvent.event_seq.desc(),
        )
        .label("rank"),
    ).join(OfficialMasterySnapshot, OfficialMasterySnapshot.event_id == BKTEvent.id)


def _class_target(class_id: UUID) -> Any:
    return (
        select(PublicationTarget.class_id)
        .where(
            PublicationTarget.class_id == class_id,
            PublicationTarget.publication_id == OfficialAttempt.publication_id,
        )
        .correlate(OfficialAttempt)
        .exists()
    )


def _class_mastery_query(group: ClassGroup) -> Any:
    return with_observation_source(latest_mastery_query()).where(
        BKTEvent.user_id.in_(class_students(group.id)),
        BKTEvent.course_id == group.course_id,
        _class_target(group.id),
    )


async def member_roster(session: AsyncSession, group: ClassGroup) -> list[dict[str, Any]]:
    latest = _class_mastery_query(group).subquery()
    averages = (
        select(latest.c.user_id, func.avg(latest.c.mastery).label("avg_mastery"))
        .where(latest.c.rank == 1)
        .group_by(latest.c.user_id)
        .subquery()
    )
    rows = await session.execute(
        select(
            User.id, User.username, User.display_name, ClassMember.joined_at, averages.c.avg_mastery
        )
        .join(ClassMember, ClassMember.user_id == User.id)
        .outerjoin(averages, averages.c.user_id == User.id)
        .where(ClassMember.class_id == group.id, User.id.in_(class_students(group.id)))
        .order_by(ClassMember.joined_at, User.id)
    )
    return [
        {
            "user_id": user_id,
            "username": username,
            "display_name": name,
            "joined_at": utc_time(joined_at),
            "avg_mastery": float(average) if average is not None else None,
        }
        for user_id, username, name, joined_at, average in rows
    ]


async def mastery_table(
    session: AsyncSession, actor: CurrentUser, class_id: UUID
) -> dict[str, Any]:
    group = await class_scope(session, actor, class_id)
    students = (
        await session.execute(
            select(User.id, User.display_name)
            .where(User.id.in_(class_students(group.id)))
            .order_by(User.display_name, User.id)
        )
    ).all()
    points = (
        await session.execute(
            select(KnowledgePoint.id, KnowledgePoint.name)
            .where(KnowledgePoint.course_id == group.course_id)
            .order_by(KnowledgePoint.code, KnowledgePoint.id)
        )
    ).all()
    latest = _class_mastery_query(group).subquery()
    values = {
        (user_id, point_id): float(value)
        for user_id, point_id, value in await session.execute(
            select(latest.c.user_id, latest.c.knowledge_point_id, latest.c.mastery).where(
                latest.c.rank == 1
            )
        )
    }
    return {
        "class_id": group.id,
        "class_name": group.name,
        "knowledge": [{"id": point_id, "name": name} for point_id, name in points],
        "students": [{"id": student_id, "name": name} for student_id, name in students],
        "cells": [
            {
                "student_id": student_id,
                "knowledge_id": point_id,
                "mastery": values.get((student_id, point_id)),
            }
            for student_id, _ in students
            for point_id, _ in points
        ],
    }


async def grade_summary(session: AsyncSession, group: ClassGroup) -> dict[str, Any]:
    percentage = 100 * OfficialAttempt.total_score / func.nullif(Publication.total_score, 0)
    rows = (
        await session.execute(
            select(
                User.id,
                User.display_name,
                func.avg(percentage),
                count(percentage),
                count(percentage).filter(percentage >= 60),
            )
            .select_from(OfficialAttempt)
            .join(User, User.id == OfficialAttempt.user_id)
            .join(Publication, Publication.id == OfficialAttempt.publication_id)
            .where(
                User.id.in_(class_students(group.id)),
                _class_target(group.id),
                Publication.total_score > 0,
            )
            .group_by(User.id, User.display_name)
            .order_by(func.avg(percentage).desc(), User.display_name, User.id)
        )
    ).all()
    size = await session.scalar(select(count()).select_from(class_students(group.id).subquery()))
    attempts = sum(row[3] for row in rows)
    ranking = []
    previous, rank = None, 0
    for index, (student_id, name, average, submission_count, _) in enumerate(rows, 1):
        if average != previous:
            rank, previous = index, average
        ranking.append(
            {
                "rank": rank,
                "student_id": student_id,
                "name": name,
                "average_score": round(float(average), 2),
                "attempts": submission_count,
            }
        )
    return {
        "class_id": group.id,
        "class_name": group.name,
        "student_count": size,
        "ranking": ranking,
        "average_score": (
            round(float(sum(row[2] * row[3] for row in rows) / attempts), 2) if attempts else None
        ),
        "pass_rate": sum(row[4] for row in rows) / attempts if attempts else None,
    }


async def learning_curve(
    session: AsyncSession,
    actor: CurrentUser,
    student_id: UUID,
    days: int,
    class_id: UUID | None,
    *,
    course_id: UUID | None = None,
) -> dict[str, Any]:
    student = await student_scope(session, actor, student_id, class_id=class_id)
    cutoff = datetime.now(SHANGHAI).date() - timedelta(days=days - 1)
    start = datetime.combine(cutoff, datetime.min.time(), SHANGHAI).astimezone(UTC)
    observed_at = coalesce(WrongQuestionRetry.created_at, OfficialAttempt.submitted_at)
    query = with_observation_source(
        select(
            BKTEvent.knowledge_point_id,
            KnowledgePoint.name,
            observed_at,
            OfficialMasterySnapshot.mastery,
        )
        .select_from(BKTEvent)
        .join(OfficialMasterySnapshot, OfficialMasterySnapshot.event_id == BKTEvent.id)
        .join(KnowledgePoint, KnowledgePoint.id == BKTEvent.knowledge_point_id)
    ).where(BKTEvent.user_id == student.id, observed_at >= start)
    if course_id is not None:
        query = query.where(BKTEvent.course_id == course_id)
    if class_id is not None:
        query = query.where(_class_target(class_id))
    elif "admin" not in actor.roles and (
        actor.user_id != student.id or "student" not in actor.roles
    ):
        query = query.where(
            teacher_can_view_attempt(actor.user_id, OfficialAttempt.publication_id, student.id)
        )
    rows = await session.execute(query.order_by(BKTEvent.event_seq))
    return {"student_id": student.id, "student_name": student.display_name, **_daily_series(rows)}


def _daily_series(rows: Iterable[Row[UUID, str, datetime, Decimal]]) -> dict[str, Any]:
    points: dict[tuple[UUID, str], dict[date, float]] = defaultdict(dict)
    for point_id, name, timestamp, mastery in rows:
        day = utc_time(timestamp).astimezone(SHANGHAI).date()
        points[(point_id, name)][day] = float(mastery)
    daily: dict[date, list[float]] = defaultdict(list)
    series = []
    for (point, name), values in sorted(points.items(), key=lambda item: (item[0][1], item[0][0])):
        for day, value in values.items():
            daily[day].append(value)
        series.append(
            {
                "knowledge_id": point,
                "knowledge_name": name,
                "points": [
                    {"date": day, "mastery": value} for day, value in sorted(values.items())
                ],
            }
        )
    return {
        "by_knowledge": series,
        "overall": [
            {"date": day, "mastery": sum(values) / len(values)}
            for day, values in sorted(daily.items())
        ],
    }
