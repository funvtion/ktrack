"""FastAPI 入口。

分层固定为 router → service → repository → model；算法调用只经由 engine 包。
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api import v1
from .core.config import get_settings

app = FastAPI(
    title="KTrack API",
    description="基于知识追踪的自适应学习与错题诊断平台",
    version=__version__,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(v1.router, prefix="/api/v1", tags=["v1"])


@app.get("/healthz", tags=["ops"], summary="容器健康检查")
def healthz() -> dict[str, str]:
    """供 docker-compose healthcheck 使用：不探数据库，避免依赖顺序导致误判。

    带 llm_provider 是为了让复现验收能一眼看出解析层走的是本地模板还是磁带。
    """
    settings = get_settings()
    return {
        "status": "ok",
        "version": __version__,
        "environment": settings.environment,
        "llm_provider": settings.llm_provider,
    }
