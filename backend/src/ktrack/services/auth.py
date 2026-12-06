# pylint: disable=not-callable

"""M1 认证与班级业务编排（适配组长 W1 模型：UUID 主键、无 ORM relationship）。

- 口令：bcrypt（72 字节上限），login 不区分「用户不存在/密码错/禁用」防枚举。
- 角色：UserRole 显式查询（组长模型未定义 relationship）。
- 登出：jti 进黑名单；Redis 不可用抛 BlacklistUnavailableError → 503。
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import delete, func, insert, literal, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.sql.expression import ColumnElement

from ..core.config import get_settings
from ..core.security import (
    BlacklistUnavailableError,
    TokenBlacklist,
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    load_active_user,
    verify_password,
)
from ..db.models import (
    AuditLog,
    ClassGroup,
    ClassMember,
    ClassTeacher,
    Course,
    InviteCode,
    RoleName,
    User,
    UserRole,
)
from . import permissions as permissions_service

_INVITE_CODE_TTL_DAYS = 7


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    """SQLite 不保存时区，DateTime(timezone=True) 读回 naive；统一按 UTC 解释。"""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def _user_roles(session: AsyncSession, user_id: UUID) -> list[str]:
    rows = await session.scalars(select(UserRole.role).where(UserRole.user_id == user_id))
    return list(rows)


async def _get_user(session: AsyncSession, user_id: UUID) -> User | None:
    return await session.get(User, user_id)


async def _user_out(session: AsyncSession, user: User) -> dict:
    roles = await _user_roles(session, user.id)
    class_rows = await session.execute(
        select(ClassGroup.id, ClassGroup.name)
        .join(ClassMember, ClassMember.class_id == ClassGroup.id)
        .where(ClassMember.user_id == user.id)
    )
    classes = [{"id": str(cid), "name": name} for cid, name in class_rows]
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "roles": roles,
        "classes": classes,
    }


# ---------------------------------------------------------------- 注册 / 登录 / 登出 / 刷新


def _is_username_conflict(exc: IntegrityError) -> bool:
    """判断唯一冲突是否来自 users.username（全量测试 D-02）。

    - PostgreSQL：约束名 uq_users_username
    - SQLite：UNIQUE constraint failed: users.username
    """
    message = str(exc.orig)
    if "uq_users_username" in message:
        return True
    return "users.username" in message and "UNIQUE constraint failed" in message


def _is_class_member_conflict(exc: IntegrityError) -> bool:
    """判断唯一冲突是否来自 class_members 复合主键（全量测试 D-03）。

    - PostgreSQL：约束名 pk_class_members
    - SQLite：UNIQUE constraint failed: class_members.class_id, class_members.user_id
    """
    message = str(exc.orig)
    if "pk_class_members" in message:
        return True
    return "class_members" in message and "UNIQUE constraint failed" in message


async def _ensure_username_available(session: AsyncSession, *, username: str) -> None:
    """正常路径的重复用户名提示；并发安全由数据库唯一约束兜底（D-02）。"""
    exists = await session.scalar(select(User.id).where(User.username == username))
    if exists is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="username taken")


async def _ensure_not_member(session: AsyncSession, *, class_id: UUID, user_id: UUID) -> None:
    """正常路径的重复入班提示；并发安全由数据库主键兜底（D-03）。"""
    exists = await session.scalar(
        select(ClassMember.user_id).where(
            ClassMember.class_id == class_id, ClassMember.user_id == user_id
        )
    )
    if exists is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="already in class")


async def register_user(
    session: AsyncSession, *, username: str, password: str, display_name: str
) -> dict:
    await _ensure_username_available(session, username=username)
    user = User(
        username=username,
        password_hash=hash_password(password),
        display_name=display_name,
        is_active=True,
    )
    try:
        session.add(user)
        await session.flush()
        session.add(
            UserRole(user_id=user.id, role=RoleName.STUDENT.value)
        )  # 契约待确认：默认 student
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if _is_username_conflict(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="username taken"
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="database integrity error"
        ) from exc
    fresh = await _get_user(session, user.id)
    assert fresh is not None
    return await _user_out(session, fresh)


async def login_user(session: AsyncSession, *, username: str, password: str) -> dict:
    user = await session.scalar(select(User).where(User.username == username))
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials")
    roles = await _user_roles(session, user.id)
    # sid：access/refresh 共享的会话 ID，登出时一并撤销（评审 P1-4）
    sid = str(uuid4())
    return {
        "access_token": create_access_token(user.id, roles, sid),
        "refresh_token": create_refresh_token(user.id, roles, sid),
        "token_type": "bearer",
    }


async def logout_user(blacklist: TokenBlacklist, *, token: str) -> None:
    """撤销整个登录会话：拉黑 sid，原 access 与原 refresh 一并失效。"""
    try:
        payload = decode_token(token, "access")
    except TokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    sid = payload.get("sid")
    if not isinstance(sid, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token")
    # TTL 覆盖 refresh 生命周期，保证登出后 refresh 无法再续签
    ttl = get_settings().refresh_token_expire_days * 24 * 60 * 60
    try:
        await blacklist.add(sid, ttl)
    except BlacklistUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="blacklist unavailable"
        ) from exc


async def refresh_tokens(
    *, refresh_token: str, session: AsyncSession, blacklist: TokenBlacklist
) -> dict:
    """刷新令牌对：校验会话未撤销、用户仍启用，角色以数据库实时值为准（评审 P1-2/P1-3）。"""
    user, sid, roles = await load_active_user(session, blacklist, refresh_token, "refresh")
    # 同会话续签：保持 sid 不变
    return {
        "access_token": create_access_token(user.id, roles, sid),
        "refresh_token": create_refresh_token(user.id, roles, sid),
        "token_type": "bearer",
    }


# ---------------------------------------------------------------- 用户信息 / 角色


async def get_me(session: AsyncSession, *, user_id: UUID) -> dict:
    user = await _get_user(session, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="user inactive or missing"
        )
    return await _user_out(session, user)


async def assign_role(
    session: AsyncSession, *, target_user_id: UUID, role: str, actor_id: UUID | None = None
) -> dict:
    target = await session.scalar(select(User).where(User.id == target_user_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="user not found")
    before_roles = sorted(await _user_roles(session, target_user_id))
    await session.execute(delete(UserRole).where(UserRole.user_id == target_user_id))
    session.add(UserRole(user_id=target_user_id, role=role))
    if actor_id is not None:
        session.add(
            AuditLog(
                actor_user_id=actor_id,
                action="user.role.update",
                object_type="user",
                object_id=str(target_user_id),
                details={
                    "actor_role": "admin",
                    "result": "success",
                    "before_roles": before_roles,
                    "after_roles": [role],
                },
            )
        )
    await session.commit()
    fresh = await _get_user(session, target_user_id)
    assert fresh is not None
    return await _user_out(session, fresh)


# ---------------------------------------------------------------- 班级


def _generate_invite_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


async def _issue_invite(
    session: AsyncSession, class_id: UUID, *, actor_id: UUID | None = None
) -> InviteCode:
    """为班级生成有效邀请码（7 天）；返回 InviteCode 实体，由调用方负责提交。

    传入 ``actor_id`` 时把授课关系判定内嵌进插入语句；匹配 0 行抛 403 且不落库。
    """
    for _ in range(10):
        code = _generate_invite_code()
        exists = await session.get(InviteCode, code)
        if exists is None:
            break
    else:  # pragma: no cover - 6 位字母表碰撞 10 次概率可忽略
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="code generation failed"
        )
    expires_at = _now() + timedelta(days=_INVITE_CODE_TTL_DAYS)
    table = InviteCode.__table__
    allowed: ColumnElement[bool] = true()
    if actor_id is not None:
        allowed = permissions_service.actor_relation_exists(class_id=class_id, actor_id=actor_id)
    stmt = insert(InviteCode).from_select(
        ["code", "class_id", "expires_at", "is_active"],
        select(
            literal(code, type_=table.c.code.type),
            literal(class_id, type_=table.c.class_id.type),
            literal(expires_at, type_=table.c.expires_at.type),
            literal(True, type_=table.c.is_active.type),
        ).where(allowed),
    )
    if (await permissions_service.execute_authorized_write(session, stmt)) == 0:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    return InviteCode(code=code, class_id=class_id, expires_at=expires_at, is_active=True)


async def list_classes(
    session: AsyncSession,
    *,
    actor_id: UUID,
    roles: list[str],
    course_id: UUID | None = None,
) -> list[dict[str, object]]:
    """按当前用户权限范围列出班级（A3-06，供发布页选择目标班）。

    管理员看全部；教师只看自己在本班有 ``class_teachers`` 关系的班；学生只看自己
    加入的班。``course_id`` 只是收窄范围，不给无权限课程开口子——越权课程返回空列表，
    不返回 403 也不泄漏班级是否存在。
    """
    member_alias = aliased(ClassMember)
    stmt = (
        select(
            ClassGroup.id,
            ClassGroup.course_id,
            Course.name,
            ClassGroup.teacher_id,
            User.display_name,
            ClassGroup.name,
            func.count(ClassMember.user_id),
            ClassGroup.created_at,
        )
        .join(Course, Course.id == ClassGroup.course_id)
        .join(User, User.id == ClassGroup.teacher_id)
        .outerjoin(ClassMember, ClassMember.class_id == ClassGroup.id)
        .group_by(
            ClassGroup.id,
            ClassGroup.course_id,
            Course.name,
            ClassGroup.teacher_id,
            User.display_name,
            ClassGroup.name,
            ClassGroup.created_at,
        )
        .order_by(ClassGroup.created_at, ClassGroup.name)
    )
    if course_id is not None:
        stmt = stmt.where(ClassGroup.course_id == course_id)
    if "admin" not in roles:
        if "teacher" in roles:
            stmt = stmt.where(
                select(ClassTeacher.class_id)
                .where(
                    ClassTeacher.class_id == ClassGroup.id,
                    ClassTeacher.teacher_id == actor_id,
                )
                .exists()
            )
        else:
            stmt = stmt.where(
                select(member_alias.class_id)
                .where(
                    member_alias.class_id == ClassGroup.id,
                    member_alias.user_id == actor_id,
                )
                .exists()
            )
    rows = await session.execute(stmt)
    return [
        {
            "id": class_id,
            "course_id": row_course_id,
            "course_name": course_name,
            "teacher_id": teacher_id,
            "teacher_name": teacher_name,
            "name": name,
            "member_count": int(member_count),
            "created_at": created_at,
        }
        for (
            class_id,
            row_course_id,
            course_name,
            teacher_id,
            teacher_name,
            name,
            member_count,
            created_at,
        ) in rows
    ]


async def create_class(
    session: AsyncSession, *, teacher_id: UUID, course_id: UUID, name: str, is_admin: bool = False
) -> dict:
    """创建教学班（A-R3 已确认规则）。

    教师只能在自己负责的课程（``courses.owner_id == teacher_id``）或已有授课
    关系的课程建班；管理员可任意建班。授权通过后，同一事务内创建班级、生成
    初始邀请码并插入 ``(新 class_id, 创建教师 ID)`` 的授课关联，任一步失败
    全部回滚。建班教师立即成为该班初始授课教师。
    """
    # 建班新增 classes 引用，与课程删除共用同一把课程锁
    if not await permissions_service.lock_course(session, course_id=course_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="course not found"
        )
    course = await session.get(Course, course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="course not found"
        )
    if (
        not is_admin
        and course.owner_id != teacher_id
        and not await permissions_service.is_course_teacher(
            session, teacher_id=teacher_id, course_id=course_id
        )
    ):
        # owner 之外：已有授课关系（class_teachers → classes.course_id）才可建班
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a course teacher")
    existing = await session.scalar(
        select(ClassGroup.id).where(ClassGroup.course_id == course_id, ClassGroup.name == name)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="class name taken in course"
        )
    group = ClassGroup(course_id=course_id, teacher_id=teacher_id, name=name)
    session.add(group)
    await session.flush()
    # REQ-M1-005：建班同一事务生成初始邀请码（评审 P2-13）
    invite = await _issue_invite(session, group.id)
    # A-R3：建班事务内同步建立创建教师的初始授课关系
    session.add(
        ClassTeacher(
            class_id=group.id,
            teacher_id=teacher_id,
            created_by=teacher_id,
        )
    )
    await session.commit()
    return {
        "id": group.id,
        "course_id": group.course_id,
        "teacher_id": group.teacher_id,
        "name": group.name,
        "invite_code": invite.code,
    }


async def list_invite_codes(session: AsyncSession, group: ClassGroup) -> list[dict[str, object]]:
    rows = await session.scalars(
        select(InviteCode)
        .where(InviteCode.class_id == group.id)
        .order_by(InviteCode.created_at.desc(), InviteCode.code)
    )
    return [
        {
            "code": row.code,
            "class_id": group.id,
            "class_name": group.name,
            "expires_at": _as_utc(row.expires_at).isoformat(),
            "is_active": row.is_active,
        }
        for row in rows
    ]


async def create_invite_code(
    session: AsyncSession, *, class_id: UUID, teacher_id: UUID, is_admin: bool = False
) -> dict:
    """生成邀请码：管理员或本班授课教师（A-R3 统一权限，不只看旧 teacher_id）。

    入口做一次快速拒绝后，把「操作者仍是本班授课教师」的判定内嵌进插入语句本身；
    撤权事务提交后，在途请求的插入匹配 0 行并 403，不会凭旧权限落库（D 复验
    `after-final-read` 交错）。
    """
    group = await session.get(ClassGroup, class_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="class not found")
    if not is_admin and not await permissions_service.is_class_teacher(
        session, class_id=class_id, teacher_id=teacher_id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    if not is_admin and not await permissions_service.is_class_teacher(
        session, class_id=class_id, teacher_id=teacher_id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    invite = await _issue_invite(session, class_id, actor_id=None if is_admin else teacher_id)
    await session.commit()
    return {
        "code": invite.code,
        "class_id": invite.class_id,
        "expires_at": invite.expires_at.isoformat(),
        "is_active": invite.is_active,
    }


async def join_class(session: AsyncSession, *, code: str, user_id: UUID) -> dict:
    """入班：锁外定位课程 → 持课程锁 → 锁内重读邀请码与成员关系。

    契约第 7 节（D-C04）：入班与发布、提交共用同一线性化点 ``lock_course``，
    避免"入班/退班"与"发布/提交资格校验"交错产生不一致。锁内用
    ``populate_existing`` 重读，确保判定基于数据库当前值而不是会话缓存。
    """
    invite = await session.get(InviteCode, code, populate_existing=True)
    if invite is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="invalid or expired invite code"
        )
    course_id = await session.scalar(
        select(ClassGroup.course_id).where(ClassGroup.id == invite.class_id)
    )
    if course_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="invalid or expired invite code"
        )
    if not await permissions_service.lock_course(session, course_id=course_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="course unavailable")
    invite = await session.get(InviteCode, code, populate_existing=True, with_for_update=True)
    if invite is None or not invite.is_active or _as_utc(invite.expires_at) < _now():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="invalid or expired invite code"
        )
    await _ensure_not_member(session, class_id=invite.class_id, user_id=user_id)
    try:
        session.add(ClassMember(class_id=invite.class_id, user_id=user_id))
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if _is_class_member_conflict(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="already in class"
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="database integrity error"
        ) from exc
    return {"class_id": str(invite.class_id), "joined": True}


async def remove_member(
    session: AsyncSession,
    *,
    class_id: UUID,
    member_id: UUID,
    actor_id: UUID,
    is_admin: bool = False,
) -> None:
    """移除班级成员：管理员或本班授课教师（A-R3 统一权限，不只看旧 teacher_id）。

    删除语句内嵌「操作者仍是本班授课教师」的条件；撤权事务提交后，在途请求的删除
    匹配 0 行并 403，成员关系不变（D 复验 `after-final-read` 交错）。
    """
    group = await session.get(ClassGroup, class_id)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="class not found")
    # 契约第 7 节（D-C04）：退班与发布、提交共用课程锁线性化点。
    # 锁内用 populate_existing 重读班级，保证"刚退班"与"提交资格校验"不会交错。
    if not await permissions_service.lock_course(session, course_id=group.course_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="course unavailable")
    group = await session.get(ClassGroup, class_id, populate_existing=True, with_for_update=True)
    if group is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="class not found")
    if not is_admin and not await permissions_service.is_class_teacher(
        session, class_id=class_id, teacher_id=actor_id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    exists = await session.scalar(
        select(ClassMember.user_id).where(
            ClassMember.class_id == class_id, ClassMember.user_id == member_id
        )
    )
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="member not found")
    if not is_admin and not await permissions_service.is_class_teacher(
        session, class_id=class_id, teacher_id=actor_id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    stmt = delete(ClassMember).where(
        ClassMember.class_id == class_id, ClassMember.user_id == member_id
    )
    if not is_admin:
        stmt = stmt.where(
            permissions_service.actor_relation_exists(class_id=class_id, actor_id=actor_id)
        )
    written = await permissions_service.execute_authorized_write(session, stmt)
    if not is_admin and written == 0:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    await session.commit()


async def revoke_invite_code(
    session: AsyncSession, *, code: str, teacher_id: UUID, is_admin: bool = False
) -> dict:
    """撤销邀请码：管理员或本班授课教师（A-R3 统一权限，不只看旧 teacher_id）。

    更新语句内嵌「操作者仍是本班授课教师」的条件；撤权提交后，在途请求匹配 0 行
    并 403，邀请码状态不变。
    """
    invite = await session.get(InviteCode, code)
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="invite code not found")
    if not is_admin and not await permissions_service.is_class_teacher(
        session, class_id=invite.class_id, teacher_id=teacher_id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    if not is_admin and not await permissions_service.is_class_teacher(
        session, class_id=invite.class_id, teacher_id=teacher_id
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    stmt = update(InviteCode).where(InviteCode.code == code)
    if not is_admin:
        stmt = stmt.where(
            permissions_service.actor_relation_exists(class_id=invite.class_id, actor_id=teacher_id)
        )
    stmt = stmt.values(is_active=False)
    written = await permissions_service.execute_authorized_write(session, stmt)
    if not is_admin and written == 0:
        await session.rollback()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="not a class teacher")
    await session.commit()
    return {
        "code": invite.code,
        "class_id": invite.class_id,
        "expires_at": invite.expires_at.isoformat(),
        "is_active": False,
    }
