"""Content-hash cache for discovered URLs and per-chunk LLM results (#40, #41)."""

import clause
from clause import AnalysisCache, analysis, content_hash

POLICY = "We keep your data for 30 days and then delete it. " * 50


def _stub(monkeypatch, calls, text=POLICY):
    def fake_resolve(url, doc_type):
        calls["resolve"] += 1
        return url + "/privacy", url

    def fake_chunk(chunk, model, doc_type, laws=None, language=None):
        calls["llm"] += 1
        return {"scores": {k: 7 for k in clause.SCORING_WEIGHTS}, "rationales": {}}

    monkeypatch.setattr(analysis, "resolve_document_url", fake_resolve)
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": text)
    monkeypatch.setattr(analysis, "analyze_chunk_json", fake_chunk)


def test_content_hash_ignores_whitespace_only_changes():
    assert content_hash("a  b\n\nc") == content_hash(" a b c ")
    assert content_hash("a b c") != content_hash("a b d")


def test_second_run_reuses_url_and_llm_results(monkeypatch, tmp_path):
    calls = {"resolve": 0, "llm": 0}
    _stub(monkeypatch, calls)
    with AnalysisCache(tmp_path) as cache:
        first = analysis.analyze("https://example.com", model="m", cache=cache)
        llm_calls = calls["llm"]
        second = analysis.analyze("https://example.com", model="m", cache=cache)

    assert calls["resolve"] == 1
    assert calls["llm"] == llm_calls >= 1
    assert not first.cached and second.cached
    assert second.overall_score == first.overall_score == 70.0
    assert second.content_sha256 == first.content_sha256 == content_hash(POLICY)
    assert second.to_dict()["cached"] is True


def test_changed_text_or_model_misses_cache(monkeypatch, tmp_path):
    calls = {"resolve": 0, "llm": 0}
    _stub(monkeypatch, calls)
    with AnalysisCache(tmp_path) as cache:
        analysis.analyze("https://example.com", model="m", cache=cache)
        analysis.analyze("https://example.com", model="other", cache=cache)
        assert analysis.analyze("https://example.com", model="other", cache=cache).cached
        _stub(monkeypatch, calls, text=POLICY + "New: we now sell data.")
        assert not analysis.analyze("https://example.com", model="m", cache=cache).cached


def test_partial_results_are_not_cached(monkeypatch, tmp_path):
    calls = {"resolve": 0, "llm": 0}
    _stub(monkeypatch, calls, text="Sentence about data retention. " * 2000)
    seen: list[int] = []

    def flaky_first_call(chunk, model, doc_type, laws=None, language=None):
        seen.append(1)
        if len(seen) == 1:
            return None
        return {"scores": {k: 7 for k in clause.SCORING_WEIGHTS}, "rationales": {}}

    monkeypatch.setattr(analysis, "analyze_chunk_json", flaky_first_call)
    with AnalysisCache(tmp_path) as cache:
        first = analysis.analyze("https://example.com", model="m", chunk_size=1000, max_workers=1, cache=cache)
        assert first.valid_chunks == first.num_chunks - 1
        second = analysis.analyze("https://example.com", model="m", chunk_size=1000, max_workers=1, cache=cache)
        assert not second.cached
        assert second.valid_chunks == second.num_chunks
        assert analysis.analyze("https://example.com", model="m", chunk_size=1000, cache=cache).cached


def test_stale_remembered_url_is_rediscovered(monkeypatch, tmp_path):
    calls = {"resolve": 0, "llm": 0}
    _stub(monkeypatch, calls)
    monkeypatch.setattr(
        analysis,
        "fetch_policy_text",
        lambda url, prefer="auto": None if url.endswith("/old-privacy") else POLICY,
    )
    with AnalysisCache(tmp_path) as cache:
        cache.set_resolved_url("https://example.com", "privacy", "https://example.com/old-privacy")
        result = analysis.analyze("https://example.com", model="m", cache=cache)
        assert result.resolved_url == "https://example.com/privacy"
        assert cache.get_resolved_url("https://example.com/", "privacy") == "https://example.com/privacy"
    assert calls["resolve"] == 1


def test_no_cache_by_default(monkeypatch):
    calls = {"resolve": 0, "llm": 0}
    _stub(monkeypatch, calls)
    analysis.analyze("https://example.com", model="m")
    analysis.analyze("https://example.com", model="m")
    assert calls["resolve"] == 2


def test_cache_values_round_trip_as_json(tmp_path):
    import sqlite3
    import zlib

    with AnalysisCache(tmp_path) as cache:
        cache.set_results("k", [{"scores": {"a": 1}}])
        assert cache.get_results("k") == [{"scores": {"a": 1}}]
    rows = sqlite3.connect(tmp_path / "cache.db").execute("SELECT key, value FROM Cache").fetchall()
    # JSONDisk stores zlib-compressed JSON keys and values, never a pickle stream.
    assert [(zlib.decompress(k), zlib.decompress(v)) for k, v in rows] == [
        (b'"k"', b'[{"scores": {"a": 1}}]')
    ]


def test_cache_stores_raw_replies_and_rechecks_on_every_read(monkeypatch, tmp_path):
    text = "We delete inactive accounts after two years. " * 20
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, url))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": text)
    monkeypatch.setattr(
        analysis,
        "analyze_chunk_json",
        lambda chunk, model, doc_type, laws=None, language=None: {
            "scores": {"retention_and_deletion": 8},
            "rationales": {},
            "evidence": {"retention_and_deletion": "We delete inactive accounts after two years."},
        },
    )
    with AnalysisCache(tmp_path) as cache:
        first = analysis.analyze("https://example.com", model="m", cache=cache)
        assert first.aggregate["evidence_check"]["verified"] == 1
        (stored,) = [cache.get_results(k) for k in cache._cache.iterkeys() if k.startswith("results:")]
        assert "verified_evidence" not in stored[0]

        # A stricter verifier must apply to the cached replies too.
        monkeypatch.setattr(analysis, "verify_evidence", lambda res, chunk, field="evidence": {"verified": {}, "rejected": {"x": ["q"]}})
        second = analysis.analyze("https://example.com", model="m", cache=cache)
    assert second.cached
    assert second.aggregate["evidence_check"]["verified"] == 0


def test_cached_quotes_verify_when_whitespace_moves_chunk_boundaries(monkeypatch, tmp_path):
    # Same normalized text, so the same cache entry, but the raw text splits differently.
    paras = [" ".join(f"Rule {i}.{j}: we keep account data for {i * 3 + j} days after closure." for j in range(3)) for i in range(80)]
    pages = iter([" ".join(paras), "\n\n".join(paras)])
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, url))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": next(pages))

    def model(chunk, model, doc_type, laws=None, language=None):
        last = chunk.rstrip().rsplit("Rule ", 1)[1]  # a quote from the very end of the chunk
        return {"scores": {"retention_and_deletion": 8}, "rationales": {}, "evidence": {"retention_and_deletion": "Rule " + last}}

    monkeypatch.setattr(analysis, "analyze_chunk_json", model)
    with AnalysisCache(tmp_path) as cache:
        first = analysis.analyze("https://example.com", model="m", cache=cache, chunk_size=8000)
        second = analysis.analyze("https://example.com", model="m", cache=cache, chunk_size=8000)
    assert second.cached
    assert second.aggregate["evidence_check"] == first.aggregate["evidence_check"]
    assert second.aggregate["evidence_check"]["rejected"] == 0


def test_prompt_revision_is_part_of_the_results_key(monkeypatch):
    from clause import cache as cache_mod

    def key():
        return AnalysisCache.results_key("d", doc_type="privacy", model="m", chunk_size=1, chunk_overlap=0, max_chunks=1)

    before = key()
    monkeypatch.setattr(cache_mod, "_PROMPT_REVISION", "old")
    assert key() != before
