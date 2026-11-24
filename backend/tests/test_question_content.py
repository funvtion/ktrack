"""发布级内容校验测试（A/B-02）：选项标识非空且不重复，新旧校验差异可复现。"""

from __future__ import annotations

import pytest

from ktrack.services.question_content import (
    answer_outside_options,
    content_reasons,
    option_labels,
)
from ktrack.services.questions import validate_answer


def test_valid_single_choice_with_text_labels() -> None:
    assert (
        content_reasons(
            question_type="single_choice",
            stem="下列行星中最大的是？",
            options={"choices": ["A. 金星", "B. 火星"]},
            correct_answer={"choice": "A. 金星"},
            difficulty=2,
        )
        == []
    )
    assert option_labels("single_choice", {"choices": ["A. 金星", "B. 火星"]}) == (
        "A. 金星",
        "B. 火星",
    )


def test_valid_other_three_types() -> None:
    assert (
        content_reasons(
            question_type="multiple_choice",
            stem="多选题干",
            options={"choices": ["A", "B", "C"]},
            correct_answer={"choices": ["A", "C"]},
            difficulty=3,
        )
        == []
    )
    assert (
        content_reasons(
            question_type="true_false",
            stem="判断题干",
            options=None,
            correct_answer={"answer": True},
            difficulty=1,
        )
        == []
    )
    assert (
        content_reasons(
            question_type="fill_blank",
            stem="填空题干",
            options=None,
            correct_answer={"text": "牛顿"},
            difficulty=2,
        )
        == []
    )


@pytest.mark.parametrize("choices", [["", "B"], ["A", "  "], ["A", "B", ""]])
def test_blank_choice_labels_are_rejected(choices: list[str]) -> None:
    reasons = content_reasons(
        question_type="single_choice",
        stem="题干",
        options={"choices": choices},
        correct_answer={"choice": "A"},
        difficulty=2,
    )
    assert "choice_blank" in reasons


@pytest.mark.parametrize("choices", [["A", "A"], ["A", "B", "A"]])
def test_duplicate_choice_labels_are_rejected(choices: list[str]) -> None:
    reasons = content_reasons(
        question_type="single_choice",
        stem="题干",
        options={"choices": choices},
        correct_answer={"choice": "A"},
        difficulty=2,
    )
    assert "choice_duplicate" in reasons


@pytest.mark.parametrize("choices", [["A ", "B"], [" A", "B"], ["A. 金星 ", "B. 火星"]])
def test_whitespace_option_labels_are_rejected(choices: list[str]) -> None:
    """A/B-02 收紧：快照原始标识带首尾空白时判分无法精确匹配，发布级必须拒绝。"""
    reasons = content_reasons(
        question_type="single_choice",
        stem="题干",
        options={"choices": choices},
        correct_answer={"choice": choices[0]},
        difficulty=2,
    )
    assert "choice_not_trimmed" in reasons


def test_single_choice_answer_with_whitespace_is_rejected() -> None:
    """选项合法但答案带尾随空白：判分按原始字符串精确比对会判错，必须拒绝。"""
    reasons = content_reasons(
        question_type="single_choice",
        stem="题干",
        options={"choices": ["A", "B"]},
        correct_answer={"choice": "A "},
        difficulty=2,
    )
    assert "answer_not_trimmed" in reasons
    assert answer_outside_options(
        question_type="single_choice",
        options={"choices": ["A", "B"]},
        correct_answer={"choice": "A "},
    )


def test_multiple_choice_answer_with_whitespace_is_rejected() -> None:
    reasons = content_reasons(
        question_type="multiple_choice",
        stem="题干",
        options={"choices": ["A", "B", "C"]},
        correct_answer={"choices": ["A", " B"]},
        difficulty=2,
    )
    assert "answer_not_trimmed" in reasons


def test_answer_matches_raw_label_without_trim_drift() -> None:
    """原先"去空白后比较"会放行（选项 "A " 与答案 "A"），现在两侧都不通过。"""
    reasons = content_reasons(
        question_type="single_choice",
        stem="题干",
        options={"choices": ["A ", "B"]},
        correct_answer={"choice": "A"},
        difficulty=2,
    )
    assert "choice_not_trimmed" in reasons
    assert "answer_out_of_choices" in reasons


def test_answer_outside_labels_is_rejected() -> None:
    reasons = content_reasons(
        question_type="single_choice",
        stem="题干",
        options={"choices": ["A. 金星", "B. 火星"]},
        correct_answer={"choice": "A"},
        difficulty=2,
    )
    assert reasons == ["answer_out_of_choices"]
    assert answer_outside_options(
        question_type="single_choice",
        options={"choices": ["A. 金星", "B. 火星"]},
        correct_answer={"choice": "A"},
    )


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        ({"choices": ["A", "A"]}, "answer_choice_duplicate"),
        ({"choices": []}, "answer_choices_empty"),
        ({"choices": "A"}, "answer_choices_not_list"),
    ],
)
def test_multiple_choice_answer_structure(payload: dict, expected: str) -> None:
    reasons = content_reasons(
        question_type="multiple_choice",
        stem="题干",
        options={"choices": ["A", "B"]},
        correct_answer=payload,
        difficulty=2,
    )
    assert expected in reasons


@pytest.mark.parametrize("answer", ["true", 1, None])
def test_true_false_requires_json_bool(answer: object) -> None:
    reasons = content_reasons(
        question_type="true_false",
        stem="题干",
        options=None,
        correct_answer={"answer": answer},
        difficulty=2,
    )
    assert reasons == ["answer_not_bool"]


@pytest.mark.parametrize("text", ["", "   "])
def test_fill_blank_requires_non_blank_text(text: str) -> None:
    reasons = content_reasons(
        question_type="fill_blank",
        stem="题干",
        options=None,
        correct_answer={"text": text},
        difficulty=2,
    )
    assert reasons == ["answer_text_blank"]


def test_stem_and_difficulty_bounds() -> None:
    reasons = content_reasons(
        question_type="single_choice",
        stem="   ",
        options={"choices": ["A", "B"]},
        correct_answer={"choice": "A"},
        difficulty=9,
    )
    assert "empty_stem" in reasons
    assert "difficulty_out_of_range" in reasons


def test_legacy_validate_answer_accepts_structures_new_check_rejects() -> None:
    """A/B-02：旧 M3 校验放行空/重复标识，新发布级校验必须拦住。"""
    validate_answer("single_choice", {"choices": ["A", "A"]}, {"choice": "A"})
    validate_answer("single_choice", {"choices": ["", "B"]}, {"choice": ""})
    cases = [
        (["A", "A"], {"choice": "A"}),
        (["", "B"], {"choice": ""}),
    ]
    for choices, answer in cases:
        reasons = content_reasons(
            question_type="single_choice",
            stem="题干",
            options={"choices": choices},
            correct_answer=answer,
            difficulty=2,
        )
        assert reasons, (choices, answer)
