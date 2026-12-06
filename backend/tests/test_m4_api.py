"""M4 official submission, result, and tracking integration through the HTTP routes."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI, Header, HTTPException
from pytest_asyncio import fixture
from sqlalchemy import delete, event, func, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ktrack.api.v1 import router
from ktrack.core.security import CurrentUser, get_current_user
from ktrack.db import Base, get_session
from ktrack.db.learning_models import LearningArchive, OfficialWrongQuestion, WrongQuestionRetry
from ktrack.db.m4_models import (
    BKTEvent,
    BKTParameterVersion,
    OfficialAttempt,
    OfficialAttemptItem,
    OfficialMasterySnapshot,
)
from ktrack.db.models import (
    AuditLog,
    ClassGroup,
    ClassMember,
    ClassTeacher,
    Course,
    KnowledgePoint,
    Publication,
    PublicationItem,
    PublicationTarget,
    Question,
    User,
)
from ktrack.db.models import TestDraft as Draft
from ktrack.db.seed import (
    ADMIN_ID,
    CLASS_ID,
    COURSE_ID,
    KNOWLEDGE_POINT_ROWS,
    STUDENT_ID,
    TEACHER_ID,
    seed_database,
)
from ktrack.engine.bkt import BKTParams
from ktrack.engine.tracking import advance_mastery
from ktrack.services import deepseek, official_attempts

API = "/api/v1"
STUDENT = {"Authorization": "Bearer student"}
TEACHER = {"Authorization": "Bearer teacher"}
ADMIN = {"Authorization": "Bearer admin"}
OTHER_STUDENT = {"Authorization": "Bearer other-student"}
OTHER_STUDENT_ID = UUID("10000000-0000-0000-0000-000000000099")


@dataclass(frozen=True)
class M4Fixture:
    client: httpx.AsyncClient
    sessions: async_sessionmaker[AsyncSession]
    publication_id: UUID
    other_publication_id: UUID
    item_ids: tuple[UUID, UUID]
    second_class_id: UUID


async def _publish(
    session: AsyncSession, *, version_no: int, class_ids: tuple[UUID, UUID]
) -> tuple[UUID, tuple[UUID, UUID]]:
    draft = Draft(
        id=uuid4(), course_id=COURSE_ID, owner_id=TEACHER_ID, title="期中卷", status="published"
    )
    session.add(draft)
    await session.flush()
    publication = Publication(
        id=uuid4(),
        course_id=COURSE_ID,
        draft_id=draft.id,
        publisher_id=TEACHER_ID,
        title=draft.title,
        version_no=version_no,
        question_count=2,
        total_score=Decimal("10.00"),
        grading_version="g1",
        content_hash="0" * 64,
    )
    session.add(publication)
    await session.flush()
    session.add_all(
        [
            PublicationTarget(publication_id=publication.id, class_id=class_id)
            for class_id in class_ids
        ]
    )
    questions = (
        await session.scalars(select(Question).where(Question.course_id == COURSE_ID).limit(2))
    ).all()
    assert len(questions) == 2
    item_ids = (uuid4(), uuid4())
    for position, (item_id, question) in enumerate(zip(item_ids, questions, strict=True), start=1):
        session.add(
            PublicationItem(
                id=item_id,
                publication_id=publication.id,
                position=position,
                source_question_id=question.id,
                source_content_hash="1" * 64,
                knowledge_point_id=question.knowledge_point_id,
                question_type="single_choice",
                stem=f"快照题目 {position}",
                options={"choices": ["A", "B"]},
                correct_answer={"choice": "A"},
                difficulty=2,
                score=Decimal("5.00"),
            )
        )
    return publication.id, item_ids


@fixture
async def m4() -> AsyncIterator[M4Fixture]:
    pg_url = os.environ.get("KTRACK_LEARNING_PG_URL")
    schema = f"learning_test_{uuid4().hex}"
    if pg_url:
        if not (make_url(pg_url).database or "").endswith("_test"):
            raise RuntimeError("KTRACK_LEARNING_PG_URL must use an isolated *_test database")
        engine = create_async_engine(
            pg_url, connect_args={"server_settings": {"search_path": schema}}
        )
        async with engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    else:
        engine = create_async_engine("sqlite+aiosqlite://")

    def _enable_foreign_keys(connection, _record) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    if not pg_url:
        event.listen(engine.sync_engine, "connect", _enable_foreign_keys)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            await seed_database(session)
            session.add(
                User(
                    id=OTHER_STUDENT_ID,
                    username="other_test_student",
                    password_hash="unused",
                    display_name="其他学生",
                )
            )
            second_class_id = uuid4()
            session.add(
                ClassGroup(
                    id=second_class_id, course_id=COURSE_ID, teacher_id=TEACHER_ID, name="演示 2 班"
                )
            )
            await session.flush()
            session.add_all(
                [
                    ClassTeacher(
                        class_id=second_class_id, teacher_id=TEACHER_ID, created_by=ADMIN_ID
                    ),
                    ClassMember(class_id=second_class_id, user_id=STUDENT_ID),
                ]
            )
            targets = CLASS_ID, second_class_id
            publication_id, item_ids = await _publish(session, version_no=1, class_ids=targets)
            other_id, _ = await _publish(session, version_no=2, class_ids=targets)
            await session.commit()

        async def _session() -> AsyncIterator[AsyncSession]:
            async with sessions() as session:
                yield session

        async def _actor(authorization: str | None = Header(default=None)) -> CurrentUser:
            actors = {
                "Bearer student": CurrentUser(STUDENT_ID, "student_demo", ["student"]),
                "Bearer teacher": CurrentUser(TEACHER_ID, "teacher_demo", ["teacher"]),
                "Bearer admin": CurrentUser(ADMIN_ID, "admin_demo", ["admin"]),
                "Bearer other-student": CurrentUser(
                    OTHER_STUDENT_ID, "other_test_student", ["student"]
                ),
            }
            if authorization is None or authorization not in actors:
                raise HTTPException(401, "missing bearer token")
            return actors[authorization]

        app = FastAPI()
        app.include_router(router, prefix=API)
        app.dependency_overrides[get_session] = _session
        app.dependency_overrides[get_current_user] = _actor
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            yield M4Fixture(client, sessions, publication_id, other_id, item_ids, second_class_id)
    finally:
        if pg_url:
            async with engine.begin() as connection:
                await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()


def _assert_error(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


async def test_timetable_scope_and_slot_conflicts(m4: M4Fixture) -> None:
    client = m4.client
    async with m4.sessions() as session:
        course = await session.get(Course, COURSE_ID)
        assert course is not None
        semester = course.semester
    room_ids = []
    for name, group, students in (
        ("1 班", CLASS_ID, [str(STUDENT_ID)]),
        ("2 班", m4.second_class_id, []),
    ):
        room = await client.post(
            f"{API}/admin/homerooms", headers=ADMIN, json={"name": name, "semester": semester}
        )
        assert room.status_code == 201, room.text
        room_id = room.json()["id"]
        room_ids.append(room_id)
        roster = await client.put(
            f"{API}/admin/homerooms/{room_id}/roster",
            headers=ADMIN,
            json={"class_ids": [str(group)], "student_ids": students},
        )
        assert roster.status_code == 204, roster.text
    first, second = room_ids
    teacher_ids = [str(TEACHER_ID)]
    for period in (1, 4):
        saved = await client.put(
            f"{API}/admin/homerooms/{first}/timetable/2/{period}",
            headers=ADMIN,
            json={"class_id": str(CLASS_ID), "teacher_ids": teacher_ids},
        )
        assert saved.status_code == 204, saved.text
    collision = await client.put(
        f"{API}/admin/homerooms/{second}/timetable/2/1",
        headers=ADMIN,
        json={"class_id": str(m4.second_class_id), "teacher_ids": teacher_ids},
    )
    _assert_error(collision, 409, "teacher_conflict")
    mine = await client.get(f"{API}/homerooms", headers=STUDENT)
    assert [room["id"] for room in mine.json()] == [first]
    _assert_error(
        await client.get(f"{API}/homerooms/{second}/timetable", headers=STUDENT), 403, "forbidden"
    )
    teacher = await client.get(f"{API}/teacher/timetable", headers=TEACHER)
    assert [(row["weekday"], row["period"]) for row in teacher.json()] == [(2, 1), (2, 4)]


async def test_assistant_exam_lifetime_and_teacher_scope(
    m4: M4Fixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = m4.client
    first_paper = f"{API}/student/publications/{m4.publication_id}"
    second_paper = f"{API}/student/publications/{m4.other_publication_id}"
    state = f"{API}/student/assistant/state"
    student_ai = f"{API}/student/assistant"
    teacher_ai = f"{API}/teacher/assistant"
    sent: list[tuple[str, dict[str, Any]]] = []

    async def provider(task: str, evidence: dict[str, Any]) -> deepseek.AssistantAnswer:
        sent.append((task, evidence))
        return deepseek.AssistantAnswer(supported=True, answer="学情建议")

    monkeypatch.setattr(deepseek, "answer", provider)
    examples = await client.get(f"{student_ai}/examples", headers=STUDENT)
    candidate = examples.json()[0]["id"]
    async with m4.sessions() as session:
        reserved = str(
            await session.scalar(
                select(PublicationItem.source_question_id).where(
                    PublicationItem.id == m4.item_ids[0]
                )
            )
        )
    assert reserved not in {item["id"] for item in examples.json()}
    _assert_error(
        await client.post(
            student_ai, headers=STUDENT, json={"intent": "example", "item_id": reserved}
        ),
        403,
        "forbidden",
    )
    assert (await client.get(first_paper, headers=STUDENT)).status_code == 200
    assert (await client.get(first_paper, headers=STUDENT)).status_code == 200
    assert (await client.get(second_paper, headers=STUDENT)).status_code == 200
    assert (await client.get(state, headers=STUDENT)).json()["blocked"]
    _assert_error(
        await client.post(
            student_ai, headers=STUDENT, json={"intent": "example", "item_id": candidate}
        ),
        409,
        "official_practice_active",
    )
    assert not sent
    await _learning_submission(m4)
    assert (await client.get(state, headers=STUDENT)).json()["blocked"]
    teacher_result = await client.post(
        teacher_ai,
        headers=TEACHER,
        json={
            "class_id": str(CLASS_ID),
            "student_id": str(STUDENT_ID),
            "question": "近期学情怎样？",
        },
    )
    assert teacher_result.status_code == 200, teacher_result.text
    assert sent[-1][1]["正式提交次数"] == 1
    assert str(STUDENT_ID) not in str(sent[-1])
    _assert_error(
        await client.post(
            teacher_ai,
            headers=TEACHER,
            json={
                "class_id": str(CLASS_ID),
                "student_id": str(OTHER_STUDENT_ID),
                "question": "学情怎样？",
            },
        ),
        403,
        "forbidden",
    )
    end = f"{API}/publications/{m4.other_publication_id}/end"
    _assert_error(await client.post(end, headers=STUDENT), 403, "forbidden")
    assert (await client.post(end, headers=TEACHER)).status_code == 200
    assert not (await client.get(state, headers=STUDENT)).json()["blocked"]
    assert not (await client.get(second_paper, headers=STUDENT)).json()["can_submit"]
    assert not (await client.get(state, headers=STUDENT)).json()["blocked"]
    _assert_error(
        await client.post(
            f"{API}/attempts",
            headers=STUDENT,
            json={
                "publication_id": str(m4.other_publication_id),
                "idempotency_key": "closed",
                "answers": [],
            },
        ),
        409,
        "publication_ended",
    )
    assert (
        await client.post(student_ai, headers=STUDENT, json={"intent": "mastery"})
    ).status_code == 200


async def test_assistant_examples_choose_one_available_question_per_knowledge_point(
    m4: M4Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_course_id, other_class_id = uuid4(), uuid4()
    math_point_id, biology_point_id = uuid4(), uuid4()
    math_example_id, biology_example_id, harder_id, later_id = (uuid4() for _ in range(4))
    async with m4.sessions() as session:
        session.add(
            Course(
                id=other_course_id,
                code="BIO-EXAMPLES",
                name="生物",
                semester="2026 秋季",
                owner_id=TEACHER_ID,
            )
        )
        await session.flush()
        session.add(
            ClassGroup(
                id=other_class_id, course_id=other_course_id, teacher_id=TEACHER_ID, name="生物班"
            )
        )
        session.add_all(
            [
                KnowledgePoint(id=point_id, course_id=course_id, code="EXAMPLE", name="综合应用")
                for point_id, course_id in (
                    (math_point_id, COURSE_ID),
                    (biology_point_id, other_course_id),
                )
            ]
        )
        await session.flush()
        session.add(ClassMember(class_id=other_class_id, user_id=STUDENT_ID))
        for item_id, course_id, point_id, code, difficulty in (
            (harder_id, COURSE_ID, math_point_id, "EXAMPLE-01", 2),
            (math_example_id, COURSE_ID, math_point_id, "EXAMPLE-02", 1),
            (later_id, COURSE_ID, math_point_id, "EXAMPLE-03", 1),
            (biology_example_id, other_course_id, biology_point_id, "EXAMPLE-01", 1),
        ):
            session.add(
                Question(
                    id=item_id,
                    course_id=course_id,
                    knowledge_point_id=point_id,
                    created_by=TEACHER_ID,
                    code=code,
                    question_type="true_false",
                    stem=f"代表题验证 {code}",
                    correct_answer={"answer": True},
                    difficulty=difficulty,
                    status="published",
                )
            )
        await session.commit()

    async def provider(_task: str, _evidence: dict[str, Any]) -> deepseek.AssistantAnswer:
        return deepseek.AssistantAnswer(supported=True, answer="例题讲解")

    monkeypatch.setattr(deepseek, "answer", provider)
    path = f"{API}/student/assistant"
    filtered = await m4.client.get(
        f"{path}/examples", headers=STUDENT, params={"keyword": "综合应用"}
    )
    assert filtered.status_code == 200, filtered.text
    rows = filtered.json()
    assert len(rows) == 2
    assert {row["course_id"]: row["id"] for row in rows} == {
        str(COURSE_ID): str(math_example_id),
        str(other_course_id): str(biology_example_id),
    }
    assert all(row["knowledge_point_name"] == "综合应用" for row in rows)
    assert (
        next(row for row in rows if row["id"] == str(biology_example_id))["course_name"] == "生物"
    )
    for question_id, expected_status in ((math_example_id, 200), (harder_id, 403), (later_id, 403)):
        reply = await m4.client.post(
            path, headers=STUDENT, json={"intent": "example", "item_id": str(question_id)}
        )
        assert reply.status_code == expected_status, reply.text


async def test_assistant_discards_response_when_exam_started_while_waiting(
    m4: M4Fixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()
    proceed = asyncio.Event()

    async def provider(_task: str, _evidence: dict[str, Any]) -> deepseek.AssistantAnswer:
        started.set()
        await proceed.wait()
        return deepseek.AssistantAnswer(supported=True, answer="不可返回的回答")

    monkeypatch.setattr(deepseek, "answer", provider)
    await _learning_submission(m4)
    reply = asyncio.create_task(
        m4.client.post(
            f"{API}/student/assistant",
            headers=STUDENT,
            json={"intent": "review"},
        )
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        entered = await m4.client.get(
            f"{API}/student/publications/{m4.other_publication_id}", headers=STUDENT
        )
        assert entered.status_code == 200, entered.text
        ended = await m4.client.post(
            f"{API}/publications/{m4.other_publication_id}/end", headers=ADMIN
        )
        assert ended.status_code == 200, ended.text
    finally:
        proceed.set()
        response = await reply
    _assert_error(response, 409, "official_practice_active")


async def _learning_submission(m4: M4Fixture) -> dict:
    response = await m4.client.post(
        f"{API}/attempts",
        headers=STUDENT,
        json={
            "publication_id": str(m4.publication_id),
            "idempotency_key": "learning-test",
            "answers": [
                {"item_id": str(m4.item_ids[0]), "answer": {"choice": "B"}},
                {"item_id": str(m4.item_ids[1]), "answer": {"choice": "A"}},
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


async def test_m5_official_wrong_book_retry_and_tracing(m4: M4Fixture) -> None:
    await _learning_submission(m4)
    wrong = await m4.client.get(f"{API}/wrong-questions", headers=STUDENT)
    assert wrong.status_code == 200, wrong.text
    assert wrong.json()["total"] == 1
    item = wrong.json()["items"][0]
    assert item["status"] == "open" and "correct_answer" not in item["question"]
    teacher_list = await m4.client.get(
        f"{API}/students/{STUDENT_ID}/wrong-questions",
        headers=TEACHER,
        params={"class_id": CLASS_ID},
    )
    assert teacher_list.json()["items"] == [item]
    target = f"{API}/wrong-questions/{item['id']}"
    assert (
        await m4.client.put(f"{target}/cause", headers=OTHER_STUDENT, json={"cause": "calculation"})
    ).status_code == 403
    assert (
        await m4.client.put(f"{target}/cause", headers=TEACHER, json={"cause": "calculation"})
    ).json()["cause"] == "calculation"
    stats = await m4.client.get(f"{API}/students/{STUDENT_ID}/error-stats", headers=TEACHER)
    assert stats.json()["by_cause"] == [{"cause": "calculation", "count": 1, "ratio": 1.0}]
    async with m4.sessions() as session:
        await session.execute(
            update(PublicationItem)
            .where(PublicationItem.id == m4.item_ids[0])
            .values(explanation="发布时的解析")
        )
        await session.commit()
    explanation = await m4.client.post(f"{target}/explanation", headers=STUDENT)
    assert explanation.status_code == 200, explanation.text
    assert "计算" in explanation.json()["text"]
    assert explanation.json()["reference_explanation"] == "发布时的解析"
    assert (
        await m4.client.post(f"{target}/explanation", headers=STUDENT)
    ).json() == explanation.json()
    recommendations = await m4.client.get(f"{API}/recommend", headers=STUDENT)
    assert recommendations.status_code == 200, recommendations.text
    assert recommendations.json()
    assert all(row["question"]["id"] != item["question"]["id"] for row in recommendations.json())
    assert all("correct_answer" not in row["question"] for row in recommendations.json())
    assert (
        await m4.client.get(f"{API}/students/{STUDENT_ID}/recommend-next", headers=OTHER_STUDENT)
    ).status_code == 403

    payload = {"answer": ["A"], "idempotency_key": "correction-1"}
    retry = await m4.client.post(f"{target}/retry", headers=STUDENT, json=payload)
    assert retry.status_code == 200, retry.text
    assert retry.json()["is_correct"]
    assert retry.json()["mastery_change"]["after"] > retry.json()["mastery_change"]["before"]
    assert (
        await m4.client.post(f"{target}/retry", headers=STUDENT, json=payload)
    ).json() == retry.json()
    _assert_error(
        await m4.client.post(f"{target}/retry", headers=STUDENT, json={**payload, "answer": ["B"]}),
        409,
        "idempotency_conflict",
    )
    with_retry = await m4.client.get(
        f"{API}/knowledge-tracing/replay",
        headers=STUDENT,
        params={"course_id": str(COURSE_ID), "student_id": str(STUDENT_ID)},
    )
    assert with_retry.status_code == 200, with_retry.text
    assert (
        sum("retry_id" in entry for row in with_retry.json()["items"] for entry in row["events"])
        == 1
    )
    async with m4.sessions() as session:
        assert await session.scalar(select(OfficialWrongQuestion.status)) == "corrected"
        assert await session.scalar(select(func.count()).select_from(WrongQuestionRetry)) == 1
        assert await session.scalar(select(func.count()).select_from(OfficialAttempt)) == 1


async def test_class_detail_reads_are_scoped_to_current_teaching_grants(m4: M4Fixture) -> None:
    await _learning_submission(m4)
    base = f"{API}/classes/{CLASS_ID}"
    roster = await m4.client.get(f"{base}/members", headers=TEACHER)
    assert roster.status_code == 200, roster.text
    member = next(row for row in roster.json() if row["user_id"] == str(STUDENT_ID))
    table = await m4.client.get(f"{base}/mastery-table", headers=TEACHER)
    assert table.status_code == 200, table.text
    probabilities = [
        row["mastery"]
        for row in table.json()["cells"]
        if row["student_id"] == str(STUDENT_ID) and row["mastery"] is not None
    ]
    assert probabilities
    assert member["avg_mastery"] == pytest.approx(sum(probabilities) / len(probabilities))
    async with m4.sessions() as session:
        await session.execute(
            delete(ClassTeacher).where(
                ClassTeacher.class_id == m4.second_class_id, ClassTeacher.teacher_id == TEACHER_ID
            )
        )
        await session.commit()
    for endpoint in ("members", "invite-codes"):
        other_class = f"{API}/classes/{m4.second_class_id}/{endpoint}"
        assert (await m4.client.get(other_class, headers=TEACHER)).status_code == 403
        assert (await m4.client.get(other_class, headers=ADMIN)).status_code == 200
        assert (await m4.client.get(f"{base}/{endpoint}", headers=STUDENT)).status_code == 403
        assert (await m4.client.get(f"{base}/{endpoint}", headers=TEACHER)).status_code == 200


async def test_m6_class_analytics_and_csv_archive_round_trip(m4: M4Fixture) -> None:
    await _learning_submission(m4)
    base = f"{API}/classes/{CLASS_ID}"
    table = await m4.client.get(f"{base}/mastery-table", headers=TEACHER)
    assert table.status_code == 200, table.text
    assert any(cell["mastery"] is not None for cell in table.json()["cells"])
    grades = await m4.client.get(f"{base}/grade-summary", headers=TEACHER)
    assert grades.status_code == 200, grades.text
    assert grades.json()["average_score"] == 50
    assert grades.json()["pass_rate"] == 0
    curve = await m4.client.get(
        f"{API}/students/{STUDENT_ID}/learning-curve",
        headers=TEACHER,
        params={"class_id": CLASS_ID},
    )
    assert curve.status_code == 200, curve.text
    assert curve.json()["overall"]
    assert (await m4.client.get(f"{base}/mastery-table", headers=STUDENT)).status_code == 403
    stats = await m4.client.get(f"{API}/admin/stats", headers=ADMIN)
    assert stats.status_code == 200, stats.text
    assert stats.json()["attempt_count"] == stats.json()["active_today"] == 1
    assert 0 <= stats.json()["avg_mastery"] <= 1

    exported = await m4.client.get(
        f"{API}/export/class.csv", headers=TEACHER, params={"class_id": CLASS_ID}
    )
    assert exported.status_code == 200, exported.text
    csv_payload = {"class_id": str(CLASS_ID), "csv": exported.text}
    imported = await m4.client.post(f"{API}/import", json=csv_payload, headers=TEACHER)
    assert imported.status_code == 200, imported.text
    archive_id = imported.json()["id"]
    assert imported.json()["imported"] > 0
    repeated = await m4.client.post(f"{API}/import", json=csv_payload, headers=TEACHER)
    assert repeated.json()["id"] == archive_id and repeated.json()["imported"] == 0
    invalid = await m4.client.post(
        f"{API}/import", json={**csv_payload, "csv": exported.text + "bad,row\r\n"}, headers=TEACHER
    )
    _assert_error(invalid, 422, "invalid_csv")
    archives = await m4.client.get(f"{base}/learning-archives", headers=TEACHER)
    assert [entry["id"] for entry in archives.json()] == [archive_id]
    restored = await m4.client.get(f"{base}/learning-archives/{archive_id}.csv", headers=TEACHER)
    assert restored.content == exported.content
    assert (
        await m4.client.get(f"{base}/learning-archives/{archive_id}.csv", headers=OTHER_STUDENT)
    ).status_code == 403
    assert (await m4.client.get(f"{base}/grade-summary", headers=TEACHER)).json() == grades.json()
    assert (await m4.client.get(f"{base}/mastery-table", headers=TEACHER)).json() == table.json()
    async with m4.sessions() as session:
        assert await session.scalar(select(func.count()).select_from(LearningArchive)) == 1
        assert await session.scalar(select(func.count()).select_from(OfficialAttempt)) == 1
        assert await session.scalar(select(func.count()).select_from(BKTEvent)) == 2
        assert await session.scalar(select(AuditLog.action)) == "analytics.archive.import"


async def test_m4_submit_idempotency_is_user_wide_and_survives_leaving(m4: M4Fixture) -> None:
    endpoint = f"{API}/attempts"
    payload = {
        "publication_id": str(m4.publication_id),
        "idempotency_key": "submission-1",
        "answers": [{"item_id": str(m4.item_ids[0]), "answer": {"choice": "A"}}],
    }
    _assert_error(await m4.client.post(endpoint, json=payload), 401, "unauthorized")
    _assert_error(await m4.client.post(endpoint, json=payload, headers=TEACHER), 403, "forbidden")

    created = await m4.client.post(endpoint, json=payload, headers=STUDENT)
    assert created.status_code == 201, created.text
    result = created.json()
    assert result["total_score"] == "5.00"
    assert [item["status"] for item in result["items"]] == ["correct", "unanswered"]
    assert [item["score"] for item in result["items"]] == ["5.00", "0.00"]
    assert result["items"][1]["answer"] is None
    assert result["items"][1]["correct_answer"] == {"choice": "A"}
    assert result["items"][1]["explanation"] is None
    result_url = f"{endpoint}/{result['attempt_id']}"
    for headers in (TEACHER, ADMIN):
        allowed = await m4.client.get(result_url, headers=headers)
        assert allowed.status_code == 200, allowed.text
        assert allowed.json() == result
    _assert_error(await m4.client.get(result_url, headers=OTHER_STUDENT), 403, "forbidden")
    _assert_error(await m4.client.get(f"{endpoint}/{uuid4()}", headers=STUDENT), 403, "forbidden")

    changed = {**payload, "answers": [{"item_id": str(m4.item_ids[0]), "answer": {"choice": "B"}}]}
    _assert_error(
        await m4.client.post(endpoint, json=changed, headers=STUDENT), 409, "idempotency_conflict"
    )
    cross_publication = {**payload, "publication_id": str(m4.other_publication_id), "answers": []}
    _assert_error(
        await m4.client.post(endpoint, json=cross_publication, headers=STUDENT),
        409,
        "idempotency_conflict",
    )
    _assert_error(
        await m4.client.post(
            endpoint, json={**payload, "idempotency_key": "submission-2"}, headers=STUDENT
        ),
        409,
        "publication_already_submitted",
    )

    for class_id in (CLASS_ID, m4.second_class_id):
        scores = await m4.client.get(
            f"{API}/publications/{m4.publication_id}/results",
            params={"class_id": str(class_id)},
            headers=TEACHER,
        )
        assert scores.status_code == 200, scores.text
        assert scores.json()["total"] == 1
        assert scores.json()["items"][0]["attempt_id"] == result["attempt_id"]

    async with m4.sessions() as session:
        await session.execute(delete(ClassMember).where(ClassMember.user_id == STUDENT_ID))
        await session.commit()

    retry = {
        **payload,
        "answers": [{"item_id": str(m4.item_ids[1]), "answer": None}, *payload["answers"]],
    }
    replay = await m4.client.post(endpoint, json=retry, headers=STUDENT)
    assert replay.status_code == 200, replay.text
    assert replay.json() == result
    _assert_error(
        await m4.client.post(
            endpoint, json={**cross_publication, "idempotency_key": "submission-3"}, headers=STUDENT
        ),
        403,
        "forbidden",
    )
    own_result = await m4.client.get(result_url, headers=STUDENT)
    assert own_result.status_code == 200, own_result.text
    assert own_result.json() == result
    _assert_error(await m4.client.get(result_url, headers=TEACHER), 403, "forbidden")
    history = await m4.client.get(f"{API}/students/{STUDENT_ID}/attempts", headers=STUDENT)
    assert history.status_code == 200, history.text
    assert history.json() == {
        "items": [
            {
                **{key: value for key, value in result.items() if key != "items"},
                "max_score": "10.00",
                "question_count": 2,
                "correct_count": 1,
            }
        ],
        "total": 1,
        "page": 1,
        "page_size": 20,
    }
    async with m4.sessions() as session:
        assert len((await session.scalars(select(OfficialAttempt.id))).all()) == 1
        assert len((await session.scalars(select(BKTEvent.id))).all()) == 1


@pytest.mark.parametrize("correct_count", [0, 1, 2])
async def test_m4_history_counts_questions_not_weighted_scores(
    m4: M4Fixture, correct_count: int
) -> None:
    async with m4.sessions() as session:
        for item_id, score in zip(m4.item_ids, ("2.00", "8.00"), strict=True):
            await session.execute(
                update(PublicationItem)
                .where(PublicationItem.id == item_id)
                .values(score=Decimal(score))
            )
        await session.commit()
    submitted = await m4.client.post(
        f"{API}/attempts",
        headers=STUDENT,
        json={
            "publication_id": str(m4.publication_id),
            "idempotency_key": "history-counts",
            "answers": [
                {"item_id": str(item_id), "answer": {"choice": "A"}}
                for item_id in m4.item_ids[:correct_count]
            ],
        },
    )
    assert submitted.status_code == 201, submitted.text
    history = await m4.client.get(f"{API}/students/{STUDENT_ID}/attempts", headers=STUDENT)
    assert history.status_code == 200, history.text
    row = history.json()["items"][0]
    assert row["title"] == "期中卷"
    assert row["question_count"] == 2  # 漏答仍计入分母。
    assert row["correct_count"] == correct_count
    assert row["max_score"] == "10.00"
    assert row["total_score"] == ("0.00", "2.00", "10.00")[correct_count]
    assert '"correct_answer"' not in history.text and '"answer"' not in history.text
    result = await m4.client.get(
        f"{API}/attempts/{submitted.json()['attempt_id']}", headers=STUDENT
    )
    assert result.json() == submitted.json()  # 历史统计不改变正式结果契约。


async def test_m4_history_statistics_follow_pagination(m4: M4Fixture) -> None:
    expected = {}
    for index, publication_id in enumerate((m4.publication_id, m4.other_publication_id)):
        response = await m4.client.post(
            f"{API}/attempts",
            headers=STUDENT,
            json={
                "publication_id": str(publication_id),
                "idempotency_key": f"history-page-{index}",
                "answers": [],
            },
        )
        assert response.status_code == 201, response.text
        expected[response.json()["attempt_id"]] = str(publication_id)
    seen = set()
    for page in (1, 2, 3):
        response = await m4.client.get(
            f"{API}/students/{STUDENT_ID}/attempts",
            headers=STUDENT,
            params={"page": page, "page_size": 1},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["total"] == 2 and data["page_size"] == 1 and data["page"] == page
        assert len(data["items"]) == (1 if page < 3 else 0)
        for row in data["items"]:
            assert row["attempt_id"] not in seen
            seen.add(row["attempt_id"])
            assert row["publication_id"] == expected[row["attempt_id"]]
            assert (row["question_count"], row["correct_count"]) == (2, 0)
            assert (row["total_score"], row["max_score"]) == ("0.00", "10.00")
    assert seen == set(expected)


async def test_m4_blank_submission_retries_without_observations(m4: M4Fixture) -> None:
    payload = {"publication_id": str(m4.publication_id), "idempotency_key": "blank", "answers": []}
    endpoint = f"{API}/attempts"
    created = await m4.client.post(endpoint, json=payload, headers=STUDENT)
    assert created.status_code == 201, created.text
    retry = await m4.client.post(endpoint, json=payload, headers=STUDENT)
    assert retry.status_code == 200, retry.text
    assert retry.json() == created.json()
    assert retry.json()["total_score"] == "0.00"
    assert all(item["status"] == "unanswered" for item in retry.json()["items"])
    wrong = await m4.client.get(f"{API}/wrong-questions", headers=STUDENT)
    assert wrong.status_code == 200, wrong.text
    assert wrong.json()["total"] == 2
    assert all(row["mastery"] is None for row in wrong.json()["items"])
    async with m4.sessions() as session:
        assert not (await session.scalars(select(BKTEvent.id))).all()
        assert not (await session.scalars(select(BKTParameterVersion.id))).all()


async def test_m4_student_publications_show_the_real_saved_submission(m4: M4Fixture) -> None:
    path = f"{API}/student/publications"
    before = await m4.client.get(f"{path}/{m4.publication_id}", headers=STUDENT)
    assert before.status_code == 200, before.text
    assert before.json()["submitted"] is False
    assert before.json()["can_submit"] is True
    assert before.json()["attempt_id"] is None
    response = await m4.client.post(
        f"{API}/attempts",
        headers=STUDENT,
        json={
            "publication_id": str(m4.publication_id),
            "idempotency_key": "real-student-status",
            "answers": [],
        },
    )
    assert response.status_code == 201, response.text
    saved_id = response.json()["attempt_id"]
    detail = await m4.client.get(f"{path}/{m4.publication_id}", headers=STUDENT)
    listing = await m4.client.get(path, headers=STUDENT)
    assert detail.status_code == 200, detail.text
    assert listing.status_code == 200, listing.text
    row = next(
        item for item in listing.json()["items"] if item["publication_id"] == str(m4.publication_id)
    )
    for entry in (detail.json(), row):
        assert entry["submitted"] is True
        assert entry["can_submit"] is False
        assert entry["attempt_id"] == saved_id


async def test_m4_result_rechecks_teacher_scope_after_course_lock(
    m4: M4Fixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    submitted = await m4.client.post(
        f"{API}/attempts",
        headers=STUDENT,
        json={
            "publication_id": str(m4.publication_id),
            "idempotency_key": "teacher-recheck",
            "answers": [],
        },
    )
    assert submitted.status_code == 201, submitted.text
    original = official_attempts.lock_m4_course

    async def _revoke_before_lock(session: AsyncSession, course_id: UUID) -> None:
        await session.execute(
            delete(ClassTeacher)
            .where(ClassTeacher.teacher_id == TEACHER_ID)
            .execution_options(synchronize_session=False)
        )
        await original(session, course_id)

    with monkeypatch.context() as patch:
        patch.setattr(official_attempts, "lock_m4_course", _revoke_before_lock)
        response = await m4.client.get(
            f"{API}/attempts/{submitted.json()['attempt_id']}",
            headers=TEACHER,
        )
    _assert_error(response, 403, "forbidden")


async def test_m4_same_point_observations_continue_in_publication_order(m4: M4Fixture) -> None:
    point_id = KNOWLEDGE_POINT_ROWS[0][0]
    async with m4.sessions() as session:
        await session.execute(
            update(PublicationItem)
            .where(PublicationItem.publication_id == m4.publication_id)
            .values(knowledge_point_id=point_id)
        )
        await session.commit()
    response = await m4.client.post(
        f"{API}/attempts",
        headers=STUDENT,
        json={
            "publication_id": str(m4.publication_id),
            "idempotency_key": "same-point",
            "answers": [
                {"item_id": str(m4.item_ids[1]), "answer": {"choice": "B"}},
                {"item_id": str(m4.item_ids[0]), "answer": {"choice": "A"}},
            ],
        },
    )
    assert response.status_code == 201, response.text
    prior = advance_mastery(None, correct=True, params=BKTParams())
    final = advance_mastery(prior, correct=False, params=BKTParams())
    async with m4.sessions() as session:
        rows = (
            await session.execute(
                select(BKTEvent.event_seq, BKTEvent.correct, OfficialMasterySnapshot.mastery)
                .join(OfficialMasterySnapshot, OfficialMasterySnapshot.event_id == BKTEvent.id)
                .order_by(BKTEvent.event_seq)
            )
        ).all()
        assert list(rows) == [(1, True, prior), (2, False, final)]
    replay = await m4.client.get(
        f"{API}/knowledge-tracing/replay",
        headers=STUDENT,
        params={"course_id": str(COURSE_ID), "student_id": str(STUDENT_ID)},
    )
    assert replay.status_code == 200, replay.text
    assert [entry["mastery"] for entry in replay.json()["items"][0]["events"]] == [
        str(prior),
        str(final),
    ]


async def test_m4_rolls_back_failed_tracking_and_releases_submission_key(
    m4: M4Fixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = official_attempts.record_observations

    async def _fail_after_tracking(session, **kwargs) -> None:
        await record(session, **kwargs)
        await session.flush()
        raise RuntimeError("simulated failure after tracking flush")

    payload = {
        "publication_id": str(m4.publication_id),
        "idempotency_key": "after-rollback",
        "answers": [{"item_id": str(m4.item_ids[0]), "answer": {"choice": "A"}}],
    }
    endpoint = f"{API}/attempts"
    with monkeypatch.context() as patch:
        patch.setattr(official_attempts, "record_observations", _fail_after_tracking)
        with pytest.raises(RuntimeError, match="simulated failure after tracking flush"):
            await m4.client.post(endpoint, json=payload, headers=STUDENT)
    async with m4.sessions() as session:
        for column in (
            OfficialAttempt.id,
            OfficialAttemptItem.id,
            BKTParameterVersion.id,
            BKTEvent.id,
            OfficialMasterySnapshot.event_id,
        ):
            assert not (await session.scalars(select(column))).all()
    recovered = await m4.client.post(endpoint, json=payload, headers=STUDENT)
    assert recovered.status_code == 201, recovered.text


async def test_m4_replay_keeps_original_parameters_and_rebuilds_observations(m4: M4Fixture) -> None:
    config_url = f"{API}/courses/{COURSE_ID}/knowledge-tracing/config"
    default = await m4.client.get(config_url, headers=TEACHER)
    assert default.status_code == 200, default.text
    previous = default.json()

    created = await m4.client.post(
        f"{API}/attempts",
        json={
            "publication_id": str(m4.publication_id),
            "idempotency_key": "trace-1",
            "answers": [{"item_id": str(m4.item_ids[1]), "answer": {"choice": "B"}}],
        },
        headers=STUDENT,
    )
    assert created.status_code == 201, created.text
    assert [item["status"] for item in created.json()["items"]] == ["unanswered", "incorrect"]
    config = {
        "expected_version": previous["version"],
        "params": {**previous["params"], "p_init": 0.6},
    }
    updated = await m4.client.put(config_url, json=config, headers=TEACHER)
    assert updated.status_code == 200, updated.text
    assert updated.json()["version"] == previous["version"] + 1
    assert updated.json()["parameter_version_id"] != previous["parameter_version_id"]
    _assert_error(
        await m4.client.put(config_url, json=config, headers=TEACHER),
        409,
        "parameter_version_conflict",
    )

    params = {"course_id": str(COURSE_ID), "student_id": str(STUDENT_ID)}
    replay_url = f"{API}/knowledge-tracing/replay"
    replay = await m4.client.get(replay_url, params=params, headers=STUDENT)
    assert replay.status_code == 200, replay.text
    groups = replay.json()["items"]
    assert len(groups) == 1
    mastery = groups[0]["events"][0]["mastery"]
    assert len(mastery.split(".")[1]) == 7
    assert groups[0]["events"] == [
        {
            "attempt_id": created.json()["attempt_id"],
            "item_id": str(m4.item_ids[1]),
            "position": 2,
            "correct": False,
            "parameter_version_id": previous["parameter_version_id"],
            "algorithm_version": "bkt-v1",
            "mastery": mastery,
        }
    ]

    rebuild_url = f"{API}/knowledge-tracing/rebuild"
    _assert_error(await m4.client.post(rebuild_url, json=params, headers=STUDENT), 403, "forbidden")
    async with m4.sessions() as session:
        snapshots = (await session.scalars(select(OfficialMasterySnapshot))).all()
        assert [str(snapshot.mastery) for snapshot in snapshots] == [mastery]
        await session.execute(delete(OfficialMasterySnapshot))
        await session.commit()
    rebuilt = await m4.client.post(rebuild_url, json=params, headers=ADMIN)
    assert rebuilt.status_code == 200, rebuilt.text
    assert rebuilt.json() == {**params, "status": "completed", "event_count": 1}
    async with m4.sessions() as session:
        snapshots = (await session.scalars(select(OfficialMasterySnapshot))).all()
        assert [str(snapshot.mastery) for snapshot in snapshots] == [mastery]
