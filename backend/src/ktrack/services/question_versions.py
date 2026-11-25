"""题目版本读写（契约 2.9 / 3.2）。

写入时机（组长冻结口径）：只有**正式题内容变更**才追加版本行——教师申请被批准、
管理员直接建题/改题、管理员 CSV 导入每一行。状态变更（发布/停用）与软删不写版本，
因为版本行冻结的是题干/选项/答案/知识点/难度这 6 个内容字段。

历史题（M4 之前写入、没有版本行）读取时返回空版本号，申请基准只能走
``base_content_hash``；这是契约 3.1「版本号或内容摘要二选一」的由来。
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Question, QuestionVersion
from .question_content import content_snapshot, hash_for_question


def current_hash(question: Question) -> str:
    """题目**当前**内容摘要（不读版本表，历史题也有值）。"""
    return hash_for_question(question)


async def latest_version_no(session: AsyncSession, *, question_id: UUID) -> int | None:
    """最新版本号；历史题（无版本行）返回 ``None``。"""
    value = await session.scalar(
        select(func.max(QuestionVersion.version_no)).where(
            QuestionVersion.question_id == question_id
        )
    )
    return int(value) if value is not None else None


async def version_id_for_hash(
    session: AsyncSession, *, question_id: UUID, content_hash: str
) -> UUID | None:
    """内容摘要对应的版本行 ID；无版本的历史题返回 ``None``。

    发布快照用它写 ``publication_items.source_version_id``：草稿基准已经与当前内容
    逐项比对一致，按摘要取行即可拿到教师确认过的那个版本，不会把“有版本的新题”
    误当成历史题丢掉来源。
    """
    return await session.scalar(
        select(QuestionVersion.id)
        .where(
            QuestionVersion.question_id == question_id,
            QuestionVersion.content_hash == content_hash,
        )
        .order_by(QuestionVersion.version_no.desc())
        .limit(1)
    )


async def baseline(session: AsyncSession, *, question: Question) -> tuple[int | None, str]:
    """返回 (最新版本号, 当前内容摘要)，供申请基准判定。"""
    return await latest_version_no(session, question_id=question.id), current_hash(question)


async def append_version(
    session: AsyncSession,
    *,
    question: Question,
    changed_fields: list[str],
    created_by: UUID,
    source_request_id: UUID | None = None,
) -> QuestionVersion:
    """为题目当前内容追加一行版本；只 ``add+flush``，提交由调用方控制。"""
    latest = await latest_version_no(session, question_id=question.id)
    row = QuestionVersion(
        question_id=question.id,
        course_id=question.course_id,
        version_no=(latest or 0) + 1,
        **content_snapshot(question),
        content_hash=current_hash(question),
        changed_fields=list(changed_fields),
        source_request_id=source_request_id,
        created_by=created_by,
    )
    session.add(row)
    await session.flush()
    return row


async def list_versions(session: AsyncSession, *, question_id: UUID) -> list[dict[str, Any]]:
    """按版本号升序返回版本行（只暴露摘要与变更字段，不外泄内容本身）。"""
    rows = (
        await session.scalars(
            select(QuestionVersion)
            .where(QuestionVersion.question_id == question_id)
            .order_by(QuestionVersion.version_no)
        )
    ).all()
    return [
        {
            "version_no": row.version_no,
            "content_hash": row.content_hash,
            "changed_fields": list(row.changed_fields or []),
            "source_request_id": row.source_request_id,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
