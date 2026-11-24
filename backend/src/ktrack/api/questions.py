# pylint: disable=too-many-positional-arguments  # FastAPI 查询参数多属接口契约

"""/api/v1/questions 路由（M3 题库）。

权限（评审 P1-1 + M4 契约 3.8）：正式题写入只对管理员开放；教师提交写请求
一律 403 ``detail="teacher write requires question request"``，改走
``/question-requests`` 申请 + 管理员批准。学生仅能查询已发布题且不含答案。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, get_current_user, require_roles
from ..db import get_session
from ..services import question_requests as request_service
from ..services import questions as q_service
from .schemas import (
    ImportResultOut,
    QuestionIn,
    QuestionListOut,
    QuestionOut,
    QuestionStatusIn,
    QuestionUpdateIn,
    StatsOut,
    StudentQuestionListOut,
)

router = APIRouter()

_TEACHER_ROLES = frozenset({"teacher", "admin"})


def _require_admin_write(current: CurrentUser) -> None:
    """契约 3.8：教师不得直接写正式题库，统一走申请；不静默转申请。"""
    if "admin" not in set(current.roles):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=request_service.TEACHER_WRITE_DETAIL,
        )


@router.post(
    "/questions",
    response_model=QuestionOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建客观题（教师）",
)
async def create_question(
    payload: QuestionIn,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> QuestionOut:
    _require_admin_write(teacher)
    data = await q_service.create_question(
        session,
        course_id=payload.course_id,
        knowledge_point_id=payload.knowledge_point_id,
        code=payload.code,
        question_type=payload.question_type,
        stem=payload.stem,
        options=payload.options,
        correct_answer=payload.correct_answer,
        difficulty=payload.difficulty,
        created_by=teacher.user_id,
    )
    return QuestionOut(**data)


@router.get("/questions", summary="筛选查询题目（分页；学生仅已发布且无答案）")
async def list_questions(
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(get_current_user),
    course_id: UUID | None = Query(default=None),
    knowledge_point_id: UUID | None = Query(default=None),
    difficulty: int | None = Query(default=None, ge=1, le=5),
    question_type: str | None = Query(default=None),
    code: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
) -> QuestionListOut | StudentQuestionListOut:
    is_teacher = bool(set(current.roles) & _TEACHER_ROLES)
    data = await q_service.list_questions(
        session,
        course_id=course_id,
        knowledge_point_id=knowledge_point_id,
        difficulty=difficulty,
        question_type=question_type,
        code=code,
        status_=status_filter,
        page=page,
        page_size=page_size,
        include_answer=is_teacher,
        force_published=not is_teacher,
    )
    if is_teacher:
        return QuestionListOut(**data)
    return StudentQuestionListOut(**data)


@router.put("/questions/{question_id}", response_model=QuestionOut, summary="编辑题目（教师）")
async def update_question(
    question_id: UUID,
    payload: QuestionUpdateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> QuestionOut:
    _require_admin_write(current)
    data = await q_service.update_question(
        session,
        question_id=question_id,
        knowledge_point_id=payload.knowledge_point_id,
        code=payload.code,
        question_type=payload.question_type,
        stem=payload.stem,
        options=payload.options,
        correct_answer=payload.correct_answer,
        difficulty=payload.difficulty,
        actor_id=current.user_id,
    )
    return QuestionOut(**data)


@router.patch(
    "/questions/{question_id}/status", response_model=QuestionOut, summary="发布/停用题目（教师）"
)
async def set_question_status(
    question_id: UUID,
    payload: QuestionStatusIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> QuestionOut:
    _require_admin_write(current)
    data = await q_service.set_question_status(
        session,
        question_id=question_id,
        status_=payload.status,
        actor_id=current.user_id,
    )
    return QuestionOut(**data)


@router.delete(
    "/questions/{question_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="停用删除题目（软删，教师）",
)
async def delete_question(
    question_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> None:
    _require_admin_write(current)
    await q_service.delete_question(session, question_id=question_id, actor_id=current.user_id)


@router.post("/questions/import", response_model=ImportResultOut, summary="CSV 批量导入题目")
async def import_questions(
    file: UploadFile = File(...),
    course_id: UUID = Form(...),
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> ImportResultOut:
    content = await file.read()
    if "admin" not in set(teacher.roles):
        # 契约 3.9：教师导入不直接写库，先逐行校验、全部合法才生成 import_batch 申请
        data = await request_service.create_import_batch_request_from_csv(
            session, content=content, course_id=course_id, requester_id=teacher.user_id
        )
    else:
        data = await q_service.import_questions_csv(
            session, content=content, course_id=course_id, created_by=teacher.user_id
        )
    return ImportResultOut(**data)


@router.get("/questions/stats", response_model=StatsOut, summary="按知识点统计难度与题型分布")
async def question_stats(
    session: AsyncSession = Depends(get_session),
    _user: CurrentUser = Depends(get_current_user),
    knowledge_point_id: UUID = Query(...),
) -> StatsOut:
    return StatsOut(
        **await q_service.question_stats(session, knowledge_point_id=knowledge_point_id)
    )
