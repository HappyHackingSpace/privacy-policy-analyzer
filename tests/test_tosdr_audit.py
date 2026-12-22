"""ToS;DR stale-point audit (ToS;DR API and document fetch stubbed)."""

import pytest
from click.testing import CliRunner

from privacy_policy_analyzer import tosdr, tosdr_audit

DOC = "https://example.com/privacy"
TEXT = "We do not sell your personal information. You can unsubscribe from our privacy newsletter, at any time."
SERVICE = {
    "documents": [{"id": 1, "url": DOC}],
    "points": [
        {"id": 10, "status": "approved", "document_id": 1, "title": "Claims not to sell data", "case": {"classification": "good"}},
        {"id": 11, "status": "approved", "document_id": 1, "title": " Keeps data forever", "case": {"classification": "bad"}},
        {"id": 12, "status": "approved", "document_id": 1, "title": "Newsletter opt-out", "case": {"classification": "good"}},
        {"id": 13, "status": "approved", "document_id": None, "title": "No document", "case": {}},
        {"id": 14, "status": "declined", "document_id": 1, "title": "Ignored", "case": {}},
        {"id": 15, "status": "approved", "document_id": 1, "title": "No quote", "case": {}},
        {"id": 16, "status": "approved", "document_id": 1, "title": "Short quote", "case": {}},
        {"id": 17, "status": "pending", "document_id": None, "title": "Arbitration", "case": {"id": 339}},
        {"id": 18, "status": "declined", "document_id": None, "title": "Class action", "case": {"id": 117}},
        {"id": 19, "status": "approved", "document_id": None, "title": "Ownership", "case": {"id": 183}},
    ],
}
QUOTES = {
    10: "We do not sell your personal information.</h4>",
    11: "<p>We keep all data forever.</p>",
    12: 'You can unsubscribe from our <a href="/n">privacy newsletter</a>, at any time.',
    15: None,
    16: "We sell it.",
}


@pytest.fixture
def api(monkeypatch):
    calls = []

    def fake_get_json(url, timeout):
        calls.append(url)
        if "service/v3" in url:
            return SERVICE
        if "point/v1" in url:
            point_id = int(url.rsplit("=", 1)[1])
            if point_id == 12 and calls.count(url) == 1:
                raise tosdr._Unavailable("HTTP 429")
            return {"quote_text": QUOTES[point_id]}
        raise AssertionError(url)

    monkeypatch.setattr(tosdr_audit, "_get_json", fake_get_json)
    monkeypatch.setattr(
        tosdr_audit, "lookup_tosdr", lambda url, timeout: {"service": "Example", "service_id": 7, "url": "https://tosdr.org/en/service/7"}
    )
    return calls


def test_stale_quotes_are_listed_and_current_ones_counted(api):
    fetched = []
    report = tosdr_audit.audit_points("example.com", fetch_text=lambda u: fetched.append(u) or TEXT, sleep=lambda s: None)
    assert (report["checked"], report["current"]) == (3, 2)
    (stale,) = report["stale"]
    assert stale["point_id"] == 11 and stale["quote"] == "We keep all data forever."
    assert stale["edit_url"] == "https://edit.tosdr.org/points/11" and stale["title"] == "Keeps data forever"
    assert {u["point_id"]: u["reason"] for u in report["unchecked"]} == {13: "no_document", 15: "no_quote", 16: "too_short", 19: "no_document"}
    assert report["case_ids"] == [183, 339]  # pending counts, declined does not
    assert fetched == [DOC]  # each document is fetched once


def test_requests_are_paced_and_a_429_is_retried(api):
    waits = []
    tosdr_audit.audit_points("example.com", fetch_text=lambda u: TEXT, sleep=waits.append)
    point_calls = [u for u in api if "point/v1" in u]
    assert len(point_calls) == 6  # five points with a document, one retried after 429
    assert waits.count(tosdr_audit._PACE_SECONDS) == 6 and 5 * tosdr_audit._PACE_SECONDS in waits


def test_unreachable_document_is_unchecked_not_stale(api):
    report = tosdr_audit.audit_points("example.com", fetch_text=lambda u: None, sleep=lambda s: None)
    assert report["stale"] == [] and report["checked"] == 0


def test_cli_csv_lists_stale_points(api, monkeypatch):
    monkeypatch.setattr(tosdr_audit, "fetch_policy_text", lambda u, prefer: TEXT)
    monkeypatch.setattr(tosdr_audit.time, "sleep", lambda s: None)
    out = CliRunner().invoke(tosdr_audit.main, ["example.com", "--csv"])
    assert out.exit_code == 0, out.output
    lines = out.output.strip().splitlines()
    assert lines[0] == "point_id,title,classification,document_url,quote,edit_url" and len(lines) == 2


def test_unknown_service_exits_1(monkeypatch):
    monkeypatch.setattr(tosdr_audit, "lookup_tosdr", lambda url, timeout: None)
    assert CliRunner().invoke(tosdr_audit.main, ["nowhere.example"]).exit_code == 1


def test_unexpected_service_response_is_an_error(api, monkeypatch):
    monkeypatch.setattr(tosdr_audit, "_get_json", lambda url, timeout: ["not", "a", "service"])
    assert "error" in tosdr_audit.audit_points("example.com", fetch_text=lambda u: TEXT, sleep=lambda s: None)


def test_every_mapped_clause_exists():
    from privacy_policy_analyzer.clauses import CLAUSES

    for doc_type, mapping in tosdr_audit.TOSDR_CASES.items():
        assert set(mapping) <= set(CLAUSES[doc_type]), doc_type


def test_suggestions_skip_cases_the_service_already_has():
    reports = {
        "terms": {
            "resolved_url": "https://example.com/terms",
            "clauses": [
                {"key": "binding_arbitration", "label": "Forces arbitration", "evidence": "Disputes go to arbitration."},
                {"key": "class_action_waiver", "label": "Bans class actions", "evidence": "You waive class actions."},
                {"key": "auto_renewal", "label": "Renews automatically", "evidence": "Plans renew."},
                {"key": "trains_ai_on_user_content", "label": "Trains AI on your content", "evidence": "We train on it."},
            ],
        },
        "privacy": {
            "resolved_url": "https://example.com/privacy",
            "clauses": [{"key": "trains_ai_on_user_data", "label": "Trains AI on your data", "evidence": "Models learn."}],
        },
    }
    out = tosdr_audit.suggest_points([339], reports)
    # 339 exists, auto_renewal has no case, and case 504 is suggested once for both documents.
    assert [(s["case_id"], s["clause"]) for s in out] == [(117, "class_action_waiver"), (504, "trains_ai_on_user_content")]
    assert out[0]["case_url"] == "https://edit.tosdr.org/cases/117"
    assert out[0]["quote"] == "You waive class actions." and out[0]["document_url"] == "https://example.com/terms"


def test_cli_refuses_suggest_with_csv():
    out = CliRunner().invoke(tosdr_audit.main, ["example.com", "--suggest", "--csv"])
    assert out.exit_code == 2 and "--suggest" in out.output


def test_cli_suggest_analyzes_both_documents(api, monkeypatch):
    import json

    from privacy_policy_analyzer import AnalysisResult, FetchError

    def fake_analyze(url, doc_type, **kw):
        if doc_type == "privacy":
            raise FetchError("fetch_failed", url)
        clause = {"key": "class_action_waiver", "label": "Bans class actions", "polarity": "bad", "evidence": "No class actions."}
        agg = {"overall_score": 1.0, "confidence": 1.0, "top_strengths": [], "top_risks": [], "red_flags": [], "clauses": [clause]}
        return AnalysisResult(url, "https://example.com/terms", "m", 1, 1, agg, doc_type="terms")

    monkeypatch.setattr(tosdr_audit, "analyze", fake_analyze)
    monkeypatch.setattr(tosdr_audit, "fetch_policy_text", lambda u, prefer: TEXT)
    monkeypatch.setattr(tosdr_audit.time, "sleep", lambda s: None)
    out = CliRunner().invoke(tosdr_audit.main, ["example.com", "--suggest"])
    assert out.exit_code == 0, out.output
    report = json.loads(out.output)
    assert [s["case_id"] for s in report["suggestions"]] == [117]
    assert report["analysis_errors"] == {"privacy": "fetch_failed"}
