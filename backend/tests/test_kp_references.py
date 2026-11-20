"""Reference counts for knowledge point deletion protection."""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from ktrack.db import Base
from ktrack.db.models import Attempt, MasterySnapshot, Question, Recommendation
from ktrack.db.models import Test as Paper
from ktrack.db.models import TestQuestion as PaperQuestion
from ktrack.db.seed import KNOWLEDGE_POINT_ROWS, STUDENT_ID, TEACHER_ID, seed_database
from ktrack.services.kp_references import kp_references


@pytest.mark.asyncio
async def test_references_include_children_and_soft_deleted_questions() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            await seed_database(session)
            root, linear = KNOWLEDGE_POINT_ROWS[0][0], KNOWLEDGE_POINT_ROWS[1][0]
            await session.execute(
                update(Question)
                .where(Question.knowledge_point_id == linear)
                .values(is_deleted=True)
            )
            assert {r["code"]: r["count"] for r in await kp_references(session, root)} == {
                "children": 2
            }
            assert {r["code"]: r["count"] for r in await kp_references(session, linear)} == {
                "questions": 2,
            }
            assert await kp_references(session, uuid4()) == []
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_indirect_references_include_soft_deleted_questions_and_remain_separate() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            await seed_database(session)
            target = KNOWLEDGE_POINT_ROWS[1][0]
            question = await session.scalar(
                select(Question).where(Question.knowledge_point_id == target).limit(1)
            )
            assert question is not None
            question.is_deleted = True
            paper = Paper(id=uuid4(), title="reference", teacher_id=TEACHER_ID)
            session.add(paper)
            session.add(
                PaperQuestion(test_id=paper.id, question_id=question.id, position=1, score=1)
            )
            for index in range(2):
                session.add(
                    Attempt(
                        user_id=STUDENT_ID,
                        question_id=question.id,
                        idempotency_key=f"ref-{index}",
                        answer={},
                        is_correct=True,
                        score=1,
                    )
                )
            await session.flush()
            refs = {row["code"]: row["count"] for row in await kp_references(session, target)}
            assert refs == {"questions": 2, "attempts": 2, "test_questions": 1}
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_counts_direct_snapshot_and_all_recommendation_statuses() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            await seed_database(session)
            target = KNOWLEDGE_POINT_ROWS[0][0]
            question_id = await session.scalar(select(Question.id).limit(1))
            assert question_id is not None
            attempt = Attempt(
                id=uuid4(),
                user_id=STUDENT_ID,
                question_id=question_id,
                idempotency_key="kp-ref-test",
                answer={},
                is_correct=True,
                score=1,
            )
            session.add(attempt)
            session.add(
                MasterySnapshot(
                    user_id=STUDENT_ID,
                    knowledge_point_id=target,
                    attempt_id=attempt.id,
                    mastery=Decimal("0.5"),
                )
            )
            for state in ("active", "accepted", "dismissed", "expired"):
                session.add(
                    Recommendation(
                        user_id=STUDENT_ID,
                        question_id=question_id,
                        knowledge_point_id=target,
                        reason_code="test",
                        reason_text="test",
                        score=Decimal("0.5"),
                        status=state,
                    )
                )
            await session.flush()
            refs = {row["code"]: row["count"] for row in await kp_references(session, target)}
            assert refs["mastery_snapshots"] == 1
            assert refs["recommendations"] == 4
    finally:
        await engine.dispose()
