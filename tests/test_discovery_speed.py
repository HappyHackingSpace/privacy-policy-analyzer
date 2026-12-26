"""Discovery must not wait on one slow existence check after another, or fetch a page twice."""

import time
from types import SimpleNamespace

import pytest

from clause import discovery

SLOW = 0.3


def _slow_head(passing):
    def head(url, timeout=3):
        time.sleep(SLOW)
        return url in passing

    return head


def test_top_candidates_are_checked_at_once(monkeypatch):
    urls = [f"https://example.com/page{i}" for i in range(5)]
    monkeypatch.setattr(discovery, "_head_ok", _slow_head({urls[-1]}))
    started = time.monotonic()
    best = discovery._pick_best_verified_candidate([(u, "") for u in urls])
    assert best == urls[-1]
    assert time.monotonic() - started < 3 * SLOW


def test_the_higher_ranked_candidate_wins_even_when_slower(monkeypatch):
    urls = ["https://example.com/page0", "https://example.com/page1"]

    def head(url, timeout=3):
        time.sleep(SLOW if url == urls[0] else 0)
        return True

    monkeypatch.setattr(discovery, "_head_ok", head)
    assert discovery._pick_best_verified_candidate([(u, "") for u in urls]) == urls[0]


def test_common_paths_are_checked_at_once(monkeypatch):
    profile = discovery.get_profile("privacy")
    last = "https://example.com" + profile.common_paths[-1]
    monkeypatch.setattr(discovery, "_http_get", lambda url, **kw: None)
    monkeypatch.setattr(discovery, "_fetch_text", lambda url, **kw: None)
    monkeypatch.setattr(discovery, "_head_ok", _slow_head({last}))
    started = time.monotonic()
    assert discovery.resolve_document_url("https://example.com") == (
        last,
        "https://example.com",
    )
    assert time.monotonic() - started < (len(profile.common_paths) - 1) * SLOW


def test_the_homepage_is_fetched_once(monkeypatch):
    fetched = []

    def get(url, **kw):
        fetched.append(url)
        return SimpleNamespace(
            text='<a href="/privacy">Privacy policy</a>', url="https://example.com/"
        )

    monkeypatch.setattr(discovery, "_http_get", get)
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: True)
    assert (
        discovery.resolve_document_url("https://example.com/")[0]
        == "https://example.com/privacy"
    )
    assert len(fetched) == 1


def test_a_better_candidate_that_was_slow_gets_a_second_look(monkeypatch):
    # proton.me/legal/privacy once timed out the first check and answered the second.
    seen: list[str] = []

    def head(url, timeout=3):
        seen.append(url)
        return url != "https://e.com/legal/privacy" or seen.count(url) > 1

    monkeypatch.setattr(discovery, "_head_ok", head)
    urls = ["https://e.com/legal/privacy", "https://e.com/blog/privacy-ecosystem"]
    assert discovery._first_verified(urls) == "https://e.com/legal/privacy"


def test_a_missing_page_still_loses_after_its_second_look(monkeypatch):
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: url.endswith("/b"))
    assert discovery._first_verified(["https://e.com/a", "https://e.com/b"]) == "https://e.com/b"
    assert discovery._first_verified(["https://e.com/a", "https://e.com/c"]) is None


def test_links_are_judged_against_the_site_after_a_redirect(monkeypatch):
    # zoom.us redirects to zoom.com; its own policy must still beat a partner's.
    page = (
        '<a href="https://partner.example/privacy-policy">Privacy Policy</a>'
        '<a href="https://www.zoom.com/en/trust/privacy/">Privacy</a>'
    )
    monkeypatch.setattr(discovery, "_http_get", lambda url, **kw: SimpleNamespace(text=page, url="https://www.zoom.com/"))
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: True)
    assert discovery.resolve_document_url("https://zoom.us/")[0] == "https://www.zoom.com/en/trust/privacy/"


def test_discovery_writes_nothing_to_stderr_and_logs_at_debug(monkeypatch, capsys, caplog):
    page = '<a href="/privacy">Privacy policy</a>'
    monkeypatch.setattr(discovery, "_http_get", lambda url, **kw: SimpleNamespace(text=page, url="https://example.com/"))
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: True)
    with caplog.at_level("DEBUG", logger="clause.discovery"):
        assert discovery.resolve_document_url("https://example.com/")[0] == "https://example.com/privacy"
    assert capsys.readouterr().err == ""
    assert any("Selected https://example.com/privacy" in r.getMessage() for r in caplog.records)


def _pages(monkeypatch, pages):
    fetched: list[str] = []

    def get(url, **kw):
        fetched.append(url)
        return SimpleNamespace(text=pages[url], url=url) if url in pages else None

    monkeypatch.setattr(discovery, "_http_get", get)
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: True)
    return fetched


def test_a_hub_pick_is_followed_to_the_document_it_links(monkeypatch):
    # dropbox.com's only privacy link is "Privacy & terms" to /terms, which links the policy.
    _pages(
        monkeypatch,
        {
            "https://e.com/": '<a href="/terms">Privacy &amp; terms</a>',
            "https://e.com/terms": '<a href="/terms#privacy">Privacy</a><a href="/privacy">Privacy Policy</a>',
        },
    )
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/privacy"


def test_a_strong_pick_is_not_fetched_and_a_hub_without_better_links_stays(monkeypatch):
    fetched = _pages(monkeypatch, {"https://e.com/": '<a href="/legal/privacy-policy">Privacy</a>'})
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/legal/privacy-policy"
    assert fetched == ["https://e.com/"]
    _pages(monkeypatch, {"https://e.com/": '<a href="/legal">Legal</a>', "https://e.com/legal": '<a href="/legal#terms">Terms</a>'})
    assert discovery.resolve_document_url("https://e.com/", "terms")[0] == "https://e.com/legal"


def test_a_hub_is_not_followed_to_another_host(monkeypatch):
    _pages(
        monkeypatch,
        {
            "https://e.com/": '<a href="https://legal.e.com/terms/otos/index.html">Terms</a>',
            "https://legal.e.com/terms/otos/index.html": '<a href="https://tw.buy.e.com/ec/atos">Terms of Service</a>',
        },
    )
    assert discovery.resolve_document_url("https://e.com/", "terms")[0] == "https://legal.e.com/terms/otos/index.html"


def test_a_long_page_is_the_document_even_when_its_link_looked_weak(monkeypatch):
    # amazon.com's "Conditions of Use" is the terms; it links "Alexa Terms of Use".
    body = "<main>" + "<p>These conditions govern your use of the store.</p>" * 200 + "</main>"
    _pages(
        monkeypatch,
        {
            "https://e.com/": '<a href="/help?nodeId=508088">Conditions of Use</a>',
            "https://e.com/help?nodeId=508088": body + '<a href="/help?nodeId=201809740">Alexa Terms of Use</a>',
        },
    )
    assert discovery.resolve_document_url("https://e.com/", "terms")[0] == "https://e.com/help?nodeId=508088"


def test_a_hub_keeps_its_place_when_its_links_are_dead(monkeypatch):
    _pages(monkeypatch, {"https://e.com/": '<a href="/legal">Legal</a>', "https://e.com/legal": '<a href="/terms-of-service">Terms of Service</a>'})
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: url != "https://e.com/terms-of-service")
    assert discovery.resolve_document_url("https://e.com/", "terms")[0] == "https://e.com/legal"


def test_a_hub_is_judged_by_where_it_redirects(monkeypatch):
    # "Privacy & terms" to /terms, which lands on the full privacy policy.
    body = "<main>" + "<p>We collect the data you give us and explain how.</p>" * 200 + "</main>"
    pages = {"https://e.com/": '<a href="/terms">Privacy &amp; terms</a>'}
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: True)

    def get(url, **kw):
        if url == "https://e.com/terms":
            return SimpleNamespace(text=body + '<a href="/app/privacy-policy">Privacy policy</a>', url="https://e.com/privacy")
        return SimpleNamespace(text=pages[url], url=url) if url in pages else None

    monkeypatch.setattr(discovery, "_http_get", get)
    assert discovery.resolve_document_url("https://e.com/")[0] == "https://e.com/terms"


def test_equal_links_on_a_hub_keep_page_order(monkeypatch):
    _pages(
        monkeypatch,
        {
            "https://e.com/": '<a href="/legal">Legal</a>',
            "https://e.com/legal": '<a href="/terms-of-service/user">Terms of Service</a><a href="/terms-of-service/api">Terms of Service</a>',
        },
    )
    assert discovery.resolve_document_url("https://e.com/", "terms")[0] == "https://e.com/terms-of-service/user"


def test_a_guessed_legal_hub_leads_to_the_terms(monkeypatch):
    # The homepage is a script-only app (open.spotify.com): no links, no sitemap.
    _pages(monkeypatch, {"https://e.com/": "<div id=app></div>", "https://e.com/legal": '<a href="/legal/user-agreement">Terms of Use</a>'})
    live = {"https://e.com/legal", "https://e.com/legal/user-agreement"}
    monkeypatch.setattr(discovery, "_head_ok", lambda url, timeout=3: url in live)
    assert discovery.resolve_document_url("https://e.com/", "terms")[0] == "https://e.com/legal/user-agreement"


@pytest.mark.parametrize(
    ("url", "archived"),
    [
        ("https://e.com/policy-archives/terms-of-service-api/2015-05-25", True),
        ("https://e.com/legal/archive/privacy", True),
        ("https://e.com/privacy/previous-versions", True),
        ("https://e.com/terms/20230101", True),
        ("https://e.com/terms-of-service/user", False),
        ("https://e.com/blog/2024/privacy", False),  # a year alone is a blog path, not a version
        ("https://e.com/legal/privacy-policy", False),
        # avito.ru's past versions sit under a "<document>-archive" segment.
        ("https://e.com/legal/rules/terms-of-use-archive/v12032026/", True),
        ("https://e.com/legal/policy_archive", True),
        # Only a segment that ends in the word: this one is named for the archive, not in it.
        ("https://e.com/legal/archived-terms", False),
    ],
)
def test_past_versions_rank_after_the_current_document(url, archived):
    current = discovery._score_candidate("https://e.com/legal", "Legal", discovery.PROFILES["terms"], "https://e.com/")
    score = discovery._score_candidate(url, "Terms of Service", discovery.PROFILES["terms"], "https://e.com/")
    assert discovery._is_archived(url) is archived
    assert (score > current) is archived


def test_only_the_first_sitemaps_in_robots_are_read(monkeypatch):
    # booking.com lists 445; each costs a fetch and a parse of thousands of URLs.
    robots = "".join(f"Sitemap: https://e.com/s{i}.xml\n" for i in range(445))
    monkeypatch.setattr(discovery, "_fetch_text", lambda url, **kw: robots)
    sitemaps = discovery._get_sitemaps_from_robots("https://e.com/")
    assert sitemaps[:2] == ["https://e.com/s0.xml", "https://e.com/s1.xml"]
    assert len(sitemaps) == discovery._MAX_SITEMAPS + 1
    assert sitemaps[-1] == "https://e.com/sitemap.xml"

