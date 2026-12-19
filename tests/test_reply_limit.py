import logging
from types import SimpleNamespace

from privacy_policy_analyzer import analysis


def _fake_openai(monkeypatch, finish_reason, content):
    sent = {}

    class Client:
        def __init__(self, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def create(self, **kw):
            sent.update(kw)
            message = SimpleNamespace(content=content)
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason=finish_reason, message=message)])

    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(analysis, "OpenAI", Client)
    return sent


def test_reply_limit_fits_a_full_privacy_reply(monkeypatch):
    sent = _fake_openai(monkeypatch, "stop", '{"scores": {}}')
    assert analysis._analyze_chunk_openai("text", "m") == {"scores": {}}
    assert sent["max_tokens"] >= 4096


def test_truncated_reply_is_reported(monkeypatch, caplog):
    _fake_openai(monkeypatch, "length", '{"scores": {"a": 1}, "rationales": {"a": "cut of')
    with caplog.at_level(logging.WARNING, logger="privacy_policy_analyzer.analysis"):
        assert analysis._analyze_chunk_openai("text", "m") is None
    assert "reply limit" in caplog.text
