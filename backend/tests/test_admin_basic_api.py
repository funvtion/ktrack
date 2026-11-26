"""管理员基础管理：真实认证、权限隔离、统计口径和角色/审计原子性。

默认 SQLite；设置 ADMIN_BASIC_PG_URL（独立 *_test 库）可在 PostgreSQL 复跑。
每项 PG 测试创建自己的随机 schema，结束只清理该 schema。
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from pytest_asyncio import fixture as async_fixture
from sqlalchemy import event, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.models import AuditLog, ClassMember, Question, User, UserRole
from ktrack.db.seed import ADMIN_ID, COURSE_ID, DEMO_PASSWORD, STUDENT_ID, TEACHER_ID, seed_database
from ktrack.main import app
from ktrack.services.admin import audit_summary


class MemoryBlacklist:
    async def contains(self, _sid: str) -> bool:
        return False


@async_fixture
async def setup_db() -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker, AsyncEngine]]:
    pg_url = os.environ.get("ADMIN_BASIC_PG_URL")
    schema = "admin_basic_" + uuid4().hex
    if pg_url:
        if not (make_url(pg_url).database or "").endswith("_test"):
            raise RuntimeError("ADMIN_BASIC_PG_URL must point to an independent *_test database")
        engine = create_async_engine(
            pg_url, connect_args={"server_settings": {"search_path": schema}}
        )
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    else:
        engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        await seed_database(session)

    async def session_override() -> AsyncIterator:
        async with factory() as session:
            yield session

    original = app.dependency_overrides.copy()
    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_blacklist] = MemoryBlacklist
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield client, factory, engine
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
        if pg_url:
            async with engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()


async def login(client: httpx.AsyncClient, username: str = "admin_demo") -> dict[str, str]:
    result = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": DEMO_PASSWORD}
    )
    assert result.status_code == 200, result.text
    return {"Authorization": "Bearer " + result.json()["access_token"]}


@pytest.mark.parametrize("path", ["/users", "/admin/stats", "/admin/audit-logs"])
async def test_admin_only(setup_db: tuple, path: str) -> None:
    client, _, _ = setup_db
    assert (await client.get("/api/v1" + path)).status_code == 401
    for username in ("teacher_demo", "student_demo"):
        assert (
            await client.get("/api/v1" + path, headers=await login(client, username))
        ).status_code == 403
    assert (await client.get("/api/v1" + path, headers=await login(client))).status_code == 200


async def test_users_paging_literal_search_and_teacher_classes(setup_db: tuple) -> None:
    client, factory, _ = setup_db
    async with factory() as session:
        # 教师只在授课关系中也应展示班级；多角色不使分页/count 重复。
        member = await session.scalar(select(ClassMember).where(ClassMember.user_id == TEACHER_ID))
        await session.delete(member)
        session.add(UserRole(user_id=TEACHER_ID, role="student"))
        await session.commit()
    headers = await login(client)
    first = (await client.get("/api/v1/users", params={"size": 2}, headers=headers)).json()
    second = (
        await client.get("/api/v1/users", params={"size": 2, "page": 2}, headers=headers)
    ).json()
    assert first["total"] == second["total"] == 3
    assert len(first["items"]) == 2 and len(second["items"]) == 1
    assert not {u["id"] for u in first["items"]} & {u["id"] for u in second["items"]}
    teacher = (
        await client.get(
            "/api/v1/users", params={"keyword": "teacher_", "role": "teacher"}, headers=headers
        )
    ).json()
    assert teacher["total"] == 1
    assert teacher["items"][0]["classes"] == ["演示 1 班"]
    assert set(teacher["items"][0]["roles"]) == {"teacher", "student"}
    assert "password" not in str(first).lower() and "token" not in str(first).lower()
    assert (await client.get("/api/v1/users", params={"keyword": "%"}, headers=headers)).json()[
        "total"
    ] == 0
    assert (await client.get("/api/v1/users", params={"page": 99}, headers=headers)).json()[
        "items"
    ] == []


@pytest.mark.parametrize(
    "path,query",
    [
        ("/users", {"size": 101}),
        ("/users", {"page": 0}),
        ("/users", {"role": "root"}),
        ("/admin/audit-logs", {"size": 0}),
        ("/admin/audit-logs", {"from": "2026-11-25", "to": "2026-11-24"}),
        ("/admin/audit-logs", {"from": "invalid"}),
        ("/admin/audit-logs", {"from": "0001-01-01"}),
        ("/admin/audit-logs", {"to": "9999-12-31"}),
    ],
)
async def test_invalid_queries(setup_db: tuple, path: str, query: dict) -> None:
    client, _, _ = setup_db
    assert (
        await client.get("/api/v1" + path, params=query, headers=await login(client))
    ).status_code == 422


async def test_stats_soft_deleted_and_unavailable_metrics(setup_db: tuple) -> None:
    client, factory, _ = setup_db
    async with factory() as session:
        question = await session.scalar(
            select(Question).where(Question.course_id == COURSE_ID).limit(1)
        )
        question.is_deleted = True
        user = await session.get(User, STUDENT_ID)
        user.is_active = False
        session.add(UserRole(user_id=TEACHER_ID, role="student"))
        await session.commit()
    data = (await client.get("/api/v1/admin/stats", headers=await login(client))).json()
    assert data["user_count"] == 3 and data["student_count"] == 2
    assert (
        data["teacher_count"]
        == data["admin_count"]
        == data["course_count"]
        == data["class_count"]
        == 1
    )
    assert data["knowledge_point_count"] == 5 and data["question_count"] == 4
    assert data["attempt_count"] == data["active_today"] == 0
    assert data["avg_mastery"] is None


async def test_role_replacement_audit_and_realtime_revocation(setup_db: tuple) -> None:
    client, factory, _ = setup_db
    headers = await login(client)
    result = await client.put(
        f"/api/v1/users/{ADMIN_ID}/role", json={"role": "student"}, headers=headers
    )
    assert result.status_code == 200 and result.json()["roles"] == ["student"]
    assert (await client.get("/api/v1/users", headers=headers)).status_code == 403
    async with factory() as session:
        log = await session.scalar(select(AuditLog))
        assert log.action == "user.role.update" and log.actor_user_id == ADMIN_ID
        assert log.details == {
            "actor_role": "admin",
            "result": "success",
            "before_roles": ["admin"],
            "after_roles": ["student"],
        }


async def test_role_and_audit_rollback_together(setup_db: tuple) -> None:
    client, factory, engine = setup_db
    headers = await login(client)

    def fail_audit(
        _conn: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _many: bool,
    ) -> None:
        if "INSERT INTO audit_logs" in statement:
            raise RuntimeError("injected audit write failure")

    event.listen(engine.sync_engine, "before_cursor_execute", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="injected audit"):
            await client.put(
                f"/api/v1/users/{TEACHER_ID}/role", json={"role": "student"}, headers=headers
            )
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", fail_audit)
    async with factory() as session:
        assert list(
            await session.scalars(select(UserRole.role).where(UserRole.user_id == TEACHER_ID))
        ) == ["teacher"]
        assert list(await session.scalars(select(AuditLog))) == []
    # 失败后新事务仍可正常使用。
    assert (
        await client.put(
            f"/api/v1/users/{TEACHER_ID}/role", json={"role": "student"}, headers=headers
        )
    ).status_code == 200


@pytest.mark.slow
async def test_pg_concurrent_role_changes_keep_audit_chain(setup_db: tuple) -> None:
    if not os.environ.get("ADMIN_BASIC_PG_URL"):
        pytest.skip("requires independent PostgreSQL test database")
    client, factory, _ = setup_db
    headers = await login(client)
    replies = await asyncio.gather(
        *(
            client.put(f"/api/v1/users/{TEACHER_ID}/role", json={"role": role}, headers=headers)
            for role in ("student", "admin")
        )
    )
    assert all(reply.status_code == 200 for reply in replies)
    async with factory() as session:
        logs = list(await session.scalars(select(AuditLog).order_by(AuditLog.id)))
        final_roles = list(
            await session.scalars(select(UserRole.role).where(UserRole.user_id == TEACHER_ID))
        )
        assert len(logs) == 2
        assert logs[0].details["before_roles"] == ["teacher"]
        assert logs[1].details["before_roles"] == logs[0].details["after_roles"]
        assert final_roles == logs[1].details["after_roles"]


async def test_audit_filters_timezone_ties_and_redaction(setup_db: tuple) -> None:
    client, factory, _ = setup_db
    start = datetime(2026, 11, 23, 16, tzinfo=UTC)
    end = datetime(2026, 11, 24, 16, tzinfo=UTC)
    async with factory() as session:
        for _i, timestamp in enumerate([start, start, end]):
            session.add(
                AuditLog(
                    actor_user_id=ADMIN_ID,
                    action="sample",
                    object_type="user",
                    created_at=timestamp,
                    details={
                        "password": "secret-demo",
                        "access_token": "token-demo",
                        "url": "postgresql://secret",
                        "payload": {"answer": "hidden"},
                    },
                )
            )
        await session.commit()
    headers = await login(client)
    query = {
        "from": "2026-11-24",
        "to": "2026-11-24",
        "actor": "admin_demo",
        "action": "sample",
        "size": 1,
    }
    first = (await client.get("/api/v1/admin/audit-logs", params=query, headers=headers)).json()
    second = (
        await client.get("/api/v1/admin/audit-logs", params={**query, "page": 2}, headers=headers)
    ).json()
    assert first["total"] == second["total"] == 2
    assert first["items"][0]["id"] > second["items"][0]["id"]
    assert first["items"][0]["actor_role"] is None and first["items"][0]["result"] is None
    assert (
        "secret-demo" not in str(first)
        and "hidden" not in str(first)
        and "token-demo" not in str(first)
    )
    assert (
        await client.get("/api/v1/admin/audit-logs", params={"actor": "%"}, headers=headers)
    ).json()["total"] == 0
    assert (
        audit_summary({"before_roles": ["student"], "after_roles": ["teacher"], "password": "bad"})
        == "before_roles: ['student']; after_roles: ['teacher']"
    )
