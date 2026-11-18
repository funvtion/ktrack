"""M2 prerequisite edge command service."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import KnowledgePoint, KnowledgePointPrerequisite
from ..engine.knowledge_graph import find_prerequisite_cycle_path
from . import permissions


class PrerequisiteError(Exception):
    def __init__(self, status_code: int, code: str, message: str, **details: object) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)


def _is_duplicate_edge_error(exc: IntegrityError) -> bool:
    """Read the named constraint from either a driver error or its wrapped cause."""
    original = exc.orig
    for error in (original, getattr(original, "__cause__", None)):
        if error is None:
            continue
        diagnostic = getattr(error, "diag", None)
        constraint = getattr(error, "constraint_name", None) or getattr(
            diagnostic, "constraint_name", None
        )
        if constraint == "pk_kp_prerequisites":
            return True
    return False


async def _flush_batch(session: AsyncSession) -> None:
    try:
        await session.flush()
    except IntegrityError as exc:
        if _is_duplicate_edge_error(exc):
            raise PrerequisiteError(
                409, "duplicate_relation", "prerequisite relation already exists", edge_index=None
            ) from exc
        raise


async def _load_prerequisite_graph(
    session: AsyncSession, course_id: UUID
) -> dict[UUID, list[UUID]]:
    rows = await session.execute(
        select(
            KnowledgePointPrerequisite.knowledge_point_id,
            KnowledgePointPrerequisite.prerequisite_id,
        ).where(KnowledgePointPrerequisite.course_id == course_id)
    )
    graph: dict[UUID, list[UUID]] = {}
    for dependent, prerequisite in rows:
        graph.setdefault(dependent, []).append(prerequisite)
    return graph


async def add_prerequisites_batch(
    session: AsyncSession,
    *,
    course_id: UUID,
    edges: list[tuple[UUID, UUID] | PrerequisiteError],
    teacher_id: UUID,
    is_admin: bool = False,
) -> None:
    """Validate a batch in request order and flush once in the caller's transaction."""
    if not 1 <= len(edges) <= 100:
        raise PrerequisiteError(
            422,
            "invalid_format",
            "invalid batch size",
            reason="每批 1～100 条",
            received=len(edges),
        )
    if not is_admin:
        await permissions.ensure_course_teacher(session, teacher_id=teacher_id, course_id=course_id)
    if not await permissions.lock_course(session, course_id=course_id):
        message = "course not found or access denied" if is_admin else "not a course teacher"
        raise HTTPException(status_code=403, detail=message)

    valid_edges = [edge for edge in edges if not isinstance(edge, PrerequisiteError)]
    points = await session.execute(
        select(KnowledgePoint.id, KnowledgePoint.course_id).where(
            KnowledgePoint.id.in_({node for edge in valid_edges for node in edge})
        )
    )
    point_courses = dict(points.all())
    graph = await _load_prerequisite_graph(session, course_id)

    for index, edge in enumerate(edges):
        if isinstance(edge, PrerequisiteError):
            raise edge
        node, prerequisite = edge
        if node not in point_courses or prerequisite not in point_courses:
            raise PrerequisiteError(
                404, "missing_node", "knowledge point not found", edge_index=index
            )
        if point_courses[node] != course_id or point_courses[prerequisite] != course_id:
            raise PrerequisiteError(
                422, "cross_course", "knowledge points must belong to the course", edge_index=index
            )
        if prerequisite in graph.get(node, []):
            raise PrerequisiteError(
                409, "duplicate_relation", "prerequisite relation already exists", edge_index=index
            )
        cycle = find_prerequisite_cycle_path(node, prerequisite, graph)
        if cycle is not None:
            raise PrerequisiteError(
                422,
                "prerequisite_cycle",
                "prerequisite relation creates a cycle",
                edge_index=index,
                cycle_path=list(cycle),
            )
        graph.setdefault(node, []).append(prerequisite)

    session.add_all(
        [
            KnowledgePointPrerequisite(
                course_id=course_id, knowledge_point_id=node, prerequisite_id=prerequisite
            )
            for node, prerequisite in valid_edges
        ]
    )
    await _flush_batch(session)


async def add_prerequisite(
    session: AsyncSession,
    *,
    course_id: UUID,
    knowledge_point_id: UUID,
    prerequisite_id: UUID,
    teacher_id: UUID,
    is_admin: bool = False,
) -> dict[str, UUID]:
    """Authorize, lock, validate, detect cycles, then insert in the request transaction."""
    if not is_admin:
        await permissions.ensure_course_teacher(session, teacher_id=teacher_id, course_id=course_id)
    if not await permissions.lock_course(session, course_id=course_id):
        message = "course not found or access denied" if is_admin else "not a course teacher"
        raise HTTPException(status_code=403, detail=message)

    points = await session.execute(
        select(KnowledgePoint.id, KnowledgePoint.course_id).where(
            KnowledgePoint.id.in_([knowledge_point_id, prerequisite_id])
        )
    )
    point_courses = dict(points.all())
    if knowledge_point_id not in point_courses or prerequisite_id not in point_courses:
        raise PrerequisiteError(404, "missing_node", "knowledge point not found")
    if any(
        point_courses[node_id] != course_id for node_id in (knowledge_point_id, prerequisite_id)
    ):
        raise PrerequisiteError(422, "cross_course", "knowledge points must belong to the course")

    rows = await session.execute(
        select(
            KnowledgePointPrerequisite.knowledge_point_id,
            KnowledgePointPrerequisite.prerequisite_id,
        ).where(KnowledgePointPrerequisite.course_id == course_id)
    )
    graph: dict[UUID, list[UUID]] = {}
    for dependent, prerequisite in rows:
        graph.setdefault(dependent, []).append(prerequisite)

    if prerequisite_id in graph.get(knowledge_point_id, []):
        raise PrerequisiteError(409, "duplicate_relation", "prerequisite relation already exists")

    cycle = find_prerequisite_cycle_path(knowledge_point_id, prerequisite_id, graph)
    if cycle is not None:
        raise PrerequisiteError(
            422,
            "prerequisite_cycle",
            "prerequisite relation creates a cycle",
            cycle_path=list(cycle),
        )

    session.add(
        KnowledgePointPrerequisite(
            course_id=course_id,
            knowledge_point_id=knowledge_point_id,
            prerequisite_id=prerequisite_id,
        )
    )
    try:
        await session.flush()
    except IntegrityError as exc:
        if _is_duplicate_edge_error(exc):
            raise PrerequisiteError(
                409, "duplicate_relation", "prerequisite relation already exists"
            ) from exc
        raise
    return {
        "course_id": course_id,
        "knowledge_point_id": knowledge_point_id,
        "prerequisite_id": prerequisite_id,
    }
