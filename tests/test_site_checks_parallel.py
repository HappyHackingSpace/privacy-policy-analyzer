"""The third-party and GPC checks fetch from the site; they run while the model scores."""

import time

import clause
from clause import analysis

SLOW = 0.3


def test_site_checks_overlap_with_scoring(monkeypatch):
    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", None)
    )
    monkeypatch.setattr(
        analysis,
        "fetch_policy_text",
        lambda url, prefer="auto": "We collect your email. " * 20,
    )

    def slow(value):
        def call(*a, **k):
            time.sleep(SLOW)
            return value

        return call

    scores = {"scores": {k: 7 for k in clause.SCORING_WEIGHTS}, "rationales": {}}
    monkeypatch.setattr(analysis, "analyze_chunk_json", slow(scores))
    monkeypatch.setattr(analysis, "check_third_parties", slow({"not_named": []}))
    monkeypatch.setattr(analysis, "check_gpc", slow({"declared": False}))
    started = time.monotonic()
    result = analysis.analyze("https://example.com", model="m")
    assert time.monotonic() - started < 2 * SLOW
    assert result.aggregate["third_parties"] == {"not_named": []}
    assert result.aggregate["gpc"] == {"declared": False}


def test_terms_skip_the_site_checks(monkeypatch):
    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url + "/terms", None)
    )
    monkeypatch.setattr(
        analysis,
        "fetch_policy_text",
        lambda url, prefer="auto": "You agree to these terms. " * 20,
    )
    scores = {"scores": {k: 7 for k in clause.TERMS_SCORING_WEIGHTS}, "rationales": {}}
    monkeypatch.setattr(
        analysis, "analyze_chunk_json", lambda chunk, model, doc_type, laws=None, language=None: dict(scores)
    )

    def never(*a, **k):
        raise AssertionError("site checks are for privacy policies")

    monkeypatch.setattr(analysis, "check_third_parties", never)
    monkeypatch.setattr(analysis, "check_gpc", never)
    assert (
        "gpc"
        not in analysis.analyze(
            "https://example.com", doc_type="terms", model="m"
        ).aggregate
    )


def test_a_failed_analysis_does_not_wait_for_the_site_checks(tmp_path):
    import subprocess
    import sys

    code = (
        "import time; from clause import analysis;"
        "analysis.resolve_document_url = lambda url, doc_type: (url + '/privacy', None);"
        "analysis.fetch_policy_text = lambda url, prefer='auto': 'We collect your email. ' * 20;"
        "analysis.check_third_parties = lambda *a: time.sleep(3);"
        "analysis.check_gpc = lambda *a: time.sleep(3);"
        "analysis.analyze_chunk_json = lambda *a: (_ for _ in ()).throw(RuntimeError('OPENAI_API_KEY is not set'));"
        "\ntry:\n    analysis.analyze('https://example.com', model='m')\nexcept RuntimeError:\n    pass"
    )
    started = time.monotonic()
    subprocess.run([sys.executable, "-c", code], check=True, cwd=tmp_path)
    assert time.monotonic() - started < 2
