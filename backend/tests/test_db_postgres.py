"""PostgreSQL 慢速集成测试；只允许使用专用的 ``ktrack_test`` 数据库。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ktrack.core.config import get_settings
from ktrack.core.security import get_blacklist
from ktrack.db import Base, Course, KnowledgePoint, KnowledgePointPrerequisite, get_session
from ktrack.db.models import ClassTeacher, RoleName, User, UserRole
from ktrack.db.seed import (
    CLASS_ID,
    DEMO_PASSWORD,
    DEMO_PASSWORD_HASH,
    TEACHER_ID,
    seed_database,
)
from ktrack.main import app
from ktrack.services import permissions

pytestmark = pytest.mark.slow
ROOT = Path(__file__).resolve().parents[2]


def _database_name(url: str) -> str:
    return urlsplit(url.replace("+asyncpg", "")).path.removeprefix("/")


async def _assert_integrity_error(session: AsyncSession, edge: KnowledgePointPrerequisite) -> None:
    session.add(edge)
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()


@pytest.mark.skipif(
    not get_settings().run_db_integration_tests,
    reason="设置 RUN_DB_INTEGRATION_TESTS=1 后才连接 ktrack_test",
)
async def test_alembic_head_and_seed_are_reproducible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_url = get_settings().test_database_url
    assert _database_name(test_url).endswith("_test"), "安全护栏：拒绝在非测试库执行"

    monkeypatch.setenv("DATABASE_URL", test_url)
    get_settings.cache_clear()
    alembic_config = Config(str(ROOT / "backend" / "alembic.ini"))
    await asyncio.to_thread(command.upgrade, alembic_config, "head")

    engine = create_async_engine(test_url)
    async with engine.connect() as connection:
        table_names = set(await connection.run_sync(lambda sync: inspect(sync).get_table_names()))
    assert table_names == set(Base.metadata.tables) | {"alembic_version"}

    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        first = await seed_database(session)
        second = await seed_database(session)
    assert first == second
    assert second == {
        "users": 3,
        "user_roles": 3,
        "courses": 1,
        "classes": 1,
        "class_members": 2,
        "class_teachers": 1,
        "invite_codes": 1,
        "knowledge_points": 5,
        "questions": 5,
    }

    async with factory() as session:
        test_course_id = uuid4()
        other_course_id = uuid4()
        dependent_id = uuid4()
        prerequisite_id = uuid4()
        other_point_id = uuid4()
        session.add(
            Course(
                id=test_course_id,
                code=f"GRAPH-{test_course_id.hex[:8]}",
                name="前驱图约束测试课程",
                semester="2026-Fall",
                owner_id=TEACHER_ID,
            )
        )
        session.add_all(
            [
                KnowledgePoint(
                    id=dependent_id,
                    course_id=test_course_id,
                    code="DEPENDENT",
                    name="被依赖节点",
                ),
                KnowledgePoint(
                    id=prerequisite_id,
                    course_id=test_course_id,
                    code="PREREQUISITE",
                    name="前驱节点",
                ),
            ]
        )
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

        try:
            session.add(
                KnowledgePointPrerequisite(
                    course_id=test_course_id,
                    knowledge_point_id=dependent_id,
                    prerequisite_id=prerequisite_id,
                )
            )
            await session.commit()
            await _assert_integrity_error(
                session,
                KnowledgePointPrerequisite(
                    course_id=test_course_id,
                    knowledge_point_id=dependent_id,
                    prerequisite_id=prerequisite_id,
                ),
            )
            await _assert_integrity_error(
                session,
                KnowledgePointPrerequisite(
                    course_id=test_course_id,
                    knowledge_point_id=dependent_id,
                    prerequisite_id=dependent_id,
                ),
            )
            await _assert_integrity_error(
                session,
                KnowledgePointPrerequisite(
                    course_id=test_course_id,
                    knowledge_point_id=dependent_id,
                    prerequisite_id=other_point_id,
                ),
            )
        finally:
            await session.rollback()
            await session.execute(
                delete(Course).where(Course.id.in_([test_course_id, other_course_id]))
            )
            await session.commit()
    await engine.dispose()


class _MemoryBlacklist:
    """PG 慢测不依赖 Redis：登出/撤销名单只放在内存里。"""

    def __init__(self) -> None:
        self._items: set[str] = set()

    async def add(self, jti: str, _ttl_seconds: int) -> None:
        self._items.add(jti)

    async def contains(self, jti: str) -> bool:
        return jti in self._items


async def _login_token(client: httpx.AsyncClient, username: str) -> str:
    resp = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": DEMO_PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.mark.skipif(
    not get_settings().run_db_integration_tests,
    reason="设置 RUN_DB_INTEGRATION_TESTS=1 后才连接 ktrack_test",
)
async def test_revocation_blocks_inflight_grant(monkeypatch: pytest.MonkeyPatch) -> None:
    """F-R1 / D-并发撤权：撤权事务提交后，旧教师的在途添人请求必须 403 且不落库。

    交错方式与验收探针一致：教师 POST 添加第三人，服务层写入前暂停；另一条真实
    连接上的管理员 DELETE 撤销该教师关系并提交；恢复 POST 后断言被拒。验证的是
    「授权判定内嵌在写入语句」的同权规则，不是整段行锁。
    """
    test_url = get_settings().test_database_url
    assert _database_name(test_url).endswith("_test"), "安全护栏：拒绝在非测试库执行"
    monkeypatch.setenv("DATABASE_URL", test_url)
    get_settings.cache_clear()
    alembic_config = Config(str(ROOT / "backend" / "alembic.ini"))
    await asyncio.to_thread(command.upgrade, alembic_config, "head")

    engine = create_async_engine(test_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    blacklist = _MemoryBlacklist()

    async def override_session() -> AsyncIterator:
        async with factory() as session:
            yield session

    async def override_blacklist() -> _MemoryBlacklist:
        return blacklist

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_blacklist] = override_blacklist

    entered, resume = asyncio.Event(), asyncio.Event()
    pids: set[int] = set()
    original_add = permissions.add_class_teacher
    original_remove = permissions.remove_class_teacher

    async def pause_add(session, **kwargs):
        pids.add(await session.scalar(text("select pg_backend_pid()")))
        entered.set()
        await asyncio.wait_for(resume.wait(), 10)
        return await original_add(session, **kwargs)

    async def track_remove(session, **kwargs):
        pids.add(await session.scalar(text("select pg_backend_pid()")))
        return await original_remove(session, **kwargs)

    monkeypatch.setattr(permissions, "add_class_teacher", pause_add)
    monkeypatch.setattr(permissions, "remove_class_teacher", track_remove)

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with factory() as session:
            await seed_database(session)
        third_id = uuid4()
        async with factory() as session:
            session.add(
                User(
                    id=third_id,
                    username=f"pg_third_{third_id.hex[:8]}",
                    password_hash=DEMO_PASSWORD_HASH,
                    display_name="并发第三人",
                )
            )
            session.add(UserRole(user_id=third_id, role=RoleName.TEACHER.value))
            await session.commit()

        async with httpx.AsyncClient(transport=transport, base_url="http://pg-test") as client:
            teacher_headers = {
                "Authorization": f"Bearer {await _login_token(client, 'teacher_demo')}"
            }
            admin_headers = {"Authorization": f"Bearer {await _login_token(client, 'admin_demo')}"}
            pending = asyncio.create_task(
                client.post(
                    f"/api/v1/classes/{CLASS_ID}/teachers",
                    headers=teacher_headers,
                    json={"teacher_id": str(third_id)},
                )
            )
            removed_code: int | None = None
            try:
                await asyncio.wait_for(entered.wait(), 10)
                removed = await client.delete(
                    f"/api/v1/classes/{CLASS_ID}/teachers/{TEACHER_ID}",
                    headers=admin_headers,
                )
                removed_code = removed.status_code
            finally:
                resume.set()
                granted = await pending
            async with factory() as session:
                persisted = await session.scalar(
                    select(ClassTeacher.teacher_id).where(
                        ClassTeacher.class_id == CLASS_ID,
                        ClassTeacher.teacher_id == third_id,
                    )
                )
            # 还原演示班授课关系，避免本用例污染后续验收数据
            async with factory() as session:
                await permissions.add_class_teacher(
                    session,
                    class_id=CLASS_ID,
                    teacher_id=TEACHER_ID,
                    created_by=TEACHER_ID,
                    require_authorization=False,
                )
                await session.commit()
        assert removed_code == 204
        assert len(pids) == 2, "探针应落在两条独立连接上"
        assert granted.status_code == 403, granted.text
        assert persisted is None
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()
