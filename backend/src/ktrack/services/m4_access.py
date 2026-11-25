"""Authorization predicates shared by official results and tracing."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import ColumnElement, SQLColumnExpression, join, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ClassGroup, ClassMember, ClassTeacher, PublicationTarget, User
from .errors import ServiceError
from .permissions import lock_course


def forbidden() -> ServiceError:
    return ServiceError(403, "forbidden", "resource not accessible")


async def lock_m4_course(session: AsyncSession, course_id: UUID) -> None:
    if not await lock_course(session, course_id=course_id):
        raise forbidden()


async def lock_student(session: AsyncSession, user_id: UUID) -> None:
    """Serialize same-user submissions across courses for the user-wide idempotency key."""
    if await session.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
        raise forbidden()


def teacher_can_view_attempt(
    teacher_id: UUID,
    publication_id: UUID | SQLColumnExpression[UUID],
    student_id: UUID | SQLColumnExpression[UUID],
) -> ColumnElement[bool]:
    return (
        select(ClassMember.class_id)
        .select_from(
            join(PublicationTarget, ClassMember, PublicationTarget.class_id == ClassMember.class_id)
        )
        .join(ClassTeacher, ClassTeacher.class_id == ClassMember.class_id)
        .where(
            PublicationTarget.publication_id == publication_id,
            ClassTeacher.teacher_id == teacher_id,
            ClassMember.user_id == student_id,
        )
        .correlate_except(PublicationTarget, ClassMember, ClassTeacher)
        .exists()
    )


async def teacher_has_student_in_course(
    session: AsyncSession, *, teacher_id: UUID, student_id: UUID, course_id: UUID
) -> bool:
    return bool(
        await session.scalar(
            select(
                select(ClassMember.class_id)
                .join(ClassTeacher, ClassTeacher.class_id == ClassMember.class_id)
                .join(ClassGroup, ClassGroup.id == ClassMember.class_id)
                .where(
                    ClassGroup.course_id == course_id,
                    ClassTeacher.teacher_id == teacher_id,
                    ClassMember.user_id == student_id,
                )
                .exists()
            )
        )
    )
