# pylint: disable=import-outside-toplevel  # redis 为可选依赖，惰性导入

"""认证安全核心：bcrypt 口令散列、JWT 双令牌、令牌黑名单、RBAC 依赖。

适配组长 W1 基线：主键为 UUID；User 无 ORM relationship，roles 由服务层显式查询。
JWT payload: sub=user_id(UUID str)、roles、type(access|refresh)、jti、iat、exp。
黑名单抽象为 Protocol：Redis 不可用时抛 UnavailableError → 接口层映射 503，
绝不静默放行已登出令牌（执行指南 5.2）。
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Annotated, Protocol
from uuid import UUID, uuid4

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..db import get_session
from ..db.models import User, UserRole

_ALGORITHM = "HS256"
_CREDENTIAL_SCHEME = HTTPBearer(auto_error=False)
_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)

# bcrypt 输入上限 72 字节；超出截断会改变语义，直接拒绝。
_MAX_PASSWORD_BYTES = 72


def hash_password(password: str) -> str:
    if len(password.encode("utf-8")) > _MAX_PASSWORD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="password too long (max 72 bytes)",
        )
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def _issue_token(user_id: UUID, roles: list[str], token_type: str, ttl: timedelta, sid: str) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "roles": roles,
        "type": token_type,
        # sid = 登录会话 ID：access/refresh 共享，登出时一并撤销整个会话（评审 P1-4）
        "sid": sid,
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
    }
    return jwt.encode(payload, get_settings().secret_key, algorithm=_ALGORITHM)


def create_access_token(user_id: UUID, roles: list[str], sid: str) -> str:
    return _issue_token(
        user_id, roles, "access", timedelta(minutes=get_settings().access_token_expire_minutes), sid
    )


def create_refresh_token(user_id: UUID, roles: list[str], sid: str) -> str:
    return _issue_token(
        user_id, roles, "refresh", timedelta(days=get_settings().refresh_token_expire_days), sid
    )


class TokenError(Exception):
    """令牌无效或类型不符。"""


def decode_token(token: str, expected_type: str) -> dict:
    """校验签名、类型与过期时间；非法令牌抛 TokenError。"""
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=[_ALGORITHM])
    except JWTError as exc:
        raise TokenError("invalid token") from exc
    if payload.get("type") != expected_type:
        raise TokenError("token type mismatch")
    return payload


# ---------------------------------------------------------------- 黑名单


class BlacklistUnavailableError(Exception):
    """Redis 不可用：不允许静默放行已登出令牌。"""


class TokenBlacklist(Protocol):
    async def add(self, jti: str, ttl_seconds: int) -> None: ...

    async def contains(self, jti: str) -> bool: ...


class RedisTokenBlacklist:
    """会话级黑名单：以 sid（登录会话 ID）为键，登出时撤销整个会话。"""

    def __init__(self, url: str) -> None:
        import redis.asyncio as aioredis

        self._client = aioredis.from_url(url, decode_responses=True)

    async def add(self, sid: str, ttl_seconds: int) -> None:
        try:
            await self._client.set(f"sid:{sid}", "1", ex=ttl_seconds)
        except Exception as exc:  # noqa: BLE001  # 网络/连接类错误统一映射为不可用
            raise BlacklistUnavailableError("token blacklist unavailable") from exc

    async def contains(self, sid: str) -> bool:
        try:
            return bool(await self._client.exists(f"sid:{sid}"))
        except Exception as exc:  # noqa: BLE001
            raise BlacklistUnavailableError("token blacklist unavailable") from exc

    async def aclose(self) -> None:
        """显式释放 Redis 客户端连接（组长复审第 3 项：应用退出时调用）。"""
        # 关闭阶段的连接错误不影响退出流程
        with suppress(Exception):  # noqa: BLE001
            await self._client.aclose()


# ---------------------------------------------------------------- 黑名单依赖（可被测试 override）


@lru_cache(maxsize=1)
def get_blacklist() -> TokenBlacklist:
    """进程级单例：整个进程只创建一个 Redis 客户端（组长复审第 3 项）。

    生命周期与 FastAPI 应用一致——应用退出时由 main 的 shutdown 钩子调用
    RedisTokenBlacklist.aclose() 关闭。测试通过 dependency_overrides 替换为内存实现。
    """
    return RedisTokenBlacklist(get_settings().redis_url)


# ---------------------------------------------------------------- 当前用户


@dataclass(frozen=True)
class CurrentUser:
    user_id: UUID
    username: str
    roles: list[str]


async def _fetch_roles(session: AsyncSession, user_id: UUID) -> list[str]:
    rows = await session.scalars(select(UserRole.role).where(UserRole.user_id == user_id))
    return list(rows)


def _bearer_credentials(
    credentials: HTTPAuthorizationCredentials | None = Depends(_CREDENTIAL_SCHEME),
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    return credentials.credentials


def _sid_of(payload: dict) -> str:
    sid = payload.get("sid")
    if not isinstance(sid, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token")
    return sid


async def reject_revoked_session(blacklist: TokenBlacklist, sid: str) -> None:
    """会话已被登出撤销 → 401；黑名单服务不可用 → 503（不静默放行）。

    供 get_current_user 与 services/auth（登出/刷新）共用，避免重复实现。
    """
    try:
        if await blacklist.contains(sid):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="token revoked")
    except BlacklistUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="blacklist unavailable"
        ) from exc


async def load_active_user(
    session: AsyncSession,
    blacklist: TokenBlacklist,
    token: str,
    token_type: str,
) -> tuple[User, str, list[str]]:
    """校验令牌 → 会话未撤销 → 用户存在且启用 → 返回 (用户, sid, 实时角色)。

    供 get_current_user 与 services.auth.refresh_tokens 共用（评审 P1-2/P1-3/P1-4）。
    """
    try:
        payload = decode_token(token, token_type)
    except TokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    sid = _sid_of(payload)
    await reject_revoked_session(blacklist, sid)
    sub = payload.get("sub")
    if not isinstance(sub, str) or not _UUID_RE.fullmatch(sub):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid subject")
    # 评审 P1-2/P1-3：鉴权以数据库为准——角色被降级、账号被禁用后旧令牌立即失效
    user = await session.get(User, UUID(sub))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="user inactive or missing"
        )
    roles = await _fetch_roles(session, user.id)
    return user, sid, roles


async def get_current_user(
    token: str = Depends(_bearer_credentials),
    blacklist: TokenBlacklist = Depends(get_blacklist),
    session: AsyncSession = Depends(get_session),
) -> CurrentUser:
    user, _sid, roles = await load_active_user(session, blacklist, token, "access")
    return CurrentUser(user_id=user.id, username=user.username, roles=roles)


def require_roles(*roles: str) -> Callable[[CurrentUser], Awaitable[CurrentUser]]:
    async def _checker(current: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not set(current.roles) & set(roles):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient role")
        return current

    return _checker


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
TeacherUserDep = Annotated[CurrentUser, Depends(require_roles("teacher", "admin"))]
