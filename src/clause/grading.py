"""A-E letter grade from category scores, using ToS;DR's rating rules.

ToS;DR grades a service from reviewed "points" classified good, neutral, bad, or
blocker (https://docs.tosdr.org/phoenix/how-are-classifications-calculated,
revision of Sept 2025). Reusing the same rules keeps our grades comparable with
theirs. Each rubric category the document actually addresses counts as one point;
categories it never mentions are left out rather than counted as blockers.
"""

from collections import Counter

__all__ = ["classify", "letter_grade"]

# Score thresholds (0-10 scale) for mapping a category onto a ToS;DR class.
_GOOD_MIN = 7.0
_NEUTRAL_MIN = 4.0
_BAD_MIN = 2.0


def classify(score: float) -> str:
    """Map a 0-10 category score to "good", "neutral", "bad", or "blocker"."""
    if score >= _GOOD_MIN:
        return "good"
    if score >= _NEUTRAL_MIN:
        return "neutral"
    if score >= _BAD_MIN:
        return "bad"
    return "blocker"


def letter_grade(classes: list[str]) -> str:
    """Apply ToS;DR's rules to point classes; "N/A" when there are none.

    balance = goods - bads - 3 * blockers, then the first matching rule wins:
    E (balance <= -10 or blockers > goods), D (blockers >= 3 or bads > goods),
    C (balance < 5), B (bads remain), A (no bads and no blockers).
    """
    if not classes:
        return "N/A"
    n = Counter(classes)
    good, bad, blocker = n["good"], n["bad"], n["blocker"]
    balance = good - bad - 3 * blocker
    if balance <= -10 or blocker > good:
        return "E"
    if blocker >= 3 or bad > good:
        return "D"
    if balance < 5:
        return "C"
    if bad or blocker:
        return "B"
    return "A"
