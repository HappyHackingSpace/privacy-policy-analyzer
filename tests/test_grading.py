"""ToS;DR-compatible letter grades from category scores."""

import pytest

from privacy_policy_analyzer import aggregate_chunk_results
from privacy_policy_analyzer.grading import classify, letter_grade


@pytest.mark.parametrize(
    ("score", "expected"),
    [(10, "good"), (7, "good"), (6.99, "neutral"), (4, "neutral"), (3.5, "bad"), (2, "bad"), (1.99, "blocker"), (0, "blocker")],
)
def test_classify_thresholds(score, expected):
    assert classify(score) == expected


@pytest.mark.parametrize(
    ("classes", "expected"),
    [
        ([], "N/A"),
        (["neutral"] * 3, "C"),  # balance 0 < 5
        (["good"] * 5, "A"),
        (["good"] * 5 + ["neutral"] * 5, "A"),
        (["good"] * 7 + ["bad"], "B"),  # balance 6, a bad remains
        (["good"] * 6 + ["bad"], "B"),  # balance 5 is not < 5
        (["good"] * 5 + ["bad"], "C"),  # balance 4
        (["good"] * 2 + ["bad"] * 3, "D"),  # bads > goods
        (["good"] * 9 + ["blocker"] * 3, "D"),  # 3 blockers, balance 0
        (["good"] + ["blocker"] * 2, "E"),  # blockers > goods
        (["bad"] * 10, "E"),  # balance -10
    ],
)
def test_letter_grade_rules(classes, expected):
    assert letter_grade(classes) == expected


def test_aggregate_grades_only_addressed_categories():
    scores = {
        "lawful_basis_and_purpose": 9,
        "collection_and_minimization": 8,
        "user_rights_and_redress": 1,
    }
    agg = aggregate_chunk_results([{"scores": scores, "rationales": {}}])
    cats = agg["category_scores"]
    assert cats["lawful_basis_and_purpose"]["class"] == "good"
    assert cats["user_rights_and_redress"]["class"] == "blocker"
    assert cats["retention_and_deletion"]["class"] == "not_addressed"
    # 2 goods, 1 blocker: balance -1, blockers <= goods -> C
    assert agg["grade"] == "C"


def test_aggregate_without_scores_is_not_graded():
    assert aggregate_chunk_results([{"scores": {}, "rationales": {}}])["grade"] == "N/A"
