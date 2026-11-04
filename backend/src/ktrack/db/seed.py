"""固定主键的 W1 演示种子；重复执行只跳过已有记录。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    ClassGroup,
    ClassMember,
    ClassTeacher,
    Course,
    InviteCode,
    KnowledgePoint,
    Question,
    QuestionStatus,
    QuestionType,
    RoleName,
    User,
    UserRole,
)

# func.count 是 SQLAlchemy 动态表达式；seed_database 的局部量对应固定种子实体。
# pylint: disable=not-callable,too-many-locals

DEMO_PASSWORD = "KTrackDemo123!"
# 上面的公开演示口令生成的 bcrypt hash；不是生产密钥，也不是任何人的真实口令。
DEMO_PASSWORD_HASH = "$2b$12$bJBEUEuAK.C/tvkpMHWF5.CFJ2ZYXo5hqYI.ocPSjIaLCinriwLoW"

STUDENT_ID = UUID("10000000-0000-0000-0000-000000000001")
TEACHER_ID = UUID("10000000-0000-0000-0000-000000000002")
ADMIN_ID = UUID("10000000-0000-0000-0000-000000000003")
COURSE_ID = UUID("20000000-0000-0000-0000-000000000001")
CLASS_ID = UUID("30000000-0000-0000-0000-000000000001")

KNOWLEDGE_POINT_ROWS = (
    (UUID("40000000-0000-0000-0000-000000000001"), "ALG", "代数基础", None, 10),
    (
        UUID("40000000-0000-0000-0000-000000000002"),
        "LINEAR",
        "一元一次方程",
        UUID("40000000-0000-0000-0000-000000000001"),
        20,
    ),
    (
        UUID("40000000-0000-0000-0000-000000000003"),
        "QUAD",
        "一元二次方程",
        UUID("40000000-0000-0000-0000-000000000001"),
        30,
    ),
    (UUID("40000000-0000-0000-0000-000000000004"), "FUNC", "函数基础", None, 40),
    (
        UUID("40000000-0000-0000-0000-000000000005"),
        "LINEAR_FUNC",
        "一次函数",
        UUID("40000000-0000-0000-0000-000000000004"),
        50,
    ),
)


async def _add_if_missing(session: AsyncSession, entity: Any, key: Any) -> bool:
    if await session.get(type(entity), key) is not None:
        return False
    session.add(entity)
    await session.flush()
    return True


async def seed_database(session: AsyncSession) -> dict[str, int]:
    """按外键顺序灌入 W1 演示数据，返回最终行数。"""
    users = (
        User(
            id=STUDENT_ID,
            username="student_demo",
            password_hash=DEMO_PASSWORD_HASH,
            display_name="演示学生",
        ),
        User(
            id=TEACHER_ID,
            username="teacher_demo",
            password_hash=DEMO_PASSWORD_HASH,
            display_name="演示教师",
        ),
        User(
            id=ADMIN_ID,
            username="admin_demo",
            password_hash=DEMO_PASSWORD_HASH,
            display_name="演示管理员",
        ),
    )
    for user in users:
        await _add_if_missing(session, user, user.id)

    roles = (
        UserRole(user_id=STUDENT_ID, role=RoleName.STUDENT.value),
        UserRole(user_id=TEACHER_ID, role=RoleName.TEACHER.value),
        UserRole(user_id=ADMIN_ID, role=RoleName.ADMIN.value),
    )
    for role in roles:
        await _add_if_missing(session, role, {"user_id": role.user_id, "role": role.role})

    await _add_if_missing(
        session,
        Course(
            id=COURSE_ID,
            code="MATH-DEMO",
            name="初中数学演示课",
            semester="2026-fall",
            owner_id=TEACHER_ID,
        ),
        COURSE_ID,
    )
    await _add_if_missing(
        session,
        ClassGroup(
            id=CLASS_ID,
            course_id=COURSE_ID,
            teacher_id=TEACHER_ID,
            name="演示 1 班",
        ),
        CLASS_ID,
    )
    # 演示班级授课关系（幂等；只插入自己的演示数据，不扫描业务班级）。
    # 授课权限唯一依据是 class_teachers；classes.teacher_id 只是建班初始记录。
    await _add_if_missing(
        session,
        ClassTeacher(
            class_id=CLASS_ID,
            teacher_id=TEACHER_ID,
            created_by=TEACHER_ID,
        ),
        {"class_id": CLASS_ID, "teacher_id": TEACHER_ID},
    )
    for user_id in (STUDENT_ID, TEACHER_ID):
        await _add_if_missing(
            session,
            ClassMember(class_id=CLASS_ID, user_id=user_id),
            {"class_id": CLASS_ID, "user_id": user_id},
        )
    await _add_if_missing(
        session,
        InviteCode(
            code="KT2026",
            class_id=CLASS_ID,
            expires_at=datetime(2099, 12, 31, tzinfo=UTC),
        ),
        "KT2026",
    )

    for point_id, code, name, parent_id, sort_order in KNOWLEDGE_POINT_ROWS:
        await _add_if_missing(
            session,
            KnowledgePoint(
                id=point_id,
                course_id=COURSE_ID,
                parent_id=parent_id,
                code=code,
                name=name,
                description=f"{name}的演示知识点",
                sort_order=sort_order,
            ),
            point_id,
        )

    question_specs = (
        ("Q-LINEAR-1", KNOWLEDGE_POINT_ROWS[1][0], "2x + 3 = 7，x 等于多少？", "2", 1),
        ("Q-LINEAR-2", KNOWLEDGE_POINT_ROWS[1][0], "3x = 12，x 等于多少？", "4", 2),
        ("Q-QUAD-1", KNOWLEDGE_POINT_ROWS[2][0], "x² = 9，正根是多少？", "3", 3),
        ("Q-FUNC-1", KNOWLEDGE_POINT_ROWS[3][0], "函数 y=x+1 在 x=2 时的值？", "3", 2),
        ("Q-LFUNC-1", KNOWLEDGE_POINT_ROWS[4][0], "y=2x 在 x=3 时的值？", "6", 2),
    )
    for offset, (code, point_id, stem, answer, difficulty) in enumerate(question_specs, start=1):
        question_id = UUID(f"50000000-0000-0000-0000-{offset:012d}")
        await _add_if_missing(
            session,
            Question(
                id=question_id,
                course_id=COURSE_ID,
                knowledge_point_id=point_id,
                created_by=TEACHER_ID,
                code=code,
                question_type=QuestionType.FILL_BLANK.value,
                stem=stem,
                correct_answer={"text": answer},
                difficulty=difficulty,
                status=QuestionStatus.PUBLISHED.value,
            ),
            question_id,
        )

    await session.commit()
    counted_models = (
        User,
        UserRole,
        Course,
        ClassGroup,
        ClassMember,
        ClassTeacher,
        InviteCode,
        KnowledgePoint,
        Question,
    )
    return {
        model.__tablename__: int(
            (await session.scalar(select(func.count()).select_from(model))) or 0
        )
        for model in counted_models
    }
