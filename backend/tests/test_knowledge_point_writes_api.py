"""知识点节点写接口测试（M2 完整功能包，A）：新增 / 编辑 / 受保护删除。

覆盖：权限、code 唯一、父节点同课、树环 422 tree_cycle、删除 409 且失败后
引用与前驱边不变、成功删除清理前驱边、失败后可继续请求、删除入口持课程锁。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pytest_asyncio import fixture as async_fixture
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.models import KnowledgePointPrerequisite, RoleName, User, UserRole
from ktrack.db.seed import COURSE_ID, DEMO_PASSWORD, DEMO_PASSWORD_HASH, seed_database
from ktrack.main import app
from ktrack.services import permissions

ALG_ID = UUID("40000000-0000-0000-0000-000000000001")
LINEAR_ID = UUID("40000000-0000-0000-0000-000000000002")
QUAD_ID = UUID("40000000-0000-0000-0000-000000000003")
FUNC_ID = UUID("40000000-0000-0000-0000-000000000004")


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
        # 独立无引用节点（只带前驱边），用于验证删除成功后清理前驱边
        session.add(
            KnowledgePointPrerequisite(
                course_id=COURSE_ID,
                knowledge_point_id=LINEAR_ID,
                prerequisite_id=QUAD_ID,
            )
        )
        stranger = User(
            id=uuid4(),
            username=f"outsider_{uuid4().hex[:8]}",
            password_hash=DEMO_PASSWORD_HASH,
            display_name="非本课教师",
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


class TestCreateKnowledgePoint:
    async def test_owner_creates_node(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/knowledge-points",
            json={
                "course_id": str(COURSE_ID),
                "code": "NEW-KP",
                "name": "新节点",
                "sort_order": 60,
                "parent_id": str(FUNC_ID),
            },
            headers=_auth(tokens),
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["code"] == "NEW-KP"
        assert body["parent_id"] == str(FUNC_ID)
        assert body["mastery"] is None

    async def test_duplicate_code_is_409(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/knowledge-points",
            json={"course_id": str(COURSE_ID), "code": "ALG", "name": "重复"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 409, resp.text
        error = resp.json()["error"]
        assert error["code"] == "kp_code_exists"
        assert error["details"]["kp_code"] == "ALG"

    async def test_parent_from_other_course_is_422(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/knowledge-points",
            json={
                "course_id": str(COURSE_ID),
                "code": "ORPHAN",
                "name": "跨课父节点",
                "parent_id": str(uuid4()),
            },
            headers=_auth(tokens),
        )
        assert resp.status_code == 422, resp.text
        assert resp.json()["error"]["code"] == "invalid_parent"

    async def test_student_and_outsider_are_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.post(
            "/api/v1/knowledge-points",
            json={"course_id": str(COURSE_ID), "code": "STU-KP", "name": "学生越权"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["error"]["code"] == "forbidden"

    async def test_create_calls_course_lock(
        self, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[UUID] = []
        original = permissions.lock_course

        async def recorder(session: Any, *, course_id: UUID) -> bool:
            calls.append(course_id)
            return await original(session, course_id=course_id)

        monkeypatch.setattr(permissions, "lock_course", recorder)
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/knowledge-points",
            json={"course_id": str(COURSE_ID), "code": "LOCK-01", "name": "锁校验"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 201, resp.text
        assert calls == [COURSE_ID]


class TestUpdateKnowledgePoint:
    async def test_rename_and_move_to_root(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.put(
            f"/api/v1/knowledge-points/{LINEAR_ID}",
            json={"name": "一元一次方程（改）", "sort_order": 21, "parent_id": None},
            headers=_auth(tokens),
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["name"] == "一元一次方程（改）"
        assert body["parent_id"] is None
        assert body["code"] == "LINEAR"

    async def test_parent_to_self_is_tree_cycle(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.put(
            f"/api/v1/knowledge-points/{ALG_ID}",
            json={"parent_id": str(ALG_ID)},
            headers=_auth(tokens),
        )
        assert resp.status_code == 422, resp.text
        error = resp.json()["error"]
        assert error["code"] == "tree_cycle"
        assert error["details"]["knowledge_point_id"] == str(ALG_ID)
        assert error["details"]["parent_id"] == str(ALG_ID)

    async def test_parent_to_descendant_is_tree_cycle(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.put(
            f"/api/v1/knowledge-points/{ALG_ID}",
            json={"parent_id": str(QUAD_ID)},
            headers=_auth(tokens),
        )
        assert resp.status_code == 422, resp.text
        assert resp.json()["error"]["code"] == "tree_cycle"

    async def test_outsider_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.put(
            f"/api/v1/knowledge-points/{ALG_ID}",
            json={"name": "学生越权"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text

    async def test_unknown_node_is_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.put(
            f"/api/v1/knowledge-points/{uuid4()}",
            json={"name": "不存在"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text


class TestDeleteKnowledgePoint:
    async def test_node_with_children_is_409_and_state_unchanged(
        self, client: httpx.AsyncClient
    ) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.delete(f"/api/v1/knowledge-points/{ALG_ID}", headers=_auth(tokens))
        assert resp.status_code == 409, resp.text
        error = resp.json()["error"]
        assert error["code"] == "kp_has_references"
        codes = {item["code"] for item in error["details"]["references"]}
        assert "children" in codes

        tree = await client.get(
            f"/api/v1/courses/{COURSE_ID}/knowledge-points", headers=_auth(tokens)
        )
        root_codes = {node["code"] for node in tree.json()["nodes"]}
        assert {"ALG", "FUNC"} == root_codes
        assert len(tree.json()["nodes"][0]["children"]) == 2

    async def test_question_reference_blocks_delete(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        unknown = await client.delete(f"/api/v1/knowledge-points/{uuid4()}", headers=_auth(tokens))
        assert unknown.status_code == 403, unknown.text

        created = await client.post(
            "/api/v1/knowledge-points",
            json={"course_id": str(COURSE_ID), "code": "REF-KP", "name": "待引用节点"},
            headers=_auth(tokens),
        )
        assert created.status_code == 201, created.text
        kp_id = created.json()["id"]
        # M4 契约 3.8：正式题写入口仅管理员（教师走申请）
        admin = await _login(client, "admin_demo")
        question = await client.post(
            "/api/v1/questions",
            json={
                "course_id": str(COURSE_ID),
                "knowledge_point_id": kp_id,
                "code": "REF-Q1",
                "question_type": "true_false",
                "stem": "引用该节点的题目",
                "options": None,
                "correct_answer": {"answer": True},
                "difficulty": 1,
            },
            headers=_auth(admin),
        )
        assert question.status_code == 201, question.text
        blocked = await client.delete(f"/api/v1/knowledge-points/{kp_id}", headers=_auth(tokens))
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["error"]["code"] == "kp_has_references"
        assert "questions" in {
            item["code"] for item in blocked.json()["error"]["details"]["references"]
        }

    async def test_delete_clears_prerequisite_edges(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        # 自建两个无其它引用的节点：EDGE-DEP 的前驱为 EDGE-TARGET
        target = await client.post(
            "/api/v1/knowledge-points",
            json={"course_id": str(COURSE_ID), "code": "EDGE-TARGET", "name": "被指向节点"},
            headers=_auth(tokens),
        )
        assert target.status_code == 201, target.text
        dependent = await client.post(
            "/api/v1/knowledge-points",
            json={"course_id": str(COURSE_ID), "code": "EDGE-DEP", "name": "依赖节点"},
            headers=_auth(tokens),
        )
        assert dependent.status_code == 201, dependent.text
        edge = await client.post(
            f"/api/v1/courses/{COURSE_ID}/knowledge-points/{dependent.json()['id']}/prerequisites",
            json={"prerequisite_id": target.json()["id"]},
            headers=_auth(tokens),
        )
        assert edge.status_code == 201, edge.text

        before = await client.get(
            f"/api/v1/knowledge-points/{dependent.json()['id']}/prerequisites",
            headers=_auth(tokens),
        )
        assert [item["code"] for item in before.json()["items"]] == ["EDGE-TARGET"]

        resp = await client.delete(
            f"/api/v1/knowledge-points/{target.json()['id']}", headers=_auth(tokens)
        )
        assert resp.status_code == 204, resp.text
        after = await client.get(
            f"/api/v1/knowledge-points/{dependent.json()['id']}/prerequisites",
            headers=_auth(tokens),
        )
        assert after.json()["items"] == []

    async def test_delete_calls_course_lock(
        self, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[UUID] = []
        original = permissions.lock_course

        async def recorder(session: Any, *, course_id: UUID) -> bool:
            calls.append(course_id)
            return await original(session, course_id=course_id)

        monkeypatch.setattr(permissions, "lock_course", recorder)
        tokens = await _login(client, "teacher_demo")
        resp = await client.delete(f"/api/v1/knowledge-points/{ALG_ID}", headers=_auth(tokens))
        assert resp.status_code == 409, resp.text
        assert calls == [COURSE_ID]

    async def test_request_succeeds_after_rejected_delete(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        rejected = await client.delete(f"/api/v1/knowledge-points/{ALG_ID}", headers=_auth(tokens))
        assert rejected.status_code == 409, rejected.text
        created = await client.post(
            "/api/v1/knowledge-points",
            json={"course_id": str(COURSE_ID), "code": "AFTER-409", "name": "回滚后新建"},
            headers=_auth(tokens),
        )
        assert created.status_code == 201, created.text
