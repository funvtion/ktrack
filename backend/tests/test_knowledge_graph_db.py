"""数据库约束测试：前驱边与树边分离并限制在同一课程。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ktrack.db import Base, Course, KnowledgePoint, KnowledgePointPrerequisite
from ktrack.db.seed import COURSE_ID, KNOWLEDGE_POINT_ROWS, TEACHER_ID, seed_database
from ktrack.services.knowledge_graph import descendant_ids
from ktrack.services.questions import generate_test

SQLITE_URL = "sqlite+aiosqlite:///:memory:"


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


async def _assert_integrity_error(session: AsyncSession, edge: KnowledgePointPrerequisite) -> None:
    session.add(edge)
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


async def test_descendant_query_is_course_scoped_ordered_and_used_for_generation() -> None:
    engine = create_async_engine(SQLITE_URL)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            await seed_database(session)
            root_id = KNOWLEDGE_POINT_ROWS[0][0]
            expected_ids = [row[0] for row in KNOWLEDGE_POINT_ROWS[:3]]

            foreign_course_id = uuid4()
            session.add(
                Course(
                    id=foreign_course_id,
                    code=f"TREE-{foreign_course_id.hex[:8]}",
                    name="另一门树测试课程",
                    semester="2026-Fall",
                    owner_id=TEACHER_ID,
                )
            )
            session.add(
                KnowledgePoint(
                    id=uuid4(),
                    course_id=foreign_course_id,
                    parent_id=root_id,
                    code="FOREIGN-CHILD",
                    name="跨课程错误子节点",
                    sort_order=-1,
                )
            )
            await session.commit()

            assert (
                await descendant_ids(session, course_id=COURSE_ID, root_id=root_id) == expected_ids
            )
            with pytest.raises(HTTPException) as denied:
                await generate_test(
                    session,
                    knowledge_point_id=root_id,
                    difficulty_quotas=[{"difficulty": 1, "count": 1}],
                    teacher_id=uuid4(),
                )
            assert denied.value.status_code == 403

            result = await generate_test(
                session,
                knowledge_point_id=root_id,
                difficulty_quotas=[{"difficulty": 1, "count": 1}],
                teacher_id=TEACHER_ID,
            )
            assert [row["code"] for row in result["questions"]] == ["Q-LINEAR-1"]
    finally:
        await engine.dispose()


async def test_prerequisite_table_enforces_basic_database_invariants() -> None:
    engine = create_async_engine(SQLITE_URL)
    event.listen(engine.sync_engine, "connect", _enable_sqlite_foreign_keys)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            await seed_database(session)
            dependent_id = KNOWLEDGE_POINT_ROWS[1][0]
            prerequisite_id = KNOWLEDGE_POINT_ROWS[0][0]
            valid_edge = KnowledgePointPrerequisite(
                course_id=COURSE_ID,
                knowledge_point_id=dependent_id,
                prerequisite_id=prerequisite_id,
            )
            session.add(valid_edge)
            await session.commit()
            session.expunge(valid_edge)

            await _assert_integrity_error(
                session,
                KnowledgePointPrerequisite(
                    course_id=COURSE_ID,
                    knowledge_point_id=dependent_id,
                    prerequisite_id=prerequisite_id,
                ),
            )
            await _assert_integrity_error(
                session,
                KnowledgePointPrerequisite(
                    course_id=COURSE_ID,
                    knowledge_point_id=dependent_id,
                    prerequisite_id=dependent_id,
                ),
            )

            other_course_id = uuid4()
            other_point_id = uuid4()
            session.add(
                Course(
                    id=other_course_id,
                    code=f"TEST-{other_course_id.hex[:8]}",
                    name="另一门测试课程",
                    semester="2026-Fall",
                    owner_id=TEACHER_ID,
                )
            )
            session.add(
                KnowledgePoint(
                    id=other_point_id,
                    course_id=other_course_id,
                    code="OTHER",
                    name="其他课程节点",
                )
            )
            await session.commit()
            await _assert_integrity_error(
                session,
                KnowledgePointPrerequisite(
                    course_id=COURSE_ID,
                    knowledge_point_id=dependent_id,
                    prerequisite_id=other_point_id,
                ),
            )
    finally:
        await engine.dispose()
