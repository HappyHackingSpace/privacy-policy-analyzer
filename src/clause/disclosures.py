"""Disclosure checklists for privacy policies: GDPR Art. 13/14, the CCPA/CPRA, Brazil's LGPD and India's DPDP Act.

A policy can score well on clarity and still omit something the law requires a
privacy notice to say. Each checklist item counts as found only when the model
quotes a passage that verifiably occurs in the policy; "not_found" means no such
passage was seen in the analyzed text, not a legal finding that it is missing.
"""

from collections.abc import Iterable
from typing import Any, Final

__all__ = [
    "CCPA_DISCLOSURES",
    "CHECKLISTS",
    "DEFAULT_LAWS",
    "DPDP_DISCLOSURES",
    "GDPR_DISCLOSURES",
    "LGPD_DISCLOSURES",
    "aggregate_disclosures",
    "disclosure_prompt_lines",
    "normalize_laws",
]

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

# Brazil's Lei Geral de Proteção de Dados (Lei 13.709/2018): what Art. 9 says the data subject
# must be told, and Art. 41 §1, which requires publishing the data protection officer's contact.
LGPD_DISCLOSURES: Final[dict[str, tuple[str, str]]] = {
    "lgpd_purpose": ("Art. 9, I", "the specific purpose of processing"),
    "lgpd_form_and_duration": ("Art. 9, II", "how personal data is processed and for how long"),
    "lgpd_controller_identity": ("Art. 9, III", "who the controller is"),
    "lgpd_controller_contact": ("Art. 9, IV", "how to contact the controller"),
    "lgpd_shared_use": ("Art. 9, V", "whether the controller shares personal data, and for what purpose"),
    "lgpd_processing_agents": ("Art. 9, VI", "the responsibilities of the agents that carry out the processing"),
    "lgpd_data_subject_rights": (
        "Art. 9, VII",
        "the data subject's rights under Art. 18, including confirmation, access, correction, anonymization, "
        "blocking or deletion, portability, information about sharing and about refusing consent, revoking "
        "consent, and petitioning the national authority (ANPD)",
    ),
    "lgpd_dpo_contact": ("Art. 41, §1", "the identity and contact details of the data protection officer (encarregado)"),
}

# India's Digital Personal Data Protection Act, 2023: the notice s. 5(1) requires before consent,
# with the minimum contents Rule 3 of the DPDP Rules, 2025 adds, the contact s. 8(9) requires
# publishing, and the rights in ss. 11-14 the notice must explain how to exercise.
DPDP_DISCLOSURES: Final[dict[str, tuple[str, str]]] = {
    "dpdp_personal_data": ("s. 5(1)(i)", "an itemised description of the personal data processed"),
    "dpdp_purpose": ("s. 5(1)(i)", "the specified purpose of processing and the goods, services or uses it enables"),
    "dpdp_withdraw_consent": ("s. 6(4)", "how to withdraw consent, as easily as it was given"),
    "dpdp_grievance_redressal": ("s. 13", "how to raise a grievance with the data fiduciary"),
    "dpdp_complaint_to_board": ("s. 5(1)(iii)", "how to complain to the Data Protection Board of India"),
    "dpdp_rights": (
        "ss. 11-14, Rule 3(c)(ii)",
        "how to exercise the rights to a summary of the personal data processed, to correction, completion, "
        "updating and erasure, and to nominate someone, with the link or other means to do so; listing the "
        "rights alone is not enough",
    ),
    "dpdp_contact": (
        "s. 8(9)",
        "business contact details of the data protection officer, or of a person who answers questions "
        "about the processing",
    ),
}

# law -> (name in references, items, report field, coverage field)
CHECKLISTS: Final[dict[str, tuple[str, dict[str, tuple[str, str]], str, str]]] = {
    "gdpr": ("GDPR", GDPR_DISCLOSURES, "disclosures", "disclosure_coverage"),
    "ccpa": ("CCPA", CCPA_DISCLOSURES, "ccpa_disclosures", "ccpa_disclosure_coverage"),
    "lgpd": ("LGPD", LGPD_DISCLOSURES, "lgpd_disclosures", "lgpd_disclosure_coverage"),
    "dpdp": ("DPDP Act", DPDP_DISCLOSURES, "dpdp_disclosures", "dpdp_disclosure_coverage"),
}

# Every item is a prompt line and a possible quote in each chunk's reply, so laws beyond
# these two are opt-in rather than paid for on every analysis.
DEFAULT_LAWS: Final[tuple[str, ...]] = ("gdpr", "ccpa")


def normalize_laws(laws: Iterable[str]) -> tuple[str, ...]:
    """Validated, deduplicated laws in checklist order, so equal choices share a cache entry.

    Raises:
        TypeError: For a bare string, which would otherwise read as one law per letter.
        ValueError: For a law with no checklist.
    """
    if isinstance(laws, str):
        raise TypeError(f"laws must be a list of law names, such as [{laws!r}]")
    chosen = set(laws)
    if unknown := sorted(chosen - CHECKLISTS.keys()):
        raise ValueError(f"unknown law {unknown[0]!r}; expected some of {tuple(CHECKLISTS)}")
    return tuple(law for law in CHECKLISTS if law in chosen)


def disclosure_prompt_lines(laws: Iterable[str] = DEFAULT_LAWS) -> str:
    """One prompt line per checklist item of ``laws``: ``- key (reference): description``."""
    return "\n".join(
        f"- {key} ({ref}): {desc}"
        for law in normalize_laws(laws)
        for key, (ref, desc) in CHECKLISTS[law][1].items()
    )


def aggregate_disclosures(chunk_results: list[dict[str, Any]], laws: Iterable[str] = DEFAULT_LAWS) -> dict[str, Any]:
    """Merge per-chunk verified disclosure quotes into one checklist per law.

    Args:
        chunk_results: Chunk results carrying "verified_disclosures"
            (item key -> verified quotes), as produced by ``analyze``.
        laws: Which checklists to report (keys of ``CHECKLISTS``).

    Returns:
        For GDPR ``{"disclosures": {key: {"status", "reference", "evidence"}}, "disclosure_coverage": float}``,
        and the same under ``ccpa_disclosures`` / ``ccpa_disclosure_coverage`` and
        ``lgpd_disclosures`` / ``lgpd_disclosure_coverage`` and ``dpdp_disclosures`` /
        ``dpdp_disclosure_coverage``, for the chosen laws only. Status is
        "found" or "not_found"; coverage is the found share.
    """
    found: dict[str, str] = {}
    for item in chunk_results:
        for key, quotes in (item.get("verified_disclosures") or {}).items():
            if quotes and key not in found:
                found[key] = quotes[0]
    out: dict[str, Any] = {}
    for name, items, field, coverage_field in (CHECKLISTS[law] for law in normalize_laws(laws)):
        out[field] = {
            key: {
                "status": "found" if key in found else "not_found",
                "reference": f"{name} {ref}",
                "evidence": found.get(key),
            }
            for key, (ref, _) in items.items()
        }
        out[coverage_field] = round(sum(key in found for key in items) / len(items), 2)
    return out
