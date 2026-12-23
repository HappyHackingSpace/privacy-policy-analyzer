"""Global Privacy Control declaration check."""

from types import SimpleNamespace

import pytest

import privacy_policy_analyzer as ppa
from privacy_policy_analyzer import analysis, gpc


def _serve(monkeypatch, body):
    seen = []

    def fake(url, timeout=5):
        seen.append(url)
        if body is None:
            return None
        return SimpleNamespace(json=lambda: __import__("json").loads(body))

    monkeypatch.setattr(gpc, "_http_get", fake)
    return seen


@pytest.mark.parametrize(
    ("body", "declared"),
    [('{"gpc": true, "lastUpdate": "2026-01-01"}', True), ('{"gpc": false}', False), ('{"gpc": "true"}', False), ("[1]", False), ("not json", False), (None, False)],
)
def test_only_an_explicit_true_counts(monkeypatch, body, declared):
    seen = _serve(monkeypatch, body)
    out = gpc.check_gpc("https://shop.example.com/legal/privacy", "")
    assert out["declared"] is declared
    assert seen == ["https://shop.example.com/.well-known/gpc.json"]


def test_policy_mentions_are_found():
    assert gpc.check_gpc("https://e.com", "We honor the Global Privacy Control signal.")["mentioned_in_policy"]
    assert gpc.check_gpc("https://e.com", "We treat opt-out preference signals as requests.")["mentioned_in_policy"]
    assert not gpc.check_gpc("https://e.com", "We use gpcs and GPCX tools.")["mentioned_in_policy"]


def test_privacy_reports_carry_the_check(monkeypatch):
    _serve(monkeypatch, '{"gpc": true}')
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, None))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": "We keep data for a year. " * 30)
    monkeypatch.setattr(analysis, "analyze_chunk_json", lambda chunk, model, doc_type: {"scores": {k: 7 for k in ppa.SCORING_WEIGHTS}})
    assert analysis.analyze("https://example.com", model="m").aggregate["gpc"]["declared"] is True
    terms = analysis.analyze("https://example.com", model="m", doc_type="terms")
    assert "gpc" not in terms.aggregate
