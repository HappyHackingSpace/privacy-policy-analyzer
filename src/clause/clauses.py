"""Named clauses: specific practices a reader cares about, such as training AI on user
content or a class-action waiver, each reported only with a verified quote.

Category scores say how good a document is overall; clauses say what it actually
contains, in the style of ToS;DR's points. A clause the model cannot quote verbatim is
not reported, so absence means "not seen in the analyzed text", never "not there".
"""

import re
from typing import Any, Final

__all__ = [
    "CLAUSES",
    "CLAUSE_LAW",
    "DENIAL_VERBS",
    "POLARITIES",
    "aggregate_clauses",
    "clause_prompt_lines",
    "denies",
    "drop_denials",
]

# Same polarity words as ToS;DR, best to worst; reports list clauses worst first.
POLARITIES: Final[tuple[str, ...]] = ("good", "neutral", "bad", "blocker")

# key -> (polarity, short label for readers, what the clause must say for the model)
CLAUSES: Final[dict[str, dict[str, tuple[str, str, str]]]] = {
    "privacy": {
        "sells_personal_data": ("blocker", "Sells your personal data", "personal data is sold or exchanged for money or other value"),
        "shares_for_targeted_ads": ("bad", "Shares data for targeted ads", "personal data is shared with third parties for targeted or cross-context behavioral advertising"),
        "trains_ai_on_user_data": ("bad", "Trains AI on your data", "personal data or user content is used to train or improve AI or machine learning models"),
        "buys_data_from_third_parties": ("bad", "Gets data about you from others", "personal data is obtained from data brokers, partners, or other third parties"),
        "collects_biometric_data": ("bad", "Collects biometric data", "biometric data (face, voice, fingerprint) is collected"),
        "collects_precise_location": ("bad", "Collects precise location", "precise geolocation is collected"),
        "keeps_data_indefinitely": ("bad", "Keeps data indefinitely", "data is kept indefinitely or for as long as the provider wishes"),
        "requires_id_or_face_scan": ("bad", "Asks for ID or a face scan", "users may have to provide a government ID, a selfie, or a face scan, for example to verify age or identity"),
        "does_not_sell_data": ("good", "Does not sell your data", "an explicit statement that personal data is not sold"),
        "account_and_data_deletion": ("good", "Lets you delete your data", "users can delete their account and have their data erased"),
        "breach_notification": ("good", "Tells you about breaches", "users are notified of data breaches"),
    },
    "terms": {
        "trains_ai_on_user_content": ("bad", "Trains AI on your content", "user content may be used to train or improve AI or machine learning models"),
        "binding_arbitration": ("bad", "Forces arbitration", "disputes must go to binding arbitration instead of court"),
        "class_action_waiver": ("bad", "Bans class actions", "users waive the right to join class actions or class arbitration"),
        "changes_without_notice": ("bad", "Changes terms without notice", "terms may change without advance notice, or continued use counts as acceptance"),
        "terminate_without_reason": ("bad", "Can close your account without reason", "the provider may suspend or terminate accounts at its discretion or without reason"),
        "broad_content_license": ("bad", "Takes a broad license to your content", "users grant a perpetual, irrevocable, or sublicensable license to their content"),
        "auto_renewal": ("neutral", "Renews automatically", "subscriptions or paid plans renew automatically"),
        "no_refunds": ("bad", "No refunds", "payments are non-refundable"),
        "user_keeps_ownership": ("good", "You keep ownership of your content", "users keep ownership of the content they create or upload"),
        "notice_before_changes": ("good", "Gives notice before changes", "users get advance notice of material changes to the terms"),
        "limits_liability": ("bad", "Limits its liability to you", "the provider excludes or caps its liability for losses, damages, or failing to deliver the service"),
        "removes_content_without_reason": ("bad", "Can remove your content without reason", "the provider may delete or remove user content at its discretion or without reason"),
        "distant_court": ("bad", "Disputes go to a court of its choosing", "disputes must be brought in specific courts chosen by the provider rather than where the user lives"),
        "foreign_governing_law": ("neutral", "Picks the law that governs", "the terms are governed by the law of a named country or state"),
        "agreement_by_use": ("neutral", "Using the service means agreeing", "simply accessing or using the service counts as accepting the terms"),
        "bans_ad_blockers": ("bad", "Bans ad blockers", "users may not use ad blockers or other tools that block or hide ads"),
    },
}


_UNFAIR_TERMS = "EU Unfair Terms Directive 93/13/EEC, Annex point 1({}) (may be unfair)"

# The law a clause touches, for readers who want to act on it. Only clear-cut references:
# a clause with no single obvious provision (AI training, content licenses) has none.
CLAUSE_LAW: Final[dict[str, dict[str, str]]] = {
    "privacy": {
        "sells_personal_data": "CCPA, Civ. Code § 1798.120 (right to opt out of sale)",
        "shares_for_targeted_ads": "CCPA, Civ. Code § 1798.120 (right to opt out of sharing)",
        "buys_data_from_third_parties": "GDPR Art. 14 (data not obtained from you)",
        "collects_biometric_data": "GDPR Art. 9 (special categories of data)",
        "collects_precise_location": "CCPA, Civ. Code § 1798.121 (right to limit sensitive data)",
        "keeps_data_indefinitely": "GDPR Art. 5(1)(e) (storage limitation)",
        "does_not_sell_data": "CCPA, Civ. Code § 1798.120 (right to opt out of sale)",
        "account_and_data_deletion": "GDPR Art. 17, CCPA, Civ. Code § 1798.105 (right to delete)",
        "breach_notification": "GDPR Art. 34 (telling people about a breach)",
    },
    "terms": {
        "binding_arbitration": _UNFAIR_TERMS.format("q"),
        "class_action_waiver": _UNFAIR_TERMS.format("q"),
        "changes_without_notice": _UNFAIR_TERMS.format("j"),
        "terminate_without_reason": _UNFAIR_TERMS.format("g"),
        "auto_renewal": _UNFAIR_TERMS.format("h"),
        "limits_liability": _UNFAIR_TERMS.format("b"),
        "distant_court": _UNFAIR_TERMS.format("q"),
    },
}


def clause_prompt_lines(doc_type: str) -> str:
    """One prompt line per clause: ``- key: description``."""
    return "\n".join(f"- {key}: {desc}" for key, (_, _, desc) in CLAUSES[doc_type].items())


# Clauses that assert a practice, with the verbs that state it. A quote is a denial, not
# evidence, when it only negates them ("We do not sell your personal information"): small
# models offer such quotes, and the quote check alone accepts them. A negation covers the
# rest of its part of the sentence ("not use your content to train", "never sell or rent"),
# up to punctuation or a turn such as "but".
# Clauses negative by nature ("No refunds", "Changes terms without notice", "you may not use
# ad blockers") are not listed, since a negation is how they are worded.
DENIAL_VERBS: Final[dict[str, str]] = {
    "sells_personal_data": "sell|sells|sold|selling|rent|rents|rented|renting",
    "shares_for_targeted_ads": "share|shares|shared|sharing|disclose|discloses|disclosed|sell|sells|sold|use|uses|used",
    "trains_ai_on_user_data": "train|trains|trained|training|use|uses|used",
    "trains_ai_on_user_content": "train|trains|trained|training|use|uses|used",
    "buys_data_from_third_parties": "buy|buys|bought|purchase|purchases|purchased|obtain|obtains|obtained|receive|receives|received|collect|collects|collected",
    "collects_biometric_data": "collect|collects|collected|use|uses|used|process|processes|processed|store|stores|stored",
    "collects_precise_location": "collect|collects|collected|use|uses|used|track|tracks|tracked|access|accesses|accessed",
    "requires_id_or_face_scan": "ask|asks|asked|require|requires|required|request|requests|requested|collect|collects|collected",
}
# A negation, then up to four words ("do not and will not", "never knowingly"), then the verb.
# Plain ASCII classes and flags both languages share, so the extension's copy matches the same text.
NEGATED_PREFIX: Final[str] = r"(?:\bnot|\bnever|n['\u2019]t|\bno longer)\s+(?:[A-Za-z'\u2019-]+,?\s+){0,4}?"
SENTENCE_PARTS: Final[str] = r"[.;:!?]|\b(?:but|however|except|although|whereas|while)\b"


def denies(key: str, quote: str) -> bool:
    """True if ``quote`` denies the practice clause ``key`` asserts.

    That is when, in every part of the sentence that states the practice, the first verb
    stating it is negated.
    """
    verbs = DENIAL_VERBS.get(key)
    if not verbs:
        return False
    first = re.compile(rf"({NEGATED_PREFIX})?\b(?:{verbs})\b", re.IGNORECASE)
    found = [m for part in re.split(SENTENCE_PARTS, quote, flags=re.IGNORECASE) if (m := first.search(part))]
    return bool(found) and all(m.group(1) for m in found)


def drop_denials(verified: dict[str, list[str]]) -> dict[str, list[str]]:
    """The verified clause quotes without denials; a clause left with none is dropped."""
    kept = {key: [q for q in quotes if not denies(key, q)] for key, quotes in verified.items()}
    return {key: quotes for key, quotes in kept.items() if quotes}


def aggregate_clauses(chunk_results: list[dict[str, Any]], doc_type: str) -> list[dict[str, Any]]:
    """Clauses with at least one verified quote, worst first, then in catalog order.

    Args:
        chunk_results: Chunk results carrying "verified_clauses" (key -> verified quotes).
        doc_type: "privacy" or "terms".

    Returns:
        ``[{"key", "label", "polarity", "evidence", "law"}]``; evidence is the first verified
        quote and law the provision the clause touches (None when there is no clear one).
    """
    catalog = CLAUSES[doc_type]
    found: dict[str, str] = {}
    for item in chunk_results:
        for key, quotes in (item.get("verified_clauses") or {}).items():
            if key in catalog and quotes and key not in found:
                found[key] = quotes[0]
    order = list(catalog)
    keys = sorted(found, key=lambda k: (-POLARITIES.index(catalog[k][0]), order.index(k)))
    return [
        {
            "key": k,
            "label": catalog[k][1],
            "polarity": catalog[k][0],
            "evidence": found[k],
            "law": CLAUSE_LAW[doc_type].get(k),
        }
        for k in keys
    ]
