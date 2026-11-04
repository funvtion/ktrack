"""PostgreSQL 慢速集成测试；只允许使用专用的 ``ktrack_test`` 数据库。"""

from __future__ import annotations

import asyncio
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from ktrack.core.config import get_settings
from ktrack.db import Base
from ktrack.db.seed import seed_database

pytestmark = pytest.mark.slow
ROOT = Path(__file__).resolve().parents[2]


def _database_name(url: str) -> str:
    return urlsplit(url.replace("+asyncpg", "")).path.removeprefix("/")


@pytest.mark.skipif(
    not get_settings().run_db_integration_tests,
    reason="设置 RUN_DB_INTEGRATION_TESTS=1 后才连接 ktrack_test",
)
async def test_alembic_head_and_seed_are_reproducible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_url = get_settings().test_database_url
    assert _database_name(test_url).endswith("_test"), "安全护栏：拒绝在非测试库执行"

    monkeypatch.setenv("DATABASE_URL", test_url)
    get_settings.cache_clear()
    alembic_config = Config(str(ROOT / "backend" / "alembic.ini"))
    await asyncio.to_thread(command.upgrade, alembic_config, "head")

    engine = create_async_engine(test_url)
    async with engine.connect() as connection:
        table_names = set(await connection.run_sync(lambda sync: inspect(sync).get_table_names()))
    assert table_names == set(Base.metadata.tables) | {"alembic_version"}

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
        "course_teachers": 1,
        "invite_codes": 1,
        "knowledge_points": 5,
        "questions": 5,
    }
    await engine.dispose()
