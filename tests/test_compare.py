"""Comparing one document type across sites."""

import json
import re

from click.testing import CliRunner

from clause import AnalysisResult, FetchError, compare
from clause.compare import compare_reports
from clause.htmlreport import render_compare_html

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

    def fake_analyze(site, doc_type, model, cache, flows=False):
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
    # Sites run in parallel, so calls arrive in any order; a repeated site costs no second analysis.
    assert sorted(calls) == ["a.example", "b.example", "down.example"]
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


def _flows(*practices, **extra):
    return {"status": "ok", "practices": list(practices), "failed_parts": 0, "truncated": False, **extra}


def _practice(data, purposes, recipients, named, quote):
    return {"data": data, "purposes": purposes, "recipients": recipients, "named": named, "quote": quote}


FLOW_REPORTS = {
    "a.example": {
        **_report("B", []),
        "data_flows": _flows(
            _practice(["location"], ["advertising"], ["advertisers"], ["Acme Ads"], "We share location with Acme Ads."),
            _practice(["location", "contact"], ["service"], ["service_providers"], [], "Hosts store your email and location."),
            _practice(["mystery"], [], [], [], "Unknown kind."),
        ),
    },
    "b.example": {**_report("C", [], "https://b.example/p"), "data_flows": _flows(cut_parts=1)},
    "c.example": {**_report("D", []), "data_flows": {"status": "failed", "practices": [], "failed_parts": 1}},
    "d.example": {"status": "error", "reason": "fetch_failed", "url": "d.example"},
}


def test_data_rows_line_up_who_gets_each_kind_of_data():
    out = compare_reports("privacy", FLOW_REPORTS)
    assert [s.get("flows") for s in out["sites"]] == ["ok", "incomplete", "failed", None]
    assert [row["key"] for row in out["data"]] == ["contact", "location"]
    location = out["data"][1]
    assert location["label"] == "Location"
    assert location["found"] == {
        "a.example": {
            "purposes": ["advertising", "service"],
            "recipients": ["advertisers", "service_providers"],
            "named": ["Acme Ads"],
            "quote": "We share location with Acme Ads.",
        },
        "b.example": None,
        "c.example": None,
    }


def test_without_flows_there_are_no_data_rows():
    assert "data" not in compare_reports("privacy", REPORTS)


def test_page_shows_data_rows_and_tells_not_read_from_not_mentioned():
    page = render_compare_html(compare_reports("privacy", FLOW_REPORTS))
    assert "Who gets your data" in page
    assert "Advertisers and ad networks, Service providers, Acme Ads" in page
    assert page.count("not read") == 2  # c.example's two cells
    assert "not mentioned" in page
    assert "b.example: part of its data practices could not be read." in page
    assert "c.example: its data practices could not be read." in page


def test_cli_flows_asks_for_the_extraction_and_refuses_terms(monkeypatch, tmp_path):
    seen = []

    def fake_analyze(site, doc_type, model, cache, flows=False):
        seen.append(flows)
        agg = {"overall_score": 80.0, "confidence": 1.0, "top_strengths": [], "top_risks": [], "red_flags": [], "clauses": [], "data_flows": _flows()}
        return AnalysisResult(site, f"https://{site}/privacy", "m", 1, 1, agg)

    monkeypatch.setattr(compare, "analyze", fake_analyze)
    out = CliRunner().invoke(compare.main, ["a.example", "b.example", "--flows", "--cache-dir", str(tmp_path)])
    assert out.exit_code == 0, out.output
    assert seen == [True, True] and json.loads(out.stdout)["data"] == []
    refused = CliRunner().invoke(compare.main, ["a.example", "b.example", "--flows", "--doc-type", "terms"])
    assert refused.exit_code == 2 and "--flows reads privacy policies" in refused.output
