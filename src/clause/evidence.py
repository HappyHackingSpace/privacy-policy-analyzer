"""Check that evidence quotes returned by the LLM actually occur in the source text.

LLMs paraphrase and occasionally invent quotes. A quote only counts as evidence
when it matches the excerpt it was drawn from, after normalizing the differences
that HTML extraction and model output routinely introduce (case, whitespace,
curly quotes, dashes, list bullets, and ellipses marking omitted text).
"""

from functools import lru_cache
import re
import unicodedata
from typing import Any

__all__ = ["normalize", "is_verbatim", "verify_evidence"]

_TRANSLATE = str.maketrans(
    {
        "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u2032": "'",
        "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
        "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
        "\u00a0": " ", "\u200b": "",
    }
)
_WS = re.compile(r"\s+")
# Extracted text keeps list bullets ("if: - we believe ...") that models drop when quoting.
_BULLET = re.compile(r"(?:^|(?<=\s))[-*\u2022\u00b7](?=\s)")
_ELLIPSIS = re.compile(r"\s*(?:\.\.\.|\u2026|\[\.\.\.\]|\[\u2026\])\s*")
# Fragments shorter than this match too easily to prove anything.
_MIN_FRAGMENT = 12


def normalize(text: str) -> str:
    """Fold case, Unicode forms, punctuation variants, list bullets, and whitespace."""
    text = unicodedata.normalize("NFKC", text or "").translate(_TRANSLATE)
    text = _BULLET.sub(" ", text)
    return _WS.sub(" ", text).strip().casefold()


@lru_cache(maxsize=4)
def _normalized_source(source: str) -> str:
    # One document is checked against dozens of quotes; normalize it once.
    return normalize(source)


def is_verbatim(quote: str, source: str) -> bool:
    """Return True if ``quote`` occurs in ``source`` after normalization.

    Ellipses split the quote into fragments that must appear in order. Surrounding
    quotation marks and trailing punctuation the model adds are ignored.
    """
    q = normalize(quote).strip("\"' ")
    if not q:
        return False
    src = _normalized_source(source)
    fragments = [f.strip(" .,;:") for f in _ELLIPSIS.split(q)]
    fragments = [f for f in fragments if f]
    if not fragments or sum(len(f) for f in fragments) < _MIN_FRAGMENT:
        return False
    pos = 0
    for frag in fragments:
        found = src.find(frag, pos)
        if found < 0:
            return False
        pos = found + len(frag)
    return True


def verify_evidence(
    result: dict[str, Any], source: str, field: str = "evidence"
) -> dict[str, dict[str, list[str]]]:
    """Split a chunk result's quotes into verified and rejected ones.

    Args:
        result: One chunk's JSON from the model; ``result[field]`` maps a
            key to a quote string (or a list of quote strings).
        source: The document text the quotes must come from.
        field: Which quote mapping to check ("evidence", "disclosures" or "clauses").

    Returns:
        ``{"verified": {category: [quotes]}, "rejected": {category: [quotes]}}``.
    """
    verified: dict[str, list[str]] = {}
    rejected: dict[str, list[str]] = {}
    evidence = result.get(field)
    if not isinstance(evidence, dict):
        return {"verified": verified, "rejected": rejected}
    for category, quotes in evidence.items():
        if isinstance(quotes, str):
            quotes = [quotes]
        if not isinstance(quotes, list):
            continue
        for quote in quotes:
            if not isinstance(quote, str) or not quote.strip():
                continue
            bucket = verified if is_verbatim(quote, source) else rejected
            bucket.setdefault(category, []).append(quote.strip())
    return {"verified": verified, "rejected": rejected}
