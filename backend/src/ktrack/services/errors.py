"""服务层业务错误基类（M2 起统一使用）。

路由层只负责把 ``status_code/code/message/details`` 转成
``{"error": {...}}`` envelope，不在服务层各自定义错误结构。
"""

from __future__ import annotations


class ServiceError(Exception):
    """带稳定业务码的服务错误；由 M2 路由统一转换为错误响应。"""

    def __init__(self, status_code: int, code: str, message: str, **details: object) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)
