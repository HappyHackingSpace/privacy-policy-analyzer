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


def _serve(monkeypatch, get):
    """Stub the archive fetch; a None reply stands for a dropped connection."""
    monkeypatch.setattr(history, "_http_fetch", lambda url, timeout=5: (r := get(url), 200 if r is not None else None))


@pytest.fixture(autouse=True)
def fresh_pacing(monkeypatch):
    # The pacing is process-wide; each test starts with no request in flight.
    monkeypatch.setattr(history, "_next_slot", float("-inf"))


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

    _serve(monkeypatch, fake_get)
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
    _serve(monkeypatch, lambda url: next(replies))
    archive = history._Archive(sleep=waits.append)
    assert history.list_captures(URL, archive=archive) == []
    assert waits[0] == history._RETRY_DELAYS[0]
    assert any(abs(w - history._MIN_INTERVAL) < 0.5 for w in waits[1:])


def test_an_unreachable_archive_is_reported_not_treated_as_no_history(monkeypatch):
    _serve(monkeypatch, lambda url: None)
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


def test_clauses_option_reports_clauses_that_appeared_with_their_quote(archive, monkeypatch):
    from clause.analysis import ScoredText
    from clause.models import AnalysisError

    def fake_score(text, *, doc_type, model, cache, laws):
        assert laws == () and model == "m"
        if "train AI" not in text:
            return ScoredText({"grade": "B", "clauses": []}, [], "h1", False, 1, 0.0)
        clause_ = {
            "key": "trains_ai_on_user_content",
            "label": "Trains AI on your content",
            "polarity": "bad",
            "evidence": "We use your posts to train AI models.",
        }
        return ScoredText({"grade": "D", "clauses": [clause_]}, [], "h2", False, 1, 0.0)

    monkeypatch.setattr(history, "score_text", fake_score)
    report = history.document_history(URL, live=False, sleep=lambda s: None, model="m")
    first, later = report["versions"]
    assert first["grade"] == "B" and first["clauses"] == [] and "clauses_added" not in first
    assert later["grade"] == "D"
    assert later["clauses_added"][0]["evidence"] == "We use your posts to train AI models."
    assert later["clauses_removed"] == []

    def failing(*args, **kwargs):
        raise AnalysisError("no_valid_scores", URL, URL)

    monkeypatch.setattr(history, "score_text", failing)
    report = history.document_history(URL, live=False, sleep=lambda s: None, model="m")
    assert all(v["grade_error"] == "no_valid_scores" for v in report["versions"])


def test_without_a_model_no_version_is_graded(archive, monkeypatch):
    monkeypatch.setattr(history, "score_text", lambda *a, **k: pytest.fail("graded without --clauses"))
    report = history.document_history(URL, live=False, sleep=lambda s: None)
    assert all("grade" not in v for v in report["versions"])


def test_a_clause_the_model_missed_before_is_not_reported_as_new(archive, monkeypatch):
    from clause.analysis import ScoredText

    runs = iter([[], ["collects_precise_location"]])
    quote = "We collect your email address."

    def flaky(text, **kwargs):
        keys = next(runs)
        found = [{"key": k, "label": "x", "polarity": "bad", "evidence": quote} for k in keys]
        return ScoredText({"grade": "B", "clauses": found}, [], "h", False, 1, 0.0)

    monkeypatch.setattr(history, "score_text", flaky)
    report = history.document_history(URL, live=False, sleep=lambda s: None, model="m")
    # The quote was in the first version too, so only the model changed its mind.
    assert report["versions"][1]["clauses"] == ["collects_precise_location"]
    assert report["versions"][1]["clauses_added"] == []


def test_concurrent_histories_share_the_spacing(monkeypatch):
    waits: list[float] = []
    first, second = history._Archive(sleep=waits.append), history._Archive(sleep=waits.append)
    _serve(monkeypatch, lambda url: response("[]"))
    first.get("a")
    second.get("b")
    # The second client waits for the first's slot even though it never made a request.
    assert len(waits) == 1 and abs(waits[0] - history._MIN_INTERVAL) < 0.5


@pytest.mark.parametrize("status", [403, 404])
def test_a_refusal_that_will_not_change_is_not_retried(monkeypatch, status):
    waits: list[float] = []
    calls: list[str] = []
    monkeypatch.setattr(history, "_http_fetch", lambda url, timeout=5: (calls.append(url), (None, status))[1])
    assert history._Archive(sleep=waits.append).get("https://web.archive.org/x") is None
    assert len(calls) == 1 and not any(w in history._RETRY_DELAYS for w in waits)


@pytest.mark.parametrize("status", [429, 503, None])
def test_a_busy_or_unreachable_archive_is_retried(monkeypatch, status):
    calls: list[str] = []
    monkeypatch.setattr(history, "_http_fetch", lambda url, timeout=5: (calls.append(url), (None, status))[1])
    assert history._Archive(sleep=lambda s: None).get("https://web.archive.org/x") is None
    assert len(calls) == 1 + len(history._RETRY_DELAYS)


def test_texts_cached_by_another_extractor_are_not_reused(archive, tmp_path, monkeypatch):
    with AnalysisCache(tmp_path) as cache:
        history.document_history(URL, cache=cache, live=False, sleep=lambda s: None)
        monkeypatch.setattr(history, "extractor_id", lambda: "trafilatura-9.9")
        archive.clear()
        history.document_history(URL, cache=cache, live=False, sleep=lambda s: None)
    assert any(not u.startswith(history._CDX) for u in archive)
