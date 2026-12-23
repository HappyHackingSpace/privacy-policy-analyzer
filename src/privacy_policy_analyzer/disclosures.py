"""Disclosure checklists for privacy policies: GDPR Art. 13/14 and the CCPA/CPRA.

A policy can score well on clarity and still omit something the law requires a
privacy notice to say. Each checklist item counts as found only when the model
quotes a passage that verifiably occurs in the policy; "not_found" means no such
passage was seen in the analyzed text, not a legal finding that it is missing.
"""

from typing import Any, Final

__all__ = ["CCPA_DISCLOSURES", "CHECKLISTS", "GDPR_DISCLOSURES", "aggregate_disclosures", "disclosure_prompt_lines"]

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


# California's privacy policy contents (Cal. Code Regs. tit. 11, § 7011, and the Civil Code
# sections it implements). Keys carry a prefix because both lists share one reply field.
_CCPA_REGS = "11 CCR § 7011"
CCPA_DISCLOSURES: Final[dict[str, tuple[str, str]]] = {
    "ccpa_categories_collected": (_CCPA_REGS, "categories of personal information collected in the past 12 months"),
    "ccpa_sources": (_CCPA_REGS, "categories of sources the personal information comes from"),
    "ccpa_purposes": (_CCPA_REGS, "business or commercial purposes for collecting, selling, or sharing personal information"),
    "ccpa_third_party_recipients": (_CCPA_REGS, "categories of third parties personal information is disclosed to"),
    "ccpa_sale_or_sharing": (_CCPA_REGS, "whether personal information is sold or shared for cross-context behavioral advertising, and which categories"),
    "ccpa_sensitive_information": (_CCPA_REGS, "whether sensitive personal information is used or disclosed, and the right to limit its use"),
    "ccpa_minors_under_16": (_CCPA_REGS, "whether personal information of consumers under 16 is sold or shared"),
    "ccpa_right_to_know_delete_correct": (_CCPA_REGS, "the rights to know, delete, and correct personal information"),
    "ccpa_right_to_opt_out": ("Civ. Code § 1798.120", "the right to opt out of the sale or sharing of personal information"),
    "ccpa_non_discrimination": ("Civ. Code § 1798.125", "the right not to be discriminated against for exercising privacy rights"),
    "ccpa_request_methods": (_CCPA_REGS, "how to submit requests (for example a web form or toll-free number) and how they are verified"),
    "ccpa_authorized_agent": (_CCPA_REGS, "how an authorized agent can make a request on a consumer's behalf"),
    "ccpa_opt_out_preference_signal": (_CCPA_REGS, "how opt-out preference signals such as Global Privacy Control are processed"),
    "ccpa_retention": ("Civ. Code § 1798.100(a)(3)", "how long each category of personal information is kept, or the criteria used"),
    "ccpa_last_updated": (_CCPA_REGS, "the date the privacy policy was last updated"),
}

# law -> (name in references, items, report field, coverage field)
CHECKLISTS: Final[dict[str, tuple[str, dict[str, tuple[str, str]], str, str]]] = {
    "gdpr": ("GDPR", GDPR_DISCLOSURES, "disclosures", "disclosure_coverage"),
    "ccpa": ("CCPA", CCPA_DISCLOSURES, "ccpa_disclosures", "ccpa_disclosure_coverage"),
}


def disclosure_prompt_lines() -> str:
    """One prompt line per checklist item: ``- key (reference): description``."""
    return "\n".join(
        f"- {key} ({ref}): {desc}"
        for _, items, _, _ in CHECKLISTS.values()
        for key, (ref, desc) in items.items()
    )


def aggregate_disclosures(chunk_results: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge per-chunk verified disclosure quotes into one checklist per law.

    Args:
        chunk_results: Chunk results carrying "verified_disclosures"
            (item key -> verified quotes), as produced by ``analyze``.

    Returns:
        For GDPR ``{"disclosures": {key: {"status", "reference", "evidence"}}, "disclosure_coverage": float}``,
        and the same under ``ccpa_disclosures`` / ``ccpa_disclosure_coverage``. Status is "found" or
        "not_found"; coverage is the found share.
    """
    found: dict[str, str] = {}
    for item in chunk_results:
        for key, quotes in (item.get("verified_disclosures") or {}).items():
            if quotes and key not in found:
                found[key] = quotes[0]
    out: dict[str, Any] = {}
    for law, items, field, coverage_field in CHECKLISTS.values():
        out[field] = {
            key: {
                "status": "found" if key in found else "not_found",
                "reference": f"{law} {ref}",
                "evidence": found.get(key),
            }
            for key, (ref, _) in items.items()
        }
        out[coverage_field] = round(sum(key in found for key in items) / len(items), 2)
    return out
