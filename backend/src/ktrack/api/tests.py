"""/api/v1/tests 路由（M3 组卷与试卷）。权限：教师维护。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..services import questions as q_service
from .schemas import TestCreateIn, TestGenerateIn, TestGenerateOut, TestOut

router = APIRouter()


@router.post("/tests/generate", response_model=TestGenerateOut, summary="按知识点与难度约束组卷")
async def generate_test(
    payload: TestGenerateIn,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> TestGenerateOut:
    quotas = [{"difficulty": q.difficulty, "count": q.count} for q in payload.difficulty_quotas]
    return TestGenerateOut(
        **await q_service.generate_test(
            session,
            knowledge_point_id=payload.knowledge_point_id,
            difficulty_quotas=quotas,
            teacher_id=teacher.user_id,
            is_admin="admin" in teacher.roles,
        )
    )


@router.post(
    "/tests", response_model=TestOut, status_code=status.HTTP_201_CREATED, summary="保存发布试卷"
)
async def create_test(
    payload: TestCreateIn,
    session: AsyncSession = Depends(get_session),
    teacher: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> TestOut:
    return TestOut(
        **await q_service.create_test(
            session,
            teacher_id=teacher.user_id,
            title=payload.title,
            question_ids=payload.question_ids,
            total_score=payload.total_score,
        )
    )
