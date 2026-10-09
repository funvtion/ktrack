"""`make dev-api` —— 不开容器起后端，改代码即热重载。

走 vite 的 /api 代理时前端指向 127.0.0.1:8000，所以这个进程和 `make infra`（只起
db+cache）配套使用；全栈演示则用 `docker compose up --build`。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

# 脚本要能免安装直跑（make dev-api），import 必须排在路径注入之后。
# pylint: disable=wrong-import-position
import uvicorn  # noqa: E402


def main() -> None:
    uvicorn.run("ktrack.main:app", host="127.0.0.1", port=8000, reload=True)


if __name__ == "__main__":
    main()
