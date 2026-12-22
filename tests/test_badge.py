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


def _luminance(hex_color):
    def channel(c):
        c = int(c, 16) / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(hex_color[i : i + 2]) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_badge_text_passes_wcag_aa_on_every_fill():
    import re

    for grade in ("A", "B", "C", "D", "E", None):
        svg = render_badge("privacy policy", grade)
        fills = re.findall(r'<rect [^>]*fill="(#[0-9a-f]{6})"', svg)
        texts = re.findall(r'<text [^>]*fill="(#[0-9a-f]{6})"', svg)
        assert len(fills) == len(texts) == 2, svg
        for fill, text in zip(fills, texts):
            assert _contrast(fill, text) >= 4.5, (grade, fill, text)
