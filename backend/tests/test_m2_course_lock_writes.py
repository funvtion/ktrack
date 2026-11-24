"""写入口与删除保护共用课程锁的测试（M2 完整功能包，A）。

SQLite 下 ``SELECT ... FOR UPDATE`` 被忽略，因此这里用记录器断言**调用发生**；
真实行锁行为与并发交错由 D 在 PostgreSQL 上验收。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx
import pytest
from pytest_asyncio import fixture as async_fixture
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.seed import COURSE_ID, DEMO_PASSWORD, seed_database
from ktrack.main import app
from ktrack.services import permissions

ALG_ID = UUID("40000000-0000-0000-0000-000000000001")


class InMemoryBlacklist:
    def __init__(self) -> None:
        self._items: set[str] = set()

    async def add(self, jti: str, _ttl_seconds: int) -> None:
        self._items.add(jti)

    async def contains(self, jti: str) -> bool:
        return jti in self._items


class LockRecorder:
    """包装 ``permissions.lock_course``，记录每次调用涉及的课程。"""

    def __init__(self) -> None:
        self.calls: list[UUID] = []
        self._original = permissions.lock_course

    async def __call__(self, session: Any, *, course_id: UUID) -> bool:
        self.calls.append(course_id)
        return await self._original(session, course_id=course_id)


@async_fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        await seed_database(session)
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


@async_fixture
async def recorder(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[LockRecorder]:
    rec = LockRecorder()
    monkeypatch.setattr(permissions, "lock_course", rec)
    yield rec


def _auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def _login(client: httpx.AsyncClient, username: str = "teacher_demo") -> dict:
    resp = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": DEMO_PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _first_question_id(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    resp = await client.get(
        "/api/v1/questions", params={"course_id": str(COURSE_ID)}, headers=headers
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert items, resp.text
    return items[0]["id"]


class TestQuestionWritesHoldLock:
    async def test_create_question_locks_course(
        self, client: httpx.AsyncClient, recorder: LockRecorder
    ) -> None:
        tokens = await _login(client, "admin_demo")
        resp = await client.post(
            "/api/v1/questions",
            json={
                "course_id": str(COURSE_ID),
                "knowledge_point_id": str(ALG_ID),
                "code": "LOCK-Q1",
                "question_type": "true_false",
                "stem": "锁校验",
                "options": None,
                "correct_answer": {"answer": True},
                "difficulty": 1,
            },
            headers=_auth(tokens),
        )
        assert resp.status_code == 201, resp.text
        assert recorder.calls == [COURSE_ID]

    async def test_soft_delete_question_locks_course(
        self, client: httpx.AsyncClient, recorder: LockRecorder
    ) -> None:
        tokens = await _login(client, "admin_demo")
        headers = _auth(tokens)
        qid = await _first_question_id(client, headers)
        resp = await client.delete(f"/api/v1/questions/{qid}", headers=headers)
        assert resp.status_code == 204, resp.text
        assert recorder.calls == [COURSE_ID]

    async def test_csv_import_locks_course(
        self, client: httpx.AsyncClient, recorder: LockRecorder
    ) -> None:
        tokens = await _login(client, "admin_demo")
        csv_body = (
            "code,question_type,stem,knowledge_point_code,options,correct_answer,difficulty\n"
        )
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("import.csv", csv_body.encode("utf-8"), "text/csv")},
            headers=_auth(tokens),
        )
        assert resp.status_code == 200, resp.text
        assert recorder.calls == [COURSE_ID]


class TestTestWritesHoldLock:
    async def test_create_test_locks_course(
        self, client: httpx.AsyncClient, recorder: LockRecorder
    ) -> None:
        tokens = await _login(client)
        headers = _auth(tokens)
        qid = await _first_question_id(client, headers)
        resp = await client.post(
            "/api/v1/tests",
            json={"title": "锁校验试卷", "question_ids": [qid], "total_score": 100},
            headers=headers,
        )
        assert resp.status_code == 201, resp.text
        assert recorder.calls == [COURSE_ID]


class TestClassWritesHoldLock:
    async def test_create_class_locks_course(
        self, client: httpx.AsyncClient, recorder: LockRecorder
    ) -> None:
        tokens = await _login(client)
        resp = await client.post(
            "/api/v1/classes",
            json={"course_id": str(COURSE_ID), "name": "锁校验班"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 201, resp.text
        assert recorder.calls == [COURSE_ID]
