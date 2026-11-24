"""开发环境只读诊断；JSON 只含主机/库名/状态，不输出口令和完整连接串。"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# pylint: disable=wrong-import-position
from alembic.config import Config  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402
from redis.asyncio import Redis  # noqa: E402
from sqlalchemy import inspect, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from ktrack.core.config import get_settings  # noqa: E402
from ktrack.db import get_engine  # noqa: E402


async def database_status() -> dict:
    target = make_url(get_settings().database_url)
    result: dict = {
        "host": target.host,
        "port": target.port or 5432,
        "name": target.database,
        "reachable": False,
        "schema_ready": False,
    }
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    heads = ScriptDirectory.from_config(config).get_heads()
    result["migration_heads"] = list(heads)
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
            result["reachable"] = True
            tables = set(await conn.run_sync(lambda sync: inspect(sync).get_table_names()))
            if "alembic_version" not in tables:
                result["migration_current"] = []
                return result
            current = list(
                (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalars()
            )
            result["migration_current"] = current
            result["schema_ready"] = set(current) == set(heads) and len(heads) == 1
            if {"knowledge_points", "questions", "user_roles"} <= tables:
                counts = (await conn.execute(text("""
                    SELECT
                      (SELECT count(*) FROM knowledge_points WHERE course_id='20000000-0000-0000-0000-000000000001') AS demo_knowledge_points,
                      (SELECT count(*) FROM questions WHERE course_id='20000000-0000-0000-0000-000000000001' AND NOT is_deleted) AS demo_questions,
                      (SELECT count(*) FROM user_roles WHERE role='student') AS students
                """))).mappings().one()
                result["counts"] = dict(counts)
    finally:
        await get_engine().dispose()
    return result


async def redis_status() -> dict:
    url = get_settings().redis_url
    target = urlsplit(url)
    result = {"host": target.hostname, "port": target.port or 6379, "reachable": False}
    client = Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3)
    try:
        result["reachable"] = bool(await client.ping())
    finally:
        await client.aclose()
    return result


async def collect() -> dict:
    result: dict = {}
    for name, operation in (("database", database_status), ("redis", redis_status)):
        try:
            result[name] = await asyncio.wait_for(operation(), timeout=8)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            result[name] = {"reachable": False, "error_type": type(exc).__name__}
    return result


def main() -> None:
    result = asyncio.run(collect())
    print(json.dumps(result, ensure_ascii=False))
    if not (result["database"].get("schema_ready") and result["redis"].get("reachable")):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
