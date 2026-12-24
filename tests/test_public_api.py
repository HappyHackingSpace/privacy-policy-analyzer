"""Smoke tests for the public library API (no network or LLM access needed)."""

import pytest

import clause
from clause import (
    AnalysisResult,
    AnalyzerError,
    FetchError,
)

FAKE_AGG = {
    "overall_score": 72.5,
    "confidence": 0.9,
    "category_scores": {"user_rights_and_redress": {"score": 8.0, "weight": 14, "rationale": "r"}},
    "top_strengths": [["user_rights_and_redress", 8.0]],
    "top_risks": [["cross_border_transfers", 3.0]],
    "red_flags": ["indefinite retention"],
    "recommendations": ["note"],
}


def _result() -> AnalysisResult:
    return AnalysisResult(
        url="https://example.com",
        resolved_url="https://example.com/privacy",
        model="gpt-4o",
        num_chunks=3,
        valid_chunks=3,
        aggregate=dict(FAKE_AGG),
        chunk_results=[{"index": 1}, {"index": 2}, {"index": 3}],
        timings={"discovery": 0.1, "fetch": 0.2, "analysis": 0.3, "total": 0.6},
    )


def test_public_exports_exist():
    for name in clause.__all__:
        assert getattr(clause, name, None) is not None, name
    assert callable(clause.analyze)
    assert callable(clause.resolve_privacy_url)
    assert callable(clause.fetch_policy_text)


def test_analysis_result_properties():
    r = _result()
    assert r.status == "ok"
    assert r.overall_score == 72.5
    assert r.confidence == 0.9
    assert r.red_flags == ["indefinite retention"]
    assert r.recommendations == ["note"]


def test_to_dict_summary_shape():
    out = _result().to_dict(report="summary")
    assert out["status"] == "ok"
    assert out["chunks"] == 3
    assert out["valid_chunks"] == 3
    assert out["overall_score"] == 72.5
    assert out["red_flags_count"] == 1
    assert "category_scores" not in out


def test_to_dict_detailed_shape():
    out = _result().to_dict(report="detailed")
    assert out["chunks"] == 3
    assert out["category_scores"] == FAKE_AGG["category_scores"]
    assert out["red_flags"] == ["indefinite retention"]


def test_to_dict_full_includes_chunk_results():
    out = _result().to_dict(report="full")
    # Historical shape: "chunks" carries the per-chunk results in full mode.
    assert out["chunks"] == [{"index": 1}, {"index": 2}, {"index": 3}]


def test_analyzer_error_payload():
    exc = FetchError("fetch_failed", "https://example.com", "https://example.com/privacy")
    assert isinstance(exc, AnalyzerError)
    assert exc.to_dict() == {
        "status": "error",
        "reason": "fetch_failed",
        "url": "https://example.com",
        "resolved_url": "https://example.com/privacy",
    }


def test_analyze_pipeline_with_stubbed_io(monkeypatch):
    """End-to-end analyze() without any network or LLM calls."""
    from clause import analysis

    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", url)
    )
    monkeypatch.setattr(
        analysis, "fetch_policy_text", lambda url, prefer="auto": "policy text " * 100
    )
    scores = {k: 7 for k in clause.SCORING_WEIGHTS}
    rationales = {k: "ok" for k in clause.SCORING_WEIGHTS}
    monkeypatch.setattr(
        analysis,
        "analyze_chunk_json",
        lambda chunk, model, doc_type, laws=None, language=None: {"scores": dict(scores), "rationales": dict(rationales), "red_flags": [], "notes": []},
    )

    events: list[str] = []
    result = analysis.analyze(
        "https://example.com",
        model="fake-model",
        on_progress=lambda event, payload: events.append(event),
    )
    assert result.resolved_url == "https://example.com/privacy"
    assert result.model == "fake-model"
    assert result.valid_chunks == result.num_chunks >= 1
    assert result.overall_score == 70.0
    assert events[0] == "resolve_start"
    assert "analyzed" in events
    assert set(result.timings) == {"discovery", "fetch", "analysis", "total"}


def test_analyze_fetch_failure_raises(monkeypatch):
    from clause import analysis

    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, url))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": None)

    try:
        analysis.analyze("https://example.com")
    except FetchError as exc:
        assert exc.reason == "fetch_failed"
        assert exc.to_dict()["status"] == "error"
    else:
        raise AssertionError("expected FetchError")


def test_analyze_terms_uses_terms_rubric(monkeypatch):
    from clause import analysis

    seen: dict[str, str] = {}

    def fake_resolve(url, doc_type):
        seen["resolve"] = doc_type
        return url + "/terms", url

    def fake_chunk(chunk, model, doc_type, laws=None, language=None):
        seen["chunk"] = doc_type
        return {
            "scores": {k: 6 for k in clause.TERMS_SCORING_WEIGHTS},
            "rationales": {k: "ok" for k in clause.TERMS_SCORING_WEIGHTS},
        }

    monkeypatch.setattr(analysis, "resolve_document_url", fake_resolve)
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": "terms text " * 100)
    monkeypatch.setattr(analysis, "analyze_chunk_json", fake_chunk)

    result = analysis.analyze("https://example.com", doc_type="terms", model="fake-model")
    assert seen == {"resolve": "terms", "chunk": "terms"}
    assert result.doc_type == "terms"
    assert result.overall_score == 60.0
    assert set(result.category_scores) == set(clause.TERMS_SCORING_WEIGHTS)
    assert result.to_dict()["doc_type"] == "terms"


def test_analyze_rejects_unknown_doc_type():
    import pytest

    with pytest.raises(ValueError):
        clause.analyze("https://example.com", doc_type="cookies")


def test_analyze_verifies_evidence_against_chunk_text(monkeypatch):
    from clause import analysis

    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, url))
    monkeypatch.setattr(
        analysis,
        "fetch_policy_text",
        lambda url, prefer="auto": "We delete inactive accounts after two years. " * 10,
    )
    monkeypatch.setattr(
        analysis,
        "analyze_chunk_json",
        lambda chunk, model, doc_type, laws=None, language=None: {
            "scores": {"retention_and_deletion": 8},
            "rationales": {},
            "evidence": {
                "retention_and_deletion": "We delete inactive accounts after two years.",
                "security_and_breach": "All data is encrypted with AES-256 at rest.",
            },
        },
    )

    result = analysis.analyze("https://example.com", model="fake-model")
    assert result.num_chunks == 1
    assert result.aggregate["evidence_check"] == {"verified": 1, "rejected": 1, "rubric_echoes": 0}
    assert result.category_scores["retention_and_deletion"]["evidence"] == [
        "We delete inactive accounts after two years."
    ]
    assert result.category_scores["security_and_breach"]["evidence"] == []


def test_summary_includes_grade():
    r = _result()
    r.aggregate["grade"] = "B"
    assert r.grade == "B"
    assert r.to_dict(report="summary")["grade"] == "B"


def test_analyze_accepts_a_bare_domain(monkeypatch):
    # The CLI, clause watch, clause compare and the docs pass "example.com"; without a scheme
    # discovery resolved to nothing and every such run failed with fetch_failed.
    from clause import analysis

    seen = []
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (seen.append(url) or url, None))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": None)
    try:
        analysis.analyze("example.com")
    except FetchError as exc:
        assert exc.url == "https://example.com"
    assert seen == ["https://example.com"]


def test_to_dict_rejects_unknown_report_level():
    with pytest.raises(ValueError, match="unknown report level"):
        _result().to_dict(report="bogus")


def test_analyze_rejects_non_positive_max_chunks(monkeypatch):
    from clause import analysis

    monkeypatch.setattr(analysis, "fetch_policy_text", lambda *a, **k: pytest.fail("validation must come first"))
    for bad in (0, -3):
        with pytest.raises(ValueError, match="max_chunks"):
            analysis.analyze("https://example.com", model="m", max_chunks=bad)


@pytest.mark.parametrize("reply", [[1, 2], "text", 3, None])
def test_complete_json_drops_replies_that_are_not_objects(monkeypatch, reply):
    from clause import analysis

    monkeypatch.setattr(analysis, "_complete_json_openai", lambda system, user, model: reply)
    assert analysis.complete_json("s", "u", "gpt-test") is None


def test_analysis_survives_a_non_object_reply(monkeypatch):
    from clause import analysis

    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", url))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": "We keep data. " * 50)
    monkeypatch.setattr(analysis, "_complete_json_openai", lambda system, user, model: ["not", "an", "object"])
    with pytest.raises(clause.AnalysisError):
        analysis.analyze("https://example.com", model="gpt-test")


def test_a_homepage_with_no_document_is_not_graded_as_one(monkeypatch):
    from clause import analysis

    fetched: list[str] = []
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, None))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": fetched.append(url))
    with pytest.raises(FetchError) as exc:
        analysis.analyze("https://example.com/")
    assert exc.value.reason == "not_found" and fetched == []
    # Any other page may be the document itself, so it is still fetched.
    for url in ("https://example.com/p/123", "https://example.com/?page=legal"):
        with pytest.raises(FetchError, match="fetch_failed"):
            analysis.analyze(url)
    assert fetched == ["https://example.com/p/123", "https://example.com/?page=legal"]
