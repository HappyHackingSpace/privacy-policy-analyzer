"""Benchmark against ToS;DR grades (lookup and analysis stubbed)."""

import json

import pytest
from click.testing import CliRunner

from privacy_policy_analyzer import AnalysisResult, bench
from privacy_policy_analyzer.models import AnalysisError


def test_grade_agreement_metrics():
    m = bench.grade_agreement([("A", "A"), ("B", "A"), ("E", "B"), ("N/A", "C"), ("C", None)])
    assert m["n"] == 3
    assert m["exact"] == pytest.approx(1 / 3, abs=1e-3)
    assert m["within_one"] == pytest.approx(2 / 3, abs=1e-3)
    assert m["mean_abs_error"] == pytest.approx((0 + 1 + 3) / 3, abs=0.01)
    assert m["confusion"] == {"A": {"A": 1, "B": 1}, "B": {"E": 1}}


def test_grade_agreement_empty():
    assert bench.grade_agreement([])["n"] == 0


def _result(doc_type, classes):
    cats = {f"c{i}": {"score": 5, "class": c} for i, c in enumerate(classes)}
    agg = {"overall_score": 50.0, "category_scores": cats, "grade": "?"}
    return AnalysisResult("https://x.example", f"https://x.example/{doc_type}", "m", 1, 1, agg, doc_type=doc_type)


def test_service_grade_merges_documents_and_skips_unaddressed():
    privacy = _result("privacy", ["good"] * 5 + ["not_addressed"])
    terms = _result("terms", ["blocker", "neutral"])
    # 5 goods, 1 blocker: balance 2 -> C. Each document alone would be A and E.
    assert bench.service_grade([privacy, terms]) == "C"


REF = {"service": "X", "grade": "D", "comprehensively_reviewed": True, "url": "https://tosdr.org/en/service/1"}


def _run(lookups, analyze_fn, sites=("x.example",)):
    calls = iter(lookups)
    return bench.run_benchmark(sites, pause=0, lookup=lambda url: next(calls), analyze_fn=analyze_fn)


def test_run_compares_service_grade_with_reference():
    seen = []

    def fake_analyze(url, **kw):
        seen.append((url, kw["doc_type"], kw["fetch_method"]))
        return _result(kw["doc_type"], ["blocker"] * 3 + ["good"] * 3)

    report = _run([REF], fake_analyze)
    (row,) = report["sites"]
    assert seen == [("https://x.example", "privacy", "http"), ("https://x.example", "terms", "http")]
    assert row["status"] == "ok" and row["ours"] == "E" and row["reference"] == "D"
    assert report["metrics"]["n"] == 1 and report["metrics"]["within_one"] == 1.0


@pytest.mark.parametrize(
    ("ref", "status"),
    [
        (None, "not_on_tosdr"),
        ({**REF, "comprehensively_reviewed": False}, "no_reviewed_grade"),
        ({**REF, "grade": None}, "no_reviewed_grade"),
    ],
)
def test_sites_without_a_reviewed_grade_cost_no_llm_calls(ref, status):
    def fail(*a, **kw):
        raise AssertionError("analysis must not run")

    assert _run([ref], fail)["sites"][0]["status"] == status


def test_rate_limited_lookup_is_retried_then_reported():
    err = {"error": "ToS;DR is unavailable (HTTP 429)"}
    ok = _run([err, REF], lambda url, **kw: _result(kw["doc_type"], ["good"]))
    assert ok["sites"][0]["status"] == "ok"
    down = _run([err] * 4, lambda url, **kw: _result(kw["doc_type"], ["good"]))
    assert down["sites"][0] == {"site": "https://x.example", "status": "reference_unavailable", "detail": err["error"]}


def test_failed_documents_are_recorded():
    def flaky(url, **kw):
        if kw["doc_type"] == "privacy":
            raise AnalysisError("no_valid_scores", "nothing")
        return _result("terms", ["good"])

    report = _run([REF], flaky)
    row = report["sites"][0]
    # Seen with reddit.com: terms failed to fetch, so only half the service was graded.
    assert row["status"] == "partial" and row["documents"]["privacy"] == {"error": "no_valid_scores"}
    assert report["metrics"]["n"] == 0

    def broken(url, **kw):
        raise AnalysisError("no_valid_scores", "nothing")

    assert _run([REF], broken)["sites"][0]["status"] == "analysis_failed"


def test_cli_reads_sites_file_and_prints_json(monkeypatch, tmp_path):
    got = {}

    def fake_run(sites, **kw):
        got["sites"], got["doc_types"] = sites, kw["doc_types"]
        return {"model": "m", "doc_types": list(kw["doc_types"]), "metrics": bench.grade_agreement([]), "sites": [], "attribution": "a"}

    monkeypatch.setattr(bench, "run_benchmark", fake_run)
    sites = tmp_path / "sites.txt"
    sites.write_text("# popular services\ngithub.com\n\nhttps://tiktok.com  # E on ToS;DR\n")
    out = CliRunner().invoke(bench.main, [str(sites), "--doc-type", "terms", "--json", "--no-cache"])
    assert out.exit_code == 0, out.output
    assert got == {"sites": ["github.com", "https://tiktok.com"], "doc_types": ("terms",)}
    assert json.loads(out.stdout)["metrics"]["n"] == 0
