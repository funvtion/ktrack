"""知识点写服务（M2 完整功能包，A）：节点新增 / 编辑 / 受保护删除。

写入口统一顺序：取课程 → ``lock_course`` → 鉴权 → 业务校验 → 写入。
删除与引用检查共用同一把课程锁，避免"查完引用再写入"的并发窗口。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import KnowledgePoint, KnowledgePointPrerequisite
from ..engine.knowledge_graph import would_create_parent_cycle
from . import permissions
from .courses import is_course_owner
from .errors import ServiceError
from .knowledge_points import node_out
from .kp_references import kp_references


async def ensure_can_write_knowledge_point(
    session: AsyncSession, *, user_id: UUID, roles: Sequence[str], course_id: UUID
) -> None:
    """知识点写权限：课程负责人、本课授课教师、管理员；其余 403。"""
    if "admin" in roles:
        return
    if await is_course_owner(session, user_id=user_id, course_id=course_id):
        return
    if await permissions.is_course_teacher(session, teacher_id=user_id, course_id=course_id):
        return
    raise ServiceError(403, "forbidden", "course not found or access denied")


async def _lock_course_or_forbidden(session: AsyncSession, *, course_id: UUID) -> None:
    if not await permissions.lock_course(session, course_id=course_id):
        raise ServiceError(403, "forbidden", "course not found or access denied")


async def _knowledge_point_course(session: AsyncSession, *, knowledge_point_id: UUID) -> UUID:
    course_id = await session.scalar(
        select(KnowledgePoint.course_id).where(KnowledgePoint.id == knowledge_point_id)
    )
    if course_id is None:
        raise ServiceError(403, "forbidden", "knowledge point not found or access denied")
    return course_id


async def _direct_children(session: AsyncSession, *, course_id: UUID) -> dict[UUID, list[UUID]]:
    """全课程树边（``parent_id -> [子节点]``），供树环判定使用。"""
    rows = await session.execute(
        select(KnowledgePoint.parent_id, KnowledgePoint.id).where(
            KnowledgePoint.course_id == course_id,
            KnowledgePoint.parent_id.is_not(None),
        )
    )
    graph: dict[UUID, list[UUID]] = {}
    for parent_id, node_id in rows.all():
        if parent_id is None:
            continue
        graph.setdefault(parent_id, []).append(node_id)
    return graph


async def _ensure_parent_valid(
    session: AsyncSession, *, course_id: UUID, parent_id: UUID | None
) -> None:
    """父节点必须存在且属于同一课程。"""
    if parent_id is None:
        return
    parent_course = await session.scalar(
        select(KnowledgePoint.course_id).where(KnowledgePoint.id == parent_id)
    )
    if parent_course is None or parent_course != course_id:
        raise ServiceError(
            422,
            "invalid_parent",
            "parent knowledge point not found in this course",
            parent_id=str(parent_id),
        )


async def create_knowledge_point(
    session: AsyncSession,
    *,
    user_id: UUID,
    roles: Sequence[str],
    course_id: UUID,
    code: str,
    name: str,
    description: str,
    sort_order: int,
    parent_id: UUID | None,
) -> dict[str, Any]:
    """新增节点；(course_id, code) 唯一，父节点须同课程。"""
    await ensure_can_write_knowledge_point(
        session, user_id=user_id, roles=roles, course_id=course_id
    )
    await _lock_course_or_forbidden(session, course_id=course_id)
    await _ensure_parent_valid(session, course_id=course_id, parent_id=parent_id)
    existing = await session.scalar(
        select(KnowledgePoint.id).where(
            KnowledgePoint.course_id == course_id, KnowledgePoint.code == code
        )
    )
    if existing is not None:
        raise ServiceError(
            409,
            "kp_code_exists",
            "knowledge point code already exists in this course",
            kp_code=code,
        )
    node = KnowledgePoint(
        course_id=course_id,
        parent_id=parent_id,
        code=code,
        name=name,
        description=description,
        sort_order=sort_order,
    )
    session.add(node)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise ServiceError(
            409,
            "kp_code_exists",
            "knowledge point code already exists in this course",
            kp_code=code,
        ) from exc
    return node_out(
        (node.id, node.code, node.name, node.parent_id, node.sort_order, node.description)
    )


async def update_knowledge_point(
    session: AsyncSession,
    *,
    user_id: UUID,
    roles: Sequence[str],
    knowledge_point_id: UUID,
    name: str | None,
    description: str | None,
    sort_order: int | None,
    parent_id: UUID | None,
    parent_id_provided: bool,
) -> dict[str, Any]:
    """编辑节点；``code`` 不可改，父节点变更校验同课与树环（``tree_cycle`` 422）。"""
    course_id = await _knowledge_point_course(session, knowledge_point_id=knowledge_point_id)
    await ensure_can_write_knowledge_point(
        session, user_id=user_id, roles=roles, course_id=course_id
    )
    await _lock_course_or_forbidden(session, course_id=course_id)
    node = await session.scalar(
        select(KnowledgePoint).where(KnowledgePoint.id == knowledge_point_id)
    )
    if node is None:
        raise ServiceError(403, "forbidden", "knowledge point not found or access denied")
    if parent_id_provided and parent_id != node.parent_id:
        await _ensure_parent_valid(session, course_id=course_id, parent_id=parent_id)
        graph = await _direct_children(session, course_id=course_id)
        if would_create_parent_cycle(knowledge_point_id, parent_id, graph):
            raise ServiceError(
                422,
                "tree_cycle",
                "parent change would create a cycle",
                knowledge_point_id=str(knowledge_point_id),
                parent_id=str(parent_id) if parent_id is not None else None,
            )
        node.parent_id = parent_id
    if name is not None:
        node.name = name
    if description is not None:
        node.description = description
    if sort_order is not None:
        node.sort_order = sort_order
    await session.flush()
    return node_out(
        (node.id, node.code, node.name, node.parent_id, node.sort_order, node.description)
    )


async def delete_knowledge_point(
    session: AsyncSession,
    *,
    user_id: UUID,
    roles: Sequence[str],
    knowledge_point_id: UUID,
) -> None:
    """受保护删除：持锁后查引用，任一引用返回 409；成功时只清理目标节点及其前驱边。"""
    course_id = await _knowledge_point_course(session, knowledge_point_id=knowledge_point_id)
    await ensure_can_write_knowledge_point(
        session, user_id=user_id, roles=roles, course_id=course_id
    )
    await _lock_course_or_forbidden(session, course_id=course_id)
    node = await session.scalar(
        select(KnowledgePoint).where(KnowledgePoint.id == knowledge_point_id)
    )
    if node is None:
        raise ServiceError(403, "forbidden", "knowledge point not found or access denied")
    references = await kp_references(session, knowledge_point_id)
    if references:
        raise ServiceError(
            409,
            "kp_has_references",
            "knowledge point has references",
            references=references,
        )
    await session.execute(
        delete(KnowledgePointPrerequisite).where(
            (KnowledgePointPrerequisite.knowledge_point_id == knowledge_point_id)
            | (KnowledgePointPrerequisite.prerequisite_id == knowledge_point_id)
        )
    )
    await session.delete(node)
    await session.flush()
