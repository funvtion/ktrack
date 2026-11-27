"""Create or inspect the six-class scenario in a dedicated local demo database."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import subprocess
import sys
from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, NamedTuple, TypeVar
from uuid import NAMESPACE_URL, UUID, uuid5

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend" / "src"))

# pylint: disable=wrong-import-position
from sqlalchemy import select, text, update  # noqa: E402
from sqlalchemy.engine import URL, make_url  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.sql.functions import count  # noqa: E402

from ktrack.core.config import get_settings  # noqa: E402
from ktrack.core.security import CurrentUser  # noqa: E402
from ktrack.db import Base  # noqa: E402
from ktrack.db.demo_extended import bootstrap_baseline, load_demo_data, seed_extended  # noqa: E402
from ktrack.db.learning_models import (  # noqa: E402
    LearningArchive,
    OfficialWrongQuestion,
    WrongQuestionRetry,
)
from ktrack.db.m4_models import (  # noqa: E402
    OfficialAttempt,
    OfficialAttemptItem,
    OfficialMasterySnapshot,
)
from ktrack.db.models import (  # noqa: E402
    AuditLog,
    ClassGroup,
    ClassMember,
    ClassTeacher,
    Course,
    InviteCode,
    KnowledgePoint,
    KnowledgePointPrerequisite,
    Publication,
    PublicationItem,
    Question,
    QuestionChangeRequest,
    TestDraft,
    User,
    UserRole,
)
from ktrack.db.seed import (  # noqa: E402
    ADMIN_ID,
    CLASS_ID,
    COURSE_ID,
    DEMO_PASSWORD_HASH,
    STUDENT_ID,
    TEACHER_ID,
)
from ktrack.engine.submission_grading import SubmittedAnswer  # noqa: E402
from ktrack.services import (  # noqa: E402
    learning_archive,
    official_attempts,
    publications,
    question_requests,
    test_drafts,
    wrong_book,
)
from ktrack.services.question_content import reasons_for_question  # noqa: E402
from ktrack.services.question_versions import current_hash  # noqa: E402
from ktrack.services.questions import create_question_with_version  # noqa: E402

DEMO_DATABASE = "ktrack_classroom_demo"
SHANGHAI = timezone(timedelta(hours=8))
SUBMISSIONS_PER_CLASS = ((13, 11), (12, 13), (5, 6))
Model = TypeVar("Model", bound=Base)
Choice = tuple[str, str, str, str]
Topic = tuple[str, Choice, Choice, tuple[str, bool], tuple[str, str]]


class Subject(NamedTuple):
    name: str
    code: str
    course_id: UUID
    teacher_id: UUID
    topics: tuple[Topic, ...]
    titles: tuple[str, str, str]


def demo_id(label: str) -> UUID:
    return uuid5(NAMESPACE_URL, "ktrack:classroom-demo:v1:" + label)


TEACHERS = {
    "biology": ("teacher_bio_demo", "许岚", demo_id("teacher-biology")),
    "physics": ("teacher_physics_demo", "周启明", demo_id("teacher-physics")),
    "assistant": ("teacher_physics_partner", "林书妍", demo_id("teacher-physics-partner")),
}
STUDENT_NAMES = (
    "顾晨曦",
    "方知远",
    "苏予安",
    "姚沐阳",
    "宋欣妍",
    "蒋亦辰",
    "许若晴",
    "梁嘉泽",
    "唐语彤",
    "叶庭宇",
    "周书瑶",
    "沈明澈",
    "罗逸凡",
    "夏清宁",
    "白可心",
)

# Each topic has two single-choice questions, one true/false and one short answer.
BIOLOGY: tuple[Topic, ...] = (
    (
        "细胞的基本结构",
        ("细胞的控制中心是？", "细胞核", "细胞壁", "液泡"),
        ("绿色植物的叶肉细胞中，光合作用的主要场所是？", "叶绿体", "线粒体", "细胞膜"),
        ("植物细胞和动物细胞通常都有细胞膜。", True),
        ("细胞中控制物质进出的结构叫作什么？", "细胞膜"),
    ),
    (
        "光合作用",
        ("植物进行光合作用所需的气体原料是？", "二氧化碳", "氧气", "氮气"),
        ("检验叶片中是否形成淀粉，通常滴加什么试剂？", "碘液", "盐水", "石灰水"),
        ("光照是绿色植物光合作用的条件之一。", True),
        ("光合作用释放的气体是什么？", "氧气"),
    ),
    (
        "呼吸作用",
        (
            "种子萌发时进行呼吸作用，直接获得什么？",
            "生命活动所需的能量",
            "新的遗传物质",
            "更多叶绿素",
        ),
        ("检验呼吸作用产生的二氧化碳，常使用什么？", "澄清石灰水", "蒸馏水", "食盐水"),
        ("植物只在夜间进行呼吸作用。", False),
        ("有氧呼吸消耗的气体是什么？", "氧气"),
    ),
    (
        "人体消化",
        ("人体吸收营养物质的主要场所是？", "小肠", "食管", "胃"),
        ("唾液中的消化酶首先作用于哪一类食物成分？", "淀粉", "脂肪", "蛋白质"),
        ("胆汁是由肝脏分泌的。", True),
        ("食物从口腔吞咽后，经咽进入哪条管道？", "食管"),
    ),
    (
        "生态系统",
        ("在草原生态系统中，草属于？", "生产者", "消费者", "分解者"),
        ("食物链“草→蝗虫→青蛙”中，直接以草为食的是？", "蝗虫", "青蛙", "所有生物"),
        ("生态系统包括生物成分和非生物成分。", True),
        ("在食物链“草→兔→狐”中，狐的直接食物是什么？", "兔"),
    ),
    (
        "生物多样性",
        (
            "保护生物多样性的一种就地保护方式是？",
            "建立自然保护区",
            "大量捕捉野生动物",
            "引入大量外来种",
        ),
        (
            "同一物种的个体之间存在遗传差异，反映了什么？",
            "遗传多样性",
            "食物链长度",
            "生态系统生产力",
        ),
        ("保护栖息地有助于保护野生物种。", True),
        ("把濒危植物移入植物园保存，属于就地保护还是迁地保护？", "迁地保护"),
    ),
)
PHYSICS: tuple[Topic, ...] = (
    (
        "长度与时间测量",
        ("读刻度尺时，视线应如何对准刻度？", "与尺面垂直", "与尺面平行", "沿尺面斜视"),
        ("物理实验中测量运动时间通常使用什么？", "秒表", "温度计", "托盘天平"),
        ("同一长度测多次取平均值可以减小偶然误差。", True),
        ("250 厘米等于多少米？只填数字。", "2.5"),
    ),
    (
        "机械运动与速度",
        ("匀速直线运动中，物体在相等时间内通过的路程如何？", "相等", "越来越短", "必然越来越长"),
        ("运动员 10 秒跑完 100 米，这段路的平均速度是多少？", "10 米/秒", "1 米/秒", "1000 米/秒"),
        ("判断物体是否运动，需要先选择参照物。", True),
        ("小车 6 秒走过 18 米，平均速度是多少米/秒？只填数字。", "3"),
    ),
    (
        "质量与密度",
        ("测量物体质量常使用什么仪器？", "天平", "量筒", "弹簧测力计"),
        ("同种均匀材料制成的大小不同的两个实心块，通常什么量相等？", "密度", "体积", "质量"),
        ("把同一块铁切成两块后，每块的密度会减半。", False),
        ("某物体质量 60 克，体积 20 立方厘米，密度是多少克/立方厘米？只填数字。", "3"),
    ),
    (
        "力与运动",
        (
            "用脚踢足球，球由静止变为运动，说明力可以改变什么？",
            "物体的运动状态",
            "物体的质量",
            "物体的密度",
        ),
        ("在水平桌面上静止的书，重力方向如何？", "竖直向下", "沿桌面向右", "竖直向上"),
        ("物体间力的作用是相互的。", True),
        ("力的国际单位是什么？填写中文名称。", "牛顿"),
    ),
    (
        "压强",
        (
            "压力一定时，要增大压强，应如何调整受力面积？",
            "减小受力面积",
            "增大受力面积",
            "受力面积翻倍",
        ),
        ("书包肩带做得较宽，主要是为了怎样改变肩部压强？", "减小压强", "增大压强", "使压强加倍"),
        ("受力面积相同时，压力越大，压强越大。", True),
        ("压力为 12 牛、受力面积 3 平方米，压强是多少帕？只填数字。", "4"),
    ),
    (
        "光的反射",
        ("反射光线与法线的夹角称为什么？", "反射角", "入射角", "折射角"),
        ("入射角为 30°时，反射角是多少？", "30°", "60°", "90°"),
        ("光的反射中，入射光线、反射光线和法线在同一平面内。", True),
        ("入射光线垂直照到平面镜上，入射角是多少度？只填数字。", "0"),
    ),
)

SUBJECTS = (
    Subject(
        "数学",
        "MATH-DEMO",
        COURSE_ID,
        TEACHER_ID,
        (),
        ("代数基础巩固", "方程与函数阶段练习", "本周综合练习"),
    ),
    Subject(
        "生物",
        "BIO-DEMO",
        demo_id("course-biology"),
        TEACHERS["biology"][2],
        BIOLOGY,
        ("细胞与人体基础巩固", "植物与生态阶段练习", "本周生物练习"),
    ),
    Subject(
        "物理",
        "PHY-DEMO",
        demo_id("course-physics"),
        TEACHERS["physics"][2],
        PHYSICS,
        ("测量与运动基础巩固", "密度与力学阶段练习", "本周物理练习"),
    ),
)


def cohorts() -> tuple[list[UUID], list[UUID]]:
    first = [UUID(row["id"]) for row in load_demo_data()["students"]]
    first.remove(STUDENT_ID)
    first.insert(0, STUDENT_ID)
    second = [demo_id(f"student-{index}") for index in range(1, 16)]
    return first, second


def target_classes(subject: str) -> tuple[UUID, UUID]:
    return (
        CLASS_ID if subject == "数学" else demo_id(f"class-{subject}-1"),
        demo_id(f"class-{subject}-2"),
    )


async def ensure(session: AsyncSession, model: type[Model], identity: Any, **fields: Any) -> Model:
    existing = await session.get(model, identity)
    if existing is None:
        existing = model(**fields)
        session.add(existing)
        await session.flush()
    return existing


async def prepare_accounts(session: AsyncSession, enrolled_at: datetime) -> None:
    first, second = cohorts()
    for existing in (*first, ADMIN_ID, TEACHER_ID):
        if await session.get(User, existing) is None:
            raise ValueError("The copied database is missing the standard demonstration accounts.")
    for index, (user_id, name) in enumerate(zip(second, STUDENT_NAMES, strict=True), 1):
        await ensure(
            session,
            User,
            user_id,
            id=user_id,
            username=f"classroom_student_{index:02}",
            display_name=name,
            password_hash=DEMO_PASSWORD_HASH,
            created_at=enrolled_at,
        )
        await ensure(session, UserRole, (user_id, "student"), user_id=user_id, role="student")
    for username, name, user_id in TEACHERS.values():
        await ensure(
            session,
            User,
            user_id,
            id=user_id,
            username=username,
            display_name=name,
            password_hash=DEMO_PASSWORD_HASH,
            created_at=enrolled_at,
        )
        await ensure(session, UserRole, (user_id, "teacher"), user_id=user_id, role="teacher")


async def prepare_rosters(  # pylint: disable=too-many-locals
    session: AsyncSession, enrolled_at: datetime
) -> None:
    first, second = cohorts()
    await prepare_accounts(session, enrolled_at)
    for subject, code, course_id, teacher_id, _, _ in SUBJECTS:
        course = await ensure(
            session,
            Course,
            course_id,
            id=course_id,
            code=code,
            name=f"八年级{subject}（演示）",
            owner_id=teacher_id,
            semester="2026 秋季",
            created_at=enrolled_at,
        )
        course.name = f"八年级{subject}（演示）"
        course.semester = "2026 秋季"
        course.created_at = min(course.created_at, enrolled_at)
        for group, (class_id, students) in enumerate(
            zip(target_classes(subject), (first, second), strict=True), 1
        ):
            name = f"{subject}{group}班"
            roster = await ensure(
                session,
                ClassGroup,
                class_id,
                id=class_id,
                course_id=course_id,
                name=name,
                teacher_id=teacher_id,
                created_at=enrolled_at,
            )
            if roster.course_id != course_id:
                raise ValueError(f"Conflicting course for {name}")
            roster.name = name
            roster.teacher_id = teacher_id
            roster.created_at = min(roster.created_at, enrolled_at)
            teachers = [teacher_id]
            if name == "物理2班":
                teachers.append(TEACHERS["assistant"][2])
            for teacher in teachers:
                await ensure(
                    session,
                    ClassTeacher,
                    (class_id, teacher),
                    class_id=class_id,
                    teacher_id=teacher,
                    created_by=ADMIN_ID,
                    created_at=enrolled_at,
                )
            for student in students:
                member = await ensure(
                    session,
                    ClassMember,
                    (class_id, student),
                    class_id=class_id,
                    user_id=student,
                    joined_at=enrolled_at,
                )
                member.joined_at = min(member.joined_at, enrolled_at)
                account = await session.get(User, student)
                if account is not None and account.created_at > enrolled_at:
                    account.created_at = enrolled_at
            if class_id != CLASS_ID:
                invite = f"DE{['数学', '生物', '物理'].index(subject) + 1}{group}KT"
                await ensure(
                    session,
                    InviteCode,
                    invite,
                    code=invite,
                    class_id=class_id,
                    expires_at=datetime.now(UTC) + timedelta(days=90),
                    created_at=enrolled_at,
                )
    seed_teacher_membership = await session.get(ClassMember, (CLASS_ID, TEACHER_ID))
    if seed_teacher_membership is not None:
        await session.delete(seed_teacher_membership)
    await session.commit()


def question_payload(item: tuple[str | bool, ...], code: str) -> dict[str, Any]:
    stem, answer = item[0], item[1]
    if not isinstance(stem, str):
        raise ValueError(f"{code} 缺少有效题干。")
    choices: dict[str, list[str]] | None
    standard: dict[str, Any]
    if isinstance(answer, str) and len(item) == 4:
        options = [str(choice) for choice in item[1:]]
        random.Random(code).shuffle(options)
        kind, choices, standard = "single_choice", {"choices": options}, {"choice": answer}
    elif isinstance(answer, bool):
        kind, choices, standard = "true_false", None, {"answer": answer}
    else:
        kind, choices, standard = "fill_blank", None, {"text": answer}
    return {"stem": stem, "question_type": kind, "options": choices, "correct_answer": standard}


async def prepare_questions(session: AsyncSession) -> None:
    for _, code, course_id, _, topics, _ in SUBJECTS:
        for topic_index, topic in enumerate(topics, 1):
            title = topic[0]
            point_id = demo_id(f"{code}-topic-{topic_index}")
            await ensure(
                session,
                KnowledgePoint,
                point_id,
                id=point_id,
                course_id=course_id,
                code=f"K{topic_index:02}",
                name=title,
                description=f"八年级课堂练习 · {title}",
                sort_order=topic_index,
            )
            if topic_index in (2, 3):
                prior_id = demo_id(f"{code}-topic-{topic_index - 1}")
                await ensure(
                    session,
                    KnowledgePointPrerequisite,
                    (course_id, point_id, prior_id),
                    course_id=course_id,
                    knowledge_point_id=point_id,
                    prerequisite_id=prior_id,
                )
            items = (topic[1], topic[2], topic[3], topic[4])
            for item_index, item in enumerate(items, 1):
                item_code = f"{code}-{topic_index:02}-{item_index:02}"
                if await session.scalar(
                    select(Question.id).where(
                        Question.course_id == course_id, Question.code == item_code
                    )
                ):
                    continue
                await create_question_with_version(
                    session,
                    course_id=course_id,
                    knowledge_point_id=point_id,
                    code=item_code,
                    difficulty=1 + (topic_index + item_index) % 4,
                    created_by=ADMIN_ID,
                    status_="published",
                    **question_payload(item, item_code),
                )
    await session.commit()


async def papers_for_subject(
    session: AsyncSession, subject: Subject, anchor: datetime
) -> list[Publication]:
    active_title = "[模拟] " + subject.titles[-1]
    existing_active = await session.scalar(
        select(Publication).where(
            Publication.course_id == subject.course_id, Publication.title == active_title
        )
    )
    if existing_active is not None:
        anchor = existing_active.published_at
    questions = [
        row
        for row in await session.scalars(
            select(Question).where(Question.course_id == subject.course_id).order_by(Question.code)
        )
        if not reasons_for_question(row)
    ]
    if len(questions) < 12:
        raise ValueError(f"{subject.name}需要至少 12 道可发布题。")
    active_papers = []
    for slot, title in enumerate((*subject.titles, "下周分层练习"), 1):
        title = "[模拟] " + title
        draft = await session.scalar(
            select(TestDraft).where(
                TestDraft.course_id == subject.course_id, TestDraft.title == title
            )
        )
        if draft is None:
            chosen = random.Random(f"{subject.name}-{slot}").sample(questions, 10)
            saved = await test_drafts.create_draft(
                session,
                course_id=subject.course_id,
                owner_id=subject.teacher_id,
                title=title,
                quota_spec=None,
                actor_roles=["teacher"],
                items=[
                    {
                        "source_question_id": q.id,
                        "expected_content_hash": current_hash(q),
                        "score": Decimal("10.00"),
                    }
                    for q in chosen
                ],
            )
            draft = await session.get(TestDraft, saved["id"])
            assert draft is not None
        if slot == 4:
            continue
        publication = await session.scalar(
            select(Publication).where(Publication.draft_id == draft.id)
        )
        if publication is None:
            saved = await publications.publish(
                session,
                draft_id=draft.id,
                expected_revision=draft.revision,
                class_ids=list(target_classes(subject.name)),
                publisher_id=subject.teacher_id,
                actor_roles=["teacher"],
            )
            publication = await session.get(Publication, saved["id"])
            assert publication is not None
            publication.published_at = anchor - timedelta(days={1: 9, 2: 4, 3: 0}[slot])
            await session.execute(
                update(PublicationItem)
                .where(PublicationItem.publication_id == publication.id)
                .values(created_at=publication.published_at)
            )
            await session.execute(
                update(AuditLog)
                .where(
                    AuditLog.action == "publication.create",
                    AuditLog.object_id == str(publication.id),
                )
                .values(created_at=publication.published_at)
            )
            await session.commit()
        active_papers.append(publication)
    return active_papers


def wrong_answer(item: PublicationItem) -> dict[str, Any]:
    standard = item.correct_answer
    kind = item.question_type
    if kind in ("single_choice", "multiple_choice"):
        if item.options is None:
            raise ValueError("发布快照缺少选择题选项。")
        choices = item.options["choices"]
        if kind == "single_choice":
            return {"choice": next(choice for choice in choices if choice != standard["choice"])}
        other = [choice for choice in choices if choice not in standard["choices"]]
        return {"choices": other[:1] or standard["choices"][:-1] or [choices[-1]]}
    if kind == "true_false":
        return {"answer": not standard["answer"]}
    try:
        answer = str(Decimal(standard["text"]) + 1)
    except InvalidOperation:
        answer = "待复习"
    return {"text": answer}


def simulate_answers(
    items: list[PublicationItem],
    seed: str,
    slot: int,
    group: int,
    user_id: UUID,
) -> list[SubmittedAnswer]:
    rng = random.Random(seed)
    correct_count = min(10, max(4, rng.randint(5, 9) + (slot if group == 0 else -int(slot == 0))))
    if user_id == STUDENT_ID:
        correct_count = (5, 7, 8)[slot]
    correct_indexes = set(rng.sample(range(len(items)), correct_count))
    answers = []
    for index, item in enumerate(items):
        answer: dict[str, Any] | None
        if index in correct_indexes:
            answer = item.correct_answer
        else:
            answer = None if rng.random() < 0.18 else wrong_answer(item)
        answers.append(SubmittedAnswer(item.id, answer))
    return answers


async def record_demo_attempt(
    session: AsyncSession,
    *,
    publication_id: UUID,
    user_id: UUID,
    key: str,
    submitted_at: datetime,
    answers: list[SubmittedAnswer],
) -> None:
    if await session.scalar(
        select(OfficialAttempt.id).where(
            OfficialAttempt.user_id == user_id,
            OfficialAttempt.publication_id == publication_id,
        )
    ):
        return
    result, _ = await official_attempts.submit(
        session,
        user_id=user_id,
        publication_id=publication_id,
        idempotency_key=key,
        answers=answers,
    )
    attempt = await session.get(OfficialAttempt, result["attempt_id"])
    assert attempt is not None
    attempt.submitted_at = submitted_at
    await session.execute(
        update(OfficialWrongQuestion)
        .where(
            OfficialWrongQuestion.source_attempt_item_id.in_(
                select(OfficialAttemptItem.id).where(OfficialAttemptItem.attempt_id == attempt.id)
            )
        )
        .values(wrong_at=submitted_at)
    )
    await session.commit()


async def submit_papers(
    session: AsyncSession, subject: str, active_papers: list[Publication], now: datetime
) -> None:
    students = cohorts()
    for slot, paper in enumerate(active_papers):
        items = list(
            await session.scalars(
                select(PublicationItem)
                .where(PublicationItem.publication_id == paper.id)
                .order_by(PublicationItem.position)
            )
        )
        chosen = [
            (group, position, user_id)
            for group, (cohort, limit) in enumerate(
                zip(students, SUBMISSIONS_PER_CLASS[slot], strict=True)
            )
            for position, user_id in enumerate(cohort[:limit])
        ]
        key = f"classroom-demo:{subject}:{slot + 1}"
        span = min(timedelta(hours=4), max(timedelta(), now - paper.published_at))
        for order, (group, student_index, user_id) in enumerate(chosen, 1):
            await record_demo_attempt(
                session,
                publication_id=paper.id,
                user_id=user_id,
                key=key,
                submitted_at=paper.published_at + span * (order / (len(chosen) + 1)),
                answers=simulate_answers(
                    items, f"{key}:{student_index}:{group}", slot, group, user_id
                ),
            )


def correction_parts(item: PublicationItem) -> list[str]:
    answer = item.correct_answer
    if item.question_type == "multiple_choice":
        return answer["choices"]
    if item.question_type == "true_false":
        return ["true" if answer["answer"] else "false"]
    return [answer.get("choice") or answer["text"]]


async def seed_corrections(session: AsyncSession) -> None:
    first, second = cohorts()
    for student_id in (first[0], first[3], first[4], second[0], second[1], second[3]):
        student = await session.get(User, student_id)
        assert student is not None
        actor = CurrentUser(student.id, student.username, ["student"])
        for index, (_, _, course_id, _, _, _) in enumerate(SUBJECTS):
            rows = (
                await session.execute(
                    select(OfficialWrongQuestion, PublicationItem)
                    .join(Question, Question.id == OfficialWrongQuestion.question_id)
                    .join(
                        OfficialAttemptItem,
                        OfficialAttemptItem.id == OfficialWrongQuestion.source_attempt_item_id,
                    )
                    .join(
                        PublicationItem,
                        PublicationItem.id == OfficialAttemptItem.publication_item_id,
                    )
                    .where(
                        OfficialWrongQuestion.user_id == student_id, Question.course_id == course_id
                    )
                    .order_by(OfficialWrongQuestion.question_id)
                    .limit(3)
                )
            ).all()
            for position, (row, item) in enumerate(rows):
                if position < 2 and row.cause is None:
                    await wrong_book.set_cause(
                        session, actor, row.id, ("calculation", "reading", "unmastered")[index]
                    )
                    await session.commit()
                if position == 0 and row.status == "open":
                    await wrong_book.retry(
                        session, actor, row.id, "classroom-demo:correction", correction_parts(item)
                    )
                    await session.commit()


async def review_and_archive(session: AsyncSession) -> None:
    request_specs = (
        (SUBJECTS[0], "DEMO-REVIEW-MATH", "2x + 6 = 14，x 等于多少？只填数字。", "4", "pending"),
        (
            SUBJECTS[1],
            "DEMO-REVIEW-BIO",
            "能在光合作用中吸收光能的主要色素叫什么？",
            "叶绿素",
            "approved",
        ),
        (
            SUBJECTS[2],
            "DEMO-REVIEW-PHY",
            "压强的国际单位是什么？填写中文名称。",
            "帕斯卡",
            "rejected",
        ),
    )
    for (_, _, course_id, teacher_id, _, _), code, stem, answer, status in request_specs:
        existing = await session.scalar(
            select(QuestionChangeRequest).where(
                QuestionChangeRequest.course_id == course_id,
                QuestionChangeRequest.payload["code"].as_string() == code,
            )
        )
        if existing is None:
            point_id = await session.scalar(
                select(KnowledgePoint.id)
                .where(
                    KnowledgePoint.course_id == course_id,
                )
                .order_by(KnowledgePoint.code)
                .limit(1)
            )
            created = await question_requests.create_request(
                session,
                course_id=course_id,
                requester_id=teacher_id,
                request_type="create",
                payload={
                    "knowledge_point_id": str(point_id),
                    "code": code,
                    "question_type": "fill_blank",
                    "stem": stem,
                    "correct_answer": {"text": answer},
                    "difficulty": 2,
                },
            )
            existing = await session.get(QuestionChangeRequest, UUID(str(created["id"])))
            assert existing is not None
        if existing.status == "pending" and status == "approved":
            await question_requests.approve_request(
                session, request_id=existing.id, reviewer_id=ADMIN_ID
            )
        if existing.status == "pending" and status == "rejected":
            await question_requests.reject_request(
                session,
                request_id=existing.id,
                reviewer_id=ADMIN_ID,
                reason="与现有压强单位题重复，建议补一题计算应用。",
            )
    if (
        await session.scalar(
            select(LearningArchive.id).where(LearningArchive.class_id == CLASS_ID).limit(1)
        )
        is None
    ):
        teacher = CurrentUser(TEACHER_ID, "teacher_demo", ["teacher"])
        archive = await learning_archive.export_class(session, teacher, CLASS_ID)
        await learning_archive.import_class(session, teacher, CLASS_ID, archive)
        await session.commit()


def demo_url() -> URL:
    settings = get_settings()
    url = make_url(settings.database_url)
    if settings.environment not in ("development", "test", "testing"):
        raise ValueError("演示脚本只用于开发或测试环境。")
    if url.host not in ("127.0.0.1", "localhost", "db") or url.drivername != "postgresql+asyncpg":
        raise ValueError("请配置本机或 Compose 内的 PostgreSQL 连接。")
    return url.set(database=DEMO_DATABASE)


def migrate_demo(url: URL) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
        cwd=REPO_ROOT,
        env={**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)},
        check=True,
    )


async def generate(session: AsyncSession, bootstrap: bool) -> None:
    if bootstrap:
        await bootstrap_baseline(session)
        await seed_extended(session, apply=True)
        await session.commit()
    if await session.get(Course, COURSE_ID) is None:
        raise ValueError("演示库缺少基础数据，请使用 --apply --bootstrap。")
    now = datetime.now(UTC)
    midnight = datetime.combine(now.astimezone(SHANGHAI).date(), time.min, SHANGHAI).astimezone(UTC)
    anchor = max(now - timedelta(hours=2), midnight)
    await prepare_rosters(session, anchor - timedelta(days=13))
    await prepare_questions(session)
    for subject in SUBJECTS:
        papers = await papers_for_subject(session, subject, anchor)
        await submit_papers(session, subject.name, papers, now)
    await seed_corrections(session)
    await review_and_archive(session)


async def counts(session: AsyncSession) -> dict[str, int]:
    totals = {}
    for label, model in (
        ("courses", Course),
        ("classes", ClassGroup),
        ("drafts_total", TestDraft),
        ("publications", Publication),
        ("formal_attempts", OfficialAttempt),
        ("mastery_snapshots", OfficialMasterySnapshot),
        ("wrong_questions", OfficialWrongQuestion),
        ("corrections", WrongQuestionRetry),
        ("archives", LearningArchive),
    ):
        totals[label] = await session.scalar(select(count()).select_from(model)) or 0
    return totals


async def run(apply: bool, bootstrap: bool) -> dict[str, Any]:
    url = demo_url()
    engine = create_async_engine(url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.connect() as connection, sessions() as session:
            if await connection.scalar(text("SELECT current_database()")) != DEMO_DATABASE:
                raise ValueError("实际连接库不是独立的六班演示库。")
            await connection.rollback()
            if apply and not await connection.scalar(text("SELECT pg_try_advisory_lock(50128, 6)")):
                raise ValueError("六班初始化已在运行，请等待前一次执行结束。")
            await connection.rollback()
            if bootstrap:
                await asyncio.to_thread(migrate_demo, url)
            ready = bool(await session.scalar(text("SELECT to_regclass('public.alembic_version')")))
            if apply and not ready:
                raise ValueError("演示库还没有迁移，请使用 --apply --bootstrap。")
            if apply:
                await generate(session, bootstrap)
            return {
                "database": DEMO_DATABASE,
                "applied": apply,
                "schema_ready": ready,
                "scenario": {
                    "courses": 3,
                    "classes": 6,
                    "students": 30,
                    "teachers": 4,
                    "publications": 9,
                },
                "totals": await counts(session) if ready else {},
            }
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply", action="store_true", help="Write the six-class scenario to the demo database"
    )
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="Apply migrations and initialize an empty demo database",
    )
    args = parser.parse_args()
    if not args.apply and args.bootstrap:
        parser.error("初始化演示数据库时，请同时传入 --apply。")
    try:
        result = asyncio.run(run(apply=args.apply, bootstrap=args.bootstrap))
    except ValueError as exc:
        parser.exit(1, f"演示数据生成失败：{exc}\n")
    except (SQLAlchemyError, subprocess.CalledProcessError):
        parser.exit(1, "演示数据生成失败，请检查本机 PostgreSQL、迁移日志与目标演示库。\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))


if __name__ == "__main__":
    main()
