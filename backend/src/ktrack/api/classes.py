"""/api/v1 班级与邀请码路由（M1）。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, get_current_user, require_roles
from ..db import get_session
from ..services import auth as auth_service
from .schemas import ClassCreateIn, ClassOut, InviteCodeOut, JoinClassIn

router = APIRouter()


def _uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="invalid uuid") from exc


@router.post(
    "/classes",
    response_model=ClassOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建班级（教师）",
)
async def create_class(
    payload: ClassCreateIn,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> ClassOut:
    data = await auth_service.create_class(
        session, teacher_id=teacher.user_id, course_id=payload.course_id, name=payload.name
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
    summary="移除成员（本班教师）",
)
async def remove_member(
    class_id: str,
    member_id: str,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> None:
    await auth_service.remove_member(
        session, class_id=_uuid(class_id), member_id=_uuid(member_id), actor_id=teacher.user_id
    )


@router.post(
    "/classes/{class_id}/invite-codes",
    response_model=InviteCodeOut,
    status_code=status.HTTP_201_CREATED,
    summary="生成邀请码（本班教师）",
)
async def create_invite_code(
    class_id: str,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> InviteCodeOut:
    data = await auth_service.create_invite_code(
        session, class_id=_uuid(class_id), teacher_id=teacher.user_id
    )
    return InviteCodeOut(**data)


@router.delete(
    "/invite-codes/{code}", response_model=InviteCodeOut, summary="撤销邀请码（本班教师）"
)
async def revoke_invite_code(
    code: str,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> InviteCodeOut:
    data = await auth_service.revoke_invite_code(session, code=code, teacher_id=teacher.user_id)
    return InviteCodeOut(**data)
