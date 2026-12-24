"""Reading time: words in the document at an average adult reading speed."""

import clause
from clause import analysis
from clause.htmlreport import render_html
from clause.reading import WORDS_PER_MINUTE, reading_time


def test_reading_time_counts_words_and_rounds_to_minutes():
    assert reading_time("") == {"words": 0, "minutes": 0}
    assert reading_time("one") == {"words": 1, "minutes": 1}
    assert reading_time("a\u00a0b\u3000c\n\nd") == {"words": 4, "minutes": 1}
    assert reading_time("w " * (WORDS_PER_MINUTE * 3 // 2))["minutes"] == 2
    assert reading_time("w " * (WORDS_PER_MINUTE * 10))["minutes"] == 10


def test_reports_say_how_long_the_document_takes_to_read(monkeypatch):
    text = "We collect your email address. " * 100
    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", None)
    )
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": text)
    monkeypatch.setattr(analysis, "check_third_parties", lambda url, content: None)
    monkeypatch.setattr(analysis, "check_gpc", lambda url, content: {"declared": False})
    reply = {"scores": {k: 7 for k in clause.SCORING_WEIGHTS}, "rationales": {}}
    monkeypatch.setattr(
        analysis, "analyze_chunk_json", lambda chunk, model, doc_type, laws=None, language=None: dict(reply)
    )
    result = analysis.analyze("https://example.com", model="m")
    assert result.to_dict(report="summary")["reading"] == {"words": 500, "minutes": 2}
    detailed = result.to_dict(report="detailed")
    assert detailed["reading"]["words"] == 500
    assert "2-minute read (500 words)" in render_html(
        "https://example.com", {"privacy": detailed}
    )
