"""M4 组卷草稿、差异同步、多班发布与发布读取的 API 测试（A，契约 3.3–3.6）。

覆盖：
- 预览只读、按知识点+难度配额抽样并给出 shortfalls；
- 草稿创建 revision=0、全量替换要求 expected_revision、删除单项 revision+1；
- 差异复查 kinds（changed/retired/deleted）与 sync=refresh 刷新基准；
- 发布固定快照、同课版本号递增、草稿过期 draft_outdated、重复发布 409；
- 学生列表 can_submit/submitted 拼接、学生详情 HTTP 与 OpenAPI 都不含答案字段。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pytest_asyncio import fixture as async_fixture
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import create_access_token, get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.models import (
    ClassTeacher,
    Publication,
    PublicationItem,
    Question,
    QuestionVersion,
    User,
    UserRole,
)
from ktrack.db.models import (
    TestDraft as _TestDraft,
)
from ktrack.db.models import (
    TestDraftStatus as _TestDraftStatus,
)
from ktrack.db.seed import (
    CLASS_ID,
    COURSE_ID,
    DEMO_PASSWORD,
    STUDENT_ID,
    TEACHER_ID,
    seed_database,
)
from ktrack.main import app
from ktrack.services import publications as publication_service

DRAFT_URL = "/api/v1/test-drafts"
PUB_URL = "/api/v1/publications"
STUDENT_PUB_URL = "/api/v1/student/publications"
KP_LINEAR = UUID("40000000-0000-0000-0000-000000000002")
SECRET_KEYS = {"correct_answer", "explanation", "answer"}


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
        # seed 自带的历史题（无版本行）会干扰按知识点抽样，本文件只保留自建题
        await session.execute(delete(Question))
        await session.commit()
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


async def _published_questions(
    client: httpx.AsyncClient, admin: dict[str, str], *, count: int = 3
) -> list[dict[str, Any]]:
    """管理员建题并发布（preview 只抽 status=published）。"""
    out: list[dict[str, Any]] = []
    for index in range(count):
        resp = await client.post(
            "/api/v1/questions",
            json={
                "course_id": str(COURSE_ID),
                "knowledge_point_id": str(KP_LINEAR),
                "code": f"M4-DRAFT-{index}",
                "question_type": "single_choice",
                "stem": f"第 {index} 题的题干",
                "options": {
                    "choices": [f"{chr(65 + index)}. 选项甲", f"{chr(66 + index)}. 选项乙"]
                },
                "correct_answer": {"choice": f"{chr(65 + index)}. 选项甲"},
                "difficulty": 2,
            },
            headers=admin,
        )
        assert resp.status_code == 201, resp.text
        question = resp.json()
        patch = await client.patch(
            f"/api/v1/questions/{question['id']}/status",
            json={"status": "published"},
            headers=admin,
        )
        assert patch.status_code == 200, patch.text
        out.append(question)
    return out


def _quota_spec(count: int) -> dict[str, Any]:
    return {
        "groups": [
            {
                "knowledge_point_id": str(KP_LINEAR),
                "quotas": [{"difficulty": 2, "count": count}],
            }
        ]
    }


async def _preview(
    client: httpx.AsyncClient, teacher: dict[str, str], *, count: int = 3
) -> dict[str, Any]:
    resp = await client.post(
        f"{DRAFT_URL}/preview",
        json={"course_id": str(COURSE_ID), "quota_spec": _quota_spec(count)},
        headers=teacher,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _draft_items(preview: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "source_question_id": item["source_question_id"],
            "expected_content_hash": item["content_hash"],
            "score": 5,
        }
        for item in preview["items"]
    ]


async def _create_draft(
    client: httpx.AsyncClient, teacher: dict[str, str], items: list[dict[str, Any]]
) -> dict[str, Any]:
    resp = await client.post(
        DRAFT_URL,
        json={
            "course_id": str(COURSE_ID),
            "title": "M4 组卷草稿",
            "quota_spec": _quota_spec(len(items)),
            "items": items,
        },
        headers=teacher,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _publish(
    client: httpx.AsyncClient,
    teacher: dict[str, str],
    draft: dict[str, Any],
    class_ids: list[str] | None = None,
) -> dict[str, Any]:
    resp = await client.post(
        PUB_URL,
        json={
            "draft_id": draft["id"],
            "expected_revision": draft["revision"],
            "class_ids": class_ids or [str(CLASS_ID)],
        },
        headers=teacher,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _outsider_teacher(
    factory: async_sessionmaker[AsyncSession],
    *,
    username: str,
    in_demo_class: bool = False,
) -> dict[str, str]:
    """造一个真实存在的 teacher 账号（可选加入演示班授课关系），直接签发 JWT。

    用于 A3-01/A3-02：账号"有 teacher 角色、但没有该课归属"是最小复现条件，
    不能借用 teacher_demo（它本来就在演示班授课关系里）。
    """
    user_id = uuid4()
    async with factory() as session:
        session.add(
            User(
                id=user_id,
                username=username,
                password_hash="x",
                display_name=username,
                is_active=True,
            )
        )
        session.add(UserRole(user_id=user_id, role="teacher"))
        # 真实 PostgreSQL 先检查父表外键：先把 users / user_roles 落库，
        # 再插 class_teachers，避免同批未排序 flush 撞子表外键（D 报告指出的夹具移植问题）。
        await session.flush()
        if in_demo_class:
            session.add(ClassTeacher(class_id=CLASS_ID, teacher_id=user_id, created_by=TEACHER_ID))
        await session.commit()
    return {"Authorization": f"Bearer {create_access_token(user_id, ['teacher'], str(uuid4()))}"}


def _error_code(response: httpx.Response) -> str:
    return str(response.json()["error"]["code"])


def _schema_props(name: str) -> dict[str, Any]:
    """直接读 app 生成的 OpenAPI（本测试 app 未挂 /openapi.json 路由）。"""
    spec = app.openapi()
    return spec["components"]["schemas"][name]["properties"]


def _keys_recursive(value: Any, out: set[str]) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            out.add(key)
            _keys_recursive(item, out)
    elif isinstance(value, list):
        for item in value:
            _keys_recursive(item, out)


@pytest.mark.asyncio
async def test_preview_returns_items_with_hash_and_shortfall(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)

    preview = await _preview(client, teacher, count=2)
    assert preview["total_count"] == 2
    assert preview["shortfalls"] == []
    for item in preview["items"]:
        assert item["content_hash"]
        assert item["correct_answer"]

    # 要 5 道但只有 3 道 → shortfalls 与 conflict_reason 同时给出
    short = await _preview(client, teacher, count=5)
    assert short["total_count"] == 3
    assert short["shortfalls"][0]["required"] == 5
    assert short["shortfalls"][0]["available"] == 3
    assert short["conflict_reason"]


@pytest.mark.asyncio
async def test_create_draft_returns_revision_zero_and_items(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)

    draft = await _create_draft(client, teacher, _draft_items(preview))
    assert draft["revision"] == 0
    assert draft["status"] == "draft"
    assert draft["question_count"] == 3
    assert draft["total_score"] == "15.00"
    assert [item["position"] for item in draft["items"]] == [1, 2, 3]
    assert draft["items"][0]["base_content_hash"]


@pytest.mark.asyncio
async def test_update_draft_requires_matching_revision(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    draft = await _create_draft(client, teacher, _draft_items(preview))

    stale = await client.put(
        f"{DRAFT_URL}/{draft['id']}",
        json={"expected_revision": 99, "items": _draft_items(preview)},
        headers=teacher,
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["code"] == "draft_revision_conflict"

    ok = await client.put(
        f"{DRAFT_URL}/{draft['id']}",
        json={"expected_revision": 0, "title": "改后的标题", "items": _draft_items(preview)[:2]},
        headers=teacher,
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["revision"] == 1
    assert body["title"] == "改后的标题"
    assert body["question_count"] == 2


@pytest.mark.asyncio
async def test_delete_draft_item_bumps_revision(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    draft = await _create_draft(client, teacher, _draft_items(preview))

    resp = await client.delete(
        f"{DRAFT_URL}/{draft['id']}/items/{draft['items'][1]['item_id']}", headers=teacher
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["revision"] == 1
    assert body["question_count"] == 2

    unknown = await client.delete(
        f"{DRAFT_URL}/{draft['id']}/items/00000000-0000-0000-0000-000000000000", headers=teacher
    )
    assert unknown.status_code == 404, unknown.text
    assert unknown.json()["error"]["code"] == "draft_item_not_found"


@pytest.mark.asyncio
async def test_diff_and_sync_refresh_rebase_items(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    questions = await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    draft = await _create_draft(client, teacher, _draft_items(preview))

    clean = await client.get(f"{DRAFT_URL}/{draft['id']}/diff", headers=teacher)
    assert clean.status_code == 200, clean.text
    assert clean.json()["has_changes"] is False, [
        (i["kind"], i["changed_fields"]) for i in clean.json()["items"]
    ]

    target = questions[0]
    edited = await client.put(
        f"/api/v1/questions/{target['id']}",
        json={
            "knowledge_point_id": str(KP_LINEAR),
            "code": target["code"],
            "question_type": "single_choice",
            "stem": "题干已改",
            "options": target["options"],
            "correct_answer": target["correct_answer"],
            "difficulty": 2,
        },
        headers=admin,
    )
    assert edited.status_code == 200, edited.text

    dirty = await client.get(f"{DRAFT_URL}/{draft['id']}/diff", headers=teacher)
    assert dirty.status_code == 200, dirty.text
    body = dirty.json()
    assert body["has_changes"] is True
    kinds = [entry["kind"] for entry in body["items"]]
    assert "changed" in kinds
    changed_entry = next(entry for entry in body["items"] if entry["kind"] == "changed")
    assert "stem" in changed_entry["changed_fields"]
    assert changed_entry["current"]["stem"] == "题干已改"

    sync = await client.post(
        f"{DRAFT_URL}/{draft['id']}/sync",
        json={"expected_revision": 0, "resolution": "refresh"},
        headers=teacher,
    )
    assert sync.status_code == 200, sync.text
    assert sync.json()["affected_count"] == 3
    assert sync.json()["revision"] == 1

    rebased = await client.get(f"{DRAFT_URL}/{draft['id']}/diff", headers=teacher)
    assert rebased.json()["has_changes"] is False

    keep = await client.post(
        f"{DRAFT_URL}/{draft['id']}/sync",
        json={"expected_revision": 1, "resolution": "keep"},
        headers=teacher,
    )
    assert keep.status_code == 422, keep.text
    assert keep.json()["error"]["code"] == "invalid_format"


@pytest.mark.asyncio
async def test_publish_writes_fixed_snapshot_with_version_number(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    draft = await _create_draft(client, teacher, _draft_items(preview))

    published = await _publish(client, teacher, draft)
    assert published["version_no"] == 1
    assert published["grading_version"] == "g1"
    assert published["question_count"] == 3
    assert published["total_score"] == "15.00"
    assert published["content_hash"]
    assert published["targets"][0]["class_id"] == str(CLASS_ID)
    assert published["targets"][0]["class_name"] == "演示 1 班"

    # 草稿发布后不能再改
    second = await client.post(
        PUB_URL,
        json={
            "draft_id": draft["id"],
            "expected_revision": draft["revision"],
            "class_ids": [str(CLASS_ID)],
        },
        headers=teacher,
    )
    assert second.status_code == 409, second.text
    assert second.json()["error"]["code"] == "draft_has_publication"

    detail = await client.get(f"{PUB_URL}/{published['id']}", headers=teacher)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["publisher"]["id"]
    assert body["items"][0]["correct_answer"]
    assert body["items"][0]["score"] == "5.00"


@pytest.mark.asyncio
async def test_second_publication_in_same_course_increments_version(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    first = await _publish(
        client, teacher, await _create_draft(client, teacher, _draft_items(preview))
    )
    second = await _publish(
        client, teacher, await _create_draft(client, teacher, _draft_items(preview)[:1])
    )
    assert first["version_no"] == 1
    assert second["version_no"] == 2

    listed = await client.get(f"{PUB_URL}?course_id={COURSE_ID}", headers=teacher)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 2
    assert body["items"][0]["target_count"] == 1

    published_only = await client.get(
        f"{PUB_URL}?course_id={COURSE_ID}&status=published", headers=teacher
    )
    assert published_only.status_code == 200, published_only.text
    assert published_only.json()["total"] == 2

    bad_status = await client.get(f"{PUB_URL}?course_id={COURSE_ID}&status=draft", headers=teacher)
    assert bad_status.status_code == 422, bad_status.text
    assert bad_status.json()["error"]["code"] == "invalid_format"


@pytest.mark.asyncio
async def test_publish_outdated_draft_returns_409(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    questions = await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    draft = await _create_draft(client, teacher, _draft_items(preview))

    target = questions[0]
    edited = await client.put(
        f"/api/v1/questions/{target['id']}",
        json={
            "knowledge_point_id": str(KP_LINEAR),
            "code": target["code"],
            "question_type": "single_choice",
            "stem": "发布前又改了题干",
            "options": target["options"],
            "correct_answer": target["correct_answer"],
            "difficulty": 2,
        },
        headers=admin,
    )
    assert edited.status_code == 200, edited.text

    resp = await client.post(
        PUB_URL,
        json={
            "draft_id": draft["id"],
            "expected_revision": draft["revision"],
            "class_ids": [str(CLASS_ID)],
        },
        headers=teacher,
    )
    assert resp.status_code == 409, resp.text
    body = resp.json()
    assert body["error"]["code"] == "draft_outdated"
    assert body["error"]["details"]["items"][0]["kind"] == "changed"


@pytest.mark.asyncio
async def test_publish_rejects_target_class_without_publisher_teacher_right(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    draft = await _create_draft(client, teacher, _draft_items(preview))

    # 管理员建的班：teacher 不是该班授课教师 → 422 not_class_teacher
    created = await client.post(
        "/api/v1/classes", json={"course_id": str(COURSE_ID), "name": "管理员建的班"}, headers=admin
    )
    assert created.status_code == 201, created.text
    resp = await client.post(
        PUB_URL,
        json={
            "draft_id": draft["id"],
            "expected_revision": draft["revision"],
            "class_ids": [created.json()["id"]],
        },
        headers=teacher,
    )
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["error"]["code"] == "invalid_class_target"
    assert body["error"]["details"]["class_ids"][0]["reason"] == "not_class_teacher"

    # 不存在的班级 → class_not_in_course
    missing = await client.post(
        PUB_URL,
        json={
            "draft_id": draft["id"],
            "expected_revision": draft["revision"],
            "class_ids": ["00000000-0000-0000-0000-000000000000"],
        },
        headers=teacher,
    )
    assert missing.status_code == 422, missing.text
    assert missing.json()["error"]["details"]["class_ids"][0]["reason"] == "class_not_in_course"


@pytest.mark.asyncio
async def test_student_list_and_detail_hide_answer_fields(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    student = await _headers(client, "student_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    published = await _publish(
        client, teacher, await _create_draft(client, teacher, _draft_items(preview))
    )

    listed = await client.get(STUDENT_PUB_URL, headers=student)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 1
    entry = body["items"][0]
    assert entry["publication_id"] == published["id"]
    assert entry["submitted"] is False
    assert entry["can_submit"] is True

    detail = await client.get(f"{STUDENT_PUB_URL}/{published['id']}", headers=student)
    assert detail.status_code == 200, detail.text
    keys: set[str] = set()
    _keys_recursive(detail.json(), keys)
    assert not (SECRET_KEYS & keys)  # 递归键集合不含答案与解析
    assert detail.json()["items"][0]["options"]["choices"]

    schema = app.openapi()
    item_schema = schema["components"]["schemas"]["StudentPublicationItemOut"]
    assert set(item_schema["properties"]) & SECRET_KEYS == set()
    detail_schema = schema["components"]["schemas"]["StudentPublicationOut"]
    assert set(detail_schema["properties"]) & SECRET_KEYS == set()


@pytest.mark.asyncio
async def test_student_detail_forbidden_after_leaving_target_class(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    student = await _headers(client, "student_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    published = await _publish(
        client, teacher, await _create_draft(client, teacher, _draft_items(preview))
    )

    removed = await client.delete(
        f"/api/v1/classes/{CLASS_ID}/members/{STUDENT_ID}", headers=teacher
    )
    assert removed.status_code == 204, removed.text

    detail = await client.get(f"{STUDENT_PUB_URL}/{published['id']}", headers=student)
    assert detail.status_code == 403, detail.text
    assert detail.json()["error"]["code"] == "forbidden"

    listed = await client.get(STUDENT_PUB_URL, headers=student)
    assert listed.status_code == 200
    assert listed.json()["total"] == 0


@pytest.mark.asyncio
async def test_teacher_draft_delete_and_publication_visibility(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=3)
    draft = await _create_draft(client, teacher, _draft_items(preview))

    draft_list = await client.get(f"{DRAFT_URL}?course_id={COURSE_ID}", headers=teacher)
    assert draft_list.status_code == 200, draft_list.text
    assert draft_list.json()["total"] == 1

    deleted = await client.delete(f"{DRAFT_URL}/{draft['id']}", headers=teacher)
    assert deleted.status_code == 204, deleted.text
    gone = await client.get(f"{DRAFT_URL}/{draft['id']}", headers=teacher)
    assert gone.status_code == 404, gone.text

    published = await _publish(
        client, teacher, await _create_draft(client, teacher, _draft_items(preview)[:1])
    )
    admin_view = await client.get(f"{PUB_URL}/{published['id']}", headers=admin)
    assert admin_view.status_code == 200, admin_view.text
    student_view = await client.get(
        f"{PUB_URL}/{published['id']}", headers=await _headers(client, "student_demo")
    )
    assert student_view.status_code == 403, student_view.text


@pytest.mark.asyncio
async def test_create_draft_rejects_duplicate_unknown_and_stale_hash(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=3)
    preview = await _preview(client, teacher, count=2)
    items = _draft_items(preview)

    duplicated = items + [dict(items[0], score=6)]
    dup = await client.post(
        DRAFT_URL,
        json={"course_id": str(COURSE_ID), "title": "重复题草稿", "items": duplicated},
        headers=teacher,
    )
    assert dup.status_code == 422, dup.text
    assert dup.json()["error"]["code"] == "invalid_format"
    assert "duplicate" in dup.json()["error"]["message"]

    unknown = await client.post(
        DRAFT_URL,
        json={
            "course_id": str(COURSE_ID),
            "title": "未知题草稿",
            "items": [
                {
                    "source_question_id": "00000000-0000-0000-0000-000000000000",
                    "expected_content_hash": "x" * 16,
                    "score": 5,
                }
            ],
        },
        headers=teacher,
    )
    assert unknown.status_code == 404, unknown.text
    assert unknown.json()["error"]["code"] == "question_not_found"

    stale_items = [dict(item, expected_content_hash="deadbeef" * 4) for item in items]
    stale = await client.post(
        DRAFT_URL,
        json={
            "course_id": str(COURSE_ID),
            "title": "过期草稿",
            "quota_spec": _quota_spec(2),
            "items": stale_items,
        },
        headers=teacher,
    )
    assert stale.status_code == 409, stale.text
    body = stale.json()
    assert body["error"]["code"] == "preview_stale"
    assert len(body["error"]["details"]["changed_items"]) == 2


@pytest.mark.asyncio
async def test_published_snapshot_stays_frozen_after_question_edit(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    student = await _headers(client, "student_demo")
    questions = await _published_questions(client, admin, count=2)
    preview = await _preview(client, teacher, count=2)
    published = await _publish(
        client, teacher, await _create_draft(client, teacher, _draft_items(preview))
    )

    detail_before = await client.get(f"{PUB_URL}/{published['id']}", headers=teacher)
    first_stem = detail_before.json()["items"][0]["stem"]

    target = questions[0]
    edited = await client.put(
        f"/api/v1/questions/{target['id']}",
        json={
            "knowledge_point_id": str(KP_LINEAR),
            "code": target["code"],
            "question_type": "single_choice",
            "stem": "发布后改题不应影响已发布卷",
            "options": target["options"],
            "correct_answer": target["correct_answer"],
            "difficulty": 2,
        },
        headers=admin,
    )
    assert edited.status_code == 200, edited.text

    detail_after = await client.get(f"{PUB_URL}/{published['id']}", headers=teacher)
    assert detail_after.json()["items"][0]["stem"] == first_stem
    assert all(
        item["stem"] != "发布后改题不应影响已发布卷" for item in detail_after.json()["items"]
    )

    student_detail = await client.get(f"{STUDENT_PUB_URL}/{published['id']}", headers=student)
    assert student_detail.status_code == 200, student_detail.text
    assert student_detail.json()["items"][0]["stem"] == first_stem


@pytest.mark.asyncio
async def test_student_scope_errors_for_unknown_and_teacher(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    student = await _headers(client, "student_demo")
    await _published_questions(client, admin, count=2)
    preview = await _preview(client, teacher, count=2)
    published = await _publish(
        client, teacher, await _create_draft(client, teacher, _draft_items(preview))
    )

    missing = await client.get(
        f"{STUDENT_PUB_URL}/00000000-0000-0000-0000-000000000000", headers=student
    )
    assert missing.status_code == 403, missing.text
    assert missing.json()["error"]["code"] == "forbidden"

    teacher_role = await client.get(f"{STUDENT_PUB_URL}/{published['id']}", headers=teacher)
    assert teacher_role.status_code == 403, teacher_role.text


@pytest.mark.asyncio
async def test_student_status_uses_b_submission_service_when_present(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B 的 official_attempts 合并进来后，A 的学生列表/详情直接透传其结论。"""
    client, _factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    student = await _headers(client, "student_demo")
    await _published_questions(client, admin, count=2)
    preview = await _preview(client, teacher, count=2)
    published = await _publish(
        client, teacher, await _create_draft(client, teacher, _draft_items(preview))
    )
    attempt_id = UUID("90000000-0000-0000-0000-000000000001")

    class FakeAttempts:
        async def list_submission_status(
            self, _session: AsyncSession, *, user_id: UUID, publication_ids: list[UUID]
        ) -> dict[UUID, dict[str, Any]]:
            assert isinstance(user_id, UUID)
            return {
                publication_id: {
                    "submitted": True,
                    "can_submit": False,
                    "attempt_id": attempt_id,
                }
                for publication_id in publication_ids
            }

    monkeypatch.setattr(publication_service, "official_attempts_service", FakeAttempts())

    listed = await client.get(STUDENT_PUB_URL, headers=student)
    assert listed.status_code == 200, listed.text
    entry = listed.json()["items"][0]
    assert entry["submitted"] is True
    assert entry["can_submit"] is False
    assert entry["attempt_id"] == str(attempt_id)

    detail = await client.get(f"{STUDENT_PUB_URL}/{published['id']}", headers=student)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["submitted"] is True
    assert body["can_submit"] is False
    assert body["attempt_id"] == str(attempt_id)
    keys: set[str] = set()
    _keys_recursive(body, keys)
    assert not (SECRET_KEYS & keys)


@pytest.mark.asyncio
async def test_unaffiliated_teacher_cannot_preview_other_course_answers(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """A3-01：预览会带出题干与标准答案，必须先过课程授课权。"""
    client, factory = env
    admin = await _headers(client, "admin_demo")
    await _published_questions(client, admin, count=1)
    outsider = await _outsider_teacher(factory, username="teacher_no_course")

    resp = await client.post(
        f"{DRAFT_URL}/preview",
        json={"course_id": str(COURSE_ID), "quota_spec": _quota_spec(1)},
        headers=outsider,
    )
    assert resp.status_code == 403, resp.text
    assert _error_code(resp) == "forbidden"
    body = resp.text
    assert "correct_answer" not in body
    assert "第 0 题的题干" not in body

    # 对照：真正授课的教师仍然可以预览
    teacher = await _headers(client, "teacher_demo")
    allowed = await client.post(
        f"{DRAFT_URL}/preview",
        json={"course_id": str(COURSE_ID), "quota_spec": _quota_spec(1)},
        headers=teacher,
    )
    assert allowed.status_code == 200, allowed.text


@pytest.mark.asyncio
async def test_nonowner_teacher_cannot_publish_another_teachers_draft(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """A3-02：目标班授课资格不能替代草稿归属，非所有者发布必须 403 且无副作用。"""
    client, factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=2)
    preview = await _preview(client, teacher, count=2)
    draft = await _create_draft(client, teacher, _draft_items(preview))
    intruder = await _outsider_teacher(factory, username="teacher_same_class", in_demo_class=True)

    read = await client.get(f"{DRAFT_URL}/{draft['id']}", headers=intruder)
    assert read.status_code == 403, read.text
    assert _error_code(read) == "forbidden"

    publish = await client.post(
        PUB_URL,
        json={
            "draft_id": draft["id"],
            "expected_revision": draft["revision"],
            "class_ids": [str(CLASS_ID)],
        },
        headers=intruder,
    )
    assert publish.status_code == 403, publish.text
    assert _error_code(publish) == "forbidden"

    async with factory() as session:
        stored = await session.get(_TestDraft, UUID(draft["id"]))
        assert stored is not None
        assert stored.status == _TestDraftStatus.DRAFT.value
        assert await session.scalar(select(Publication.id)) is None


@pytest.mark.asyncio
async def test_publication_version_provenance_uses_existing_question_version(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """A3-04：已版本化题目发布后必须记录 source_version_id，不能一律当历史题。"""
    client, factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=1)
    preview = await _preview(client, teacher, count=1)
    draft = await _create_draft(client, teacher, _draft_items(preview))
    published = await _publish(client, teacher, draft)

    async with factory() as session:
        item = await session.scalar(
            select(PublicationItem).where(PublicationItem.publication_id == UUID(published["id"]))
        )
        assert item is not None
        assert item.source_version_id is not None
        version = await session.get(QuestionVersion, item.source_version_id)
        assert version is not None
        assert version.question_id == item.source_question_id
        assert version.content_hash == item.source_content_hash
        assert version.version_no == 1


@pytest.mark.asyncio
async def test_student_money_fields_are_fixed_decimal_strings(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """A3-05：金额在 HTTP JSON 与 OpenAPI 都是固定两位字符串。"""
    client, _factory = env
    student = await _headers(client, "student_demo")
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    await _published_questions(client, admin, count=1)
    preview = await _preview(client, teacher, count=1)
    draft = await _create_draft(client, teacher, _draft_items(preview))
    assert draft["total_score"] == "5.00"
    published = await _publish(client, teacher, draft)
    assert published["total_score"] == "5.00"

    listed = await client.get(STUDENT_PUB_URL, headers=student)
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"][0]["total_score"] == "5.00"

    detail = await client.get(f"{STUDENT_PUB_URL}/{published['id']}", headers=student)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["total_score"] == "5.00"
    assert body["items"][0]["score"] == "5.00"

    item_props = _schema_props("StudentPublicationItemOut")
    assert item_props["score"]["type"] == "string"
    detail_props = _schema_props("StudentPublicationOut")
    assert detail_props["total_score"]["type"] == "string"


@pytest.mark.asyncio
async def test_class_list_scopes_by_role_for_publication_target(
    env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession]],
) -> None:
    """A3-06：发布页需要的班级读取入口存在，且按角色隔离。"""
    client, factory = env
    admin = await _headers(client, "admin_demo")
    teacher = await _headers(client, "teacher_demo")
    student = await _headers(client, "student_demo")
    outsider = await _outsider_teacher(factory, username="teacher_class_list")

    for headers, expected in ((admin, 1), (teacher, 1), (student, 1)):
        resp = await client.get(
            "/api/v1/classes", params={"course_id": str(COURSE_ID)}, headers=headers
        )
        assert resp.status_code == 200, resp.text
        entries = resp.json()
        assert len(entries) == expected
        entry = entries[0]
        assert entry["id"] == str(CLASS_ID)
        assert entry["name"] == "演示 1 班"
        assert entry["course_id"] == str(COURSE_ID)
        assert entry["course_name"]
        assert entry["teacher_name"]
        assert entry["member_count"] == 2

    outside = await client.get(
        "/api/v1/classes", params={"course_id": str(COURSE_ID)}, headers=outsider
    )
    assert outside.status_code == 200, outside.text
    assert outside.json() == []
