"""M4 题库变更申请/审核/版本/旧入口收紧的 API 测试（A，2026-11-23 功能包）。

覆盖契约 3.1/3.2/3.8/3.9：
- 教师只能申请，管理员批准后写正式题并为每次内容变更追加版本行；
- 基准（版本号或内容摘要）冲突 409、改 code 422、无基准 422；
- 旧 /questions 写入口教师 403 固定文案、管理员可写并写版本；
- 教师 CSV 导入先逐行校验，只有全部合法才生成 import_batch 申请。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
from pytest_asyncio import fixture as async_fixture
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.models import (
    Course,
    KnowledgePoint,
    Question,
    QuestionChangeRequest,
)
from ktrack.db.models import (
    Test as _AssessmentTest,
)
from ktrack.db.models import (
    TestQuestion as _QuizItem,
)
from ktrack.db.seed import (
    ADMIN_ID,
    COURSE_ID,
    DEMO_PASSWORD,
    TEACHER_ID,
    seed_database,
)
from ktrack.main import app
from ktrack.services import question_requests as question_requests_service

KP_LINEAR = UUID("40000000-0000-0000-0000-000000000002")
TEACHER_WRITE_DETAIL = "teacher write requires question request"

QUESTION_REQUEST_URL = "/api/v1/question-requests"


class InMemoryBlacklist:
    def __init__(self) -> None:
        self._items: set[str] = set()

    async def add(self, jti: str, _ttl_seconds: int) -> None:
        self._items.add(jti)

    async def contains(self, jti: str) -> bool:
        return jti in self._items


@async_fixture
async def env() -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]]]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        await seed_database(session)
    blacklist = InMemoryBlacklist()

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    async def override_blacklist() -> InMemoryBlacklist:
        return blacklist

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_blacklist] = override_blacklist
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac, factory
    app.dependency_overrides.clear()
    await engine.dispose()


async def _headers(client: httpx.AsyncClient, username: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": DEMO_PASSWORD}
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _content(code: str = "M4-API-1", **over: object) -> dict:
    payload: dict[str, object] = {
        "knowledge_point_id": str(KP_LINEAR),
        "code": code,
        "question_type": "fill_blank",
        "stem": f"{code} 的题干",
        "options": None,
        "correct_answer": {"text": "2"},
        "difficulty": 2,
    }
    payload.update(over)
    return payload


async def _admin_question(
    client: httpx.AsyncClient, admin: dict[str, str], *, code: str = "M4-API-1", **over: object
) -> dict:
    resp = await client.post(
        "/api/v1/questions",
        json={"course_id": str(COURSE_ID), **_content(code, **over)},
        headers=admin,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _versions(client: httpx.AsyncClient, headers: dict[str, str], question_id: str) -> dict:
    resp = await client.get(f"/api/v1/questions/{question_id}/versions", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _insert_legacy_question(
    factory: async_sessionmaker[AsyncSession], *, code: str = "LEGACY-1"
) -> UUID:
    """模拟 M4 之前入库、没有版本行的历史题。"""
    async with factory() as session:
        question = Question(
            course_id=COURSE_ID,
            knowledge_point_id=KP_LINEAR,
            created_by=TEACHER_ID,
            code=code,
            question_type="fill_blank",
            stem="历史题",
            options=None,
            correct_answer={"text": "old"},
            difficulty=3,
            status="draft",
        )
        session.add(question)
        await session.commit()
        return question.id


@pytest.mark.asyncio
async def test_teacher_create_request_then_admin_approve_writes_first_version(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")

    created = await client.post(
        QUESTION_REQUEST_URL,
        json={"course_id": str(COURSE_ID), "request_type": "create", "payload": _content()},
        headers=teacher,
    )
    assert created.status_code == 201, created.text
    request = created.json()
    assert request["status"] == "pending"
    assert request["requester_id"] == str(TEACHER_ID)
    assert request["target_question_id"] is None

    approved = await client.post(f"{QUESTION_REQUEST_URL}/{request['id']}/approve", headers=admin)
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "approved"
    assert body["result_version_no"] == 1
    assert body["created_count"] == 1

    versions = await _versions(client, teacher, str(body["result_question_id"]))
    assert versions["base_version_no"] == 1
    assert len(versions["items"]) == 1
    assert versions["items"][0]["changed_fields"] == [
        "question_type",
        "stem",
        "options",
        "correct_answer",
        "difficulty",
        "knowledge_point_id",
    ]
    assert versions["items"][0]["source_request_id"] == request["id"]


@pytest.mark.asyncio
async def test_admin_cannot_submit_request(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    resp = await client.post(
        QUESTION_REQUEST_URL,
        json={"course_id": str(COURSE_ID), "request_type": "create", "payload": _content()},
        headers=admin,
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden"


@pytest.mark.asyncio
async def test_student_cannot_submit_request(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    student = await _headers(client, "student_demo")
    resp = await client.post(
        QUESTION_REQUEST_URL,
        json={"course_id": str(COURSE_ID), "request_type": "create", "payload": _content()},
        headers=student,
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_update_request_requires_baseline(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    question = await _admin_question(client, admin)

    resp = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "update",
            "target_question_id": question["id"],
            "payload": _content("M4-API-1", stem="新题干"),
        },
        headers=teacher,
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "request_baseline_invalid"


@pytest.mark.asyncio
async def test_update_request_approve_appends_version(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    question = await _admin_question(client, admin)
    baseline_path = f"/api/v1/questions/{question['id']}/request-baseline"
    student = await _headers(client, "student_demo")
    assert (await client.get(baseline_path, headers=student)).status_code == 403
    baseline_response = await client.get(baseline_path, headers=teacher)
    assert baseline_response.status_code == 200, baseline_response.text
    baseline = baseline_response.json()
    assert baseline["stem"] == question["stem"]
    assert baseline["correct_answer"] == question["correct_answer"]

    submitted = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "update",
            "target_question_id": question["id"],
            "base_content_hash": baseline["content_hash"],
            "payload": _content("M4-API-1", stem="改后的题干", difficulty=4),
        },
        headers=teacher,
    )
    assert submitted.status_code == 201, submitted.text
    request = submitted.json()

    approved = await client.post(f"{QUESTION_REQUEST_URL}/{request['id']}/approve", headers=admin)
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["result_version_no"] == 2

    versions = await _versions(client, teacher, question["id"])
    assert versions["base_version_no"] == 2
    assert versions["items"][1]["changed_fields"] == ["stem", "difficulty"]

    async with factory() as session:
        refreshed = await session.get(Question, UUID(question["id"]))
        assert refreshed is not None
        assert refreshed.stem == "改后的题干"
        assert refreshed.difficulty == 4


@pytest.mark.asyncio
async def test_update_request_stale_version_conflict(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    question = await _admin_question(client, admin)
    # 管理员直接改一次 → 版本 2
    again = await client.put(
        f"/api/v1/questions/{question['id']}",
        json={"course_id": str(COURSE_ID), **_content("M4-API-1", stem="管理员改过")},
        headers=admin,
    )
    assert again.status_code == 200, again.text

    resp = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "update",
            "target_question_id": question["id"],
            "base_version_no": 1,
            "payload": _content("M4-API-1", stem="教师改"),
        },
        headers=teacher,
    )
    assert resp.status_code == 409
    error = resp.json()["error"]
    assert error["code"] == "request_base_conflict"
    assert error["details"]["current_version_no"] == 2


@pytest.mark.asyncio
async def test_update_request_code_is_immutable(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    question = await _admin_question(client, admin)

    resp = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "update",
            "target_question_id": question["id"],
            "base_version_no": 1,
            "payload": _content("M4-RENAMED"),
        },
        headers=teacher,
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "question_code_immutable"


@pytest.mark.asyncio
async def test_legacy_question_accepts_content_hash_baseline(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    legacy_id = await _insert_legacy_question(factory)

    versions = await _versions(client, teacher, str(legacy_id))
    assert versions["items"] == []
    assert versions["base_version_no"] is None
    current_hash = versions["current_content_hash"]

    wrong_version = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "update",
            "target_question_id": str(legacy_id),
            "base_version_no": 1,
            "payload": _content("LEGACY-1", stem="历史题改"),
        },
        headers=teacher,
    )
    assert wrong_version.status_code == 409

    ok = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "update",
            "target_question_id": str(legacy_id),
            "base_content_hash": current_hash,
            "payload": _content("LEGACY-1", stem="历史题改"),
        },
        headers=teacher,
    )
    assert ok.status_code == 201, ok.text
    approved = await client.post(f"{QUESTION_REQUEST_URL}/{ok.json()['id']}/approve", headers=admin)
    assert approved.status_code == 200, approved.text
    assert approved.json()["result_version_no"] == 1


@pytest.mark.asyncio
async def test_reject_and_withdraw_flow(env: tuple[httpx.AsyncClient, async_sessionmaker]) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")

    created = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "create",
            "payload": _content("M4-RJ-1"),
        },
        headers=teacher,
    )
    request = created.json()

    empty_reason = await client.post(
        f"{QUESTION_REQUEST_URL}/{request['id']}/reject", json={"reason": "  "}, headers=admin
    )
    assert empty_reason.status_code == 422

    rejected = await client.post(
        f"{QUESTION_REQUEST_URL}/{request['id']}/reject",
        json={"reason": "题干不清晰"},
        headers=admin,
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["reject_reason"] == "题干不清晰"

    withdraw_after = await client.post(
        f"{QUESTION_REQUEST_URL}/{request['id']}/withdraw", headers=teacher
    )
    assert withdraw_after.status_code == 409
    assert withdraw_after.json()["error"]["code"] == "request_already_reviewed"


@pytest.mark.asyncio
async def test_withdraw_pending_request(env: tuple[httpx.AsyncClient, async_sessionmaker]) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    created = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "create",
            "payload": _content("M4-WD-1"),
        },
        headers=teacher,
    )
    withdrawn = await client.post(
        f"{QUESTION_REQUEST_URL}/{created.json()['id']}/withdraw", headers=teacher
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json()["status"] == "withdrawn"


@pytest.mark.asyncio
async def test_approve_twice_returns_conflict(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    created = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "create",
            "payload": _content("M4-AP-1"),
        },
        headers=teacher,
    )
    url = f"{QUESTION_REQUEST_URL}/{created.json()['id']}/approve"
    assert (await client.post(url, headers=admin)).status_code == 200
    again = await client.post(url, headers=admin)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "request_already_reviewed"
    assert again.json()["error"]["details"]["status"] == "approved"


@pytest.mark.asyncio
async def test_teacher_direct_writes_are_forbidden(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    question = await _admin_question(client, admin)

    create = await client.post(
        "/api/v1/questions",
        json={"course_id": str(COURSE_ID), **_content("M4-DIRECT")},
        headers=teacher,
    )
    assert create.status_code == 403
    assert create.json()["detail"] == TEACHER_WRITE_DETAIL

    update = await client.put(
        f"/api/v1/questions/{question['id']}",
        json={"course_id": str(COURSE_ID), **_content("M4-API-1", stem="教师直改")},
        headers=teacher,
    )
    assert update.status_code == 403
    assert update.json()["detail"] == TEACHER_WRITE_DETAIL

    patch = await client.patch(
        f"/api/v1/questions/{question['id']}/status", json={"status": "published"}, headers=teacher
    )
    assert patch.status_code == 403

    delete = await client.delete(f"/api/v1/questions/{question['id']}", headers=teacher)
    assert delete.status_code == 403

    async with factory() as session:
        row = await session.get(Question, UUID(question["id"]))
        assert row is not None
        assert row.is_deleted is False
        assert row.stem != "教师直改"


@pytest.mark.asyncio
async def test_admin_direct_create_and_update_write_versions(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    question = await _admin_question(client, admin, code="M4-ADM-1")

    first = await _versions(client, teacher, question["id"])
    assert first["base_version_no"] == 1

    updated = await client.put(
        f"/api/v1/questions/{question['id']}",
        json={"course_id": str(COURSE_ID), **_content("M4-ADM-1", stem="管理员二次修改")},
        headers=admin,
    )
    assert updated.status_code == 200, updated.text
    second = await _versions(client, teacher, question["id"])
    assert second["base_version_no"] == 2
    assert second["items"][1]["changed_fields"] == ["stem"]


@pytest.mark.asyncio
async def test_teacher_csv_import_creates_pending_request(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    csv = (
        b"question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\n"
        b"fill_blank,M4-CSV-1,1+1=?,LINEAR,,2,1\n"
    )

    resp = await client.post(
        "/api/v1/questions/import",
        files={"file": ("questions.csv", csv, "text/csv")},
        data={"course_id": str(COURSE_ID)},
        headers=teacher,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    assert body["created"] == 0
    assert body["errors"] == []
    assert body["status"] == "pending"
    assert body["request_id"]

    listed = await client.get(
        "/api/v1/questions",
        params={"course_id": str(COURSE_ID), "code": "M4-CSV-1"},
        headers=teacher,
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 0

    approved = await client.post(
        f"{QUESTION_REQUEST_URL}/{body['request_id']}/approve", headers=admin
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["created_count"] == 1
    assert len(approved.json()["created_question_ids"]) == 1


@pytest.mark.asyncio
async def test_teacher_csv_import_reports_row_errors_without_request(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    csv = (
        "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\n"
        "unknown_type,M4-BAD-1,坏行,LINEAR,,2,1\n"
    ).encode()

    resp = await client.post(
        "/api/v1/questions/import",
        files={"file": ("questions.csv", csv, "text/csv")},
        data={"course_id": str(COURSE_ID)},
        headers=teacher,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == 0
    assert body["request_id"] is None
    assert body["errors"][0]["row"] == 2
    assert "未知题型" in body["errors"][0]["error"]


@pytest.mark.asyncio
async def test_admin_csv_import_writes_version_per_row(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    csv = (
        "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\n"
        "fill_blank,M4-CSV-ADM,管理员导入,LINEAR,,7,2\n"
    ).encode()

    resp = await client.post(
        "/api/v1/questions/import",
        files={"file": ("questions.csv", csv, "text/csv")},
        data={"course_id": str(COURSE_ID)},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == 1
    assert body["request_id"] is None

    listed = await client.get(
        "/api/v1/questions",
        params={"course_id": str(COURSE_ID), "code": "M4-CSV-ADM"},
        headers=teacher,
    )
    assert listed.status_code == 200, listed.text
    question_id = listed.json()["items"][0]["id"]
    versions = await _versions(client, teacher, question_id)
    assert versions["base_version_no"] == 1


@pytest.mark.asyncio
async def test_set_status_request_requires_admin_approval(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    question = await _admin_question(client, admin, code="M4-ST-1")

    created = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "set_status",
            "target_question_id": question["id"],
            "base_version_no": 1,
            "payload": {"status": "published"},
        },
        headers=teacher,
    )
    assert created.status_code == 201, created.text

    approved = await client.post(
        f"{QUESTION_REQUEST_URL}/{created.json()['id']}/approve", headers=admin
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["question_status"] == "published"

    listed = await client.get(
        "/api/v1/questions",
        params={"course_id": str(COURSE_ID), "code": "M4-ST-1"},
        headers=teacher,
    )
    assert listed.json()["items"][0]["status"] == "published"


@pytest.mark.asyncio
async def test_delete_request_rejects_question_used_by_test(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    question = await _admin_question(client, admin, code="M4-DEL-1")

    async with factory() as session:
        test = _AssessmentTest(title="引用试卷", teacher_id=TEACHER_ID, total_score=5)
        session.add(test)
        await session.flush()
        session.add(
            _QuizItem(test_id=test.id, question_id=UUID(question["id"]), position=1, score=5)
        )
        await session.commit()

    resp = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "delete",
            "target_question_id": question["id"],
            "base_version_no": 1,
            "payload": {},
        },
        headers=teacher,
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "question_referenced"


@pytest.mark.asyncio
async def test_request_list_is_scoped_to_course_and_status(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "create",
            "payload": _content("M4-LS-1"),
        },
        headers=teacher,
    )
    resp = await client.get(
        QUESTION_REQUEST_URL,
        params={"course_id": str(COURSE_ID), "status": "pending"},
        headers=teacher,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    assert body["items"][0]["request_type"] == "create"

    invalid = await client.get(
        QUESTION_REQUEST_URL,
        params={"course_id": str(COURSE_ID), "status": "unknown"},
        headers=teacher,
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_request_status"


@pytest.mark.asyncio
async def test_knowledge_point_outside_course_is_rejected(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, factory = env
    teacher = await _headers(client, "teacher_demo")
    async with factory() as session:
        session.add(
            Course(
                id=UUID("20000000-0000-0000-0000-000000000099"),
                code="OTHER-M4",
                name="其它课程",
                semester="2026-fall",
                owner_id=ADMIN_ID,
            )
        )
        await session.flush()
        other = KnowledgePoint(
            course_id=UUID("20000000-0000-0000-0000-000000000099"),
            code="KP-OTHER",
            name="别的课知识点",
            sort_order=1,
        )
        session.add(other)
        await session.commit()
        other_id = other.id

    resp = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "create",
            "payload": _content("M4-KP-1", knowledge_point_id=str(other_id)),
        },
        headers=teacher,
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_question_payload"
    assert "kp_not_in_course" in resp.json()["error"]["details"]["reasons"]


@pytest.mark.asyncio
async def test_student_has_no_access_to_request_list(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    client, _factory = env
    student = await _headers(client, "student_demo")
    resp = await client.get(
        QUESTION_REQUEST_URL, params={"course_id": str(COURSE_ID)}, headers=student
    )
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_locked_reload_sees_concurrent_status_change(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    """A2-01 根因：锁内重读必须绕开 ORM 身份映射缓存，看到数据库当前状态。

    并发批准/驳回曾双双返回 200：同一会话先 ``session.get`` 读了 pending，锁后再次
    ``session.get`` 命中缓存仍返回 pending，pending 检查因此失效。
    """
    client, factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    created = await client.post(
        QUESTION_REQUEST_URL,
        json={
            "course_id": str(COURSE_ID),
            "request_type": "create",
            "payload": _content("M4-RACE-1"),
        },
        headers=teacher,
    )
    assert created.status_code == 201, created.text
    request_id = UUID(created.json()["id"])

    async with factory() as session:
        cached = await session.get(QuestionChangeRequest, request_id)
        assert cached.status is not None and cached.status == "pending"
        # 模拟另一条审核路径在锁内完成并提交
        # ``synchronize_session=False``：不把这条 UPDATE 回灌到会话内的对象，
        # 才能真实模拟"缓存里仍是 pending、数据库已 approved"的并发场景。
        await session.execute(
            update(QuestionChangeRequest)
            .where(QuestionChangeRequest.id == request_id)
            .values(status="approved")
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        fresh = await question_requests_service._get_request_row(
            session, request_id=request_id, for_update=True
        )
        assert fresh.status == "approved"

    # 端到端：已批准的申请再驳回必须 409，且不产生成功审核审计
    rejected = await client.post(
        f"{QUESTION_REQUEST_URL}/{request_id}/reject",
        json={"reason": "并发落败"},
        headers=admin,
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "request_already_reviewed"
    assert rejected.json()["error"]["details"]["status"] == "approved"

    detail = await client.get(f"{QUESTION_REQUEST_URL}/{request_id}", headers=teacher)
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "approved"


@pytest.mark.asyncio
async def test_batch_approve_conflict_details_carry_question_code(
    env: tuple[httpx.AsyncClient, async_sessionmaker],
) -> None:
    """A2-02：批次批准遇到编码冲突时，error.details 必须带冲突题编码，且整批回滚。"""
    client, _factory = env
    teacher = await _headers(client, "teacher_demo")
    admin = await _headers(client, "admin_demo")
    csv = (
        "question_type,code,stem,knowledge_point_code,options,correct_answer,difficulty\n"
        "fill_blank,M4-BATCH-1,批次第一行,LINEAR,,2,1\n"
        "fill_blank,M4-BATCH-2,批次第二行,LINEAR,,2,1\n"
    ).encode()

    resp = await client.post(
        "/api/v1/questions/import",
        files={"file": ("questions.csv", csv, "text/csv")},
        data={"course_id": str(COURSE_ID)},
        headers=teacher,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["created"] == 0
    assert body["errors"] == []
    request_id = body["request_id"]

    # 待审期间管理员正式创建同码题，制造批准期冲突
    await _admin_question(client, admin, code="M4-BATCH-2")

    approved = await client.post(f"{QUESTION_REQUEST_URL}/{request_id}/approve", headers=admin)
    assert approved.status_code == 409, approved.text
    error = approved.json()["error"]
    assert error["code"] == "code_conflict"
    assert error["details"]["question_code"] == "M4-BATCH-2"

    # 整批回滚：第一行未落库，申请仍 pending
    listed = await client.get(
        "/api/v1/questions",
        params={"course_id": str(COURSE_ID), "code": "M4-BATCH-1"},
        headers=teacher,
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["total"] == 0
    detail = await client.get(f"{QUESTION_REQUEST_URL}/{request_id}", headers=teacher)
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "pending"
