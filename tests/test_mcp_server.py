"""MCP server tools (analysis stubbed). Needs the [mcp] extra, so Python 3.11+."""

import asyncio

import pytest

pytest.importorskip("mcp.server.mcpserver")

from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

from privacy_policy_analyzer import AnalysisResult, FetchError, mcp_server  # noqa: E402
from privacy_policy_analyzer import fetching  # noqa: E402

AGG = {"overall_score": 70.0, "confidence": 1.0, "top_strengths": [], "top_risks": [], "red_flags": [], "clauses": []}


@pytest.fixture
def server(monkeypatch, tmp_path):
    calls = []

    def fake(url, **kw):
        calls.append((url, kw))
        if "missing" in url:
            raise FetchError("fetch_failed", url)
        return AnalysisResult(url, url + "/privacy", "m", 1, 1, dict(AGG))

    monkeypatch.setattr(mcp_server, "analyze", fake)
    from privacy_policy_analyzer.cache import AnalysisCache

    srv = mcp_server.create_server(AnalysisCache(tmp_path))
    yield srv, calls
    fetching.set_public_only(False)


def _call(srv, name, args):
    return asyncio.run(srv.call_tool(name, args))


def test_only_the_free_lookup_is_marked_read_only(server):
    # Clients may auto-approve read-only tools; an analysis spends model tokens.
    srv, _ = server
    tools = {t.name: t for t in asyncio.run(srv.list_tools())}
    assert set(tools) == {"analyze_document", "tosdr_grade"}
    assert tools["analyze_document"].annotations.read_only_hint is False
    assert tools["analyze_document"].annotations.destructive_hint is False
    assert tools["tosdr_grade"].annotations.read_only_hint is True
    assert tools["analyze_document"].input_schema["properties"]["doc_type"]["enum"] == ["privacy", "terms"]


def test_analyze_returns_the_report(server):
    srv, calls = server
    out = _call(srv, "analyze_document", {"url": "example.com", "doc_type": "terms", "report": "summary"})
    assert not out.is_error
    assert out.structured_content["overall_score"] == 70.0
    assert calls[0][0] == "https://example.com"
    assert calls[0][1]["doc_type"] == "terms" and calls[0][1]["fetch_method"] == "http"


def test_private_addresses_are_refused_before_fetching(server):
    srv, calls = server
    with pytest.raises(ToolError, match="not allowed"):
        _call(srv, "analyze_document", {"url": "http://127.0.0.1:8080/admin"})
    assert calls == []


def test_analysis_errors_become_readable_tool_errors(server):
    srv, _ = server
    with pytest.raises(ToolError, match="Could not find or fetch"):
        _call(srv, "analyze_document", {"url": "https://1.1.1.1/missing"})
