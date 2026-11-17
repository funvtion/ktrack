"""M2 单条前驱关系服务测试。"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from ktrack.db import Base
from ktrack.db.seed import COURSE_ID, KNOWLEDGE_POINT_ROWS, TEACHER_ID, seed_database
from ktrack.services.prerequisites import (
    PrerequisiteError,
    _is_duplicate_edge_error,
    add_prerequisite,
)


def test_integrity_error_detects_asyncpg_wrapped_constraint_only() -> None:
    class DriverError(Exception):
        constraint_name = "pk_kp_prerequisites"

    wrapped = Exception("driver wrapper")
    wrapped.__cause__ = DriverError()
    assert _is_duplicate_edge_error(IntegrityError("insert", {}, wrapped))
    assert not _is_duplicate_edge_error(IntegrityError("insert", {}, Exception("other")))


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


@pytest.mark.asyncio
async def test_add_prerequisite_success_duplicate_and_cycle() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    event.listen(engine.sync_engine, "connect", _enable_sqlite_foreign_keys)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            await seed_database(session)
            root_id, child_id, _ = (row[0] for row in KNOWLEDGE_POINT_ROWS[:3])

            result = await add_prerequisite(
                session,
                course_id=COURSE_ID,
                knowledge_point_id=child_id,
                prerequisite_id=root_id,
                teacher_id=TEACHER_ID,
            )
            assert result["knowledge_point_id"] == child_id

            with pytest.raises(PrerequisiteError) as duplicate:
                await add_prerequisite(
                    session,
                    course_id=COURSE_ID,
                    knowledge_point_id=child_id,
                    prerequisite_id=root_id,
                    teacher_id=TEACHER_ID,
                )
            assert duplicate.value.status_code == 409
            assert duplicate.value.code == "duplicate_relation"

            with pytest.raises(PrerequisiteError) as cycle:
                await add_prerequisite(
                    session,
                    course_id=COURSE_ID,
                    knowledge_point_id=root_id,
                    prerequisite_id=child_id,
                    teacher_id=TEACHER_ID,
                )
            assert cycle.value.status_code == 422
            assert cycle.value.code == "prerequisite_cycle"
            assert cycle.value.details["cycle_path"] == [root_id, child_id, root_id]
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_add_prerequisite_rejects_missing_node() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            await seed_database(session)
            with pytest.raises(PrerequisiteError) as missing:
                await add_prerequisite(
                    session,
                    course_id=COURSE_ID,
                    knowledge_point_id=KNOWLEDGE_POINT_ROWS[1][0],
                    prerequisite_id=uuid4(),
                    teacher_id=TEACHER_ID,
                )
            assert missing.value.status_code == 404
            assert missing.value.code == "missing_node"
    finally:
        await engine.dispose()
