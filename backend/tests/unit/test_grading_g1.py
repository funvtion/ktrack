"""g1 grading rules confirmed for the publication business package."""

from decimal import Decimal

import pytest

from ktrack.engine.grading import InvalidGradingSnapshot, InvalidStudentAnswer, grade_g1
from ktrack.services.question_content import content_reasons


@pytest.mark.parametrize(
    ("kind", "options", "standard", "answer", "status", "score"),
    [
        (
            "single_choice",
            {"choices": ["A", "B"]},
            {"choice": "A"},
            {"choice": "A"},
            "correct",
            "5.25",
        ),
        (
            "single_choice",
            {"choices": ["A", "B"]},
            {"choice": "A"},
            {"choice": "B"},
            "incorrect",
            "0.00",
        ),
        (
            "single_choice",
            {"choices": ["A", "B"]},
            {"choice": "A"},
            {"choice": ""},
            "unanswered",
            "0.00",
        ),
        (
            "multiple_choice",
            {"choices": ["A", "B", "C"]},
            {"choices": ["A", "C"]},
            {"choices": ["C", "A"]},
            "correct",
            "5.25",
        ),
        (
            "multiple_choice",
            {"choices": ["A", "B", "C"]},
            {"choices": ["A", "C"]},
            {"choices": ["A"]},
            "incorrect",
            "0.00",
        ),
        (
            "multiple_choice",
            {"choices": ["A", "B"]},
            {"choices": ["A"]},
            {"choices": []},
            "unanswered",
            "0.00",
        ),
        ("true_false", None, {"answer": False}, {"answer": False}, "correct", "5.25"),
        ("fill_blank", None, {"text": " 答案 "}, {"text": "答案  "}, "correct", "5.25"),
        ("fill_blank", None, {"text": "A"}, {"text": "a"}, "incorrect", "0.00"),
        ("fill_blank", None, {"text": "A"}, {"text": "Ａ"}, "incorrect", "0.00"),
        ("fill_blank", None, {"text": "A"}, {"text": "  "}, "unanswered", "0.00"),
        ("true_false", None, {"answer": True}, None, "unanswered", "0.00"),
    ],
)
def test_g1_grading(kind, options, standard, answer, status, score):
    result = grade_g1(
        question_type=kind,
        options=options,
        correct_answer=standard,
        answer=answer,
        max_score=Decimal("5.25"),
    )
    assert (result.status, result.score) == (status, Decimal(score))


@pytest.mark.parametrize(
    ("kind", "options", "standard", "answer"),
    [
        ("single_choice", {"choices": ["A", "B"]}, {"choice": "A"}, {"choice": "C"}),
        ("multiple_choice", {"choices": ["A", "B"]}, {"choices": ["A"]}, {"choices": ["A", "A"]}),
        ("multiple_choice", {"choices": ["A", "B"]}, {"choices": ["A"]}, {"choices": ["C"]}),
        ("true_false", None, {"answer": True}, {"answer": 1}),
        ("fill_blank", None, {"text": "A"}, {"text": 42}),
        ("fill_blank", None, {"text": "A"}, {}),
        ("fill_blank", None, {"text": "A"}, {"text": "A", "score": 100}),
    ],
)
def test_g1_rejects_invalid_student_answer(kind, options, standard, answer):
    with pytest.raises(InvalidStudentAnswer):
        grade_g1(
            question_type=kind,
            options=options,
            correct_answer=standard,
            answer=answer,
            max_score=Decimal("5.00"),
        )


def test_g1_rejects_corrupt_snapshot_even_if_unanswered():
    with pytest.raises(InvalidGradingSnapshot):
        grade_g1(
            question_type="true_false",
            options=None,
            correct_answer={"answer": 1},
            answer=None,
            max_score=Decimal("1.00"),
        )
    with pytest.raises(InvalidGradingSnapshot):
        grade_g1(
            question_type="fill_blank",
            options=None,
            correct_answer={"text": "A"},
            answer=None,
            max_score=Decimal("1.234"),
        )


@pytest.mark.parametrize(
    ("kind", "options", "standard", "reason"),
    [
        (
            "single_choice",
            {"choices": ["A. 金星", "火星"]},
            {"choice": " A. 金星 "},
            "answer_not_trimmed",
        ),
        (
            "single_choice",
            {"choices": [" A. 金星 ", "火星"]},
            {"choice": "A. 金星"},
            "choice_not_trimmed",
        ),
        (
            "multiple_choice",
            {"choices": ["A. 金星", "木星"]},
            {"choices": [" A. 金星 ", "木星"]},
            "answer_not_trimmed",
        ),
        (
            "single_choice",
            {"choices": [" A. 金星 ", "火星"]},
            {"choice": " A. 金星 "},
            "choice_not_trimmed",
        ),
    ],
)
def test_publication_and_grading_reject_the_same_untrimmed_identifiers(
    kind, options, standard, reason
):
    assert reason in content_reasons(
        question_type=kind, stem="题干", options=options, correct_answer=standard, difficulty=2
    )
    with pytest.raises(InvalidGradingSnapshot):
        grade_g1(
            question_type=kind,
            options=options,
            correct_answer=standard,
            answer=None,
            max_score=Decimal("1.00"),
        )
