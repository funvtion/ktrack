"""/api/v1 知识点读取路由（M2 完整功能包，A）：树、搜索、直接前驱。

写接口（新增/编辑/删除节点）随下一批交付；已有前驱单条与批量写入在
``api/prerequisites.py``。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..services import knowledge_points as kp_service
from .errors import M2Route
from .schemas import (
    KnowledgePointPrerequisitesOut,
    KnowledgePointSearchOut,
    KnowledgePointTreeOut,
    M2ErrorOut,
    PrerequisiteRefOut,
)

router = APIRouter(route_class=M2Route)

_READ_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": M2ErrorOut},
    403: {"model": M2ErrorOut},
    422: {"model": M2ErrorOut},
}


@router.get(
    "/courses/{course_id}/knowledge-points",
    response_model=KnowledgePointTreeOut,
    responses=_READ_ERRORS,
    summary="同课程知识点树（嵌套 children，按 sort_order,code,id 排序）",
)
async def get_knowledge_point_tree(
    course_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "student", "admin")),
) -> KnowledgePointTreeOut:
    data = await kp_service.course_tree(
        session, user_id=current.user_id, roles=current.roles, course_id=course_id
    )
    return KnowledgePointTreeOut(**data)


@router.get(
    "/knowledge-points/search",
    response_model=KnowledgePointSearchOut,
    responses=_READ_ERRORS,
    summary="课程内知识点搜索（course_id 必填，q 可空）",
)
async def search_knowledge_points(
    course_id: UUID = Query(...),
    q: str | None = Query(default=None),
    limit: int = Query(20, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "student", "admin")),
) -> KnowledgePointSearchOut:
    data = await kp_service.search(
        session,
        user_id=current.user_id,
        roles=current.roles,
        course_id=course_id,
        keyword=q,
        limit=limit,
    )
    return KnowledgePointSearchOut(**data)


@router.get(
    "/knowledge-points/{knowledge_point_id}/prerequisites",
    response_model=KnowledgePointPrerequisitesOut,
    responses=_READ_ERRORS,
    summary="知识点直接前驱（不含间接闭包）",
)
async def get_direct_prerequisites(
    knowledge_point_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "student", "admin")),
) -> KnowledgePointPrerequisitesOut:
    data = await kp_service.direct_prerequisites(
        session,
        user_id=current.user_id,
        roles=current.roles,
        knowledge_point_id=knowledge_point_id,
    )
    return KnowledgePointPrerequisitesOut(
        knowledge_point_id=data["knowledge_point_id"],
        items=[PrerequisiteRefOut(**item) for item in data["items"]],
    )
