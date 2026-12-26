from types import SimpleNamespace

import pytest

from clause import fetching


class _Resp(SimpleNamespace):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.mark.parametrize(
    ("head_status", "get_status", "expected", "get_called"),
    [
        (200, None, True, False),
        (404, None, False, False),
        (403, 200, True, True),  # help.netflix.com refuses HEAD but serves GET
        (405, 200, True, True),
        (403, 403, False, True),
        (520, 200, True, True),  # n11.com: its CDN fails HEAD on policy pages, GET works
        (503, 503, False, True),
    ],
)
def test_head_ok_falls_back_to_get_when_head_is_refused(monkeypatch, head_status, get_status, expected, get_called):
    calls = []
    monkeypatch.setattr(fetching._session, "head", lambda url, **kw: _Resp(status_code=head_status))

    def fake_get(url, **kw):
        calls.append(kw)
        return _Resp(status_code=get_status)

    monkeypatch.setattr(fetching._session, "get", fake_get)
    assert fetching._head_ok("https://help.example.com/legal/privacy") is expected
    assert bool(calls) is get_called
    if calls:
        assert calls[0]["stream"] is True


@pytest.mark.parametrize(
    ("final_url", "redirected", "expected"),
    [
        ("https://e.com/workingcapital/error?type=404", True, False),  # paypal.com's /terms
        ("https://e.com/404.html", True, False),
        ("https://e.com/page-not-found", True, False),
        ("https://e.com/legal/terms", True, True),
        ("https://e.com/legal/error-reporting-policy", False, True),  # no redirect: the page asked for
        ("https://e.com/en/terms-of-service-2024", True, True),
    ],
)
def test_a_redirect_to_an_error_page_does_not_count(monkeypatch, final_url, redirected, expected):
    resp = _Resp(status_code=200, url=final_url, history=[object()] if redirected else [])
    monkeypatch.setattr(fetching._session, "head", lambda url, **kw: resp)
    # GET lands on the same error page, so the second look agrees.
    monkeypatch.setattr(fetching._session, "get", lambda url, **kw: resp)
    assert fetching._head_ok("https://e.com/terms") is expected


def test_head_redirected_to_an_error_is_checked_with_get(monkeypatch):
    # airbnb.com: HEAD /terms -> /help/article/2908 -> /404, while GET serves the terms.
    head = _Resp(status_code=404, url="https://e.com/404", history=[object(), object()])
    calls = []
    monkeypatch.setattr(fetching._session, "head", lambda url, **kw: head)

    def fake_get(url, **kw):
        calls.append(url)
        return _Resp(status_code=200, url="https://e.com/help/article/2908", history=[object()])

    monkeypatch.setattr(fetching._session, "get", fake_get)
    assert fetching._head_ok("https://e.com/terms") is True and calls == ["https://e.com/terms"]


def test_requests_say_what_is_crawling(monkeypatch):
    # A site operator who finds these requests in their logs can look the tool up.
    sent = {}
    monkeypatch.setattr(fetching._session, "head", lambda url, headers, **kw: sent.update(headers) or _Resp(status_code=200, url=url))
    fetching._head_ok("https://e.com/privacy")
    assert sent["User-Agent"] == "clause (+https://github.com/HappyHackingSpace/clause)"
