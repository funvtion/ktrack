"""Submission scoring and fixed digest vectors for equivalent g1 answers."""

from decimal import Decimal
from uuid import UUID

import pytest

from ktrack.engine.grading import InvalidGradingSnapshot
from ktrack.engine.submission_grading import (
    GradingItem,
    SubmissionAnswerError,
    SubmittedAnswer,
    grade_submission_g1,
)

PUBLICATION = UUID(int=10)
MULTI = UUID(int=1)
FILL = UUID(int=2)
SINGLE = UUID(int=3)
ITEMS = (
    GradingItem(SINGLE, 3, "single_choice", {"choices": ["A"]}, {"choice": "A"}, Decimal("1")),
    GradingItem(FILL, 2, "fill_blank", None, {"text": " 答案 "}, Decimal("0.20")),
    GradingItem(
        MULTI,
        1,
        "multiple_choice",
        {"choices": ["A", "C"]},
        {"choices": ["A", "C"]},
        Decimal("0.10"),
    ),
)


@pytest.mark.parametrize(
    "empty_answer", [[], [SubmittedAnswer(SINGLE, None)], [SubmittedAnswer(SINGLE, {"choice": ""})]]
)
def test_equivalent_requests_get_fixed_digest_in_publication_order(empty_answer):
    answers = [
        *empty_answer,
        SubmittedAnswer(FILL, {"text": "答案  "}),
        SubmittedAnswer(MULTI, {"choices": ["C", "A"]}),
    ]
    result = grade_submission_g1(publication_id=PUBLICATION, items=ITEMS, answers=answers)
    assert result.digest == "51bd0f990c3f85ed779b9facfd29015fc440f297449edaed22d07196f4f4bdf6"
    assert str(result.total_score) == "0.30"
    assert [(item.item_id, item.status, item.answer) for item in result.items] == [
        (MULTI, "correct", {"choices": ["A", "C"]}),
        (FILL, "correct", {"text": "答案"}),
        (SINGLE, "unanswered", None),
    ]
    assert answers[-1].answer == {"choices": ["C", "A"]}


def test_valid_different_answers_or_publications_change_digest():
    answers = [
        SubmittedAnswer(FILL, {"text": "答案"}),
        SubmittedAnswer(MULTI, {"choices": ["A", "C"]}),
    ]
    first = grade_submission_g1(publication_id=PUBLICATION, items=ITEMS, answers=answers)
    second = grade_submission_g1(publication_id=UUID(int=11), items=ITEMS, answers=answers)
    wrong = grade_submission_g1(
        publication_id=PUBLICATION,
        items=ITEMS,
        answers=[SubmittedAnswer(FILL, {"text": "其他"}), answers[1]],
    )
    assert first.digest != second.digest
    assert first.digest != wrong.digest
    assert wrong.items[1].status == "incorrect"
    assert str(wrong.total_score) == "0.10"


@pytest.mark.parametrize(
    ("answer", "item_id", "message"),
    [
        (SubmittedAnswer(FILL, None), FILL, "appears more than once"),
        (SubmittedAnswer(UUID(int=99), None), UUID(int=99), "not in the publication"),
        (SubmittedAnswer(MULTI, {"choices": ["C", "C"]}), MULTI, "duplicates"),
        (SubmittedAnswer(MULTI, {"choices": [1]}), MULTI, "string list"),
        (SubmittedAnswer(SINGLE, {"choice": "A", "score": 100}), SINGLE, "exactly the expected"),
        (SubmittedAnswer(SINGLE, {"choice": False}), SINGLE, "must be a string"),
        (SubmittedAnswer(SINGLE, {}), SINGLE, "exactly the expected"),
    ],
)
def test_invalid_answers_keep_original_request_location(answer, item_id, message):
    with pytest.raises(SubmissionAnswerError, match=message) as caught:
        grade_submission_g1(
            publication_id=PUBLICATION,
            items=ITEMS,
            answers=[SubmittedAnswer(FILL, None), answer],
        )
    assert (caught.value.item_id, caught.value.answer_index) == (item_id, 1)


def test_all_missing_answers_are_graded_as_unanswered():
    result = grade_submission_g1(publication_id=PUBLICATION, items=ITEMS, answers=[])
    assert [item.status for item in result.items] == ["unanswered"] * 3
    assert str(result.total_score) == "0.00"


def test_numeric_total_overflow_rejects_publication_even_without_answers():
    items = [
        GradingItem(UUID(int=i), i, "true_false", None, {"answer": True}, Decimal("999999.99"))
        for i in range(1, 102)
    ]
    with pytest.raises(InvalidGradingSnapshot, match="total score"):
        grade_submission_g1(publication_id=PUBLICATION, items=items, answers=[])
