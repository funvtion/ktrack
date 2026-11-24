"""可选扩展演示种子：在原种子之上补齐固定样本，不覆盖用户业务修改。

调用方拥有事务；apply=False 只读，apply=True 才写。原 seed_database 不变。
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..services.permissions import lock_course
from .models import ClassGroup, ClassMember, Course, KnowledgePoint, Question, User, UserRole
from .seed import ADMIN_ID, CLASS_ID, COURSE_ID, DEMO_PASSWORD_HASH, STUDENT_ID, seed_database

# pylint: disable=not-callable  # SQLAlchemy 动态 func 表达式


class DemoDataConflict(ValueError):
    """固定演示标识与现有数据冲突；拒绝覆盖。"""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise DemoDataConflict(message)


def validate_question(spec: dict[str, Any]) -> None:
    require(
        isinstance(spec["difficulty"], int)
        and not isinstance(spec["difficulty"], bool)
        and 1 <= spec["difficulty"] <= 5,
        "题目难度非法",
    )
    kind, answer = spec["question_type"], spec["correct_answer"]
    if kind in ("single_choice", "multiple_choice"):
        choices = spec["options"]["choices"]
        selected = [answer["choice"]] if kind == "single_choice" else answer["choices"]
        require(len(choices) >= 2 and len(set(choices)) == len(choices), "选项重复或不足")
        require(
            bool(selected)
            and len(set(selected)) == len(selected)
            and set(selected) <= set(choices),
            "选择题答案不在选项内",
        )
    elif kind == "true_false":
        require(isinstance(answer["answer"], bool), "判断题答案必须为布尔值")
    elif kind == "fill_blank":
        require(isinstance(answer["text"], str) and bool(answer["text"].strip()), "填空题答案为空")
    else:
        raise DemoDataConflict("未知题型")


def load_demo_data() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(
        Path(__file__).with_name("demo_data.json").read_text(encoding="utf-8")
    )
    require(data["schema_version"] == 1, "未知演示清单版本")
    require(
        data["course_id"] == str(COURSE_ID) and data["class_id"] == str(CLASS_ID),
        "演示课程/班级标识不匹配",
    )
    for key, expected in (("knowledge_points", 10), ("questions", 50), ("students", 15)):
        rows = data[key]
        require(
            len(rows) == expected and len({row["id"] for row in rows}) == expected,
            f"{key} 数量或 ID 不合法",
        )
        for row in rows:
            UUID(row["id"])
    require(len({row["username"] for row in data["students"]}) == 15, "学生账号重复")
    require(len({row["code"] for row in data["knowledge_points"]}) == 10, "知识点编码重复")
    require(len({row["code"] for row in data["questions"]}) == 50, "题目编码重复")
    point_ids = set()
    for point in data["knowledge_points"]:
        require(
            point["parent_id"] is None or point["parent_id"] in point_ids,
            "父节点必须先于子节点且不可成环",
        )
        point_ids.add(point["id"])
    counts = Counter(row["knowledge_point_id"] for row in data["questions"])
    require(set(counts) == point_ids and set(counts.values()) == {5}, "每个演示知识点必须恰好五题")
    for question in data["questions"]:
        validate_question(question)
    return data


@dataclass
class DemoPlan:
    entities: list[Any] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    warnings: list[str] = field(default_factory=list)
    legacy_student: User | None = None
    legacy_name: str = ""

    def add(self, entity: Any) -> None:
        self.entities.append(entity)
        self.counts[type(entity).__tablename__] += 1

    def report(self, apply: bool) -> dict[str, Any]:
        return {
            "mode": "apply" if apply else "preview",
            "additions": dict(self.counts),
            "legacy_name_update": self.legacy_student is not None,
            "warnings": self.warnings,
            "sample_targets": {"knowledge_points": 10, "questions": 50, "students": 15},
        }


async def _check_baseline(session: AsyncSession) -> None:
    course = await session.get(Course, COURSE_ID)
    group = await session.get(ClassGroup, CLASS_ID)
    require(
        course is not None and course.code == "MATH-DEMO",
        "缺少原演示课程；空库请使用 --bootstrap --apply",
    )
    require(group is not None and group.course_id == COURSE_ID, "原演示班级不存在或不属于演示课程")
    require(
        await session.get(UserRole, {"user_id": ADMIN_ID, "role": "admin"}) is not None,
        "演示管理员已改变，停止扩充",
    )


async def bootstrap_baseline(session: AsyncSession) -> bool:
    """显式初始化专用新会话：仅用户/课程均空时调用原种子并提交。

    已有演示课程时完全跳过，避免旧种子重新授予已被调整的演示角色。
    扩展数据另用新事务；本函数不声称两个事务为一个原子初始化。
    """
    if await session.get(Course, COURSE_ID):
        return False
    for model in (User, Course):
        require(
            not await session.scalar(select(func.count()).select_from(model)),
            "非空数据库缺少原演示课程，不自动补原种子；请先人工核对",
        )
    await seed_database(session)
    return True


async def _plan_points(session: AsyncSession, data: dict[str, Any], plan: DemoPlan) -> None:
    for row in data["knowledge_points"]:
        uid = UUID(row["id"])
        current = await session.get(KnowledgePoint, uid)
        by_code = await session.scalar(
            select(KnowledgePoint).where(
                KnowledgePoint.course_id == COURSE_ID, KnowledgePoint.code == row["code"]
            )
        )
        require(by_code is None or by_code.id == uid, f"知识点编码冲突：{row['code']}")
        if current:
            require(
                current.course_id == COURSE_ID and current.code == row["code"],
                f"知识点 ID 冲突：{row['code']}",
            )
            # 名称、描述、父节点、排序均保留现有值。
            continue
        plan.add(
            KnowledgePoint(
                id=uid,
                course_id=COURSE_ID,
                code=row["code"],
                name=row["name"],
                parent_id=UUID(row["parent_id"]) if row["parent_id"] else None,
                description=row["description"],
                sort_order=row["sort_order"],
            )
        )


async def _plan_questions(session: AsyncSession, data: dict[str, Any], plan: DemoPlan) -> None:
    for row in data["questions"]:
        uid = UUID(row["id"])
        current = await session.get(Question, uid)
        by_code = await session.scalar(
            select(Question).where(Question.course_id == COURSE_ID, Question.code == row["code"])
        )
        require(by_code is None or by_code.id == uid, f"题目编码冲突：{row['code']}")
        if current:
            require(
                current.course_id == COURSE_ID and current.code == row["code"],
                f"题目 ID 冲突：{row['code']}",
            )
            if current.is_deleted or current.status != "published":
                plan.warnings.append(f"保留题目状态：{row['code']}")
            continue
        plan.add(
            Question(
                id=uid,
                course_id=COURSE_ID,
                knowledge_point_id=UUID(row["knowledge_point_id"]),
                created_by=ADMIN_ID,
                code=row["code"],
                stem=row["stem"],
                question_type=row["question_type"],
                options=row["options"],
                correct_answer=row["correct_answer"],
                difficulty=row["difficulty"],
                status="published",
                is_deleted=False,
            )
        )


async def _plan_students(session: AsyncSession, data: dict[str, Any], plan: DemoPlan) -> None:
    for row in data["students"]:
        uid = UUID(row["id"])
        current = await session.get(User, uid)
        by_name = await session.scalar(select(User).where(User.username == row["username"]))
        require(by_name is None or by_name.id == uid, f"用户名冲突：{row['username']}")
        if current:
            require(current.username == row["username"], f"用户 ID 冲突：{row['username']}")
            if uid == STUDENT_ID and current.display_name == "演示学生":
                plan.legacy_student, plan.legacy_name = current, row["display_name"]
            if not current.is_active or not await session.get(
                UserRole, {"user_id": uid, "role": "student"}
            ):
                plan.warnings.append(f"保留账号状态/角色：{row['username']}")
            if not await session.get(ClassMember, {"class_id": CLASS_ID, "user_id": uid}):
                plan.warnings.append(f"保留现有退班状态：{row['username']}")
            continue
        plan.add(
            User(
                id=uid,
                username=row["username"],
                display_name=row["display_name"],
                password_hash=DEMO_PASSWORD_HASH,
            )
        )
        plan.add(UserRole(user_id=uid, role="student"))
        plan.add(ClassMember(class_id=CLASS_ID, user_id=uid))


async def seed_extended(session: AsyncSession, *, apply: bool = False) -> dict[str, Any]:
    """只补固定演示样本；不强制全库总数、不重置密码/角色/退班/题目内容。"""
    data = load_demo_data()
    if apply:
        # 演示课程内写入与正常 CRUD 共用课程行锁，调用方整体提交或回滚。
        require(
            await lock_course(session, course_id=COURSE_ID), "演示课程不存在，请先运行 seed_db.py"
        )
    await _check_baseline(session)
    plan = DemoPlan()
    await _plan_points(session, data, plan)
    await _plan_questions(session, data, plan)
    await _plan_students(session, data, plan)
    if apply:
        # 分阶段 flush 满足同表父子与用户/角色/班级外键，均不提前 commit。
        for entity in plan.entities:
            session.add(entity)
            await session.flush()
        if plan.legacy_student is not None:
            plan.legacy_student.display_name = plan.legacy_name
            await session.flush()
    return plan.report(apply)
