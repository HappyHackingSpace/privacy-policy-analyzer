"""GDPR Art. 13/14 disclosure checklist (LLM stubbed)."""

import privacy_policy_analyzer as ppa
from privacy_policy_analyzer import analysis
from privacy_policy_analyzer.disclosures import GDPR_DISCLOSURES, aggregate_disclosures
from privacy_policy_analyzer.prompts import build_user_prompt

POLICY = (
    "Example Ltd is the controller; contact us at privacy@example.com. "
    "We keep account data for 24 months after your last login. "
    "You may lodge a complaint with your local supervisory authority. "
) * 5


def test_prompt_lists_every_item_for_privacy_only():
    privacy = build_user_prompt("x", doc_type="privacy")
    for key, (ref, _) in GDPR_DISCLOSURES.items():
        assert f"- {key} ({ref})" in privacy
    assert "dpo_contact" not in build_user_prompt("x", doc_type="terms")


def test_aggregate_marks_found_items_with_first_verified_quote():
    results = [
        {"verified_disclosures": {"retention_period": ["keep for 24 months"], "bogus_key": ["x"]}},
        {"verified_disclosures": {"retention_period": ["later quote"], "dpo_contact": ["dpo@example.com"]}},
    ]
    out = aggregate_disclosures(results)
    d = out["disclosures"]
    assert set(d) == set(GDPR_DISCLOSURES)
    assert d["retention_period"] == {"status": "found", "reference": "GDPR Art. 13(2)(a)", "evidence": "keep for 24 months"}
    assert d["dpo_contact"]["status"] == "found"
    assert d["source_of_data"] == {"status": "not_found", "reference": "GDPR Art. 14(2)(f)", "evidence": None}
    assert out["disclosure_coverage"] == round(2 / len(GDPR_DISCLOSURES), 2)


def _stub(monkeypatch, reply):
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, None))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": POLICY)
    monkeypatch.setattr(analysis, "analyze_chunk_json", lambda chunk, model, doc_type: dict(reply))


def test_analyze_only_counts_verified_disclosures(monkeypatch):
    _stub(
        monkeypatch,
        {
            "scores": {k: 7 for k in ppa.SCORING_WEIGHTS},
            "rationales": {},
            "disclosures": {
                "controller_identity_and_contact": "Example Ltd is the controller; contact us at privacy@example.com.",
                "complaint_to_authority": "lodge a complaint with your local supervisory authority",
                # invented: does not occur in the policy
                "dpo_contact": "Our DPO can be reached at dpo@example.com.",
            },
        },
    )
    result = analysis.analyze("https://example.com", model="m")
    d = result.aggregate["disclosures"]
    assert d["controller_identity_and_contact"]["status"] == "found"
    assert d["complaint_to_authority"]["status"] == "found"
    assert d["dpo_contact"]["status"] == "not_found"
    assert result.aggregate["disclosure_coverage"] == round(2 / len(GDPR_DISCLOSURES), 2)
    assert "disclosures" in result.to_dict(report="detailed")
    assert "disclosures" not in result.to_dict(report="summary")


def test_terms_analysis_has_no_gdpr_checklist(monkeypatch):
    _stub(monkeypatch, {"scores": {k: 7 for k in ppa.TERMS_SCORING_WEIGHTS}, "rationales": {}})
    result = analysis.analyze("https://example.com", model="m", doc_type="terms")
    assert "disclosures" not in result.aggregate


def test_summary_carries_coverage_when_checklist_exists():
    from privacy_policy_analyzer import AnalysisResult

    agg = {"overall_score": 1.0, "confidence": 1.0, "top_strengths": [], "top_risks": [], "red_flags": []}
    plain = AnalysisResult("u", "r", "m", 1, 1, dict(agg))
    assert "disclosure_coverage" not in plain.to_dict()
    checked = AnalysisResult("u", "r", "m", 1, 1, {**agg, "disclosure_coverage": 0.5})
    assert checked.to_dict()["disclosure_coverage"] == 0.5


def test_ccpa_checklist_is_reported_next_to_gdpr():
    from privacy_policy_analyzer.disclosures import CCPA_DISCLOSURES

    prompt = build_user_prompt("x", doc_type="privacy")
    for key, (ref, _) in CCPA_DISCLOSURES.items():
        assert key.startswith("ccpa_") and f"- {key} ({ref})" in prompt
    assert not set(CCPA_DISCLOSURES) & set(GDPR_DISCLOSURES)
    out = aggregate_disclosures(
        [{"verified_disclosures": {"ccpa_right_to_opt_out": ["Do Not Sell or Share"], "retention_period": ["24 months"]}}]
    )
    assert out["ccpa_disclosures"]["ccpa_right_to_opt_out"] == {
        "status": "found",
        "reference": "CCPA Civ. Code § 1798.120",
        "evidence": "Do Not Sell or Share",
    }
    assert out["ccpa_disclosure_coverage"] == round(1 / len(CCPA_DISCLOSURES), 2)
    # A GDPR item does not count toward the CCPA list, and the other way round.
    assert out["disclosure_coverage"] == round(1 / len(GDPR_DISCLOSURES), 2)
