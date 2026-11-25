"""Validate and grade a complete g1 submission against a published snapshot."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal
from uuid import UUID

from .grading import InvalidGradingSnapshot, InvalidStudentAnswer, grade_g1

DIGEST_VERSION = "v1"
_CENT = Decimal("0.01")
_ZERO = Decimal("0.00")
_MAX_TOTAL = Decimal("99999999.99")


@dataclass(frozen=True)
class GradingItem:
    item_id: UUID
    position: int
    question_type: str
    options: dict[str, Any] | None
    correct_answer: dict[str, Any]
    max_score: Decimal


@dataclass(frozen=True)
class SubmittedAnswer:
    item_id: UUID
    answer: dict[str, Any] | None


@dataclass(frozen=True)
class GradedItem:
    item_id: UUID
    position: int
    answer: dict[str, Any] | None
    status: Literal["correct", "incorrect", "unanswered"]
    score: Decimal
    max_score: Decimal


@dataclass(frozen=True)
class GradedSubmission:
    items: tuple[GradedItem, ...]
    total_score: Decimal
    digest: str


class SubmissionAnswerError(InvalidStudentAnswer):
    """A rejected answer and its position in the original request array."""

    def __init__(self, message: str, *, item_id: UUID, answer_index: int) -> None:
        super().__init__(message)
        self.item_id = item_id
        self.answer_index = answer_index


def _canonical_answer(question_type: str, answer: dict[str, Any]) -> dict[str, Any]:
    # The grader has already checked the exact field and its type.
    if question_type == "multiple_choice":
        return {"choices": sorted(answer["choices"])}
    if question_type == "fill_blank":
        return {"text": answer["text"].strip()}
    return dict(answer)


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _grade_item(
    item: GradingItem, indexed_answer: tuple[int, SubmittedAnswer] | None
) -> GradedItem:
    answer = indexed_answer[1].answer if indexed_answer is not None else None
    try:
        result = grade_g1(
            question_type=item.question_type,
            options=item.options,
            correct_answer=item.correct_answer,
            answer=answer,
            max_score=item.max_score,
        )
        canonical = None
        if result.status != "unanswered" and answer is not None:
            canonical = _canonical_answer(item.question_type, answer)
            _canonical_json(canonical)
    except (InvalidStudentAnswer, UnicodeEncodeError) as exc:
        # A missing answer is valid. These errors always identify a supplied item.
        assert indexed_answer is not None
        message = (
            "answer must be valid UTF-8 text" if isinstance(exc, UnicodeEncodeError) else str(exc)
        )
        raise SubmissionAnswerError(
            message, item_id=item.item_id, answer_index=indexed_answer[0]
        ) from exc
    max_score = item.max_score.quantize(_CENT, rounding=ROUND_HALF_UP) or _ZERO
    return GradedItem(
        item.item_id, item.position, canonical, result.status, result.score or _ZERO, max_score
    )


def grade_submission_g1(
    *, publication_id: UUID, items: Sequence[GradingItem], answers: Sequence[SubmittedAnswer]
) -> GradedSubmission:
    """Return canonical answers, fixed-decimal scores and a versioned SHA-256 digest.

    The caller parses request JSON before calling this function. Request answers may
    arrive in any order. The result and digest both use the immutable publication order.
    """
    if not items:
        raise InvalidGradingSnapshot("publication must contain items")
    item_ids = {item.item_id for item in items}
    positions = {item.position for item in items}
    if len(item_ids) != len(items) or len(positions) != len(items) or min(positions) < 1:
        raise InvalidGradingSnapshot("publication items and positive positions must be unique")

    indexed_answers: dict[UUID, tuple[int, SubmittedAnswer]] = {}
    for index, answer in enumerate(answers):
        if answer.item_id not in item_ids:
            raise SubmissionAnswerError(
                "item is not in the publication", item_id=answer.item_id, answer_index=index
            )
        if answer.item_id in indexed_answers:
            raise SubmissionAnswerError(
                "item appears more than once", item_id=answer.item_id, answer_index=index
            )
        indexed_answers[answer.item_id] = (index, answer)

    graded = tuple(
        _grade_item(item, indexed_answers.get(item.item_id))
        for item in sorted(items, key=lambda item: item.position)
    )
    if sum((item.max_score for item in graded), _ZERO) > _MAX_TOTAL:
        raise InvalidGradingSnapshot("publication total score must fit Numeric(10,2)")
    total = sum((item.score for item in graded), _ZERO)
    canonical = {
        "version": DIGEST_VERSION,
        "publication_id": str(publication_id),
        "answers": [{"item_id": str(item.item_id), "answer": item.answer} for item in graded],
    }
    digest = hashlib.sha256(_canonical_json(canonical)).hexdigest()
    return GradedSubmission(graded, total, digest)
