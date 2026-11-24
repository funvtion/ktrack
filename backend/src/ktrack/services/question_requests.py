# pylint: disable=too-many-arguments,too-many-locals,too-many-branches,too-many-return-statements

"""题库变更申请（契约 3.1/3.9/3.8）。

教师侧的**唯一**正式题写入路径：提交申请（pending）→ 管理员批准（单事务写题 + 追加版本）
或驳回/教师撤回。旧 ``/questions`` 写入口只对管理员开放，教师直接写一律 403，
不做静默转申请（组长 2026-11-23 第 3 项业务确认）。

锁与事务边界：
- 提交申请：持课程锁后校验授课权与基准，再写申请行并提交（申请本身不是正式内容，可独立提交）。
- 批准申请：持课程锁 → 锁内重读申请与目标题 → 复查基准 → 写入 → 同一事务提交申请状态。
  整批 CSV 导入任一行失败即整体回滚，申请保持 ``pending``，不产生"半批已写入"。
"""

# pylint: disable=not-callable  # func.count 是 SQLAlchemy 动态表达式
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any, NoReturn
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..api.schemas import QuestionIn
from ..db.models import (
    Attempt,
    KnowledgePoint,
    PublicationItem,
    Question,
    QuestionChangeRequest,
    QuestionRequestStatus,
    QuestionRequestType,
    QuestionStatus,
    TestQuestion,
)
from . import permissions as permissions_service
from . import questions as questions_service
from .audit import write_audit
from .errors import ServiceError
from .question_content import CONTENT_FIELDS, changed_fields, content_reasons
from .question_versions import append_version, baseline, current_hash

TEACHER_WRITE_DETAIL = "teacher write requires question request"

MAX_IMPORT_ROWS = 200

_ALL_TYPES = {item.value for item in QuestionRequestType}

_ALL_STATUSES = {item.value for item in QuestionRequestStatus}

_CREATE_TYPES = {QuestionRequestType.CREATE.value}


def _fail(status_code: int, error_code: str, message: str, **details: Any) -> NoReturn:
    """抛出带稳定业务码的服务错误；``error_code`` 与 details 里的 ``code`` 键不冲突。"""
    raise ServiceError(status_code, error_code, message, **details)


def _content_dict(question: Question) -> dict[str, Any]:
    return {name: getattr(question, name) for name in CONTENT_FIELDS}


async def _lock_course(session: AsyncSession, *, course_id: UUID) -> None:
    if not await permissions_service.lock_course(session, course_id=course_id):
        _fail(404, "course_not_found", "course not found")


async def _ensure_write_access(
    session: AsyncSession, *, course_id: UUID, requester_id: UUID
) -> None:
    """提交申请：持课程锁后校验课程存在与授课权（与正式写入同一线性化点）。"""
    await _lock_course(session, course_id=course_id)
    if not await permissions_service.is_course_teacher(
        session, teacher_id=requester_id, course_id=course_id
    ):
        _fail(403, "forbidden", permissions_service.NOT_TEACHER_DETAIL)


async def _ensure_read_access(
    session: AsyncSession, *, course_id: UUID, requester_id: UUID
) -> None:
    """只读路径：课程不存在与非授课教师都按同一 403 处理，不泄露存在性，也不取写锁。"""
    if not await permissions_service.is_course_teacher(
        session, teacher_id=requester_id, course_id=course_id
    ):
        _fail(403, "forbidden", permissions_service.NOT_TEACHER_DETAIL)


async def _ensure_code_free(
    session: AsyncSession, *, course_id: UUID, code: str, exclude_id: UUID | None = None
) -> None:
    stmt = select(Question.id).where(Question.course_id == course_id, Question.code == code)
    if exclude_id is not None:
        stmt = stmt.where(Question.id != exclude_id)
    if await session.scalar(stmt) is not None:
        _fail(409, "code_conflict", "question code taken in course", question_code=code)


async def _ensure_kp_in_course(
    session: AsyncSession, *, course_id: UUID, knowledge_point_id: UUID
) -> None:
    kp = await session.get(KnowledgePoint, knowledge_point_id)
    if kp is None:
        _fail(422, "invalid_question_payload", "question payload invalid", reasons=["kp_not_found"])
    if kp.course_id != course_id:
        _fail(
            422,
            "invalid_question_payload",
            "question payload invalid",
            reasons=["kp_not_in_course"],
        )


def _payload_model(course_id: UUID, payload: dict[str, Any]) -> QuestionIn:
    """把申请 payload 转成 ``QuestionIn``；课程一律取申请所属课程，防越课程写题。"""
    data = dict(payload)
    raw_course = data.get("course_id")
    if raw_course is not None and str(raw_course).lower() != str(course_id).lower():
        _fail(
            422,
            "invalid_question_payload",
            "question payload invalid",
            reasons=["course_mismatch"],
        )
    data["course_id"] = str(course_id)
    try:
        return QuestionIn.model_validate(data)
    except ValidationError as exc:
        _fail(
            422,
            "invalid_question_payload",
            "question payload invalid",
            errors=exc.errors(include_url=False),
        )
    raise AssertionError("unreachable")  # pragma: no cover - _fail 必然抛错


def _assert_publishable(model: QuestionIn) -> None:
    reasons = content_reasons(
        question_type=model.question_type,
        stem=model.stem,
        options=model.options,
        correct_answer=model.correct_answer,
        difficulty=model.difficulty,
    )
    if reasons:
        _fail(422, "invalid_question_payload", "question payload invalid", reasons=reasons)


async def _prepare_content_payload(
    session: AsyncSession,
    *,
    course_id: UUID,
    payload: dict[str, Any],
    exclude_id: UUID | None = None,
) -> dict[str, Any]:
    """create/update/import 行共用：模型校验 → 发布级内容校验 → 知识点归属 → 编码可用。

    ``exclude_id`` 用于 update：校验编码时排除目标题自身，否则会自撞 409。
    """
    model = _payload_model(course_id, payload)
    _assert_publishable(model)
    await _ensure_kp_in_course(
        session, course_id=course_id, knowledge_point_id=model.knowledge_point_id
    )
    await _ensure_code_free(session, course_id=course_id, code=model.code, exclude_id=exclude_id)
    return model.model_dump(mode="json")


async def _get_request_row(
    session: AsyncSession, *, request_id: UUID, for_update: bool = False
) -> QuestionChangeRequest:
    """读取申请行；``for_update=True`` 时强制从数据库重读（不命中身份映射缓存）。

    A2-01 修正：并发批准与驳回曾出现"双方都读到 pending"——同一会话内 ``session.get``
    命中身份映射返回加锁前的旧对象，锁后的 pending 检查因此失效，落败请求仍返回 200
    并覆盖状态。锁内重读必须 ``populate_existing``（PG 下同时取行锁），
    让状态判断发生在数据库当前值之上。
    """
    row = await session.get(
        QuestionChangeRequest,
        request_id,
        populate_existing=for_update,
        with_for_update=for_update,
    )
    if row is None:
        _fail(404, "request_not_found", "question request not found")
    return row


async def _target_question(session: AsyncSession, *, row: QuestionChangeRequest) -> Question:
    """锁内重读目标题：必须存在、未软删、且属于申请所在课程。"""
    if row.target_question_id is None:
        _fail(422, "invalid_request_payload", "target question required")
    question = await session.get(
        Question, row.target_question_id, populate_existing=True, with_for_update=True
    )
    if question is None or question.is_deleted:
        _fail(404, "question_not_found", "question not found")
    if question.course_id != row.course_id:
        _fail(403, "forbidden", "target question not in course")
    return question


async def _assert_baseline(
    session: AsyncSession,
    *,
    question: Question,
    base_version_no: int | None,
    base_content_hash: str | None,
) -> None:
    """基准校验（契约 3.1）：版本号或内容摘要二选一；两者都给时先比摘要再比版本。"""
    if base_version_no is None and base_content_hash is None:
        _fail(
            422,
            "request_baseline_invalid",
            "baseline required",
            fields=["base_version_no", "base_content_hash"],
        )
    latest = await _baseline_values(session, question=question)
    if base_content_hash is not None and base_content_hash != latest[1]:
        _fail(
            409,
            "request_base_conflict",
            "question content changed since request",
            reason="content_hash_mismatch",
            base_content_hash=base_content_hash,
            current_content_hash=latest[1],
        )
    if base_version_no is not None and (latest[0] is None or latest[0] != base_version_no):
        _fail(
            409,
            "request_base_conflict",
            "question version changed since request",
            reason="version_mismatch",
            base_version_no=base_version_no,
            current_version_no=latest[0],
        )


async def _baseline_values(session: AsyncSession, *, question: Question) -> tuple[int | None, str]:
    """(最新版本号, 当前内容摘要)。"""
    return await baseline(session, question=question)


def _assert_status_transition(current: str, target: str) -> None:
    if target not in {QuestionStatus.PUBLISHED.value, QuestionStatus.RETIRED.value}:
        _fail(
            422,
            "invalid_request_payload",
            "status request only supports published/retired",
            status=target,
        )
    if target == QuestionStatus.PUBLISHED.value and current != QuestionStatus.DRAFT.value:
        _fail(409, "question_status_conflict", "cannot publish question in status", status=current)
    if target == QuestionStatus.RETIRED.value and current == QuestionStatus.RETIRED.value:
        _fail(409, "question_status_conflict", "question already retired", status=current)


async def _assert_deletable(session: AsyncSession, *, question_id: UUID) -> None:
    """软删前置检查：被试卷/作答/已发布快照引用时拒绝（契约第 6 节引用保护）。"""
    if await session.scalar(
        select(TestQuestion.id).where(TestQuestion.question_id == question_id).limit(1)
    ):
        _fail(409, "question_referenced", "question referenced by a test")
    if await session.scalar(select(Attempt.id).where(Attempt.question_id == question_id).limit(1)):
        _fail(409, "question_referenced", "question referenced by an attempt")
    if await session.scalar(
        select(PublicationItem.id).where(PublicationItem.source_question_id == question_id).limit(1)
    ):
        _fail(409, "question_referenced", "question referenced by a publication")


def _batch_hash(rows: list[dict[str, Any]]) -> str:
    """导入批摘要（契约 3.9）：规范化行数组的 sha256，用于申请详情与审计。"""
    canonical = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _request_out(row: QuestionChangeRequest) -> dict[str, Any]:
    return {
        "id": row.id,
        "course_id": row.course_id,
        "requester_id": row.requester_id,
        "request_type": row.request_type,
        "status": row.status,
        "target_question_id": row.target_question_id,
        "base_version_no": row.base_version_no,
        "base_content_hash": row.base_content_hash,
        "payload": row.payload or {},
        "result_question_id": row.result_question_id,
        "reviewer_id": row.reviewer_id,
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "reject_reason": row.reject_reason,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "row_count": _payload_meta(row.payload, "row_count"),
        "content_hash": _payload_meta(row.payload, "content_hash"),
    }


def _payload_meta(payload: dict[str, Any] | None, key: str) -> Any:
    if not isinstance(payload, dict):
        return None
    return payload.get(key)


def _audit(
    session: AsyncSession,
    *,
    actor_id: UUID,
    action: str,
    object_id: str,
    details: dict[str, Any],
) -> None:
    """申请 / 审核审计：统一 object_type 表示题目变更申请。"""
    write_audit(
        session,
        actor_id=actor_id,
        action=action,
        object_type="question_change_request",
        object_id=object_id,
        details=details,
    )


# ---------------------------------------------------------------- 提交申请


async def create_request(
    session: AsyncSession,
    *,
    course_id: UUID,
    requester_id: UUID,
    request_type: str,
    payload: dict[str, Any],
    target_question_id: UUID | None = None,
    base_version_no: int | None = None,
    base_content_hash: str | None = None,
) -> dict[str, Any]:
    """教师提交变更申请；返回申请详情（``pending``）。"""
    if request_type not in _ALL_TYPES:
        _fail(422, "invalid_request_type", "unknown request type", request_type=request_type)
    await _ensure_write_access(session, course_id=course_id, requester_id=requester_id)

    normalized = await _normalize_payload(
        session,
        course_id=course_id,
        request_type=request_type,
        payload=payload,
        target_question_id=target_question_id,
        base_version_no=base_version_no,
        base_content_hash=base_content_hash,
    )

    row = QuestionChangeRequest(
        course_id=course_id,
        requester_id=requester_id,
        request_type=request_type,
        status=QuestionRequestStatus.PENDING.value,
        target_question_id=normalized["target_question_id"],
        base_version_no=normalized["base_version_no"],
        base_content_hash=normalized["base_content_hash"],
        payload=normalized["payload"],
    )
    session.add(row)
    await session.flush()
    _audit(
        session,
        actor_id=requester_id,
        action="question_request_submit",
        object_id=str(row.id),
        details={"request_type": request_type, "course_id": str(course_id)},
    )
    await session.commit()
    # commit 后 created_at/updated_at 来自 server_default，必须显式异步刷新，
    # 否则会在 greenlet 之外触发惰性加载（aiosqlite 下报 MissingGreenlet）。
    await session.refresh(row)
    return _request_out(row)


async def _normalize_payload(
    session: AsyncSession,
    *,
    course_id: UUID,
    request_type: str,
    payload: dict[str, Any],
    target_question_id: UUID | None,
    base_version_no: int | None,
    base_content_hash: str | None,
) -> dict[str, Any]:
    """按申请类型校验并规范化 payload，同时校验基准与目标题归属。"""
    if request_type in _CREATE_TYPES:
        if target_question_id is not None or base_version_no is not None or base_content_hash:
            _fail(422, "invalid_request_payload", "create request takes no target or baseline")
        return {
            "payload": await _prepare_content_payload(
                session, course_id=course_id, payload=payload
            ),
            "target_question_id": None,
            "base_version_no": None,
            "base_content_hash": None,
        }

    if request_type == QuestionRequestType.IMPORT_BATCH.value:
        if target_question_id is not None or base_version_no is not None or base_content_hash:
            _fail(422, "invalid_request_payload", "import request takes no target or baseline")
        rows = payload.get("rows") if isinstance(payload, dict) else None
        if not isinstance(rows, list) or not rows:
            _fail(422, "invalid_request_payload", "import request requires rows", received=0)
        if len(rows) > MAX_IMPORT_ROWS:
            _fail(
                422,
                "invalid_request_payload",
                "too many import rows",
                received=len(rows),
                max_rows=MAX_IMPORT_ROWS,
            )
        prepared: list[dict[str, Any]] = []
        seen_codes: set[str] = set()
        for index, raw in enumerate(rows, start=1):
            if not isinstance(raw, dict):
                _fail(
                    422,
                    "invalid_question_payload",
                    "question payload invalid",
                    row=index,
                    reasons=["row_not_object"],
                )
            row_payload = await _prepare_content_payload(session, course_id=course_id, payload=raw)
            code = str(row_payload["code"])
            if code in seen_codes:
                _fail(
                    422,
                    "invalid_question_payload",
                    "question payload invalid",
                    row=index,
                    reasons=["code_duplicate_in_batch"],
                )
            seen_codes.add(code)
            prepared.append(row_payload)
        return {
            "payload": {
                "rows": prepared,
                "row_count": len(prepared),
                "content_hash": _batch_hash(prepared),
            },
            "target_question_id": None,
            "base_version_no": None,
            "base_content_hash": None,
        }

    # update / delete / set_status：必须有目标题与基准
    if target_question_id is None:
        _fail(422, "invalid_request_payload", "target question required")
    question = await session.get(Question, target_question_id)
    if question is None or question.is_deleted or question.course_id != course_id:
        _fail(403, "forbidden", "target question not accessible")
    await _assert_baseline(
        session,
        question=question,
        base_version_no=base_version_no,
        base_content_hash=base_content_hash,
    )

    if request_type == QuestionRequestType.UPDATE.value:
        model = _payload_model(course_id, payload)
        if model.code != question.code:
            _fail(
                422,
                "question_code_immutable",
                "question code cannot be changed",
                question_code=question.code,
            )
        normalized_payload = await _prepare_content_payload(
            session, course_id=course_id, payload=payload, exclude_id=question.id
        )
    elif request_type == QuestionRequestType.SET_STATUS.value:
        status_value = str(payload.get("status") or "")
        _assert_status_transition(question.status, status_value)
        normalized_payload = {"status": status_value}
    else:  # delete
        await _assert_deletable(session, question_id=question.id)
        normalized_payload = {}

    return {
        "payload": normalized_payload,
        "target_question_id": question.id,
        "base_version_no": base_version_no,
        "base_content_hash": base_content_hash,
    }


async def create_import_batch_request(
    session: AsyncSession,
    *,
    course_id: UUID,
    requester_id: UUID,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """教师提交的行数组转成一条 ``import_batch`` 申请（契约 3.9）。"""
    return await create_request(
        session,
        course_id=course_id,
        requester_id=requester_id,
        request_type=QuestionRequestType.IMPORT_BATCH.value,
        payload={"rows": rows},
    )


async def create_import_batch_request_from_csv(
    session: AsyncSession,
    *,
    content: bytes,
    course_id: UUID,
    requester_id: UUID,
) -> dict[str, Any]:
    """教师 CSV 导入（契约 3.9）：先逐行校验，有错照旧返回错误报告且不生成申请。

    校验口径与 M3 直接导入共用 :func:`parse_questions_csv`，因此坏行行号与文案不变；
    全部合法时才生成一条 ``import_batch`` 申请，正式写入仍需管理员批准。
    """
    payloads, errors, total = await questions_service.parse_questions_csv(
        session, content=content, course_id=course_id
    )
    if total == 0:
        # 只有表头的空 CSV 不是错误，也不生成空申请（与管理员直导口径一致）
        return {"total": 0, "created": 0, "errors": []}
    if errors:
        return {"total": total, "created": 0, "errors": errors}
    data = await create_request(
        session,
        course_id=course_id,
        requester_id=requester_id,
        request_type=QuestionRequestType.IMPORT_BATCH.value,
        payload={"rows": [payload for _index, payload in payloads]},
    )
    return {
        "total": total,
        "created": 0,
        "errors": [],
        "request_id": data["id"],
        "status": data["status"],
    }


# ---------------------------------------------------------------- 查询


async def list_requests(
    session: AsyncSession,
    *,
    course_id: UUID,
    requester_id: UUID,
    is_admin: bool,
    status_filter: str | None,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    if status_filter is not None and status_filter not in _ALL_STATUSES:
        _fail(422, "invalid_request_status", "unknown request status", status=status_filter)
    if not is_admin:
        await _ensure_read_access(session, course_id=course_id, requester_id=requester_id)

    conditions = [QuestionChangeRequest.course_id == course_id]
    if status_filter is not None:
        conditions.append(QuestionChangeRequest.status == status_filter)
    total = await session.scalar(
        select(func.count()).select_from(QuestionChangeRequest).where(*conditions)
    )
    rows = (
        await session.scalars(
            select(QuestionChangeRequest)
            .where(*conditions)
            .order_by(QuestionChangeRequest.created_at.desc(), QuestionChangeRequest.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return {
        "items": [_request_out(row) for row in rows],
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
    }


async def get_request(
    session: AsyncSession,
    *,
    request_id: UUID,
    requester_id: UUID,
    is_admin: bool,
) -> dict[str, Any]:
    row = await _get_request_row(session, request_id=request_id)
    if not is_admin:
        if row.requester_id != requester_id:
            # 不区分"无此申请"与"非本人申请"，避免越权探测（D 的越权读取用例）
            _fail(403, "forbidden", "question request not accessible")
        await _ensure_read_access(session, course_id=row.course_id, requester_id=requester_id)
    return _request_out(row)


async def withdraw_request(
    session: AsyncSession, *, request_id: UUID, requester_id: UUID
) -> dict[str, Any]:
    row = await _get_request_row(session, request_id=request_id)
    if row.requester_id != requester_id:
        _fail(403, "forbidden", "question request not accessible")
    await _lock_course(session, course_id=row.course_id)
    fresh = await _get_request_row(session, request_id=request_id, for_update=True)
    if fresh.status != QuestionRequestStatus.PENDING.value:
        _fail(
            409,
            "request_already_reviewed",
            "request is no longer pending",
            status=fresh.status,
        )
    fresh.status = QuestionRequestStatus.WITHDRAWN.value
    _audit(
        session,
        actor_id=requester_id,
        action="question_request_withdraw",
        object_id=str(fresh.id),
        details={"request_type": fresh.request_type},
    )
    await session.commit()
    # commit 后 created_at/updated_at 来自 server_default，必须显式异步刷新，
    # 否则会在 greenlet 之外触发惰性加载（aiosqlite 下报 MissingGreenlet）。
    await session.refresh(fresh)
    return _request_out(fresh)


# ---------------------------------------------------------------- 审核


async def reject_request(
    session: AsyncSession, *, request_id: UUID, reviewer_id: UUID, reason: str
) -> dict[str, Any]:
    if not reason.strip():
        _fail(422, "invalid_reject_reason", "reject reason required")
    row = await _get_request_row(session, request_id=request_id)
    await _lock_course(session, course_id=row.course_id)
    fresh = await _get_request_row(session, request_id=request_id, for_update=True)
    if fresh.status != QuestionRequestStatus.PENDING.value:
        _fail(409, "request_already_reviewed", "request is no longer pending", status=fresh.status)
    fresh.status = QuestionRequestStatus.REJECTED.value
    fresh.reviewer_id = reviewer_id
    fresh.reviewed_at = datetime.now(UTC)
    fresh.reject_reason = reason.strip()
    _audit(
        session,
        actor_id=reviewer_id,
        action="question_request_reject",
        object_id=str(fresh.id),
        details={"reason": fresh.reject_reason},
    )
    await session.commit()
    await session.refresh(fresh)
    return _request_out(fresh)


async def approve_request(
    session: AsyncSession, *, request_id: UUID, reviewer_id: UUID
) -> dict[str, Any]:
    """管理员批准：锁内复查基准 → 写入正式题 + 追加版本 → 同事务标记 approved。"""
    row = await _get_request_row(session, request_id=request_id)
    await _lock_course(session, course_id=row.course_id)
    fresh = await _get_request_row(session, request_id=request_id, for_update=True)
    if fresh.status != QuestionRequestStatus.PENDING.value:
        _fail(409, "request_already_reviewed", "request is no longer pending", status=fresh.status)
    try:
        result = await _apply_request(session, row=fresh, reviewer_id=reviewer_id)
    except HTTPException as exc:
        await session.rollback()
        raise ServiceError(
            exc.status_code,
            _service_code_for_http(exc),
            str(exc.detail),
        ) from exc
    except IntegrityError as exc:
        await session.rollback()
        raise ServiceError(
            409,
            "apply_conflict",
            "concurrent write conflict while applying request",
            reason=str(exc.orig),
        ) from exc
    except ServiceError:
        await session.rollback()
        raise

    fresh.status = QuestionRequestStatus.APPROVED.value
    fresh.reviewer_id = reviewer_id
    fresh.reviewed_at = datetime.now(UTC)
    fresh.result_question_id = result["result_question_id"]
    _audit(
        session,
        actor_id=reviewer_id,
        action="question_request_approve",
        object_id=str(fresh.id),
        details={
            "request_type": fresh.request_type,
            "result_question_id": str(result["result_question_id"]),
            "result_version_no": result["result_version_no"],
            "created_question_ids": [str(item) for item in result["created_question_ids"]],
        },
    )
    await session.commit()
    await session.refresh(fresh)
    out = _request_out(fresh)
    out["result_version_no"] = result["result_version_no"]
    out["result_content_hash"] = result["result_content_hash"]
    out["result_status"] = result["result_status"]
    out["created_question_ids"] = result["created_question_ids"]
    out["created_count"] = result["created_count"]
    return out


def _service_code_for_http(exc: HTTPException) -> str:
    detail = str(exc.detail)
    if exc.status_code == 403:
        return "forbidden"
    if exc.status_code == 404:
        return "question_not_found"
    if exc.status_code == 409:
        return "code_conflict" if "code taken" in detail else "conflict"
    return "invalid_question_payload"


async def _apply_request(
    session: AsyncSession, *, row: QuestionChangeRequest, reviewer_id: UUID
) -> dict[str, Any]:
    payload = row.payload or {}
    request_type = row.request_type

    if request_type == QuestionRequestType.CREATE.value:
        model = _payload_model(row.course_id, payload)
        question, version_no = await questions_service.create_question_with_version(
            session,
            course_id=row.course_id,
            knowledge_point_id=model.knowledge_point_id,
            code=model.code,
            question_type=model.question_type,
            stem=model.stem,
            options=model.options,
            correct_answer=model.correct_answer,
            difficulty=model.difficulty,
            created_by=reviewer_id,
            source_request_id=row.id,
        )
        return {
            "result_question_id": question.id,
            "result_version_no": version_no,
            "result_content_hash": current_hash(question),
            "result_status": question.status,
            "created_question_ids": [question.id],
            "created_count": 1,
        }

    if request_type == QuestionRequestType.UPDATE.value:
        question = await _target_question(session, row=row)
        await _assert_baseline(
            session,
            question=question,
            base_version_no=row.base_version_no,
            base_content_hash=row.base_content_hash,
        )
        model = _payload_model(row.course_id, payload)
        if model.code != question.code:
            _fail(422, "question_code_immutable", "question code cannot be changed")
        before = _content_dict(question)
        question.knowledge_point_id = model.knowledge_point_id
        question.question_type = model.question_type
        question.stem = model.stem
        question.options = model.options
        question.correct_answer = model.correct_answer
        question.difficulty = model.difficulty
        after = _content_dict(question)
        version = await append_version(
            session,
            question=question,
            changed_fields=changed_fields(before, after),
            created_by=reviewer_id,
            source_request_id=row.id,
        )
        return {
            "result_question_id": question.id,
            "result_version_no": version.version_no,
            "result_content_hash": current_hash(question),
            "result_status": question.status,
            "created_question_ids": [],
            "created_count": 0,
        }

    if request_type == QuestionRequestType.SET_STATUS.value:
        question = await _target_question(session, row=row)
        await _assert_baseline(
            session,
            question=question,
            base_version_no=row.base_version_no,
            base_content_hash=row.base_content_hash,
        )
        status_value = str(payload.get("status") or "")
        _assert_status_transition(question.status, status_value)
        question.status = status_value
        return {
            "result_question_id": question.id,
            "result_version_no": None,
            "result_content_hash": current_hash(question),
            "result_status": question.status,
            "created_question_ids": [],
            "created_count": 0,
        }

    if request_type == QuestionRequestType.DELETE.value:
        question = await _target_question(session, row=row)
        await _assert_baseline(
            session,
            question=question,
            base_version_no=row.base_version_no,
            base_content_hash=row.base_content_hash,
        )
        await _assert_deletable(session, question_id=question.id)
        question.is_deleted = True
        question.status = QuestionStatus.RETIRED.value
        return {
            "result_question_id": question.id,
            "result_version_no": None,
            "result_content_hash": current_hash(question),
            "result_status": question.status,
            "created_question_ids": [],
            "created_count": 0,
        }

    # import_batch：整批一个事务，任一行失败由调用方回滚
    rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        _fail(422, "invalid_request_payload", "import request requires rows")
    created: list[UUID] = []
    for raw in rows:
        model = _payload_model(row.course_id, raw)
        await _ensure_code_free(session, course_id=row.course_id, code=model.code)
        # A2-02：锁内先按编码预检，命中即给结构化 details（question_code），
        # 不依赖下层 ``question code taken in course`` 的 HTTPException 兜底转换（那里拿不到编码）。
        question, _version_no = await questions_service.create_question_with_version(
            session,
            course_id=row.course_id,
            knowledge_point_id=model.knowledge_point_id,
            code=model.code,
            question_type=model.question_type,
            stem=model.stem,
            options=model.options,
            correct_answer=model.correct_answer,
            difficulty=model.difficulty,
            created_by=reviewer_id,
            source_request_id=row.id,
        )
        created.append(question.id)
    return {
        "result_question_id": created[0],
        "result_version_no": None,
        "result_content_hash": None,
        "result_status": None,
        "created_question_ids": created,
        "created_count": len(created),
    }
