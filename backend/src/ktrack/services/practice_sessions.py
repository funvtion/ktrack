"""Server-side state for formal answering across tabs and devices."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from ..core.security import CurrentUser
from ..db.m4_models import OfficialAttempt, OfficialPracticeSession
from ..db.models import ClassTeacher, Publication, PublicationTarget
from .errors import ServiceError
from .m4_access import forbidden, lock_m4_course, lock_student
from .publication_snapshot import resolve_publication_course


async def start(session: AsyncSession, user_id: UUID, publication_id: UUID) -> None:
    await lock_student(session, user_id)
    if await session.get(OfficialPracticeSession, (user_id, publication_id)) is None:
        session.add(OfficialPracticeSession(user_id=user_id, publication_id=publication_id))


async def state(session: AsyncSession, user_id: UUID) -> tuple[bool, int]:
    """Return the active flag and a monotonic marker for new exam entries."""
    active = (
        select(OfficialPracticeSession.publication_id)
        .join(Publication, Publication.id == OfficialPracticeSession.publication_id)
        .where(
            OfficialPracticeSession.user_id == user_id,
            Publication.ended_at.is_(None),
            ~select(OfficialAttempt.id)
            .where(
                OfficialAttempt.user_id == user_id,
                OfficialAttempt.publication_id == OfficialPracticeSession.publication_id,
            )
            .exists(),
        )
        .exists()
    )
    opened = (
        select(count())
        .select_from(OfficialPracticeSession)
        .where(OfficialPracticeSession.user_id == user_id)
        .scalar_subquery()
    )
    lock, generation = (await session.execute(select(active, opened))).one()
    return bool(lock), int(generation)


async def guard_ai(session: AsyncSession, user_id: UUID, previous: int | None = None) -> int:
    await lock_student(session, user_id)
    active, generation = await state(session, user_id)
    if active or (previous is not None and previous != generation):
        raise ServiceError(
            409, "official_practice_active", "正式作答期间暂停使用 AI，请在作答结束后重试"
        )
    return generation


async def ended_at(session: AsyncSession, publication_id: UUID) -> datetime | None:
    value = await session.scalar(
        select(Publication.ended_at).where(Publication.id == publication_id)
    )
    return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


async def can_end(
    session: AsyncSession, actor_id: UUID, roles: list[str], publication_id: UUID
) -> bool:
    if "admin" in roles:
        return True
    targets = set(
        await session.scalars(
            select(PublicationTarget.class_id).where(
                PublicationTarget.publication_id == publication_id
            )
        )
    )
    grants = set(
        await session.scalars(
            select(ClassTeacher.class_id).where(
                ClassTeacher.teacher_id == actor_id, ClassTeacher.class_id.in_(targets)
            )
        )
    )
    return bool(targets) and targets <= grants


async def end_publication(
    session: AsyncSession, actor: CurrentUser, publication_id: UUID
) -> datetime:
    course_id = await resolve_publication_course(session, publication_id=publication_id)
    await lock_m4_course(session, course_id)
    if not await can_end(session, actor.user_id, list(actor.roles), publication_id):
        raise forbidden()
    publication = await session.get(Publication, publication_id)
    if publication is None:
        raise forbidden()
    if publication.ended_at is None:
        publication.ended_at = datetime.now(UTC)
    return (
        publication.ended_at.replace(tzinfo=UTC)
        if publication.ended_at.tzinfo is None
        else publication.ended_at
    )
