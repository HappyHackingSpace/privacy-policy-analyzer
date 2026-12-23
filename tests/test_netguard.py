"""SSRF guard: only public http(s) destinations, checked on every request."""

import socket

import pytest
import requests

from privacy_policy_analyzer import fetching
from privacy_policy_analyzer.netguard import UnsafeURLError, ensure_public_url


@pytest.fixture
def dns(monkeypatch):
    table: dict[str, list[str]] = {}

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host not in table:
            raise socket.gaierror("unknown host")
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port)) for a in table[host]]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    return table


@pytest.fixture(autouse=True)
def _reset_public_only():
    yield
    fetching.set_public_only(False)


def test_public_host_allowed(dns):
    dns["example.com"] = ["93.184.215.14", "2606:2800:21f:cb07:6820:80da:af6b:8b2c"]
    ensure_public_url("https://example.com/privacy")


@pytest.mark.parametrize(
    "addrs",
    [
        ["127.0.0.1"],
        ["10.0.0.5"],
        ["192.168.1.1"],
        ["169.254.169.254"],  # cloud metadata
        ["::1"],
        ["::ffff:127.0.0.1"],  # IPv4-mapped loopback
        ["fd00::1"],
        ["93.184.215.14", "10.0.0.5"],  # one private answer is enough to refuse
    ],
)
def test_non_public_addresses_refused(dns, addrs):
    dns["evil.example"] = addrs
    with pytest.raises(UnsafeURLError):
        ensure_public_url("http://evil.example/")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/", "gopher://x/", "https:///nohost", "http://unresolvable.invalid/"])
def test_bad_scheme_host_or_dns_refused(dns, url):
    with pytest.raises(UnsafeURLError):
        ensure_public_url(url)


def test_public_only_session_checks_each_request_before_sending(dns, monkeypatch):
    dns["internal.example"] = ["10.1.2.3"]
    sent: list[str] = []
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", lambda self, req, *a, **k: sent.append(req.url))

    fetching.set_public_only(True)
    assert fetching._http_get("http://internal.example/") is None
    assert fetching._head_ok("http://internal.example/") is False
    assert sent == []

    # A redirect hop goes through the same adapter, so it is checked the same way.
    adapter = fetching._session.get_adapter("https://example.com/")
    hop = requests.Request("GET", "http://internal.example/admin").prepare()
    with pytest.raises(UnsafeURLError):
        adapter.send(hop)
    assert sent == []


def test_public_only_disables_selenium(monkeypatch):
    def no_browser():
        raise AssertionError("browser must not start in public-only mode")

    monkeypatch.setattr(fetching.chromedriver_autoinstaller, "install", no_browser)
    fetching.set_public_only(True)
    assert fetching.fetch_content_with_selenium("https://example.com") is None


def test_default_mode_does_not_guard(dns, monkeypatch):
    dns["internal.example"] = ["10.1.2.3"]
    sent: list[str] = []

    class _R:
        status_code = 200
        text = "ok"

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", lambda self, req, *a, **k: sent.append(req.url) or _R())
    fetching.set_public_only(False)
    fetching._http_get("http://internal.example/")
    assert sent == ["http://internal.example/"]
