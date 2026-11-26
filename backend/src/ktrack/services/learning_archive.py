"""Versioned CSV round trips into a separate class analytics archive."""

import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import CurrentUser
from ..db.learning_models import LearningArchive
from ..db.models import KnowledgePoint
from .audit import write_audit
from .errors import ServiceError
from .learning_access import class_scope, class_students
from .learning_analytics import grade_summary, mastery_table
from .wrong_book import utc_time

MAX_CSV_SIZE = 2_000_000
_HEADER = ("kind", "class_id", "student_id", "knowledge_id", "mastery", "average_score", "attempts")


def _encode(rows: list[list[str]]) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(_HEADER)
    writer.writerows(rows)
    return output.getvalue()


async def export_class(session: AsyncSession, actor: CurrentUser, class_id: UUID) -> str:
    group = await class_scope(session, actor, class_id)
    table = await mastery_table(session, actor, class_id)
    grades = await grade_summary(session, group)
    rows = [["class-v1", str(class_id), "", "", "", "", ""]]
    for cell in table["cells"]:
        value = cell["mastery"]
        rows.append(
            [
                "mastery",
                str(class_id),
                str(cell["student_id"]),
                str(cell["knowledge_id"]),
                "" if value is None else f"{value:.7f}",
                "",
                "",
            ]
        )
    for grade in grades["ranking"]:
        rows.append(
            [
                "grade",
                str(class_id),
                str(grade["student_id"]),
                "",
                "",
                str(grade["average_score"]),
                str(grade["attempts"]),
            ]
        )
    text = _encode(rows)
    if len(text) > MAX_CSV_SIZE:
        raise ServiceError(413, "csv_too_large", "class export exceeds the supported CSV size")
    return text


def _number(raw: str, upper: int, *, integer: bool = False) -> bool:
    if not raw or len(raw) > 32:
        return False
    try:
        value = Decimal(raw)
    except InvalidOperation:
        return False
    return (
        value.is_finite()
        and 0 <= value <= upper
        and ("e" not in raw.lower())
        and ("." not in raw if integer else True)
        and all(char in "0123456789." for char in raw)
    )


def _parse(  # pylint: disable=too-many-locals
    text: str, class_id: UUID, students: set[UUID], points: set[UUID]
) -> list[list[str]]:
    if len(text.encode("utf-8")) > MAX_CSV_SIZE:
        raise ServiceError(413, "csv_too_large", "CSV file is too large")
    result: list[list[str]] = []
    class_text = str(class_id)
    seen: set[tuple[str, UUID, UUID | None]] = set()
    line = 1
    try:
        reader = csv.reader(StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
        if tuple(next(reader, ())) != _HEADER:
            raise ValueError
        line = 2
        metadata = next(reader, [])
        if metadata != ["class-v1", class_text, "", "", "", "", ""]:
            raise ValueError
        result.append(metadata)
        for row in reader:
            line = reader.line_num
            kind, group, student, point, mastery, grade, count = row
            if group != class_text or UUID(student) not in students:
                raise ValueError
            student_id = UUID(student)
            point_id = UUID(point) if point else None
            if kind == "mastery":
                if (
                    point_id not in points
                    or grade
                    or count
                    or (mastery and not _number(mastery, 1))
                ):
                    raise ValueError
            elif kind == "grade":
                if (
                    point
                    or mastery
                    or not _number(grade, 100)
                    or not _number(count, 2**31 - 1, integer=True)
                ):
                    raise ValueError
            else:
                raise ValueError
            key = kind, student_id, point_id
            if key in seen:
                raise ValueError
            seen.add(key)
            result.append(
                [
                    kind,
                    class_text,
                    str(student_id),
                    str(point_id) if point_id else "",
                    mastery,
                    grade,
                    count,
                ]
            )
    except (ValueError, csv.Error) as exc:
        raise ServiceError(
            422, "invalid_csv", "CSV format or class references are invalid", row=line
        ) from exc
    return result


def _archive_out(row: LearningArchive) -> dict[str, Any]:
    return {"id": row.id, "class_id": row.class_id, "created_at": utc_time(row.created_at)}


async def import_class(
    session: AsyncSession, actor: CurrentUser, class_id: UUID, text: str
) -> dict[str, Any]:
    group = await class_scope(session, actor, class_id, write=True)
    students = set(await session.scalars(class_students(class_id)))
    points = set(
        await session.scalars(
            select(KnowledgePoint.id).where(KnowledgePoint.course_id == group.course_id)
        )
    )
    rows = _parse(text, class_id, students, points)
    normalized = _encode(rows)
    digest = sha256(normalized.encode("utf-8")).hexdigest()
    same = await session.scalar(
        select(LearningArchive).where(
            LearningArchive.class_id == class_id, LearningArchive.content_hash == digest
        )
    )
    count = len(rows) - 1
    if same is not None:
        return {**_archive_out(same), "imported": 0, "skipped": count, "errors": []}
    archive = LearningArchive(
        class_id=class_id, imported_by=actor.user_id, content_hash=digest, csv_text=normalized
    )
    session.add(archive)
    await session.flush()
    write_audit(
        session,
        actor_id=actor.user_id,
        action="analytics.archive.import",
        object_type="learning_archive",
        object_id=str(archive.id),
        details={
            "actor_role": "admin" if "admin" in actor.roles else "teacher",
            "result": "success",
            "count": count,
        },
    )
    return {**_archive_out(archive), "imported": count, "skipped": 0, "errors": []}


async def list_archives(
    session: AsyncSession, actor: CurrentUser, class_id: UUID
) -> list[dict[str, Any]]:
    await class_scope(session, actor, class_id)
    rows = await session.scalars(
        select(LearningArchive)
        .where(LearningArchive.class_id == class_id)
        .order_by(LearningArchive.created_at.desc(), LearningArchive.id.desc())
        .limit(100)
    )
    return [_archive_out(row) for row in rows]


async def read_archive(
    session: AsyncSession, actor: CurrentUser, class_id: UUID, archive_id: UUID
) -> str:
    await class_scope(session, actor, class_id)
    text = await session.scalar(
        select(LearningArchive.csv_text).where(
            LearningArchive.class_id == class_id, LearningArchive.id == archive_id
        )
    )
    if text is None:
        raise ServiceError(404, "archive_not_found", "archive not found")
    return text
