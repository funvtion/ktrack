"""引擎层不得依赖 Web 框架 —— 保证 `make eval` 与 profile 可脱离服务运行。"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1] / "src" / "ktrack" / "engine"
FORBIDDEN = {"fastapi", "sqlalchemy", "redis", "pydantic", "starlette"}


def _top_level_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


@pytest.mark.parametrize("module", sorted(ENGINE_DIR.glob("*.py"), key=lambda p: p.name))
def test_engine_has_no_web_dependency(module: Path) -> None:
    assert _top_level_imports(module) & FORBIDDEN == set(), f"{module.name} 引入了 Web/ORM 依赖"


def test_engine_dir_is_not_empty() -> None:
    assert len(list(ENGINE_DIR.glob("*.py"))) >= 5
