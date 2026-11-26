"""Course BKT versions, persisted observations, replay and atomic rebuild."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC
from decimal import Decimal
from typing import Any, TypeVarTuple
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import Row, Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import max as sql_max

from ..core.security import CurrentUser
from ..db.learning_models import WrongQuestionRetry
from ..db.m4_models import (
    BKTEvent,
    BKTParameterVersion,
    OfficialAttempt,
    OfficialAttemptItem,
    OfficialMasterySnapshot,
)
from ..db.models import Course, PublicationItem, User
from ..engine.bkt import BKTParams
from ..engine.tracking import (
    BKT_ALGORITHM_VERSION,
    TrackingObservation,
    advance_mastery,
    replay_observations,
)
from .errors import ServiceError
from .m4_access import (
    forbidden,
    lock_m4_course,
    teacher_can_view_attempt,
    teacher_has_student_in_course,
)
from .permissions import ensure_course_teacher


async def _latest_config(session: AsyncSession, course_id: UUID) -> BKTParameterVersion:
    config = await session.scalar(
        select(BKTParameterVersion)
        .where(BKTParameterVersion.course_id == course_id)
        .order_by(BKTParameterVersion.version.desc())
        .limit(1)
    )
    if config is not None:
        return config
    created_at = await session.scalar(select(Course.created_at).where(Course.id == course_id))
    if created_at is None:
        raise forbidden()
    return BKTParameterVersion(
        id=uuid5(NAMESPACE_URL, f"ktrack:bkt-default:{course_id}"),
        course_id=course_id,
        version=1,
        params=asdict(BKTParams()),
        effective_at=created_at,
    )


async def _materialize_config(session: AsyncSession, config: BKTParameterVersion) -> None:
    if config not in session:
        session.add(config)
        await session.flush()


def _config_dict(config: BKTParameterVersion) -> dict[str, Any]:
    return {
        "course_id": config.course_id,
        "parameter_version_id": config.id,
        "version": config.version,
        "params": config.params,
        "effective_at": (
            config.effective_at.replace(tzinfo=UTC)
            if config.effective_at.tzinfo is None
            else config.effective_at
        ),
    }


async def _check_config_access(session: AsyncSession, actor: CurrentUser, course_id: UUID) -> None:
    if "admin" not in actor.roles:
        await ensure_course_teacher(session, teacher_id=actor.user_id, course_id=course_id)


async def get_config(
    session: AsyncSession, *, actor: CurrentUser, course_id: UUID
) -> dict[str, Any]:
    await _check_config_access(session, actor, course_id)
    return _config_dict(await _latest_config(session, course_id))


async def update_config(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    course_id: UUID,
    params: BKTParams,
    expected_version: int,
) -> dict[str, Any]:
    await lock_m4_course(session, course_id)
    await _check_config_access(session, actor, course_id)
    current = await _latest_config(session, course_id)
    if current.version != expected_version:
        raise ServiceError(
            409,
            "parameter_version_conflict",
            "course parameters changed",
            current_version=current.version,
        )
    await _materialize_config(session, current)
    new_config = BKTParameterVersion(
        course_id=course_id, version=current.version + 1, params=asdict(params)
    )
    session.add(new_config)
    await session.flush()
    return _config_dict(new_config)


async def _current_point_states(
    session: AsyncSession,
    *,
    course_id: UUID,
    user_id: UUID,
    points: set[UUID],
) -> dict[UUID, tuple[int, Decimal | None]]:
    latest = (
        select(
            BKTEvent.knowledge_point_id.label("point_id"), sql_max(BKTEvent.event_seq).label("seq")
        )
        .where(
            BKTEvent.course_id == course_id,
            BKTEvent.user_id == user_id,
            BKTEvent.knowledge_point_id.in_(points),
        )
        .group_by(BKTEvent.knowledge_point_id)
        .subquery()
    )
    rows = await session.execute(
        select(BKTEvent.knowledge_point_id, BKTEvent.event_seq, OfficialMasterySnapshot.mastery)
        .join(
            latest,
            (latest.c.point_id == BKTEvent.knowledge_point_id)
            & (latest.c.seq == BKTEvent.event_seq),
        )
        .outerjoin(OfficialMasterySnapshot, OfficialMasterySnapshot.event_id == BKTEvent.id)
        .where(BKTEvent.course_id == course_id, BKTEvent.user_id == user_id)
    )
    return {point_id: (seq, mastery) for point_id, seq, mastery in rows}


async def record_observations(
    session: AsyncSession,
    *,
    course_id: UUID,
    user_id: UUID,
    observations: Sequence[tuple[UUID, UUID, bool]],
    from_retry: bool = False,
) -> None:
    """Write events and snapshots in publication order under the caller's course lock."""
    if not observations:
        return
    config = await _latest_config(session, course_id)
    await _materialize_config(session, config)
    params = BKTParams(**config.params)
    states = await _current_point_states(
        session,
        course_id=course_id,
        user_id=user_id,
        points={point_id for _, point_id, _ in observations},
    )
    for source_id, point_id, correct in observations:
        seq, prior = states.get(point_id, (0, None))
        if seq and prior is None:
            raise RuntimeError("missing derived mastery state")
        mastery = advance_mastery(prior, correct=correct, params=params)
        event = BKTEvent(
            id=uuid4(),
            course_id=course_id,
            user_id=user_id,
            knowledge_point_id=point_id,
            attempt_item_id=None if from_retry else source_id,
            retry_id=source_id if from_retry else None,
            parameter_version_id=config.id,
            event_seq=seq + 1,
            algorithm_version=BKT_ALGORITHM_VERSION,
            correct=correct,
        )
        session.add(event)
        session.add(OfficialMasterySnapshot(event_id=event.id, mastery=mastery))
        states[point_id] = (seq + 1, mastery)


_Columns = TypeVarTuple("_Columns")


def with_observation_source(query: Select[*_Columns]) -> Select[*_Columns]:
    """Join the originating official attempt for a submission or a later correction."""
    return (
        query.outerjoin(WrongQuestionRetry, WrongQuestionRetry.id == BKTEvent.retry_id)
        .join(
            OfficialAttemptItem,
            OfficialAttemptItem.id
            == func.coalesce(BKTEvent.attempt_item_id, WrongQuestionRetry.source_attempt_item_id),
        )
        .join(OfficialAttempt, OfficialAttempt.id == OfficialAttemptItem.attempt_id)
    )


async def _replay_rows(
    session: AsyncSession, course_id: UUID, student_id: UUID, teacher_id: UUID | None = None
) -> Sequence[Row[BKTEvent, BKTParameterVersion, UUID, UUID, int]]:
    query = with_observation_source(
        select(
            BKTEvent,
            BKTParameterVersion,
            OfficialAttempt.id,
            PublicationItem.id,
            PublicationItem.position,
        )
        .select_from(BKTEvent)
        .join(BKTParameterVersion, BKTParameterVersion.id == BKTEvent.parameter_version_id)
    )
    query = (
        query.join(PublicationItem, PublicationItem.id == OfficialAttemptItem.publication_item_id)
        .where(BKTEvent.course_id == course_id, BKTEvent.user_id == student_id)
        .order_by(BKTEvent.knowledge_point_id, BKTEvent.event_seq)
    )
    if teacher_id is not None:
        query = query.where(
            teacher_can_view_attempt(teacher_id, OfficialAttempt.publication_id, student_id)
        )
    return (await session.execute(query)).all()


def _observation(event: BKTEvent, config: BKTParameterVersion) -> TrackingObservation:
    return TrackingObservation(
        event.event_seq, event.correct, BKTParams(**config.params), event.algorithm_version
    )


async def replay(
    session: AsyncSession, *, actor: CurrentUser, course_id: UUID, student_id: UUID
) -> dict[str, Any]:
    teacher_id = None
    if "admin" not in actor.roles and not (
        "student" in actor.roles and actor.user_id == student_id
    ):
        if "teacher" not in actor.roles or not await teacher_has_student_in_course(
            session, teacher_id=actor.user_id, student_id=student_id, course_id=course_id
        ):
            raise forbidden()
        teacher_id = actor.user_id
    if await session.get(Course, course_id) is None or await session.get(User, student_id) is None:
        raise forbidden()
    grouped: dict[UUID, list[tuple[BKTEvent, BKTParameterVersion, UUID, UUID, int]]] = defaultdict(
        list
    )
    for event, config, attempt_id, item_id, position in await _replay_rows(
        session, course_id, student_id, teacher_id
    ):
        grouped[event.knowledge_point_id].append((event, config, attempt_id, item_id, position))
    items = []
    for point_id, entries in grouped.items():
        values = replay_observations(_observation(event, config) for event, config, *_ in entries)
        items.append(
            {
                "knowledge_point_id": point_id,
                "events": [
                    {
                        "attempt_id": attempt_id,
                        "item_id": item_id,
                        "retry_id": event.retry_id,
                        "position": position,
                        "correct": event.correct,
                        "parameter_version_id": config.id,
                        "algorithm_version": event.algorithm_version,
                        "mastery": mastery,
                    }
                    for (event, config, attempt_id, item_id, position), mastery in zip(
                        entries, values, strict=True
                    )
                ],
            }
        )
    return {"student_id": student_id, "course_id": course_id, "items": items}


async def rebuild(
    session: AsyncSession, *, actor: CurrentUser, course_id: UUID, student_id: UUID
) -> dict[str, Any]:
    if "admin" not in actor.roles:
        raise forbidden()
    await lock_m4_course(session, course_id)
    if await session.get(User, student_id) is None:
        raise forbidden()
    rows = await _replay_rows(session, course_id, student_id)
    snapshots = {
        snapshot.event_id: snapshot
        for snapshot in await session.scalars(
            select(OfficialMasterySnapshot)
            .join(BKTEvent, BKTEvent.id == OfficialMasterySnapshot.event_id)
            .where(BKTEvent.course_id == course_id, BKTEvent.user_id == student_id)
        )
    }
    last: dict[UUID, Decimal] = {}
    for event, config, *_ in rows:
        observation = _observation(event, config)
        mastery = advance_mastery(
            last.get(event.knowledge_point_id),
            correct=observation.correct,
            params=observation.params,
            algorithm_version=observation.algorithm_version,
        )
        last[event.knowledge_point_id] = mastery
        if event.id in snapshots:
            snapshots[event.id].mastery = mastery
        else:
            session.add(OfficialMasterySnapshot(event_id=event.id, mastery=mastery))
    return {
        "course_id": course_id,
        "student_id": student_id,
        "status": "completed",
        "event_count": len(rows),
    }
