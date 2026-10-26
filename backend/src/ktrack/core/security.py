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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Protocol
from uuid import UUID, uuid4

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from ..core.config import get_settings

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


def _issue_token(user_id: UUID, roles: list[str], token_type: str, ttl: timedelta) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "roles": roles,
        "type": token_type,
        "jti": str(uuid4()),
        "iat": int(now.timestamp()),
        "exp": int((now + ttl).timestamp()),
    }
    return jwt.encode(payload, get_settings().secret_key, algorithm=_ALGORITHM)


def create_access_token(user_id: UUID, roles: list[str]) -> str:
    return _issue_token(
        user_id, roles, "access", timedelta(minutes=get_settings().access_token_expire_minutes)
    )


def create_refresh_token(user_id: UUID, roles: list[str]) -> str:
    return _issue_token(
        user_id, roles, "refresh", timedelta(days=get_settings().refresh_token_expire_days)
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
    def __init__(self, url: str) -> None:
        import redis.asyncio as aioredis

        self._client = aioredis.from_url(url, decode_responses=True)

    async def add(self, jti: str, ttl_seconds: int) -> None:
        try:
            await self._client.set(f"jti:{jti}", "1", ex=ttl_seconds)
        except Exception as exc:  # noqa: BLE001  # 网络/连接类错误统一映射为不可用
            raise BlacklistUnavailableError("token blacklist unavailable") from exc

    async def contains(self, jti: str) -> bool:
        try:
            return bool(await self._client.exists(f"jti:{jti}"))
        except Exception as exc:  # noqa: BLE001
            raise BlacklistUnavailableError("token blacklist unavailable") from exc


# ---------------------------------------------------------------- 黑名单依赖（可被测试 override）


def get_blacklist() -> TokenBlacklist:
    """进程级单例；测试通过 dependency_overrides 替换为内存实现。"""
    return RedisTokenBlacklist(get_settings().redis_url)


# ---------------------------------------------------------------- 当前用户


@dataclass(frozen=True)
class CurrentUser:
    user_id: UUID
    username: str
    roles: list[str]


def _bearer_credentials(
    credentials: HTTPAuthorizationCredentials | None = Depends(_CREDENTIAL_SCHEME),
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="missing bearer token")
    return credentials.credentials


async def get_current_user(
    token: str = Depends(_bearer_credentials),
    blacklist: TokenBlacklist = Depends(get_blacklist),
) -> CurrentUser:
    try:
        payload = decode_token(token, "access")
    except TokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    jti = payload.get("jti")
    if not isinstance(jti, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token")
    try:
        if await blacklist.contains(jti):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="token revoked")
    except BlacklistUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="blacklist unavailable"
        ) from exc

    sub = payload.get("sub")
    if not isinstance(sub, str) or not _UUID_RE.fullmatch(sub):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid subject")
    roles_raw = payload.get("roles")
    roles = [r for r in roles_raw if isinstance(r, str)] if isinstance(roles_raw, list) else []
    return CurrentUser(user_id=UUID(sub), username=sub, roles=roles)


def require_roles(*roles: str) -> Callable[[CurrentUser], Awaitable[CurrentUser]]:
    async def _checker(current: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not set(current.roles) & set(roles):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="insufficient role")
        return current

    return _checker


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]
TeacherUserDep = Annotated[CurrentUser, Depends(require_roles("teacher", "admin"))]
