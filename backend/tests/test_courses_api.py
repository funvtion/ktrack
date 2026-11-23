"""课程管理 API 测试（M2 完整功能包，A）。

覆盖：401/403 envelope、角色可见范围、创建唯一性、详情统计、
受保护删除、code 不可编辑、非法 UUID。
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
from ktrack.db.models import Course, RoleName, User, UserRole
from ktrack.db.seed import (
    COURSE_ID,
    DEMO_PASSWORD,
    DEMO_PASSWORD_HASH,
    seed_database,
)
from ktrack.main import app

OTHER_COURSE_ID = uuid4()
OTHER_COURSE_CODE = "EXT-2026-01"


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
        stranger = User(
            id=uuid4(),
            username=f"owner_{uuid4().hex[:8]}",
            password_hash=DEMO_PASSWORD_HASH,
            display_name="外部教师",
        )
        session.add(stranger)
        session.add(UserRole(user_id=stranger.id, role=RoleName.TEACHER.value))
        session.add(
            Course(
                id=OTHER_COURSE_ID,
                code=OTHER_COURSE_CODE,
                name="外部课程",
                semester="2026秋",
                owner_id=stranger.id,
            )
        )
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


class TestCourseList:
    async def test_unauthenticated_uses_envelope(self, client: httpx.AsyncClient) -> None:
        resp = await client.get("/api/v1/courses")
        assert resp.status_code == 401, resp.text
        assert resp.json()["error"]["code"] == "unauthorized"

    async def test_teacher_sees_only_owner_or_teaching_courses(
        self, client: httpx.AsyncClient
    ) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get("/api/v1/courses", headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["total"] == 1
        assert [item["id"] for item in body["items"]] == [str(COURSE_ID)]
        assert body["items"][0]["owner_name"] == "演示教师"

    async def test_student_sees_class_course(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.get("/api/v1/courses", headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        assert resp.json()["total"] == 1
        assert resp.json()["items"][0]["id"] == str(COURSE_ID)

    async def test_admin_sees_all_courses(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "admin_demo")
        resp = await client.get("/api/v1/courses", headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        ids = {item["id"] for item in resp.json()["items"]}
        assert {str(COURSE_ID), str(OTHER_COURSE_ID)} == ids

    async def test_semester_filter_and_keyword(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "admin_demo")
        resp = await client.get(
            "/api/v1/courses", params={"semester": "2026秋"}, headers=_auth(tokens)
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["total"] == 1
        resp = await client.get("/api/v1/courses", params={"q": "EXT-2026"}, headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        assert resp.json()["items"][0]["code"] == OTHER_COURSE_CODE


class TestCourseDetail:
    async def test_detail_counts(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(f"/api/v1/courses/{COURSE_ID}", headers=_auth(tokens))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["knowledge_point_count"] == 5
        assert body["class_count"] == 1
        assert body["code"] == "MATH-DEMO"

    async def test_other_course_is_forbidden(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(f"/api/v1/courses/{OTHER_COURSE_ID}", headers=_auth(tokens))
        assert resp.status_code == 403, resp.text
        assert resp.json()["error"]["code"] == "forbidden"

    async def test_unknown_course_is_forbidden(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(f"/api/v1/courses/{uuid4()}", headers=_auth(tokens))
        assert resp.status_code == 403, resp.text

    async def test_invalid_uuid_is_422(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get("/api/v1/courses/not-a-uuid", headers=_auth(tokens))
        assert resp.status_code == 422, resp.text
        assert resp.json()["error"]["code"] == "invalid_format"
        assert "errors" in resp.json()["error"]["details"]


class TestCourseCreate:
    async def test_teacher_creates_course(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/courses",
            json={"code": "NEW-2027", "name": "新课程", "semester": "2027春"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["owner_name"] == "演示教师"
        assert body["code"] == "NEW-2027"

    async def test_duplicate_code_is_409(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/courses",
            json={"code": "MATH-DEMO", "name": "重复", "semester": "2027春"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 409, resp.text
        error = resp.json()["error"]
        assert error["code"] == "course_code_exists"
        assert error["details"]["course_code"] == "MATH-DEMO"

    async def test_student_create_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.post(
            "/api/v1/courses",
            json={"code": "STU-01", "name": "学生课", "semester": "2027春"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text

    async def test_blank_code_is_422(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/courses",
            json={"code": "", "name": "空码", "semester": "2027春"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 422, resp.text
        assert resp.json()["error"]["code"] == "invalid_format"


class TestCourseUpdate:
    async def test_owner_updates_name(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.put(
            f"/api/v1/courses/{COURSE_ID}",
            json={"name": "数据结构与算法"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["name"] == "数据结构与算法"
        assert resp.json()["code"] == "MATH-DEMO"

    async def test_other_teacher_is_forbidden(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.put(
            f"/api/v1/courses/{OTHER_COURSE_ID}",
            json={"name": "越权改名"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text

    async def test_admin_updates_any_course(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "admin_demo")
        resp = await client.put(
            f"/api/v1/courses/{OTHER_COURSE_ID}",
            json={"semester": "2027春"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["semester"] == "2027春"


class TestCourseDelete:
    async def test_course_with_references_is_409(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.delete(f"/api/v1/courses/{COURSE_ID}", headers=_auth(tokens))
        assert resp.status_code == 409, resp.text
        error = resp.json()["error"]
        assert error["code"] == "course_has_references"
        codes = {item["code"] for item in error["details"]["references"]}
        assert {"classes", "knowledge_points"}.issubset(codes)

    async def test_empty_course_is_deleted(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "admin_demo")
        created = await client.post(
            "/api/v1/courses",
            json={"code": "TMP-DEL", "name": "待删课程", "semester": "2027春"},
            headers=_auth(tokens),
        )
        assert created.status_code == 201, created.text
        course_id = created.json()["id"]
        resp = await client.delete(f"/api/v1/courses/{course_id}", headers=_auth(tokens))
        assert resp.status_code == 204, resp.text
        assert (
            await client.get(f"/api/v1/courses/{course_id}", headers=_auth(tokens))
        ).status_code == 403

    async def test_other_teacher_delete_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.delete(f"/api/v1/courses/{OTHER_COURSE_ID}", headers=_auth(tokens))
        assert resp.status_code == 403, resp.text
