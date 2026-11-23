"""/api/v1 知识点路由（M2 完整功能包，A）：树、搜索、直接前驱、节点写入。

写入口统一先 ``lock_course``；节点删除按 ``kp_references`` 返回 409。
已有前驱单条与批量写入在 ``api/prerequisites.py``。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..services import knowledge_point_writes as kp_writes
from ..services import knowledge_points as kp_service
from .errors import M2Route
from .schemas import (
    KnowledgePointCreateIn,
    KnowledgePointItemOut,
    KnowledgePointPrerequisitesOut,
    KnowledgePointSearchOut,
    KnowledgePointTreeOut,
    KnowledgePointUpdateIn,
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


_WRITE_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": M2ErrorOut},
    403: {"model": M2ErrorOut},
    409: {"model": M2ErrorOut},
    422: {"model": M2ErrorOut},
}


@router.post(
    "/knowledge-points",
    response_model=KnowledgePointItemOut,
    status_code=status.HTTP_201_CREATED,
    responses=_WRITE_ERRORS,
    summary="新增知识点节点（课程负责人/授课教师/管理员）",
)
async def create_knowledge_point(
    payload: KnowledgePointCreateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> KnowledgePointItemOut:
    try:
        data = await kp_writes.create_knowledge_point(
            session,
            user_id=current.user_id,
            roles=current.roles,
            course_id=payload.course_id,
            code=payload.code,
            name=payload.name,
            description=payload.description,
            sort_order=payload.sort_order,
            parent_id=payload.parent_id,
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return KnowledgePointItemOut(**data)


@router.put(
    "/knowledge-points/{knowledge_point_id}",
    response_model=KnowledgePointItemOut,
    responses=_WRITE_ERRORS,
    summary="编辑知识点节点（code 不可编辑；父节点变更校验树环）",
)
async def update_knowledge_point(
    knowledge_point_id: UUID,
    payload: KnowledgePointUpdateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> KnowledgePointItemOut:
    try:
        data = await kp_writes.update_knowledge_point(
            session,
            user_id=current.user_id,
            roles=current.roles,
            knowledge_point_id=knowledge_point_id,
            name=payload.name,
            description=payload.description,
            sort_order=payload.sort_order,
            parent_id=payload.parent_id,
            parent_id_provided="parent_id" in payload.model_fields_set,
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return KnowledgePointItemOut(**data)


@router.delete(
    "/knowledge-points/{knowledge_point_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_WRITE_ERRORS,
    summary="受保护删除知识点节点（有引用 409，成功时清理其前驱边）",
)
async def delete_knowledge_point(
    knowledge_point_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> None:
    try:
        await kp_writes.delete_knowledge_point(
            session,
            user_id=current.user_id,
            roles=current.roles,
            knowledge_point_id=knowledge_point_id,
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
