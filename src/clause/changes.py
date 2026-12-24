"""Sentence-level differences between two versions of a policy.

Line diffs are useless on extracted policy text: re-wrapping a paragraph changes
every line. Comparing normalized sentences shows what was actually added or
removed, which is what a reader wants to know when a policy changes.
"""

import re
from difflib import SequenceMatcher
from typing import Any

from clause.evidence import normalize

__all__ = ["split_sentences", "diff_texts"]

_SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+|\n{2,}|\n(?=\s*(?:[-•*]|\d+[.)])\s)")
_WS = re.compile(r"\s+")
# Enough to read what changed without dumping a rewritten policy into the report.
_MAX_LISTED = 50

_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
# Calendar dates only: "2026-03-01", "03/01/2026", "1.3.2026", "March 1, 2026", "1 March 2026",
# "March 2026". Bare numbers ("30 days") are not dates, so a changed period still counts.
_DATE = re.compile(
    rf"\b(?:\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}[./]\d{{1,2}}[./]\d{{2,4}}"
    rf"|{_MONTH}\s+\d{{1,2}}(?:[a-z]{{2}})?,?\s+\d{{4}}|\d{{1,2}}(?:[a-z]{{2}})?\s+{_MONTH},?\s+\d{{4}}"
    rf"|{_MONTH}\s+\d{{4}})\b",
    re.IGNORECASE,
)
# Words a "Last updated" style line may hold besides its date. A sentence with any other word
# ("We keep your data until December 31, 2026.") says something, so its date change matters.
_DATE_LINE_WORDS = frozenset(
    "last updated update modified revised effective date as of on version this policy privacy notice terms".split()
)


def _is_date_line(sentence: str) -> bool:
    if not _DATE.search(sentence):
        return False
    # Letters in any script: with [a-z] a Chinese or Russian sentence had no words, so it passed.
    words = re.findall(r"[^\W\d_]+", _DATE.sub(" ", sentence).lower())
    return len(words) <= 6 and all(w in _DATE_LINE_WORDS for w in words)


def split_sentences(text: str) -> list[str]:
    """Split policy text into whitespace-normalized sentences and list items."""
    parts = (_WS.sub(" ", p).strip() for p in _SENTENCE_END.split(text or ""))
    return [p for p in parts if len(p) > 1]


def diff_texts(old: str, new: str) -> dict[str, Any]:
    """Return the sentences added to and removed from ``old`` to get ``new``.

    Returns:
        ``{"minor": bool, "added": [...], "removed": [...], "added_count": int, "removed_count": int}``;
        the lists are capped at 50 entries each, the counts are not. Sentences that differ only
        in case, quote style, dashes or spacing count as unchanged. ``minor`` means no sentence
        changed except date lines such as "Last updated: March 1, 2026".
    """
    a, b = split_sentences(old), split_sentences(new)
    added: list[str] = []
    removed: list[str] = []
    # Sites switch between straight and curly quotes without changing a word.
    keys_a, keys_b = [normalize(s) for s in a], [normalize(s) for s in b]
    for tag, i1, i2, j1, j2 in SequenceMatcher(a=keys_a, b=keys_b, autojunk=False).get_opcodes():
        if tag in ("delete", "replace"):
            removed.extend(a[i1:i2])
        if tag in ("insert", "replace"):
            added.extend(b[j1:j2])
    return {
        # Nothing but a "Last updated" style line or formatting changed: not worth an alert.
        "minor": all(_is_date_line(s) for s in added + removed),
        "added": added[:_MAX_LISTED],
        "removed": removed[:_MAX_LISTED],
        "added_count": len(added),
        "removed_count": len(removed),
    }
