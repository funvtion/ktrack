"""Administrative classes and the weekly timetable shared by students and teachers."""

from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base
from .models import UUIDPrimaryKeyMixin


class Homeroom(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "homerooms"
    __table_args__ = (
        UniqueConstraint("semester", "name"),
        UniqueConstraint("id", "semester", name="uq_homerooms_id_semester"),
    )

    name: Mapped[str] = mapped_column(String(80))
    semester: Mapped[str] = mapped_column(String(32))


class HomeroomMember(Base):
    __tablename__ = "homeroom_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["homeroom_id", "semester"], ["homerooms.id", "homerooms.semester"], ondelete="CASCADE"
        ),
        UniqueConstraint("user_id", "semester", name="uq_homeroom_member_student_semester"),
    )

    homeroom_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    semester: Mapped[str] = mapped_column(String(32))
    user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )


class HomeroomCourse(Base):
    __tablename__ = "homeroom_courses"
    __table_args__ = (UniqueConstraint("homeroom_id", "class_id"),)

    class_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("classes.id", ondelete="CASCADE"), primary_key=True
    )
    homeroom_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("homerooms.id", ondelete="CASCADE"))


class TimetableLesson(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "timetable_lessons"
    __table_args__ = (
        ForeignKeyConstraint(
            ["homeroom_id", "semester"], ["homerooms.id", "homerooms.semester"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["homeroom_id", "class_id"],
            ["homeroom_courses.homeroom_id", "homeroom_courses.class_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("weekday BETWEEN 1 AND 5", name="weekday_range"),
        CheckConstraint("period BETWEEN 1 AND 5", name="period_range"),
        UniqueConstraint("homeroom_id", "weekday", "period", name="uq_timetable_homeroom_slot"),
        UniqueConstraint(
            "id", "class_id", "semester", "weekday", "period", name="uq_timetable_lesson_slot"
        ),
    )

    homeroom_id: Mapped[UUID] = mapped_column(Uuid)
    class_id: Mapped[UUID] = mapped_column(Uuid)
    semester: Mapped[str] = mapped_column(String(32))
    weekday: Mapped[int]
    period: Mapped[int]


class TimetableTeacher(Base):
    __tablename__ = "timetable_teachers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["lesson_id", "class_id", "semester", "weekday", "period"],
            [
                "timetable_lessons.id",
                "timetable_lessons.class_id",
                "timetable_lessons.semester",
                "timetable_lessons.weekday",
                "timetable_lessons.period",
            ],
            name="fk_timetable_teachers_lesson",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["class_id", "teacher_id"],
            ["class_teachers.class_id", "class_teachers.teacher_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "teacher_id", "semester", "weekday", "period", name="uq_timetable_teacher_slot"
        ),
    )

    lesson_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    teacher_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    class_id: Mapped[UUID] = mapped_column(Uuid)
    semester: Mapped[str] = mapped_column(String(32))
    weekday: Mapped[int]
    period: Mapped[int]
