"""路由层公共工具（避免各 router 重复实现）。"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException


def parse_uuid(value: str) -> UUID:
    """把路径/查询参数解析为 UUID；格式错误统一 422（评审 P2-11）。"""
    try:
        return UUID(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="invalid uuid") from exc
