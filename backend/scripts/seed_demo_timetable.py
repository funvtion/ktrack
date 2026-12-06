"""Link the six demo course groups into two homerooms and add sample periods."""

import asyncio
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ktrack.core.config import get_settings
from ktrack.db.models import ClassGroup, ClassMember, ClassTeacher, Course, User
from ktrack.db.timetable_models import Homeroom, TimetableLesson
from ktrack.services.timetable import roster, set_lesson, set_roster

DEMO_DB = "ktrack_classroom_demo"
SUBJECTS = (("数学", "MATH-DEMO"), ("生物", "BIO-DEMO"), ("物理", "PHY-DEMO"))
MATH = ("teacher_demo",)
BIOLOGY = ("teacher_bio_demo",)
PHYSICS = ("teacher_physics_demo",)
PARTNER = ("teacher_physics_partner",)
DEMO_SLOTS = {
    1: (
        (1, 1, "数学", MATH),
        (1, 3, "生物", BIOLOGY),
        (2, 1, "数学", MATH),
        (2, 4, "数学", MATH),
        (3, 2, "物理", PHYSICS),
        (3, 4, "生物", BIOLOGY),
        (4, 1, "数学", MATH),
        (4, 3, "物理", PHYSICS),
        (5, 2, "生物", BIOLOGY),
        (5, 4, "物理", PHYSICS),
    ),
    2: (
        (1, 2, "数学", MATH),
        (1, 4, "物理", PARTNER),
        (2, 2, "数学", MATH),
        (2, 3, "生物", BIOLOGY),
        (3, 1, "数学", MATH),
        (3, 3, "物理", PHYSICS),
        (4, 2, "生物", BIOLOGY),
        (4, 4, "物理", (*PHYSICS, *PARTNER)),
        (5, 1, "数学", MATH),
        (5, 3, "生物", BIOLOGY),
    ),
}


async def demo_roster(session: AsyncSession, number: int) -> tuple[dict[str, UUID], str, set[UUID]]:
    classes: dict[str, UUID] = {}
    rosters: list[set[UUID]] = []
    semesters = set()
    for subject, code in SUBJECTS:
        row = (
            await session.execute(
                select(ClassGroup, Course.semester)
                .join(Course, Course.id == ClassGroup.course_id)
                .where(Course.code == code, ClassGroup.name == f"{subject}{number}班")
            )
        ).one_or_none()
        if row is None:
            raise ValueError(f"缺少{subject}{number}班，请先初始化六班演示数据")
        group, semester = row
        classes[subject] = group.id
        semesters.add(semester)
        rosters.append(
            set(
                await session.scalars(
                    select(ClassMember.user_id).where(ClassMember.class_id == group.id)
                )
            )
        )
    if len(semesters) != 1 or not rosters[0] or any(rows != rosters[0] for rows in rosters):
        raise ValueError(f"演示 {number} 班的各科课程班应属于同一学期并共享学生名单")
    return classes, semesters.pop(), rosters[0]


async def seed_room(session: AsyncSession, number: int) -> int:
    classes, semester, students = await demo_roster(session, number)
    room = await session.scalar(
        select(Homeroom)
        .where(Homeroom.name == f"{number} 班", Homeroom.semester == semester)
        .with_for_update()
    )
    if room is None:
        room = Homeroom(name=f"{number} 班", semester=semester)
        session.add(room)
        await session.flush()
    existing = await roster(session, room)
    await set_roster(
        session,
        room,
        set(existing["class_ids"]) | set(classes.values()),
        {student["id"] for student in existing["students"]} | students,
    )
    await session.flush()
    occupied = set(
        await session.execute(
            select(TimetableLesson.weekday, TimetableLesson.period).where(
                TimetableLesson.homeroom_id == room.id
            )
        )
    )
    added = 0
    for weekday, period, subject, usernames in DEMO_SLOTS[number]:
        if (weekday, period) in occupied:
            continue
        class_id = classes[subject]
        teachers = set(
            await session.scalars(
                select(User.id)
                .join(ClassTeacher, ClassTeacher.teacher_id == User.id)
                .where(ClassTeacher.class_id == class_id, User.username.in_(usernames))
            )
        )
        if len(teachers) != len(usernames):
            raise ValueError(f"{subject}{number}班缺少指定的演示老师")
        await set_lesson(
            session, room, weekday=weekday, period=period, class_id=class_id, teacher_ids=teachers
        )
        added += 1
    return added


async def main() -> None:
    settings = get_settings()
    url = make_url(settings.database_url)
    if (
        settings.environment not in {"development", "test", "testing"}
        or url.drivername != "postgresql+asyncpg"
        or url.host not in {"127.0.0.1", "localhost", "db"}
    ):
        raise ValueError("请使用本地六班演示数据库")
    engine = create_async_engine(url.set(database=DEMO_DB))
    try:
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions.begin() as session:
            if await session.scalar(text("SELECT current_database()")) != DEMO_DB:
                raise ValueError("请使用本地六班演示数据库")
            await session.execute(text("SELECT pg_advisory_xact_lock(50128, 6)"))
            result = {number: await seed_room(session, number) for number in DEMO_SLOTS}
        print(f"Demo timetable lessons added by homeroom: {result}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
