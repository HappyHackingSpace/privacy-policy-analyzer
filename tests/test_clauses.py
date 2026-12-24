"""Named clauses (LLM stubbed)."""

import clause
from clause import analysis
from clause.clauses import CLAUSES, POLARITIES, aggregate_clauses, clause_prompt_lines
from clause.prompts import build_user_prompt

TERMS = (
    "We may use your content to train our machine learning models. "
    "You keep ownership of everything you upload. "
    "Any dispute will be resolved by binding arbitration. "
) * 5


def test_every_clause_has_a_known_polarity_and_is_in_its_prompt_only():
    for doc_type, catalog in CLAUSES.items():
        prompt = build_user_prompt("x", doc_type=doc_type)
        other = build_user_prompt("x", doc_type="terms" if doc_type == "privacy" else "privacy")
        for key, (polarity, label, _) in catalog.items():
            assert polarity in POLARITIES and label
            assert f"- {key}: " in prompt
            assert f"- {key}: " not in other


def test_aggregate_lists_found_clauses_worst_first_with_first_quote():
    results = [
        {"verified_clauses": {"does_not_sell_data": ["We do not sell data"], "bogus": ["x"]}},
        {"verified_clauses": {"sells_personal_data": ["We sell data"], "does_not_sell_data": ["later"]}},
        {"verified_clauses": {"shares_for_targeted_ads": ["ads partners"]}},
    ]
    assert aggregate_clauses(results, "privacy") == [
        {"key": "sells_personal_data", "label": "Sells your personal data", "polarity": "blocker", "evidence": "We sell data", "law": SALE},
        {"key": "shares_for_targeted_ads", "label": "Shares data for targeted ads", "polarity": "bad", "evidence": "ads partners", "law": SHARING},
        {"key": "does_not_sell_data", "label": "Does not sell your data", "polarity": "good", "evidence": "We do not sell data", "law": SALE},
    ]


SALE = "CCPA, Civ. Code § 1798.120 (right to opt out of sale)"
SHARING = "CCPA, Civ. Code § 1798.120 (right to opt out of sharing)"


def test_every_law_reference_belongs_to_a_known_clause():
    from clause.clauses import CLAUSE_LAW, CLAUSES

    for doc_type, laws in CLAUSE_LAW.items():
        assert set(laws) <= set(CLAUSES[doc_type]), doc_type


def test_clause_without_a_clear_law_has_none():
    results = [{"verified_clauses": {"trains_ai_on_user_content": ["We train on it."], "binding_arbitration": ["Arbitration."]}}]
    assert {c["key"]: c["law"] for c in aggregate_clauses(results, "terms")} == {
        "trains_ai_on_user_content": None,
        "binding_arbitration": "EU Unfair Terms Directive 93/13/EEC, Annex point 1(q) (may be unfair)",
    }


def test_analyze_reports_only_clauses_quoted_from_the_document(monkeypatch):
    reply = {
        "scores": {k: 5 for k in clause.TERMS_SCORING_WEIGHTS},
        "rationales": {},
        "clauses": {
            "trains_ai_on_user_content": "We may use your content to train our machine learning models.",
            "user_keeps_ownership": "You keep ownership of everything you upload.",
            # invented: the document never says this
            "class_action_waiver": "You waive any right to a class action.",
        },
    }
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, url))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": TERMS)
    monkeypatch.setattr(analysis, "analyze_chunk_json", lambda chunk, model, doc_type, laws=None, language=None: dict(reply))
    result = analysis.analyze("https://example.com", model="m", doc_type="terms")
    assert [c["key"] for c in result.aggregate["clauses"]] == ["trains_ai_on_user_content", "user_keeps_ownership"]
    assert result.to_dict()["clauses"] == [
        {"label": "Trains AI on your content", "polarity": "bad"},
        {"label": "You keep ownership of your content", "polarity": "good"},
    ]


def test_red_flags_that_match_a_clause_description_are_kept(monkeypatch):
    # Clause descriptions name real practices; only the scoring rubric counts as an echo.
    reply = {
        "scores": {k: 5 for k in clause.TERMS_SCORING_WEIGHTS},
        "red_flags": ["Payments are non-refundable.", "Mandatory arbitration combined with a class-action waiver."],
    }
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, url))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": TERMS)
    monkeypatch.setattr(analysis, "analyze_chunk_json", lambda chunk, model, doc_type, laws=None, language=None: dict(reply))
    result = analysis.analyze("https://example.com", model="m", doc_type="terms")
    assert result.aggregate["red_flags"] == ["Payments are non-refundable."]


def test_terms_clauses_cover_every_claudette_unfair_category():
    # CLAUDETTE / LexGLUE UNFAIR-ToS categories, so benchmark labels map onto our keys.
    claudette = {
        "arbitration": "binding_arbitration",
        "unilateral change": "changes_without_notice",
        "content removal": "removes_content_without_reason",
        "jurisdiction": "distant_court",
        "choice of law": "foreign_governing_law",
        "limitation of liability": "limits_liability",
        "unilateral termination": "terminate_without_reason",
        "contract by using": "agreement_by_use",
    }
    assert set(claudette.values()) <= set(CLAUSES["terms"])


def test_id_checks_and_ad_blocker_bans_are_named():
    # Asked for by ToS;DR's community: age-verification laws and ad-blocker bans spread in 2025-2026.
    assert CLAUSES["privacy"]["requires_id_or_face_scan"][0] == "bad"
    assert CLAUSES["terms"]["bans_ad_blockers"][0] == "bad"
    assert "requires_id_or_face_scan" in clause_prompt_lines("privacy")
    assert "bans_ad_blockers" in clause_prompt_lines("terms")
