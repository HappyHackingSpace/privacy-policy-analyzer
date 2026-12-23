"""Discovery helpers (network stubbed)."""

from clause import discovery

_NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


class _Resp:
    def __init__(self, content: bytes) -> None:
        self.content = content


def test_sitemap_index_cycle_terminates(monkeypatch):
    pages = {
        "https://e.com/a.xml": f"<sitemapindex {_NS}><sitemap><loc>https://e.com/b.xml</loc></sitemap>"
        f"<sitemap><loc>https://e.com/a.xml</loc></sitemap></sitemapindex>",
        "https://e.com/b.xml": f"<sitemapindex {_NS}><sitemap><loc>https://e.com/a.xml</loc></sitemap>"
        f"<sitemap><loc>https://e.com/c.xml</loc></sitemap></sitemapindex>",
        "https://e.com/c.xml": f"<urlset {_NS}><url><loc>https://e.com/privacy-policy</loc></url></urlset>",
    }
    fetched: list[str] = []

    def fake_get(url, timeout=5):
        # Without cycle protection recursion is exponential; fail fast instead of hanging.
        assert url not in fetched, f"fetched {url} twice"
        fetched.append(url)
        return _Resp(pages[url].encode())

    monkeypatch.setattr(discovery, "_http_get", fake_get)
    assert discovery._fetch_sitemap_urls("https://e.com/a.xml") == ["https://e.com/privacy-policy"]
    assert sorted(fetched) == ["https://e.com/a.xml", "https://e.com/b.xml", "https://e.com/c.xml"]
