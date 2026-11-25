"""M4 official submission, result, and tracking integration through the HTTP routes."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI, Header, HTTPException
from pytest_asyncio import fixture
from sqlalchemy import delete, event, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ktrack.api.v1 import router
from ktrack.core.security import CurrentUser, get_current_user
from ktrack.db import Base, get_session
from ktrack.db.m4_models import (
    BKTEvent,
    BKTParameterVersion,
    OfficialAttempt,
    OfficialAttemptItem,
    OfficialMasterySnapshot,
)
from ktrack.db.models import (
    ClassGroup,
    ClassMember,
    ClassTeacher,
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
from ktrack.services import official_attempts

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
    engine = create_async_engine("sqlite+aiosqlite://")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(connection, _record) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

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
        await engine.dispose()


def _assert_error(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.json()["error"]["code"] == code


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
        "items": [{key: value for key, value in result.items() if key != "items"}],
        "total": 1,
        "page": 1,
        "page_size": 20,
    }
    async with m4.sessions() as session:
        assert len((await session.scalars(select(OfficialAttempt.id))).all()) == 1
        assert len((await session.scalars(select(BKTEvent.id))).all()) == 1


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
