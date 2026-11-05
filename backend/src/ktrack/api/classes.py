"""班级与邀请码路由（M1）与班级授课教师管理（A-R3）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, get_current_user, require_roles
from ..db import get_session
from ..db.models import RoleName, UserRole
from ..services import auth as auth_service
from ..services import permissions as permissions_service
from .common import parse_uuid
from .schemas import (
    ClassCreateIn,
    ClassOut,
    ClassTeacherAddIn,
    ClassTeacherOut,
    InviteCodeOut,
    JoinClassIn,
)

router = APIRouter()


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


async def _class_teacher_manager(
    session: AsyncSession, *, class_id: str, actor: CurrentUser
) -> None:
    """管理员或本班已有授课教师可管理本班授课关系；其他身份 403。

    先锁本班行再鉴权，使管理员撤权与教师授权串行：撤权提交后本请求重新判定即
    403，不会在失权状态下继续写入（D 验收「并发撤权」项）。
    """
    class_uuid = parse_uuid(class_id)
    await permissions_service.lock_class(session, class_id=class_uuid)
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
    removed = await permissions_service.remove_class_teacher(
        session, class_id=parse_uuid(class_id), teacher_id=parse_uuid(teacher_id)
    )
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="not a class teacher")
    await session.commit()
