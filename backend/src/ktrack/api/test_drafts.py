"""M4 组卷草稿、差异同步路由（A，契约 3.3/3.4）。

全部走 M2 错误 envelope，教师/管理员可写，管理员可跨教师查看与修改。
"""

# pylint: disable=too-many-positional-arguments  # FastAPI 查询参数多属接口契约
from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..services import test_drafts as drafts_service
from .errors import M2Route
from .schemas import (
    DraftCreateIn,
    DraftDiffOut,
    DraftItemIn,
    DraftListOut,
    DraftOut,
    DraftPreviewIn,
    DraftPreviewOut,
    DraftSummaryOut,
    DraftSyncIn,
    DraftSyncOut,
    DraftUpdateIn,
)

router = APIRouter(route_class=M2Route)

_WRITE_ROLES = ("teacher", "admin")


def _items_payload(items: list[DraftItemIn]) -> list[dict[str, Any]]:
    return [
        {
            "source_question_id": item.source_question_id,
            "expected_content_hash": item.expected_content_hash,
            "score": Decimal(str(item.score)),
        }
        for item in items
    ]


@router.post(
    "/test-drafts/preview",
    response_model=DraftPreviewOut,
    summary="按知识点与难度配额预览组卷结果（不落库）",
)
async def preview_draft(
    payload: DraftPreviewIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> DraftPreviewOut:
    data = await drafts_service.preview(
        session,
        course_id=payload.course_id,
        quota_spec=payload.quota_spec,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
    )
    return DraftPreviewOut(**data)


@router.post(
    "/test-drafts",
    response_model=DraftOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建组卷草稿",
)
async def create_draft(
    payload: DraftCreateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> DraftOut:
    data = await drafts_service.create_draft(
        session,
        course_id=payload.course_id,
        owner_id=current.user_id,
        title=payload.title,
        quota_spec=payload.quota_spec,
        items=_items_payload(payload.items),
        actor_roles=list(current.roles),
    )
    return DraftOut(**data)


@router.get("/test-drafts", response_model=DraftListOut, summary="草稿列表")
async def list_drafts(
    course_id: UUID,
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> DraftListOut:
    data = await drafts_service.list_drafts(
        session,
        course_id=course_id,
        owner_id=current.user_id,
        actor_roles=list(current.roles),
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )
    return DraftListOut(**data)


@router.get("/test-drafts/{draft_id}", response_model=DraftOut, summary="草稿详情")
async def get_draft(
    draft_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> DraftOut:
    data = await drafts_service.get_draft(
        session,
        draft_id=draft_id,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
    )
    return DraftOut(**data)


@router.put("/test-drafts/{draft_id}", response_model=DraftOut, summary="全量替换草稿")
async def update_draft(
    draft_id: UUID,
    payload: DraftUpdateIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> DraftOut:
    data = await drafts_service.update_draft(
        session,
        draft_id=draft_id,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
        expected_revision=payload.expected_revision,
        title=payload.title,
        quota_spec=payload.quota_spec,
        items=_items_payload(payload.items),
    )
    return DraftOut(**data)


@router.delete(
    "/test-drafts/{draft_id}/items/{item_id}",
    response_model=DraftSummaryOut,
    summary="删除草稿中的一道题（题序重排后 revision+1）",
)
async def delete_draft_item(
    draft_id: UUID,
    item_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> DraftSummaryOut:
    data = await drafts_service.delete_draft_item(
        session,
        draft_id=draft_id,
        item_id=item_id,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
    )
    return DraftSummaryOut(**data)


@router.delete(
    "/test-drafts/{draft_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除草稿",
)
async def delete_draft(
    draft_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> None:
    await drafts_service.delete_draft(
        session,
        draft_id=draft_id,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
    )


@router.get("/test-drafts/{draft_id}/diff", response_model=DraftDiffOut, summary="草稿差异")
async def diff_draft(
    draft_id: UUID,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> DraftDiffOut:
    data = await drafts_service.diff_draft(
        session,
        draft_id=draft_id,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
    )
    return DraftDiffOut(**data)


@router.post(
    "/test-drafts/{draft_id}/sync",
    response_model=DraftSyncOut,
    summary="按 refresh 刷新草稿基准（不提供 keep）",
)
async def sync_draft(
    draft_id: UUID,
    payload: DraftSyncIn,
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(require_roles(*_WRITE_ROLES)),
) -> DraftSyncOut:
    data = await drafts_service.sync_draft(
        session,
        draft_id=draft_id,
        actor_id=current.user_id,
        actor_roles=list(current.roles),
        expected_revision=payload.expected_revision,
        resolution=payload.resolution,
        item_ids=payload.item_ids,
    )
    return DraftSyncOut(**data)
