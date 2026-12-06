"""Authorization, roster maintenance and timetable queries."""

from collections import defaultdict
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser
from ..db.models import ClassGroup, ClassTeacher, Course, User, UserRole
from ..db.timetable_models import (
    Homeroom,
    HomeroomCourse,
    HomeroomMember,
    TimetableLesson,
    TimetableTeacher,
)
from .errors import ServiceError
from .m4_access import forbidden
from .permissions import lock_course


def visible_homerooms(actor: CurrentUser) -> Any:
    query = select(Homeroom)
    if "admin" in actor.roles:
        return query
    assigned = (
        select(HomeroomCourse.homeroom_id)
        .join(ClassTeacher, ClassTeacher.class_id == HomeroomCourse.class_id)
        .where(ClassTeacher.teacher_id == actor.user_id)
    )
    enrolled = select(HomeroomMember.homeroom_id).where(HomeroomMember.user_id == actor.user_id)
    permitted = []
    if "teacher" in actor.roles:
        permitted.append(assigned)
    if "student" in actor.roles:
        permitted.append(enrolled)
    if not permitted:
        raise forbidden()
    scope = permitted[0].union(*permitted[1:]) if len(permitted) > 1 else permitted[0]
    return query.where(Homeroom.id.in_(scope))


async def get_homeroom(session: AsyncSession, homeroom_id: UUID, *, lock: bool = False) -> Homeroom:
    query = select(Homeroom).where(Homeroom.id == homeroom_id)
    room = await session.scalar(query.with_for_update() if lock else query)
    if room is None:
        raise forbidden()
    return room


async def roster(session: AsyncSession, room: Homeroom) -> dict[str, Any]:
    groups = await session.scalars(
        select(HomeroomCourse.class_id).where(HomeroomCourse.homeroom_id == room.id)
    )
    students = await session.execute(
        select(User.id, User.display_name)
        .join(HomeroomMember, HomeroomMember.user_id == User.id)
        .where(HomeroomMember.homeroom_id == room.id)
        .order_by(User.display_name, User.id)
    )
    return {
        "class_ids": list(groups),
        "students": [{"id": user_id, "name": name} for user_id, name in students],
    }


async def set_roster(
    session: AsyncSession, room: Homeroom, class_ids: set[UUID], student_ids: set[UUID]
) -> None:
    courses = set(
        await session.scalars(select(ClassGroup.course_id).where(ClassGroup.id.in_(class_ids)))
    )
    for course in sorted(courses):
        await lock_course(session, course_id=course)
    valid_groups = set(
        await session.scalars(
            select(ClassGroup.id)
            .join(Course, Course.id == ClassGroup.course_id)
            .where(ClassGroup.id.in_(class_ids), Course.semester == room.semester)
        )
    )
    valid_students = set(
        await session.scalars(
            select(UserRole.user_id).where(
                UserRole.user_id.in_(student_ids), UserRole.role == "student"
            )
        )
    )
    if class_ids != valid_groups or student_ids != valid_students:
        raise ServiceError(422, "invalid_roster", "请选择同学期的课程班和学生账号")
    previous = await roster(session, room)
    previous_groups = set(previous["class_ids"])
    previous_students = {student["id"] for student in previous["students"]}
    detached = previous_groups - class_ids
    if detached and await session.scalar(
        select(TimetableLesson.id)
        .where(TimetableLesson.homeroom_id == room.id, TimetableLesson.class_id.in_(detached))
        .limit(1)
    ):
        raise ServiceError(409, "scheduled_class", "请先移除该课程班的已排课节次")
    await session.execute(
        delete(HomeroomCourse).where(
            HomeroomCourse.homeroom_id == room.id, HomeroomCourse.class_id.in_(detached)
        )
    )
    await session.execute(
        delete(HomeroomMember).where(
            HomeroomMember.homeroom_id == room.id,
            HomeroomMember.user_id.in_(previous_students - student_ids),
        )
    )
    session.add_all(
        HomeroomCourse(class_id=group, homeroom_id=room.id) for group in class_ids - previous_groups
    )
    session.add_all(
        HomeroomMember(homeroom_id=room.id, user_id=student, semester=room.semester)
        for student in student_ids - previous_students
    )


async def lessons(
    session: AsyncSession,
    *,
    homeroom_id: UUID | None = None,
    teacher_id: UUID | None = None,
    semester: str | None = None,
) -> list[dict[str, Any]]:
    query = (
        select(TimetableLesson, Homeroom.name, Course.name, ClassGroup.name)
        .join(Homeroom, Homeroom.id == TimetableLesson.homeroom_id)
        .join(ClassGroup, ClassGroup.id == TimetableLesson.class_id)
        .join(Course, Course.id == ClassGroup.course_id)
    )
    if homeroom_id is not None:
        query = query.where(TimetableLesson.homeroom_id == homeroom_id)
    if teacher_id is not None:
        query = query.where(
            TimetableLesson.id.in_(
                select(TimetableTeacher.lesson_id).where(TimetableTeacher.teacher_id == teacher_id)
            )
        )
    if semester is not None:
        query = query.where(TimetableLesson.semester == semester)
    rows = (
        await session.execute(
            query.order_by(
                TimetableLesson.semester.desc(), TimetableLesson.weekday, TimetableLesson.period
            )
        )
    ).all()
    teachers: dict[UUID, list[dict[str, Any]]] = defaultdict(list)
    if rows:
        assigned = await session.execute(
            select(TimetableTeacher.lesson_id, User.id, User.display_name)
            .join(User, User.id == TimetableTeacher.teacher_id)
            .where(TimetableTeacher.lesson_id.in_([row[0].id for row in rows]))
            .order_by(User.display_name, User.id)
        )
        for lesson_id, user_id, name in assigned:
            teachers[lesson_id].append({"id": user_id, "name": name})
    return [
        {
            "id": lesson.id,
            "homeroom_id": lesson.homeroom_id,
            "homeroom_name": room_name,
            "class_id": lesson.class_id,
            "class_name": class_name,
            "course_name": course_name,
            "semester": lesson.semester,
            "weekday": lesson.weekday,
            "period": lesson.period,
            "teachers": teachers[lesson.id],
        }
        for lesson, room_name, course_name, class_name in rows
    ]


async def set_lesson(
    session: AsyncSession,
    room: Homeroom,
    *,
    weekday: int,
    period: int,
    class_id: UUID,
    teacher_ids: set[UUID],
) -> None:
    link = await session.get(HomeroomCourse, class_id)
    if link is None or link.homeroom_id != room.id:
        raise ServiceError(422, "invalid_class", "所选课程班未关联到这个行政班")
    allowed = set(
        await session.scalars(
            select(ClassTeacher.teacher_id).where(ClassTeacher.class_id == class_id)
        )
    )
    if not teacher_ids or not teacher_ids <= allowed:
        raise ServiceError(422, "invalid_teachers", "授课老师须来自所选课程班")
    old = await session.scalar(
        select(TimetableLesson).where(
            TimetableLesson.homeroom_id == room.id,
            TimetableLesson.weekday == weekday,
            TimetableLesson.period == period,
        )
    )
    if old is not None:
        await session.delete(old)
        await session.flush()
    occupied = await session.scalar(
        select(TimetableTeacher.teacher_id)
        .where(
            TimetableTeacher.teacher_id.in_(teacher_ids),
            TimetableTeacher.semester == room.semester,
            TimetableTeacher.weekday == weekday,
            TimetableTeacher.period == period,
        )
        .limit(1)
    )
    if occupied is not None:
        raise ServiceError(409, "teacher_conflict", "所选老师在同一节次已有安排")
    lesson = TimetableLesson(
        homeroom_id=room.id,
        class_id=class_id,
        semester=room.semester,
        weekday=weekday,
        period=period,
    )
    session.add(lesson)
    await session.flush()
    session.add_all(
        TimetableTeacher(
            lesson_id=lesson.id,
            teacher_id=teacher_id,
            class_id=class_id,
            semester=room.semester,
            weekday=weekday,
            period=period,
        )
        for teacher_id in sorted(teacher_ids)
    )
