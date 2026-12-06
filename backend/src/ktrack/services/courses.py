"""课程管理服务（M2 完整功能包，A）。

权限口径（组长 2026-11-19 确认）：

- 读取：教师可读自己负责（``owner_id``）或实际授课的课程；学生仅可读所在班级
  对应课程；管理员可读全部。
- 创建：教师、管理员；创建人即为 ``owner_id``。
- 修改 / 删除：课程负责人或管理员。仅有授课关系不获得该权限。
- 无权限与资源不存在统一 403，不泄露存在性。
"""

from __future__ import annotations

# pylint: disable=not-callable  # func.count 是 SQLAlchemy 动态表达式，非静态可判定
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.m4_models import BKTEvent, BKTParameterVersion
from ..db.models import (
    ClassGroup,
    ClassMember,
    ClassTeacher,
    Course,
    KnowledgePoint,
    Publication,
    Question,
    QuestionVersion,
    TestQuestion,
    User,
)
from ..db.timetable_models import HomeroomCourse
from . import permissions
from .errors import ServiceError


async def visible_course_ids(
    session: AsyncSession, *, user_id: UUID, roles: Sequence[str]
) -> set[UUID] | None:
    """当前用户可读的课程集合；``None`` 表示不限制（管理员）。"""
    if "admin" in roles:
        return None
    ids: set[UUID] = set()
    if "teacher" in roles:
        ids.update(await session.scalars(select(Course.id).where(Course.owner_id == user_id)))
        ids.update(
            await session.scalars(
                select(ClassGroup.course_id)
                .join(ClassTeacher, ClassTeacher.class_id == ClassGroup.id)
                .where(ClassTeacher.teacher_id == user_id)
            )
        )
    ids.update(
        await session.scalars(
            select(ClassGroup.course_id)
            .join(ClassMember, ClassMember.class_id == ClassGroup.id)
            .where(ClassMember.user_id == user_id)
        )
    )
    return ids


async def course_exists(session: AsyncSession, *, course_id: UUID) -> bool:
    """课程是否存在；用于把「不存在」并入 403 的读鉴权。"""
    return bool(await session.scalar(select(Course.id).where(Course.id == course_id)))


async def ensure_can_read_course(
    session: AsyncSession, *, user_id: UUID, roles: Sequence[str], course_id: UUID
) -> None:
    """课程读取授权；无权限与课程不存在同为 403（防探测，管理员同样校验存在性）。"""
    scope = await visible_course_ids(session, user_id=user_id, roles=roles)
    if scope is None:  # 管理员：不限范围，但仍要求课程真实存在
        allowed = await course_exists(session, course_id=course_id)
    else:
        allowed = course_id in scope
    if allowed:
        return
    raise ServiceError(403, "forbidden", "course not found or access denied")


async def is_course_owner(session: AsyncSession, *, user_id: UUID, course_id: UUID) -> bool:
    """课程是否归该用户所有；课程不存在也为 False。"""
    owner = await session.scalar(select(Course.owner_id).where(Course.id == course_id))
    return owner is not None and owner == user_id


async def ensure_can_manage_course(
    session: AsyncSession, *, user_id: UUID, roles: Sequence[str], course_id: UUID
) -> None:
    """课程修改/删除授权：负责人或管理员；授课教师不自动获得。"""
    if "admin" in roles:
        return
    if await is_course_owner(session, user_id=user_id, course_id=course_id):
        return
    raise ServiceError(403, "forbidden", "course not found or access denied")


async def _count(session: AsyncSession, model: Any, *criteria: Any) -> int:
    stmt = select(func.count()).select_from(model)
    if criteria:
        stmt = stmt.where(*criteria)
    return int(await session.scalar(stmt) or 0)


async def list_courses(
    session: AsyncSession,
    *,
    user_id: UUID,
    roles: Sequence[str],
    page: int,
    page_size: int,
    semester: str | None = None,
    keyword: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """课程列表（分页）；按角色过滤可见范围，按 ``code`` 稳定排序。"""
    stmt = (
        select(
            Course,
            User.display_name.label("owner_name"),
        )
        .join(User, User.id == Course.owner_id)
        .order_by(Course.code, Course.id)
    )
    scope = await visible_course_ids(session, user_id=user_id, roles=roles)
    if scope is not None:
        stmt = stmt.where(Course.id.in_(scope))
    if semester:
        stmt = stmt.where(Course.semester == semester)
    if keyword:
        pattern = f"%{keyword.strip()}%"
        stmt = stmt.where(or_(Course.name.ilike(pattern), Course.code.ilike(pattern)))

    total = int(
        await session.scalar(select(func.count()).select_from(stmt.distinct().subquery())) or 0
    )
    rows = await session.execute(stmt.offset((page - 1) * page_size).limit(page_size))
    items = [
        {
            "id": course.id,
            "code": course.code,
            "name": course.name,
            "semester": course.semester,
            "owner_id": course.owner_id,
            "owner_name": owner_name,
        }
        for course, owner_name in rows.all()
    ]
    return items, total


async def course_detail(
    session: AsyncSession, *, user_id: UUID, roles: Sequence[str], course_id: UUID
) -> dict[str, Any]:
    """课程详情 + 统计口径（题目数不含软删除）。"""
    await ensure_can_read_course(session, user_id=user_id, roles=roles, course_id=course_id)
    row = (
        await session.execute(
            select(Course, User.display_name.label("owner_name"))
            .join(User, User.id == Course.owner_id)
            .where(Course.id == course_id)
        )
    ).first()
    if row is None:
        raise ServiceError(403, "forbidden", "course not found or access denied")
    course, owner_name = row
    data: dict[str, Any] = {
        "id": course.id,
        "code": course.code,
        "name": course.name,
        "semester": course.semester,
        "owner_id": course.owner_id,
        "owner_name": owner_name,
        "created_at": course.created_at,
        "updated_at": course.updated_at,
    }
    data["knowledge_point_count"] = await _count(
        session, KnowledgePoint, KnowledgePoint.course_id == course_id
    )
    data["question_count"] = await _count(
        session,
        Question,
        Question.course_id == course_id,
        Question.is_deleted.is_(False),
    )
    data["class_count"] = await _count(session, ClassGroup, ClassGroup.course_id == course_id)
    return data


async def create_course(
    session: AsyncSession, *, user_id: UUID, code: str, name: str, semester: str
) -> dict[str, Any]:
    """创建课程，创建人即负责人；``code`` 全局唯一。"""
    course = Course(code=code, name=name, semester=semester, owner_id=user_id)
    session.add(course)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ServiceError(
            409, "course_code_exists", "course code already exists", course_code=code
        ) from exc
    await session.refresh(course)
    owner_name = await session.scalar(select(User.display_name).where(User.id == course.owner_id))
    return {
        "id": course.id,
        "code": course.code,
        "name": course.name,
        "semester": course.semester,
        "owner_id": course.owner_id,
        "owner_name": owner_name or "",
    }


async def update_course(
    session: AsyncSession,
    *,
    user_id: UUID,
    roles: Sequence[str],
    course_id: UUID,
    name: str | None,
    semester: str | None,
) -> dict[str, Any]:
    """修改课程；``code`` 与 ``owner_id`` 创建后不可变。"""
    await ensure_can_manage_course(session, user_id=user_id, roles=roles, course_id=course_id)
    if semester is not None and not await permissions.lock_course(session, course_id=course_id):
        raise ServiceError(403, "forbidden", "course not found or access denied")
    course = await session.scalar(select(Course).where(Course.id == course_id))
    if course is None:
        raise ServiceError(403, "forbidden", "course not found or access denied")
    if name is not None:
        course.name = name
    if semester is not None and semester != course.semester:
        mapped = await session.scalar(
            select(HomeroomCourse.class_id)
            .join(ClassGroup, ClassGroup.id == HomeroomCourse.class_id)
            .where(ClassGroup.course_id == course_id)
            .limit(1)
        )
        if mapped is not None:
            raise ServiceError(
                409, "course_in_timetable", "请先解除课程班与行政班的关联，再修改课程学期"
            )
        course.semester = semester
    await session.flush()
    owner_name = await session.scalar(select(User.display_name).where(User.id == course.owner_id))
    return {
        "id": course.id,
        "code": course.code,
        "name": course.name,
        "semester": course.semester,
        "owner_id": course.owner_id,
        "owner_name": owner_name or "",
    }


async def course_references(session: AsyncSession, *, course_id: UUID) -> list[dict[str, Any]]:
    """课程删除前的引用清单；任一非空则拒绝删除，不级联清空。

    试卷在现模型中不直接持有 ``course_id``，通过 ``test_questions → questions``
    间接归属，因此按"被引用的本课题目"统计 ``tests`` 数量。
    """
    reasons: list[dict[str, Any]] = []
    for code, model, criteria in (
        ("classes", ClassGroup, ClassGroup.course_id == course_id),
        ("knowledge_points", KnowledgePoint, KnowledgePoint.course_id == course_id),
        ("questions", Question, Question.course_id == course_id),
        ("publications", Publication, Publication.course_id == course_id),
        ("question_versions", QuestionVersion, QuestionVersion.course_id == course_id),
        ("bkt_parameter_versions", BKTParameterVersion, BKTParameterVersion.course_id == course_id),
        ("bkt_events", BKTEvent, BKTEvent.course_id == course_id),
    ):
        count = await _count(session, model, criteria)
        if count:
            reasons.append({"code": code, "count": count})
    test_count = int(
        await session.scalar(
            select(func.count()).select_from(
                select(TestQuestion.test_id)
                .where(
                    TestQuestion.question_id.in_(
                        select(Question.id).where(Question.course_id == course_id)
                    )
                )
                .distinct()
                .subquery()
            )
        )
        or 0
    )
    if test_count:
        reasons.append({"code": "tests", "count": test_count})
    return reasons


async def delete_course(
    session: AsyncSession, *, user_id: UUID, roles: Sequence[str], course_id: UUID
) -> None:
    """受保护删除：先锁课程行，再检查引用；有引用返回 409。"""
    await ensure_can_manage_course(session, user_id=user_id, roles=roles, course_id=course_id)
    if not await permissions.lock_course(session, course_id=course_id):
        raise ServiceError(403, "forbidden", "course not found or access denied")
    reasons = await course_references(session, course_id=course_id)
    if reasons:
        raise ServiceError(
            409,
            "course_has_references",
            "course has references",
            references=reasons,
        )
    course = await session.scalar(select(Course).where(Course.id == course_id))
    if course is None:
        raise ServiceError(403, "forbidden", "course not found or access denied")
    await session.delete(course)
    await session.flush()
