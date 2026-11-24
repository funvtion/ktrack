"""扩展数据在原种子上的只读预览、幂等、保留修改和事务回滚。"""

from __future__ import annotations

from collections import Counter
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, event, func, select
from test_admin_basic_api import setup_db as setup_db

from ktrack.db import Base
from ktrack.db.demo_extended import (
    DemoDataConflict,
    bootstrap_baseline,
    load_demo_data,
    seed_extended,
)
from ktrack.db.models import ClassMember, KnowledgePoint, Question, User, UserRole
from ktrack.db.seed import ADMIN_ID, CLASS_ID, COURSE_ID, STUDENT_ID


async def counts(factory: object) -> list[int]:
    async with factory() as session:
        return [
            int(await session.scalar(select(func.count()).select_from(model)))
            for model in (KnowledgePoint, Question, User)
        ]


async def test_preview_and_idempotent_apply(setup_db: tuple) -> None:
    _, factory, _ = setup_db
    async with factory() as session, session.begin():
        plan = await seed_extended(session)
        assert plan["additions"] == {
            "knowledge_points": 5,
            "questions": 45,
            "users": 14,
            "user_roles": 14,
            "class_members": 14,
        }
    assert await counts(factory) == [5, 5, 3]
    async with factory() as session, session.begin():
        await seed_extended(session, apply=True)
    assert await counts(factory) == [10, 50, 17]
    async with factory() as session, session.begin():
        assert (await seed_extended(session, apply=True))["additions"] == {}
        assert (await session.get(User, STUDENT_ID)).display_name == "陈子涵"
        rows = list(await session.scalars(select(Question)))
        assert len({q.knowledge_point_id for q in rows}) == 10
        assert all(v == 5 for v in Counter(q.knowledge_point_id for q in rows).values())
        assert Counter(q.question_type for q in rows) == {
            "fill_blank": 20,
            "single_choice": 10,
            "multiple_choice": 10,
            "true_false": 10,
        }


async def test_existing_edits_roles_passwords_and_retirements_preserved(setup_db: tuple) -> None:
    _, factory, _ = setup_db
    data = load_demo_data()
    student_id = UUID(data["students"][2]["id"])
    question_id = UUID(data["questions"][0]["id"])
    async with factory() as session, session.begin():
        await seed_extended(session, apply=True)
    async with factory() as session, session.begin():
        user = await session.get(User, student_id)
        user.display_name = "自定义姓名"
        user.password_hash = "preserve-custom-hash"
        user.is_active = False
        await session.execute(delete(UserRole).where(UserRole.user_id == student_id))
        session.add(UserRole(user_id=student_id, role="teacher"))
        await session.execute(
            delete(ClassMember).where(
                ClassMember.class_id == CLASS_ID, ClassMember.user_id == student_id
            )
        )
        question = await session.get(Question, question_id)
        question.stem, question.is_deleted = "自定义题目", True
    async with factory() as session, session.begin():
        result = await seed_extended(session, apply=True)
        assert not result["additions"] and len(result["warnings"]) == 3
    async with factory() as session:
        user = await session.get(User, student_id)
        question = await session.get(Question, question_id)
        assert (user.display_name, user.password_hash, user.is_active) == (
            "自定义姓名",
            "preserve-custom-hash",
            False,
        )
        assert (question.stem, question.is_deleted) == ("自定义题目", True)
        assert await session.get(UserRole, {"user_id": student_id, "role": "teacher"})
        assert not await session.get(ClassMember, {"class_id": CLASS_ID, "user_id": student_id})


async def test_conflicting_code_fails_without_partial_data(setup_db: tuple) -> None:
    _, factory, _ = setup_db
    async with factory() as session, session.begin():
        data = load_demo_data()
        code = next(q["code"] for q in data["questions"] if q["code"].startswith("DEMO24-PROB"))
        session.add(
            Question(
                id=uuid4(),
                course_id=COURSE_ID,
                knowledge_point_id=UUID(data["knowledge_points"][0]["id"]),
                created_by=ADMIN_ID,
                code=code,
                stem="已有业务题",
                question_type="fill_blank",
                correct_answer={"text": "1"},
                difficulty=1,
            )
        )
    with pytest.raises(DemoDataConflict, match="题目编码冲突"):
        async with factory() as session, session.begin():
            await seed_extended(session, apply=True)
    assert await counts(factory) == [5, 6, 3]


async def test_failure_after_new_points_flush_rolls_back(setup_db: tuple) -> None:
    _, factory, engine = setup_db

    def fail_questions(
        _conn: object, _cursor: object, statement: str, _params: object, _ctx: object, _many: bool
    ) -> None:
        if statement.startswith("INSERT INTO questions"):
            raise RuntimeError("injected demo write failure")

    event.listen(engine.sync_engine, "before_cursor_execute", fail_questions)
    try:
        with pytest.raises(RuntimeError, match="injected demo"):
            async with factory() as session, session.begin():
                await seed_extended(session, apply=True)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", fail_questions)
    assert await counts(factory) == [5, 5, 3]
    async with factory() as session, session.begin():
        await seed_extended(session, apply=True)
    assert await counts(factory) == [10, 50, 17]


async def test_bootstrap_only_empty_database_and_preserves_existing_roles(setup_db: tuple) -> None:
    _, factory, engine = setup_db
    async with factory() as session, session.begin():
        await session.execute(delete(UserRole).where(UserRole.user_id == STUDENT_ID))
        session.add(UserRole(user_id=STUDENT_ID, role="teacher"))
    async with factory() as session:
        assert not await bootstrap_baseline(session)
    async with factory() as session:
        assert not await session.get(UserRole, {"user_id": STUDENT_ID, "role": "student"})
    # fixture 的独立 schema/内存库，不触碰实际演示库。
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        assert await bootstrap_baseline(session)
    async with factory() as session, session.begin():
        await seed_extended(session, apply=True)
    assert await counts(factory) == [10, 50, 17]
