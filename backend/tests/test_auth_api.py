"""M1 认证与班级 API 测试（适配组长 W1 基线：UUID 主键 + seed 演示数据）。

SQLite 内存库 + seed_database（demo 用户/课程/班级/知识点）+ 内存黑名单。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from pytest_asyncio import fixture as async_fixture
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.core.security import get_blacklist
from ktrack.db import Base, get_session
from ktrack.db.models import User
from ktrack.db.seed import (
    CLASS_ID,
    COURSE_ID,
    DEMO_PASSWORD,
    STUDENT_ID,
    TEACHER_ID,
    seed_database,
)
from ktrack.main import app
from ktrack.services import auth as auth_service

PASSWORD = "Passw0rd!"


class InMemoryBlacklist:
    def __init__(self) -> None:
        self._items: set[str] = set()

    async def add(self, jti: str, _ttl_seconds: int) -> None:
        self._items.add(jti)

    async def contains(self, jti: str) -> bool:
        return jti in self._items


@async_fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        await seed_database(session)
    blacklist = InMemoryBlacklist()

    async def override_session() -> AsyncIterator:
        async with factory() as session:
            yield session

    async def override_blacklist() -> InMemoryBlacklist:
        return blacklist

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_blacklist] = override_blacklist
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()
    await engine.dispose()


async def _login(client: httpx.AsyncClient, username: str, password: str = DEMO_PASSWORD) -> dict:
    resp = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def _register(client: httpx.AsyncClient, username: str = "newuser01") -> dict:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"username": username, "password": PASSWORD, "display_name": "新学生"},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


class TestRegister:
    async def test_register_defaults_to_student(self, client: httpx.AsyncClient) -> None:
        body = await _register(client)
        assert body["username"] == "newuser01"
        assert body["roles"] == ["student"]
        assert "password_hash" not in body

    async def test_register_duplicate_username_409(self, client: httpx.AsyncClient) -> None:
        await _register(client, "dupuser")
        resp = await client.post(
            "/api/v1/auth/register",
            json={"username": "dupuser", "password": PASSWORD, "display_name": "重复"},
        )
        assert resp.status_code == 409

    async def test_register_short_password_422(self, client: httpx.AsyncClient) -> None:
        resp = await client.post(
            "/api/v1/auth/register",
            json={"username": "weakpass", "password": "123", "display_name": "弱口令"},
        )
        assert resp.status_code == 422


class TestLogin:
    async def test_login_seed_teacher_ok(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        assert tokens["access_token"]
        assert tokens["refresh_token"]
        assert tokens["token_type"] == "bearer"

    async def test_login_wrong_password_401(self, client: httpx.AsyncClient) -> None:
        resp = await client.post(
            "/api/v1/auth/login", json={"username": "teacher_demo", "password": "WrongPass1"}
        )
        assert resp.status_code == 401

    async def test_login_unknown_user_same_401(self, client: httpx.AsyncClient) -> None:
        resp = await client.post(
            "/api/v1/auth/login", json={"username": "no_such_user", "password": "WrongPass1"}
        )
        assert resp.status_code == 401
        assert resp.json()["detail"] == "invalid credentials"  # 防枚举：与密码错同文案

    async def test_login_inactive_user_401(self, client: httpx.AsyncClient) -> None:
        # 禁用 student_demo 后登录必须失败；用例结束恢复，避免污染后续用例
        session_gen = app.dependency_overrides[get_session]()
        session = await anext(session_gen)
        try:
            user = await session.get(User, STUDENT_ID)
            assert user is not None
            user.is_active = False
            await session.commit()
            resp = await client.post(
                "/api/v1/auth/login", json={"username": "student_demo", "password": DEMO_PASSWORD}
            )
            assert resp.status_code == 401
        finally:
            user = await session.get(User, STUDENT_ID)
            user.is_active = True
            await session.commit()
            await session_gen.aclose()


class TestLogoutRefresh:
    async def test_logout_revokes_access_token(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.post("/api/v1/auth/logout", headers=_auth(tokens))
        assert resp.status_code == 204
        resp = await client.get("/api/v1/users/me", headers=_auth(tokens))
        assert resp.status_code == 401

    async def test_refresh_issues_new_pair(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.post(
            "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["access_token"]
        assert body["refresh_token"]

    async def test_access_token_cannot_refresh_401(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.post(
            "/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]}
        )
        assert resp.status_code == 401

    async def test_refresh_without_token_401(self, client: httpx.AsyncClient) -> None:
        resp = await client.post(
            "/api/v1/auth/refresh", json={"refresh_token": "garbage.token.here"}
        )
        assert resp.status_code == 401


class TestMeAndRoles:
    async def test_me_returns_roles_and_classes(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.get("/api/v1/users/me", headers=_auth(tokens))
        assert resp.status_code == 200
        body = resp.json()
        assert body["username"] == "student_demo"
        assert body["roles"] == ["student"]
        assert any(item["id"] == str(CLASS_ID) for item in body["classes"])

    async def test_me_requires_auth_401(self, client: httpx.AsyncClient) -> None:
        resp = await client.get("/api/v1/users/me")
        assert resp.status_code == 401

    async def test_assign_role_by_admin(self, client: httpx.AsyncClient) -> None:
        admin_tokens = await _login(client, "admin_demo")
        resp = await client.put(
            f"/api/v1/users/{STUDENT_ID}/role",
            json={"role": "teacher"},
            headers=_auth(admin_tokens),
        )
        assert resp.status_code == 200
        assert resp.json()["roles"] == ["teacher"]

    async def test_assign_role_forbidden_for_student(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.put(
            f"/api/v1/users/{STUDENT_ID}/role", json={"role": "admin"}, headers=_auth(tokens)
        )
        assert resp.status_code == 403


class TestClasses:
    async def test_teacher_creates_class(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/classes",
            json={"course_id": str(COURSE_ID), "name": "适配测试班"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["name"] == "适配测试班"
        assert body["teacher_id"] == str(TEACHER_ID)

    async def test_create_class_unknown_course_422(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/classes",
            json={"course_id": "99999999-0000-0000-0000-000000000000", "name": "坏课程"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 422

    async def test_create_class_duplicate_name_409(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        payload = {"course_id": str(COURSE_ID), "name": "演示 1 班"}  # seed 已有同名
        resp = await client.post("/api/v1/classes", json=payload, headers=_auth(tokens))
        assert resp.status_code == 409

    async def test_student_cannot_create_class_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.post(
            "/api/v1/classes",
            json={"course_id": str(COURSE_ID), "name": "学生班"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403


class TestInviteAndJoin:
    async def test_teacher_generates_invite_code(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        path = f"/api/v1/classes/{CLASS_ID}/invite-codes"
        headers = _auth(tokens)
        resp = await client.post(path, headers=headers)
        assert resp.status_code == 201
        body = resp.json()
        assert len(body["code"]) == 6
        assert body["is_active"] is True
        revoked = await client.delete(f"/api/v1/invite-codes/{body['code']}", headers=headers)
        assert revoked.status_code == 200, revoked.text
        listed = await client.get(path, headers=headers)
        assert listed.status_code == 200, listed.text
        codes = {row["code"]: row for row in listed.json()}
        assert codes["KT2026"]["class_id"] == str(CLASS_ID)
        assert codes[body["code"]]["is_active"] is False

    async def test_student_cannot_generate_code_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.post(f"/api/v1/classes/{CLASS_ID}/invite-codes", headers=_auth(tokens))
        assert resp.status_code == 403

    async def test_join_class_with_seed_code(self, client: httpx.AsyncClient) -> None:
        await _register(client, "joinuser")
        tokens = await _login(client, "joinuser", PASSWORD)
        resp = await client.post(
            "/api/v1/classes/join", json={"code": "KT2026"}, headers=_auth(tokens)
        )
        assert resp.status_code == 200
        assert resp.json()["joined"] is True

    async def test_join_duplicate_409(self, client: httpx.AsyncClient) -> None:
        # student_demo 已在 seed 班级里
        tokens = await _login(client, "student_demo")
        resp = await client.post(
            "/api/v1/classes/join", json={"code": "KT2026"}, headers=_auth(tokens)
        )
        assert resp.status_code == 409

    async def test_join_invalid_code_400(self, client: httpx.AsyncClient) -> None:
        await _register(client, "badcodeuser")
        tokens = await _login(client, "badcodeuser", PASSWORD)
        resp = await client.post(
            "/api/v1/classes/join", json={"code": "XXXXXX"}, headers=_auth(tokens)
        )
        assert resp.status_code == 400


class TestFullSuiteConcurrencyRegressions:
    """全量测试 D-02/D-03：并发窗口（预查询通过后 DB 冲突）必须转 409 而非 500。"""

    async def test_concurrent_register_window_409(
        self, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # 先真实注册同名用户；再让预查询“假装通过”，模拟两个并发请求都查到不存在
        await _register(client, "ccuser")

        async def _blind(*_args: object, **_kwargs: object) -> None:
            return None

        monkeypatch.setattr(auth_service, "_ensure_username_available", _blind)
        resp = await client.post(
            "/api/v1/auth/register",
            json={"username": "ccuser", "password": PASSWORD, "display_name": "并发"},
        )
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"] == "username taken"
        # 冲突请求回滚后不残留半成品用户
        resp = await client.post(
            "/api/v1/auth/login", json={"username": "ccuser", "password": PASSWORD}
        )
        assert resp.status_code == 200

    async def test_concurrent_join_window_409(
        self, client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # 先让一个学生真实入班，再让重复检查“假装通过”，模拟两个并发 join
        await _register(client, "ccjoinuser")
        tokens = await _login(client, "ccjoinuser", PASSWORD)
        resp = await client.post(
            "/api/v1/classes/join", json={"code": "KT2026"}, headers=_auth(tokens)
        )
        assert resp.status_code == 200

        async def _blind(*_args: object, **_kwargs: object) -> None:
            return None

        monkeypatch.setattr(auth_service, "_ensure_not_member", _blind)
        resp = await client.post(
            "/api/v1/classes/join", json={"code": "KT2026"}, headers=_auth(tokens)
        )
        assert resp.status_code == 409, resp.text
        assert resp.json()["detail"] == "already in class"
        # 失败方事务已回滚，后续仍可正常请求（再登录验证会话未损坏）
        resp = await client.post(
            "/api/v1/classes/join", json={"code": "KT2026"}, headers=_auth(tokens)
        )
        assert resp.status_code == 409

    async def test_remove_member_by_teacher(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.delete(
            f"/api/v1/classes/{CLASS_ID}/members/{STUDENT_ID}", headers=_auth(tokens)
        )
        assert resp.status_code == 204

    async def test_remove_member_not_teacher_403(self, client: httpx.AsyncClient) -> None:
        # 新教师不属于 seed 班级
        await _register(client, "otherteacher")
        await _login(client, "otherteacher", PASSWORD)
        admin_tokens = await _login(client, "admin_demo")
        resp = await client.put(
            f"/api/v1/users/{TEACHER_ID}/role",
            json={"role": "teacher"},
            headers=_auth(admin_tokens),
        )
        assert resp.status_code == 200
        tokens = await _login(client, "otherteacher", PASSWORD)
        resp = await client.delete(
            f"/api/v1/classes/{CLASS_ID}/members/{STUDENT_ID}", headers=_auth(tokens)
        )
        assert resp.status_code == 403

    async def test_revoke_code_then_join_fails(self, client: httpx.AsyncClient) -> None:
        teacher = await _login(client, "teacher_demo")
        created = (
            await client.post(f"/api/v1/classes/{CLASS_ID}/invite-codes", headers=_auth(teacher))
        ).json()
        resp = await client.delete(
            f"/api/v1/invite-codes/{created['code']}", headers=_auth(teacher)
        )
        assert resp.status_code == 200
        assert resp.json()["is_active"] is False
        await _register(client, "revokeuser")
        tokens = await _login(client, "revokeuser", PASSWORD)
        resp = await client.post(
            "/api/v1/classes/join", json={"code": created["code"]}, headers=_auth(tokens)
        )
        assert resp.status_code == 400


class TestReviewRegressions:
    """组长评审 14 项修复的回归测试（P1-2/3/4、P2-13）。"""

    async def test_logout_revokes_refresh_token(self, client: httpx.AsyncClient) -> None:
        # P1-4：登出撤销整个会话，原 refresh 不能再续签
        tokens = await _login(client, "student_demo")
        resp = await client.post("/api/v1/auth/logout", headers=_auth(tokens))
        assert resp.status_code == 204
        resp = await client.post(
            "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert resp.status_code == 401

    async def test_demoted_teacher_old_token_immediately_403(
        self, client: httpx.AsyncClient
    ) -> None:
        # P1-2：教师被降级后，旧令牌立即失去教师权限（鉴权重查数据库角色）
        teacher_tokens = await _login(client, "teacher_demo")
        admin_tokens = await _login(client, "admin_demo")
        resp = await client.put(
            f"/api/v1/users/{TEACHER_ID}/role",
            json={"role": "student"},
            headers=_auth(admin_tokens),
        )
        assert resp.status_code == 200
        resp = await client.post(
            "/api/v1/questions",
            json={
                "course_id": str(COURSE_ID),
                "knowledge_point_id": "40000000-0000-0000-0000-000000000001",
                "code": "Q-DEMOTED",
                "question_type": "fill_blank",
                "stem": "降级后应 403",
                "options": None,
                "correct_answer": {"text": "x"},
                "difficulty": 1,
            },
            headers=_auth(teacher_tokens),
        )
        assert resp.status_code == 403

    async def test_disabled_user_old_token_immediately_401(self, client: httpx.AsyncClient) -> None:
        # P1-3：账号被禁用后，旧令牌访问与刷新均立即失败
        tokens = await _login(client, "teacher_demo")
        session_gen = app.dependency_overrides[get_session]()
        session = await anext(session_gen)
        try:
            user = await session.get(User, TEACHER_ID)
            assert user is not None
            user.is_active = False
            await session.commit()
            resp = await client.get("/api/v1/users/me", headers=_auth(tokens))
            assert resp.status_code == 401
            resp = await client.post(
                "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
            )
            assert resp.status_code == 401
        finally:
            user = await session.get(User, TEACHER_ID)
            user.is_active = True
            await session.commit()
            await session_gen.aclose()

    async def test_create_class_returns_invite_code(self, client: httpx.AsyncClient) -> None:
        # P2-13：建班同一事务生成初始邀请码，学生可用该码入班
        teacher = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/classes",
            json={"course_id": str(COURSE_ID), "name": "评审回归班"},
            headers=_auth(teacher),
        )
        assert resp.status_code == 201
        body = resp.json()
        assert len(body["invite_code"]) == 6
        await _register(client, "invitejoin")
        student = await _login(client, "invitejoin", PASSWORD)
        resp = await client.post(
            "/api/v1/classes/join", json={"code": body["invite_code"]}, headers=_auth(student)
        )
        assert resp.status_code == 200
        assert resp.json()["joined"] is True


async def _make_teacher(client: httpx.AsyncClient, username: str) -> dict:
    """注册新用户并由管理员分配 teacher 角色（A-R3 陌生教师/第二教师场景）。"""
    user = await _register(client, username)
    admin = await _login(client, "admin_demo")
    resp = await client.put(
        f"/api/v1/users/{user['id']}/role",
        json={"role": "teacher"},
        headers=_auth(admin),
    )
    assert resp.status_code == 200, resp.text
    return user


class TestClassCreationRules:
    """A-R3：建班资格 + 事务内初始授课关联。"""

    async def test_owner_creates_class_and_gets_initial_relation(
        self, client: httpx.AsyncClient
    ) -> None:
        tokens = await _login(client, "teacher_demo")
        resp = await client.post(
            "/api/v1/classes",
            json={"course_id": str(COURSE_ID), "name": "A-R3-owner班"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 201
        class_id = resp.json()["id"]
        # 建班教师立即成为新班初始授课教师
        r2 = await client.get(f"/api/v1/classes/{class_id}/teachers", headers=_auth(tokens))
        assert r2.status_code == 200, r2.text
        assert r2.json()[0]["teacher_id"] == str(TEACHER_ID)

    async def test_stranger_teacher_cannot_create_class_403(
        self, client: httpx.AsyncClient
    ) -> None:
        user = await _make_teacher(client, "stranger_teacher")
        tokens = await _login(client, "stranger_teacher", PASSWORD)
        resp = await client.post(
            "/api/v1/classes",
            json={"course_id": str(COURSE_ID), "name": "陌生教师班"},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text
        # 拒绝后不留班级（无部分写入）
        me = await client.get("/api/v1/users/me", headers=_auth(tokens))
        assert user["id"] not in [str(u["id"]) for u in me.json()["classes"]]


class TestClassTeacherManagement:
    """A-R3：管理员/本班教师管理本班授课教师。"""

    async def test_admin_adds_second_teacher_and_full_permissions(
        self, client: httpx.AsyncClient
    ) -> None:
        user = await _make_teacher(client, "teacher_b")
        admin = await _login(client, "admin_demo")
        resp = await client.post(
            f"/api/v1/classes/{CLASS_ID}/teachers",
            json={"teacher_id": user["id"]},
            headers=_auth(admin),
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["teacher_id"] == user["id"]
        # 第二位教师能查看本班
        t = await _login(client, "teacher_b", PASSWORD)
        r2 = await client.get(f"/api/v1/classes/{CLASS_ID}/teachers", headers=_auth(t))
        assert r2.status_code == 200, r2.text
        assert {x["teacher_id"] for x in r2.json()} == {str(TEACHER_ID), user["id"]}
        # 第二位教师能发邀请码（统一按班级授课关系授权）
        r3 = await client.post(f"/api/v1/classes/{CLASS_ID}/invite-codes", headers=_auth(t))
        assert r3.status_code == 201, r3.text
        # 第二位教师（非 owner，但有授课关系）可在同课程建新班并获初始关联
        r4 = await client.post(
            "/api/v1/classes",
            json={"course_id": str(COURSE_ID), "name": "二教师新班"},
            headers=_auth(t),
        )
        assert r4.status_code == 201, r4.text
        r5 = await client.get(f"/api/v1/classes/{r4.json()['id']}/teachers", headers=_auth(t))
        assert r5.json()[0]["teacher_id"] == user["id"]

    async def test_class_teacher_can_add_second_teacher(self, client: httpx.AsyncClient) -> None:
        user = await _make_teacher(client, "teacher_e")
        tokens = await _login(client, "teacher_demo")  # 本班已有授课教师
        resp = await client.post(
            f"/api/v1/classes/{CLASS_ID}/teachers",
            json={"teacher_id": user["id"]},
            headers=_auth(tokens),
        )
        assert resp.status_code == 201, resp.text

    async def test_add_non_teacher_422(self, client: httpx.AsyncClient) -> None:
        admin = await _login(client, "admin_demo")
        resp = await client.post(
            f"/api/v1/classes/{CLASS_ID}/teachers",
            json={"teacher_id": str(STUDENT_ID)},  # 学生不是教师
            headers=_auth(admin),
        )
        assert resp.status_code == 422, resp.text

    async def test_add_duplicate_409(self, client: httpx.AsyncClient) -> None:
        admin = await _login(client, "admin_demo")
        resp = await client.post(
            f"/api/v1/classes/{CLASS_ID}/teachers",
            json={"teacher_id": str(TEACHER_ID)},  # 已是本班授课教师
            headers=_auth(admin),
        )
        assert resp.status_code == 409, resp.text

    async def test_stranger_teacher_cannot_manage_403(self, client: httpx.AsyncClient) -> None:
        await _make_teacher(client, "teacher_c")
        t = await _login(client, "teacher_c", PASSWORD)
        resp = await client.post(
            f"/api/v1/classes/{CLASS_ID}/teachers",
            json={"teacher_id": str(TEACHER_ID)},
            headers=_auth(t),
        )
        assert resp.status_code == 403, resp.text

    async def test_student_cannot_manage_403(self, client: httpx.AsyncClient) -> None:
        tokens = await _login(client, "student_demo")
        resp = await client.post(
            f"/api/v1/classes/{CLASS_ID}/teachers",
            json={"teacher_id": str(TEACHER_ID)},
            headers=_auth(tokens),
        )
        assert resp.status_code == 403, resp.text

    async def test_remove_teacher_revokes_permission(self, client: httpx.AsyncClient) -> None:
        user = await _make_teacher(client, "teacher_d")
        admin = await _login(client, "admin_demo")
        await client.post(
            f"/api/v1/classes/{CLASS_ID}/teachers",
            json={"teacher_id": user["id"]},
            headers=_auth(admin),
        )
        t = await _login(client, "teacher_d", PASSWORD)
        assert (
            await client.get(f"/api/v1/classes/{CLASS_ID}/teachers", headers=_auth(t))
        ).status_code == 200
        resp = await client.delete(
            f"/api/v1/classes/{CLASS_ID}/teachers/{user['id']}", headers=_auth(admin)
        )
        assert resp.status_code == 204, resp.text
        # 移除后旧关系不再放行：查本班、发邀请码都 403
        assert (
            await client.get(f"/api/v1/classes/{CLASS_ID}/teachers", headers=_auth(t))
        ).status_code == 403
        assert (
            await client.post(f"/api/v1/classes/{CLASS_ID}/invite-codes", headers=_auth(t))
        ).status_code == 403

    async def test_remove_missing_404(self, client: httpx.AsyncClient) -> None:
        admin = await _login(client, "admin_demo")
        resp = await client.delete(
            f"/api/v1/classes/{CLASS_ID}/teachers/{STUDENT_ID}", headers=_auth(admin)
        )
        assert resp.status_code == 404, resp.text

    async def test_revoked_teacher_cannot_add_third_teacher(
        self, client: httpx.AsyncClient
    ) -> None:
        """撤权后原教师不能在失权状态下继续写（与 PG 并发撤权探针同一规则）。"""
        user = await _make_teacher(client, "teacher_f")
        admin = await _login(client, "admin_demo")
        await client.post(
            f"/api/v1/classes/{CLASS_ID}/teachers",
            json={"teacher_id": user["id"]},
            headers=_auth(admin),
        )
        t = await _login(client, "teacher_f", PASSWORD)
        third = await _make_teacher(client, "teacher_g")
        assert (
            await client.post(
                f"/api/v1/classes/{CLASS_ID}/teachers",
                json={"teacher_id": third["id"]},
                headers=_auth(t),
            )
        ).status_code == 201
        # 管理员撤销该教师与本班的关系
        assert (
            await client.delete(
                f"/api/v1/classes/{CLASS_ID}/teachers/{user['id']}", headers=_auth(admin)
            )
        ).status_code == 204
        # 失权后添人、发邀请码、移除成员全部 403，且不落库
        assert (
            await client.post(
                f"/api/v1/classes/{CLASS_ID}/teachers",
                json={"teacher_id": user["id"]},
                headers=_auth(t),
            )
        ).status_code == 403
        assert (
            await client.post(f"/api/v1/classes/{CLASS_ID}/invite-codes", headers=_auth(t))
        ).status_code == 403
        r = await client.get(f"/api/v1/classes/{CLASS_ID}/teachers", headers=_auth(admin))
        assert user["id"] not in {x["teacher_id"] for x in r.json()}
