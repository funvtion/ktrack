"""M2 prerequisite write endpoints with an isolated error envelope."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..services.prerequisites import PrerequisiteError, add_prerequisite, add_prerequisites_batch
from .schemas import (
    M2ErrorOut,
    PrerequisiteBatchIn,
    PrerequisiteBatchOut,
    PrerequisiteCreateIn,
    PrerequisiteEdgeIn,
    PrerequisiteOut,
)


def _error(status_code: int, code: str, message: str, **details: Any) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder({"error": {"code": code, "message": message, "details": details}}),
    )


class M2Route(APIRoute):
    """Convert dependency, validation, and service failures only on M2 routes."""

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except PrerequisiteError as exc:
                return _error(exc.status_code, exc.code, exc.message, **exc.details)
            except RequestValidationError as exc:
                return _error(
                    422,
                    "invalid_format",
                    "request validation failed",
                    errors=jsonable_encoder(exc.errors()),
                )
            except HTTPException as exc:
                if exc.status_code == 401:
                    code = "unauthorized"
                elif exc.status_code == 403:
                    code = "forbidden"
                elif exc.status_code == 404:
                    code = "missing_node"
                elif exc.status_code == 409:
                    code = "duplicate_relation"
                else:
                    code = "invalid_format"
                return _error(exc.status_code, code, str(exc.detail))

        return handler


router = APIRouter(route_class=M2Route)


@router.post(
    "/courses/{course_id}/prerequisites/batch",
    response_model=PrerequisiteBatchOut,
    status_code=status.HTTP_201_CREATED,
    responses={code: {"model": M2ErrorOut} for code in (401, 403, 404, 409, 422)},
    summary="批量添加知识点前驱关系",
)
async def create_prerequisites_batch(
    course_id: UUID,
    payload: PrerequisiteBatchIn,
    session: AsyncSession = Depends(get_session),
    actor: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> PrerequisiteBatchOut:
    try:
        edges: list[tuple[UUID, UUID] | PrerequisiteError] = []
        for index, item in enumerate(payload.edges):
            try:
                edge = PrerequisiteEdgeIn.model_validate(item)
                edges.append((edge.knowledge_point_id, edge.prerequisite_id))
            except ValidationError as exc:
                edges.append(
                    PrerequisiteError(
                        422,
                        "invalid_format",
                        "edge validation failed",
                        edge_index=index,
                        errors=jsonable_encoder(exc.errors(include_context=False)),
                    )
                )
        await add_prerequisites_batch(
            session,
            course_id=course_id,
            edges=edges,
            teacher_id=actor.user_id,
            is_admin="admin" in actor.roles,
        )
        await session.commit()
        return PrerequisiteBatchOut(
            course_id=course_id,
            created_count=len(edges),
            edges=[
                PrerequisiteOut(
                    course_id=course_id, knowledge_point_id=edge[0], prerequisite_id=edge[1]
                )
                for edge in edges
                if isinstance(edge, tuple)
            ],
        )
    except Exception:
        await session.rollback()
        raise


@router.post(
    "/courses/{course_id}/knowledge-points/{knowledge_point_id}/prerequisites",
    response_model=PrerequisiteOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"model": M2ErrorOut},
        403: {"model": M2ErrorOut},
        404: {"model": M2ErrorOut},
        409: {"model": M2ErrorOut},
        422: {"model": M2ErrorOut},
    },
    summary="添加知识点直接前驱关系",
)
async def create_prerequisite(
    course_id: UUID,
    knowledge_point_id: UUID,
    payload: PrerequisiteCreateIn,
    session: AsyncSession = Depends(get_session),
    actor: CurrentUser = Depends(require_roles("teacher", "admin")),
) -> PrerequisiteOut:
    try:
        result = await add_prerequisite(
            session,
            course_id=course_id,
            knowledge_point_id=knowledge_point_id,
            prerequisite_id=payload.prerequisite_id,
            teacher_id=actor.user_id,
            is_admin="admin" in actor.roles,
        )
        await session.commit()
        return PrerequisiteOut(**result)
    except Exception:
        await session.rollback()
        raise
