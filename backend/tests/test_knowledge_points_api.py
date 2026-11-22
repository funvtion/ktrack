"""知识点读取 API 测试（M2 完整功能包，A）：树、搜索、直接前驱。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
from pytest_asyncio import fixture as async_fixture
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.models import KnowledgePointPrerequisite, RoleName, User, UserRole
from ktrack.db.seed import COURSE_ID, DEMO_PASSWORD, DEMO_PASSWORD_HASH, seed_database
from ktrack.main import app

ALG_ID = UUID("40000000-0000-0000-0000-000000000001")
LINEAR_ID = UUID("40000000-0000-0000-0000-000000000002")
QUAD_ID = UUID("40000000-0000-0000-0000-000000000003")
FUNC_ID = UUID("40000000-0000-0000-0000-000000000004")
LINEAR_FUNC_ID = UUID("40000000-0000-0000-0000-000000000005")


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
            username=f"outsider_{uuid4().hex[:8]}",
            password_hash=DEMO_PASSWORD_HASH,
            display_name="非本课教师",
        )
        session.add(stranger)
        session.add(UserRole(user_id=stranger.id, role=RoleName.TEACHER.value))
        for prerequisite_id in (ALG_ID, LINEAR_ID):
            session.add(
                KnowledgePointPrerequisite(
                    course_id=COURSE_ID,
                    knowledge_point_id=QUAD_ID,
                    prerequisite_id=prerequisite_id,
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


class TestKnowledgePointTree:
    async def test_tree_is_nested_and_ordered(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            f"/api/v1/courses/{COURSE_ID}/knowledge-points", headers=_auth(tokens)
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["course_id"] == str(COURSE_ID)
        roots = body["nodes"]
        assert [node["code"] for node in roots] == ["ALG", "FUNC"]
        assert [child["code"] for child in roots[0]["children"]] == ["LINEAR", "QUAD"]
        assert [child["code"] for child in roots[1]["children"]] == ["LINEAR_FUNC"]
        assert roots[0]["parent_id"] is None
        assert roots[0]["children"][0]["parent_id"] == str(ALG_ID)
        assert roots[0]["mastery"] is None
        assert roots[0]["children"][0]["children"] == []

    async def test_student_can_read_tree(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.get(
            f"/api/v1/courses/{COURSE_ID}/knowledge-points", headers=_auth(tokens)
        )
        assert resp.status_code == 200, resp.text

    async def test_other_teacher_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            f"/api/v1/courses/{uuid4()}/knowledge-points", headers=_auth(tokens)
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["error"]["code"] == "forbidden"

    async def test_admin_unknown_course_tree_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "admin_demo")
        resp = await client.get(
            f"/api/v1/courses/{uuid4()}/knowledge-points", headers=_auth(tokens)
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["error"]["code"] == "forbidden"

    async def test_unauthenticated_is_401(self, client: httpx.AsyncClient) -> None:
        resp = await client.get(f"/api/v1/courses/{COURSE_ID}/knowledge-points")
        assert resp.status_code == 401, resp.text
        assert resp.json()["error"]["code"] == "unauthorized"


class TestKnowledgePointSearch:
    async def test_keyword_matches_code_and_name(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            "/api/v1/knowledge-points/search",
            params={"course_id": str(COURSE_ID), "q": "方程"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert {item["code"] for item in body["items"]} == {"LINEAR", "QUAD"}
        assert body["total"] == 2

    async def test_empty_keyword_returns_head_of_tree(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            "/api/v1/knowledge-points/search",
            params={"course_id": str(COURSE_ID), "limit": 2},
            headers=_auth(tokens),
        )
        assert resp.status_code == 200, resp.text
        assert [item["code"] for item in resp.json()["items"]] == ["ALG", "LINEAR"]

    async def test_admin_unknown_course_search_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "admin_demo")
        resp = await client.get(
            "/api/v1/knowledge-points/search",
            params={"course_id": str(uuid4()), "q": "方程"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["error"]["code"] == "forbidden"

    async def test_missing_course_id_is_422(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            "/api/v1/knowledge-points/search", params={"q": "方程"}, headers=_auth(tokens)
        )
        assert resp.status_code == 422, resp.text
        assert resp.json()["error"]["code"] == "invalid_format"

    async def test_limit_upper_bound_is_422(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            "/api/v1/knowledge-points/search",
            params={"course_id": str(COURSE_ID), "limit": 51},
            headers=_auth(tokens),
        )
        assert resp.status_code == 422, resp.text

    async def test_other_course_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            "/api/v1/knowledge-points/search",
            params={"course_id": str(uuid4()), "q": "方程"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["error"]["code"] == "forbidden"


class TestDirectPrerequisites:
    async def test_returns_only_direct_edges_ordered_by_code(
        self, client: httpx.AsyncClient
    ) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            f"/api/v1/knowledge-points/{QUAD_ID}/prerequisites", headers=_auth(tokens)
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["knowledge_point_id"] == str(QUAD_ID)
        assert [item["code"] for item in body["items"]] == ["ALG", "LINEAR"]
        assert set(body["items"][0]) == {"id", "code", "name"}

    async def test_node_without_prerequisites_is_empty(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            f"/api/v1/knowledge-points/{ALG_ID}/prerequisites", headers=_auth(tokens)
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["items"] == []

    async def test_unknown_node_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.get(
            f"/api/v1/knowledge-points/{uuid4()}/prerequisites", headers=_auth(tokens)
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["error"]["code"] == "forbidden"

    async def test_unauthorized_role_sees_old_envelope_unchanged(
        self, client: httpx.AsyncClient
    ) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.get(
            f"/api/v1/knowledge-points/{QUAD_ID}/prerequisites", headers=_auth(tokens)
        )
        assert resp.status_code == 200, resp.text
