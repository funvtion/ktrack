"""Role-specific study assistant endpoints with server-side exam enforcement."""

from typing import Annotated, Any, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..db.models import User
from ..services import deepseek, practice_sessions, study_assistant
from ..services.errors import ServiceError
from ..services.learning_access import class_scope, class_students, student_scope
from .m4 import M4Route

router = APIRouter(route_class=M4Route, tags=["学习助手"])
Session = Annotated[AsyncSession, Depends(get_session)]
Student = Annotated[CurrentUser, Depends(require_roles("student"))]
Teacher = Annotated[CurrentUser, Depends(require_roles("teacher"))]


class StudentQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["example", "wrong", "mastery", "review"]
    item_id: UUID | None = None
    course_id: UUID | None = None

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        is_question = self.intent in {"example", "wrong"}
        if is_question != (self.item_id is not None) or (is_question and self.course_id):
            raise ValueError("题目讲解需要选择题目，学情查询使用课程范围")
        return self


class TeacherQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    class_id: UUID
    student_id: UUID | None = None
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class AssistantState(BaseModel):
    blocked: bool
    configured: bool


class AnswerOut(BaseModel):
    answer: str


_STUDENT_TASKS = {
    "example": "讲解这道学习例题的解题思路，给出关键步骤和易错点。",
    "wrong": "讲解这道已提交的错题，给出解题步骤和一个复习提示。",
    "mastery": "从提供的掌握度数据里指出目前值得先复习的知识点，并解释依据。",
    "review": "基于提供的掌握度数据，给出按优先级排列的简短复习计划。",
}


def _output(result: deepseek.AssistantAnswer) -> AnswerOut:
    if not result.supported:
        raise ServiceError(422, "assistant_out_of_scope", "请围绕题目讲解、复习或当前学情提问")
    return AnswerOut(answer=result.answer)


def _teacher_scope(actor: CurrentUser) -> CurrentUser:
    return CurrentUser(actor.user_id, actor.username, ["teacher"])


@router.get("/teacher/assistant/classes/{class_id}/students")
async def teacher_students(
    class_id: UUID, session: Session, actor: Teacher
) -> list[dict[str, Any]]:
    await class_scope(session, _teacher_scope(actor), class_id)
    rows = await session.execute(
        select(User.id, User.display_name)
        .where(User.id.in_(class_students(class_id)))
        .order_by(User.display_name, User.id)
    )
    return [{"id": user_id, "name": name} for user_id, name in rows]


@router.get("/student/assistant/state", response_model=AssistantState)
async def student_state(session: Session, actor: Student, response: Response) -> AssistantState:
    blocked, _ = await practice_sessions.state(session, actor.user_id)
    settings = get_settings()
    response.headers["Cache-Control"] = "no-store"
    return AssistantState(
        blocked=blocked,
        configured=bool(
            settings.deepseek_api_key.get_secret_value().strip() and settings.deepseek_model.strip()
        ),
    )


@router.get("/student/assistant/examples")
async def list_examples(
    session: Session,
    actor: Student,
    keyword: Annotated[str, Query(max_length=80)] = "",
) -> list[dict[str, Any]]:
    await practice_sessions.guard_ai(session, actor.user_id)
    return await study_assistant.examples(session, actor.user_id, keyword.strip())


@router.post("/student/assistant", response_model=AnswerOut)
async def student_question(data: StudentQuery, session: Session, actor: Student) -> AnswerOut:
    generation = await practice_sessions.guard_ai(session, actor.user_id)
    evidence = await study_assistant.student_evidence(
        session, actor.user_id, data.intent, data.item_id, data.course_id
    )
    if not data.item_id and not evidence.get("知识点"):
        return AnswerOut(answer="当前范围内还没有知识点掌握度记录。完成正式作答后可以再来查看。")
    await session.rollback()
    result = await deepseek.answer(_STUDENT_TASKS[data.intent], evidence)
    await practice_sessions.guard_ai(session, actor.user_id, generation)
    if data.item_id is not None:
        await study_assistant.student_evidence(
            session, actor.user_id, data.intent, data.item_id, None
        )
    return _output(result)


@router.post("/teacher/assistant", response_model=AnswerOut)
async def teacher_question(data: TeacherQuery, session: Session, actor: Teacher) -> AnswerOut:
    generation = None
    if "student" in actor.roles:
        generation = await practice_sessions.guard_ai(session, actor.user_id)
    teacher = _teacher_scope(actor)
    evidence, student_name = await study_assistant.teacher_evidence(
        session, teacher, data.class_id, data.student_id
    )
    task = data.question.replace(student_name, "该学生") if student_name else data.question
    await session.rollback()
    result = await deepseek.answer(task, evidence)
    if generation is not None:
        await practice_sessions.guard_ai(session, actor.user_id, generation)
    await class_scope(session, teacher, data.class_id)
    if data.student_id is not None:
        await student_scope(session, teacher, data.student_id, class_id=data.class_id)
    return _output(result)
