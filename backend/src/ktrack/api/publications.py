"""M4 发布与发布读取路由（A，契约 3.5/3.6）。

教师侧三条（发布、列表、详情）与学生侧两条（列表、提交前详情）。
学生详情使用独立 DTO，HTTP JSON 与 OpenAPI schema 都不含 ``correct_answer`` / ``explanation``。
"""

# pylint: disable=too-many-positional-arguments  # FastAPI 查询参数多属接口契约
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..services import practice_sessions
from ..services import publications as publication_service
from ..services.audit import write_management_audit
from ..services.m4_access import lock_m4_course
from ..services.publication_snapshot import check_submission_eligibility, resolve_publication_course
from .errors import M2Route
from .schemas import (
    PublicationCreateIn,
    PublicationDetailOut,
    PublicationListOut,
    PublicationOut,
    StudentPublicationListOut,
    StudentPublicationOut,
)

router = APIRouter(route_class=M2Route)

_WRITE_ROLES = ("teacher", "admin")
_STUDENT_ROLES = ("student",)


class PublicationEndOut(BaseModel):
    ended_at: datetime


@router.post("/publications/{publication_id}/end", response_model=PublicationEndOut)
async def end_publication(
    publication_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> PublicationEndOut:
    ended = await practice_sessions.end_publication(session, current, publication_id)
    write_management_audit(
        session,
        actor=current,
        action="publication.end",
        object_type="publication",
        object_id=publication_id,
    )
    await session.commit()
    return PublicationEndOut(ended_at=ended)


@router.post(
    "/publications",
    response_model=PublicationOut,
    status_code=status.HTTP_201_CREATED,
    summary="发布草稿为固定版本（可多班共享）",
)
async def create_publication(
    payload: PublicationCreateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> PublicationOut:
    data = await publication_service.publish(
        session,
        draft_id=payload.draft_id,
        expected_revision=payload.expected_revision,
        class_ids=list(payload.class_ids),
        publisher_id=current.user_id,
        actor_roles=list(current.roles),
    )
    return PublicationOut(**data)


@router.get("/publications", response_model=PublicationListOut, summary="已发布试卷列表")
async def list_publications(
    course_id: UUID,
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> PublicationListOut:
    data = await publication_service.list_publications(
        session,
        course_id=course_id,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )
    return PublicationListOut(**data)


@router.get(
    "/publications/{publication_id}",
    response_model=PublicationDetailOut,
    summary="发布详情（含标准答案，教师/管理员）",
)
async def get_publication(
    publication_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> PublicationDetailOut:
    data = await publication_service.get_publication(
        session,
        publication_id=publication_id,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
    )
    return PublicationDetailOut(**data)


@router.get(
    "/student/publications",
    response_model=StudentPublicationListOut,
    summary="学生可见的已发布试卷列表",
)
async def list_student_publications(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_STUDENT_ROLES)),
    course_id: UUID | None = None,
) -> StudentPublicationListOut:
    data = await publication_service.list_student_publications(
        session, user_id=current.user_id, page=page, page_size=page_size, course_id=course_id
    )
    return StudentPublicationListOut(**data)


@router.get(
    "/student/publications/{publication_id}",
    response_model=StudentPublicationOut,
    summary="提交前试卷内容（不含标准答案与解析）",
)
async def get_student_publication(
    publication_id: UUID,
    response: Response,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_STUDENT_ROLES)),
) -> StudentPublicationOut:
    await check_submission_eligibility(
        session, publication_id=publication_id, user_id=current.user_id
    )
    course_id = await resolve_publication_course(session, publication_id=publication_id)
    await lock_m4_course(session, course_id)
    data = await publication_service.get_student_publication(
        session, publication_id=publication_id, user_id=current.user_id
    )
    if data["can_submit"]:
        await practice_sessions.start(session, current.user_id, publication_id)
    result = StudentPublicationOut(**data)
    await session.commit()
    response.headers["Cache-Control"] = "no-store"
    return result
