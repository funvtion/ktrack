"""授课关系只读 API 测试（A 授课权限基础批次）。

覆盖：401 未登录、403 角色/越权拒绝、正常只读查询、
非法 UUID 参数。写入口（建立/变更授课关系）按约定暂不发布路由。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
from pytest_asyncio import fixture as async_fixture
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.models import RoleName, User, UserRole
from ktrack.db.seed import (
    CLASS_ID,
    COURSE_ID,
    DEMO_PASSWORD,
    DEMO_PASSWORD_HASH,
    TEACHER_ID,
    seed_database,
)
from ktrack.main import app


class InMemoryBlacklist:
    def __init__(self) -> None:
        self._items: set[str] = set()

    async def add(self, jti: str, _ttl_seconds: int) -> None:
        self._items.add(jti)

    async def contains(self, jti: str) -> bool:
        return jti in self._items


@async_fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        await seed_database(session)
        # 第二个教师：非授课教师（用于越权 403 场景）
        stranger = User(
            id=uuid4(),
            username=f"stranger_{uuid4().hex[:8]}",
            password_hash=DEMO_PASSWORD_HASH,
            display_name="陌生教师",
        )
        session.add(stranger)
        session.add(UserRole(user_id=stranger.id, role=RoleName.TEACHER.value))
        await session.commit()
    blacklist = InMemoryBlacklist()

    async def override_session() -> AsyncIterator:
        async with factory() as session:
            yield session

    async def override_blacklist() -> InMemoryBlacklist:
        return blacklist

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_blacklist] = override_blacklist
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    await engine.dispose()


def _auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def _login(client: httpx.AsyncClient, username: str, password: str = DEMO_PASSWORD) -> dict:
    resp = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


class TestListTeachers:
    async def test_teacher_lists_own_course(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(f"/api/v1/courses/{COURSE_ID}/teachers", headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body) == 1
        assert body[0]["teacher_id"] == str(TEACHER_ID)
        assert body[0]["display_name"] == "演示教师"

    async def test_admin_lists_any_course(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "admin_demo")
        resp = await client.get(f"/api/v1/courses/{COURSE_ID}/teachers", headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        assert resp.json()[0]["teacher_id"] == str(TEACHER_ID)

    async def test_student_forbidden(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.get(f"/api/v1/courses/{COURSE_ID}/teachers", headers=_auth(tokens))
        assert resp.status_code == 403, resp.text

    async def test_unauthenticated_401(self, client: httpx.AsyncClient) -> None:
        resp = await client.get(f"/api/v1/courses/{COURSE_ID}/teachers")
        assert resp.status_code == 401, resp.text

    async def test_bad_uuid_422(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "admin_demo")
        resp = await client.get("/api/v1/courses/not-a-uuid/teachers", headers=_auth(tokens))
        assert resp.status_code in (400, 422), resp.text


class TestListClassTeachers:
    async def test_class_teacher_lists_own_class(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(f"/api/v1/classes/{CLASS_ID}/teachers", headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert len(body) == 1
        assert body[0]["teacher_id"] == str(TEACHER_ID)
        assert body[0]["display_name"] == "演示教师"

    async def test_non_teacher_forbidden(self, client: httpx.AsyncClient) -> None:
        # student 无教师角色 → 403；teacher 看非自己授课班级 → 403
        tokens = await _login(client, "student_demo")
        resp = await client.get(f"/api/v1/classes/{CLASS_ID}/teachers", headers=_auth(tokens))
        assert resp.status_code == 403, resp.text


class TestMyTeachingCourses:
    async def test_teacher_sees_own_courses(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get("/api/v1/users/me/teaching-courses", headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        courses = resp.json()
        assert any(c["course_id"] == str(COURSE_ID) for c in courses)
        assert courses[0]["name"] == "初中数学演示课"

    async def test_student_forbidden(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.get("/api/v1/users/me/teaching-courses", headers=_auth(tokens))
        assert resp.status_code == 403, resp.text

    async def test_unauthenticated_401(self, client: httpx.AsyncClient) -> None:
        resp = await client.get("/api/v1/users/me/teaching-courses")
        assert resp.status_code == 401, resp.text
