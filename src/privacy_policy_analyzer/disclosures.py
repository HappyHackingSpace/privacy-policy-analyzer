"""GDPR Art. 13/14 disclosure checklist for privacy policies.

A policy can score well on clarity and still omit something the GDPR requires a
privacy notice to say. Each checklist item counts as found only when the model
quotes a passage that verifiably occurs in the policy; "not_found" means no such
passage was seen in the analyzed text, not a legal finding that it is missing.
"""

from typing import Any, Final

__all__ = ["GDPR_DISCLOSURES", "disclosure_prompt_lines", "aggregate_disclosures"]

# key -> (GDPR reference, what the notice must tell the user)
GDPR_DISCLOSURES: Final[dict[str, tuple[str, str]]] = {
    "controller_identity_and_contact": ("Art. 13(1)(a)", "who the controller is and how to contact them"),
    "dpo_contact": ("Art. 13(1)(b)", "contact details of the data protection officer"),
    "purposes_and_legal_basis": ("Art. 13(1)(c)", "purposes of processing and their legal basis"),
    "legitimate_interests": ("Art. 13(1)(d)", "the legitimate interests pursued, where relied on"),
    "recipients": ("Art. 13(1)(e)", "recipients or categories of recipients"),
    "international_transfers": ("Art. 13(1)(f)", "transfers outside the EU/EEA and the safeguards used"),
    "retention_period": ("Art. 13(2)(a)", "how long data is kept, or the criteria used"),
    "data_subject_rights": ("Art. 13(2)(b)", "rights of access, rectification, erasure, restriction, objection, portability"),
    "consent_withdrawal": ("Art. 13(2)(c)", "the right to withdraw consent at any time"),
    "complaint_to_authority": ("Art. 13(2)(d)", "the right to complain to a supervisory authority"),
    "statutory_or_contractual_requirement": ("Art. 13(2)(e)", "whether providing data is required and the consequences of not doing so"),
    "automated_decision_making": ("Art. 13(2)(f)", "automated decision-making or profiling and its logic and effects"),
    "categories_of_data": ("Art. 14(1)(d)", "categories of personal data concerned"),
    "source_of_data": ("Art. 14(2)(f)", "where data not collected from the user comes from"),
}


def disclosure_prompt_lines() -> str:
    """One prompt line per checklist item: ``- key (Art. ...): description``."""
    return "\n".join(f"- {key} ({ref}): {desc}" for key, (ref, desc) in GDPR_DISCLOSURES.items())


def aggregate_disclosures(chunk_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge per-chunk verified disclosure quotes into one checklist.

    Args:
        chunk_results: Chunk results carrying "verified_disclosures"
            (item key -> verified quotes), as produced by ``analyze``.

    Returns:
        ``{"disclosures": {key: {"status", "reference", "evidence"}}, "disclosure_coverage": float}``
        where status is "found" or "not_found" and coverage is the found share.
    """
    found: dict[str, str] = {}
    for item in chunk_results:
        for key, quotes in (item.get("verified_disclosures") or {}).items():
            if key in GDPR_DISCLOSURES and quotes and key not in found:
                found[key] = quotes[0]
    checklist = {
        key: {
            "status": "found" if key in found else "not_found",
            "reference": f"GDPR {ref}",
            "evidence": found.get(key),
        }
        for key, (ref, _) in GDPR_DISCLOSURES.items()
    }
    return {
        "disclosures": checklist,
        "disclosure_coverage": round(len(found) / len(GDPR_DISCLOSURES), 2),
    }
