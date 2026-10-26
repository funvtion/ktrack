"""执行 W1 PostgreSQL 演示数据初始化。"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# pylint: disable=wrong-import-position
from ktrack.db import get_engine, get_session_factory  # noqa: E402
from ktrack.db.seed import DEMO_PASSWORD, seed_database  # noqa: E402


async def seed() -> None:
    async with get_session_factory()() as session:
        counts = await seed_database(session)
    await get_engine().dispose()
    print("W1 演示数据初始化完成（重复执行会跳过固定主键）：")
    for table_name, count in counts.items():
        print(f"  {table_name}: {count}")
    print(f"三种演示账号共用口令：{DEMO_PASSWORD}（仅限本地演示环境）")


def main() -> None:
    asyncio.run(seed())


if __name__ == "__main__":
    main()
