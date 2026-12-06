"""Administrative classes, weekly timetable, and official practice sessions."""

import sqlalchemy as sa
from alembic import op

revision = "20261127_0010"
down_revision = "20261125_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "homerooms",
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("semester", sa.String(length=32), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_homerooms")),
        sa.UniqueConstraint("id", "semester", name="uq_homerooms_id_semester"),
        sa.UniqueConstraint("semester", "name", name=op.f("uq_homerooms_semester")),
    )
    op.create_table(
        "homeroom_members",
        sa.Column("homeroom_id", sa.Uuid(), nullable=False),
        sa.Column("semester", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["homeroom_id", "semester"],
            ["homerooms.id", "homerooms.semester"],
            name=op.f("fk_homeroom_members_homeroom_id_homerooms"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_homeroom_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("homeroom_id", "user_id", name=op.f("pk_homeroom_members")),
        sa.UniqueConstraint("user_id", "semester", name="uq_homeroom_member_student_semester"),
    )
    op.create_table(
        "homeroom_courses",
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("homeroom_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["class_id"],
            ["classes.id"],
            name=op.f("fk_homeroom_courses_class_id_classes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["homeroom_id"],
            ["homerooms.id"],
            name=op.f("fk_homeroom_courses_homeroom_id_homerooms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("class_id", name=op.f("pk_homeroom_courses")),
        sa.UniqueConstraint(
            "homeroom_id", "class_id", name=op.f("uq_homeroom_courses_homeroom_id")
        ),
    )
    op.create_table(
        "official_practice_sessions",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("publication_id", sa.Uuid(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["publication_id"],
            ["publications.id"],
            name=op.f("fk_official_practice_sessions_publication_id_publications"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_official_practice_sessions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id", "publication_id", name=op.f("pk_official_practice_sessions")
        ),
    )
    op.create_table(
        "timetable_lessons",
        sa.Column("homeroom_id", sa.Uuid(), nullable=False),
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("semester", sa.String(length=32), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("period", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.CheckConstraint(
            "period BETWEEN 1 AND 5", name=op.f("ck_timetable_lessons_period_range")
        ),
        sa.CheckConstraint(
            "weekday BETWEEN 1 AND 5", name=op.f("ck_timetable_lessons_weekday_range")
        ),
        sa.ForeignKeyConstraint(
            ["homeroom_id", "class_id"],
            ["homeroom_courses.homeroom_id", "homeroom_courses.class_id"],
            name=op.f("fk_timetable_lessons_homeroom_id_homeroom_courses"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["homeroom_id", "semester"],
            ["homerooms.id", "homerooms.semester"],
            name=op.f("fk_timetable_lessons_homeroom_id_homerooms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_timetable_lessons")),
        sa.UniqueConstraint("homeroom_id", "weekday", "period", name="uq_timetable_homeroom_slot"),
        sa.UniqueConstraint(
            "id", "class_id", "semester", "weekday", "period", name="uq_timetable_lesson_slot"
        ),
    )
    op.create_table(
        "timetable_teachers",
        sa.Column("lesson_id", sa.Uuid(), nullable=False),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("semester", sa.String(length=32), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("period", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["class_id", "teacher_id"],
            ["class_teachers.class_id", "class_teachers.teacher_id"],
            name=op.f("fk_timetable_teachers_class_id_class_teachers"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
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
        sa.PrimaryKeyConstraint("lesson_id", "teacher_id", name=op.f("pk_timetable_teachers")),
        sa.UniqueConstraint(
            "teacher_id", "semester", "weekday", "period", name="uq_timetable_teacher_slot"
        ),
    )
    op.add_column("publications", sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("publications", "ended_at")
    op.drop_table("timetable_teachers")
    op.drop_table("timetable_lessons")
    op.drop_table("official_practice_sessions")
    op.drop_table("homeroom_courses")
    op.drop_table("homeroom_members")
    op.drop_table("homerooms")
