"""/api/v1 授课关系只读路由（A 授课权限基础批次）。

本轮只发布只读查询；授课关系建立/变更的写入口按交接约定 0.3.2，
等组长确认流程后再发布。教师只能查看自己授课的课程；管理员可查看任意课程。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..db.models import ClassTeacher
from ..services import permissions as permissions_service
from .common import parse_uuid
from .schemas import ClassTeacherOut, CourseTeacherOut, TeachingCourseOut

router = APIRouter()


@router.get(
    "/courses/{course_id}/teachers",
    response_model=list[CourseTeacherOut],
    summary="课程授课教师列表（本课授课教师/管理员）",
)
async def list_teachers(
    course_id: str,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> list[CourseTeacherOut]:
    course_uuid = parse_uuid(course_id)
    if "admin" not in current.roles:
        await permissions_service.ensure_course_teacher(
            session, teacher_id=current.user_id, course_id=course_uuid
        )
    return [
        CourseTeacherOut(**row)
        for row in await permissions_service.list_course_teachers(session, course_id=course_uuid)
    ]


@router.get(
    "/classes/{class_id}/teachers",
    response_model=list[ClassTeacherOut],
    summary="班级授课教师列表（本班授课教师/管理员）",
)
async def list_class_teachers(
    class_id: str,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> list[ClassTeacherOut]:
    class_uuid = parse_uuid(class_id)
    if "admin" not in current.roles:
        # 教师只能看自己授课的班级；管理员可看任意班级。
        row = await session.execute(
            select(ClassTeacher).where(
                ClassTeacher.class_id == class_uuid,
                ClassTeacher.teacher_id == current.user_id,
            )
        )
        if row.first() is None:
            raise HTTPException(status_code=403, detail="not a class teacher")
    return [
        ClassTeacherOut(**row)
        for row in await permissions_service.list_class_teachers(session, class_id=class_uuid)
    ]


@router.get(
    "/users/me/teaching-courses",
    response_model=list[TeachingCourseOut],
    summary="我的授课课程（教师）",
)
async def my_teaching_courses(
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> list[TeachingCourseOut]:
    rows = await permissions_service.list_teaching_courses(session, teacher_id=current.user_id)
    return [TeachingCourseOut(**row) for row in rows]
