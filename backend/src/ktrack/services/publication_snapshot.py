"""M4 发布快照读取服务（A 提供，B 的判分与展示共用）。

契约（A 侧第 4 节，B 不得自行 SELECT ``publication_items``）：

- :func:`resolve_publication_course`：**锁外定位**，只取 ``course_id`` 供调用方加课程锁；
  不得把返回值当作授权依据，锁内必须重新读取快照。
- :func:`is_eligible` / :func:`check_submission_eligibility`：至少属于一个目标班当前成员。
- :func:`load_for_grading`：判分用，含标准答案。
- :func:`load_for_student`：提交前展示用，返回独立 DTO，**没有答案与解析字段**。
- :func:`load_for_result`：提交成功后本人查看用，含标准答案与解析（本期恒 ``None``）。

共同约束：

- 只读：不 ``begin`` / ``commit`` / ``rollback``，不加锁，不调用外部网络或 LLM。
- 调用方必须已在同一事务内持有课程锁（:func:`ktrack.services.permissions.lock_course`），
  并在锁内调用本模块，才能保证资格与快照不被并发修改。
- 发布后题库改题或停用不影响本模块输出：快照行写入后不可变。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ClassMember, Publication, PublicationItem, PublicationTarget

# 不存在与无资格统一用同一 403，避免按 publication_id 探测发布是否存在。
NOT_ACCESSIBLE_DETAIL = "publication not accessible"


@dataclass(frozen=True)
class SnapshotItem:
    """判分与提交后查看用题目快照；含标准答案与解析。"""

    item_id: UUID
    position: int
    source_question_id: UUID
    source_version_id: UUID | None
    knowledge_point_id: UUID
    question_type: str
    stem: str
    options: dict[str, Any] | None
    correct_answer: dict[str, Any]
    explanation: str | None
    difficulty: int
    score: Decimal


@dataclass(frozen=True)
class StudentSnapshotItem:
    """提交前展示用题目快照；**刻意不含** ``correct_answer`` 与 ``explanation``。"""

    item_id: UUID
    position: int
    source_question_id: UUID
    knowledge_point_id: UUID
    question_type: str
    stem: str
    options: dict[str, Any] | None
    difficulty: int
    score: Decimal


@dataclass(frozen=True)
class PublicationSnapshot:
    """含答案的整卷快照（判分、提交后查看、教师查看均使用）。"""

    publication_id: UUID
    course_id: UUID
    title: str
    version_no: int
    grading_version: str
    total_score: Decimal
    items: tuple[SnapshotItem, ...]


@dataclass(frozen=True)
class StudentPublicationSnapshot:
    """学生可见整卷快照；DTO 层已无答案与解析字段，避免置 ``None`` 泄漏形状。"""

    publication_id: UUID
    course_id: UUID
    title: str
    version_no: int
    total_score: Decimal
    items: tuple[StudentSnapshotItem, ...]


async def resolve_publication_course(session: AsyncSession, *, publication_id: UUID) -> UUID:
    """锁外定位发布所属课程，仅用于调用方随后加课程锁。

    查不到抛 403（与无权限同一状态，避免探测）。调用方持锁后必须重新调用
    ``load_*``，不得使用锁外读到的任何快照内容。
    """
    course_id = await session.scalar(
        select(Publication.course_id).where(Publication.id == publication_id)
    )
    if course_id is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_ACCESSIBLE_DETAIL)
    return course_id


async def is_eligible(session: AsyncSession, *, publication_id: UUID, user_id: UUID) -> bool:
    """``user_id`` 当前是否至少属于一个目标班。

    供学生列表的 ``can_submit`` 与 ``submitted`` 汇总使用；提交事务内仍需调用
    :func:`check_submission_eligibility` 做一次锁内校验。
    """
    row = await session.execute(
        select(literal(1))
        .select_from(PublicationTarget)
        .join(ClassMember, ClassMember.class_id == PublicationTarget.class_id)
        .where(
            PublicationTarget.publication_id == publication_id,
            ClassMember.user_id == user_id,
        )
        .limit(1)
    )
    return row.first() is not None


async def check_submission_eligibility(
    session: AsyncSession, *, publication_id: UUID, user_id: UUID
) -> None:
    """至少属于一个目标班，否则 403；须在课程锁内调用。"""
    if not await is_eligible(session, publication_id=publication_id, user_id=user_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_ACCESSIBLE_DETAIL)


async def _load_publication(session: AsyncSession, *, publication_id: UUID) -> Publication:
    publication = await session.scalar(select(Publication).where(Publication.id == publication_id))
    if publication is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=NOT_ACCESSIBLE_DETAIL)
    return publication


async def _load_items(session: AsyncSession, *, publication_id: UUID) -> list[PublicationItem]:
    return list(
        await session.scalars(
            select(PublicationItem)
            .where(PublicationItem.publication_id == publication_id)
            .order_by(PublicationItem.position)
        )
    )


def _snapshot_item(item: PublicationItem) -> SnapshotItem:
    return SnapshotItem(
        item_id=item.id,
        position=item.position,
        source_question_id=item.source_question_id,
        source_version_id=item.source_version_id,
        knowledge_point_id=item.knowledge_point_id,
        question_type=item.question_type,
        stem=item.stem,
        options=item.options,
        correct_answer=item.correct_answer,
        explanation=item.explanation,
        difficulty=item.difficulty,
        score=item.score,
    )


def _student_item(item: PublicationItem) -> StudentSnapshotItem:
    return StudentSnapshotItem(
        item_id=item.id,
        position=item.position,
        source_question_id=item.source_question_id,
        knowledge_point_id=item.knowledge_point_id,
        question_type=item.question_type,
        stem=item.stem,
        options=item.options,
        difficulty=item.difficulty,
        score=item.score,
    )


def _answerable_snapshot(
    publication: Publication, items: list[PublicationItem]
) -> PublicationSnapshot:
    """把发布行与快照项组装成含答案的整卷快照。"""
    return PublicationSnapshot(
        publication_id=publication.id,
        course_id=publication.course_id,
        title=publication.title,
        version_no=publication.version_no,
        grading_version=publication.grading_version,
        total_score=publication.total_score,
        items=tuple(_snapshot_item(item) for item in items),
    )


async def _load_answerable_snapshot(
    session: AsyncSession, *, publication_id: UUID, user_id: UUID
) -> PublicationSnapshot:
    """含答案快照的共用实现：资格复查 → 读发布 → 按题序读快照项。"""
    await check_submission_eligibility(session, publication_id=publication_id, user_id=user_id)
    publication = await _load_publication(session, publication_id=publication_id)
    items = await _load_items(session, publication_id=publication_id)
    return _answerable_snapshot(publication, items)


async def load_for_grading(
    session: AsyncSession, *, publication_id: UUID, user_id: UUID
) -> PublicationSnapshot:
    """判分用整卷快照（含答案）；锁内调用，内部复查存在性与目标班资格。

    新提交必须满足**当前**目标班资格，因此本函数保留资格检查；退班后不再返回快照。
    """
    return await _load_answerable_snapshot(session, publication_id=publication_id, user_id=user_id)


async def load_for_result(
    session: AsyncSession, *, publication_id: UUID, user_id: UUID
) -> PublicationSnapshot:
    """提交成功后本人查看结果用（含答案与解析），**不检查当前目标班资格**。

    与 :func:`load_for_grading` 的差别只有资格：学生成功提交后退出全部目标班，
    仍必须能查看本人既有结果，因此本函数不做目标班资格判定。
    ``user_id`` 仅用于调用方传参与日志，**不参与归属判定**：调用方必须先在课程锁内
    确认读取权（本人已成功提交该发布、或为该目标班当前授课教师、或管理员），
    再调用本函数；否则会把答案暴露给无读取权的人。
    解析为本期 ``None``，页面显示「暂无解析」。
    """
    # 签名保留 user_id 是为了与其余 load_* 一致、便于调用方统一传参；
    # 归属判定在调用方锁内完成，本函数不使用该值。
    del user_id
    publication = await _load_publication(session, publication_id=publication_id)
    items = await _load_items(session, publication_id=publication_id)
    return _answerable_snapshot(publication, items)


async def load_for_student(
    session: AsyncSession, *, publication_id: UUID, user_id: UUID
) -> StudentPublicationSnapshot:
    """提交前展示用整卷快照；DTO 无答案与解析字段，HTTP 层也不得补回。"""
    await check_submission_eligibility(session, publication_id=publication_id, user_id=user_id)
    publication = await _load_publication(session, publication_id=publication_id)
    items = await _load_items(session, publication_id=publication_id)
    return StudentPublicationSnapshot(
        publication_id=publication.id,
        course_id=publication.course_id,
        title=publication.title,
        version_no=publication.version_no,
        total_score=publication.total_score,
        items=tuple(_student_item(item) for item in items),
    )
