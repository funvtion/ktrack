# pylint: disable=too-many-positional-arguments  # FastAPI 查询参数多属接口契约

"""M4 题库变更申请与题目版本路由（A，契约 3.1/3.2/3.9）。

全部使用 M2 错误 envelope（``{"error":{"code","message","details"}}``）：
教师侧唯一正式写入口是申请 + 管理员批准，旧 ``/questions`` 写入口见 ``api/questions.py``。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..db.models import Question
from ..services import permissions as permissions_service
from ..services import question_requests as request_service
from ..services import question_versions as version_service
from ..services import questions as questions_service
from ..services.errors import ServiceError
from .errors import M2Route
from .schemas import (
    QuestionRequestApproveOut,
    QuestionRequestBaselineOut,
    QuestionRequestCreateIn,
    QuestionRequestListOut,
    QuestionRequestOut,
    QuestionRequestRejectIn,
    QuestionVersionListOut,
    QuestionVersionOut,
)

router = APIRouter(route_class=M2Route)

_ADMIN = "admin"
_WRITE_ROLES = ("teacher", "admin")


def _is_admin(current: CurrentUser) -> bool:
    return _ADMIN in set(current.roles)


@router.post(
    "/question-requests",
    response_model=QuestionRequestOut,
    status_code=status.HTTP_201_CREATED,
    summary="提交题库变更申请（教师）",
)
async def create_question_request(
    payload: QuestionRequestCreateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> QuestionRequestOut:
    if _is_admin(current):
        # 管理员直接维护正式题库（契约 3.8），提交申请没有意义且会绕过审核语义
        raise ServiceError(403, "forbidden", "admin maintains questions directly")
    body: dict[str, Any] = dict(payload.payload)
    if payload.rows is not None:
        if payload.request_type != "import_batch":
            raise ServiceError(
                422, "invalid_request_payload", "rows only supported for import_batch"
            )
        body["rows"] = payload.rows
    data = await request_service.create_request(
        session,
        course_id=payload.course_id,
        requester_id=current.user_id,
        request_type=payload.request_type,
        payload=body,
        target_question_id=payload.target_question_id,
        base_version_no=payload.base_version_no,
        base_content_hash=payload.base_content_hash,
    )
    return QuestionRequestOut(**data)


@router.get("/question-requests", response_model=QuestionRequestListOut, summary="申请列表")
async def list_question_requests(
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
    course_id: UUID = Query(...),
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> QuestionRequestListOut:
    data = await request_service.list_requests(
        session,
        course_id=course_id,
        requester_id=current.user_id,
        is_admin=_is_admin(current),
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )
    return QuestionRequestListOut(**data)


@router.get(
    "/question-requests/{request_id}", response_model=QuestionRequestOut, summary="申请详情"
)
async def get_question_request(
    request_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> QuestionRequestOut:
    data = await request_service.get_request(
        session,
        request_id=request_id,
        requester_id=current.user_id,
        is_admin=_is_admin(current),
    )
    return QuestionRequestOut(**data)


@router.post(
    "/question-requests/{request_id}/approve",
    response_model=QuestionRequestApproveOut,
    summary="批准申请（管理员，锁内写题并追加版本）",
)
async def approve_question_request(
    request_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(_ADMIN)),
) -> QuestionRequestApproveOut:
    data = await request_service.approve_request(
        session, request_id=request_id, reviewer_id=current.user_id
    )
    return QuestionRequestApproveOut(
        request_id=data["id"],
        status=data["status"],
        result_question_id=data["result_question_id"],
        result_version_no=data["result_version_no"],
        question_content_hash=data["result_content_hash"],
        question_status=data["result_status"],
        created_question_ids=data["created_question_ids"],
        created_count=data["created_count"],
    )


@router.post(
    "/question-requests/{request_id}/reject",
    response_model=QuestionRequestOut,
    summary="驳回申请（管理员）",
)
async def reject_question_request(
    request_id: UUID,
    payload: QuestionRequestRejectIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(_ADMIN)),
) -> QuestionRequestOut:
    data = await request_service.reject_request(
        session, request_id=request_id, reviewer_id=current.user_id, reason=payload.reason
    )
    return QuestionRequestOut(**data)


@router.post(
    "/question-requests/{request_id}/withdraw",
    response_model=QuestionRequestOut,
    summary="撤回申请（提交人本人）",
)
async def withdraw_question_request(
    request_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> QuestionRequestOut:
    data = await request_service.withdraw_request(
        session, request_id=request_id, requester_id=current.user_id
    )
    return QuestionRequestOut(**data)


@router.get(
    "/questions/{question_id}/request-baseline",
    response_model=QuestionRequestBaselineOut,
    summary="读取申请表初始题面和对应内容摘要",
)
async def get_question_request_baseline(
    question_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> QuestionRequestBaselineOut:
    question = await _load_question_for_actor(session, question_id=question_id, current=current)
    return QuestionRequestBaselineOut(
        **questions_service._question_out(question),  # pylint: disable=protected-access
        content_hash=version_service.current_hash(question),
    )


@router.get(
    "/questions/{question_id}/versions",
    response_model=QuestionVersionListOut,
    summary="题目版本列表（教师/管理员；历史题返回空列表）",
)
async def list_question_versions(
    question_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> QuestionVersionListOut:
    question = await _load_question_for_actor(session, question_id=question_id, current=current)
    base_version_no, current_hash = await version_service.baseline(session, question=question)
    items = await version_service.list_versions(session, question_id=question.id)
    return QuestionVersionListOut(
        question_id=question.id,
        base_version_no=base_version_no,
        current_content_hash=current_hash,
        items=[QuestionVersionOut(**item) for item in items],
    )


async def _load_question_for_actor(
    session: AsyncSession, *, question_id: UUID, current: CurrentUser
) -> Question:
    """取题并校验授课权：管理员全局可读，教师需该课实际授课关系。"""
    try:
        course_id = await questions_service._question_course_id(  # pylint: disable=protected-access
            session, question_id=question_id
        )
        question = await questions_service._get_question(  # pylint: disable=protected-access
            session, question_id=question_id
        )
    except HTTPException as exc:  # HTTPException → 统一 envelope 业务码
        raise ServiceError(exc.status_code, "question_not_found", str(exc.detail)) from exc
    if not _is_admin(current) and not await permissions_service.is_course_teacher(
        session, teacher_id=current.user_id, course_id=course_id
    ):
        raise ServiceError(403, "forbidden", permissions_service.NOT_TEACHER_DETAIL)
    return question
