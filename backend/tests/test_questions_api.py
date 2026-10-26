"""M3 题库与组卷 API 测试（适配组长 W1 基线：Question 单表 + JSON dict 答案）。

使用 seed 演示数据：COURSE_ID、5 个知识点（ALG/LINEAR/QUAD/FUNC/LINEAR_FUNC）、
5 道 published fill_blank 题、teacher_demo/admin_demo。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

import httpx
from pytest_asyncio import fixture as async_fixture
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.seed import (
    COURSE_ID,
    DEMO_PASSWORD,
    seed_database,
)
from ktrack.main import app

# 知识点固定 ID（seed 定义）
KP_ALG = UUID("40000000-0000-0000-0000-000000000001")
KP_LINEAR = UUID("40000000-0000-0000-0000-000000000002")
KP_QUAD = UUID("40000000-0000-0000-0000-000000000003")
KP_FUNC = UUID("40000000-0000-0000-0000-000000000004")

PASSWORD = "Passw0rd!"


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


async def _login(client: httpx.AsyncClient, username: str, password: str = DEMO_PASSWORD) -> dict:
    resp = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def _teacher(client: httpx.AsyncClient) -> dict[str, str]:
    return _auth(await _login(client, "teacher_demo"))


async def _student(client: httpx.AsyncClient) -> dict[str, str]:
    return _auth(await _login(client, "student_demo"))


def _payload(
    *,
    qtype: str = "single_choice",
    code: str = "Q-TEST-1",
    kp: UUID = KP_LINEAR,
    stem: str = "题干",
    options: dict | None = None,
    answer: dict | None = None,
    difficulty: int = 2,
) -> dict:
    defaults = {
        "single_choice": ({"choices": ["A", "B", "C"]}, {"choice": "A"}),
        "multiple_choice": ({"choices": ["A", "B", "C"]}, {"choices": ["A", "C"]}),
        "true_false": (None, {"answer": True}),
        "fill_blank": (None, {"text": "答案"}),
    }
    opts, ans = defaults[qtype]
    return {
        "course_id": str(COURSE_ID),
        "knowledge_point_id": str(kp),
        "code": code,
        "question_type": qtype,
        "stem": stem,
        "options": options if options is not None else opts,
        "correct_answer": answer if answer is not None else ans,
        "difficulty": difficulty,
    }


async def _create(
    client: httpx.AsyncClient, headers: dict[str, str], **overrides: object
) -> httpx.Response:
    payload = _payload(**{k: v for k, v in overrides.items() if v is not None})
    return await client.post("/api/v1/questions", json=payload, headers=headers)


class TestQuestionCrud:
    async def test_create_four_types_ok(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        for i, qtype in enumerate(["single_choice", "multiple_choice", "true_false", "fill_blank"]):
            resp = await _create(client, headers, qtype=qtype, code=f"Q-T{ i }")
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["question_type"] == qtype
            assert body["status"] == "draft"
            assert body["knowledge_point_id"] == str(KP_LINEAR)

    async def test_invalid_answers_422(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        cases = [
            ("single_choice", {"choices": ["A", "B"]}, {"choice": "C"}),  # 答案不在选项
            ("multiple_choice", {"choices": ["A", "B"]}, {"choices": ["A", "C"]}),  # 越界
            ("multiple_choice", {"choices": ["A", "B"]}, {"choices": []}),  # 空答案
            ("true_false", None, {"answer": "yes"}),  # 非布尔
            ("fill_blank", None, {"text": ""}),  # 空答案
        ]
        for i, (qtype, options, answer) in enumerate(cases):
            resp = await _create(
                client, headers, qtype=qtype, code=f"Q-BAD-{ i }", options=options, answer=answer
            )
            assert resp.status_code == 422, f"{qtype}: {resp.text}"

    async def test_duplicate_code_in_course_409(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        await _create(client, headers, code="Q-DUP")
        resp = await _create(client, headers, code="Q-DUP")
        assert resp.status_code == 409

    async def test_unknown_kp_422(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        resp = await _create(client, headers, kp=UUID("99999999-0000-0000-0000-000000000000"))
        assert resp.status_code == 422

    async def test_student_cannot_create_403(self, client: httpx.AsyncClient) -> None:
        headers = await _student(client)
        resp = await _create(client, headers, code="Q-STU")
        assert resp.status_code == 403

    async def test_update_question(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        created = (await _create(client, headers, code="Q-UPD")).json()
        resp = await client.put(
            f"/api/v1/questions/{created['id']}",
            json=_payload(code="Q-UPD2", kp=KP_QUAD, stem="改后的题干", difficulty=4),
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["stem"] == "改后的题干"
        assert body["knowledge_point_id"] == str(KP_QUAD)
        assert body["difficulty"] == 4

    async def test_delete_soft_and_hide(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        created = (await _create(client, headers, code="Q-DEL")).json()
        resp = await client.delete(f"/api/v1/questions/{created['id']}", headers=headers)
        assert resp.status_code == 204
        listing = (await client.get("/api/v1/questions", headers=headers)).json()
        assert all(item["id"] != created["id"] for item in listing["items"])
        resp = await client.put(
            f"/api/v1/questions/{created['id']}",
            json=_payload(code="Q-DEL"),
            headers=headers,
        )
        assert resp.status_code == 404


class TestQuestionFilter:
    async def test_filter_combinations(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        await _create(client, headers, code="Q-F1", kp=KP_LINEAR, difficulty=1)
        await _create(client, headers, code="Q-F2", kp=KP_QUAD, difficulty=5)
        await _create(client, headers, code="Q-F3", kp=KP_LINEAR, difficulty=5)
        # 筛选含 seed 题：LINEAR 下 2 道 seed + 2 道新建
        resp = await client.get(
            f"/api/v1/questions?knowledge_point_id={KP_LINEAR}", headers=headers
        )
        assert resp.json()["total"] == 4
        resp = await client.get("/api/v1/questions?difficulty=5", headers=headers)
        assert resp.json()["total"] == 2
        resp = await client.get("/api/v1/questions?question_type=fill_blank", headers=headers)
        assert resp.json()["total"] == 5  # 仅 seed 的 5 道（新建 3 道为 single_choice）
        resp = await client.get("/api/v1/questions?code=Q-F1", headers=headers)
        assert resp.json()["total"] == 1  # 精确匹配新建的 Q-F1（Q-FUNC-1 不含 "Q-F1"）
        resp = await client.get(
            f"/api/v1/questions?knowledge_point_id={KP_LINEAR}&difficulty=5", headers=headers
        )
        assert resp.json()["total"] == 1

    async def test_list_requires_auth_401(self, client: httpx.AsyncClient) -> None:
        resp = await client.get("/api/v1/questions")
        assert resp.status_code == 401


class TestGenerateAndTest:
    async def test_generate_ok(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        resp = await client.post(
            "/api/v1/tests/generate",
            json={
                "knowledge_point_id": str(KP_LINEAR),
                "difficulty_quotas": [{"difficulty": 1, "count": 1}, {"difficulty": 2, "count": 1}],
            },
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_count"] == 2
        assert body["conflict_reason"] is None
        ids = [q["id"] for q in body["questions"]]
        assert len(set(ids)) == 2  # 无重复

    async def test_generate_unsolvable_returns_conflict(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        resp = await client.post(
            "/api/v1/tests/generate",
            json={
                "knowledge_point_id": str(KP_QUAD),
                "difficulty_quotas": [{"difficulty": 3, "count": 2}],
            },
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total_count"] == 0
        assert body["conflict_reason"] is not None
        assert "难度 3" in body["conflict_reason"]

    async def test_create_test_persists(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        q1 = (await _create(client, headers, code="Q-P1", qtype="fill_blank", difficulty=1)).json()
        q2 = (await _create(client, headers, code="Q-P2", qtype="fill_blank", difficulty=2)).json()
        resp = await client.post(
            "/api/v1/tests",
            json={"title": "适配期中卷", "question_ids": [q1["id"], q2["id"]], "total_score": 100},
            headers=headers,
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["question_count"] == 2
        assert body["total_score"] == 100
        assert [q["position"] for q in body["questions"]] == [1, 2]
        assert sum(q["score"] for q in body["questions"]) == 100

    async def test_delete_referenced_question_409(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        q = (await _create(client, headers, code="Q-REF", qtype="fill_blank")).json()
        await client.post(
            "/api/v1/tests",
            json={"title": "引用卷", "question_ids": [q["id"]], "total_score": 10},
            headers=headers,
        )
        resp = await client.delete(f"/api/v1/questions/{q['id']}", headers=headers)
        assert resp.status_code == 409

    async def test_student_cannot_generate_403(self, client: httpx.AsyncClient) -> None:
        headers = await _student(client)
        resp = await client.post(
            "/api/v1/tests/generate",
            json={
                "knowledge_point_id": str(KP_LINEAR),
                "difficulty_quotas": [{"difficulty": 1, "count": 1}],
            },
            headers=headers,
        )
        assert resp.status_code == 403


class TestCsvImport:
    CSV_OK = (
        "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\r\n"
        "single_choice,Q-CSV-1,CSV导入题1,LINEAR,A|B|C,A,2\r\n"
        "true_false,Q-CSV-2,CSV判断题,QUAD,,true,1\r\n"
    )
    CSV_WITH_ERRORS = (
        "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\r\n"
        "single_choice,Q-CSV-OK,合法行,LINEAR,A|B,A,2\r\n"
        "single_choice,Q-CSV-BAD,坏答案行,LINEAR,A|B,C,2\r\n"
        "fill_blank,Q-CSV-NOKP,坏知识点行,NOPE,,答案,2\r\n"
    )

    async def test_import_ok(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("questions.csv", self.CSV_OK.encode("utf-8"), "text/csv")},
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 2
        assert body["created"] == 2
        assert body["errors"] == []

    async def test_import_row_level_errors(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("questions.csv", self.CSV_WITH_ERRORS.encode("utf-8"), "text/csv")},
            headers=headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 3
        assert body["created"] == 1
        assert {e["row"] for e in body["errors"]} == {3, 4}

    async def test_import_invalid_columns_422(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("bad.csv", b"a,b\n1,2", "text/csv")},
            headers=headers,
        )
        assert resp.status_code == 422


class TestStats:
    async def test_stats_by_kp(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        # seed: LINEAR 下有 2 道 fill_blank（难度 1、2）
        resp = await client.get(
            f"/api/v1/questions/stats?knowledge_point_id={KP_LINEAR}", headers=headers
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["knowledge_point_name"] == "一元一次方程"
        assert body["by_difficulty"] == {"1": 1, "2": 1}
        assert body["by_type"] == {"fill_blank": 2}

    async def test_stats_unknown_kp_404(self, client: httpx.AsyncClient) -> None:
        headers = await _teacher(client)
        resp = await client.get(
            "/api/v1/questions/stats?knowledge_point_id=99999999-0000-0000-0000-000000000000",
            headers=headers,
        )
        assert resp.status_code == 404
