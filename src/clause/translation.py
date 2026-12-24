"""Translate a finished report's own wording into the reader's language.

Scoring stays in English and the document's quotes are never sent for translation, so
quote verification, the scoring cache and the rubric-echo filter work as they do
without a language. Only the rationales, red flags and recommendations change.
"""

from collections.abc import Callable
from typing import Any

from clause.cache import AnalysisCache
from clause.prompts import SYSTEM_TRANSLATOR, build_translation_prompt

__all__ = ["translate_findings"]

Complete = Callable[[str, str, str], "dict[str, Any] | None"]


def _slots(agg: dict[str, Any]) -> list[tuple[Any, Any]]:
    """(container, key) pairs of every non-empty finding text, in a stable order."""
    slots: list[tuple[Any, Any]] = [
        (cat, "rationale")
        for cat in agg.get("category_scores", {}).values()
        if cat.get("rationale")
    ]
    for field in ("red_flags", "recommendations"):
        items = agg.get(field) or []
        slots.extend(
            (items, i) for i, text in enumerate(items) if isinstance(text, str) and text
        )
    return slots


def translate_findings(
    agg: dict[str, Any],
    language: str,
    model: str,
    complete: Complete,
    cache: AnalysisCache | None = None,
) -> None:
    """Translate ``agg``'s finding texts in place and record the outcome under ``"translation"``.

    A reply that is not one string per text leaves the English wording and reports
    ``"status": "failed"``, so a reader never sees a mix of a partial translation.
    """
    slots = _slots(agg)
    texts = [container[key] for container, key in slots]
    status = "translated"
    if texts:
        key = AnalysisCache.translation_key(model, language, texts)
        translated = cache.get_translation(key) if cache else None
        if translated is None:
            reply = complete(
                SYSTEM_TRANSLATOR, build_translation_prompt(texts, language), model
            )
            candidate = (reply or {}).get("texts")
            if (
                isinstance(candidate, list)
                and len(candidate) == len(texts)
                and all(isinstance(t, str) and t.strip() for t in candidate)
            ):
                translated = candidate
                if cache:
                    cache.set_translation(key, translated)
        if translated is None:
            status = "failed"
        else:
            for (container, slot), text in zip(slots, translated):
                container[slot] = text
    agg["translation"] = {"language": language, "status": status}
