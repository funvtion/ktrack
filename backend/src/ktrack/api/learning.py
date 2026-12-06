"""Student learning, teacher analytics and CSV archive routes."""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, TeacherUserDep, require_roles
from ..db import get_session
from ..services import (
    learning_analytics,
    learning_archive,
    learning_recommend,
    practice_sessions,
    wrong_book,
)
from ..services.learning_access import class_scope, student_scope
from ..services.m4_access import forbidden
from .m4 import M4Route

router = APIRouter(route_class=M4Route, tags=["learning"])

Session = Annotated[AsyncSession, Depends(get_session)]
Student = Annotated[CurrentUser, Depends(require_roles("student"))]
Teacher = Annotated[CurrentUser, Depends(require_roles("teacher"))]
LearnerOrTeacher = Annotated[CurrentUser, Depends(require_roles("student", "teacher"))]
AnalyticsUser = Annotated[CurrentUser, Depends(require_roles("student", "teacher", "admin"))]
Cause = Literal[
    "unmastered", "prerequisite_gap", "slip", "lucky_guess", "trap", "calculation", "reading"
]
WrongStatus = Literal["open", "corrected"]


class LearningInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CauseInput(LearningInput):
    cause: Cause


class RetryInput(LearningInput):
    idempotency_key: Annotated[StrictStr, Field(min_length=1, max_length=128)]
    answer: Annotated[
        list[Annotated[StrictStr, Field(min_length=1, max_length=4096)]],
        Field(min_length=1, max_length=100),
    ]


class ArchiveInput(LearningInput):
    class_id: UUID
    csv: Annotated[str, Field(max_length=learning_archive.MAX_CSV_SIZE)]


@router.get("/wrong-questions")
async def wrong_questions(
    *,
    session: Session,
    current: Student,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    knowledge_id: UUID | None = None,
    cause: Cause | None = None,
    status: WrongStatus | None = None,
) -> dict[str, Any]:
    return await wrong_book.list_wrong(
        session,
        current.user_id,
        page=page,
        size=size,
        knowledge_id=knowledge_id,
        cause=cause,
        status=status,
    )


@router.put("/wrong-questions/{wrong_id}/cause")
async def update_cause(
    wrong_id: UUID, data: CauseInput, session: Session, current: LearnerOrTeacher
) -> dict[str, Any]:
    result = await wrong_book.set_cause(session, current, wrong_id, data.cause)
    await session.commit()
    return result


@router.get("/students/{student_id}/wrong-questions")
async def student_wrong_questions(
    *,
    student_id: UUID,
    class_id: UUID,
    session: Session,
    current: Teacher,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
) -> dict[str, Any]:
    await class_scope(session, current, class_id)
    await student_scope(session, current, student_id, class_id=class_id)
    return await wrong_book.list_wrong(
        session,
        student_id,
        page=page,
        size=size,
        knowledge_id=None,
        cause=None,
        status=None,
        teacher_id=current.user_id,
        class_id=class_id,
    )


@router.post("/wrong-questions/{wrong_id}/retry")
async def retry_wrong(
    wrong_id: UUID, data: RetryInput, session: Session, current: Student
) -> dict[str, Any]:
    result = await wrong_book.retry(session, current, wrong_id, data.idempotency_key, data.answer)
    await session.commit()
    return result


@router.post("/wrong-questions/{wrong_id}/explanation")
async def wrong_explanation(
    wrong_id: UUID, session: Session, current: LearnerOrTeacher
) -> dict[str, Any]:
    if "student" in current.roles:
        await practice_sessions.guard_ai(session, current.user_id)
    result = await learning_recommend.explain(session, current, wrong_id)
    await session.commit()
    return result


@router.get("/students/{student_id}/error-stats")
async def error_stats(
    student_id: UUID,
    session: Session,
    current: LearnerOrTeacher,
    course_id: UUID | None = None,
) -> dict[str, Any]:
    return await wrong_book.error_stats(session, current, student_id, course_id=course_id)


@router.get("/students/{student_id}/recommend-next")
async def recommend_next(
    student_id: UUID, session: Session, current: Student, course_id: UUID | None = None
) -> dict[str, Any] | None:
    if current.user_id != student_id:
        raise forbidden()
    candidates = await learning_recommend.recommend(session, current, 1, course_id)
    return candidates[0] if candidates else None


@router.get("/recommend")
async def recommendations(
    session: Session,
    current: Student,
    limit: int = Query(5, ge=1, le=50),
    course_id: UUID | None = None,
) -> list[dict[str, Any]]:
    return await learning_recommend.recommend(session, current, limit, course_id)


@router.get("/classes/{class_id}/mastery-table")
async def mastery_table(
    class_id: UUID, session: Session, current: TeacherUserDep
) -> dict[str, Any]:
    return await learning_analytics.mastery_table(session, current, class_id)


@router.get("/classes/{class_id}/grade-summary")
async def grade_summary(
    class_id: UUID, session: Session, current: TeacherUserDep
) -> dict[str, Any]:
    group = await class_scope(session, current, class_id)
    return await learning_analytics.grade_summary(session, group)


@router.get("/students/{student_id}/learning-curve")
async def learning_curve(
    student_id: UUID,
    session: Session,
    current: AnalyticsUser,
    days: int = Query(30, ge=1, le=365),
    class_id: UUID | None = None,
    course_id: UUID | None = None,
) -> dict[str, Any]:
    return await learning_analytics.learning_curve(
        session, current, student_id, days, class_id, course_id=course_id
    )


def _csv_response(text: str, name: str) -> Response:
    return Response(
        text,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )


@router.get(
    "/export/class.csv", response_class=Response, responses={200: {"content": {"text/csv": {}}}}
)
async def export_class(class_id: UUID, session: Session, current: TeacherUserDep) -> Response:
    return _csv_response(
        await learning_archive.export_class(session, current, class_id), f"ktrack-class-{class_id}"
    )


@router.post("/import")
async def import_class(
    data: ArchiveInput, session: Session, current: TeacherUserDep
) -> dict[str, Any]:
    result = await learning_archive.import_class(session, current, data.class_id, data.csv)
    await session.commit()
    return result


@router.get("/classes/{class_id}/learning-archives")
async def archives(
    class_id: UUID, session: Session, current: TeacherUserDep
) -> list[dict[str, Any]]:
    return await learning_archive.list_archives(session, current, class_id)


@router.get("/classes/{class_id}/learning-archives/{archive_id}.csv", response_class=Response)
async def archive_csv(
    class_id: UUID, archive_id: UUID, session: Session, current: TeacherUserDep
) -> Response:
    text = await learning_archive.read_archive(session, current, class_id, archive_id)
    return _csv_response(text, f"ktrack-archive-{archive_id}")
