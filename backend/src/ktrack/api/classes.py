"""班级与邀请码路由（M1）与班级授课教师管理（A-R3）。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, get_current_user, require_roles
from ..db import get_session
from ..db.models import ClassGroup, ClassTeacher, RoleName, UserRole
from ..services import auth as auth_service
from ..services import learning_analytics
from ..services import permissions as permissions_service
from ..services.errors import ServiceError
from ..services.learning_access import class_scope
from .common import parse_uuid
from .schemas import (
    ClassCreateIn,
    ClassInviteCodeOut,
    ClassMemberOut,
    ClassOut,
    ClassSummaryOut,
    ClassTeacherAddIn,
    ClassTeacherOut,
    InviteCodeOut,
    JoinClassIn,
)

router = APIRouter()


@router.get(
    "/classes",
    response_model=list[ClassSummaryOut],
    summary="班级列表（管理员全量，教师按授课关系，学生按所在班）",
)
async def list_classes(
    course_id: UUID | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(get_current_user),
) -> list[ClassSummaryOut]:
    data = await auth_service.list_classes(
        session,
        actor_id=current.user_id,
        roles=list(current.roles),
        course_id=course_id,
    )
    return [ClassSummaryOut(**row) for row in data]


@router.post(
    "/classes",
    response_model=ClassOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建班级（本课程负责人/授课教师/管理员）",
)
async def create_class(
    payload: ClassCreateIn,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> ClassOut:
    data = await auth_service.create_class(
        session,
        teacher_id=teacher.user_id,
        course_id=payload.course_id,
        name=payload.name,
        is_admin="admin" in teacher.roles,
    )
    return ClassOut(**data)


@router.post("/classes/join", summary="通过邀请码加入班级")
async def join_class(
    payload: JoinClassIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(get_current_user),
) -> dict:
    return await auth_service.join_class(session, code=payload.code, user_id=current.user_id)


async def _managed_class(
    class_id: UUID,
    session: AsyncSession = Depends(get_session),
    actor: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> ClassGroup:
    try:
        return await class_scope(session, actor, class_id)
    except ServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail="班级不存在或无权管理") from exc


@router.get(
    "/classes/{class_id}/members",
    response_model=list[ClassMemberOut],
    summary="读取班级名册（本班授课教师/管理员）",
)
async def get_class_members(
    group: ClassGroup = Depends(_managed_class),
    session: AsyncSession = Depends(get_session),
) -> list[ClassMemberOut]:
    return [ClassMemberOut(**row) for row in await learning_analytics.member_roster(session, group)]


@router.delete(
    "/classes/{class_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="移除成员（本班授课教师/管理员）",
)
async def remove_member(
    class_id: str,
    member_id: str,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> None:
    await auth_service.remove_member(
        session,
        class_id=parse_uuid(class_id),
        member_id=parse_uuid(member_id),
        actor_id=teacher.user_id,
        is_admin="admin" in teacher.roles,
    )


@router.get(
    "/classes/{class_id}/invite-codes",
    response_model=list[ClassInviteCodeOut],
    summary="读取班级邀请码（本班授课教师/管理员）",
)
async def get_class_invite_codes(
    group: ClassGroup = Depends(_managed_class),
    session: AsyncSession = Depends(get_session),
) -> list[ClassInviteCodeOut]:
    return [
        ClassInviteCodeOut(**row) for row in await auth_service.list_invite_codes(session, group)
    ]


@router.post(
    "/classes/{class_id}/invite-codes",
    response_model=InviteCodeOut,
    status_code=status.HTTP_201_CREATED,
    summary="生成邀请码（本班授课教师/管理员）",
)
async def create_invite_code(
    class_id: str,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> InviteCodeOut:
    data = await auth_service.create_invite_code(
        session,
        class_id=parse_uuid(class_id),
        teacher_id=teacher.user_id,
        is_admin="admin" in teacher.roles,
    )
    return InviteCodeOut(**data)


@router.delete(
    "/invite-codes/{code}",
    response_model=InviteCodeOut,
    summary="撤销邀请码（本班授课教师/管理员）",
)
async def revoke_invite_code(
    code: str,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> InviteCodeOut:
    data = await auth_service.revoke_invite_code(
        session, code=code, teacher_id=teacher.user_id, is_admin="admin" in teacher.roles
    )
    return InviteCodeOut(**data)


# ================================================================ A-R3 班级授课教师管理


async def _lock_class_course(session: AsyncSession, *, class_uuid: UUID) -> None:
    """授课关系增删前持课程锁（契约第 7 节，D-C04）。

    锁前经班级定位 ``classes.course_id``；班级不存在 404，课程行不存在 403（不探测）。
    授权仍由 ``add_class_teacher`` / ``remove_class_teacher`` 内嵌的同权条件写兜底，
    课程锁只提供与入退班、发布、提交一致的线性化点。
    """
    course_id = await session.scalar(
        select(ClassGroup.course_id).where(ClassGroup.id == class_uuid)
    )
    if course_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="class not found")
    if not await permissions_service.lock_course(session, course_id=course_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="course unavailable")


async def _class_teacher_manager(
    session: AsyncSession, *, class_id: str, actor: CurrentUser
) -> None:
    """管理员或本班已有授课教师可管理本班授课关系；其他身份 403。

    这里做入口快速拒绝；真正的并发保护由写入语句内嵌的同权条件完成
    （见 ``permissions.add_class_teacher`` / ``remove_class_teacher``），
    保证撤权完成后不会再写入。
    """
    class_uuid = parse_uuid(class_id)
    if "admin" not in actor.roles and not await permissions_service.is_class_teacher(
        session, class_id=class_uuid, teacher_id=actor.user_id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")


@router.post(
    "/classes/{class_id}/teachers",
    response_model=ClassTeacherOut,
    status_code=status.HTTP_201_CREATED,
    summary="添加本班授课教师（本班授课教师/管理员）",
)
async def add_class_teacher(
    class_id: str,
    payload: ClassTeacherAddIn,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> ClassTeacherOut:
    await _class_teacher_manager(session, class_id=class_id, actor=teacher)
    class_uuid = parse_uuid(class_id)
    await _lock_class_course(session, class_uuid=class_uuid)
    role = await session.scalar(
        select(UserRole.role).where(
            UserRole.user_id == payload.teacher_id, UserRole.role == RoleName.TEACHER.value
        )
    )
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="target is not a teacher"
        )
    added = await permissions_service.add_class_teacher(
        session,
        class_id=class_uuid,
        teacher_id=payload.teacher_id,
        created_by=teacher.user_id,
        actor_id=teacher.user_id,
        require_authorization="admin" not in teacher.roles,
    )
    if not added:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="already a class teacher")
    await session.commit()
    rows = await permissions_service.list_class_teachers(session, class_id=class_uuid)
    row = next(r for r in rows if r["teacher_id"] == payload.teacher_id)
    return ClassTeacherOut(**row)


@router.delete(
    "/classes/{class_id}/teachers/{teacher_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="移除本班授课教师（本班授课教师/管理员）",
)
async def remove_class_teacher(
    class_id: str,
    teacher_id: str,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> None:
    await _class_teacher_manager(session, class_id=class_id, actor=teacher)
    class_uuid = parse_uuid(class_id)
    await _lock_class_course(session, class_uuid=class_uuid)
    target_uuid = parse_uuid(teacher_id)
    removed = await permissions_service.remove_class_teacher(
        session,
        class_id=class_uuid,
        teacher_id=target_uuid,
        actor_id=teacher.user_id,
        require_authorization="admin" not in teacher.roles,
    )
    if not removed:
        # 关系存在但操作者此刻已失权 → 403；目标关系本身不存在 → 404
        still_there = await session.scalar(
            select(ClassTeacher.teacher_id).where(
                ClassTeacher.class_id == class_uuid,
                ClassTeacher.teacher_id == target_uuid,
            )
        )
        if still_there is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not a class teacher")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    await session.commit()
