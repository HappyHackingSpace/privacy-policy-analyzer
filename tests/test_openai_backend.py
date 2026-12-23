"""OpenAI backend configuration (client stubbed, no network)."""

from clause import analysis


class _Stop(Exception):
    pass


def _base_url_with(monkeypatch, value):
    seen = {}

    def fake_client(api_key, base_url):
        seen["base_url"] = base_url
        raise _Stop

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_BASE_URL", value)
    monkeypatch.setattr(analysis, "_openai_client", fake_client)
    try:
        analysis._complete_json_openai.__wrapped__("system", "user", "model")
    except _Stop:
        pass
    return seen["base_url"]


def test_empty_base_url_means_default_endpoint(monkeypatch):
    assert _base_url_with(monkeypatch, "") is None


def test_base_url_is_passed_through(monkeypatch):
    assert _base_url_with(monkeypatch, "http://localhost:11434/v1") == "http://localhost:11434/v1"
