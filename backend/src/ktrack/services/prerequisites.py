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
