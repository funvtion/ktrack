"""管理员基础管理：用户列表、基础统计和审计查询，均为 admin 专用。"""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import require_roles
from ..db import get_session
from ..services import admin as service
from .admin_schemas import AdminAuditPage, AdminStatsOut, AdminUserPage, Role

router = APIRouter(dependencies=[Depends(require_roles("admin"))])


@router.get("/users", response_model=AdminUserPage, summary="管理员用户列表")
async def users(
    session: AsyncSession = Depends(get_session),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    keyword: str = Query("", max_length=120),
    role: Role | None = None,
) -> dict:
    return await service.list_users(session, page=page, size=size, keyword=keyword, role=role)


@router.get("/admin/stats", response_model=AdminStatsOut, summary="管理员基础数据看板")
async def stats(session: AsyncSession = Depends(get_session)) -> dict:
    return await service.basic_stats(session)


@router.get("/admin/audit-logs", response_model=AdminAuditPage, summary="管理员审计日志查询")
async def audit_logs(
    *,
    session: AsyncSession = Depends(get_session),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    actor: str = Query("", max_length=120),
    action: str = Query("", max_length=64),
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
) -> dict:
    # 北京时间的下界转 UTC 会落到前一天，结束日的上界需要计算次日。
    if start == date.min or end == date.max or (start and end and start > end):
        raise HTTPException(status_code=422, detail="invalid date range")
    return await service.list_audit_logs(
        session, page=page, size=size, actor=actor, action=action, start=start, end=end
    )
