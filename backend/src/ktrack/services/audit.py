"""审计写入（M4 契约 3.8）：与内容写入同一事务，不单独提交。

抽成公共模块的原因：正式题目的直接维护、CSV 导入、申请批准三处都要写审计，
分散定义会被判定为重复代码，也容易让某条路径漏写审计。
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser
from ..db.models import AuditLog


def write_audit(
    session: AsyncSession,
    *,
    actor_id: UUID,
    action: str,
    object_type: str = "question",
    object_id: str,
    details: dict | None = None,
) -> None:
    """追加一条审计记录；只 add，由调用方同一事务提交。"""
    session.add(
        AuditLog(
            actor_user_id=actor_id,
            action=action,
            object_type=object_type,
            object_id=object_id,
            details=details or {},
        )
    )


def write_management_audit(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    action: str,
    object_type: str,
    object_id: UUID,
) -> None:
    write_audit(
        session,
        actor_id=actor.user_id,
        action=action,
        object_type=object_type,
        object_id=str(object_id),
        details={
            "actor_role": "admin" if "admin" in actor.roles else "teacher",
            "result": "success",
        },
    )
