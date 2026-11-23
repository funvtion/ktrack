"""M2 新增接口的统一错误 envelope（旧接口保持 ``{"detail": ...}`` 不变）。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from ..services.errors import ServiceError

_HTTP_CODE_MAP: dict[int, str] = {
    400: "invalid_format",
    401: "unauthorized",
    403: "forbidden",
    404: "missing_node",
    409: "duplicate_relation",
    422: "invalid_format",
}


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """构造 M2 统一错误响应。"""
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(
            {"error": {"code": code, "message": message, "details": details or {}}}
        ),
    )


class M2Route(APIRoute):
    """只把 M2 路由上的异常转成统一 envelope；旧路由不受影响。

    - 参数校验失败 → 422 ``invalid_format``（``details.errors`` 为原始校验错误）
    - 依赖抛出的 HTTPException → 按状态码映射稳定业务码
    - 服务层 ``ServiceError``（含前驱 ``PrerequisiteError``）→ 原样映射
    """

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except RequestValidationError as exc:
                return error_response(
                    422,
                    "invalid_format",
                    "request validation failed",
                    {"errors": jsonable_encoder(exc.errors())},
                )
            except HTTPException as exc:
                code = _HTTP_CODE_MAP.get(exc.status_code, "invalid_format")
                return error_response(exc.status_code, code, str(exc.detail))
            except ServiceError as exc:
                return error_response(
                    exc.status_code,
                    exc.code,
                    exc.message,
                    exc.details,
                )

        return handler
