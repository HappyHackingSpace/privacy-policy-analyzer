"""Comparing one document type across sites."""

import json
import re

from click.testing import CliRunner

from privacy_policy_analyzer import AnalysisResult, FetchError, compare
from privacy_policy_analyzer.compare import compare_reports
from privacy_policy_analyzer.htmlreport import render_compare_html

HOSTILE = '<script>alert(1)</script>"'


def _report(grade, clauses, url="https://a.example/privacy"):
    return {
        "status": "ok",
        "grade": grade,
        "overall_score": 70.0,
        "resolved_url": url,
        "clauses": clauses,
    }


def _clause(key, quote):
    return {"key": key, "label": key, "polarity": "?", "evidence": quote, "law": None}


REPORTS = {
    "a.example": _report(
        "B",
        [
            _clause("does_not_sell_data", "We never sell data."),
            _clause("collects_precise_location", "GPS."),
        ],
    ),
    "b.example": _report(
        "E",
        [
            _clause("sells_personal_data", "We sell data."),
            _clause("collects_precise_location", "Exact location."),
        ],
        "https://b.example/p",
    ),
    "c.example": {"status": "error", "reason": "fetch_failed", "url": "c.example"},
}


def test_clauses_line_up_worst_first_and_keep_not_seen_apart():
    out = compare_reports("privacy", REPORTS)
    assert [c["key"] for c in out["clauses"]] == [
        "sells_personal_data",
        "collects_precise_location",
        "does_not_sell_data",
    ]
    sells = out["clauses"][0]
    # Labels and polarity come from the catalog, not from the report.
    assert (
        sells["label"] == "Sells your personal data" and sells["polarity"] == "blocker"
    )
    assert sells["law"].startswith("CCPA")
    # A failed site has no column: it was not analyzed, so "not seen" would be wrong there.
    assert sells["found"] == {"a.example": None, "b.example": "We sell data."}
    assert out["sites"][2] == {
        "site": "c.example",
        "status": "error",
        "reason": "fetch_failed",
    }
    assert out["sites"][1]["grade"] == "E"


def test_unknown_clause_keys_are_dropped():
    out = compare_reports(
        "terms", {"a.example": _report("A", [_clause("not_a_clause", "x")])}
    )
    assert out["clauses"] == []


def test_page_escapes_everything_and_marks_not_seen():
    reports = {
        HOSTILE: _report(
            "C", [_clause("sells_personal_data", HOSTILE)], url="javascript:alert(1)"
        ),
        "b.example": _report("A", []),
    }
    page = render_compare_html(compare_reports("privacy", reports))
    assert "<script" not in page and 'href="javascript' not in page
    assert not re.search(r'(?:src|href)="(?!https?://a\.example)', page)
    assert "Content-Security-Policy" in page
    assert page.count(">not seen<") == 1
    assert "Civ. Code § 1798.120" in page


def test_failed_site_gets_no_column_of_not_seen():
    page = render_compare_html(compare_reports("privacy", REPORTS))
    assert page.count('<th class="site">') == 2
    assert page.count(">not seen<") == 2  # a.example: sells; b.example: does not sell
    assert "Not analyzed: c.example (fetch_failed)" in page


def test_page_without_any_clause_says_so():
    page = render_compare_html(
        compare_reports(
            "terms", {"a.example": _report("A", []), "b.example": _report("B", [])}
        )
    )
    assert "None of the named clauses was seen" in page and "<table" not in page


def test_cli_compares_sites_and_writes_html(monkeypatch, tmp_path):
    calls = []

    def fake_analyze(site, doc_type, model, cache):
        calls.append(site)
        if site == "down.example":
            raise FetchError("fetch_failed", site)
        agg = {
            "overall_score": 80.0,
            "confidence": 1.0,
            "top_strengths": [],
            "top_risks": [],
            "red_flags": [],
            "clauses": [
                {
                    "key": "binding_arbitration",
                    "label": "x",
                    "polarity": "bad",
                    "evidence": f"{site} arbitrates.",
                }
            ],
        }
        return AnalysisResult(
            site, f"https://{site}/terms", "m", 1, 1, agg, doc_type="terms"
        )

    monkeypatch.setattr(compare, "analyze", fake_analyze)
    page = tmp_path / "c.html"
    out = CliRunner().invoke(
        compare.main,
        [
            "a.example",
            "b.example",
            "down.example",
            "a.example",
            "--doc-type",
            "terms",
            "--html",
            str(page),
            "--cache-dir",
            str(tmp_path / "cache"),
        ],
    )
    assert out.exit_code == 0, out.output
    report = json.loads(out.stdout)
    assert [s["site"] for s in report["sites"]] == [
        "a.example",
        "b.example",
        "down.example",
    ]
    assert calls == [
        "a.example",
        "b.example",
        "down.example",
    ]  # a repeated site costs no second analysis
    assert report["clauses"][0]["found"] == {
        "a.example": "a.example arbitrates.",
        "b.example": "b.example arbitrates.",
    }
    assert "Terms of service compared" in page.read_text()


def test_cli_needs_two_different_sites(tmp_path):
    out = CliRunner().invoke(compare.main, ["a.example", "a.example"])
    assert out.exit_code == 2 and "two different sites" in out.output


def test_cli_fails_when_no_site_could_be_analyzed(monkeypatch, tmp_path):
    def down(site, **kw):
        raise FetchError("fetch_failed", site)

    monkeypatch.setattr(compare, "analyze", down)
    out = CliRunner().invoke(
        compare.main, ["a.example", "b.example", "--cache-dir", str(tmp_path)]
    )
    assert out.exit_code == 1
