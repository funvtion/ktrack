"""Read scopes shared by the learning and analytics APIs."""

from uuid import UUID

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser
from ..db.models import ClassGroup, ClassMember, ClassTeacher, User, UserRole
from .m4_access import forbidden
from .permissions import lock_class


async def class_scope(
    session: AsyncSession, actor: CurrentUser, class_id: UUID, *, write: bool = False
) -> ClassGroup:
    if not {"admin", "teacher"}.intersection(actor.roles):
        raise forbidden()
    if write:
        await lock_class(session, class_id=class_id)
    query = select(ClassGroup).where(ClassGroup.id == class_id)
    if "admin" not in actor.roles:
        query = query.join(ClassTeacher, ClassTeacher.class_id == ClassGroup.id).where(
            ClassTeacher.teacher_id == actor.user_id
        )
    group = await session.scalar(query)
    if group is None:
        raise forbidden()
    return group


async def student_scope(
    session: AsyncSession,
    actor: CurrentUser,
    student_id: UUID,
    *,
    class_id: UUID | None = None,
) -> User:
    if "admin" not in actor.roles and not (
        "student" in actor.roles and actor.user_id == student_id and class_id is None
    ):
        if "teacher" not in actor.roles:
            raise forbidden()
        shared = (
            select(ClassMember.class_id)
            .join(ClassTeacher, ClassTeacher.class_id == ClassMember.class_id)
            .where(ClassMember.user_id == student_id, ClassTeacher.teacher_id == actor.user_id)
        )
        if class_id is not None:
            shared = shared.where(ClassMember.class_id == class_id)
        if await session.scalar(shared.limit(1)) is None:
            raise forbidden()
    if class_id is not None and await session.get(ClassMember, (class_id, student_id)) is None:
        raise forbidden()
    student = await session.scalar(
        select(User)
        .join(UserRole, UserRole.user_id == User.id)
        .where(User.id == student_id, UserRole.role == "student")
    )
    if student is None:
        raise forbidden()
    return student


def class_students(class_id: UUID) -> Select[UUID]:
    return (
        select(ClassMember.user_id)
        .join(UserRole, UserRole.user_id == ClassMember.user_id)
        .where(ClassMember.class_id == class_id, UserRole.role == "student")
    )
