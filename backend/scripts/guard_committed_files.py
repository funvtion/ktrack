"""提交/CI 双用的仓库内容守卫。

仓库是公开的，所以"别把密钥和大文件放进去"不是整洁问题而是安全问题。
pre-commit 传入待提交文件名；CI 用 --all 扫全仓已跟踪文件。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(^|/)\.env(\..+)?$", re.I), "环境文件含口令，只允许提交 .env.example"),
    (re.compile(r"\.(tar|tar\.gz|tgz)$", re.I), "镜像 tar 走 CNB release/对象存储，不入 Git 历史"),
    (re.compile(r"\.jtl$", re.I), "JMeter 原始结果动辄上百 MB，只提交 HTML 报告结论与截图"),
    (re.compile(r"(\.dump|\.sql\.gz)$", re.I), "数据库导出不得入库"),
    (re.compile(r"^pgdata/|^node_modules/|/node_modules/", re.I), "依赖与数据卷目录"),
    (re.compile(r"(secret|credential|token|password)s?\.(json|ya?ml|env)$", re.I), "疑似密钥文件"),
)

ALLOWED = (re.compile(r"^\.env\.example$", re.I),)
SIZE_LIMIT_MB = 5


def tracked_files() -> list[str]:
    result = subprocess.run(
        ["git", "ls-files"], check=True, capture_output=True, text=True, encoding="utf-8"
    )
    return [line for line in result.stdout.splitlines() if line]


def violations(files: list[str]) -> list[str]:
    problems: list[str] = []
    for name in files:
        if any(rule.match(name) for rule in ALLOWED):
            continue
        for pattern, reason in RULES:
            if pattern.search(name):
                problems.append(f"{name}\n    原因：{reason}")
                break
        path = Path(name)
        if path.is_file():
            size_mb = path.stat().st_size / (1024 * 1024)
            if size_mb > SIZE_LIMIT_MB:
                problems.append(
                    f"{name}\n    原因：单文件 {size_mb:.1f} MB，超过 {SIZE_LIMIT_MB} MB 上限"
                )
    return problems


def main(argv: list[str]) -> int:
    files = tracked_files() if "--all" in argv else argv
    problems = violations(files)
    if problems:
        print("仓库内容守卫未通过（公开仓库，提交即公开）：")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
