"""M3 题库与组卷 API 测试（适配组长 W1 基线：Question 单表 + JSON dict 答案）。

使用 seed 演示数据：COURSE_ID、5 个知识点（ALG/LINEAR/QUAD/FUNC/LINEAR_FUNC）、
5 道 published fill_blank 题、teacher_demo/admin_demo。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest
from pytest_asyncio import fixture as async_fixture
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.models import Course, KnowledgePoint
from ktrack.db.seed import (
    COURSE_ID,
    DEMO_PASSWORD,
    seed_database,
)
from ktrack.main import app
from ktrack.services import questions as q_service

# 知识点固定 ID（seed 定义）
KP_ALG = UUID("40000000-0000-0000-0000-000000000001")
KP_LINEAR = UUID("40000000-0000-0000-0000-000000000002")
KP_QUAD = UUID("40000000-0000-0000-0000-000000000003")
KP_FUNC = UUID("40000000-0000-0000-0000-000000000004")
OTHER_COURSE_ID = UUID("20000000-0000-0000-0000-000000000099")
OTHER_KP_ID = UUID("40000000-0000-0000-0000-000000000099")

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


async def _admin(client: httpx.AsyncClient) -> dict[str, str]:
    """题库/组卷写用例的管理员 token（M4 契约 3.8：正式题写入口仅管理员）。

    教师侧写请求 403 的回归覆盖见 test_question_requests_api.py。
    """
    return _auth(await _login(client, "admin_demo"))


async def _student(client: httpx.AsyncClient) -> dict[str, str]:
    return _auth(await _login(client, "student_demo"))


@pytest.mark.asyncio
async def test_batch_prerequisites_atomic_cycle_and_size(client: httpx.AsyncClient) -> None:
    teacher = await _teacher(client)
    url = f"/api/v1/courses/{COURSE_ID}/prerequisites/batch"
    edge = {"knowledge_point_id": str(KP_ALG), "prerequisite_id": str(KP_LINEAR)}
    reverse = {"knowledge_point_id": str(KP_LINEAR), "prerequisite_id": str(KP_ALG)}
    response = await client.post(url, json={"edges": [edge, reverse]}, headers=teacher)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "prerequisite_cycle"
    assert response.json()["error"]["details"]["edge_index"] == 1
    created = await client.post(url, json={"edges": [edge]}, headers=teacher)
    assert created.status_code == 201
    assert created.json()["created_count"] == 1
    assert created.json()["edges"][0]["knowledge_point_id"] == str(KP_ALG)
    for count in (0, 101):
        response = await client.post(url, json={"edges": [edge] * count}, headers=teacher)
        assert response.status_code == 422
        assert response.json()["error"]["details"]["received"] == count
    response = await client.post(url, json={"edges": [reverse] * 100}, headers=teacher)
    assert response.status_code == 422  # First edge closes a cycle; size 100 is accepted.
    assert response.json()["error"]["code"] == "prerequisite_cycle"


@pytest.mark.asyncio
async def test_batch_first_error_follows_request_order_across_error_types(
    client: httpx.AsyncClient,
) -> None:
    teacher = await _teacher(client)
    url = f"/api/v1/courses/{COURSE_ID}/prerequisites/batch"
    missing = {"knowledge_point_id": str(KP_ALG), "prerequisite_id": str(UUID(int=999))}
    malformed = {"knowledge_point_id": "invalid", "prerequisite_id": str(KP_LINEAR)}
    first_missing = await client.post(url, json={"edges": [missing, malformed]}, headers=teacher)
    assert first_missing.status_code == 404
    assert first_missing.json()["error"]["code"] == "missing_node"
    assert first_missing.json()["error"]["details"]["edge_index"] == 0
    first_format = await client.post(url, json={"edges": [malformed, missing]}, headers=teacher)
    assert first_format.status_code == 422
    assert first_format.json()["error"]["code"] == "invalid_format"
    assert first_format.json()["error"]["details"]["edge_index"] == 0


@pytest.mark.asyncio
async def test_prerequisite_write_returns_m2_envelope_and_cycle_path(
    client: httpx.AsyncClient,
) -> None:
    teacher = await _teacher(client)
    endpoint = f"/api/v1/courses/{COURSE_ID}/knowledge-points/{KP_LINEAR}/prerequisites"
    payload = {"prerequisite_id": str(KP_ALG)}

    created = await client.post(endpoint, json=payload, headers=teacher)
    assert created.status_code == 201, created.text
    assert created.json()["prerequisite_id"] == str(KP_ALG)

    duplicate = await client.post(endpoint, json=payload, headers=teacher)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_relation"

    cycle = await client.post(
        f"/api/v1/courses/{COURSE_ID}/knowledge-points/{KP_ALG}/prerequisites",
        json={"prerequisite_id": str(KP_LINEAR)},
        headers=teacher,
    )
    assert cycle.status_code == 422
    assert cycle.json()["error"]["code"] == "prerequisite_cycle"
    assert cycle.json()["error"]["details"]["cycle_path"] == [
        str(KP_ALG),
        str(KP_LINEAR),
        str(KP_ALG),
    ]


@pytest.mark.asyncio
async def test_prerequisite_write_auth_and_validation_use_m2_envelope(
    client: httpx.AsyncClient,
) -> None:
    endpoint = f"/api/v1/courses/{COURSE_ID}/knowledge-points/{KP_LINEAR}/prerequisites"
    payload = {"prerequisite_id": str(KP_ALG)}

    unauthenticated = await client.post(endpoint, json=payload)
    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["code"] == "unauthorized"

    forbidden = await client.post(endpoint, json=payload, headers=await _student(client))
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "forbidden"

    malformed = await client.post(
        f"/api/v1/courses/{COURSE_ID}/knowledge-points/not-a-uuid/prerequisites",
        json=payload,
        headers=await _teacher(client),
    )
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "invalid_format"
    assert isinstance(malformed.json()["error"]["details"]["errors"], list)


@pytest.mark.asyncio
async def test_prerequisite_write_rejects_cross_course_and_self_cycle(
    client: httpx.AsyncClient,
) -> None:
    session_generator = app.dependency_overrides[get_session]()
    session = await anext(session_generator)
    try:
        session.add(
            Course(
                id=OTHER_COURSE_ID,
                code="OTHER-COURSE",
                name="Other course",
                semester="2026-Fall",
                owner_id=UUID("10000000-0000-0000-0000-000000000002"),
            )
        )
        session.add(
            KnowledgePoint(
                id=OTHER_KP_ID,
                course_id=OTHER_COURSE_ID,
                code="OTHER-KP",
                name="Other knowledge point",
            )
        )
        await session.commit()
    finally:
        await session_generator.aclose()

    teacher = await _teacher(client)
    cross_course = await client.post(
        f"/api/v1/courses/{COURSE_ID}/knowledge-points/{KP_LINEAR}/prerequisites",
        json={"prerequisite_id": str(OTHER_KP_ID)},
        headers=teacher,
    )
    assert cross_course.status_code == 422
    assert cross_course.json()["error"]["code"] == "cross_course"

    self_cycle = await client.post(
        f"/api/v1/courses/{COURSE_ID}/knowledge-points/{KP_LINEAR}/prerequisites",
        json={"prerequisite_id": str(KP_LINEAR)},
        headers=teacher,
    )
    assert self_cycle.status_code == 422
    assert self_cycle.json()["error"]["code"] == "prerequisite_cycle"
    assert self_cycle.json()["error"]["details"]["cycle_path"] == [
        str(KP_LINEAR),
        str(KP_LINEAR),
    ]


@pytest.mark.asyncio
async def test_prerequisite_write_missing_node_uses_m2_error_code(
    client: httpx.AsyncClient,
) -> None:
    missing_id = UUID("49999999-0000-0000-0000-000000000099")
    response = await client.post(
        f"/api/v1/courses/{COURSE_ID}/knowledge-points/{KP_LINEAR}/prerequisites",
        json={"prerequisite_id": str(missing_id)},
        headers=await _teacher(client),
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "missing_node"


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
        headers = await _admin(client)
        for i, qtype in enumerate(["single_choice", "multiple_choice", "true_false", "fill_blank"]):
            resp = await _create(client, headers, qtype=qtype, code=f"Q-T{i}")
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["question_type"] == qtype
            assert body["status"] == "draft"
            assert body["knowledge_point_id"] == str(KP_LINEAR)

    async def test_invalid_answers_422(self, client: httpx.AsyncClient) -> None:
        headers = await _admin(client)
        cases = [
            ("single_choice", {"choices": ["A", "B"]}, {"choice": "C"}),  # 答案不在选项
            ("multiple_choice", {"choices": ["A", "B"]}, {"choices": ["A", "C"]}),  # 越界
            ("multiple_choice", {"choices": ["A", "B"]}, {"choices": []}),  # 空答案
            ("true_false", None, {"answer": "yes"}),  # 非布尔
            ("fill_blank", None, {"text": ""}),  # 空答案
        ]
        for i, (qtype, options, answer) in enumerate(cases):
            resp = await _create(
                client, headers, qtype=qtype, code=f"Q-BAD-{i}", options=options, answer=answer
            )
            assert resp.status_code == 422, f"{qtype}: {resp.text}"

    async def test_duplicate_code_in_course_409(self, client: httpx.AsyncClient) -> None:
        headers = await _admin(client)
        await _create(client, headers, code="Q-DUP")
        resp = await _create(client, headers, code="Q-DUP")
        assert resp.status_code == 409

    async def test_unknown_kp_422(self, client: httpx.AsyncClient) -> None:
        headers = await _admin(client)
        resp = await _create(client, headers, kp=UUID("99999999-0000-0000-0000-000000000000"))
        assert resp.status_code == 422

    async def test_student_cannot_create_403(self, client: httpx.AsyncClient) -> None:
        headers = await _student(client)
        resp = await _create(client, headers, code="Q-STU")
        assert resp.status_code == 403

    async def test_update_question(self, client: httpx.AsyncClient) -> None:
        headers = await _admin(client)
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
        headers = await _admin(client)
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
        headers = await _admin(client)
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
        headers = await _admin(client)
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

    async def test_generate_unknown_knowledge_point_is_422(self, client: httpx.AsyncClient) -> None:
        """旧口径回归：组卷入参知识点不存在仍返回 422，不被锁前查询改成 404。"""
        headers = await _admin(client)
        resp = await client.post(
            "/api/v1/tests/generate",
            json={
                "knowledge_point_id": str(uuid4()),
                "difficulty_quotas": [{"difficulty": 1, "count": 1}],
            },
            headers=headers,
        )
        assert resp.status_code == 422, resp.text
        assert resp.json()["detail"] == "knowledge point not found"

    async def test_generate_uses_same_course_descendants(self, client: httpx.AsyncClient) -> None:
        headers = await _admin(client)
        resp = await client.post(
            "/api/v1/tests/generate",
            json={
                "knowledge_point_id": str(KP_ALG),
                "difficulty_quotas": [{"difficulty": 1, "count": 1}],
            },
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        assert [row["code"] for row in resp.json()["questions"]] == ["Q-LINEAR-1"]

    async def test_generate_unsolvable_returns_conflict(self, client: httpx.AsyncClient) -> None:
        headers = await _admin(client)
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
        headers = await _admin(client)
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
        assert body["status"] == "draft"  # 全量测试 D-01：保存时必须显式带初始状态
        assert [q["position"] for q in body["questions"]] == [1, 2]
        assert sum(q["score"] for q in body["questions"]) == 100

    async def test_delete_referenced_question_409(self, client: httpx.AsyncClient) -> None:
        headers = await _admin(client)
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
        headers = await _admin(client)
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
        headers = await _admin(client)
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
        headers = await _admin(client)
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("bad.csv", b"a,b\n1,2", "text/csv")},
            headers=headers,
        )
        assert resp.status_code == 422


class TestStats:
    async def test_stats_by_kp(self, client: httpx.AsyncClient) -> None:
        headers = await _admin(client)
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
        headers = await _admin(client)
        resp = await client.get(
            "/api/v1/questions/stats?knowledge_point_id=99999999-0000-0000-0000-000000000000",
            headers=headers,
        )
        assert resp.status_code == 404


class TestReviewRegressions:
    """组长评审 14 项修复的回归测试（P1-1/5、P2-6/7/8/9/10/11/12）。"""

    async def test_student_list_hides_answer_and_draft(self, client: httpx.AsyncClient) -> None:
        # P1-1：学生视角不含 correct_answer 字段，且看不到草稿题
        teacher = await _admin(client)
        created = (await _create(client, teacher, code="Q-DRAFT-1", qtype="fill_blank")).json()
        assert created["status"] == "draft"
        student = await _student(client)
        resp = await client.get("/api/v1/questions", headers=student)
        assert resp.status_code == 200
        body = resp.json()
        assert all("correct_answer" not in item for item in body["items"])
        assert all(item["id"] != created["id"] for item in body["items"])
        assert all(item["status"] == "published" for item in body["items"])

    async def test_publish_flow_makes_question_visible_and_drawable(
        self, client: httpx.AsyncClient
    ) -> None:
        # P1-5：draft → published 后学生可见且可被组卷抽到
        teacher = await _admin(client)
        q = (
            await _create(
                client, teacher, code="Q-PUB-1", qtype="fill_blank", kp=KP_LINEAR, difficulty=1
            )
        ).json()
        # 发布前：组卷抽不到（LINEAR 下 seed 只有 1 道 diff=1，配额 2 不满足 → 0 与冲突原因）
        resp = await client.post(
            "/api/v1/tests/generate",
            json={
                "knowledge_point_id": str(KP_LINEAR),
                "difficulty_quotas": [{"difficulty": 1, "count": 2}],
            },
            headers=teacher,
        )
        assert resp.status_code == 200
        assert resp.json()["total_count"] == 0
        assert resp.json()["conflict_reason"] is not None
        # 发布
        resp = await client.patch(
            f"/api/v1/questions/{q['id']}/status", json={"status": "published"}, headers=teacher
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "published"
        # 学生可见
        student = await _student(client)
        resp = await client.get("/api/v1/questions", headers=student)
        assert any(item["id"] == q["id"] for item in resp.json()["items"])
        # 组卷可抽到
        resp = await client.post(
            "/api/v1/tests/generate",
            json={
                "knowledge_point_id": str(KP_LINEAR),
                "difficulty_quotas": [{"difficulty": 1, "count": 2}],
            },
            headers=teacher,
        )
        assert resp.status_code == 200
        assert resp.json()["total_count"] == 2

    async def test_retire_is_terminal_and_cannot_publish(self, client: httpx.AsyncClient) -> None:
        # P1-5：停用（retired）为终态，不可再发布
        teacher = await _admin(client)
        q = (
            await _create(client, teacher, code="Q-RET-1", qtype="fill_blank", kp=KP_LINEAR)
        ).json()
        resp = await client.patch(
            f"/api/v1/questions/{q['id']}/status", json={"status": "retired"}, headers=teacher
        )
        assert resp.status_code == 200
        resp = await client.patch(
            f"/api/v1/questions/{q['id']}/status", json={"status": "published"}, headers=teacher
        )
        assert resp.status_code == 409

    async def test_knowledge_point_must_belong_to_course(self, client: httpx.AsyncClient) -> None:
        # P2-6：跨课程知识点关联 → 422
        teacher = await _admin(client)
        session_gen = app.dependency_overrides[get_session]()
        session = await anext(session_gen)
        other_course_id = UUID("20000000-0000-0000-0000-000000000099")
        other_kp_id = UUID("40000000-0000-0000-0000-000000000099")
        try:
            from ktrack.db.models import Course, KnowledgePoint

            session.add(
                Course(
                    id=other_course_id,
                    code="MATH-OTHER",
                    name="其他课程",
                    semester="2026-fall",
                    owner_id=UUID("10000000-0000-0000-0000-000000000002"),
                )
            )
            session.add(
                KnowledgePoint(
                    id=other_kp_id,
                    course_id=other_course_id,
                    parent_id=None,
                    code="KP-OTHER",
                    name="其他知识点",
                    description="",
                    sort_order=1,
                )
            )
            await session.commit()
        finally:
            await session_gen.aclose()
        resp = await _create(client, teacher, code="Q-XKP", kp=other_kp_id)
        assert resp.status_code == 422
        assert "knowledge point" in resp.json()["detail"]

    async def test_update_to_taken_code_409(self, client: httpx.AsyncClient) -> None:
        # P2-7：更新时撞上他人编码 → 409（且排除自身）
        teacher = await _admin(client)
        await _create(client, teacher, code="Q-TAKEN")
        mine = (await _create(client, teacher, code="Q-MINE")).json()
        resp = await client.put(
            f"/api/v1/questions/{mine['id']}",
            json=_payload(code="Q-TAKEN", kp=KP_LINEAR),
            headers=teacher,
        )
        assert resp.status_code == 409
        # 保留自身编码更新不报冲突
        resp = await client.put(
            f"/api/v1/questions/{mine['id']}",
            json=_payload(code="Q-MINE", kp=KP_QUAD, stem="自身编码可更新"),
            headers=teacher,
        )
        assert resp.status_code == 200

    async def test_soft_deleted_code_not_reusable(self, client: httpx.AsyncClient) -> None:
        # P2-7：软删后编码仍占用（查重含软删记录，与 DB 唯一约束一致）
        teacher = await _admin(client)
        q = (await _create(client, teacher, code="Q-SOFTDEL")).json()
        await client.delete(f"/api/v1/questions/{q['id']}", headers=teacher)
        resp = await _create(client, teacher, code="Q-SOFTDEL")
        assert resp.status_code == 409

    async def test_csv_unknown_type_is_row_error(self, client: httpx.AsyncClient) -> None:
        # P2-8：未知题型 → 行级错误（不再 500），前后合法行照常导入
        teacher = await _admin(client)
        csv_text = (
            "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\r\n"
            "single_choice,Q-CSV-OK2,合法行,LINEAR,A|B,A,2\r\n"
            "essay,Q-CSV-BADTYPE,未知题型行,LINEAR,,答案,2\r\n"
            "fill_blank,Q-CSV-OK3,后置合法行,QUAD,,答案,2\r\n"
        )
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("q.csv", csv_text.encode("utf-8"), "text/csv")},
            headers=teacher,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["created"] == 2
        assert [e["row"] for e in body["errors"]] == [3]
        assert "未知题型" in body["errors"][0]["error"]

    async def test_csv_missing_cell_is_row_error(self, client: httpx.AsyncClient) -> None:
        # P2-9：缺字段行 → 行级错误（不再 500）
        teacher = await _admin(client)
        csv_text = (
            "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\r\n"
            "single_choice,Q-CSV-GAP,缺字段行,LINEAR,A|B,,2\r\n"
        )
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("q.csv", csv_text.encode("utf-8"), "text/csv")},
            headers=teacher,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["created"] == 0
        assert len(body["errors"]) == 1
        assert "必填列缺失" in body["errors"][0]["error"]

    async def test_multiple_choice_non_string_element_422(self, client: httpx.AsyncClient) -> None:
        # P2-10：多选元素为 dict/list 时不再触发 set() TypeError → 500
        teacher = await _admin(client)
        resp = await _create(
            client,
            teacher,
            code="Q-MCBAD",
            qtype="multiple_choice",
            options={"choices": ["A", {"x": 1}]},
            answer={"choices": ["A"]},
        )
        assert resp.status_code == 422

    async def test_invalid_uuid_path_422(self, client: httpx.AsyncClient) -> None:
        # P2-11：非法 UUID 路径参数 → 422（不再 500）
        teacher = await _admin(client)
        for method in ("put", "patch", "delete"):
            if method == "put":
                resp = await client.put(
                    "/api/v1/questions/not-a-uuid",
                    json=_payload(code="Q-X"),
                    headers=teacher,
                )
            elif method == "patch":
                resp = await client.patch(
                    "/api/v1/questions/not-a-uuid/status",
                    json={"status": "published"},
                    headers=teacher,
                )
            else:
                resp = await client.delete("/api/v1/questions/not-a-uuid", headers=teacher)
            assert resp.status_code == 422, method

    async def test_delete_question_with_attempt_reference_409(
        self, client: httpx.AsyncClient
    ) -> None:
        # P2-12：已被作答引用的题目不可删除 → 409
        teacher = await _admin(client)
        q = (await _create(client, teacher, code="Q-ATT", qtype="fill_blank")).json()
        session_gen = app.dependency_overrides[get_session]()
        session = await anext(session_gen)
        try:
            from ktrack.db.models import Attempt

            session.add(
                Attempt(
                    user_id=UUID("10000000-0000-0000-0000-000000000001"),
                    question_id=UUID(q["id"]),
                    idempotency_key="review-probe-1",
                    answer={"text": "x"},
                    is_correct=True,
                    score=1,
                )
            )
            await session.commit()
        finally:
            await session_gen.aclose()
        resp = await client.delete(f"/api/v1/questions/{q['id']}", headers=teacher)
        assert resp.status_code == 409
        assert "attempt" in resp.json()["detail"]


class TestMr5ReviewRegressions:
    """MR #5 复审 2 项 P2 + 1 项建议的回归测试。"""

    async def test_flush_unique_conflict_returns_409(
        self, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # 复审第 1 项：预查询通过后 flush() 触发唯一键冲突 → 409（不再 500）
        teacher = await _admin(client)
        await _create(client, teacher, code="Q-FLUSH")

        async def _blind(*_args: object, **_kwargs: object) -> None:
            # 模拟并发窗口：假装查不到，让数据库约束兜底
            return None

        monkeypatch.setattr(q_service, "_ensure_code_available", _blind)
        resp = await _create(client, teacher, code="Q-FLUSH")
        assert resp.status_code == 409, resp.text
        # 冲突后事务回滚，数据库仍只有一条该编码的题
        resp = await client.get("/api/v1/questions?code=Q-FLUSH", headers=teacher)
        assert resp.json()["total"] == 1

    async def test_csv_code_40_chars_ok(self, client: httpx.AsyncClient) -> None:
        # 复审第 2 项验收 1：40 字符编码可导入
        teacher = await _admin(client)
        code40 = "Q" + "x" * 39
        csv_text = (
            "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\r\n"
            f"fill_blank,{code40},40字符编码题,LINEAR,,答案,2\r\n"
        )
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("q.csv", csv_text.encode("utf-8"), "text/csv")},
            headers=teacher,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["created"] == 1, body

    async def test_csv_code_41_chars_is_row_error(self, client: httpx.AsyncClient) -> None:
        # 复审第 2 项验收 2：41 字符编码 → 行级错误，不写入
        teacher = await _admin(client)
        code41 = "Q" + "x" * 40
        csv_text = (
            "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\r\n"
            f"fill_blank,{code41},41字符编码题,LINEAR,,答案,2\r\n"
        )
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("q.csv", csv_text.encode("utf-8"), "text/csv")},
            headers=teacher,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["created"] == 0
        assert [e["row"] for e in body["errors"]] == [2]
        assert "字段校验失败" in body["errors"][0]["error"]

    async def test_csv_mixed_rows_with_long_code(self, client: httpx.AsyncClient) -> None:
        # 复审第 2 项验收 3：合法行 → 超长行 → 合法行，两条合法行成功且行号准确
        teacher = await _admin(client)
        code41 = "Q" + "y" * 40
        csv_text = (
            "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\r\n"
            "fill_blank,Q-MR5-A,合法行A,LINEAR,,答案A,2\r\n"
            f"fill_blank,{code41},超长编码行,LINEAR,,答案B,2\r\n"
            "fill_blank,Q-MR5-C,合法行C,QUAD,,答案C,2\r\n"
        )
        resp = await client.post(
            "/api/v1/questions/import",
            data={"course_id": str(COURSE_ID)},
            files={"file": ("q.csv", csv_text.encode("utf-8"), "text/csv")},
            headers=teacher,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 3
        assert body["created"] == 2
        assert [e["row"] for e in body["errors"]] == [3]
        # 两条合法行确实落库
        resp = await client.get("/api/v1/questions?code=Q-MR5-A", headers=teacher)
        assert resp.json()["total"] == 1
        resp = await client.get("/api/v1/questions?code=Q-MR5-C", headers=teacher)
        assert resp.json()["total"] == 1

    async def test_rest_api_rejects_code_over_40(self, client: httpx.AsyncClient) -> None:
        # 复审第 2 项验收 4：普通创建接口与 CSV 对编码长度约束一致（422）
        teacher = await _admin(client)
        code41 = "Q" + "z" * 40
        resp = await _create(client, teacher, code=code41)
        assert resp.status_code == 422, resp.text
