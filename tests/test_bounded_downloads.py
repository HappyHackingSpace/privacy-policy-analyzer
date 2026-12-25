"""Downloads are capped in size and time (URLs can come from untrusted API callers)."""

import gzip
import io

import requests

from clause import discovery, fetching


def _response(body: bytes, status: int = 200) -> requests.Response:
    r = requests.Response()
    r.status_code = status
    r.raw = io.BytesIO(body)
    r.url = "https://site.example/"
    r.encoding = "utf-8"
    return r


def _serve(monkeypatch, body: bytes, status: int = 200):
    monkeypatch.setattr(fetching._session, "get", lambda url, **kw: _response(body, status))


def test_normal_page_is_returned_whole(monkeypatch):
    _serve(monkeypatch, b"<html>privacy policy</html>")
    r = fetching._http_get("https://site.example/")
    assert r.text == "<html>privacy policy</html>"
    assert r.content == b"<html>privacy policy</html>"


def test_oversized_page_is_refused(monkeypatch):
    monkeypatch.setattr(fetching, "MAX_DOWNLOAD_BYTES", 1000)
    _serve(monkeypatch, b"x" * 1001)
    assert fetching._http_get("https://site.example/") is None


def test_trickling_page_hits_the_overall_deadline(monkeypatch):
    clock = iter(range(0, 10_000, 10))  # every chunk read "takes" 10 seconds
    monkeypatch.setattr(fetching.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(fetching._session, "get", lambda url, **kw: _response(b"y" * (64 * 1024 * 5)))
    assert fetching._http_get("https://site.example/") is None


def test_error_status_is_none(monkeypatch):
    _serve(monkeypatch, b"not found", status=404)
    assert fetching._http_get("https://site.example/") is None


def test_gzip_bomb_sitemap_is_refused(monkeypatch):
    monkeypatch.setattr(discovery, "MAX_DOWNLOAD_BYTES", 1000)
    xml = b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://site.example/privacy</loc></url>'
    bomb = gzip.compress(xml + b" " * 5000 + b"</urlset>")
    small = gzip.compress(xml + b"</urlset>")
    _serve(monkeypatch, bomb)
    assert discovery._fetch_sitemap_urls("https://site.example/sitemap.xml.gz") == []
    _serve(monkeypatch, small)
    assert discovery._fetch_sitemap_urls("https://site.example/sitemap.xml.gz") == ["https://site.example/privacy"]


def test_sitemap_with_entity_declarations_is_refused(monkeypatch):
    # Entity expansion is how XML bombs grow; a sitemap never needs a DTD.
    xml = (
        b'<?xml version="1.0"?><!DOCTYPE urlset [<!ENTITY p "https://site.example/privacy">]>'
        b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>&p;</loc></url></urlset>'
    )
    _serve(monkeypatch, xml)
    assert discovery._fetch_sitemap_urls("https://site.example/sitemap.xml") == []


def test_a_utf8_page_without_a_declared_charset_is_read_as_utf8(monkeypatch):
    # The App Store sends "text/html" with no charset; requests would fall back to ISO-8859-1.
    body = "Developer’s Advertising – Straße".encode()

    def get(url, **kw):
        r = _response(body)
        r.headers["Content-Type"] = "text/html"
        r.encoding = "ISO-8859-1"
        return r

    monkeypatch.setattr(fetching._session, "get", get)
    assert fetching._http_get("https://site.example/").text == "Developer’s Advertising – Straße"


def test_a_declared_charset_and_non_utf8_bytes_are_left_alone(monkeypatch):
    def serve(body, content_type, encoding):
        def get(url, **kw):
            r = _response(body)
            r.headers["Content-Type"] = content_type
            r.encoding = encoding
            return r

        monkeypatch.setattr(fetching._session, "get", get)
        return fetching._http_get("https://site.example/").text

    assert serve("Grüße".encode("cp1252"), "text/html; charset=windows-1252", "windows-1252") == "Grüße"
    assert serve("Grüße".encode("latin-1"), "text/html", "ISO-8859-1") == "Grüße"
