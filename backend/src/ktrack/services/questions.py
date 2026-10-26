# pylint: disable=not-callable,too-many-locals

"""M3 题库与组卷业务编排（适配组长 W1 模型：Question 单表、UUID、JSON dict 答案）。

options/correct_answer JSON 结构（M3 冻结，判分方 M4 复用）：
- single_choice:  options={"choices": [...]}      correct_answer={"choice": "A"}
- multiple_choice: options={"choices": [...]}     correct_answer={"choices": ["A","C"]}
- true_false:     options=None                    correct_answer={"answer": True}
- fill_blank:     options=None                    correct_answer={"text": "..."}
"""

from __future__ import annotations

import csv
import io
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    Course,
    KnowledgePoint,
    Question,
    QuestionStatus,
    QuestionType,
    Test,
    TestQuestion,
)

_PUBLISHED = QuestionStatus.PUBLISHED.value


def _question_out(q: Question) -> dict:
    return {
        "id": q.id,
        "course_id": q.course_id,
        "knowledge_point_id": q.knowledge_point_id,
        "code": q.code,
        "question_type": q.question_type,
        "stem": q.stem,
        "options": q.options,
        "correct_answer": q.correct_answer,
        "difficulty": q.difficulty,
        "status": q.status,
        "created_at": q.created_at.isoformat(),
    }


# ---------------------------------------------------------------- 答案一致性校验


def validate_answer(question_type: str, options: dict | None, correct_answer: dict) -> None:
    """答案与选项一致性校验，不合法抛 422。"""
    if question_type == QuestionType.SINGLE_CHOICE.value:
        choices = (options or {}).get("choices")
        choice = (correct_answer or {}).get("choice")
        if not isinstance(choices, list) or not choices or choice not in choices:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="single_choice: correct_answer.choice 必须是 options.choices 之一",
            )
    elif question_type == QuestionType.MULTIPLE_CHOICE.value:
        choices = (options or {}).get("choices")
        answers = (correct_answer or {}).get("choices")
        if (
            not isinstance(choices, list)
            or not choices
            or not isinstance(answers, list)
            or not answers
            or not set(answers) <= set(choices)
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="multiple_choice: correct_answer.choices 必须是 options.choices 的非空子集",
            )
    elif question_type == QuestionType.TRUE_FALSE.value:
        if not isinstance((correct_answer or {}).get("answer"), bool):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="true_false: correct_answer.answer 必须是布尔值",
            )
    elif question_type == QuestionType.FILL_BLANK.value:
        text = (correct_answer or {}).get("text")
        if not isinstance(text, str) or not text.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="fill_blank: correct_answer.text 不能为空",
            )


async def _get_question(session: AsyncSession, question_id: UUID) -> Question:
    q = await session.get(Question, question_id)
    if q is None or q.is_deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="question not found")
    return q


async def _require_kp(session: AsyncSession, knowledge_point_id: UUID) -> KnowledgePoint:
    kp = await session.get(KnowledgePoint, knowledge_point_id)
    if kp is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="knowledge point not found"
        )
    return kp


async def _require_course(session: AsyncSession, course_id: UUID) -> Course:
    course = await session.get(Course, course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="course not found"
        )
    return course


# ---------------------------------------------------------------- 题目 CRUD


async def create_question(
    session: AsyncSession,
    *,
    course_id: UUID,
    knowledge_point_id: UUID,
    code: str,
    question_type: str,
    stem: str,
    options: dict | None,
    correct_answer: dict,
    difficulty: int,
    created_by: UUID,
) -> dict:
    await _require_course(session, course_id)
    await _require_kp(session, knowledge_point_id)
    validate_answer(question_type, options, correct_answer)
    dup = await session.scalar(
        select(Question.id).where(
            Question.course_id == course_id, Question.code == code, Question.is_deleted.is_(False)
        )
    )
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="question code taken in course"
        )
    q = Question(
        course_id=course_id,
        knowledge_point_id=knowledge_point_id,
        created_by=created_by,
        code=code,
        question_type=question_type,
        stem=stem,
        options=options,
        correct_answer=correct_answer,
        difficulty=difficulty,
        status=QuestionStatus.DRAFT.value,
    )
    session.add(q)
    await session.commit()
    fresh = await _get_question(session, q.id)
    return _question_out(fresh)


async def update_question(
    session: AsyncSession,
    *,
    question_id: UUID,
    knowledge_point_id: UUID,
    code: str,
    question_type: str,
    stem: str,
    options: dict | None,
    correct_answer: dict,
    difficulty: int,
) -> dict:
    q = await _get_question(session, question_id)
    await _require_kp(session, knowledge_point_id)
    validate_answer(question_type, options, correct_answer)
    q.knowledge_point_id = knowledge_point_id
    q.code = code
    q.question_type = question_type
    q.stem = stem
    q.options = options
    q.correct_answer = correct_answer
    q.difficulty = difficulty
    await session.commit()
    fresh = await _get_question(session, question_id)
    return _question_out(fresh)


async def list_questions(
    session: AsyncSession,
    *,
    course_id: UUID | None,
    knowledge_point_id: UUID | None,
    difficulty: int | None,
    question_type: str | None,
    code: str | None,
    status_: str | None,
    page: int,
    page_size: int,
) -> dict:
    stmt = select(Question).where(Question.is_deleted.is_(False))
    if course_id is not None:
        stmt = stmt.where(Question.course_id == course_id)
    if knowledge_point_id is not None:
        stmt = stmt.where(Question.knowledge_point_id == knowledge_point_id)
    if difficulty is not None:
        stmt = stmt.where(Question.difficulty == difficulty)
    if question_type is not None:
        stmt = stmt.where(Question.question_type == question_type)
    if code:
        stmt = stmt.where(Question.code.contains(code))
    if status_ is not None:
        stmt = stmt.where(Question.status == status_)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = await session.scalars(
        stmt.order_by(Question.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    return {
        "items": [_question_out(q) for q in rows],
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }


async def delete_question(session: AsyncSession, *, question_id: UUID) -> None:
    """软删：is_deleted=true + status=retired；被试卷引用返回 409（REQ-M3-006）。"""
    q = await _get_question(session, question_id)
    ref = await session.scalar(
        select(TestQuestion.id).where(TestQuestion.question_id == question_id).limit(1)
    )
    if ref is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="question referenced by a test"
        )
    q.is_deleted = True
    q.status = QuestionStatus.RETIRED.value
    await session.commit()


# ---------------------------------------------------------------- 统计


async def question_stats(session: AsyncSession, *, knowledge_point_id: UUID) -> dict:
    kp = await session.get(KnowledgePoint, knowledge_point_id)
    if kp is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="kp not found")
    by_difficulty: dict[str, int] = {}
    by_type: dict[str, int] = {}
    diff_rows = await session.execute(
        select(Question.difficulty, func.count())
        .where(Question.knowledge_point_id == knowledge_point_id, Question.is_deleted.is_(False))
        .group_by(Question.difficulty)
    )
    for difficulty, count in diff_rows:
        by_difficulty[str(difficulty)] = count
    type_rows = await session.execute(
        select(Question.question_type, func.count())
        .where(Question.knowledge_point_id == knowledge_point_id, Question.is_deleted.is_(False))
        .group_by(Question.question_type)
    )
    for qtype, count in type_rows:
        by_type[qtype] = count
    return {
        "knowledge_point_id": knowledge_point_id,
        "knowledge_point_name": kp.name,
        "by_difficulty": by_difficulty,
        "by_type": by_type,
    }


# ---------------------------------------------------------------- 组卷与试卷


async def generate_test(
    session: AsyncSession,
    *,
    knowledge_point_id: UUID,
    difficulty_quotas: list[dict],
) -> dict:
    """按知识点 + 难度配额抽已发布题目，无重复；配额不足返回冲突原因而非部分成功。"""
    await _require_kp(session, knowledge_point_id)
    selected: list[Question] = []
    selected_ids: set[UUID] = set()
    problems: list[str] = []
    for quota in difficulty_quotas:
        difficulty = quota["difficulty"]
        need = quota["count"]
        candidates = await session.scalars(
            select(Question).where(
                Question.knowledge_point_id == knowledge_point_id,
                Question.difficulty == difficulty,
                Question.status == _PUBLISHED,
                Question.is_deleted.is_(False),
            )
        )
        pool = [q for q in candidates if q.id not in selected_ids]
        if len(pool) < need:
            problems.append(f"难度 {difficulty} 可用题不足：需要 {need}，仅 {len(pool)} 道")
            take = pool
        else:
            take = pool[:need]
        selected.extend(take)
        selected_ids.update(q.id for q in take)

    if problems:
        return {"questions": [], "total_count": 0, "conflict_reason": "；".join(problems)}
    return {
        "questions": [
            {
                "id": q.id,
                "code": q.code,
                "question_type": q.question_type,
                "stem": q.stem,
                "options": q.options,
                "difficulty": q.difficulty,
            }
            for q in selected
        ],
        "total_count": len(selected),
        "conflict_reason": None,
    }


async def create_test(
    session: AsyncSession,
    *,
    teacher_id: UUID,
    title: str,
    question_ids: list[UUID],
    total_score: int,
) -> dict:
    """保存试卷：记录题序与每题分值（总分按题数均摊，余数加给前几题）。"""
    if len(set(question_ids)) != len(question_ids):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="题目重复")
    questions: list[Question] = []
    for qid in question_ids:
        q = await session.get(Question, qid)
        if q is None or q.is_deleted:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"题目不存在: {qid}"
            )
        questions.append(q)
    n = len(questions)
    base, remainder = divmod(total_score, n)
    test = Test(title=title, teacher_id=teacher_id, total_score=total_score, question_count=n)
    session.add(test)
    await session.flush()
    for position, q in enumerate(questions, start=1):
        score = base + (1 if position <= remainder else 0)
        session.add(TestQuestion(test_id=test.id, question_id=q.id, position=position, score=score))
    await session.commit()
    fresh = await _get_test(session, test.id)
    assert fresh is not None
    return fresh


async def _get_test(session: AsyncSession, test_id: UUID) -> dict | None:
    test = await session.get(Test, test_id)
    if test is None:
        return None
    rows = await session.execute(
        select(TestQuestion, Question.code, Question.question_type, Question.stem)
        .join(Question, Question.id == TestQuestion.question_id)
        .where(TestQuestion.test_id == test_id)
        .order_by(TestQuestion.position)
    )
    return {
        "id": test.id,
        "title": test.title,
        "total_score": test.total_score,
        "question_count": test.question_count,
        "status": test.status,
        "questions": [
            {
                "id": tq.id,
                "question_id": tq.question_id,
                "position": tq.position,
                "score": tq.score,
                "code": code,
                "question_type": qtype,
                "stem": stem,
            }
            for tq, code, qtype, stem in rows
        ],
    }


# ---------------------------------------------------------------- CSV 导入

CSV_COLUMNS = [
    "question_type",
    "code",
    "stem",
    "knowledge_point_code",
    "options",
    "correct_answer",
    "difficulty",
]


def _split(value: str, sep: str) -> list[str]:
    return [part.strip() for part in value.split(sep) if part.strip()]


# CSV 导入逐行校验分支较多；每行独立收集错误，保持单函数便于事务控制
# pylint: disable=too-many-branches,too-many-statements
async def import_questions_csv(
    session: AsyncSession,
    *,
    content: bytes,
    course_id: UUID,
    created_by: UUID,
) -> dict:
    """逐行导入：知识点按 (course_id, code) 映射；非法行记录行级错误不中断。"""
    try:
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames is None or set(CSV_COLUMNS) - set(reader.fieldnames):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"CSV 列必须包含: {', '.join(CSV_COLUMNS)}",
            )
        rows = list(reader)
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="CSV 必须是 UTF-8 编码"
        ) from exc

    await _require_course(session, course_id)
    codes = {
        row.get("knowledge_point_code", "").strip()
        for row in rows
        if row.get("knowledge_point_code", "").strip()
    }
    kp_map: dict[str, UUID] = {}
    if codes:
        found = await session.execute(
            select(KnowledgePoint.code, KnowledgePoint.id).where(
                KnowledgePoint.course_id == course_id, KnowledgePoint.code.in_(codes)
            )
        )
        kp_map = {}
        for kp_code, kp_id in found:
            kp_map[kp_code] = kp_id

    created = 0
    errors: list[dict] = []
    for index, row in enumerate(rows, start=2):  # 行号从 2 起（表头占 1）
        try:
            qtype = row.get("question_type", "").strip()
            code = row.get("code", "").strip()
            stem = row.get("stem", "").strip()
            difficulty = int(row.get("difficulty", "").strip())
            kp_code = row.get("knowledge_point_code", "").strip()
            raw_answer = row.get("correct_answer", "").strip()
            if not qtype or not code or not stem or not raw_answer or not kp_code:
                raise ValueError(
                    "必填列缺失（question_type/code/stem/knowledge_point_code/correct_answer）"
                )
            if difficulty not in range(1, 6):
                raise ValueError("difficulty 必须在 1-5")
            if kp_code not in kp_map:
                raise ValueError(f"知识点编码不存在: {kp_code}")
            if qtype in (
                QuestionType.SINGLE_CHOICE.value,
                QuestionType.MULTIPLE_CHOICE.value,
            ):
                choices = _split(row.get("options", ""), "|") or None
                options = {"choices": choices} if choices else None
            else:
                options = None
            if qtype == QuestionType.SINGLE_CHOICE.value:
                correct_answer: dict = {"choice": raw_answer}
            elif qtype == QuestionType.MULTIPLE_CHOICE.value:
                correct_answer = {"choices": _split(raw_answer, "|")}
            elif qtype == QuestionType.TRUE_FALSE.value:
                if raw_answer not in ("true", "false"):
                    raise ValueError("判断题 correct_answer 只能是 true/false")
                correct_answer = {"answer": raw_answer == "true"}
            else:
                correct_answer = {"text": raw_answer}
            validate_answer(qtype, options, correct_answer)
            await create_question(
                session,
                course_id=course_id,
                knowledge_point_id=kp_map[kp_code],
                code=code,
                question_type=qtype,
                stem=stem,
                options=options,
                correct_answer=correct_answer,
                difficulty=difficulty,
                created_by=created_by,
            )
            created += 1
        except (ValueError, HTTPException) as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            errors.append({"row": index, "error": detail})
    return {"total": len(rows), "created": created, "errors": errors}
