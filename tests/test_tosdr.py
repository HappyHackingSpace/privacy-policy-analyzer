"""ToS;DR second-opinion lookup (HTTP stubbed)."""

import json

import pytest
import requests

from privacy_policy_analyzer import tosdr


class _Resp:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _api(monkeypatch, by_query, status_code=200):
    seen: list[str] = []

    def fake_get(url, timeout=5, headers=None):
        query = url.split("query=", 1)[1]
        seen.append(query)
        payload = by_query.get(query)
        if isinstance(payload, requests.RequestException):
            raise payload
        return _Resp(payload, status_code)

    monkeypatch.setattr(tosdr._session, "get", fake_get)
    return seen


GITHUB = {"id": 297, "name": "GitHub", "rating": "D", "is_comprehensively_reviewed": False, "urls": ["github.com", "github.io"]}
ICANN = {"id": 1433, "name": "ICANN", "rating": "D", "urls": ["icann.org", "example.com"]}


def test_matches_service_owning_the_domain(monkeypatch):
    _api(monkeypatch, {"github.com": {"services": [ICANN, GITHUB]}})
    assert tosdr.lookup_tosdr("https://www.github.com/about") == {
        "service": "GitHub",
        "service_id": 297,
        "grade": "D",
        "comprehensively_reviewed": False,
        "url": "https://tosdr.org/en/service/297",
        "attribution": "ToS;DR (https://tosdr.org), CC BY-SA 3.0",
    }


def test_falls_back_to_parent_domain(monkeypatch):
    seen = _api(monkeypatch, {"docs.github.com": {"services": []}, "github.com": {"services": [GITHUB]}})
    assert tosdr.lookup_tosdr("https://docs.github.com/site-policy")["service"] == "GitHub"
    assert seen == ["docs.github.com", "github.com"]


def test_loose_search_hits_for_other_domains_are_ignored(monkeypatch):
    _api(monkeypatch, {"notgithub.com": {"services": [GITHUB]}})
    assert tosdr.lookup_tosdr("https://notgithub.com") is None


@pytest.mark.parametrize("rating", ["N/A", None, "F"])
def test_ungraded_service_has_null_grade(monkeypatch, rating):
    _api(monkeypatch, {"github.com": {"services": [{**GITHUB, "rating": rating}]}})
    assert tosdr.lookup_tosdr("https://github.com")["grade"] is None


@pytest.mark.parametrize(
    ("payload", "status_code", "reason"),
    [
        ({"services": [GITHUB]}, 429, "HTTP 429"),  # api.tosdr.org rate-limits bursts
        (requests.ConnectionError("down"), 200, "network error"),
        (ValueError("bad json"), 200, "invalid response"),
        ([], 200, "invalid response"),
        ({"services": "oops"}, 200, "invalid response"),
    ],
)
def test_api_failures_are_reported_not_mistaken_for_unknown(monkeypatch, payload, status_code, reason):
    _api(monkeypatch, {"github.com": payload}, status_code)
    out = tosdr.lookup_tosdr("https://github.com")
    assert out == {"error": f"ToS;DR is unavailable ({reason})", "attribution": "ToS;DR (https://tosdr.org), CC BY-SA 3.0"}


def test_cli_adds_tosdr_only_when_asked(monkeypatch):
    from click.testing import CliRunner

    import privacy_policy_analyzer.cli as cli_mod
    from privacy_policy_analyzer import AnalysisResult

    agg = {"overall_score": 70.0, "confidence": 1.0, "top_strengths": [], "top_risks": [], "red_flags": []}
    fake = AnalysisResult("https://example.com", "https://example.com/privacy", "m", 1, 1, agg)
    monkeypatch.setattr(cli_mod, "analyze", lambda url, **kwargs: fake)
    monkeypatch.setattr(cli_mod, "lookup_tosdr", lambda url: {"service": "Example", "grade": "B"})
    plain = json.loads(CliRunner().invoke(cli_mod.main, ["https://example.com", "--json"]).stdout)
    assert "tosdr" not in plain
    with_tosdr = json.loads(CliRunner().invoke(cli_mod.main, ["https://example.com", "--json", "--tosdr"]).stdout)
    assert with_tosdr["tosdr"] == {"service": "Example", "grade": "B"}
