from typing import Any

from privacy_policy_analyzer.grading import classify, letter_grade

__all__ = ["SCORING_WEIGHTS", "TERMS_SCORING_WEIGHTS", "WEIGHTS_BY_DOC_TYPE", "aggregate_chunk_results", "is_score"]

SCORING_WEIGHTS: dict[str, int] = {
    "lawful_basis_and_purpose": 12,
    "collection_and_minimization": 10,
    "secondary_use_and_limits": 8,
    "retention_and_deletion": 8,
    "third_parties_and_processors": 12,
    "cross_border_transfers": 8,
    "user_rights_and_redress": 14,
    "security_and_breach": 12,
    "transparency_and_notice": 8,
    "sensitive_children_ads_profiling": 8,
}

# Dispute resolution, liability and content licensing weigh most: they are the
# clauses ToS;DR rates as blockers and CLAUDETTE flags as potentially unfair.
TERMS_SCORING_WEIGHTS: dict[str, int] = {
    "changes_and_notice": 12,
    "termination_and_suspension": 10,
    "dispute_resolution": 14,
    "jurisdiction_and_governing_law": 6,
    "liability_and_indemnity": 12,
    "content_ownership_and_license": 12,
    "content_moderation_and_removal": 8,
    "billing_renewal_and_refunds": 10,
    "consent_and_contract_formation": 6,
    "clarity_and_readability": 10,
}

WEIGHTS_BY_DOC_TYPE: dict[str, dict[str, int]] = {
    "privacy": SCORING_WEIGHTS,
    "terms": TERMS_SCORING_WEIGHTS,
}


def is_score(value: Any) -> bool:
    """A whole number from 0 to 10. JSON booleans are not scores, and 7.0 counts as 7
    (JavaScript cannot tell them apart, and the extension must score like this)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and float(value).is_integer() and 0 <= value <= 10


def _avg(nums: list[float]) -> float:
    """Calculate the average of a list of floats.

    Args:
        nums: A list of float numbers.

    Returns:
        The average value as a float, or 0.0 if the list is empty.
    """
    return sum(nums) / len(nums) if nums else 0.0


def _get_score_descending(kv: tuple[str, float]) -> float:
    """Helper key function to sort categories by score in descending order."""
    return -kv[1]


def _get_score_ascending(kv: tuple[str, float]) -> float:
    """Helper key function to sort categories by score in ascending order."""
    return kv[1]


def aggregate_chunk_results(
    chunk_json_list: list[dict[str, Any]],
    weights: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Aggregates per-chunk JSON results into a weighted overall report.

    Args:
        chunk_json_list: A list of chunk evaluation results from LLM. Each item must contain
            "scores" (dict mapping category keys to int 0..10), "rationales" (dict mapping
            category keys to string explanations), optional "red_flags" (list of strings),
            and optional "notes" (list of strings). Items checked by
            ``evidence.verify_evidence`` also carry "verified_evidence" and
            "rejected_evidence" (category -> quotes).
        weights: Category weights to score against. Defaults to ``SCORING_WEIGHTS``
            (privacy); pass ``TERMS_SCORING_WEIGHTS`` for terms of service.

    Returns:
        A aggregated report dictionary with overall score, confidence, category scores,
        top strengths, top risks, red flags, and recommendations.
    """
    weights = SCORING_WEIGHTS if weights is None else weights
    required_keys = set(weights)
    per_cat: dict[str, list[float]] = {k: [] for k in required_keys}
    rationales: dict[str, list[str]] = {k: [] for k in required_keys}
    quotes: dict[str, list[str]] = {k: [] for k in required_keys}
    verified_count = rejected_count = echo_count = 0
    all_red_flags: list[str] = []
    all_notes: list[str] = []

    for item in chunk_json_list:
        scores = item.get("scores", {})
        rats = item.get("rationales", {})
        for k in required_keys:
            v = scores.get(k)
            # A rationale only explains a chunk that scored the category (else it says "not addressed").
            if is_score(v):
                per_cat[k].append(float(v))
                r = rats.get(k)
                if isinstance(r, str) and r:
                    rationales[k].append(r)
        for k, qs in (item.get("verified_evidence") or {}).items():
            verified_count += len(qs)
            if k in quotes:
                quotes[k].extend(q for q in qs if q not in quotes[k])
        rejected_count += sum(len(qs) for qs in (item.get("rejected_evidence") or {}).values())
        echo_count += int(item.get("rubric_echoes") or 0)
        if isinstance(item.get("red_flags"), list):
            all_red_flags.extend(x for x in item["red_flags"] if isinstance(x, str))
        if isinstance(item.get("notes"), list):
            all_notes.extend(x for x in item["notes"] if isinstance(x, str))

    category_scores: dict[str, dict[str, Any]] = {}
    weighted_sum = 0.0
    total_weight = 0

    point_classes: list[str] = []
    for cat, weight in weights.items():
        if not per_cat[cat]:
            # A category the document never addresses is neither good nor bad: an absent
            # arbitration clause must not drag a terms score down to zero.
            category_scores[cat] = {"score": None, "class": "not_addressed", "weight": weight, "rationale": "", "evidence": []}
            continue
        s10 = round(_avg(per_cat[cat]), 2)
        point_classes.append(classify(s10))
        category_scores[cat] = {
            "score": s10,
            "class": point_classes[-1],
            "weight": weight,
            "rationale": rationales[cat][0] if rationales[cat] else "",
            "evidence": quotes[cat][:3],
        }
        weighted_sum += (s10 / 10.0) * weight
        total_weight += weight

    overall_score = (
        round((weighted_sum / total_weight) * 100.0, 2) if total_weight else 0.0
    )
    coverage = sum(1 for v in per_cat.values() if v) / len(required_keys)
    confidence = round(coverage, 2)

    addressed = [(k, v["score"]) for k, v in category_scores.items() if v["score"] is not None]
    strengths: list[tuple[str, float]] = sorted(addressed, key=_get_score_descending)[:3]
    risks: list[tuple[str, float]] = sorted(addressed, key=_get_score_ascending)[:3]

    return {
        "overall_score": overall_score,
        "grade": letter_grade(point_classes),
        "confidence": confidence,
        "category_scores": category_scores,
        "top_strengths": strengths,
        "top_risks": risks,
        "red_flags": sorted(set(all_red_flags)),
        "recommendations": all_notes[:10],
        "evidence_check": {
            "verified": verified_count,
            "rejected": rejected_count,
            "rubric_echoes": echo_count,
        },
    }
