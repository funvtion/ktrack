"""M4 发布快照读取服务测试（A 第 4 节契约）。"""

from __future__ import annotations

from dataclasses import asdict, fields
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from ktrack.db import Base
from ktrack.db.models import (
    ClassGroup,
    ClassMember,
    Publication,
    PublicationItem,
    PublicationTarget,
    Question,
)
from ktrack.db.models import TestDraft as Draft
from ktrack.db.seed import CLASS_ID, COURSE_ID, KNOWLEDGE_POINT_ROWS, STUDENT_ID, seed_database
from ktrack.services.publication_snapshot import (
    StudentSnapshotItem,
    is_eligible,
    load_for_grading,
    load_for_result,
    load_for_student,
    resolve_publication_course,
)

TEACHER_ID = UUID("10000000-0000-0000-0000-000000000002")


async def _build_published(session, *, items: int = 2) -> Publication:
    """构造一份已发布试卷（含 2 个目标班，学生只在其中一个班）。"""
    second_class = ClassGroup(id=uuid4(), course_id=COURSE_ID, teacher_id=TEACHER_ID, name="2班")
    draft = Draft(id=uuid4(), course_id=COURSE_ID, owner_id=TEACHER_ID, title="期中卷", revision=0)
    session.add_all([second_class, draft])
    await session.flush()
    member = await session.scalar(
        select(ClassMember.user_id).where(
            ClassMember.class_id == CLASS_ID, ClassMember.user_id == STUDENT_ID
        )
    )
    if member is None:
        session.add(ClassMember(class_id=CLASS_ID, user_id=STUDENT_ID))
    publication = Publication(
        id=uuid4(),
        course_id=COURSE_ID,
        draft_id=draft.id,
        publisher_id=TEACHER_ID,
        title="期中卷",
        version_no=1,
        question_count=items,
        total_score=Decimal("10.00"),
        grading_version="g1",
        content_hash="0" * 64,
    )
    session.add(publication)
    session.add_all(
        [
            PublicationTarget(publication_id=publication.id, class_id=CLASS_ID),
            PublicationTarget(publication_id=publication.id, class_id=second_class.id),
        ]
    )
    await session.flush()
    draft.status = "published"
    for position in range(1, items + 1):
        question = Question(
            id=uuid4(),
            course_id=COURSE_ID,
            knowledge_point_id=KNOWLEDGE_POINT_ROWS[0][0],
            created_by=TEACHER_ID,
            code=f"P{position}",
            question_type="single_choice",
            stem=f"题干{position}",
            options={"choices": ["A", "B"]},
            correct_answer={"choice": "A"},
            difficulty=2,
            status="published",
        )
        session.add(question)
        await session.flush()
        session.add(
            PublicationItem(
                id=uuid4(),
                publication_id=publication.id,
                position=position,
                source_question_id=question.id,
                source_version_id=None,
                source_content_hash="1" * 64,
                knowledge_point_id=question.knowledge_point_id,
                question_type="single_choice",
                stem=f"题干{position}",
                options={"choices": ["A", "B"]},
                correct_answer={"choice": "A"},
                explanation=None,
                difficulty=2,
                score=Decimal("5.00"),
            )
        )
    await session.flush()
    return publication


@pytest.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as active:
            await seed_database(active)
            yield active
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_resolve_publication_course_and_unknown_is_403(session) -> None:
    publication = await _build_published(session)
    assert await resolve_publication_course(session, publication_id=publication.id) == COURSE_ID
    with pytest.raises(HTTPException) as missing:
        await resolve_publication_course(session, publication_id=uuid4())
    assert missing.value.status_code == 403


@pytest.mark.asyncio
async def test_grading_snapshot_has_answer_and_ordered_positions(session) -> None:
    publication = await _build_published(session)
    snapshot = await load_for_grading(session, publication_id=publication.id, user_id=STUDENT_ID)
    assert snapshot.grading_version == "g1"
    assert snapshot.total_score == Decimal("10.00")
    assert [item.position for item in snapshot.items] == [1, 2]
    assert snapshot.items[0].correct_answer == {"choice": "A"}
    assert snapshot.items[0].score == Decimal("5.00")
    assert all(item.source_version_id is None for item in snapshot.items)


@pytest.mark.asyncio
async def test_student_snapshot_has_no_answer_or_explanation_fields(session) -> None:
    publication = await _build_published(session)
    snapshot = await load_for_student(session, publication_id=publication.id, user_id=STUDENT_ID)
    item_fields = {field.name for field in fields(StudentSnapshotItem)}
    assert "correct_answer" not in item_fields
    assert "explanation" not in item_fields
    assert "answer" not in item_fields
    for item in snapshot.items:
        payload = asdict(item)
        assert "correct_answer" not in payload
        assert "explanation" not in payload


@pytest.mark.asyncio
async def test_result_snapshot_keeps_null_explanation(session) -> None:
    publication = await _build_published(session)
    snapshot = await load_for_result(session, publication_id=publication.id, user_id=STUDENT_ID)
    assert snapshot.items[0].correct_answer == {"choice": "A"}
    assert snapshot.items[0].explanation is None


@pytest.mark.asyncio
async def test_eligibility_depends_on_target_class_membership(session) -> None:
    publication = await _build_published(session)
    assert await is_eligible(session, publication_id=publication.id, user_id=STUDENT_ID)
    await session.execute(
        ClassMember.__table__.delete().where(
            ClassMember.class_id == CLASS_ID, ClassMember.user_id == STUDENT_ID
        )
    )
    assert not await is_eligible(session, publication_id=publication.id, user_id=STUDENT_ID)
    with pytest.raises(HTTPException) as denied:
        await load_for_student(session, publication_id=publication.id, user_id=STUDENT_ID)
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_multiple_targets_share_one_snapshot(session) -> None:
    publication = await _build_published(session)
    targets = list(
        await session.scalars(
            select(PublicationTarget.class_id).where(
                PublicationTarget.publication_id == publication.id
            )
        )
    )
    assert len(targets) == 2
    snapshot = await load_for_grading(session, publication_id=publication.id, user_id=STUDENT_ID)
    assert snapshot.publication_id == publication.id
    assert len(snapshot.items) == 2


@pytest.mark.asyncio
async def test_result_snapshot_stays_readable_after_leaving_all_targets(session) -> None:
    """D 的 A-01 回归：成功提交后退班，本人结果快照仍可读；新提交仍受资格限制。"""
    publication = await _build_published(session)
    await session.execute(
        ClassMember.__table__.delete().where(
            ClassMember.class_id == CLASS_ID, ClassMember.user_id == STUDENT_ID
        )
    )
    assert not await is_eligible(session, publication_id=publication.id, user_id=STUDENT_ID)
    with pytest.raises(HTTPException) as grading_denied:
        await load_for_grading(session, publication_id=publication.id, user_id=STUDENT_ID)
    assert grading_denied.value.status_code == 403
    result = await load_for_result(session, publication_id=publication.id, user_id=STUDENT_ID)
    assert result.publication_id == publication.id
    assert result.items[0].correct_answer == {"choice": "A"}
    with pytest.raises(HTTPException) as unknown_denied:
        await load_for_result(session, publication_id=uuid4(), user_id=STUDENT_ID)
    assert unknown_denied.value.status_code == 403


@pytest.mark.asyncio
async def test_course_version_and_item_uniqueness_are_enforced(session) -> None:
    publication = await _build_published(session)
    draft_id = publication.draft_id
    session.add(
        Publication(
            id=uuid4(),
            course_id=COURSE_ID,
            draft_id=draft_id,
            publisher_id=TEACHER_ID,
            title="重复版本",
            version_no=1,
            question_count=1,
            total_score=Decimal("5.00"),
            grading_version="g1",
            content_hash="2" * 64,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()
