"""知识点服务（M2 完整功能包，A）：读取（树/搜索/直接前驱）与节点写入。

树只沿 ``parent_id`` 展开，同层按 ``sort_order, code, id`` 稳定排序；
本轮不接掌握度，``mastery`` 恒为 ``null``（不伪造 0）。

写入口统一先 ``lock_course``，再鉴权与校验，保证与删除保护共用同一把课程锁。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import KnowledgePoint, KnowledgePointPrerequisite
from .courses import ensure_can_read_course
from .errors import ServiceError

_NODE_FIELDS = ("id", "code", "name", "parent_id", "sort_order", "description")


def node_out(values: tuple[Any, ...]) -> dict[str, Any]:
    """单个节点出参；本轮不接掌握度，``mastery`` 恒为 ``null``。"""
    node_id, code, name, parent_id, sort_order, description = values
    return {
        "id": node_id,
        "code": code,
        "name": name,
        "parent_id": parent_id,
        "sort_order": sort_order,
        "description": description,
        "mastery": None,
        "children": [],
    }


def _node_select() -> Any:
    return select(*(getattr(KnowledgePoint, field) for field in _NODE_FIELDS))


async def course_tree(
    session: AsyncSession, *, user_id: UUID, roles: Sequence[str], course_id: UUID
) -> dict[str, Any]:
    """同课程知识点树（嵌套 ``children``，无掌握度数据时为 ``null``）。"""
    await ensure_can_read_course(session, user_id=user_id, roles=roles, course_id=course_id)
    rows = await session.execute(_node_select().where(KnowledgePoint.course_id == course_id))
    nodes = {values[0]: node_out(values) for values in rows.all()}
    roots: list[dict[str, Any]] = []
    for node in nodes.values():
        parent_id = node["parent_id"]
        if parent_id is not None and parent_id in nodes:
            nodes[parent_id]["children"].append(node)
        else:
            roots.append(node)

    def sort_key(item: dict[str, Any]) -> tuple[int, str, str]:
        return (item["sort_order"], item["code"], str(item["id"]))

    def sort_tree(items: list[dict[str, Any]]) -> None:
        items.sort(key=sort_key)
        for item in items:
            sort_tree(item["children"])

    sort_tree(roots)
    return {"course_id": course_id, "nodes": roots}


async def search(
    session: AsyncSession,
    *,
    user_id: UUID,
    roles: Sequence[str],
    course_id: UUID,
    keyword: str | None,
    limit: int,
) -> dict[str, Any]:
    """课程内节点搜索；``q`` 可空，空关键词按稳定排序返回前 ``limit`` 条。"""
    await ensure_can_read_course(session, user_id=user_id, roles=roles, course_id=course_id)
    stmt = _node_select().where(KnowledgePoint.course_id == course_id)
    text = (keyword or "").strip()
    if text:
        pattern = f"%{text}%"
        stmt = stmt.where(
            or_(KnowledgePoint.code.ilike(pattern), KnowledgePoint.name.ilike(pattern))
        )
    rows = await session.execute(
        stmt.order_by(KnowledgePoint.sort_order, KnowledgePoint.code, KnowledgePoint.id).limit(
            limit
        )
    )
    items: list[dict[str, Any]] = []
    for values in rows.all():
        node = node_out(values)
        node.pop("children")
        items.append(node)
    return {"items": items, "total": len(items)}


async def direct_prerequisites(
    session: AsyncSession, *, user_id: UUID, roles: Sequence[str], knowledge_point_id: UUID
) -> dict[str, Any]:
    """只返回直接前驱，不混入间接闭包；课程范围校验与读取权限一致。"""
    course_id = await session.scalar(
        select(KnowledgePoint.course_id).where(KnowledgePoint.id == knowledge_point_id)
    )
    if course_id is None:
        raise ServiceError(403, "forbidden", "knowledge point not found or access denied")
    await ensure_can_read_course(session, user_id=user_id, roles=roles, course_id=course_id)
    rows = await session.execute(
        select(
            KnowledgePoint.id,
            KnowledgePoint.code,
            KnowledgePoint.name,
        )
        .join(
            KnowledgePointPrerequisite,
            KnowledgePointPrerequisite.prerequisite_id == KnowledgePoint.id,
        )
        .where(KnowledgePointPrerequisite.knowledge_point_id == knowledge_point_id)
        .order_by(KnowledgePoint.code, KnowledgePoint.id)
    )
    return {
        "knowledge_point_id": knowledge_point_id,
        "items": [
            {"id": item_id, "code": code, "name": name} for item_id, code, name in rows.all()
        ],
    }
