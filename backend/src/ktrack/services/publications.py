"""发布服务（M4 契约 3.5 / 3.6，A 侧）。

发布是**不可变**的：一次发布对应一个 ``publications`` 版本与多个目标班，
快照行写入后题库改题、停用都不影响已发布内容。

前置校验顺序（同一事务，锁内）：
``lock_course`` → 草稿存在且属本课且 ``status=draft`` → ``revision`` 匹配 →
差异复查（``draft_outdated``）→ 内容合规（``invalid_snapshot_item``）→
目标班属本课且发布教师为该班授课教师或管理员（``invalid_class_target``）→
``version_no = max+1`` → 写三张表 → 草稿转 ``published`` → 审计 → commit。
"""

# pylint: disable=duplicate-code,too-many-arguments,too-many-locals,too-many-branches
# pylint: disable=not-callable  # SQLAlchemy func.count() 被 pylint 误判为不可调用
from __future__ import annotations

import hashlib
from decimal import Decimal
from importlib import import_module
from typing import Any, NoReturn, Protocol, cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    ClassGroup,
    ClassMember,
    ClassTeacher,
    Publication,
    PublicationItem,
    PublicationTarget,
    TestDraft,
    TestDraftStatus,
    User,
)
from . import permissions as permissions_service
from . import publication_snapshot as snapshot_service
from . import question_versions as version_service
from . import test_drafts as drafts_service
from .audit import write_audit
from .errors import ServiceError
from .practice_sessions import can_end


class _SubmissionStatusService(Protocol):
    """发布服务调用的 B 提交状态接口。"""

    async def list_submission_status(
        self, session: AsyncSession, *, user_id: UUID, publication_ids: list[UUID]
    ) -> dict[UUID, dict[str, Any]]: ...


def _load_submission_status_service() -> _SubmissionStatusService | None:
    """加载 B 的提交状态服务，兼容尚未合入 B 的分支。"""
    try:
        return cast(_SubmissionStatusService, import_module(".official_attempts", __package__))
    except ModuleNotFoundError as exc:  # pragma: no cover - 独立检出的可选依赖
        if exc.name != f"{__package__}.official_attempts":
            raise
        return None


official_attempts_service = _load_submission_status_service()

__all__ = [
    "publish",
    "list_publications",
    "get_publication",
    "list_student_publications",
    "get_student_publication",
]


def _fail(status_code: int, error_code: str, message: str, **details: Any) -> NoReturn:
    raise ServiceError(status_code, error_code, message, **details)


def _money(value: Decimal) -> str:
    return f"{value:.2f}"


async def _submission_status(
    session: AsyncSession, *, user_id: UUID, publication_ids: list[UUID]
) -> dict[UUID, dict[str, Any]]:
    """提交状态汇总（归属 B）：归一化为 ``submitted`` / ``can_submit`` / ``attempt_id``。

    ``official_attempts.list_submission_status`` 返回的是每发布一项的字典；
    B 模块尚未进入本分支（代码未合并）时按"未提交、资格待 A 侧自查"兜底，
    保证 A 的列表与详情在单分支联调时也能工作。``can_submit`` 为 ``None``
    表示"B 未给结论"，由调用方用 ``is_eligible`` 兜底。
    """
    if official_attempts_service is None:
        return {
            publication_id: {"submitted": False, "can_submit": None, "attempt_id": None}
            for publication_id in publication_ids
        }
    raw = await official_attempts_service.list_submission_status(
        session, user_id=user_id, publication_ids=publication_ids
    )
    normalized: dict[UUID, dict[str, Any]] = {}
    for publication_id in publication_ids:
        entry = raw.get(publication_id) or {}
        normalized[publication_id] = {
            "submitted": bool(entry.get("submitted", False)),
            "can_submit": entry.get("can_submit"),
            "attempt_id": entry.get("attempt_id"),
        }
    return normalized


async def publish(
    session: AsyncSession,
    *,
    draft_id: UUID,
    expected_revision: int,
    class_ids: list[UUID],
    publisher_id: UUID,
    actor_roles: list[str],
) -> dict[str, Any]:
    if not class_ids:
        _fail(422, "invalid_class_target", "at least one class required", class_ids=[])
    draft = await session.get(TestDraft, draft_id)
    if draft is None:
        _fail(404, "draft_not_found", "draft not found")
    # 锁外定位课程，锁内重读草稿（契约第 7 节）
    if not await permissions_service.lock_course(session, course_id=draft.course_id):
        _fail(404, "course_not_found", "course not found")
    draft = await session.get(TestDraft, draft_id, populate_existing=True, with_for_update=True)
    if draft is None:
        _fail(404, "draft_not_found", "draft not found")
    # 锁内重读后立即校验归属（A3-02）：读改权与发布权必须同一口径，
    # 目标班授课资格不能替代草稿所有权。
    drafts_service.require_owner_or_admin(draft=draft, actor_id=publisher_id, roles=actor_roles)
    if draft.status != TestDraftStatus.DRAFT.value:
        _fail(409, "draft_has_publication", "draft already published", status=draft.status)
    if draft.revision != expected_revision:
        _fail(
            409,
            "draft_revision_conflict",
            "draft revision conflict",
            expected_revision=expected_revision,
            current_revision=draft.revision,
        )
    items = await drafts_service.load_draft_items(session, draft_id=draft.id)
    if not items:
        _fail(422, "invalid_format", "draft has no items")
    await drafts_service.ensure_publishable_items(session, items=items)

    targets = await _validate_targets(
        session,
        course_id=draft.course_id,
        class_ids=class_ids,
        publisher_id=publisher_id,
        actor_roles=actor_roles,
    )

    max_version = await session.scalar(
        select(func.max(Publication.version_no)).where(Publication.course_id == draft.course_id)
    )
    version_no = (int(max_version) if max_version is not None else 0) + 1
    total_score = sum((item.score for item in items), start=Decimal("0"))
    publication = Publication(
        course_id=draft.course_id,
        draft_id=draft.id,
        publisher_id=publisher_id,
        title=draft.title,
        version_no=version_no,
        question_count=len(items),
        total_score=total_score,
        grading_version="g1",
        content_hash=_publication_hash(items),
    )
    session.add(publication)
    await session.flush()
    for item in items:
        session.add(
            PublicationItem(
                publication_id=publication.id,
                position=item.position,
                source_question_id=item.source_question_id,
                source_version_id=await version_service.version_id_for_hash(
                    session,
                    question_id=item.source_question_id,
                    content_hash=item.base_content_hash,
                ),
                source_content_hash=item.base_content_hash,
                knowledge_point_id=item.knowledge_point_id,
                question_type=item.question_type,
                stem=item.stem,
                options=item.options,
                correct_answer=item.correct_answer,
                explanation=None,
                difficulty=item.difficulty,
                score=item.score,
            )
        )
    for target in targets:
        session.add(PublicationTarget(publication_id=publication.id, class_id=target["class_id"]))
    draft.status = TestDraftStatus.PUBLISHED.value
    write_audit(
        session,
        actor_id=publisher_id,
        action="publication.create",
        object_type="publication",
        object_id=str(publication.id),
        details={
            "draft_id": str(draft.id),
            "version_no": version_no,
            "question_count": len(items),
            "target_count": len(targets),
        },
    )
    await session.commit()
    await session.refresh(publication)
    return {
        "id": publication.id,
        "course_id": publication.course_id,
        "title": publication.title,
        "version_no": publication.version_no,
        "question_count": publication.question_count,
        "total_score": _money(publication.total_score),
        "grading_version": publication.grading_version,
        "content_hash": publication.content_hash,
        "published_at": publication.published_at,
        "targets": targets,
    }


def _publication_hash(items: list[Any]) -> str:
    """发布整卷摘要：按题序拼接各项来源摘要，供 B 的结果引用与追溯。"""
    joined = "|".join(f"{item.position}:{item.base_content_hash}" for item in items)
    return hashlib.sha256(joined.encode()).hexdigest()


async def _validate_targets(
    session: AsyncSession,
    *,
    course_id: UUID,
    class_ids: list[UUID],
    publisher_id: UUID,
    actor_roles: list[str],
) -> list[dict[str, Any]]:
    """目标班必须是本课班级，且发布教师是该班授课教师（管理员不限）。"""
    targets: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    for class_id in class_ids:
        group = await session.get(ClassGroup, class_id)
        if group is None or group.course_id != course_id:
            invalid.append({"class_id": str(class_id), "reason": "class_not_in_course"})
            continue
        if "admin" not in actor_roles:
            teacher = await session.scalar(
                select(ClassTeacher.teacher_id).where(
                    ClassTeacher.class_id == class_id,
                    ClassTeacher.teacher_id == publisher_id,
                )
            )
            if teacher is None:
                invalid.append({"class_id": str(class_id), "reason": "not_class_teacher"})
                continue
        targets.append({"class_id": class_id, "class_name": group.name})
    if invalid:
        _fail(
            422,
            "invalid_class_target",
            "invalid publication targets",
            class_ids=invalid,
        )
    return targets


async def _publisher_out(session: AsyncSession, *, publication: Publication) -> dict[str, Any]:
    user = await session.get(User, publication.publisher_id)
    display = None
    if user is not None:
        display = getattr(user, "display_name", None) or getattr(user, "username", None)
    return {"id": publication.publisher_id, "display_name": display}


def _publication_summary(publication: Publication, target_count: int) -> dict[str, Any]:
    return {
        "id": publication.id,
        "title": publication.title,
        "version_no": publication.version_no,
        "question_count": publication.question_count,
        "total_score": _money(publication.total_score),
        "published_at": publication.published_at,
        "ended_at": publication.ended_at,
        "target_count": target_count,
    }


async def list_publications(
    session: AsyncSession,
    *,
    course_id: UUID,
    actor_id: UUID,
    actor_roles: list[str],
    status_filter: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    """教师本人在本课已发布试卷列表；管理员可查全部课程。

    发布即生效、没有草稿态发布行，因此 ``status`` 只接受 ``published``（契约 3.5），
    其他取值明确报错而不是静默忽略筛选条件。
    """
    if status_filter is not None and status_filter != "published":
        _fail(
            422,
            "invalid_format",
            "status filter only supports published",
            status=status_filter,
        )
    if "admin" not in actor_roles:
        await permissions_service.ensure_course_teacher(
            session, teacher_id=actor_id, course_id=course_id
        )
    stmt = select(Publication).where(Publication.course_id == course_id)
    count_value = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    total = int(count_value) if count_value is not None else 0
    rows = list(
        await session.scalars(
            stmt.order_by(Publication.published_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    items_out: list[dict[str, Any]] = []
    for publication in rows:
        target_value = await session.scalar(
            select(func.count())
            .select_from(PublicationTarget)
            .where(PublicationTarget.publication_id == publication.id)
        )
        target_count = int(target_value) if target_value is not None else 0
        items_out.append(_publication_summary(publication, target_count))
    return {"items": items_out, "total": total, "page": page, "page_size": page_size}


async def get_publication(
    session: AsyncSession, *, publication_id: UUID, actor_id: UUID, actor_roles: list[str]
) -> dict[str, Any]:
    publication = await session.get(Publication, publication_id)
    if publication is None:
        _fail(404, "publication_not_found", "publication not found")
    accessible = "admin" in actor_roles
    if not accessible:
        accessible = publication.publisher_id == actor_id or bool(
            await permissions_service.is_course_teacher(
                session, teacher_id=actor_id, course_id=publication.course_id
            )
        )
    if not accessible:
        _fail(403, "forbidden", "publication not accessible")
    snapshot = await snapshot_service.load_for_result(
        session, publication_id=publication_id, user_id=actor_id
    )
    targets = []
    for class_id in await session.scalars(
        select(PublicationTarget.class_id).where(PublicationTarget.publication_id == publication_id)
    ):
        group = await session.get(ClassGroup, class_id)
        targets.append({"class_id": class_id, "class_name": None if group is None else group.name})
    return {
        "id": publication.id,
        "course_id": publication.course_id,
        "title": publication.title,
        "version_no": publication.version_no,
        "publisher": await _publisher_out(session, publication=publication),
        "published_at": publication.published_at,
        "ended_at": publication.ended_at,
        "can_end": publication.ended_at is None
        and await can_end(session, actor_id, actor_roles, publication_id),
        "question_count": publication.question_count,
        "total_score": _money(publication.total_score),
        "grading_version": publication.grading_version,
        "targets": targets,
        "items": [
            {
                "item_id": item.item_id,
                "position": item.position,
                "question_type": item.question_type,
                "stem": item.stem,
                "options": item.options,
                "correct_answer": item.correct_answer,
                "knowledge_point_id": item.knowledge_point_id,
                "difficulty": item.difficulty,
                "score": _money(item.score),
            }
            for item in snapshot.items
        ],
    }


async def list_student_publications(
    session: AsyncSession,
    *,
    user_id: UUID,
    page: int,
    page_size: int,
    course_id: UUID | None = None,
) -> dict[str, Any]:
    """学生可见的已发布试卷列表：本人当前所属目标班 ∪ 已提交过的发布。"""
    stmt = (
        select(Publication)
        .join(PublicationTarget, PublicationTarget.publication_id == Publication.id)
        .join(ClassMember, ClassMember.class_id == PublicationTarget.class_id)
        .where(ClassMember.user_id == user_id)
        .distinct()
    )
    if course_id is not None:
        stmt = stmt.where(Publication.course_id == course_id)
    count_value = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    total = int(count_value) if count_value is not None else 0
    rows = list(
        await session.scalars(
            stmt.order_by(Publication.published_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    )
    status = await _submission_status(
        session, user_id=user_id, publication_ids=[row.id for row in rows]
    )
    items_out = []
    for publication in rows:
        entry = status.get(publication.id, {})
        submitted = bool(entry.get("submitted", False))
        can_submit = entry.get("can_submit")
        if can_submit is None:
            eligible = await snapshot_service.is_eligible(
                session, publication_id=publication.id, user_id=user_id
            )
            can_submit = eligible and not submitted
        items_out.append(
            {
                "publication_id": publication.id,
                "title": publication.title,
                "course_id": publication.course_id,
                "version_no": publication.version_no,
                "published_at": publication.published_at,
                "ended_at": publication.ended_at,
                "question_count": publication.question_count,
                "total_score": _money(publication.total_score),
                "submitted": submitted,
                "can_submit": bool(can_submit) and publication.ended_at is None,
                "attempt_id": entry.get("attempt_id"),
            }
        )
    return {"items": items_out, "total": total, "page": page, "page_size": page_size}


async def get_student_publication(
    session: AsyncSession, *, publication_id: UUID, user_id: UUID
) -> dict[str, Any]:
    """提交前试卷内容：独立 DTO，HTTP JSON 不含 ``correct_answer`` / ``explanation``。"""
    snapshot = await snapshot_service.load_for_student(
        session, publication_id=publication_id, user_id=user_id
    )
    status = await _submission_status(session, user_id=user_id, publication_ids=[publication_id])
    entry = status.get(publication_id, {})
    submitted = bool(entry.get("submitted", False))
    can_submit = entry.get("can_submit")
    if can_submit is None:
        can_submit = not submitted
    end = await session.scalar(select(Publication.ended_at).where(Publication.id == publication_id))
    return {
        "publication_id": snapshot.publication_id,
        "title": snapshot.title,
        "course_id": snapshot.course_id,
        "version_no": snapshot.version_no,
        "question_count": len(snapshot.items),
        "total_score": _money(snapshot.total_score),
        "submitted": submitted,
        "can_submit": bool(can_submit) and end is None,
        "ended_at": end,
        "attempt_id": entry.get("attempt_id"),
        "items": [
            {
                "item_id": item.item_id,
                "position": item.position,
                "question_type": item.question_type,
                "stem": item.stem,
                "options": item.options,
                "score": _money(item.score),
            }
            for item in snapshot.items
        ],
    }
