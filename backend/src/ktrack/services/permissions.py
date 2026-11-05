"""公共授课权限服务（A 授课权限基础批次，MR #10 评审 A-01/A-02 修正）。

契约（供 A/B/C/D 统一调用）：

- ``is_course_teacher(session, *, teacher_id, course_id) -> bool``：查询授课权。
- ``ensure_course_teacher(session, *, teacher_id, course_id) -> None``：无授课权抛
  ``403 not a course teacher``。不区分“课程不存在”与“不是授课教师”，避免探测。
- ``list_course_teacher_ids(session, *, course_id) -> list[UUID]``：按班级关系去重。
- ``list_course_teachers(session, *, course_id) -> list[{teacher_id, display_name}]``。
- ``list_teaching_courses(session, *, teacher_id) -> list[{course_id, code, name, semester, created_at}]``。
- ``add_class_teacher(session, *, class_id, teacher_id, created_by) -> bool``：
  已存在返回 False（幂等，不抛错）；新建返回 True。
- ``remove_class_teacher(session, *, class_id, teacher_id) -> bool``：不存在返回 False。
- ``backfill_class_teachers(session) -> int``：一次性升级回填，从旧 ``classes.teacher_id``
  迁入班级授课关系，幂等，返回新增行数。**不扫描课程 owner 授权**。

设计要点（已确认规则 BR-01/02 与评审结论）：

- 教学班与教师多对多，授课课程由教师所教班级的 ``classes.course_id`` 推导；
  ``class_teachers`` 是唯一权限判定依据。
- ``courses.owner_id`` 只表示管理归属，**不能**自动获得授课权；
  ``classes.teacher_id`` 是建班初始记录，回填后统一走 ``class_teachers``。
- 仅 owner、仅班级成员（学生）不自动获得授课权；要获得权限必须先建立班级授课关系。
- 演示 seed 只插入自己的演示班级关系；升级回填是一次性操作，seed 不扫描业务班级，
  避免撤销后的关系被重复初始化重新授权。
- 写入口（add/remove）按交接约定 0.3.2 等待组长确认建立/变更流程后再挂路由，
  服务层已实现并测试。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ClassGroup, ClassTeacher, Course, User

NOT_TEACHER_DETAIL = "not a course teacher"


async def is_course_teacher(session: AsyncSession, *, teacher_id: UUID, course_id: UUID) -> bool:
    """teacher_id 是否是 course_id 的授课教师（通过其所教班级推导）。"""
    row = await session.execute(
        select(ClassTeacher.class_id)
        .join(ClassGroup, ClassGroup.id == ClassTeacher.class_id)
        .where(
            ClassTeacher.teacher_id == teacher_id,
            ClassGroup.course_id == course_id,
        )
        .limit(1)
    )
    return row.first() is not None


async def ensure_course_teacher(
    session: AsyncSession, *, teacher_id: UUID, course_id: UUID
) -> None:
    """无授课权时抛 403；课程不存在也按同一 403 处理。"""
    if not await is_course_teacher(session, teacher_id=teacher_id, course_id=course_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_TEACHER_DETAIL)


async def list_course_teacher_ids(session: AsyncSession, *, course_id: UUID) -> list[UUID]:
    """course_id 下所有班级的去重授课教师 ID。"""
    rows = await session.scalars(
        select(ClassTeacher.teacher_id)
        .join(ClassGroup, ClassGroup.id == ClassTeacher.class_id)
        .where(ClassGroup.course_id == course_id)
        .distinct()
        .order_by(ClassTeacher.teacher_id)
    )
    return list(rows)


async def list_course_teachers(
    session: AsyncSession, *, course_id: UUID
) -> list[dict[str, object]]:
    """course_id 下所有班级的去重授课教师（含姓名），按 teacher_id 排序。"""
    rows = await session.execute(
        select(ClassTeacher.teacher_id, User.display_name)
        .join(ClassGroup, ClassGroup.id == ClassTeacher.class_id)
        .join(User, User.id == ClassTeacher.teacher_id)
        .where(ClassGroup.course_id == course_id)
        .distinct()
        .order_by(ClassTeacher.teacher_id)
    )
    return [
        {"teacher_id": teacher_id, "display_name": display_name}
        for teacher_id, display_name in rows
    ]


async def list_teaching_courses(
    session: AsyncSession, *, teacher_id: UUID
) -> list[dict[str, object]]:
    """teacher_id 的全部授课课程（由其班级推导，去重，一师多课）。"""
    rows = await session.scalars(
        select(Course)
        .join(ClassGroup, ClassGroup.course_id == Course.id)
        .join(ClassTeacher, ClassTeacher.class_id == ClassGroup.id)
        .where(ClassTeacher.teacher_id == teacher_id)
        .distinct()
        .order_by(Course.code)
    )
    return [
        {
            "course_id": course.id,
            "code": course.code,
            "name": course.name,
            "semester": course.semester,
        }
        for course in rows
    ]


async def is_class_teacher(session: AsyncSession, *, class_id: UUID, teacher_id: UUID) -> bool:
    """teacher_id 是否是 class_id 的本班授课教师（实时关联表判定）。

    使用列查询而非 ``session.get``，绕过 identity map 缓存，保证读到数据库当前
    已提交状态；与 :func:`lock_class` 配合可避免"鉴权通过后关系被撤销"的并发越权。
    """
    row = await session.scalar(
        select(ClassTeacher.teacher_id).where(
            ClassTeacher.class_id == class_id,
            ClassTeacher.teacher_id == teacher_id,
        )
    )
    return row is not None


async def lock_class(session: AsyncSession, *, class_id: UUID) -> None:
    """在事务内锁定教学班行（PostgreSQL ``SELECT ... FOR UPDATE``）。

    所有以本班授课关系为授权依据的写操作（增删授课教师、生成/作废邀请码、移除
    成员）都先取该锁再鉴权，使撤权与授权串行：撤权事务提交后，等待中的请求重新
    读取关系即得到 403，不会继续写入。SQLite 不支持行锁，测试环境自动忽略。
    """
    await session.execute(select(ClassGroup.id).where(ClassGroup.id == class_id).with_for_update())


async def list_class_teachers(session: AsyncSession, *, class_id: UUID) -> list[dict[str, object]]:
    """单个教学班的授课教师列表（班级—教师多对多）。"""
    rows = await session.execute(
        select(ClassTeacher.teacher_id, User.display_name)
        .join(User, User.id == ClassTeacher.teacher_id)
        .where(ClassTeacher.class_id == class_id)
        .order_by(ClassTeacher.teacher_id)
    )
    return [
        {"teacher_id": teacher_id, "display_name": display_name}
        for teacher_id, display_name in rows
    ]


async def add_class_teacher(
    session: AsyncSession,
    *,
    class_id: UUID,
    teacher_id: UUID,
    created_by: UUID,
) -> bool:
    """建立班级授课关系；已存在返回 False（幂等，不抛错）。"""
    existing = await session.scalar(
        select(ClassTeacher.teacher_id).where(
            ClassTeacher.class_id == class_id,
            ClassTeacher.teacher_id == teacher_id,
        )
    )
    if existing is not None:
        return False
    session.add(
        ClassTeacher(
            class_id=class_id,
            teacher_id=teacher_id,
            created_by=created_by,
        )
    )
    await session.flush()
    return True


async def remove_class_teacher(session: AsyncSession, *, class_id: UUID, teacher_id: UUID) -> bool:
    """解除班级授课关系；不存在返回 False。"""
    row = await session.scalar(
        select(ClassTeacher).where(
            ClassTeacher.class_id == class_id,
            ClassTeacher.teacher_id == teacher_id,
        )
    )
    if row is None:
        return False
    await session.delete(row)
    await session.flush()
    return True


async def backfill_class_teachers(session: AsyncSession) -> int:
    """一次性升级回填：把每个班级的建班教师（旧 ``classes.teacher_id``）迁入授课关系。

    幂等（已存在不重复插入），返回本次新增行数。仅用于旧库升级，由一次性脚本
    显式调用；演示 seed 只插入自己的演示班级关系，不调用本函数，避免重复初始化
    重新授权被撤销的关系。owner 不在本函数授权范围内。
    """
    added = 0
    classes = await session.scalars(select(ClassGroup))
    for class_group in classes:
        if await add_class_teacher(
            session,
            class_id=class_group.id,
            teacher_id=class_group.teacher_id,
            created_by=class_group.teacher_id,
        ):
            added += 1
    if added:
        await session.flush()
    return added
