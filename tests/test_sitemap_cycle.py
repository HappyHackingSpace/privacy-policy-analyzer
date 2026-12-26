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


def _serve(monkeypatch, pages: dict[str, bytes]) -> None:
    monkeypatch.setattr(discovery, "_http_get", lambda url, timeout=5: _Resp(pages[url]))


def test_sitemap_without_a_namespace_is_read(monkeypatch):
    _serve(monkeypatch, {"https://e.com/s.xml": b"<urlset><url><loc>https://e.com/privacy-policy</loc></url></urlset>"})
    assert discovery._fetch_sitemap_urls("https://e.com/s.xml") == ["https://e.com/privacy-policy"]


def test_gzip_is_detected_by_its_bytes_not_the_url(monkeypatch):
    import gzip

    xml = f"<urlset {_NS}><url><loc>https://e.com/privacy-policy</loc></url></urlset>".encode()
    _serve(
        monkeypatch,
        {
            # Compressed at a URL with no ".gz" ending.
            "https://e.com/sitemap?v=2": gzip.compress(xml),
            # Named ".gz" but already decoded by requests (sent with Content-Encoding: gzip).
            "https://e.com/sitemap.xml.gz": xml,
        },
    )
    for url in ("https://e.com/sitemap?v=2", "https://e.com/sitemap.xml.gz"):
        assert discovery._fetch_sitemap_urls(url) == ["https://e.com/privacy-policy"], url


def test_the_best_sitemap_match_wins_not_the_first(monkeypatch):
    sitemap = (
        f"<urlset {_NS}><url><loc>https://e.com/blog/privacy-tips-2024</loc></url>"
        "<url><loc>https://e.com/privacy-policy</loc></url></urlset>"
    )

    def get(url, timeout=5):
        if url == "https://e.com/sitemap.xml":
            return _Resp(sitemap.encode())
        return None

    monkeypatch.setattr(discovery, "_http_get", get)
    monkeypatch.setattr(discovery, "_fetch_text", lambda url, **kw: None)
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: url.startswith("https://e.com/") and "sitemap" not in url)
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/privacy-policy"


def test_article_slugs_that_mention_a_policy_are_not_policies(monkeypatch):
    slug = "https://e.com/attractions/pt/prhgvzvmraqx-private-tour-sintra-cape-town-privacy-policy-estoril.ar.html"
    sitemap = f"<urlset {_NS}><url><loc>{slug}</loc></url><url><loc>https://e.com/content/privacy.html</loc></url></urlset>"
    _serve(monkeypatch, {"https://e.com/s.xml": sitemap.encode()})
    assert discovery._fetch_sitemap_urls("https://e.com/s.xml") == ["https://e.com/content/privacy.html"]
    # A short policy name with a prefix is still one.
    assert not discovery._is_article_slug("https://e.com/legal/global-privacy-policy-statement")


def test_article_slug_rules_keep_titles_and_decode():
    # Dots inside a title are words; only the extension goes.
    assert discovery._is_article_slug("https://e.com/the.ultimate.guide.to.your.privacy-policy.today.html")
    # Six words once decoded, so still a policy name.
    assert not discovery._is_article_slug("https://e.com/privacy-policy-fran%C3%A7ais-mis-%C3%A0-jour")


def test_an_article_linked_only_by_its_url_is_not_a_candidate():
    page = '<a href="/the-ultimate-guide-to-your-privacy-policy-today">Read more</a><a href="/blog">Blog</a>'
    assert discovery._collect_link_candidates(page, "https://e.com/") == []
    labelled = '<a href="/the-ultimate-guide-to-your-privacy-policy-today">Privacy Policy</a>'
    assert [u for u, _ in discovery._collect_link_candidates(labelled, "https://e.com/")] == [
        "https://e.com/the-ultimate-guide-to-your-privacy-policy-today"
    ]


def test_a_long_title_in_any_segment_marks_an_article():
    assert discovery._is_article_slug("https://e.com/b/Targus-Computer-Screen-Privacy-Filters-for-Universal/170597/bn_9026033")
    assert not discovery._is_article_slug("https://e.com/help/policies/member-behaviour-policies/user-privacy-notice-privacy-policy?id=4260")


def test_sitemap_urls_must_name_the_document_not_mention_it(monkeypatch):
    # ebay.com and booking.com sitemaps are mostly listings and articles.
    urls = [
        "https://e.com/shop/privacy-cell-phone?_nkw=privacy+cell+phone",
        "https://e.com/articles/hotel-guest-privacy-rights.en-gb.html",
        "https://e.com/company/privacy",
        "https://e.com/legal/privacy-policy",
    ]
    sitemap = f"<urlset {_NS}>" + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>"
    _serve(monkeypatch, {"https://e.com/s.xml": sitemap.encode()})
    assert discovery._fetch_sitemap_urls("https://e.com/s.xml") == urls[2:]


def test_a_sitemap_index_fetches_its_children_at_once_and_keeps_their_order(monkeypatch):
    import time

    children = [f"https://e.com/s{i}.xml" for i in range(4)]
    index = f"<sitemapindex {_NS}>" + "".join(f"<sitemap><loc>{c}</loc></sitemap>" for c in children) + "</sitemapindex>"

    def get(url, timeout=5):
        if url == "https://e.com/index.xml":
            return _Resp(index.encode())
        time.sleep(0.3)
        n = url[-5]
        return _Resp(f"<urlset {_NS}><url><loc>https://e.com/{n}/privacy-policy</loc></url></urlset>".encode())

    monkeypatch.setattr(discovery, "_http_get", get)
    start = time.monotonic()
    found = discovery._fetch_sitemap_urls("https://e.com/index.xml")
    assert found == [f"https://e.com/{i}/privacy-policy" for i in range(4)]
    assert time.monotonic() - start < 0.9  # one by one takes 1.2 s


def _sitemap_site(monkeypatch, page_text):
    """A site whose homepage links nothing and whose sitemap lists one page that names the terms."""
    airport = "https://e.com/legal/tos.ar.html"
    sitemap = f"<urlset {_NS}><url><loc>{airport}</loc></url></urlset>".encode()

    def get(url, timeout=5):
        if url == "https://e.com/robots.txt":
            return None
        if url == "https://e.com/sitemap.xml":
            return _Resp(sitemap)
        return _Resp(url.encode()) if url == airport else None

    monkeypatch.setattr(discovery, "_http_get", get)
    monkeypatch.setattr(discovery, "_response_text", lambda resp: page_text if resp.content == airport.encode() else None)
    monkeypatch.setattr(discovery, "_fetch_text", lambda url, **kw: None)
    live = {airport, "https://e.com/legal"}
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: url in live)
    return airport


def test_a_sitemap_page_with_no_policy_words_is_skipped(monkeypatch):
    # As booking.com's Tromso airport page: "tos" in the URL, flights and hotels in the text.
    _sitemap_site(monkeypatch, "Flights to Tromso. Hotels near the airport. Car rental. " * 40)
    assert discovery.resolve_document_url("https://e.com/", "terms")[0] == "https://e.com/legal"


def test_a_sitemap_page_too_short_to_judge_is_kept(monkeypatch):
    # Pages built by script give no text over plain HTTP: no evidence either way.
    airport = _sitemap_site(monkeypatch, None)
    assert discovery.resolve_document_url("https://e.com/", "terms")[0] == airport


def test_policy_words_in_other_languages_count():
    # Every language the link cues know: a policy in one of them must not read as off-topic.
    for text in (
        "Bu sözleşme ve koşullar",
        "Hizmet şartları",
        "Veri koruma",
        "Условия использования",
        "利用規約",
        "Datenschutzerklärung",
        "Schutz Ihrer Privatsphäre",
        "隱私權政策：個人資料之蒐集、處理及利用。",
        "服務條款",
        "이용약관",
    ):
        assert discovery._POLICY_WORDS.search(text), text
    assert not discovery._POLICY_WORDS.search("Flights to Tromso. Hotels near the airport.")


def test_an_abbreviation_names_the_document_only_as_a_whole_segment():
    terms = discovery.get_profile("terms")
    for url in ("https://e.com/agb", "https://e.com/de/agb.html", "https://e.com/legal/tos/", "https://e.com/legal/eula.html"):
        assert discovery._names_document(url, terms), url
    # ebay.com's sitemap: a clothing listing; yandex.ru's: a pharmacy product.
    for url in ("https://e.com/b/AGB-Polyester-Clothing-for-Women/15724/bn_3988555", "https://e.com/health/pills/product/x-stop-tos-30324"):
        assert not discovery._names_document(url, terms), url
    # An abbreviation is also a code: booking.com lists Tromsø's and Augsburg's airports.
    for url in ("https://e.com/airport/no/tos.ar.html", "https://e.com/airport/de/agb.bg.html", "https://e.com/shop/eula"):
        assert not discovery._names_document(url, terms), url
    for url in ("https://e.com/en-us/legal/tos", "https://e.com/policies/eula/", "https://e.com/terms/tos.html"):
        assert discovery._names_document(url, terms), url
    # Full names inside a slug still count, and so does a segment that is the word itself.
    assert discovery._names_document("https://e.com/legal/terms-of-service-europe", terms)
    assert discovery._names_document("https://e.com/agb-shop/terms", terms)


def test_among_equal_sitemap_matches_the_shorter_path_wins(monkeypatch):
    # adobe.com's sitemap order: the children's policy first, the policy itself second.
    sitemap = (
        f"<urlset {_NS}><url><loc>https://e.com/ru/privacy/policy-youngerusers.html</loc></url>"
        "<url><loc>https://e.com/ru/privacy/policy.html</loc></url></urlset>"
    )
    monkeypatch.setattr(discovery, "_http_get", lambda url, timeout=5: _Resp(sitemap.encode()) if url == "https://e.com/sitemap.xml" else None)
    monkeypatch.setattr(discovery, "_fetch_text", lambda url, **kw: None)
    # Only the Russian pages exist here, so the pick keeps its locale.
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: url.startswith("https://e.com/ru/"))
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/ru/privacy/policy.html"


def test_sitemaps_are_ranked_together_and_help_articles_rank_after_policies(monkeypatch):
    # canva.com: the first sitemap holds only "updates to privacy policy" help articles.
    first = f"<urlset {_NS}><url><loc>https://e.com/tr_tr/help/updates-to-privacy-policy/</loc></url></urlset>"
    second = f"<urlset {_NS}><url><loc>https://e.com/ar_eg/policies/privacy-policy/</loc></url></urlset>"
    maps = {"https://e.com/one.xml": first, "https://e.com/two.xml": second}
    monkeypatch.setattr(discovery, "_http_get", lambda url, timeout=5: _Resp(maps[url].encode()) if url in maps else None)
    robots = "Sitemap: https://e.com/one.xml\nSitemap: https://e.com/two.xml\n"
    monkeypatch.setattr(discovery, "_fetch_text", lambda url, **kw: robots if url.endswith("robots.txt") else None)
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: "/policies/" in url or "/help/" in url)
    # The same page without the locale exists, and requests ask for English.
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/policies/privacy-policy/"


def test_dated_news_paths_are_articles():
    # corriere.it's sitemap: a medical Q&A whose slug "tos" is "terapia ormonale sostitutiva".
    assert discovery._is_article_slug("https://e.it/salute/il-medico-risponde/nutrizione/22-04-13/tos/")
    assert discovery._is_article_slug("https://e.com/2022/04/13/tos/")
    # A dated past version is an archive, still a document (slack.com's policy archives).
    assert not discovery._is_article_slug("https://e.com/policy-archives/terms-of-service/2015-05-25")
    assert not discovery._is_article_slug("https://e.com/legal/v2/terms")


def _section_site(monkeypatch, live):
    # nytimes.com: only Wirecutter's own sitemap lists a privacy page, and it covers Wirecutter alone.
    maps = {
        "https://e.com/sitemaps/news.xml": f"<urlset {_NS}><url><loc>https://e.com/2024/01/02/world/a.html</loc></url></urlset>",
        "https://e.com/wirecutter/sitemapindex.xml": f"<urlset {_NS}><url><loc>https://e.com/wirecutter/privacy/</loc></url></urlset>",
    }
    monkeypatch.setattr(discovery, "_http_get", lambda url, timeout=5: _Resp(maps[url].encode()) if url in maps else None)
    robots = "Sitemap: https://e.com/sitemaps/news.xml\nSitemap: https://e.com/wirecutter/sitemapindex.xml\n"
    monkeypatch.setattr(discovery, "_fetch_text", lambda url, **kw: robots if url.endswith("robots.txt") else None)
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: url in live)


def test_a_section_sitemap_document_comes_after_the_common_paths(monkeypatch):
    _section_site(monkeypatch, {"https://e.com/wirecutter/privacy/", "https://e.com/privacy"})
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/privacy"


def test_a_section_sitemap_document_is_used_when_nothing_else_is_found(monkeypatch):
    _section_site(monkeypatch, {"https://e.com/wirecutter/privacy/"})
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/wirecutter/privacy/"


def test_a_locale_sitemap_is_the_whole_site_not_a_section():
    assert not discovery._in_sitemap_folder("https://e.com/en/privacy-policy", "https://e.com/en/sitemap.xml")
    assert not discovery._in_sitemap_folder("https://e.com/en-us/privacy", "https://e.com/en-us/sitemap.xml")
    assert discovery._in_sitemap_folder("https://e.com/wirecutter/privacy/", "https://e.com/wirecutter/sitemapindex.xml")
    assert not discovery._in_sitemap_folder("https://e.com/privacy", "https://e.com/sitemaps/new/sitemap.xml.gz")


def test_each_batch_of_section_sitemaps_keeps_its_own_off_topic_allowance(monkeypatch):
    # Four sections in two batches; the first three pages are off topic, the fourth is the policy.
    sms = [f"https://e.com/{c}/sitemap.xml" for c in "abcd"]
    maps = {sm: f"<urlset {_NS}><url><loc>{sm.rsplit('/', 1)[0]}/privacy-policy</loc></url></urlset>" for sm in sms}
    monkeypatch.setattr(discovery, "_http_get", lambda url, timeout=5: _Resp(maps.get(url, url).encode()) if url in maps or "privacy-policy" in url else None)
    monkeypatch.setattr(discovery, "_fetch_text", lambda url, **kw: "".join(f"Sitemap: {sm}\n" for sm in sms) if url.endswith("robots.txt") else None)
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: url.endswith(("/a/privacy-policy", "/b/privacy-policy", "/c/privacy-policy", "/d/privacy-policy")))
    monkeypatch.setattr(discovery, "_off_topic", lambda url: "/d/" not in url)
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/d/privacy-policy"
