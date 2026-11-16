"""公共授课权限服务测试（A 授课权限基础批次，MR #10 评审 A-01/A-02 修正）。

SQLite 内存库 + seed_database：验证班级级授课推导、回填幂等、一课多师/一师多课、
仅 owner/仅班级成员不获授课权、owner 与班级教师不同时正确回填班级教师、
撤销后重复初始化不错误恢复 owner 关系、越权 403 与增删接口契约。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pytest_asyncio import fixture as async_fixture
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from ktrack.db import Base
from ktrack.db.models import (
    ClassGroup,
    ClassMember,
    ClassTeacher,
    Course,
    InviteCode,
    RoleName,
    User,
    UserRole,
)
from ktrack.db.seed import (
    CLASS_ID,
    COURSE_ID,
    DEMO_PASSWORD_HASH,
    STUDENT_ID,
    TEACHER_ID,
    seed_database,
)
from ktrack.services import auth as auth_service
from ktrack.services import permissions as perm

ANOTHER_TEACHER_ID = uuid4()
NEW_COURSE_ID = uuid4()
NEW_CLASS_ID = uuid4()


async def _add_user(session: AsyncSession, user_id, username: str, display_name: str) -> None:
    session.add(
        User(
            id=user_id,
            username=username,
            password_hash=DEMO_PASSWORD_HASH,
            display_name=display_name,
        )
    )
    session.add(UserRole(user_id=user_id, role=RoleName.TEACHER.value))
    await session.commit()


@async_fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as s:
        await seed_database(s)
        await _add_user(s, ANOTHER_TEACHER_ID, f"teacher2_{uuid4().hex[:8]}", "第二教师")
        yield s
    await engine.dispose()


class TestBackfill:
    async def test_seed_grants_class_teacher(self, session: AsyncSession) -> None:
        # 演示班建班教师 TEACHER_ID 在 seed 后是演示课程授课教师（班级推导）
        assert await perm.is_course_teacher(session, teacher_id=TEACHER_ID, course_id=COURSE_ID)

    async def test_backfill_idempotent(self, session: AsyncSession) -> None:
        # 演示班关系 seed 已建；再跑一次性回填不应新增
        assert await perm.backfill_class_teachers(session) == 0

    async def test_backfill_from_class_teacher_not_owner(self, session: AsyncSession) -> None:
        # A-02 复现场景：课程 owner 与班级建班教师不同，回填只认班级教师
        session.add(
            Course(
                id=NEW_COURSE_ID,
                code=f"NEW-{uuid4().hex[:6]}",
                name="owner 非教师课程",
                semester="2026-fall",
                owner_id=TEACHER_ID,  # owner
            )
        )
        session.add(
            ClassGroup(
                id=NEW_CLASS_ID,
                course_id=NEW_COURSE_ID,
                teacher_id=ANOTHER_TEACHER_ID,  # 班级实际教师
                name="业务 1 班",
            )
        )
        await session.commit()
        assert await perm.backfill_class_teachers(session) == 1
        # 班级教师获得授课权
        assert (
            await perm.is_course_teacher(
                session, teacher_id=ANOTHER_TEACHER_ID, course_id=NEW_COURSE_ID
            )
            is True
        )
        # owner 不因回填获得授课权
        assert (
            await perm.is_course_teacher(session, teacher_id=TEACHER_ID, course_id=NEW_COURSE_ID)
            is False
        )

    async def test_owner_only_gets_no_teaching_right(self, session: AsyncSession) -> None:
        # 新课程 owner 不自动获得授课权（无论是否重跑 seed）
        session.add(
            Course(
                id=NEW_COURSE_ID,
                code=f"NEW-{uuid4().hex[:6]}",
                name="仅 owner 课程",
                semester="2026-fall",
                owner_id=TEACHER_ID,
            )
        )
        await session.commit()
        assert (
            await perm.is_course_teacher(session, teacher_id=TEACHER_ID, course_id=NEW_COURSE_ID)
            is False
        )
        await seed_database(session)
        assert (
            await perm.is_course_teacher(session, teacher_id=TEACHER_ID, course_id=NEW_COURSE_ID)
            is False
        )

    async def test_class_member_gets_no_teaching_right(self, session: AsyncSession) -> None:
        # STUDENT_ID 是演示班成员，但不是授课教师
        assert (
            await perm.is_course_teacher(session, teacher_id=STUDENT_ID, course_id=COURSE_ID)
            is False
        )

    async def test_seed_rerun_does_not_restore_removed_business_relation(
        self, session: AsyncSession
    ) -> None:
        # A-02：业务班级授课关系被撤销后，重跑 seed_database（重复初始化）
        # 不会重新授权——seed 只插自己的演示班关系，不扫描业务课程。
        session.add(
            Course(
                id=NEW_COURSE_ID,
                code=f"NEW-{uuid4().hex[:6]}",
                name="撤销验证课程",
                semester="2026-fall",
                owner_id=TEACHER_ID,
            )
        )
        session.add(
            ClassGroup(
                id=NEW_CLASS_ID,
                course_id=NEW_COURSE_ID,
                teacher_id=ANOTHER_TEACHER_ID,
                name="撤销验证班",
            )
        )
        await session.commit()
        await perm.add_class_teacher(
            session,
            class_id=NEW_CLASS_ID,
            teacher_id=ANOTHER_TEACHER_ID,
            created_by=TEACHER_ID,
            require_authorization=False,
        )
        assert await perm.remove_class_teacher(
            session,
            class_id=NEW_CLASS_ID,
            teacher_id=ANOTHER_TEACHER_ID,
            require_authorization=False,
        )
        await seed_database(session)
        # 业务班被撤销的关系不会被 seed 恢复
        assert (
            await perm.is_course_teacher(
                session, teacher_id=ANOTHER_TEACHER_ID, course_id=NEW_COURSE_ID
            )
            is False
        )


class TestTeachRelations:
    async def test_one_class_many_teachers(self, session: AsyncSession) -> None:
        # 同班第二位教师：班级—教师多对多（A-01）
        assert (
            await perm.add_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=ANOTHER_TEACHER_ID,
                created_by=TEACHER_ID,
                require_authorization=False,
            )
            is True
        )
        ids = await perm.list_course_teacher_ids(session, course_id=COURSE_ID)
        assert set(ids) == {TEACHER_ID, ANOTHER_TEACHER_ID}
        class_rows = await perm.list_class_teachers(session, class_id=CLASS_ID)
        assert {r["teacher_id"] for r in class_rows} == {TEACHER_ID, ANOTHER_TEACHER_ID}

    async def test_one_course_many_classes(self, session: AsyncSession) -> None:
        # 同课程两个班、不同教师：授课课程由班级推导（A-01）
        session.add(
            ClassGroup(
                id=NEW_CLASS_ID,
                course_id=COURSE_ID,
                teacher_id=ANOTHER_TEACHER_ID,
                name="演示 2 班",
            )
        )
        await session.commit()
        assert await perm.backfill_class_teachers(session) == 1
        ids = await perm.list_course_teacher_ids(session, course_id=COURSE_ID)
        assert set(ids) == {TEACHER_ID, ANOTHER_TEACHER_ID}

    async def test_one_teacher_many_courses(self, session: AsyncSession) -> None:
        session.add(
            Course(
                id=NEW_COURSE_ID,
                code=f"NEW-{uuid4().hex[:6]}",
                name="第二门课",
                semester="2026-fall",
                owner_id=TEACHER_ID,
            )
        )
        session.add(
            ClassGroup(
                id=NEW_CLASS_ID,
                course_id=NEW_COURSE_ID,
                teacher_id=TEACHER_ID,
                name="第二课班级",
            )
        )
        await session.commit()
        await perm.add_class_teacher(
            session,
            class_id=NEW_CLASS_ID,
            teacher_id=TEACHER_ID,
            created_by=TEACHER_ID,
            require_authorization=False,
        )
        courses = await perm.list_teaching_courses(session, teacher_id=TEACHER_ID)
        assert {c["course_id"] for c in courses} == {COURSE_ID, NEW_COURSE_ID}

    async def test_add_duplicate_is_false(self, session: AsyncSession) -> None:
        assert (
            await perm.add_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=TEACHER_ID,
                created_by=TEACHER_ID,
                require_authorization=False,
            )
            is False
        )

    async def test_remove(self, session: AsyncSession) -> None:
        assert (
            await perm.remove_class_teacher(
                session, class_id=CLASS_ID, teacher_id=TEACHER_ID, require_authorization=False
            )
            is True
        )
        assert (
            await perm.is_course_teacher(session, teacher_id=TEACHER_ID, course_id=COURSE_ID)
            is False
        )
        assert (
            await perm.remove_class_teacher(
                session, class_id=CLASS_ID, teacher_id=TEACHER_ID, require_authorization=False
            )
            is False
        )

    async def test_add_and_remove_recheck_actor_relation(self, session: AsyncSession) -> None:
        """授权判定内嵌在写入语句中：操作者失权后不得再增删授课关系（D 并发撤权项）。"""
        third_id = uuid4()
        await _add_user(session, third_id, f"perm_third_{third_id.hex[:8]}", "第三方教师")
        # 撤掉 TEACHER_ID 与本班的唯一关系（模拟管理员撤权）
        assert (
            await perm.remove_class_teacher(
                session, class_id=CLASS_ID, teacher_id=TEACHER_ID, require_authorization=False
            )
            is True
        )
        # 失权后的添人请求：写入语句的授权条件不成立 → 403，且无部分写入
        with pytest.raises(HTTPException) as exc:
            await perm.add_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=third_id,
                created_by=TEACHER_ID,
                actor_id=TEACHER_ID,
            )
        assert exc.value.status_code == 403
        assert await perm.is_class_teacher(session, class_id=CLASS_ID, teacher_id=third_id) is False
        # 管理员重新授予 TEACHER_ID 本班授课关系（不是教师自助请求，故不要求操作者关系）
        assert (
            await perm.add_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=TEACHER_ID,
                created_by=TEACHER_ID,
                require_authorization=False,
            )
            is True
        )
        # 关系恢复后，同一调用成功；随后第三人也有了资格
        assert (
            await perm.add_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=third_id,
                created_by=TEACHER_ID,
                actor_id=TEACHER_ID,
            )
            is True
        )
        assert (
            await perm.remove_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=third_id,
                actor_id=TEACHER_ID,
            )
            is True
        )
        # 再次撤权后，同一教师的删人请求不再生效（返回 False，路由层区分为 403）
        assert (
            await perm.remove_class_teacher(
                session, class_id=CLASS_ID, teacher_id=TEACHER_ID, require_authorization=False
            )
            is True
        )
        assert (
            await perm.remove_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=ANOTHER_TEACHER_ID,
                actor_id=TEACHER_ID,
            )
            is False
        )


class TestEnforce:
    async def test_ensure_allows_teacher(self, session: AsyncSession) -> None:
        await perm.ensure_course_teacher(session, teacher_id=TEACHER_ID, course_id=COURSE_ID)

    async def test_ensure_rejects_non_teacher(self, session: AsyncSession) -> None:
        with pytest.raises(HTTPException) as exc:
            await perm.ensure_course_teacher(session, teacher_id=STUDENT_ID, course_id=COURSE_ID)
        assert exc.value.status_code == 403
        assert exc.value.detail == "not a course teacher"

    async def test_ensure_rejects_missing_course_same_403(self, session: AsyncSession) -> None:
        # 课程不存在与不是授课教师统一 403，不区分
        with pytest.raises(HTTPException) as exc:
            await perm.ensure_course_teacher(
                session, teacher_id=TEACHER_ID, course_id=NEW_COURSE_ID
            )
        assert exc.value.status_code == 403
        assert exc.value.detail == "not a course teacher"

    async def test_list_teachers_with_names(self, session: AsyncSession) -> None:
        rows = await perm.list_course_teachers(session, course_id=COURSE_ID)
        assert len(rows) == 1
        assert rows[0]["teacher_id"] == TEACHER_ID
        assert rows[0]["display_name"] == "演示教师"


class TestRevocationDuringWrite:
    """D 补测：最后一次性授权读取之后撤权，在途请求不得落库。

    用「权限读仍谎报有权、数据库关系已撤销」等价复现 `after-final-read` 交错：
    只要判定仍在 Python 层之后才写，就会落库；判定内嵌进写入语句后必须 403 且无变化。
    """

    async def test_invite_code_not_persisted_after_revocation(
        self, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def always_authorized(*_args, **_kwargs) -> bool:
            return True

        monkeypatch.setattr(perm, "is_class_teacher", always_authorized)
        assert (
            await perm.remove_class_teacher(
                session, class_id=CLASS_ID, teacher_id=TEACHER_ID, require_authorization=False
            )
            is True
        )
        await session.commit()
        before = await session.scalar(
            select(func.count()).select_from(InviteCode).where(InviteCode.class_id == CLASS_ID)
        )
        with pytest.raises(HTTPException) as exc:
            await auth_service.create_invite_code(session, class_id=CLASS_ID, teacher_id=TEACHER_ID)
        assert exc.value.status_code == 403
        await session.rollback()
        after = await session.scalar(
            select(func.count()).select_from(InviteCode).where(InviteCode.class_id == CLASS_ID)
        )
        assert (before, after) == (1, 1)

    async def test_member_removal_not_persisted_after_revocation(
        self, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def always_authorized(*_args, **_kwargs) -> bool:
            return True

        monkeypatch.setattr(perm, "is_class_teacher", always_authorized)
        assert (
            await perm.remove_class_teacher(
                session, class_id=CLASS_ID, teacher_id=TEACHER_ID, require_authorization=False
            )
            is True
        )
        await session.commit()
        with pytest.raises(HTTPException) as exc:
            await auth_service.remove_member(
                session, class_id=CLASS_ID, member_id=STUDENT_ID, actor_id=TEACHER_ID
            )
        assert exc.value.status_code == 403
        await session.rollback()
        member = await session.get(ClassMember, {"class_id": CLASS_ID, "user_id": STUDENT_ID})
        assert member is not None

    async def test_invite_revocation_not_persisted_after_revocation(
        self, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async def always_authorized(*_args, **_kwargs) -> bool:
            return True

        monkeypatch.setattr(perm, "is_class_teacher", always_authorized)
        assert (
            await perm.remove_class_teacher(
                session, class_id=CLASS_ID, teacher_id=TEACHER_ID, require_authorization=False
            )
            is True
        )
        await session.commit()
        invite = await session.get(InviteCode, "KT2026")
        assert invite is not None
        with pytest.raises(HTTPException) as exc:
            await auth_service.revoke_invite_code(session, code="KT2026", teacher_id=TEACHER_ID)
        assert exc.value.status_code == 403
        await session.rollback()
        invite = await session.get(InviteCode, "KT2026")
        assert invite is not None and invite.is_active is True


class TestConcurrentDuplicateGrant:
    """D 补测：两条请求同时添加同一教师，后到的一方要 409 而不是 500。"""

    async def test_duplicate_insert_conflict_returns_false(
        self, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        target = ANOTHER_TEACHER_ID
        assert (
            await perm.add_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=target,
                created_by=TEACHER_ID,
                require_authorization=False,
            )
            is True
        )
        await session.commit()
        duplicate_checks = 0
        original_scalar = AsyncSession.scalar

        async def race_duplicate_check(self, statement, *args, **kwargs):
            """首次重复检查谎报「不存在」，模拟两个请求同时通过查重后再写入。"""
            nonlocal duplicate_checks
            compiled = str(statement)
            if "class_teachers" in compiled:
                duplicate_checks += 1
                if duplicate_checks == 1:
                    return None
            return await original_scalar(self, statement, *args, **kwargs)

        monkeypatch.setattr(AsyncSession, "scalar", race_duplicate_check)
        assert (
            await perm.add_class_teacher(
                session,
                class_id=CLASS_ID,
                teacher_id=target,
                created_by=TEACHER_ID,
                require_authorization=False,
            )
            is False
        )
        count = await session.scalar(
            select(func.count())
            .select_from(ClassTeacher)
            .where(ClassTeacher.class_id == CLASS_ID, ClassTeacher.teacher_id == target)
        )
        assert count == 1


class TestCourseLock:
    """M2 写入口的公共课程锁入口契约（SQLite 忽略 FOR UPDATE，只验调用与返回）。"""

    async def test_lock_existing_course_returns_true(self, session: AsyncSession) -> None:
        assert await perm.lock_course(session, course_id=COURSE_ID) is True

    async def test_lock_missing_course_returns_false(self, session: AsyncSession) -> None:
        # 课程不存在返回 False，由调用方按权限契约统一 403，不做存在性探测
        assert await perm.lock_course(session, course_id=NEW_COURSE_ID) is False

    async def test_lock_does_not_open_or_close_transaction(self, session: AsyncSession) -> None:
        # 只发一条加锁查询：不 commit、不 rollback，调用后同一 session 仍可继续读写
        assert await perm.lock_course(session, course_id=COURSE_ID) is True
        session.add(
            ClassGroup(id=NEW_CLASS_ID, course_id=COURSE_ID, teacher_id=TEACHER_ID, name="锁后建班")
        )
        await session.flush()
        assert await session.get(ClassGroup, NEW_CLASS_ID) is not None
        await session.rollback()
