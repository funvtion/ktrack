"""公共课程授课权限服务（A 授课权限基础批次）。

契约（供 A/B/C/D 统一调用）：

- ``is_course_teacher(session, *, teacher_id, course_id) -> bool``：查询授课权。
- ``ensure_course_teacher(session, *, teacher_id, course_id) -> None``：无授课权抛
  ``403 not a course teacher``。不区分“课程不存在”与“不是授课教师”，避免探测。
- ``list_course_teacher_ids(session, *, course_id) -> list[UUID]``：按建立时间升序返回。
- ``add_course_teacher(...) -> bool``：已存在返回 False，不抛错；新建返回 True。
- ``remove_course_teacher(...) -> bool``：不存在返回 False。
- ``backfill_course_teachers(session) -> int``：旧教师回填，为每个已有课程的 owner
  建立授课关系，幂等，返回新增行数。

设计要点：

- ``courses.owner_id`` 只表示管理归属，不能替代授课证明；本模块的判定唯一依据
  ``course_teachers`` 表（一课多师、一师多课）。
- 仅 owner、仅班级成员不自动获得授课权；要获得权限必须先建立授课关系。
- 写入口（add/remove）按交接约定 0.3.2 等待组长确认建立/变更流程后再挂路由，
  服务层已实现并测试，避免教师自行关联到其他课程班级而获得题库权限。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Course, CourseTeacher, User

NOT_TEACHER_DETAIL = "not a course teacher"


async def is_course_teacher(session: AsyncSession, *, teacher_id: UUID, course_id: UUID) -> bool:
    """teacher_id 是否是 course_id 的授课教师。"""
    row = await session.get(CourseTeacher, {"course_id": course_id, "teacher_id": teacher_id})
    return row is not None


async def ensure_course_teacher(
    session: AsyncSession, *, teacher_id: UUID, course_id: UUID
) -> None:
    """无授课权时抛 403；课程不存在也按同一 403 处理。"""
    if not await is_course_teacher(session, teacher_id=teacher_id, course_id=course_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_TEACHER_DETAIL)


async def list_course_teacher_ids(session: AsyncSession, *, course_id: UUID) -> list[UUID]:
    """该课程全部授课教师 ID，按建立时间升序。"""
    rows = await session.scalars(
        select(CourseTeacher.teacher_id)
        .where(CourseTeacher.course_id == course_id)
        .order_by(CourseTeacher.created_at, CourseTeacher.teacher_id)
    )
    return list(rows)


async def list_course_teachers(
    session: AsyncSession, *, course_id: UUID
) -> list[dict[str, object]]:
    """该课程授课教师（含姓名与建立时间），供只读 API 使用。"""
    rows = await session.execute(
        select(CourseTeacher, User.display_name)
        .join(User, User.id == CourseTeacher.teacher_id)
        .where(CourseTeacher.course_id == course_id)
        .order_by(CourseTeacher.created_at, CourseTeacher.teacher_id)
    )
    return [
        {
            "teacher_id": relation.teacher_id,
            "display_name": display_name,
            "created_at": relation.created_at,
        }
        for relation, display_name in rows
    ]


async def list_teaching_courses(
    session: AsyncSession, *, teacher_id: UUID
) -> list[dict[str, object]]:
    """teacher_id 的全部授课课程（一师多课），按名称排序。"""
    rows = await session.execute(
        select(Course, CourseTeacher.created_at)
        .join(CourseTeacher, CourseTeacher.course_id == Course.id)
        .where(CourseTeacher.teacher_id == teacher_id)
        .order_by(Course.code)
    )
    return [
        {
            "course_id": course.id,
            "code": course.code,
            "name": course.name,
            "semester": course.semester,
            "created_at": created_at,
        }
        for course, created_at in rows
    ]


async def add_course_teacher(
    session: AsyncSession,
    *,
    course_id: UUID,
    teacher_id: UUID,
    created_by: UUID,
) -> bool:
    """建立授课关系；已存在返回 False（幂等，不抛错）。"""
    if await is_course_teacher(session, teacher_id=teacher_id, course_id=course_id):
        return False
    session.add(
        CourseTeacher(
            course_id=course_id,
            teacher_id=teacher_id,
            created_by=created_by,
        )
    )
    await session.flush()
    return True


async def remove_course_teacher(
    session: AsyncSession, *, course_id: UUID, teacher_id: UUID
) -> bool:
    """解除授课关系；不存在返回 False。"""
    row = await session.get(CourseTeacher, {"course_id": course_id, "teacher_id": teacher_id})
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    return True


async def backfill_course_teachers(session: AsyncSession) -> int:
    """旧教师回填：为每个已有课程的 owner 建立授课关系（幂等）。

    返回本次新增的行数；重复执行返回 0。seed 与一次性升级脚本共用。
    """
    added = 0
    courses = await session.scalars(select(Course))
    for course in courses:
        if await add_course_teacher(
            session,
            course_id=course.id,
            teacher_id=course.owner_id,
            created_by=course.owner_id,
        ):
            added += 1
    if added:
        await session.flush()
    return added
