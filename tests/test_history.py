import json

import pytest
import requests
from click.testing import CliRunner

from clause import AnalysisCache, history
from clause.cli import run as cli

URL = "https://acme.example/privacy"
FILLER = " ".join(f"We keep record number {i} for as long as the law requires." for i in range(12))


def page(*sentences: str) -> str:
    body = "".join(f"<p>{s}</p>" for s in (*sentences, FILLER))
    return f"<html><body><main>{body}</main></body></html>"


def response(body: str) -> requests.Response:
    r = requests.Response()
    r.status_code = 200
    r._content = body.encode()
    r.encoding = "utf-8"
    return r


V1 = page("We collect your email address.", "Last updated: January 1, 2024.")
V2 = page("We collect your email address.", "Last updated: March 1, 2024.")
V3 = page("We collect your email address.", "We use your posts to train AI models.", "Last updated: June 1, 2024.")


@pytest.fixture
def archive(monkeypatch):
    captures = {"20240101000000": V1, "20240301000000": V2, "20240601000000": V3}
    calls: list[str] = []

    def fake_get(url, timeout=5):
        calls.append(url)
        if url.startswith(history._CDX):
            rows = [["timestamp", "original"], *([ts, URL] for ts in captures)]
            return response(json.dumps(rows))
        for ts, html in captures.items():
            if url == history._RAW_CAPTURE.format(ts=ts, url=URL):
                return response(html)
        return None

    monkeypatch.setattr(history, "_http_get", fake_get)
    monkeypatch.setattr(history, "_extract_text_http", lambda url: None)
    return calls


def test_only_captures_whose_sentences_changed_are_versions(archive):
    report = history.document_history(URL, sleep=lambda s: None)
    assert report["captures"] == 3 and report["readable"] == 3
    # The March capture changed only its "Last updated" line.
    assert [v["date"] for v in report["versions"]] == ["2024-01-01", "2024-06-01"]
    assert "changes" not in report["versions"][0]
    assert "We use your posts to train AI models." in report["versions"][1]["changes"]["added"]
    assert report["versions"][1]["archive_url"] == f"https://web.archive.org/web/20240601000000/{URL}"


def test_capture_texts_are_cached_so_a_rerun_only_asks_for_the_list(archive, tmp_path):
    with AnalysisCache(tmp_path) as cache:
        history.document_history(URL, cache=cache, live=False, sleep=lambda s: None)
        archive.clear()
        again = history.document_history(URL, cache=cache, live=False, sleep=lambda s: None)
    assert len(again["versions"]) == 2
    assert all(u.startswith(history._CDX) for u in archive)


def test_requests_are_spaced_and_a_refused_request_is_retried(monkeypatch):
    waits: list[float] = []
    replies = iter([None, response("[]")])
    monkeypatch.setattr(history, "_http_get", lambda url, timeout=5: next(replies))
    archive = history._Archive(sleep=waits.append)
    assert history.list_captures(URL, archive=archive) == []
    assert waits[0] == history._RETRY_DELAYS[0]
    assert any(abs(w - history._MIN_INTERVAL) < 0.5 for w in waits[1:])


def test_an_unreachable_archive_is_reported_not_treated_as_no_history(monkeypatch):
    monkeypatch.setattr(history, "_http_get", lambda url, timeout=5: None)
    report = history.document_history(URL, sleep=lambda s: None)
    assert report["status"] == "unavailable" and report["versions"] == []


def test_spread_keeps_the_oldest_and_newest():
    caps = [(str(i), URL) for i in range(10)]
    picked = history._spread(caps, 4)
    assert len(picked) == 4 and picked[0] == caps[0] and picked[-1] == caps[-1]


def test_cli_prints_the_changed_sentences(archive, tmp_path, monkeypatch):
    monkeypatch.setattr(history, "_MIN_INTERVAL", 0)
    out = CliRunner().invoke(cli, ["history", URL, "--no-discover", "--no-live", "--cache-dir", str(tmp_path)])
    assert out.exit_code == 0, out.output
    assert "2024-06-01  +2 / -1 sentences" in out.output
    assert "+ We use your posts to train AI models." in out.output


def test_cli_rejects_a_malformed_since():
    out = CliRunner().invoke(cli, ["history", URL, "--since", "last year"])
    assert out.exit_code == 2 and "YYYY" in out.output
