"""M4 official attempts, results and knowledge-tracing endpoints."""

from __future__ import annotations

import json
from collections.abc import Callable, Coroutine
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any, Literal, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    StrictFloat,
    StrictInt,
    StrictStr,
)
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..engine.bkt import BKTParams
from ..engine.submission_grading import SubmittedAnswer
from ..services import knowledge_tracing, official_attempts
from ..services.errors import ServiceError
from .errors import error_response


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        _check_json_text(key)
        _check_json_text(value)
        result[key] = value
    return result


def _check_json_text(value: Any) -> None:
    # Object members are visited by the decoder. Arrays may contain standalone strings.
    if isinstance(value, str):
        value.encode("utf-8")
        if "\x00" in value:
            raise ValueError("null character in JSON text")
    elif isinstance(value, list):
        for item in value:
            _check_json_text(item)


def _reject_json_constant(_value: str) -> NoReturn:
    raise ValueError("invalid JSON number")


class _M4Request(Request):
    async def json(self) -> Any:
        value = json.loads(
            await self.body(),
            object_pairs_hook=_unique_json_object,
            parse_constant=_reject_json_constant,
        )
        _check_json_text(value)
        return value


def _request_error(exc: RequestValidationError) -> JSONResponse:
    errors = [{key: entry[key] for key in ("loc", "msg", "type")} for entry in exc.errors()]
    details: dict[str, Any] = {"errors": errors}
    if errors:
        first = errors[0]
        location = first["loc"]
        if (
            tuple(location[:2]) == ("body", "answers")
            and len(location) >= 3
            and isinstance(location[2], int)
        ):
            details["answer_index"] = location[2]
        details["field"] = ".".join(str(part) for part in location[1:])
        details["reason"] = first["msg"]
    return error_response(422, "invalid_format", "request validation failed", details)


_HTTP_CODES = {401: "unauthorized", 403: "forbidden", 422: "invalid_format", 503: "unavailable"}


class M4Route(APIRoute):
    """Apply M4 errors and strict JSON parsing without including submitted values in errors."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(_M4Request(request.scope, request.receive))
            except RequestValidationError as exc:
                return _request_error(exc)
            except ServiceError as exc:
                return error_response(exc.status_code, exc.code, exc.message, exc.details)
            except HTTPException as exc:
                if exc.status_code == 400:
                    return error_response(422, "invalid_format", "invalid JSON request")
                code = _HTTP_CODES.get(exc.status_code, "request_error")
                result = error_response(exc.status_code, code, str(exc.detail))
                if exc.headers:
                    result.headers.update(exc.headers)
                return result

        return handler


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AttemptAnswerIn(_Input):
    item_id: UUID
    answer: dict[str, Any] | None


class OfficialAttemptIn(_Input):
    publication_id: UUID
    idempotency_key: Annotated[StrictStr, Field(min_length=1, max_length=128)]
    answers: list[AttemptAnswerIn]


def _format_money(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")


def _format_mastery(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.0000001"), rounding=ROUND_HALF_UP), "f")


Money = Annotated[Decimal, PlainSerializer(_format_money, when_used="json")]
Mastery = Annotated[Decimal, PlainSerializer(_format_mastery, when_used="json")]
Probability = Annotated[StrictFloat, Field(ge=0.0, le=1.0, allow_inf_nan=False)]


class OfficialAttemptSummary(BaseModel):
    attempt_id: UUID
    publication_id: UUID
    course_id: UUID
    title: str
    total_score: Money
    submitted_at: datetime


class OfficialAttemptItem(BaseModel):
    item_id: UUID
    position: int
    question_type: Literal["single_choice", "multiple_choice", "true_false", "fill_blank"]
    stem: str
    options: dict[str, Any] | None
    answer: dict[str, Any] | None
    correct_answer: dict[str, Any]
    explanation: str | None
    status: Literal["correct", "incorrect", "unanswered"]
    score: Money
    max_score: Money


class OfficialAttemptResult(OfficialAttemptSummary):
    items: list[OfficialAttemptItem]


class OfficialAttemptHistoryItem(OfficialAttemptSummary):
    max_score: Money
    question_count: int
    correct_count: int


class OfficialAttemptHistory(BaseModel):
    items: list[OfficialAttemptHistoryItem]
    total: int
    page: int
    page_size: int


class PublicationResultRow(BaseModel):
    student_id: UUID
    display_name: str
    attempt_id: UUID | None
    total_score: Money | None
    submitted_at: datetime | None


class PublicationResults(BaseModel):
    publication_id: UUID
    class_id: UUID
    items: list[PublicationResultRow]
    total: int
    page: int
    page_size: int


class CourseBKTParams(_Input):
    p_init: Probability
    p_learn: Probability
    p_guess: Probability
    p_slip: Probability
    p_forget: Probability


class CourseConfigIn(_Input):
    params: CourseBKTParams
    expected_version: Annotated[StrictInt, Field(ge=0)]


class CourseConfigOut(BaseModel):
    course_id: UUID
    parameter_version_id: UUID
    version: int
    params: CourseBKTParams
    effective_at: datetime


class TracingEventOut(BaseModel):
    attempt_id: UUID
    item_id: UUID
    retry_id: UUID | None = None
    position: int
    correct: bool
    parameter_version_id: UUID
    algorithm_version: str
    mastery: Mastery


class TracingSeriesOut(BaseModel):
    knowledge_point_id: UUID
    events: list[TracingEventOut]


class TracingReplayOut(BaseModel):
    student_id: UUID
    course_id: UUID
    items: list[TracingSeriesOut]


class TracingRebuildIn(_Input):
    course_id: UUID
    student_id: UUID


class TracingRebuildOut(BaseModel):
    course_id: UUID
    student_id: UUID
    status: str
    event_count: int


class M4ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any]


class M4ErrorOut(BaseModel):
    error: M4ErrorBody


_READ_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": M4ErrorOut},
    403: {"model": M4ErrorOut},
    422: {"model": M4ErrorOut},
    503: {"model": M4ErrorOut},
}
_WRITE_ERRORS: dict[int | str, dict[str, Any]] = {**_READ_ERRORS, 409: {"model": M4ErrorOut}}

Session = Annotated[AsyncSession, Depends(get_session)]
Student = Annotated[CurrentUser, Depends(require_roles("student"))]
TeacherOrAdmin = Annotated[CurrentUser, Depends(require_roles("teacher", "admin"))]
ReadActor = Annotated[CurrentUser, Depends(require_roles("student", "teacher", "admin"))]
Admin = Annotated[CurrentUser, Depends(require_roles("admin"))]
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]

router = APIRouter(route_class=M4Route, tags=["M4 正式作答与知识追踪"])


@router.post(
    "/attempts",
    status_code=201,
    response_model=OfficialAttemptResult,
    responses={
        **_WRITE_ERRORS,
        200: {"model": OfficialAttemptResult, "description": "返回已提交结果"},
    },
    summary="提交固定发布版本的正式作答",
)
async def submit_attempt(
    payload: OfficialAttemptIn, response: Response, session: Session, actor: Student
) -> OfficialAttemptResult:
    try:
        data, reused = await official_attempts.submit(
            session,
            user_id=actor.user_id,
            publication_id=payload.publication_id,
            idempotency_key=payload.idempotency_key,
            answers=[
                SubmittedAnswer(item_id=item.item_id, answer=item.answer)
                for item in payload.answers
            ],
        )
        result = OfficialAttemptResult.model_validate(data)
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    if reused:
        response.status_code = 200
    return result


@router.get("/attempts/{attempt_id}", responses=_READ_ERRORS, summary="查看正式作答结果")
async def get_attempt_result(
    attempt_id: UUID, session: Session, actor: ReadActor
) -> OfficialAttemptResult:
    return OfficialAttemptResult.model_validate(
        await official_attempts.result(session, actor=actor, attempt_id=attempt_id)
    )


@router.get(
    "/students/{student_id}/attempts", responses=_READ_ERRORS, summary="分页读取正式作答历史"
)
async def get_attempt_history(
    student_id: UUID,
    session: Session,
    actor: ReadActor,
    page: Page = 1,
    page_size: PageSize = 20,
    course_id: UUID | None = None,
) -> OfficialAttemptHistory:
    return OfficialAttemptHistory.model_validate(
        await official_attempts.history(
            session,
            actor=actor,
            student_id=student_id,
            page=page,
            page_size=page_size,
            course_id=course_id,
        )
    )


@router.get(
    "/publications/{publication_id}/results", responses=_READ_ERRORS, summary="分页读取目标班成绩"
)
async def get_publication_results(
    publication_id: UUID,
    class_id: UUID,
    *,
    session: Session,
    actor: TeacherOrAdmin,
    page: Page = 1,
    page_size: PageSize = 20,
) -> PublicationResults:
    return PublicationResults.model_validate(
        await official_attempts.publication_results(
            session,
            actor=actor,
            publication_id=publication_id,
            class_id=class_id,
            page=page,
            page_size=page_size,
        )
    )


@router.get(
    "/courses/{course_id}/knowledge-tracing/config",
    responses=_READ_ERRORS,
    summary="读取课程 BKT 参数版本",
)
async def get_tracing_config(
    course_id: UUID, session: Session, actor: TeacherOrAdmin
) -> CourseConfigOut:
    return CourseConfigOut.model_validate(
        await knowledge_tracing.get_config(session, actor=actor, course_id=course_id)
    )


@router.put(
    "/courses/{course_id}/knowledge-tracing/config",
    responses=_WRITE_ERRORS,
    summary="创建之后正式作答使用的课程 BKT 参数版本",
)
async def update_tracing_config(
    course_id: UUID, payload: CourseConfigIn, session: Session, actor: TeacherOrAdmin
) -> CourseConfigOut:
    try:
        params = BKTParams(**payload.params.model_dump())
    except ValueError as exc:
        raise ServiceError(
            422, "invalid_format", "invalid BKT parameters", field="params", reason=str(exc)
        ) from exc
    try:
        result = CourseConfigOut.model_validate(
            await knowledge_tracing.update_config(
                session,
                actor=actor,
                course_id=course_id,
                params=params,
                expected_version=payload.expected_version,
            )
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return result


@router.get(
    "/knowledge-tracing/replay",
    responses=_READ_ERRORS,
    response_model_exclude_none=True,
    summary="按历史参数与事件顺序重放 BKT",
)
async def replay_tracing(
    course_id: UUID, student_id: UUID, session: Session, actor: ReadActor
) -> TracingReplayOut:
    return TracingReplayOut.model_validate(
        await knowledge_tracing.replay(
            session, actor=actor, course_id=course_id, student_id=student_id
        )
    )


@router.post("/knowledge-tracing/rebuild", responses=_WRITE_ERRORS, summary="按学生重建派生快照")
async def rebuild_tracing(
    payload: TracingRebuildIn, session: Session, actor: Admin
) -> TracingRebuildOut:
    try:
        result = TracingRebuildOut.model_validate(
            await knowledge_tracing.rebuild(
                session, actor=actor, course_id=payload.course_id, student_id=payload.student_id
            )
        )
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return result
