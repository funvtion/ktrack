"""组卷草稿与差异服务（M4 契约 3.3 / 3.4，A 侧）。

关键口径（组长 2026-11-23 冻结，D 复核后不得放宽）：

- 草稿项持久化**完整基准内容**，供 diff 与详情渲染；``base_content_hash`` 是教师确认过的版本。
- 保存与发布共用同一内容合规校验（``services.question_content.content_reasons``），
  脏数据在草稿阶段即被拦下，不留到发布。
- **不提供 keep**：处理差异只有 ``refresh`` / 替换（PUT 全量）/ 移除（DELETE item）三种。
- 任何未处理的差异都会在发布时阻断（``draft_outdated``），不存在"忽略差异直接发布"。
- 锁：所有写入口在 ``lock_course`` 之后操作草稿；``revision`` 是乐观并发令牌。
"""

# pylint: disable=too-many-arguments,too-many-locals,too-many-branches
# pylint: disable=not-callable  # SQLAlchemy func.random()/count() 被 pylint 误判
from __future__ import annotations

from decimal import Decimal
from typing import Any, NoReturn
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    Question,
    QuestionStatus,
    TestDraft,
    TestDraftItem,
    TestDraftStatus,
)
from . import permissions as permissions_service
from .audit import write_audit
from .errors import ServiceError
from .question_content import CONTENT_FIELDS, content_snapshot, reasons_for_question
from .question_versions import current_hash, latest_version_no

__all__ = [
    "preview",
    "create_draft",
    "list_drafts",
    "get_draft",
    "update_draft",
    "delete_draft_item",
    "delete_draft",
    "diff_draft",
    "sync_draft",
    "load_draft_items",
    "ensure_publishable_items",
    "require_owner_or_admin",
]

_CONTENT_FIELDS = CONTENT_FIELDS


def _fail(status_code: int, error_code: str, message: str, **details: Any) -> NoReturn:
    raise ServiceError(status_code, error_code, message, **details)


def _money(value: Decimal | int) -> str:
    """契约：JSON 金额固定两位字符串（如 ``"5.00"``）。"""
    return f"{Decimal(str(value)):.2f}"


async def _lock_course(session: AsyncSession, *, course_id: UUID) -> None:
    if not await permissions_service.lock_course(session, course_id=course_id):
        _fail(404, "course_not_found", "course not found")


def require_owner_or_admin(*, draft: TestDraft, actor_id: UUID, roles: list[str]) -> None:
    """草稿的读改权：所有者或管理员；其他授课教师不可越权改别人的草稿。"""
    if "admin" in roles or draft.owner_id == actor_id:
        return
    _fail(403, "forbidden", "draft not accessible")


async def _load_question(session: AsyncSession, *, course_id: UUID, question_id: UUID) -> Question:
    question = await session.get(Question, question_id)
    if question is None or question.is_deleted or question.course_id != course_id:
        _fail(404, "question_not_found", "question not found")
    return question


def _assert_content_ok(question: Question) -> None:
    reasons = reasons_for_question(question)
    if reasons:
        _fail(
            422,
            "invalid_snapshot_item",
            "question content is not publishable",
            items=[{"source_question_id": str(question.id), "reasons": reasons}],
        )


# ---------------------------------------------------------------- 预览


async def preview(
    session: AsyncSession,
    *,
    course_id: UUID,
    quota_spec: dict[str, Any],
    actor_id: UUID | None = None,
    actor_roles: list[str] | None = None,
) -> dict[str, Any]:
    """按多知识点 + 难度配额抽样，不落库；不足时返回 ``shortfalls``。

    预览会返回题干与 ``correct_answer``，因此**必须先**校验 actor 对本课的授课权
    （A3-01）：管理员放行，教师只允许自己授课的课程，其余按 403 ``forbidden``，
    不暴露课程是否存在。前端不显示该课程不能替代这里的后端判定。
    """
    if "admin" not in (actor_roles or []) and (
        actor_id is None
        or not await permissions_service.is_course_teacher(
            session, teacher_id=actor_id, course_id=course_id
        )
    ):
        _fail(403, "forbidden", "not a course teacher")
    groups = quota_spec.get("groups") if isinstance(quota_spec, dict) else None
    if not isinstance(groups, list) or not groups:
        _fail(422, "invalid_format", "quota_spec requires groups")
    items: list[dict[str, Any]] = []
    shortfalls: list[dict[str, Any]] = []
    reasons: list[str] = []
    for group_index, group in enumerate(groups or []):
        if not isinstance(group, dict):
            _fail(422, "invalid_format", "group must be an object", group_index=group_index)
        kp_id = group.get("knowledge_point_id")
        quotas = group.get("quotas")
        if kp_id is None or not isinstance(quotas, list) or not quotas:
            _fail(422, "invalid_format", "group requires knowledge_point_id and quotas")
        for quota in quotas:
            difficulty = quota.get("difficulty")
            count = quota.get("count")
            if not isinstance(difficulty, int) or not isinstance(count, int) or count < 0:
                _fail(422, "invalid_format", "quota requires difficulty and count")
            pool = list(
                await session.scalars(
                    select(Question)
                    .where(
                        Question.course_id == course_id,
                        Question.knowledge_point_id == UUID(str(kp_id)),
                        Question.difficulty == difficulty,
                        Question.status == QuestionStatus.PUBLISHED.value,
                        Question.is_deleted.is_(False),
                    )
                    .order_by(func.random())
                    .limit(count)
                )
            )
            available = int(
                await session.scalar(
                    select(func.count())
                    .select_from(Question)
                    .where(
                        Question.course_id == course_id,
                        Question.knowledge_point_id == UUID(str(kp_id)),
                        Question.difficulty == difficulty,
                        Question.status == QuestionStatus.PUBLISHED.value,
                        Question.is_deleted.is_(False),
                    )
                )
                or 0
            )
            if available < count:
                shortfalls.append(
                    {
                        "group_index": group_index,
                        "knowledge_point_id": str(kp_id),
                        "difficulty": difficulty,
                        "required": count,
                        "available": available,
                    }
                )
                reasons.append(
                    f"第 {group_index + 1} 组难度 {difficulty} 可用题不足：需要 {count}，仅 {available} 道"
                )
            for question in pool:
                version_no = await latest_version_no(session, question_id=question.id)
                items.append(
                    {
                        "source_question_id": question.id,
                        "source_version_no": version_no,
                        "content_hash": current_hash(question),
                        **content_snapshot(question),
                    }
                )
    return {
        "items": items,
        "total_count": len(items),
        "conflict_reason": "；".join(reasons) if reasons else None,
        "shortfalls": shortfalls,
    }


# ---------------------------------------------------------------- 草稿写入


async def _prepare_items(
    session: AsyncSession, *, course_id: UUID, items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """校验每项：题目存在且属本课、``expected_content_hash`` 匹配、内容可发布。

    返回可直接写入 ``test_draft_items`` 的字段列表（顺序即题序）。
    """
    if not isinstance(items, list) or not items:
        _fail(422, "invalid_format", "items required", errors=["items empty"])
    prepared: list[dict[str, Any]] = []
    stale: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    seen_ids: set[UUID] = set()
    for position, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            _fail(422, "invalid_format", "item must be an object", position=position)
        question_id = raw.get("source_question_id")
        expected = raw.get("expected_content_hash")
        score = raw.get("score", "0")
        if question_id is None or expected is None:
            _fail(
                422, "invalid_format", "item requires source_question_id and expected_content_hash"
            )
        question = await _load_question(
            session, course_id=course_id, question_id=UUID(str(question_id))
        )
        if question.id in seen_ids:
            _fail(422, "invalid_format", "duplicate source_question_id", position=position)
        seen_ids.add(question.id)
        if current_hash(question) != str(expected):
            stale.append({"source_question_id": str(question.id), "position": position})
            continue
        reasons = reasons_for_question(question)
        if reasons:
            invalid.append(
                {
                    "position": position,
                    "source_question_id": str(question.id),
                    "reasons": reasons,
                }
            )
            continue
        prepared.append(
            {
                "position": position,
                "source_question_id": question.id,
                "base_version_no": await latest_version_no(session, question_id=question.id),
                "base_content_hash": current_hash(question),
                "score": score,
                **content_snapshot(question),
            }
        )
    if stale:
        _fail(409, "preview_stale", "previewed question changed", changed_items=stale)
    if invalid:
        _fail(422, "invalid_snapshot_item", "question content is not publishable", items=invalid)
    return prepared


def _draft_summary(draft: TestDraft, items: list[TestDraftItem]) -> dict[str, Any]:
    total = sum((item.score for item in items), start=Decimal("0"))
    return {
        "id": draft.id,
        "course_id": draft.course_id,
        "title": draft.title,
        "status": draft.status,
        "revision": draft.revision,
        "question_count": len(items),
        "total_score": _money(total),
    }


def _item_out(item: TestDraftItem) -> dict[str, Any]:
    return {
        "item_id": item.id,
        "position": item.position,
        "source_question_id": item.source_question_id,
        "base_version_no": item.base_version_no,
        "base_content_hash": item.base_content_hash,
        "question_type": item.question_type,
        "stem": item.stem,
        "options": item.options,
        "correct_answer": item.correct_answer,
        "difficulty": item.difficulty,
        "knowledge_point_id": item.knowledge_point_id,
        "score": _money(item.score),
    }


async def load_draft_items(session: AsyncSession, *, draft_id: UUID) -> list[TestDraftItem]:
    return list(
        await session.scalars(
            select(TestDraftItem)
            .where(TestDraftItem.draft_id == draft_id)
            .order_by(TestDraftItem.position)
        )
    )


def _ensure_revision(draft: TestDraft, expected_revision: int) -> None:
    """乐观并发校验：草稿版本必须等于调用方看到的版本，否则 409。"""
    if draft.revision != expected_revision:
        _fail(
            409,
            "draft_revision_conflict",
            "draft revision conflict",
            expected_revision=expected_revision,
            current_revision=draft.revision,
        )


async def _replace_items(
    session: AsyncSession, *, draft: TestDraft, items: list[dict[str, Any]]
) -> None:
    await session.execute(delete(TestDraftItem).where(TestDraftItem.draft_id == draft.id))
    for payload in items:
        session.add(TestDraftItem(draft_id=draft.id, **payload))


async def create_draft(
    session: AsyncSession,
    *,
    course_id: UUID,
    owner_id: UUID,
    title: str,
    quota_spec: dict[str, Any] | None,
    items: list[dict[str, Any]],
    actor_roles: list[str],
) -> dict[str, Any]:
    if not title.strip():
        _fail(422, "invalid_format", "title required")
    if "admin" not in actor_roles:
        await permissions_service.ensure_course_teacher(
            session, teacher_id=owner_id, course_id=course_id
        )
    await _lock_course(session, course_id=course_id)
    prepared = await _prepare_items(session, course_id=course_id, items=items)
    draft = TestDraft(
        course_id=course_id,
        owner_id=owner_id,
        title=title.strip(),
        status=TestDraftStatus.DRAFT.value,
        quota_spec=quota_spec,
        revision=0,
    )
    session.add(draft)
    await session.flush()
    await _replace_items(session, draft=draft, items=prepared)
    write_audit(
        session,
        actor_id=owner_id,
        action="test_draft.create",
        object_type="test_draft",
        object_id=str(draft.id),
        details={"question_count": len(prepared)},
    )
    await session.commit()
    await session.refresh(draft)
    items_now = await load_draft_items(session, draft_id=draft.id)
    return {
        **_draft_summary(draft, items_now),
        "quota_spec": draft.quota_spec,
        "items": [_item_out(item) for item in items_now],
    }


async def list_drafts(
    session: AsyncSession,
    *,
    course_id: UUID,
    owner_id: UUID,
    actor_roles: list[str],
    status_filter: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    stmt = select(TestDraft).where(TestDraft.course_id == course_id)
    if "admin" not in actor_roles:
        stmt = stmt.where(TestDraft.owner_id == owner_id)
    if status_filter is not None:
        stmt = stmt.where(TestDraft.status == status_filter)
    count_value = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    total = int(count_value) if count_value is not None else 0
    rows = list(
        await session.scalars(
            stmt.order_by(TestDraft.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    items_out = []
    for draft in rows:
        items_now = await load_draft_items(session, draft_id=draft.id)
        items_out.append(_draft_summary(draft, items_now))
    return {"items": items_out, "total": total, "page": page, "page_size": page_size}


async def _get_draft_owned(
    session: AsyncSession, *, draft_id: UUID, actor_id: UUID, actor_roles: list[str]
) -> TestDraft:
    draft = await session.get(TestDraft, draft_id)
    if draft is None:
        _fail(404, "draft_not_found", "draft not found")
    require_owner_or_admin(draft=draft, actor_id=actor_id, roles=actor_roles)
    return draft


async def _lock_draft_for_write(
    session: AsyncSession, *, draft_id: UUID, actor_id: UUID, actor_roles: list[str]
) -> TestDraft:
    """草稿写入口公共前置：权属校验 → 课程锁 → 锁内强制重读 → 状态必须为 draft。"""
    draft = await session.get(TestDraft, draft_id)
    if draft is None:
        _fail(404, "draft_not_found", "draft not found")
    require_owner_or_admin(draft=draft, actor_id=actor_id, roles=actor_roles)
    await _lock_course(session, course_id=draft.course_id)
    fresh = await session.get(TestDraft, draft_id, populate_existing=True, with_for_update=True)
    if fresh is None:
        _fail(404, "draft_not_found", "draft not found")
    if fresh.status != TestDraftStatus.DRAFT.value:
        _fail(409, "draft_has_publication", "draft already published", status=fresh.status)
    return fresh


async def get_draft(
    session: AsyncSession, *, draft_id: UUID, actor_id: UUID, actor_roles: list[str]
) -> dict[str, Any]:
    draft = await _get_draft_owned(
        session, draft_id=draft_id, actor_id=actor_id, actor_roles=actor_roles
    )
    items_now = await load_draft_items(session, draft_id=draft.id)
    return {
        **_draft_summary(draft, items_now),
        "quota_spec": draft.quota_spec,
        "items": [_item_out(item) for item in items_now],
    }


async def update_draft(
    session: AsyncSession,
    *,
    draft_id: UUID,
    actor_id: UUID,
    actor_roles: list[str],
    expected_revision: int,
    title: str | None,
    quota_spec: dict[str, Any] | None,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    draft = await _lock_draft_for_write(
        session, draft_id=draft_id, actor_id=actor_id, actor_roles=actor_roles
    )
    _ensure_revision(draft, expected_revision)
    prepared = await _prepare_items(session, course_id=draft.course_id, items=items)
    if title is not None:
        if not title.strip():
            _fail(422, "invalid_format", "title required")
        draft.title = title.strip()
    if quota_spec is not None:
        draft.quota_spec = quota_spec
    await _replace_items(session, draft=draft, items=prepared)
    draft.revision += 1
    write_audit(
        session,
        actor_id=actor_id,
        action="test_draft.update",
        object_type="test_draft",
        object_id=str(draft.id),
    )
    await session.commit()
    await session.refresh(draft)
    items_now = await load_draft_items(session, draft_id=draft.id)
    return {
        **_draft_summary(draft, items_now),
        "quota_spec": draft.quota_spec,
        "items": [_item_out(item) for item in items_now],
    }


async def delete_draft_item(
    session: AsyncSession, *, draft_id: UUID, item_id: UUID, actor_id: UUID, actor_roles: list[str]
) -> dict[str, Any]:
    draft = await _lock_draft_for_write(
        session, draft_id=draft_id, actor_id=actor_id, actor_roles=actor_roles
    )
    item = await session.get(TestDraftItem, item_id)
    if item is None or item.draft_id != draft.id:
        _fail(404, "draft_item_not_found", "draft item not found")
    await session.delete(item)
    draft.revision += 1
    write_audit(
        session,
        actor_id=actor_id,
        action="test_draft_item.delete",
        object_type="test_draft_item",
        object_id=str(item_id),
    )
    await session.commit()
    await session.refresh(draft)
    items_now = await load_draft_items(session, draft_id=draft.id)
    return _draft_summary(draft, items_now)


async def delete_draft(
    session: AsyncSession, *, draft_id: UUID, actor_id: UUID, actor_roles: list[str]
) -> None:
    fresh = await _lock_draft_for_write(
        session, draft_id=draft_id, actor_id=actor_id, actor_roles=actor_roles
    )
    await session.delete(fresh)
    write_audit(
        session,
        actor_id=actor_id,
        action="test_draft.delete",
        object_type="test_draft",
        object_id=str(draft_id),
    )
    await session.commit()


# ---------------------------------------------------------------- 差异与同步


async def _diff_entries(session: AsyncSession, items: list[TestDraftItem]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for item in items:
        question = await session.get(Question, item.source_question_id)
        base = {
            "question_type": item.question_type,
            "stem": item.stem,
            "options": item.options,
            "correct_answer": item.correct_answer,
            "difficulty": item.difficulty,
            "knowledge_point_id": str(item.knowledge_point_id),
            "version_no": item.base_version_no,
        }
        if question is None or question.is_deleted:
            entries.append(
                {
                    "item_id": item.id,
                    "position": item.position,
                    "source_question_id": item.source_question_id,
                    "kind": "deleted",
                    "changed_fields": [],
                    "base": base,
                    "current": None,
                }
            )
            continue
        current_hash_value = current_hash(question)
        changed = [
            name
            for name in _CONTENT_FIELDS
            if name != "knowledge_point_id" and getattr(question, name) != getattr(item, name)
        ]
        if changed:
            kind = "changed"
        elif question.status == QuestionStatus.RETIRED.value:
            kind = "retired"
        elif item.base_version_no is None:
            kind = "missing_version"
        else:
            kind = "unchanged"
        entries.append(
            {
                "item_id": item.id,
                "position": item.position,
                "source_question_id": item.source_question_id,
                "kind": kind,
                "changed_fields": changed,
                "base": base,
                "current": {
                    **content_snapshot(question),
                    "knowledge_point_id": str(question.knowledge_point_id),
                    "version_no": await latest_version_no(session, question_id=question.id),
                    "content_hash": current_hash_value,
                },
            }
        )
    return entries


async def diff_draft(
    session: AsyncSession, *, draft_id: UUID, actor_id: UUID, actor_roles: list[str]
) -> dict[str, Any]:
    draft = await _get_draft_owned(
        session, draft_id=draft_id, actor_id=actor_id, actor_roles=actor_roles
    )
    items_now = await load_draft_items(session, draft_id=draft.id)
    entries = await _diff_entries(session, items_now)
    has_changes = any(entry["kind"] != "unchanged" for entry in entries)
    return {
        "draft_id": draft.id,
        "revision": draft.revision,
        "has_changes": has_changes,
        "items": entries,
    }


async def sync_draft(
    session: AsyncSession,
    *,
    draft_id: UUID,
    actor_id: UUID,
    actor_roles: list[str],
    expected_revision: int,
    resolution: str,
    item_ids: list[UUID] | None,
) -> dict[str, Any]:
    """同步差异：只有 ``refresh`` 一种处理方式（``keep`` 不提供）。"""
    if resolution != "refresh":
        _fail(422, "invalid_format", "resolution must be refresh")
    draft = await _lock_draft_for_write(
        session, draft_id=draft_id, actor_id=actor_id, actor_roles=actor_roles
    )
    _ensure_revision(draft, expected_revision)
    items_now = await load_draft_items(session, draft_id=draft.id)
    by_id = {item.id: item for item in items_now}
    targets = items_now
    if item_ids:
        unknown = [str(item_id) for item_id in item_ids if item_id not in by_id]
        if unknown:
            _fail(422, "invalid_format", "unknown draft item", errors=unknown)
        targets = [by_id[item_id] for item_id in item_ids]
    missing: list[dict[str, Any]] = []
    resolved: list[tuple[TestDraftItem, Question]] = []
    for item in targets:
        question = await session.get(Question, item.source_question_id)
        if question is None or question.is_deleted:
            missing.append({"item_id": str(item.id), "position": item.position})
            continue
        resolved.append((item, question))
    if missing:
        _fail(409, "draft_item_missing", "source question removed", items=missing)
    affected = 0
    for item, question in resolved:
        for field in _CONTENT_FIELDS:
            setattr(item, field, getattr(question, field))
        item.base_version_no = await latest_version_no(session, question_id=question.id)
        item.base_content_hash = current_hash(question)
        affected += 1
    draft.revision += 1
    write_audit(
        session,
        actor_id=actor_id,
        action="test_draft.sync",
        object_type="test_draft",
        object_id=str(draft.id),
        details={"resolution": resolution, "affected_count": affected},
    )
    await session.commit()
    await session.refresh(draft)
    return {
        "draft_id": draft.id,
        "revision": draft.revision,
        "resolution": resolution,
        "affected_count": affected,
    }


async def ensure_publishable_items(session: AsyncSession, *, items: list[TestDraftItem]) -> None:
    """发布前复查：逐项当前摘要必须等于草稿基准摘要，否则 ``draft_outdated``。

    同时再跑一次内容合规校验（与保存同口径），保证不会产出无法判分的已发布试卷。
    """
    outdated: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    for item in items:
        question = await session.get(Question, item.source_question_id)
        if question is None or question.is_deleted:
            outdated.append(
                {
                    "item_id": str(item.id),
                    "position": item.position,
                    "kind": "deleted",
                    "changed_fields": [],
                }
            )
            continue
        if current_hash(question) != item.base_content_hash:
            outdated.append(
                {
                    "item_id": str(item.id),
                    "position": item.position,
                    "kind": "changed",
                    "changed_fields": [
                        name
                        for name in _CONTENT_FIELDS
                        if name != "knowledge_point_id"
                        and getattr(question, name) != getattr(item, name)
                    ],
                }
            )
            continue
        reasons = reasons_for_question(item)
        if reasons:
            invalid.append(
                {
                    "position": item.position,
                    "source_question_id": str(item.source_question_id),
                    "reasons": reasons,
                }
            )
    if outdated:
        _fail(
            409,
            "draft_outdated",
            "draft has unhandled differences",
            items=outdated,
        )
    if invalid:
        _fail(422, "invalid_snapshot_item", "question content is not publishable", items=invalid)
