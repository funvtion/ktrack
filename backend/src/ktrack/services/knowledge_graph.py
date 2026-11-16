"""数据库支持的知识点树查询，与纯算法层的图遍历分离。"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import KnowledgePoint
from ..engine.knowledge_graph import descendant_closure


async def descendant_ids(session: AsyncSession, *, course_id: UUID, root_id: UUID) -> list[UUID]:
    """返回同课程内 root 及全部后代，按 ``sort_order, code, id`` 稳定排序。"""
    rows = await session.execute(
        select(
            KnowledgePoint.id,
            KnowledgePoint.parent_id,
            KnowledgePoint.sort_order,
            KnowledgePoint.code,
        ).where(KnowledgePoint.course_id == course_id)
    )
    points = list(rows)
    point_ids = {point_id for point_id, _, _, _ in points}
    if root_id not in point_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="knowledge point not found"
        )

    children: dict[UUID, list[UUID]] = {}
    sort_key: dict[UUID, tuple[int, str, str]] = {}
    for point_id, parent_id, sort_order, code in points:
        sort_key[point_id] = (sort_order, code, str(point_id))
        if parent_id is not None:
            children.setdefault(parent_id, []).append(point_id)

    included = descendant_closure(root_id, children)
    return sorted(included, key=sort_key.__getitem__)
