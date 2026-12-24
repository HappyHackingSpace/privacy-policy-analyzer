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
    assert fetching._head_ok("https://e.com/terms") is expected
