"""/api/v1 课程管理路由（M2 完整功能包，A）。

新增接口统一使用 ``{"error": {"code","message","details"}}``；旧接口保持原结构。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..services import courses as courses_service
from ..services.audit import write_management_audit
from .errors import M2Route
from .schemas import (
    CourseCreateIn,
    CourseDetailOut,
    CourseListItemOut,
    CourseListOut,
    CourseUpdateIn,
    M2ErrorOut,
)

router = APIRouter(route_class=M2Route)

_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": M2ErrorOut} for code in (401, 403, 409, 422)
}


@router.get(
    "/courses",
    response_model=CourseListOut,
    responses={401: {"model": M2ErrorOut}, 403: {"model": M2ErrorOut}, 422: {"model": M2ErrorOut}},
    summary="课程列表（按角色过滤可见范围，分页）",
)
async def list_courses(  # pylint: disable=too-many-positional-arguments
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    semester: str | None = Query(default=None),
    q: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "student", "admin")),
) -> CourseListOut:
    items, total = await courses_service.list_courses(
        session,
        user_id=current.user_id,
        roles=current.roles,
        page=page,
        page_size=page_size,
        semester=semester,
        keyword=q,
    )
    return CourseListOut(
        items=[CourseListItemOut(**item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/courses/{course_id}",
    response_model=CourseDetailOut,
    responses={401: {"model": M2ErrorOut}, 403: {"model": M2ErrorOut}, 422: {"model": M2ErrorOut}},
    summary="课程详情（含知识点数、题目数、班级数）",
)
async def get_course(
    course_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "student", "admin")),
) -> CourseDetailOut:
    data = await courses_service.course_detail(
        session, user_id=current.user_id, roles=current.roles, course_id=course_id
    )
    return CourseDetailOut(**data)


@router.post(
    "/courses",
    response_model=CourseListItemOut,
    status_code=status.HTTP_201_CREATED,
    responses=_ERRORS,
    summary="创建课程（创建人即负责人）",
)
async def create_course(
    payload: CourseCreateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> CourseListItemOut:
    try:
        data = await courses_service.create_course(
            session,
            user_id=current.user_id,
            code=payload.code,
            name=payload.name,
            semester=payload.semester,
        )
        write_management_audit(
            session,
            actor=current,
            action="course.create",
            object_type="course",
            object_id=data["id"],
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return CourseListItemOut(**data)


@router.put(
    "/courses/{course_id}",
    response_model=CourseListItemOut,
    responses=_ERRORS,
    summary="修改课程（仅负责人或管理员；code 不可编辑）",
)
async def update_course(
    course_id: UUID,
    payload: CourseUpdateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> CourseListItemOut:
    try:
        data = await courses_service.update_course(
            session,
            user_id=current.user_id,
            roles=current.roles,
            course_id=course_id,
            name=payload.name,
            semester=payload.semester,
        )
        write_management_audit(
            session,
            actor=current,
            action="course.update",
            object_type="course",
            object_id=course_id,
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return CourseListItemOut(**data)


@router.delete(
    "/courses/{course_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_ERRORS,
    summary="删除课程（负责人或管理员；有引用返回 409）",
)
async def delete_course(
    course_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> None:
    try:
        await courses_service.delete_course(
            session, user_id=current.user_id, roles=current.roles, course_id=course_id
        )
        write_management_audit(
            session,
            actor=current,
            action="course.delete",
            object_type="course",
            object_id=course_id,
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
