import logging
from types import SimpleNamespace

import pytest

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
    monkeypatch.setattr("openai.OpenAI", Client)
    analysis._openai_client.cache_clear()
    return sent



@pytest.fixture(autouse=True)
def _fresh_openai_client():
    yield
    # A fake client cached by one test must not answer a later one.
    analysis._openai_client.cache_clear()


def test_reply_limit_fits_a_full_privacy_reply(monkeypatch):
    sent = _fake_openai(monkeypatch, "stop", '{"scores": {}}')
    assert analysis._complete_json_openai("system", "text", "m") == {"scores": {}}
    assert sent["max_tokens"] >= 4096


def test_truncated_reply_is_reported_once_and_not_retried(monkeypatch, caplog):
    _fake_openai(monkeypatch, "length", '{"scores": {"a": 1}, "rationales": {"a": "cut of')
    with caplog.at_level(logging.WARNING, logger="privacy_policy_analyzer.analysis"):
        with pytest.raises(analysis.ReplyTruncatedError):
            analysis._complete_json_openai("system", "text", "m")
    assert caplog.text.count("reply limit") == 1  # each attempt logs; a retry would hit the same limit


def test_reply_limit_can_be_raised_for_reasoning_models(monkeypatch):
    monkeypatch.setenv("PPA_MAX_REPLY_TOKENS", "16000")
    sent = _fake_openai(monkeypatch, "stop", '{"scores": {}}')
    analysis._complete_json_openai("system", "text", "m")
    assert sent["max_tokens"] == 16000


@pytest.mark.parametrize("raw", ["16k", "16,000", "0", "-5"])
def test_malformed_reply_limit_falls_back_to_the_default(monkeypatch, caplog, raw):
    monkeypatch.setenv("PPA_MAX_REPLY_TOKENS", raw)
    sent = _fake_openai(monkeypatch, "stop", '{"scores": {}}')
    with caplog.at_level(logging.WARNING, logger="privacy_policy_analyzer.analysis"):
        assert analysis._complete_json_openai("system", "text", "m") == {"scores": {}}
    assert sent["max_tokens"] == 4096
    assert "PPA_MAX_REPLY_TOKENS" in caplog.text


def test_all_replies_cut_off_gives_a_reason_that_names_the_fix(monkeypatch):
    def cut_off(chunk, model, doc_type):
        raise analysis.ReplyTruncatedError(model)

    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, None))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": "We keep data for a year. " * 40)
    monkeypatch.setattr(analysis, "analyze_chunk_json", cut_off)
    with pytest.raises(analysis.AnalysisError) as exc:
        analysis.analyze("https://example.com", model="m")
    assert exc.value.reason == "reply_limit"


def _fake_gemini(monkeypatch, finish_reason, text):
    from google.genai import types

    sent = {}

    class Models:
        def generate_content(self, **kw):
            sent.update(kw)
            candidate = SimpleNamespace(finish_reason=getattr(types.FinishReason, finish_reason))
            return SimpleNamespace(text=text, candidates=[candidate])

    class Client:
        def __init__(self, **kw):
            self.models = Models()

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr("google.genai.Client", Client)
    return sent


def test_gemini_cut_off_reply_is_reported_like_openai(monkeypatch, caplog):
    _fake_gemini(monkeypatch, "MAX_TOKENS", '{"scores": {"a": 1')
    with caplog.at_level(logging.WARNING, logger="privacy_policy_analyzer.analysis"):
        with pytest.raises(analysis.ReplyTruncatedError):
            analysis.analyze_chunk_json("text", "gemini-2.5-flash")
    assert caplog.text.count("reply limit") == 1


def test_gemini_keeps_its_larger_default_and_honors_the_setting(monkeypatch):
    sent = _fake_gemini(monkeypatch, "STOP", '{"scores": {}}')
    assert analysis.analyze_chunk_json("text", "gemini-2.5-flash") == {"scores": {}}
    assert sent["config"].max_output_tokens == 8192
    monkeypatch.setenv("PPA_MAX_REPLY_TOKENS", "20000")
    analysis.analyze_chunk_json("text", "gemini-2.5-flash")
    assert sent["config"].max_output_tokens == 20000
