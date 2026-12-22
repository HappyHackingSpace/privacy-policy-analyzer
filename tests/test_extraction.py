"""Text extraction from fetched HTML."""

from types import SimpleNamespace

from privacy_policy_analyzer import fetching

BODY = "<p>" + "We collect your email address and use it only to send you receipts. " * 8 + "</p>"


def test_dates_in_time_elements_are_kept(monkeypatch):
    html = (
        '<html><body><article><h1>Terms</h1><p>Last updated: <TIME datetime="2025-01-07">January 7, 2025</TIME></p>'
        f"{BODY}</article></body></html>"
    )
    monkeypatch.setattr(fetching, "_http_get", lambda url: SimpleNamespace(content=html.encode(), text=html))
    text = fetching._extract_text_http("https://example.com/terms")
    assert "Last updated: January 7, 2025" in text
