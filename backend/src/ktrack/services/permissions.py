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

from typing import Any, cast
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import CursorResult, delete, insert, literal, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.expression import ColumnElement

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


def actor_relation_exists(*, class_id: UUID, actor_id: UUID) -> ColumnElement[bool]:
    """「操作者仍是本班授课教师」条件表达式，供各写入语句内嵌复用。

    授权判定与写入合成同一条语句：撤权事务提交后，在途请求的写入匹配 0 行，
    不会凭旧权限落库（D 验收 `after-final-read` 交错）。
    """
    return (
        select(ClassTeacher.teacher_id)
        .where(
            ClassTeacher.class_id == class_id,
            ClassTeacher.teacher_id == actor_id,
        )
        .exists()
    )


async def execute_authorized_write(session: AsyncSession, stmt: Any) -> int:
    """执行内嵌授权条件的写入语句，返回受影响行数；0 行表示授权条件已不成立。"""
    result = cast(CursorResult[Any], await session.execute(stmt))
    return result.rowcount or 0


async def lock_class(session: AsyncSession, *, class_id: UUID) -> None:
    """在事务内锁定教学班行（PostgreSQL ``SELECT ... FOR UPDATE``）。

    保留给需要整段临界区的调用方（例如建班后初始化多张关联表）；授课关系的增删
    不使用它，改由写入语句内嵌授权条件实现，避免撤权请求被长事务阻塞。
    """
    await session.execute(select(ClassGroup.id).where(ClassGroup.id == class_id).with_for_update())


async def lock_course(session: AsyncSession, *, course_id: UUID) -> bool:
    """在调用方既有事务内锁定课程行（M2 写入口的唯一课程锁入口）。

    契约（A 交付，B/C/D 共用，不得各自写锁语句）：

    - **不创建事务、不提交、不回滚**：只发一条 ``SELECT courses.id ... FOR UPDATE``，
      复用调用方请求作用域的 ``AsyncSession``；调用方负责提交或整体回滚。
    - 必须先完成鉴权与输入校验再调用；错误的先后顺序不改变结果，但先鉴权可避免
      未授权请求占用课程锁。
    - 返回 ``True`` 表示课程行存在并已加锁；返回 ``False`` 表示课程行不存在或已被
      并发删除，调用方应按权限契约返回 403（与"无授课权限"同一状态，避免存在性探测），
      不要返回 404。
    - PostgreSQL 上同课程写入串行化；SQLite 测试环境忽略 ``FOR UPDATE``，测试里只能
      验证调用顺序与返回值，不能验证真实串行化。
    - 只覆盖本课程的读图、防环和写入；持锁期间禁止调用 LLM、外部网络或长耗时任务。
    """
    locked = await session.scalar(select(Course.id).where(Course.id == course_id).with_for_update())
    return locked is not None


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
    actor_id: UUID | None = None,
    require_authorization: bool = True,
) -> bool:
    """建立班级授课关系；已存在返回 False（幂等，不抛错）。

    授权判定与写入是同一条原子语句：仅当操作者在本班的授课关系在插入那一刻仍然
    存在时才插入，因此「鉴权通过 → 管理员撤权 → 写入」的并发交错不会继续落库
    （D 验收 `test_revocation_blocks_inflight_grant`）。无权限抛 403；管理员路径
    传 ``require_authorization=False``。``actor_id`` 在需要授权时必须提供。

    两个请求同时添加同一教师时，先到的插入成功，后到的一方在主键/唯一约束上冲突：
    捕获后回滚并复查，若关系已由另一事务建立则按「已存在」返回 False（路由转 409），
    不再把完整性冲突暴露成 500。
    """
    existing = await session.scalar(
        select(ClassTeacher.teacher_id).where(
            ClassTeacher.class_id == class_id,
            ClassTeacher.teacher_id == teacher_id,
        )
    )
    if existing is not None:
        return False
    table = ClassTeacher.__table__
    allowed: ColumnElement[bool]
    if require_authorization:
        if actor_id is None:
            raise ValueError("actor_id is required when authorization is enforced")
        allowed = actor_relation_exists(class_id=class_id, actor_id=actor_id)
    else:
        allowed = true()
    stmt = insert(ClassTeacher).from_select(
        ["class_id", "teacher_id", "created_by"],
        select(
            literal(class_id, type_=table.c.class_id.type),
            literal(teacher_id, type_=table.c.teacher_id.type),
            literal(created_by, type_=table.c.created_by.type),
        ).where(allowed),
    )
    try:
        written = await execute_authorized_write(session, stmt)
    except IntegrityError:
        await session.rollback()
        duplicate = await session.scalar(
            select(ClassTeacher.teacher_id).where(
                ClassTeacher.class_id == class_id,
                ClassTeacher.teacher_id == teacher_id,
            )
        )
        if duplicate is not None:
            return False
        raise
    if written == 0:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    return True


async def remove_class_teacher(
    session: AsyncSession,
    *,
    class_id: UUID,
    teacher_id: UUID,
    actor_id: UUID | None = None,
    require_authorization: bool = True,
) -> bool:
    """解除班级授课关系；关系不存在或操作者当时已失权都返回 False。

    删除语句内嵌「操作者授课关系仍存在」的条件，与 :func:`add_class_teacher`
    遵守同一并发规则：撤权完成后，同事务快照内的原位写入不会通过。
    """
    stmt = delete(ClassTeacher).where(
        ClassTeacher.class_id == class_id,
        ClassTeacher.teacher_id == teacher_id,
    )
    if require_authorization:
        if actor_id is None:
            raise ValueError("actor_id is required when authorization is enforced")
        stmt = stmt.where(actor_relation_exists(class_id=class_id, actor_id=actor_id))
    return await execute_authorized_write(session, stmt) > 0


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
            require_authorization=False,  # 升级回填不是授权请求，不要求操作者关系
        ):
            added += 1
    if added:
        await session.flush()
    return added
