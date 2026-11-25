"""Pure g1 grading for immutable publication snapshots."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal, cast


class InvalidStudentAnswer(ValueError):
    """The submitted answer is malformed or references an invalid option."""


class InvalidGradingSnapshot(ValueError):
    """The immutable grading snapshot is inconsistent or unsupported."""


@dataclass(frozen=True)
class GradeResult:
    status: Literal["correct", "incorrect", "unanswered"]
    score: Decimal


def _score(value: Decimal) -> Decimal:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise InvalidGradingSnapshot("score must be a non-negative finite Decimal")
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -2 or value > Decimal("999999.99"):
        raise InvalidGradingSnapshot("score must fit Numeric(8,2)")
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _choices(options: dict[str, Any] | None) -> list[str]:
    choices = options.get("choices") if isinstance(options, dict) else None
    if not isinstance(choices, list) or not choices or any(not isinstance(c, str) for c in choices):
        raise InvalidGradingSnapshot("choices must be a non-empty string list")
    if len(set(choices)) != len(choices) or any(not c or c != c.strip() for c in choices):
        raise InvalidGradingSnapshot("choice identifiers must be unique, non-empty and trimmed")
    return choices


def grade_g1(  # pylint: disable=too-many-branches
    *,
    question_type: str,
    options: dict[str, Any] | None,
    correct_answer: dict[str, Any],
    answer: dict[str, Any] | None,
    max_score: Decimal,
) -> GradeResult:
    """Grade one item; None means unanswered. No database, mutation or IO."""
    score = _score(max_score)
    if not isinstance(correct_answer, dict):
        raise InvalidGradingSnapshot("invalid standard answer")
    key = {
        "single_choice": "choice",
        "multiple_choice": "choices",
        "true_false": "answer",
        "fill_blank": "text",
    }.get(question_type)
    if key is None:
        raise InvalidGradingSnapshot("unsupported question type")
    standard = correct_answer.get(key)
    choices: list[str] = []
    if question_type in ("single_choice", "multiple_choice"):
        choices = _choices(options)
    if question_type == "single_choice" and (
        not isinstance(standard, str) or standard not in choices
    ):
        raise InvalidGradingSnapshot("invalid single-choice standard answer")
    if question_type == "multiple_choice":
        if (
            not isinstance(standard, list)
            or not standard
            or any(not isinstance(v, str) for v in standard)
        ):
            raise InvalidGradingSnapshot("invalid multiple-choice standard answer")
        if len(set(standard)) != len(standard) or not set(standard).issubset(choices):
            raise InvalidGradingSnapshot("invalid multiple-choice standard answer")
    if question_type == "true_false" and not isinstance(standard, bool):
        raise InvalidGradingSnapshot("invalid boolean standard answer")
    if question_type == "fill_blank" and (not isinstance(standard, str) or not standard.strip()):
        raise InvalidGradingSnapshot("invalid text standard answer")
    if answer is None:
        return GradeResult("unanswered", Decimal("0.00"))
    if not isinstance(answer, dict) or set(answer) != {key}:
        raise InvalidStudentAnswer("answer must contain exactly the expected field")
    value = answer[key]
    if question_type == "single_choice":
        if not isinstance(value, str):
            raise InvalidStudentAnswer("choice must be a string")
        if value == "":
            return GradeResult("unanswered", Decimal("0.00"))
        if value not in choices:
            raise InvalidStudentAnswer("choice is not an option")
        correct = value == standard
    elif question_type == "multiple_choice":
        if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
            raise InvalidStudentAnswer("choices must be a string list")
        if not value:
            return GradeResult("unanswered", Decimal("0.00"))
        if len(set(value)) != len(value) or not set(value).issubset(choices):
            raise InvalidStudentAnswer("choices contain duplicates or invalid options")
        correct = set(value) == set(cast(list[str], standard))
    elif question_type == "true_false":
        if not isinstance(value, bool):
            raise InvalidStudentAnswer("answer must be a boolean")
        correct = value == standard
    else:
        if not isinstance(value, str):
            raise InvalidStudentAnswer("text must be a string")
        if not value.strip():
            return GradeResult("unanswered", Decimal("0.00"))
        correct = value.strip() == cast(str, standard).strip()
    return GradeResult("correct" if correct else "incorrect", score if correct else Decimal("0.00"))
