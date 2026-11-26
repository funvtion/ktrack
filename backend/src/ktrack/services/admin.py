"""管理员只读查询；角色变更沿用 auth 服务，审计与变更在同一事务提交。

不根据现时角色伪造历史操作者角色，也不向页面暴露任意原始 details。
本包不计算 M4 作答/BKT/活跃度指标，不触碰成员的审核及参数接口。
"""

from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.m4_models import OfficialAttempt
from ..db.models import (
    AuditLog,
    ClassGroup,
    ClassMember,
    ClassTeacher,
    Course,
    KnowledgePoint,
    Question,
    User,
    UserRole,
)
from .learning_analytics import SHANGHAI, latest_mastery_query

# pylint: disable=not-callable


def literal_search(value: str) -> str:
    return "%" + value.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


async def list_users(
    session: AsyncSession, *, page: int, size: int, keyword: str, role: str | None
) -> dict[str, Any]:
    # pylint: disable=too-many-locals
    filters = []
    if keyword.strip():
        pattern = literal_search(keyword)
        filters.append(
            or_(
                User.username.ilike(pattern, escape="\\"),
                User.display_name.ilike(pattern, escape="\\"),
            )
        )
    if role:
        filters.append(
            select(UserRole.user_id)
            .where(UserRole.user_id == User.id, UserRole.role == role)
            .exists()
        )
    total = int(await session.scalar(select(func.count()).select_from(User).where(*filters)) or 0)
    users = list(
        await session.scalars(
            select(User)
            .where(*filters)
            .order_by(User.created_at.desc(), User.id)
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    ids = [user.id for user in users]
    roles: dict[UUID, list[str]] = {uid: [] for uid in ids}
    names: dict[UUID, set[str]] = {uid: set() for uid in ids}
    if ids:
        for uid, item in await session.execute(
            select(UserRole.user_id, UserRole.role)
            .where(UserRole.user_id.in_(ids))
            .order_by(UserRole.role)
        ):
            roles[uid].append(item)
        # 班级成员与授课关系取并集，教师不一定同时是 class_members 成员。
        memberships = (
            select(ClassMember.user_id, ClassMember.class_id)
            .where(ClassMember.user_id.in_(ids))
            .union(
                select(ClassTeacher.teacher_id, ClassTeacher.class_id).where(
                    ClassTeacher.teacher_id.in_(ids)
                )
            )
            .subquery()
        )
        for uid, name in await session.execute(
            select(memberships.c.user_id, ClassGroup.name).join(
                ClassGroup, ClassGroup.id == memberships.c.class_id
            )
        ):
            names[uid].add(name)
    items = [
        {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "roles": roles[u.id],
            "classes": sorted(names[u.id]),
            "is_active": u.is_active,
            "created_at": u.created_at,
        }
        for u in users
    ]
    return {"items": items, "total": total, "page": page, "page_size": size}


async def basic_stats(session: AsyncSession) -> dict[str, Any]:
    # 一条 SQL 内统计，避免多个 HTTP/SQL 往返及角色/班级 join 造成重复计数。
    latest = latest_mastery_query().subquery()
    midnight = datetime.combine(datetime.now(SHANGHAI).date(), time.min, SHANGHAI).astimezone(UTC)
    counts = {
        "user_count": select(func.count()).select_from(User),
        "course_count": select(func.count()).select_from(Course),
        "knowledge_point_count": select(func.count()).select_from(KnowledgePoint),
        "class_count": select(func.count()).select_from(ClassGroup),
        "question_count": select(func.count())
        .select_from(Question)
        .where(Question.is_deleted.is_(False)),
        "attempt_count": select(func.count()).select_from(OfficialAttempt),
        "avg_mastery": select(func.avg(latest.c.mastery)).where(latest.c.rank == 1),
        "active_today": select(func.count(func.distinct(OfficialAttempt.user_id))).where(
            OfficialAttempt.submitted_at >= midnight
        ),
    }
    for role in ("student", "teacher", "admin"):
        counts[f"{role}_count"] = (
            select(func.count()).select_from(UserRole).where(UserRole.role == role)
        )
    row = (
        (
            await session.execute(
                select(*(query.scalar_subquery().label(name) for name, query in counts.items()))
            )
        )
        .mappings()
        .one()
    )
    return dict(row, generated_at=datetime.now(UTC))


def audit_filters(actor: str, action: str, start: date | None, end: date | None) -> list[Any]:
    filters: list[Any] = []
    if actor.strip():
        pattern = literal_search(actor)
        filters.append(
            or_(
                User.username.ilike(pattern, escape="\\"),
                User.display_name.ilike(pattern, escape="\\"),
            )
        )
    if action.strip():
        filters.append(AuditLog.action == action.strip())
    # 界面日期按 Asia/Shanghai 的自然日解释，数据库比较使用 UTC 半开区间。
    shanghai = timezone(timedelta(hours=8))
    if start:
        filters.append(
            AuditLog.created_at >= datetime.combine(start, time.min, shanghai).astimezone(UTC)
        )
    if end:
        filters.append(
            AuditLog.created_at
            < datetime.combine(end + timedelta(days=1), time.min, shanghai).astimezone(UTC)
        )
    return filters


def audit_summary(details: dict[str, Any]) -> str:
    """只允许已定义、有限长度的角色/状态/数量上下文，忽略任意 payload/口令等。"""
    safe: dict[str, Any] = {}
    roles = {"student", "teacher", "admin"}
    for key in ("before_roles", "after_roles"):
        value = details.get(key)
        if isinstance(value, list) and all(
            isinstance(item, str) and item in roles for item in value
        ):
            safe[key] = value
    for key in ("status", "previous_status"):
        value = details.get(key)
        if value in (
            "pending",
            "approved",
            "rejected",
            "withdrawn",
            "draft",
            "published",
            "retired",
        ):
            safe[key] = value
    count = details.get("count")
    if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
        safe["count"] = count
    if not safe:
        return "未提供可展示的业务摘要"
    return "; ".join(f"{key}: {value}" for key, value in safe.items())


async def list_audit_logs(
    session: AsyncSession,
    *,
    page: int,
    size: int,
    actor: str,
    action: str,
    start: date | None,
    end: date | None,
) -> dict[str, Any]:
    # pylint: disable=too-many-locals
    filters = audit_filters(actor, action, start, end)
    base = (
        select(AuditLog, User.display_name)
        .outerjoin(User, User.id == AuditLog.actor_user_id)
        .where(*filters)
    )
    total = int(await session.scalar(select(func.count()).select_from(base.subquery())) or 0)
    rows = await session.execute(
        base.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    items = []
    for log, actor_name in rows:
        details = log.details if isinstance(log.details, dict) else {}
        historical_role = details.get("actor_role")
        result = details.get("result")
        items.append(
            {
                "id": log.id,
                "actor_id": log.actor_user_id,
                "actor_name": actor_name or "操作者已删除或未记录",
                "actor_role": (
                    historical_role
                    if historical_role in ("student", "teacher", "admin", "system")
                    else None
                ),
                "action": log.action,
                "object_type": log.object_type,
                "object_id": log.object_id,
                "result": result if result in ("success", "failure") else None,
                "detail": audit_summary(details),
                "created_at": log.created_at,
            }
        )
    return {"items": items, "total": total, "page": page, "page_size": size}
