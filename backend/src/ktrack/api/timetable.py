"""Administrative roster and weekly timetable routes."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser, require_roles
from ..db import get_session
from ..db.models import ClassGroup, ClassTeacher, Course, User
from ..db.timetable_models import Homeroom, TimetableLesson
from ..services import timetable
from ..services.errors import ServiceError
from ..services.m4_access import forbidden
from .errors import M2Route

router = APIRouter(route_class=M2Route, tags=["课表"])
Session = Annotated[AsyncSession, Depends(get_session)]
Admin = Annotated[CurrentUser, Depends(require_roles("admin"))]
Teacher = Annotated[CurrentUser, Depends(require_roles("teacher"))]
Reader = Annotated[CurrentUser, Depends(require_roles("student", "teacher", "admin"))]
Slot = Annotated[int, Path(ge=1, le=5)]
RoomName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Semester = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]


class RoomInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: RoomName


class NewRoom(RoomInput):
    semester: Semester


class RosterInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    class_ids: Annotated[set[UUID], Field(max_length=100)]
    student_ids: Annotated[set[UUID], Field(max_length=300)]


class LessonInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    class_id: UUID
    teacher_ids: Annotated[set[UUID], Field(min_length=1, max_length=20)]


class RoomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    semester: str


@router.get("/homerooms", response_model=list[RoomOut])
async def list_rooms(session: Session, actor: Reader) -> Any:
    return list(
        await session.scalars(
            timetable.visible_homerooms(actor).order_by(Homeroom.semester.desc(), Homeroom.name)
        )
    )


@router.get("/homerooms/{room_id}/timetable")
async def room_timetable(room_id: UUID, session: Session, actor: Reader) -> list[dict[str, Any]]:
    room = await session.scalar(timetable.visible_homerooms(actor).where(Homeroom.id == room_id))
    if room is None:
        raise forbidden()
    return await timetable.lessons(session, homeroom_id=room.id)


@router.get("/teacher/timetable")
async def teacher_timetable(
    session: Session,
    actor: Teacher,
    semester: Semester | None = None,
) -> list[dict[str, Any]]:
    return await timetable.lessons(session, teacher_id=actor.user_id, semester=semester)


@router.get("/admin/timetable/courses")
async def course_options(session: Session, _actor: Admin) -> list[dict[str, Any]]:
    groups: dict[UUID, dict[str, Any]] = {}
    rows = await session.execute(
        select(
            ClassGroup.id, ClassGroup.name, Course.name, Course.semester, User.id, User.display_name
        )
        .join(Course, Course.id == ClassGroup.course_id)
        .outerjoin(ClassTeacher, ClassTeacher.class_id == ClassGroup.id)
        .outerjoin(User, User.id == ClassTeacher.teacher_id)
        .order_by(Course.name, ClassGroup.name, User.display_name)
    )
    for class_id, name, course, semester, user_id, display_name in rows:
        group = groups.setdefault(
            class_id,
            {
                "id": class_id,
                "name": name,
                "course_name": course,
                "semester": semester,
                "teachers": [],
            },
        )
        if user_id is not None:
            group["teachers"].append({"id": user_id, "name": display_name})
    return list(groups.values())


async def _commit(session: AsyncSession, message: str) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ServiceError(409, "timetable_conflict", message) from exc


@router.post("/admin/homerooms", response_model=RoomOut, status_code=201)
async def create_room(data: NewRoom, session: Session, _actor: Admin) -> Homeroom:
    room = Homeroom(**data.model_dump())
    session.add(room)
    await _commit(session, "该学期已有同名行政班")
    return room


@router.put("/admin/homerooms/{room_id}", response_model=RoomOut)
async def rename_room(room_id: UUID, data: RoomInput, session: Session, _actor: Admin) -> Homeroom:
    room = await timetable.get_homeroom(session, room_id, lock=True)
    room.name = data.name
    await _commit(session, "该学期已有同名行政班")
    return room


@router.get("/admin/homerooms/{room_id}/roster")
async def get_roster(room_id: UUID, session: Session, _actor: Admin) -> dict[str, Any]:
    return await timetable.roster(session, await timetable.get_homeroom(session, room_id))


@router.put("/admin/homerooms/{room_id}/roster", status_code=204)
async def replace_roster(room_id: UUID, data: RosterInput, session: Session, _actor: Admin) -> None:
    room = await timetable.get_homeroom(session, room_id, lock=True)
    await timetable.set_roster(session, room, data.class_ids, data.student_ids)
    await _commit(session, "有学生已加入同学期其他行政班，或有课程班已关联到其他行政班")


@router.put("/admin/homerooms/{room_id}/timetable/{weekday}/{period}", status_code=204)
async def save_lesson(
    room_id: UUID,
    weekday: Slot,
    period: Slot,
    data: LessonInput,
    session: Session,
    _actor: Admin,
) -> None:
    room = await timetable.get_homeroom(session, room_id, lock=True)
    await timetable.set_lesson(
        session,
        room,
        weekday=weekday,
        period=period,
        class_id=data.class_id,
        teacher_ids=data.teacher_ids,
    )
    await _commit(session, "节次已被占用或授课关系有变动，请刷新后重试")


@router.delete("/admin/homerooms/{room_id}/timetable/{weekday}/{period}", status_code=204)
async def delete_lesson(
    room_id: UUID, weekday: Slot, period: Slot, session: Session, _actor: Admin
) -> None:
    await timetable.get_homeroom(session, room_id, lock=True)
    await session.execute(
        delete(TimetableLesson).where(
            TimetableLesson.homeroom_id == room_id,
            TimetableLesson.weekday == weekday,
            TimetableLesson.period == period,
        )
    )
    await session.commit()
