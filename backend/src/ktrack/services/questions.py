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
import random
from uuid import UUID

from fastapi import HTTPException, status
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..api.schemas import QuestionIn
from ..db.models import (
    Attempt,
    Course,
    KnowledgePoint,
    Question,
    QuestionStatus,
    QuestionType,
    Test,
    TestQuestion,
)
from . import permissions as permissions_service
from .knowledge_graph import descendant_ids

_PUBLISHED = QuestionStatus.PUBLISHED.value


async def _lock_course_for_write(session: AsyncSession, *, course_id: UUID) -> None:
    """写入口统一持课程锁，与知识点删除保护共用同一把锁；课程被并发删除返回 404。"""
    if not await permissions_service.lock_course(session, course_id=course_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="course not found")


async def _question_course_id(session: AsyncSession, *, question_id: UUID) -> UUID:
    """先取课程再持锁，拿到锁后重新读取题目，避免锁外快照。"""
    course_id = await session.scalar(select(Question.course_id).where(Question.id == question_id))
    if course_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="question not found")
    return course_id


def _question_out(q: Question, *, include_answer: bool = True) -> dict:
    out = {
        "id": q.id,
        "course_id": q.course_id,
        "knowledge_point_id": q.knowledge_point_id,
        "code": q.code,
        "question_type": q.question_type,
        "stem": q.stem,
        "options": q.options,
        "difficulty": q.difficulty,
        "status": q.status,
        "created_at": q.created_at.isoformat(),
    }
    if include_answer:
        out["correct_answer"] = q.correct_answer
    return out


# ---------------------------------------------------------------- 答案一致性校验


def validate_answer(question_type: str, options: dict | None, correct_answer: dict) -> None:
    """答案与选项一致性校验，不合法抛 422。

    元素必须是字符串：避免合法 JSON（如 dict/list 元素）触发 set() 比较 TypeError → 500（评审 P2-10）。
    """
    if question_type == QuestionType.SINGLE_CHOICE.value:
        choices = (options or {}).get("choices")
        choice = (correct_answer or {}).get("choice")
        if (
            not isinstance(choices, list)
            or not choices
            or not all(isinstance(c, str) for c in choices)
            or not isinstance(choice, str)
            or choice not in choices
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="single_choice: choices 必须是字符串列表，correct_answer.choice 必须是其中之一",
            )
    elif question_type == QuestionType.MULTIPLE_CHOICE.value:
        choices = (options or {}).get("choices")
        answers = (correct_answer or {}).get("choices")
        if (
            not isinstance(choices, list)
            or not choices
            or not all(isinstance(c, str) for c in choices)
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="multiple_choice: choices 必须是字符串列表",
            )
        if (
            not isinstance(answers, list)
            or not answers
            or not all(isinstance(a, str) for a in answers)
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="multiple_choice: correct_answer.choices 必须是字符串列表",
            )
        if not set(answers) <= set(choices):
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


async def _ensure_kp_in_course(
    session: AsyncSession, course_id: UUID, knowledge_point_id: UUID
) -> KnowledgePoint:
    """知识点必须属于题目所在课程（评审 P2-6）。"""
    kp = await _require_kp(session, knowledge_point_id)
    if kp.course_id != course_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="knowledge point does not belong to the course",
        )
    return kp


async def _ensure_code_available(
    session: AsyncSession, *, course_id: UUID, code: str, exclude_id: UUID | None = None
) -> None:
    """编码唯一：查重包含软删记录（与数据库唯一约束一致，软删后编码不可复用，评审 P2-7）。"""
    stmt = select(Question.id).where(Question.course_id == course_id, Question.code == code)
    if exclude_id is not None:
        stmt = stmt.where(Question.id != exclude_id)
    dup = await session.scalar(stmt)
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="question code taken in course"
        )


async def _insert_question(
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
    status_: str,
) -> Question:
    """公共写入路径（CRUD 与 CSV 共用）；只 add+flush，由调用方控制提交/回滚。"""
    await _require_course(session, course_id)
    await _ensure_kp_in_course(session, course_id, knowledge_point_id)
    validate_answer(question_type, options, correct_answer)
    await _ensure_code_available(session, course_id=course_id, code=code)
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
        status=status_,
    )
    session.add(q)
    await session.flush()
    return q


# ---------------------------------------------------------------- 题目 CRUD


def _is_unique_violation(exc: IntegrityError) -> bool:
    """区分唯一键冲突与其他完整性错误（组长复审第 1 项：只把编码重复转 409）。

    - SQLite：错误信息含 "UNIQUE constraint failed"
    - PostgreSQL：UniqueViolation 消息含 "duplicate key ... unique constraint"
    """
    message = str(exc.orig)
    if "UNIQUE constraint failed" in message:
        return True
    return "duplicate key" in message and "unique constraint" in message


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
    # flush() 就可能在并发下触发唯一键冲突，必须与 commit 同处一个异常范围
    await _lock_course_for_write(session, course_id=course_id)
    try:
        q = await _insert_question(
            session,
            course_id=course_id,
            knowledge_point_id=knowledge_point_id,
            code=code,
            question_type=question_type,
            stem=stem,
            options=options,
            correct_answer=correct_answer,
            difficulty=difficulty,
            created_by=created_by,
            status_=QuestionStatus.DRAFT.value,
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if _is_unique_violation(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="question code taken in course"
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="database integrity error"
        ) from exc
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
    await _lock_course_for_write(
        session, course_id=await _question_course_id(session, question_id=question_id)
    )
    q = await _get_question(session, question_id)
    await _ensure_kp_in_course(session, q.course_id, knowledge_point_id)
    validate_answer(question_type, options, correct_answer)
    await _ensure_code_available(session, course_id=q.course_id, code=code, exclude_id=q.id)
    q.knowledge_point_id = knowledge_point_id
    q.code = code
    q.question_type = question_type
    q.stem = stem
    q.options = options
    q.correct_answer = correct_answer
    q.difficulty = difficulty
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if _is_unique_violation(exc):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="question code taken in course"
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="database integrity error"
        ) from exc
    fresh = await _get_question(session, question_id)
    return _question_out(fresh)


async def set_question_status(session: AsyncSession, *, question_id: UUID, status_: str) -> dict:
    """题目状态转换（评审 P1-5）：
    - draft → published（发布，可被组卷抽取）
    - draft/published → retired（停用）
    retired 不可再发布（保持终态）。
    """
    await _lock_course_for_write(
        session, course_id=await _question_course_id(session, question_id=question_id)
    )
    q = await _get_question(session, question_id)
    if status_ == QuestionStatus.PUBLISHED.value:
        if q.status != QuestionStatus.DRAFT.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"cannot publish question in status {q.status}",
            )
        q.status = QuestionStatus.PUBLISHED.value
    elif status_ == QuestionStatus.RETIRED.value:
        if q.status == QuestionStatus.RETIRED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail="question already retired"
            )
        q.status = QuestionStatus.RETIRED.value
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid target status"
        )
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
    include_answer: bool = True,
    force_published: bool = False,
) -> dict:
    """学生视角（force_published=True）强制只返回已发布题，且不返回答案（评审 P1-1）。"""
    stmt = select(Question).where(Question.is_deleted.is_(False))
    if force_published:
        stmt = stmt.where(Question.status == _PUBLISHED)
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
    if status_ is not None and not force_published:
        stmt = stmt.where(Question.status == status_)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = await session.scalars(
        stmt.order_by(Question.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    return {
        "items": [_question_out(q, include_answer=include_answer) for q in rows],
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }


async def delete_question(session: AsyncSession, *, question_id: UUID) -> None:
    """软删：is_deleted=true + status=retired；被试卷或作答引用返回 409（REQ-M3-006，评审 P2-12）。"""
    await _lock_course_for_write(
        session, course_id=await _question_course_id(session, question_id=question_id)
    )
    q = await _get_question(session, question_id)
    ref = await session.scalar(
        select(TestQuestion.id).where(TestQuestion.question_id == question_id).limit(1)
    )
    if ref is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="question referenced by a test"
        )
    attempt_ref = await session.scalar(
        select(Attempt.id).where(Attempt.question_id == question_id).limit(1)
    )
    if attempt_ref is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="question referenced by an attempt"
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
    teacher_id: UUID,
    is_admin: bool = False,
    rng: random.Random | None = None,
) -> dict:
    """按知识点子树 + 难度配额抽已发布题目；无解返回空卷，不部分成功。"""
    course_id = await session.scalar(
        select(KnowledgePoint.course_id).where(KnowledgePoint.id == knowledge_point_id)
    )
    if course_id is None:
        # 旧口径：组卷入参知识点不存在时 422（不得被锁前查询改成 404）
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="knowledge point not found",
        )
    await _lock_course_for_write(session, course_id=course_id)
    root = await _require_kp(session, knowledge_point_id)
    if not is_admin:
        await permissions_service.ensure_course_teacher(
            session, teacher_id=teacher_id, course_id=root.course_id
        )
    candidate_point_ids = await descendant_ids(session, course_id=root.course_id, root_id=root.id)
    candidate_rows = await session.scalars(
        select(Question)
        .join(KnowledgePoint, KnowledgePoint.id == Question.knowledge_point_id)
        .where(
            Question.course_id == root.course_id,
            Question.knowledge_point_id.in_(candidate_point_ids),
            Question.status == _PUBLISHED,
            Question.is_deleted.is_(False),
        )
        .order_by(
            KnowledgePoint.sort_order,
            KnowledgePoint.code,
            KnowledgePoint.id,
            Question.code,
            Question.id,
        )
    )
    by_difficulty: dict[int, list[Question]] = {}
    for question in candidate_rows:
        by_difficulty.setdefault(question.difficulty, []).append(question)

    selected: list[Question] = []
    selected_ids: set[UUID] = set()
    problems: list[str] = []
    chooser = rng or random.SystemRandom()
    for quota in difficulty_quotas:
        difficulty = quota["difficulty"]
        need = quota["count"]
        pool = [q for q in by_difficulty.get(difficulty, ()) if q.id not in selected_ids]
        if len(pool) < need:
            problems.append(f"难度 {difficulty} 可用题不足：需要 {need}，仅 {len(pool)} 道")
            take = chooser.sample(pool, len(pool))
        else:
            take = chooser.sample(pool, need)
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
    course_ids = set(
        await session.scalars(select(Question.course_id).where(Question.id.in_(question_ids)))
    )
    if len(course_ids) > 1:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="题目跨课程")
    if course_ids:
        await _lock_course_for_write(session, course_id=next(iter(course_ids)))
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
    # 显式赋初始状态：不依赖数据库默认值（PG 迁移未带 server_default 时 NOT NULL 会报 500，
    # 见全量测试 D-01；0003 迁移已补齐数据库默认值，此处显式赋值双保险）
    test = Test(
        title=title,
        teacher_id=teacher_id,
        total_score=total_score,
        question_count=n,
        status="draft",
    )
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


def _cell(row: dict, name: str) -> str:
    """DictReader 缺失单元格返回 None，统一归一为空串（评审 P2-9）。"""
    value = row.get(name)
    return value.strip() if isinstance(value, str) else ""


def _format_schema_error(exc: ValidationError) -> str:
    """把 Pydantic 校验错误转成带字段名的行级错误（组长复审第 2 项）。"""
    first = exc.errors()[0]
    loc = ".".join(str(part) for part in first["loc"])
    return f"字段校验失败：{loc} {first['msg']}"


_VALID_QTYPES = frozenset(
    {
        QuestionType.SINGLE_CHOICE.value,
        QuestionType.MULTIPLE_CHOICE.value,
        QuestionType.TRUE_FALSE.value,
        QuestionType.FILL_BLANK.value,
    }
)


# CSV 导入逐行校验分支较多；每行独立收集错误，保持单函数便于事务控制
# pylint: disable=too-many-branches,too-many-statements
async def import_questions_csv(
    session: AsyncSession,
    *,
    content: bytes,
    course_id: UUID,
    created_by: UUID,
) -> dict:
    """逐行导入：知识点按 (course_id, code) 映射；非法行记录行级错误不中断。

    每行在独立 savepoint 内写入：坏行回滚不影响前后合法行（评审 P2-8/P2-9）。
    导入前先持课程锁，整批与课程删除/知识点删除互斥。
    """
    await _lock_course_for_write(session, course_id=course_id)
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
    codes = {_cell(row, "knowledge_point_code") for row in rows} - {""}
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
            qtype = _cell(row, "question_type")
            code = _cell(row, "code")
            stem = _cell(row, "stem")
            kp_code = _cell(row, "knowledge_point_code")
            raw_answer = _cell(row, "correct_answer")
            if not qtype or not code or not stem or not raw_answer or not kp_code:
                raise ValueError(
                    "必填列缺失（question_type/code/stem/knowledge_point_code/correct_answer）"
                )
            if qtype not in _VALID_QTYPES:
                raise ValueError(
                    f"未知题型: {qtype}（仅支持 single_choice/multiple_choice/true_false/fill_blank）"
                )
            raw_difficulty = _cell(row, "difficulty")
            if not raw_difficulty.isdigit() or int(raw_difficulty) not in range(1, 6):
                raise ValueError("difficulty 必须在 1-5")
            difficulty = int(raw_difficulty)
            if kp_code not in kp_map:
                raise ValueError(f"知识点编码不存在: {kp_code}")
            if qtype in (
                QuestionType.SINGLE_CHOICE.value,
                QuestionType.MULTIPLE_CHOICE.value,
            ):
                choices = _split(_cell(row, "options"), "|") or None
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
            # 组长复审第 2 项：CSV 与普通创建接口共用同一 schema 校验，
            # 避免导入可写入、普通接口却保存不了的数据（如超长编码）。
            try:
                payload = QuestionIn.model_validate(
                    {
                        "course_id": str(course_id),
                        "knowledge_point_id": str(kp_map[kp_code]),
                        "code": code,
                        "question_type": qtype,
                        "stem": stem,
                        "options": options,
                        "correct_answer": correct_answer,
                        "difficulty": difficulty,
                    }
                )
            except ValidationError as exc:
                raise ValueError(_format_schema_error(exc)) from exc
            try:
                async with session.begin_nested():
                    await _insert_question(
                        session,
                        **payload.model_dump(),
                        created_by=created_by,
                        status_=QuestionStatus.DRAFT.value,
                    )
            except IntegrityError as exc:
                # begin_nested 已回滚本行 savepoint，外层事务不受影响；
                # 只把唯一键冲突报为编码重复，其他完整性错误如实上报（组长复审第 1 项）
                if _is_unique_violation(exc):
                    raise ValueError("题目编码在该课程已存在") from exc
                raise ValueError("数据库完整性错误") from exc
            created += 1
        except (ValueError, HTTPException) as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            errors.append({"row": index, "error": detail})
    await session.commit()
    return {"total": len(rows), "created": created, "errors": errors}
