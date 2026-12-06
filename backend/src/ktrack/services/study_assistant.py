"""Authorized learning data used by the student and teacher assistants."""

from typing import Any
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from ..core.security import CurrentUser
from ..db.learning_models import OfficialWrongQuestion
from ..db.m4_models import BKTEvent, OfficialAttempt, OfficialAttemptItem
from ..db.models import (
    ClassGroup,
    ClassMember,
    Course,
    KnowledgePoint,
    Publication,
    PublicationItem,
    PublicationTarget,
    Question,
    User,
)
from . import learning_analytics, wrong_book
from .learning_access import class_scope, class_students, student_scope
from .m4_access import forbidden


def _reserved_question(user_id: UUID, source_question_id: Any) -> Any:
    return (
        select(PublicationItem.id)
        .join(Publication, Publication.id == PublicationItem.publication_id)
        .join(PublicationTarget, PublicationTarget.publication_id == Publication.id)
        .join(ClassMember, ClassMember.class_id == PublicationTarget.class_id)
        .where(
            ClassMember.user_id == user_id,
            PublicationItem.source_question_id == source_question_id,
            ~select(OfficialAttempt.id)
            .where(
                OfficialAttempt.user_id == user_id,
                OfficialAttempt.publication_id == Publication.id,
            )
            .correlate(Publication)
            .exists(),
        )
        .correlate_except(PublicationItem, Publication, PublicationTarget, ClassMember)
        .exists()
    )


def _examples(user_id: UUID) -> Select[Question]:
    return select(Question).where(
        Question.status == "published",
        Question.is_deleted.is_(False),
        Question.course_id.in_(
            select(ClassGroup.course_id)
            .join(ClassMember, ClassMember.class_id == ClassGroup.id)
            .where(ClassMember.user_id == user_id)
        ),
        ~_reserved_question(user_id, Question.id),
    )


def _representative_example_ids(user_id: UUID) -> Select[tuple[UUID]]:
    ranked = (
        _examples(user_id)
        .with_only_columns(
            Question.id.label("question_id"),
            func.row_number()
            .over(
                partition_by=Question.knowledge_point_id,
                order_by=(Question.difficulty, Question.code, Question.id),
            )
            .label("rank"),
        )
        .subquery()
    )
    return select(ranked.c.question_id).where(ranked.c.rank == 1)


async def examples(session: AsyncSession, user_id: UUID, keyword: str) -> list[dict[str, Any]]:
    query = (
        select(Question.id, Question.stem, Course.id, Course.name, KnowledgePoint.name)
        .select_from(Question)
        .join(Course, Course.id == Question.course_id)
        .join(KnowledgePoint, KnowledgePoint.id == Question.knowledge_point_id)
        .where(Question.id.in_(_representative_example_ids(user_id)))
        .order_by(Course.code, KnowledgePoint.sort_order, KnowledgePoint.code, KnowledgePoint.id)
    )
    if keyword:
        query = query.where(
            Question.stem.icontains(keyword, autoescape=True)
            | KnowledgePoint.name.icontains(keyword, autoescape=True)
        )
    rows = await session.execute(query)
    return [
        {
            "id": question_id,
            "stem": stem[:180],
            "course_id": course_id,
            "course_name": course_name,
            "knowledge_point_name": knowledge_name,
        }
        for question_id, stem, course_id, course_name, knowledge_name in rows
    ]


async def _question_evidence(
    session: AsyncSession, user_id: UUID, question_id: UUID, *, wrong: bool
) -> dict[str, Any]:
    content: Question | PublicationItem | None
    if wrong:
        content = await session.scalar(
            select(PublicationItem)
            .join(
                OfficialAttemptItem, OfficialAttemptItem.publication_item_id == PublicationItem.id
            )
            .join(OfficialAttempt, OfficialAttempt.id == OfficialAttemptItem.attempt_id)
            .join(
                OfficialWrongQuestion,
                OfficialWrongQuestion.source_attempt_item_id == OfficialAttemptItem.id,
            )
            .where(
                OfficialWrongQuestion.id == question_id,
                OfficialWrongQuestion.user_id == user_id,
                OfficialAttempt.user_id == user_id,
            )
        )
        if content is not None and await session.scalar(
            select(_reserved_question(user_id, content.source_question_id))
        ):
            raise forbidden()
    else:
        content = await session.scalar(
            select(Question).where(
                Question.id == question_id, Question.id.in_(_representative_example_ids(user_id))
            )
        )
    if content is None:
        raise forbidden()
    return {
        "题型": content.question_type,
        "题干": content.stem[:4500],
        "选项": (content.options or {}).get("choices", []),
        "参考答案": content.correct_answer,
    }


async def student_mastery(
    session: AsyncSession,
    user_id: UUID,
    course_id: UUID | None,
) -> dict[str, Any]:
    query = learning_analytics.latest_mastery_query().where(BKTEvent.user_id == user_id)
    if course_id is not None:
        query = query.where(BKTEvent.course_id == course_id)
    latest = query.subquery()
    rows = (
        await session.execute(
            select(Course.name, KnowledgePoint.name, latest.c.mastery)
            .join(KnowledgePoint, KnowledgePoint.id == latest.c.knowledge_point_id)
            .join(Course, Course.id == KnowledgePoint.course_id)
            .where(latest.c.rank == 1)
            .order_by(latest.c.mastery, KnowledgePoint.id)
            .limit(20)
        )
    ).all()
    return {
        "数据说明": "按掌握度从低到高返回最多 20 个有观测记录的知识点，缺失代表暂无记录",
        "知识点": [
            {"课程": course, "名称": name, "掌握度": float(mastery)}
            for course, name, mastery in rows
        ],
    }


async def student_evidence(
    session: AsyncSession,
    user_id: UUID,
    intent: str,
    item_id: UUID | None,
    course_id: UUID | None,
) -> dict[str, Any]:
    if item_id is not None:
        return await _question_evidence(session, user_id, item_id, wrong=intent == "wrong")
    return await student_mastery(session, user_id, course_id)


async def _common_errors(
    session: AsyncSession,
    class_id: UUID,
    student_id: UUID | None,
) -> list[dict[str, Any]]:
    errors = count()
    query = (
        select(KnowledgePoint.name, errors)
        .select_from(OfficialAttemptItem)
        .join(OfficialAttempt, OfficialAttempt.id == OfficialAttemptItem.attempt_id)
        .join(PublicationItem, PublicationItem.id == OfficialAttemptItem.publication_item_id)
        .join(KnowledgePoint, KnowledgePoint.id == PublicationItem.knowledge_point_id)
        .join(PublicationTarget, PublicationTarget.publication_id == OfficialAttempt.publication_id)
        .where(OfficialAttemptItem.status == "incorrect", PublicationTarget.class_id == class_id)
    )
    if student_id is None:
        query = query.where(OfficialAttempt.user_id.in_(class_students(class_id)))
    else:
        query = query.where(OfficialAttempt.user_id == student_id)
    rows = await session.execute(
        query.group_by(KnowledgePoint.id, KnowledgePoint.name)
        .order_by(errors.desc(), KnowledgePoint.name)
        .limit(12)
    )
    return [{"知识点": name, "正式作答错误次数": total} for name, total in rows]


async def teacher_evidence(
    session: AsyncSession,
    actor: CurrentUser,
    class_id: UUID,
    student_id: UUID | None,
) -> tuple[dict[str, Any], str | None]:
    group = await class_scope(session, actor, class_id)
    student: User | None = None
    if student_id is not None:
        student = await student_scope(session, actor, student_id, class_id=class_id)
    summary = await learning_analytics.grade_summary(session, group)
    evidence: dict[str, Any] = {"错题统计": await _common_errors(session, group.id, student_id)}
    if student is None:
        evidence.update(
            {
                "学生人数": summary["student_count"],
                "班级平均百分制成绩": summary["average_score"],
                "及格率": summary["pass_rate"],
                "有成绩的学生数": len(summary["ranking"]),
            }
        )
        return evidence, None
    grade = next((row for row in summary["ranking"] if row["student_id"] == student.id), None)
    curve = await learning_analytics.learning_curve(session, actor, student.id, 30, group.id)
    evidence.update(
        {
            "平均百分制成绩": grade["average_score"] if grade else None,
            "正式提交次数": grade["attempts"] if grade else 0,
            "近30天平均掌握度": [
                {"日期": point["date"].isoformat(), "掌握度": point["mastery"]}
                for point in curve["overall"]
            ],
            "近期薄弱知识点": sorted(
                [
                    {"知识点": item["knowledge_name"], "掌握度": item["points"][-1]["mastery"]}
                    for item in curve["by_knowledge"]
                    if item["points"]
                ],
                key=lambda point: float(point["掌握度"]),
            )[:12],
            "错题本记录数": (
                await wrong_book.list_wrong(
                    session,
                    student.id,
                    page=1,
                    size=1,
                    knowledge_id=None,
                    cause=None,
                    status=None,
                    teacher_id=actor.user_id,
                    class_id=group.id,
                )
            )["total"],
        }
    )
    return evidence, student.display_name
