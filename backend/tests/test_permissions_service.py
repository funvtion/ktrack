"""公共授课权限服务测试（A 授课权限基础批次）。

SQLite 内存库 + seed_database：验证回填幂等、一课多师/一师多课、
仅 owner/仅班级成员不获授课权、越权 403 与增删接口契约。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pytest_asyncio import fixture as async_fixture
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.db import Base
from ktrack.db.models import Course, RoleName, User, UserRole
from ktrack.db.seed import (
    COURSE_ID,
    DEMO_PASSWORD_HASH,
    STUDENT_ID,
    TEACHER_ID,
    seed_database,
)
from ktrack.services import permissions as perm

ANOTHER_TEACHER_ID = uuid4()
NEW_COURSE_ID = uuid4()


@async_fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        await seed_database(s)
        # 第二个教师账号（非演示数据，用于一课多师场景）
        s.add(
            User(
                id=ANOTHER_TEACHER_ID,
                username=f"teacher2_{uuid4().hex[:8]}",
                password_hash=DEMO_PASSWORD_HASH,
                display_name="第二教师",
            )
        )
        s.add(UserRole(user_id=ANOTHER_TEACHER_ID, role=RoleName.TEACHER.value))
        await s.commit()
        yield s
    await engine.dispose()


class TestBackfill:
    async def test_seed_backfills_owner(self, session: AsyncSession) -> None:
        # 演示课程 owner 是 TEACHER_ID，seed 后应自动获得授课关系
        assert await perm.is_course_teacher(session, teacher_id=TEACHER_ID, course_id=COURSE_ID)

    async def test_backfill_idempotent(self, session: AsyncSession) -> None:
        assert await perm.backfill_course_teachers(session) == 0

    async def test_owner_only_gets_no_teaching_right(self, session: AsyncSession) -> None:
        # 未经回填的新课程：仅 owner 不自动获得授课权
        session.add(
            Course(
                id=NEW_COURSE_ID,
                code=f"NEW-{uuid4().hex[:6]}",
                name="未回填新课程",
                semester="2026-fall",
                owner_id=TEACHER_ID,
            )
        )
        await session.commit()
        assert (
            await perm.is_course_teacher(session, teacher_id=TEACHER_ID, course_id=NEW_COURSE_ID)
            is False
        )

    async def test_class_member_gets_no_teaching_right(self, session: AsyncSession) -> None:
        # STUDENT_ID 是演示班成员，但不是授课教师
        assert (
            await perm.is_course_teacher(session, teacher_id=STUDENT_ID, course_id=COURSE_ID)
            is False
        )


class TestTeachRelations:
    async def test_one_course_many_teachers(self, session: AsyncSession) -> None:
        assert (
            await perm.add_course_teacher(
                session,
                course_id=COURSE_ID,
                teacher_id=ANOTHER_TEACHER_ID,
                created_by=TEACHER_ID,
            )
            is True
        )
        ids = await perm.list_course_teacher_ids(session, course_id=COURSE_ID)
        assert set(ids) == {TEACHER_ID, ANOTHER_TEACHER_ID}

    async def test_one_teacher_many_courses(self, session: AsyncSession) -> None:
        session.add(
            Course(
                id=NEW_COURSE_ID,
                code=f"NEW-{uuid4().hex[:6]}",
                name="第二门课",
                semester="2026-fall",
                owner_id=TEACHER_ID,
            )
        )
        await session.commit()
        await perm.add_course_teacher(
            session,
            course_id=NEW_COURSE_ID,
            teacher_id=TEACHER_ID,
            created_by=TEACHER_ID,
        )
        courses = await perm.list_teaching_courses(session, teacher_id=TEACHER_ID)
        assert {c["course_id"] for c in courses} == {COURSE_ID, NEW_COURSE_ID}

    async def test_add_duplicate_is_false(self, session: AsyncSession) -> None:
        assert (
            await perm.add_course_teacher(
                session,
                course_id=COURSE_ID,
                teacher_id=TEACHER_ID,
                created_by=TEACHER_ID,
            )
            is False
        )

    async def test_remove(self, session: AsyncSession) -> None:
        assert (
            await perm.remove_course_teacher(session, course_id=COURSE_ID, teacher_id=TEACHER_ID)
            is True
        )
        assert (
            await perm.is_course_teacher(session, teacher_id=TEACHER_ID, course_id=COURSE_ID)
            is False
        )
        assert (
            await perm.remove_course_teacher(session, course_id=COURSE_ID, teacher_id=TEACHER_ID)
            is False
        )


class TestEnforce:
    async def test_ensure_allows_teacher(self, session: AsyncSession) -> None:
        await perm.ensure_course_teacher(session, teacher_id=TEACHER_ID, course_id=COURSE_ID)

    async def test_ensure_rejects_non_teacher(self, session: AsyncSession) -> None:
        with pytest.raises(HTTPException) as exc:
            await perm.ensure_course_teacher(session, teacher_id=STUDENT_ID, course_id=COURSE_ID)
        assert exc.value.status_code == 403
        assert exc.value.detail == "not a course teacher"

    async def test_list_teachers_with_names(self, session: AsyncSession) -> None:
        rows = await perm.list_course_teachers(session, course_id=COURSE_ID)
        assert len(rows) == 1
        assert rows[0]["teacher_id"] == TEACHER_ID
        assert rows[0]["display_name"] == "演示教师"
