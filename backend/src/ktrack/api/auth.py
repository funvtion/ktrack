"""/api/v1/auth 路由（M1 认证）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import (
    CurrentUser,
    TokenBlacklist,
    _bearer_credentials,
    get_blacklist,
    get_current_user,
    require_roles,
)
from ..db import get_session
from ..services import auth as auth_service
from .common import parse_uuid
from .schemas import LoginIn, RefreshIn, RegisterIn, RoleAssignIn, TokenPairOut, UserOut

router = APIRouter()


@router.post(
    "/auth/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="注册（默认 student）",
)
async def register(
    payload: RegisterIn,
    session: AsyncSession = Depends(get_session),
) -> UserOut:
    data = await auth_service.register_user(
        session,
        username=payload.username,
        password=payload.password,
        display_name=payload.display_name,
    )
    return UserOut(**data)


@router.post("/auth/login", response_model=TokenPairOut, summary="登录（防枚举）")
async def login(
    payload: LoginIn,
    session: AsyncSession = Depends(get_session),
) -> TokenPairOut:
    return TokenPairOut(
        **await auth_service.login_user(
            session, username=payload.username, password=payload.password
        )
    )


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, summary="登出（jti 进黑名单）")
async def logout(
    token: str = Depends(_bearer_credentials),
    blacklist: TokenBlacklist = Depends(get_blacklist),
) -> None:
    await auth_service.logout_user(blacklist, token=token)


@router.post("/auth/refresh", response_model=TokenPairOut, summary="刷新令牌对")
async def refresh(
    payload: RefreshIn,
    session: AsyncSession = Depends(get_session),
    blacklist: TokenBlacklist = Depends(get_blacklist),
) -> TokenPairOut:
    return TokenPairOut(
        **await auth_service.refresh_tokens(
            refresh_token=payload.refresh_token, session=session, blacklist=blacklist
        )
    )


@router.get("/users/me", response_model=UserOut, summary="当前用户信息")
async def me(
    session: AsyncSession = Depends(get_session),
    current: CurrentUser = Depends(get_current_user),
) -> UserOut:
    return UserOut(**await auth_service.get_me(session, user_id=current.user_id))


@router.put("/users/{user_id}/role", response_model=UserOut, summary="分配角色（admin）")
async def assign_role(
    user_id: str,
    payload: RoleAssignIn,
    session: AsyncSession = Depends(get_session),
    _admin: CurrentUser = Depends(require_roles("admin")),
) -> UserOut:
    data = await auth_service.assign_role(
        session, target_user_id=parse_uuid(user_id), role=payload.role, actor_id=_admin.user_id
    )
    return UserOut(**data)
