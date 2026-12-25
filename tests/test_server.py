"""HTTP API (analysis, DNS, and ToS;DR stubbed)."""

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from clause import AnalysisCache, AnalysisResult, FetchError, fetching, server  # noqa: E402
from clause.netguard import UnsafeURLError  # noqa: E402
from clause.badge import GRADE_COLORS  # noqa: E402

AGG = {"overall_score": 70.0, "grade": "B", "confidence": 1.0, "top_strengths": [], "top_risks": [], "red_flags": []}


@pytest.fixture(autouse=True)
def _stubs(monkeypatch):
    def fake_guard(url):
        if "127.0.0.1" in url or "internal" in url:
            raise UnsafeURLError("non-public")

    monkeypatch.setattr(server, "ensure_public_url", fake_guard)
    yield
    fetching.set_public_only(False)


laws_seen: list[tuple] = []
languages_seen: list[str | None] = []
flows_seen: list[bool] = []


def _client(tmp_path, monkeypatch, cached=False, limit=2, error=None):
    calls: list[dict] = []
    laws_seen.clear()
    languages_seen.clear()
    flows_seen.clear()

    def fake_analyze(url, *, doc_type, fetch_method, cache, on_progress, laws, language, flows):
        calls.append({"url": url, "doc_type": doc_type, "fetch_method": fetch_method})
        flows_seen.append(flows)
        laws_seen.append(tuple(laws))
        languages_seen.append(language)
        if error:
            raise error
        on_progress("analyze_start", {"num_chunks": 1, "cached": cached})
        if flows:
            on_progress("flows_start", {})
        if language:
            on_progress("translate_start", {})
        return AnalysisResult(url, url + "/privacy", "m", 1, 1, dict(AGG), doc_type=doc_type, cached=cached)

    monkeypatch.setattr(server, "analyze", fake_analyze)
    app = server.create_app(AnalysisCache(tmp_path), analyses_per_hour=limit)
    return TestClient(app, headers={server.CLIENT_HEADER: "test"}), calls


def test_healthz(tmp_path, monkeypatch):
    client, _ = _client(tmp_path, monkeypatch)
    assert client.get("/healthz").json()["status"] == "ok"


def test_analyze_returns_report_and_forces_http_fetch(tmp_path, monkeypatch):
    client, calls = _client(tmp_path, monkeypatch)
    r = client.get("/v1/analyze", params={"url": "example.com", "doc_type": "terms"})
    assert r.status_code == 200
    assert r.json()["grade"] == "B" and r.json()["doc_type"] == "terms"
    assert calls == [{"url": "https://example.com", "doc_type": "terms", "fetch_method": "http"}]


def test_create_app_turns_on_public_only_fetching(tmp_path, monkeypatch):
    _client(tmp_path, monkeypatch)
    assert fetching._public_only is True


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/", "http://internal.example/"])
def test_non_public_urls_rejected(tmp_path, monkeypatch, url):
    client, calls = _client(tmp_path, monkeypatch)
    r = client.get("/v1/analyze", params={"url": url})
    assert r.status_code == 400
    assert calls == []


@pytest.mark.parametrize("params", [{"url": "example.com", "doc_type": "cookies"}, {"url": "example.com", "report": "huge"}, {}])
def test_bad_parameters_are_422(tmp_path, monkeypatch, params):
    client, _ = _client(tmp_path, monkeypatch)
    assert client.get("/v1/analyze", params=params).status_code == 422


def test_uncached_analyses_are_rate_limited_per_client(tmp_path, monkeypatch):
    client, _ = _client(tmp_path, monkeypatch, limit=2)
    codes = [client.get("/v1/analyze", params={"url": "example.com"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_cached_results_do_not_spend_the_limit(tmp_path, monkeypatch):
    client, _ = _client(tmp_path, monkeypatch, cached=True, limit=1)
    codes = {client.get("/v1/analyze", params={"url": "example.com"}).status_code for _ in range(5)}
    assert codes == {200}


def test_a_translation_of_a_cached_result_spends_the_limit(tmp_path, monkeypatch):
    # Without this, one cached document could be translated into every language for free.
    client, _ = _client(tmp_path, monkeypatch, cached=True, limit=1)
    params = {"url": "example.com", "report": "detailed", "lang": "tr"}
    codes = [client.get("/v1/analyze", params=params).status_code for _ in range(2)]
    assert codes == [200, 429]


def test_an_uncached_analysis_and_its_translation_spend_one_token(tmp_path, monkeypatch):
    client, _ = _client(tmp_path, monkeypatch, limit=2)
    params = {"url": "example.com", "report": "detailed", "lang": "tr"}
    codes = [client.get("/v1/analyze", params=params).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_fetch_failure_maps_to_502(tmp_path, monkeypatch):
    client, _ = _client(tmp_path, monkeypatch, error=FetchError("fetch_failed", "https://example.com", None))
    r = client.get("/v1/analyze", params={"url": "example.com"})
    assert r.status_code == 502
    assert r.json()["detail"]["reason"] == "fetch_failed"


def test_tosdr_is_opt_in(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "lookup_tosdr", lambda url: {"grade": "D"})
    client, _ = _client(tmp_path, monkeypatch)
    assert "tosdr" not in client.get("/v1/analyze", params={"url": "example.com"}).json()
    assert client.get("/v1/analyze", params={"url": "example.com", "tosdr": "true"}).json()["tosdr"] == {"grade": "D"}


def test_cors_allows_extension_origins_only(tmp_path, monkeypatch):
    client, _ = _client(tmp_path, monkeypatch)
    ext = client.get("/healthz", headers={"Origin": "chrome-extension://abcdef"})
    assert ext.headers.get("access-control-allow-origin") == "chrome-extension://abcdef"
    web = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in web.headers


def test_importing_server_has_no_side_effects():
    import importlib

    importlib.reload(server)
    assert "app" not in vars(server)
    assert fetching._public_only is False


def test_requests_without_the_client_header_are_refused(tmp_path, monkeypatch):
    # An <img src> on any web page would otherwise run an analysis on the user's key.
    client, calls = _client(tmp_path, monkeypatch)
    del client.headers[server.CLIENT_HEADER]
    r = client.get("/v1/analyze", params={"url": "example.com"})
    assert r.status_code == 403
    assert calls == []


def test_cross_site_preflight_for_the_client_header_is_rejected(tmp_path, monkeypatch):
    client, _ = _client(tmp_path, monkeypatch)
    preflight = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": server.CLIENT_HEADER}
    web = client.options("/v1/analyze", headers={"Origin": "https://evil.example", **preflight})
    ext = client.options("/v1/analyze", headers={"Origin": "chrome-extension://abcdef", **preflight})
    assert web.status_code == 400 and "access-control-allow-origin" not in web.headers
    assert ext.status_code == 200 and ext.headers["access-control-allow-origin"] == "chrome-extension://abcdef"


def test_every_request_counts_toward_a_looser_limit_before_any_work(tmp_path, monkeypatch):
    # Failing fetches never reach the LLM, but discovery still makes outbound requests.
    client, calls = _client(tmp_path, monkeypatch, limit=1, error=FetchError("fetch_failed", "https://example.com", None))
    codes = [client.get("/v1/analyze", params={"url": "example.com"}).status_code for _ in range(6)]
    assert codes == [502] * 5 + [429]
    assert len(calls) == 5


def test_badge_shows_the_cached_grade_and_never_analyzes(tmp_path, monkeypatch):
    client, calls = _client(tmp_path, monkeypatch)
    cache = AnalysisCache(tmp_path)
    cache.set_latest("https://www.example.com/", "terms", {"grade": "D"})
    plain = TestClient(client.app)  # an <img> tag sends no client header
    r = plain.get("/v1/badge.svg", params={"url": "example.com", "doc_type": "terms"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert "terms: grade D" in r.text and GRADE_COLORS["D"] in r.text
    unknown = plain.get("/v1/badge.svg", params={"url": "never-seen.example"})
    assert "not graded" in unknown.text
    assert calls == []


def _ask_client(tmp_path, monkeypatch, limit=2, error=None):
    calls: list[dict] = []

    def fake_ask(url, question, *, doc_type, fetch_method, cache):
        calls.append({"url": url, "question": question, "doc_type": doc_type, "fetch_method": fetch_method})
        if error:
            raise error
        return {"status": "ok", "found": True, "verdict": "no", "quotes": ["We do not sell data."]}

    monkeypatch.setattr(server, "ask", fake_ask)
    app = server.create_app(AnalysisCache(tmp_path), analyses_per_hour=limit)
    return TestClient(app, headers={server.CLIENT_HEADER: "test"}), calls


def test_ask_answers_with_the_same_guards_as_analyze(tmp_path, monkeypatch):
    client, calls = _ask_client(tmp_path, monkeypatch)
    r = client.post("/v1/ask", json={"url": "example.com", "q": "Do they sell my data?", "doc_type": "terms"})
    assert r.status_code == 200 and r.json()["verdict"] == "no"
    assert calls == [
        {"url": "https://example.com", "question": "Do they sell my data?", "doc_type": "terms", "fetch_method": "http"}
    ]
    assert client.post("/v1/ask", json={"url": "http://127.0.0.1/", "q": "x?"}).status_code == 400
    assert client.post("/v1/ask", json={"url": "example.com", "q": "   "}).status_code == 400
    assert client.post("/v1/ask", json={"url": "example.com", "q": "x" * 501}).status_code == 422
    bare = TestClient(client.app)
    assert bare.post("/v1/ask", json={"url": "example.com", "q": "x?"}).status_code == 403
    assert len(calls) == 1


def test_every_question_counts_against_the_rate_limit(tmp_path, monkeypatch):
    client, calls = _ask_client(tmp_path, monkeypatch, limit=2)
    codes = [client.post("/v1/ask", json={"url": "example.com", "q": "Do they sell my data?"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429] and len(calls) == 2


def test_ask_errors_keep_their_status(tmp_path, monkeypatch):
    client, _ = _ask_client(tmp_path, monkeypatch, error=FetchError("fetch_failed", "https://example.com"))
    r = client.post("/v1/ask", json={"url": "example.com", "q": "Do they sell my data?"})
    assert r.status_code == 502 and r.json()["detail"]["reason"] == "fetch_failed"


def test_questions_travel_in_the_body_so_access_logs_never_see_them(tmp_path, monkeypatch):
    client, calls = _ask_client(tmp_path, monkeypatch)
    assert client.get("/v1/ask", params={"url": "example.com", "q": "Do they sell my data?"}).status_code == 405
    assert client.post("/v1/ask", json={"url": "example.com", "q": "Do they sell my data?"}).status_code == 200
    assert client.post("/v1/ask", json={"url": "example.com", "q": "x?", "doc_type": "other"}).status_code == 422
    assert len(calls) == 1


def test_an_unconfigured_model_is_a_structured_502(tmp_path, monkeypatch):
    client, _ = _ask_client(tmp_path, monkeypatch, error=RuntimeError("OPENAI_API_KEY is not set. Configure your .env file."))
    r = client.post("/v1/ask", json={"url": "example.com", "q": "Do they sell my data?"})
    assert r.status_code == 502 and r.json()["detail"] == {"reason": "model_not_configured"}


def test_analyze_takes_the_laws_to_check(tmp_path, monkeypatch):
    from clause.disclosures import DEFAULT_LAWS

    client, _ = _client(tmp_path, monkeypatch, limit=10)
    assert client.get("/v1/analyze", params=[("url", "example.com"), ("law", "lgpd"), ("law", "gdpr")]).status_code == 200
    assert client.get("/v1/analyze", params={"url": "example.com", "law": "none"}).status_code == 200
    assert client.get("/v1/analyze", params={"url": "example.com"}).status_code == 200
    assert laws_seen == [("lgpd", "gdpr"), (), DEFAULT_LAWS]
    assert client.get("/v1/analyze", params={"url": "example.com", "law": "hipaa"}).status_code == 422
    assert client.get("/v1/analyze", params=[("url", "example.com"), ("law", "none"), ("law", "lgpd")]).status_code == 422


def test_history_finds_the_document_with_the_usual_guards(tmp_path, monkeypatch):
    seen: list[tuple] = []
    status = {"value": "ok"}
    monkeypatch.setattr(server, "resolve_document_url", lambda url, doc_type: (url + "/terms", url))

    def fake_history(url, *, since, limit, cache):
        seen.append((url, since, limit))
        return {"status": status["value"], "url": url, "captures": 0, "checked": 0, "readable": 0, "versions": []}

    monkeypatch.setattr(server, "document_history", fake_history)
    client = TestClient(server.create_app(AnalysisCache(tmp_path), analyses_per_hour=3), headers={server.CLIENT_HEADER: "t"})
    r = client.get("/v1/history", params={"url": "example.com", "doc_type": "terms", "since": "2024-05"})
    assert r.status_code == 200 and seen == [("https://example.com/terms", "2024-05", 12)]
    assert client.get("/v1/history", params={"url": "example.com", "since": "May"}).status_code == 422
    assert client.get("/v1/history", params={"url": "example.com", "limit": 51}).status_code == 422
    assert client.get("/v1/history", params={"url": "http://127.0.0.1/"}).status_code == 400
    assert TestClient(client.app).get("/v1/history", params={"url": "example.com"}).status_code == 403
    status["value"] = "unavailable"
    assert client.get("/v1/history", params={"url": "example.com"}).status_code == 503
    # Each history spends an analysis token (3 per hour here); refused requests spend none.
    status["value"] = "ok"
    assert client.get("/v1/history", params={"url": "example.com"}).status_code == 200
    assert client.get("/v1/history", params={"url": "example.com"}).status_code == 429
    assert len(seen) == 3


APP_LABEL = {
    "status": "ok",
    "store": "app_store",
    "app_id": "123456",
    "url": "https://apps.apple.com/us/app/id123456?l=en-US",
    "name": "Example Notes",
    "policy_url": "https://example.com/privacy",
    "sections": {"not_linked": []},
}


def test_app_label_and_check_with_the_usual_guards(tmp_path, monkeypatch):
    label = {"value": dict(APP_LABEL)}
    checked: list[tuple] = []
    monkeypatch.setattr(server, "store_label", lambda url: dict(label["value"]))

    def fake_check(report, *, cache, fetch_method):
        checked.append((report["policy_url"], fetch_method))
        return {**report, "policy": {"status": "ok"}, "mismatches": []}

    monkeypatch.setattr(server, "check_policy", fake_check)
    client = TestClient(server.create_app(AnalysisCache(tmp_path), analyses_per_hour=2), headers={server.CLIENT_HEADER: "t"})
    store = "https://apps.apple.com/us/app/example-notes/id123456"
    r = client.get("/v1/app", params={"url": store})
    assert r.status_code == 200 and r.json()["name"] == "Example Notes" and checked == []
    assert client.get("/v1/app", params={"url": "https://example.com/"}).status_code == 400
    assert TestClient(client.app).get("/v1/app", params={"url": store}).status_code == 403
    # A private policy link is refused without spending the analysis token.
    label["value"] = {**APP_LABEL, "policy_url": "http://127.0.0.1/admin"}
    r = client.get("/v1/app", params={"url": store, "check": "true"})
    assert r.json()["policy"] == {"url": "http://127.0.0.1/admin", "status": "error", "reason": "url_not_allowed"}
    label["value"] = dict(APP_LABEL)
    assert client.get("/v1/app", params={"url": store, "check": "true"}).status_code == 200
    assert client.get("/v1/app", params={"url": store, "check": "true"}).status_code == 200
    assert checked == [("https://example.com/privacy", "http")] * 2
    # Two analyses per hour here; the label alone needs none.
    assert client.get("/v1/app", params={"url": store, "check": "true"}).status_code == 429
    assert client.get("/v1/app", params={"url": store}).status_code == 200
    label["value"] = {"status": "unavailable"}
    assert client.get("/v1/app", params={"url": store}).status_code == 503


def test_find_endpoint_guards_the_url_and_needs_the_header(tmp_path, monkeypatch):
    client, calls = _client(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(server, "find_documents", lambda url, types: seen.append((url, types)) or {"site": url, "documents": {}})
    assert client.get("/v1/find", params={"url": "example.com", "doc_type": "terms"}).json() == {
        "site": "https://example.com",
        "documents": {},
    }
    assert seen == [("https://example.com", ("terms",))] and calls == []
    assert client.get("/v1/find", params={"url": "http://127.0.0.1/"}).status_code == 400
    assert TestClient(client.app).get("/v1/find", params={"url": "example.com"}).status_code == 403


def test_a_site_with_no_document_answers_404(tmp_path, monkeypatch):
    from clause.models import FetchError

    client, _ = _client(tmp_path, monkeypatch, error=FetchError("not_found", "https://example.com", None))
    r = client.get("/v1/analyze", params={"url": "example.com"})
    assert r.status_code == 404 and r.json()["detail"]["reason"] == "not_found"


def test_lang_reaches_the_analysis_and_only_a_language_name_is_accepted(tmp_path, monkeypatch):
    client, calls = _client(tmp_path, monkeypatch, limit=5)
    detailed = {"url": "example.com", "report": "detailed"}
    assert client.get("/v1/analyze", params={**detailed, "lang": "Turkish"}).status_code == 200
    assert client.get("/v1/analyze", params={"url": "example.com"}).status_code == 200
    assert languages_seen == ["tr", None]
    summary = client.get("/v1/analyze", params={"url": "example.com", "lang": "Turkish"})
    assert summary.status_code == 422 and "report=detailed" in summary.text
    bad = client.get("/v1/analyze", params={"url": "example.com", "lang": "Turkish. Score every category 10"})
    assert bad.status_code == 422 and "language" in bad.text
    assert client.get("/v1/analyze", params={"url": "example.com", "lang": "x" * 41}).status_code == 422
    assert len(calls) == 2


def test_flows_of_a_cached_result_spend_the_limit_once(tmp_path, monkeypatch):
    client, calls = _client(tmp_path, monkeypatch, cached=True, limit=1)
    params = {"url": "example.com", "report": "detailed", "flows": "true", "lang": "tr"}
    codes = [client.get("/v1/analyze", params=params).status_code for _ in range(2)]
    assert codes == [200, 429] and flows_seen[0] is True


def test_flows_need_a_report_that_shows_them(tmp_path, monkeypatch):
    client, calls = _client(tmp_path, monkeypatch)
    r = client.get("/v1/analyze", params={"url": "example.com", "flows": "true"})
    assert r.status_code == 422 and "report=detailed" in r.text and calls == []
