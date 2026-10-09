"""持久层基座自检：不连 PostgreSQL，用 aiosqlite 验证 session 装配链路。

真实库的集成用例（Alembic 迁移、递归 CTE）在 W1 数据模型冻结后补，
标记 @pytest.mark.slow，push 门禁不跑。
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Mapped, mapped_column

from ktrack.core.config import get_settings
from ktrack.db import Base, get_engine, get_session, get_session_factory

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
    def test_registry_starts_empty(self) -> None:
        assert Base.metadata.tables == {}

    def test_declarative_base_registers_a_table(self) -> None:
        class _Demo(Base):  # 仅用于验证元数据注册
            __tablename__ = "demo_probe"
            __table_args__ = {"extend_existing": True}

            id: Mapped[int] = mapped_column(primary_key=True)

        assert "demo_probe" in Base.metadata.tables
        assert [c.name for c in Base.metadata.tables["demo_probe"].primary_key.columns] == ["id"]
        Base.metadata.remove(_Demo.__table__)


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
