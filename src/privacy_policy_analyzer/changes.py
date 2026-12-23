"""Sentence-level differences between two versions of a policy.

Line diffs are useless on extracted policy text: re-wrapping a paragraph changes
every line. Comparing normalized sentences shows what was actually added or
removed, which is what a reader wants to know when a policy changes.
"""

import re
from difflib import SequenceMatcher
from typing import Any

__all__ = ["split_sentences", "diff_texts"]

_SENTENCE_END = re.compile(r"(?<=[.!?。！？])\s+|\n{2,}|\n(?=\s*(?:[-•*]|\d+[.)])\s)")
_WS = re.compile(r"\s+")
# Enough to read what changed without dumping a rewritten policy into the report.
_MAX_LISTED = 50


def split_sentences(text: str) -> list[str]:
    """Split policy text into whitespace-normalized sentences and list items."""
    parts = (_WS.sub(" ", p).strip() for p in _SENTENCE_END.split(text or ""))
    return [p for p in parts if len(p) > 1]


def diff_texts(old: str, new: str) -> dict[str, Any]:
    """Return the sentences added to and removed from ``old`` to get ``new``.

    Returns:
        ``{"added": [...], "removed": [...], "added_count": int, "removed_count": int}``;
        the lists are capped at 50 entries each, the counts are not.
    """
    a, b = split_sentences(old), split_sentences(new)
    added: list[str] = []
    removed: list[str] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag in ("delete", "replace"):
            removed.extend(a[i1:i2])
        if tag in ("insert", "replace"):
            added.extend(b[j1:j2])
    return {
        "added": added[:_MAX_LISTED],
        "removed": removed[:_MAX_LISTED],
        "added_count": len(added),
        "removed_count": len(removed),
    }
