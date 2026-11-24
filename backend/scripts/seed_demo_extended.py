"""可选扩展演示数据：默认只读预览，--apply 才提交；空库可加 --bootstrap。"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# pylint: disable=wrong-import-position
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402

from ktrack.core.config import get_settings  # noqa: E402
from ktrack.db import get_engine, get_session_factory  # noqa: E402
from ktrack.db.demo_extended import (  # noqa: E402
    DemoDataConflict,
    bootstrap_baseline,
    seed_extended,
)


async def run(apply: bool, bootstrap: bool = False) -> dict:
    settings = get_settings()
    target = make_url(settings.database_url)
    if settings.environment not in ("development", "test", "testing"):
        raise DemoDataConflict("扩展演示数据仅供 development/test 环境")
    if target.host not in ("127.0.0.1", "localhost", "db"):
        raise DemoDataConflict("仅允许本机或 Compose 内的演示数据库")
    if target.database != "ktrack" and not (target.database or "").endswith("_test"):
        raise DemoDataConflict("仅允许 ktrack 或独立 *_test 数据库")
    try:
        base_created = False
        if bootstrap:
            async with get_session_factory()() as base_session:
                base_created = await bootstrap_baseline(base_session)
        async with get_session_factory()() as session, session.begin():
            result = await seed_extended(session, apply=apply)
            result["baseline_created"] = base_created
            return result
    finally:
        await get_engine().dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="提交新增演示记录；默认仅预览")
    parser.add_argument(
        "--bootstrap", action="store_true", help="仅在空库初始化原种子；必须同时使用 --apply"
    )
    args = parser.parse_args()
    if args.bootstrap and not args.apply:
        parser.error("--bootstrap 必须与 --apply 一起使用")
    try:
        result = asyncio.run(run(args.apply, args.bootstrap))
    except DemoDataConflict as exc:
        parser.exit(1, f"演示数据未写入：{exc}\n")
    except SQLAlchemyError:
        parser.exit(1, "数据库连接/约束错误，扩充事务已回滚；请先检查 Docker 和迁移状态。\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
