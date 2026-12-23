"""Direct-policy shortcut in resolve_document_url (network stubbed)."""

from clause import discovery


class _Resp:
    def __init__(self, url: str, text: str) -> None:
        self.url = url
        self.text = text


def test_privacy_word_in_hostname_still_runs_discovery(monkeypatch):
    home = '<footer><a href="/en/privacy-policy">Privacy Policy</a></footer>'
    monkeypatch.setattr(discovery, "_http_get", lambda url, timeout=5: _Resp(url, home))
    resolved, origin = discovery.resolve_document_url("https://www.privacyguides.org/")
    assert resolved == "https://www.privacyguides.org/en/privacy-policy"
    assert origin == "https://www.privacyguides.org/"


def test_privacy_path_is_used_as_is(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("no fetch expected")

    monkeypatch.setattr(discovery, "_http_get", no_network)
    url = "https://example.com/legal/privacy-policy"
    assert discovery.resolve_document_url(url) == (url, None)
    url = "https://example.com/page?doc=privacy"
    assert discovery.resolve_document_url(url) == (url, None)
