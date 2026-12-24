import json
from pathlib import Path

import pytest
from click.testing import CliRunner

import clause
from clause import AnalysisCache, analysis, prompts
from clause.cli import main
from clause.disclosures import CHECKLISTS, DEFAULT_LAWS, aggregate_disclosures, normalize_laws

POLICY = (
    "Acme Ltda is the controller. Write to privacy@acme.example. "
    "Our data protection officer is Ana Silva, dpo@acme.example. "
    "We process your email to send receipts."
)
SHARED = json.loads(
    (Path(__file__).parent.parent / "extension" / "shared.json").read_text()
)


def test_the_default_prompt_is_unchanged_so_existing_caches_stay_valid():
    assert prompts.build_user_prompt("{x}", doc_type="privacy") == SHARED["prompts"][
        "privacy"
    ].replace("{chunk}", "{x}")


def test_the_prompt_lists_only_the_chosen_laws():
    lgpd = prompts.build_user_prompt("x", laws=("lgpd",))
    assert "lgpd_dpo_contact (Art. 41, §1)" in lgpd
    assert "dpo_contact (Art. 13(1)(b))" not in lgpd and "ccpa_" not in lgpd
    none = prompts.build_user_prompt("x", laws=())
    assert "Disclosures:" not in none and "Clauses:" in none


def test_laws_are_checked_deduplicated_and_kept_in_registry_order():
    assert normalize_laws(["lgpd", "gdpr", "lgpd"]) == ("gdpr", "lgpd")
    assert normalize_laws([]) == ()
    with pytest.raises(ValueError, match="unknown law 'hipaa'"):
        normalize_laws(["hipaa"])


def _stub_site(monkeypatch, prompts_seen):
    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", None)
    )
    monkeypatch.setattr(
        analysis, "fetch_policy_text", lambda url, prefer="auto": POLICY
    )
    monkeypatch.setattr(analysis, "check_third_parties", lambda *a: None)
    monkeypatch.setattr(analysis, "check_gpc", lambda *a: {"declared": False})

    def complete(system, user, model):
        prompts_seen.append(user)
        return {
            "scores": {k: 7 for k in clause.SCORING_WEIGHTS},
            "rationales": {},
            "disclosures": {
                "lgpd_dpo_contact": "Our data protection officer is Ana Silva, dpo@acme.example.",
                "dpo_contact": "Our data protection officer is Ana Silva, dpo@acme.example.",
            },
        }

    monkeypatch.setattr(analysis, "complete_json", complete)


def test_analyze_reports_only_the_chosen_checklists(monkeypatch, tmp_path):
    seen: list[str] = []
    _stub_site(monkeypatch, seen)
    result = analysis.analyze("https://acme.example", model="m", laws=("lgpd",))
    agg = result.aggregate
    assert agg["lgpd_disclosures"]["lgpd_dpo_contact"]["status"] == "found"
    assert (
        agg["lgpd_disclosures"]["lgpd_dpo_contact"]["reference"] == "LGPD Art. 41, §1"
    )
    assert agg["lgpd_disclosure_coverage"] == round(1 / len(CHECKLISTS["lgpd"][1]), 2)
    assert "disclosures" not in agg and "ccpa_disclosures" not in agg
    assert "lgpd_disclosure_coverage" in result.to_dict(report="summary")
    assert "ccpa_" not in seen[0]


def test_each_set_of_laws_has_its_own_cache_entry(monkeypatch, tmp_path):
    seen: list[str] = []
    _stub_site(monkeypatch, seen)
    with AnalysisCache(tmp_path) as cache:
        analysis.analyze("https://acme.example", model="m", cache=cache)
        analysis.analyze("https://acme.example", model="m", cache=cache, laws=("lgpd",))
        again = analysis.analyze(
            "https://acme.example", model="m", cache=cache, laws=("lgpd",)
        )
    assert len(seen) == 2 and again.cached
    assert "disclosures" not in again.aggregate


def test_terms_of_service_ignore_the_laws(monkeypatch):
    seen: list[str] = []
    _stub_site(monkeypatch, seen)
    result = analysis.analyze(
        "https://acme.example", doc_type="terms", model="m", laws=("lgpd",)
    )
    assert not any(k.endswith("disclosures") for k in result.aggregate)


def test_cli_law_option(monkeypatch):
    import clause.cli as cli_mod

    seen = []

    def fake_analyze(url, **kwargs):
        seen.append(kwargs["laws"])
        raise SystemExit(0)

    monkeypatch.setattr(cli_mod, "analyze", fake_analyze)
    runner = CliRunner()
    assert (
        runner.invoke(
            main, ["https://a.example", "--law", "lgpd", "--law", "gdpr"]
        ).exit_code
        == 0
    )
    assert runner.invoke(main, ["https://a.example", "--law", "none"]).exit_code == 0
    assert runner.invoke(main, ["https://a.example"]).exit_code == 0
    assert seen == [("gdpr", "lgpd"), (), DEFAULT_LAWS]
    bad = runner.invoke(main, ["https://a.example", "--law", "hipaa"])
    assert bad.exit_code == 2 and "hipaa" in bad.output


def test_no_laws_drops_the_disclosures_field_from_the_reply_schema():
    assert '"disclosures": {' in prompts.build_user_prompt("x")
    assert '"disclosures"' not in prompts.build_user_prompt("x", laws=())


def test_rubric_echoes_follow_the_chosen_laws():
    lgpd_line = "the specific purpose of processing"
    ccpa_line = "the date the privacy policy was last updated"
    assert lgpd_line in prompts.echo_rubric("privacy", ("lgpd",))
    assert ccpa_line not in prompts.echo_rubric("privacy", ("lgpd",))
    assert prompts.echo_rubric("privacy") == SHARED["echo_rubrics"]["privacy"]


def test_library_rejects_unknown_laws_for_every_doc_type_and_bare_strings(monkeypatch):
    monkeypatch.setattr(analysis, "resolve_document_url", lambda *a: pytest.fail("network used"))
    with pytest.raises(ValueError, match="hipaa"):
        analysis.analyze("https://acme.example", doc_type="terms", model="m", laws=["hipaa"])
    with pytest.raises(TypeError, match="list of law names"):
        analysis.analyze("https://acme.example", model="m", laws="lgpd")


def test_none_cannot_be_combined_with_a_law(tmp_path):
    bad = CliRunner().invoke(main, ["https://a.example", "--law", "none", "--law", "lgpd"])
    assert bad.exit_code == 2 and "none" in bad.output


def test_india_dpdp_checklist_is_opt_in_and_reported_on_its_own():
    dpdp = prompts.build_user_prompt("x", laws=("dpdp",))
    assert "dpdp_complaint_to_board (s. 5(1)(iii))" in dpdp
    assert "lgpd_" not in dpdp and "ccpa_" not in dpdp
    assert "dpdp_" not in prompts.build_user_prompt("x")
    agg = aggregate_disclosures(
        [{"verified_disclosures": {"dpdp_contact": ["Write to our Data Protection Officer at dpo@acme.example."]}}],
        laws=("dpdp",),
    )
    assert set(agg) == {"dpdp_disclosures", "dpdp_disclosure_coverage"}
    assert agg["dpdp_disclosures"]["dpdp_contact"]["status"] == "found"
    assert agg["dpdp_disclosures"]["dpdp_contact"]["reference"] == "DPDP Act s. 8(9)"
