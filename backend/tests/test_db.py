"""持久层单元测试：不连 PostgreSQL，用 aiosqlite 验证模型与会话装配。"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import bcrypt
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from ktrack.core.config import get_settings
from ktrack.db import Base, get_engine, get_session, get_session_factory
from ktrack.db.seed import DEMO_PASSWORD, DEMO_PASSWORD_HASH, seed_database

SQLITE_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(autouse=True)
def _clear_singletons() -> Iterator[None]:
    """lru_cache 的单例必须在每个用例前后清掉，否则用例之间会互相污染。"""
    for cached in (get_settings, get_engine, get_session_factory):
        cached.cache_clear()
    yield
    for cached in (get_settings, get_engine, get_session_factory):
        cached.cache_clear()


class TestBase:
    def test_metadata_contains_the_frozen_tables(self) -> None:
        # 元数据应包含用于迁移的全部业务表。
        assert set(Base.metadata.tables) == {
            "attempts",
            "audit_logs",
            "bkt_events",
            "bkt_parameter_versions",
            "class_members",
            "classes",
            "class_teachers",
            "courses",
            "explanation_cache",
            "homeroom_courses",
            "homeroom_members",
            "homerooms",
            "invite_codes",
            "knowledge_points",
            "kp_prerequisites",
            "learning_archives",
            "mastery_snapshots",
            "official_attempt_items",
            "official_attempts",
            "official_mastery_snapshots",
            "official_practice_sessions",
            "official_wrong_questions",
            "publication_items",
            "publication_targets",
            "publications",
            "question_change_requests",
            "question_versions",
            "questions",
            "recommendations",
            "test_draft_items",
            "test_drafts",
            "test_questions",
            "tests",
            "timetable_lessons",
            "timetable_teachers",
            "user_roles",
            "users",
            "wrong_questions",
            "wrong_question_retries",
        }

    async def test_schema_and_seed_are_sqlite_compatible_and_idempotent(self) -> None:
        engine = create_async_engine(SQLITE_URL)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            first = await seed_database(session)
            second = await seed_database(session)
        assert first == second
        assert second == {
            "users": 3,
            "user_roles": 3,
            "courses": 1,
            "classes": 1,
            "class_members": 2,
            "class_teachers": 1,
            "invite_codes": 1,
            "knowledge_points": 5,
            "questions": 5,
        }
        await engine.dispose()

    def test_demo_password_matches_seed_hash(self) -> None:
        assert bcrypt.checkpw(DEMO_PASSWORD.encode(), DEMO_PASSWORD_HASH.encode())


class TestEngineWiring:
    async def test_get_engine_reads_settings(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DATABASE_URL", SQLITE_URL)
        get_settings.cache_clear()
        engine = get_engine()
        try:
            assert "aiosqlite" in str(engine.url)
        finally:
            await engine.dispose()

    async def test_get_session_yields_usable_session(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DATABASE_URL", SQLITE_URL)
        get_settings.cache_clear()
        generator = get_session()
        try:
            session: Any = await anext(generator)
            assert (await session.execute(text("SELECT 1"))).scalar() == 1
        finally:
            await generator.aclose()
            await get_engine().dispose()

    async def test_session_factory_is_cached(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DATABASE_URL", SQLITE_URL)
        get_settings.cache_clear()
        try:
            assert get_session_factory() is get_session_factory()
        finally:
            await get_engine().dispose()

    async def test_async_session_roundtrip(self) -> None:
        engine = create_async_engine(SQLITE_URL)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            value = (await session.execute(text("SELECT 2"))).scalar()
        assert value == 2
        await engine.dispose()
