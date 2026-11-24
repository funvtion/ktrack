"""题目内容合规校验（草稿保存与发布前统一使用，A 侧 A/B-02 修正）。

为什么单独一层：M3 的 :func:`ktrack.services.questions.validate_answer` 允许
``options.choices`` 含空串或重复标识（它只校验"答案属于选项集合"），而 M4 判分
``g1`` 要求「选项标识非空且互不重复」，否则整卷出现无法判分的题目。

因此本模块给出**发布级**严格校验：

- 选项标识（``options.choices`` 元素）必须是非空、无首尾空白的字符串，且互不重复；
- 答案必须**逐字符等于**选项标识原始元素（单选一个、多选非空且不重复），
  与 B 的 ``g1`` 判分、C 的提交值口径（快照原始字符串）统一；
- 判断题答案必须是 JSON bool，填空题答案必须是非空白字符串；
- 题干非空白，难度在 1～5。

历史题处理（已定）：发布不做任何"猜测修复"。历史题若选项结构不合规，
教师只能替换该题、或在题库侧走申请修正后重新组卷（草稿不提供 keep），
因此不会产出"已发布却无法判分"的试卷。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

from ..db.models import QuestionType

_OPTION_TYPES = {
    QuestionType.SINGLE_CHOICE.value,
    QuestionType.MULTIPLE_CHOICE.value,
}


def option_labels(question_type: str, options: dict[str, Any] | None) -> tuple[str, ...]:
    """返回选择题的选项标识；非选择题或结构异常时返回空元组。"""
    if question_type not in _OPTION_TYPES or not isinstance(options, dict):
        return ()
    choices = options.get("choices")
    if not isinstance(choices, list):
        return ()
    return tuple(choice for choice in choices if isinstance(choice, str))


def content_reasons(
    *,
    question_type: str,
    stem: str,
    options: dict[str, Any] | None,
    correct_answer: dict[str, Any],
    difficulty: int,
) -> list[str]:
    """返回不合规原因码列表；空列表表示该题可安全发布且可判分。

    原因码稳定，供 A 的错误 details 与 D 的断言直接使用，不使用自然语言拼接。
    """
    reasons: list[str] = []
    if question_type not in {member.value for member in QuestionType}:
        reasons.append("unknown_question_type")
    if not isinstance(stem, str) or not stem.strip():
        reasons.append("empty_stem")
    if not isinstance(difficulty, int) or not 1 <= difficulty <= 5:
        reasons.append("difficulty_out_of_range")

    if question_type in _OPTION_TYPES:
        reasons.extend(_option_reasons(options))
        answer_reasons = (
            _single_answer_reasons(correct_answer)
            if question_type == QuestionType.SINGLE_CHOICE.value
            else _multi_answer_reasons(correct_answer)
        )
        reasons.extend(answer_reasons)
        if not answer_reasons and answer_outside_options(
            question_type=question_type, options=options, correct_answer=correct_answer
        ):
            reasons.append("answer_out_of_choices")
    elif question_type == QuestionType.TRUE_FALSE.value:
        if not isinstance(correct_answer, dict) or not isinstance(
            correct_answer.get("answer"), bool
        ):
            reasons.append("answer_not_bool")
    elif question_type == QuestionType.FILL_BLANK.value:
        text = (correct_answer or {}).get("text") if isinstance(correct_answer, dict) else None
        if not isinstance(text, str) or not text.strip():
            reasons.append("answer_text_blank")
    return reasons


def _option_reasons(options: dict[str, Any] | None) -> list[str]:
    """选项标识必须非空、无首尾空白、互不重复（与 B 的 g1 判分精确匹配口径一致）。

    A/B-02 收紧：此前"去空白后比较"会放行 ``"A "`` 这类标识，而判分按快照原始字符串
    精确比对会把它判成非法快照，导致同一份试卷 A 认合法、B 认无法判分。现在发布级
    要求标识等于自身 ``strip()`` 结果，答案也必须逐字符等于原始标识。
    """
    if not isinstance(options, dict):
        return ["options_missing"]
    choices = options.get("choices")
    if not isinstance(choices, list):
        return ["choices_not_list"]
    if not choices:
        return ["choices_empty"]
    reasons: list[str] = []
    labels: list[str] = []
    for choice in choices:
        if not isinstance(choice, str):
            reasons.append("choice_not_string")
            continue
        label = choice.strip()
        if not label:
            reasons.append("choice_blank")
            continue
        if label != choice:
            reasons.append("choice_not_trimmed")
            continue
        labels.append(choice)
    if len(labels) != len(set(labels)):
        reasons.append("choice_duplicate")
    return reasons


def _single_answer_reasons(correct_answer: dict[str, Any]) -> list[str]:
    choice = (correct_answer or {}).get("choice") if isinstance(correct_answer, dict) else None
    if not isinstance(choice, str):
        return ["answer_missing"]
    if choice != choice.strip():
        return ["answer_not_trimmed"]
    return []


def _multi_answer_reasons(correct_answer: dict[str, Any]) -> list[str]:
    answers = (correct_answer or {}).get("choices") if isinstance(correct_answer, dict) else None
    if not isinstance(answers, list):
        return ["answer_choices_not_list"]
    if not answers:
        return ["answer_choices_empty"]
    reasons: list[str] = []
    labels: list[str] = []
    for answer in answers:
        if not isinstance(answer, str):
            reasons.append("answer_choice_not_string")
            continue
        label = answer.strip()
        if not label:
            reasons.append("answer_choice_blank")
            continue
        if label != answer:
            reasons.append("answer_not_trimmed")
            continue
        labels.append(answer)
    if len(labels) != len(set(labels)):
        reasons.append("answer_choice_duplicate")
    return reasons


def answer_outside_options(
    *, question_type: str, options: dict[str, Any] | None, correct_answer: dict[str, Any]
) -> bool:
    """答案是否越出选项集合（原始字符串精确比较）；非选择题恒为 False。"""
    labels = set(option_labels(question_type, options))
    if not labels:
        return False
    if question_type == QuestionType.SINGLE_CHOICE.value:
        choice = (correct_answer or {}).get("choice")
        return isinstance(choice, str) and choice not in labels
    answers = (correct_answer or {}).get("choices")
    if not isinstance(answers, list):
        return False
    return any(isinstance(answer, str) and answer not in labels for answer in answers)


_FULL_CONTENT_FIELDS: tuple[str, ...] = (
    "question_type",
    "stem",
    "options",
    "correct_answer",
    "difficulty",
    "knowledge_point_id",
)

# 公开别名：题目 CRUD / 申请审核 / 版本写入共用同一字段顺序，避免多处各写一份元组
CONTENT_FIELDS: tuple[str, ...] = _FULL_CONTENT_FIELDS


def content_snapshot(question: Any) -> dict[str, Any]:
    """题目六个内容字段的字典（版本行与摘要共用同一口径）。"""
    return {
        "question_type": question.question_type,
        "stem": question.stem,
        "options": question.options,
        "correct_answer": question.correct_answer,
        "difficulty": question.difficulty,
        "knowledge_point_id": question.knowledge_point_id,
    }


def hash_for_question(question: Any) -> str:
    """题目当前内容摘要（跑库对象也行，只读六个内容字段）。"""
    return content_hash(**content_snapshot(question))


def reasons_for_question(question: Any) -> list[str]:
    """题目内容合规原因码（空列表表示可发布）。"""
    return content_reasons(
        question_type=question.question_type,
        stem=question.stem,
        options=question.options,
        correct_answer=question.correct_answer,
        difficulty=question.difficulty,
    )


def content_hash(
    *,
    question_type: str,
    stem: str,
    options: dict[str, Any] | None,
    correct_answer: dict[str, Any],
    difficulty: int,
    knowledge_point_id: UUID | str,
) -> str:
    """题目内容摘要（契约 2.9）：固定键序 JSON 规范化后取 sha256。

    ``options=None`` 与 ``options={}`` 视为同一内容，避免同一份题目出现两种基准摘要。
    申请基准、题目版本、草稿基准、发布快照各自使用同一算法，但摘要域互不相同。
    """
    payload = {
        "question_type": question_type,
        "stem": stem,
        "options": options if options is not None else {},
        "correct_answer": correct_answer,
        "difficulty": difficulty,
        "knowledge_point_id": str(knowledge_point_id).lower(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def changed_fields(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """返回发生变化的题目内容字段名，顺序固定（供版本行 changed_fields 使用）。"""
    return [name for name in _FULL_CONTENT_FIELDS if before.get(name) != after.get(name)]
