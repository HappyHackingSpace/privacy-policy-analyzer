"""SVG badges and the latest-grade record they read."""

from privacy_policy_analyzer import analysis
from privacy_policy_analyzer.badge import render_badge
from privacy_policy_analyzer.cache import AnalysisCache

import privacy_policy_analyzer as ppa


def test_badge_escapes_and_falls_back_to_not_graded():
    svg = render_badge('<x>"', "Z")
    assert "<x>" not in svg and "&lt;x&gt;&quot;" in svg
    assert "not graded" in svg
    assert "grade A" in render_badge("privacy policy", "A")


def test_analyze_records_the_latest_grade_per_site(monkeypatch, tmp_path):
    text = "We keep account data for 24 months after your last login. " * 20
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", None))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": text)
    monkeypatch.setattr(
        analysis, "analyze_chunk_json", lambda chunk, model, doc_type: {"scores": {k: 9 for k in ppa.SCORING_WEIGHTS}}
    )
    with AnalysisCache(tmp_path) as cache:
        result = analysis.analyze("https://www.example.com", model="m", cache=cache)
        latest = cache.get_latest("example.com", "privacy")
    assert latest["grade"] == result.grade
    assert latest["resolved_url"] == "https://www.example.com/privacy"


def test_only_homepage_analyses_set_the_badge(monkeypatch, tmp_path):
    # Analyzing a page someone controls on a shared host must not grade the whole host.
    text = "We keep account data for 24 months after your last login. " * 20
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, None))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": text)
    monkeypatch.setattr(analysis, "analyze_chunk_json", lambda chunk, model, doc_type: {"scores": {k: 1 for k in ppa.SCORING_WEIGHTS}})
    with AnalysisCache(tmp_path) as cache:
        cache.set_latest("github.com", "privacy", {"grade": "A"})
        for url in ("https://github.com/someone/repo/blob/main/privacy.md", "https://github.com/?page=privacy"):
            analysis.analyze(url, model="m", cache=cache)
        assert cache.get_latest("github.com", "privacy") == {"grade": "A"}
        analysis.analyze("github.com", model="m", cache=cache)
        assert cache.get_latest("github.com", "privacy")["grade"] != "A"
