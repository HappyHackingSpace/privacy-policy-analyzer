import requests

import privacy_policy_analyzer as ppa
from privacy_policy_analyzer import analysis, thirdparty

HOMEPAGE = """<html><head>
<script async src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>
<script>(function(h,o,t,j){h.hj=h.hj;})(window,document,'//static.hotjar.com/c/hotjar-1.js');</script>
<link rel="stylesheet" href="/site.css">
<link rel="preconnect" href="https://cdn.example.com">
</head><body>
<img src="https://www.facebook.com/tr?id=1&ev=PageView">
<img src="https://img.shop.co.uk/logo.png">
<iframe src="https://widgets.unknown-vendor.io/chat"></iframe>
</body></html>"""

POLICY = "We use Google Analytics to measure traffic. We share data with Meta Platforms for advertising."


def _serve(monkeypatch, html):
    def fake_get(url, timeout=5):
        r = requests.Response()
        r.status_code = 200
        r._content = html.encode()
        r.encoding = "utf-8"
        return r

    monkeypatch.setattr(thirdparty, "_http_get", fake_get)


def test_hosts_exclude_the_site_itself():
    hosts = thirdparty.third_party_hosts(HOMEPAGE, "https://www.example.com/")
    assert hosts == {
        "www.googletagmanager.com",
        "static.hotjar.com",
        "www.facebook.com",
        "img.shop.co.uk",
        "widgets.unknown-vendor.io",
    }
    assert "img.shop.co.uk" not in thirdparty.third_party_hosts(
        HOMEPAGE, "https://www.shop.co.uk/"
    )


def test_services_the_policy_does_not_name_are_flagged(monkeypatch):
    _serve(monkeypatch, HOMEPAGE)
    out = thirdparty.check_third_parties(
        "https://www.example.com/legal/privacy", POLICY
    )
    assert out["checked_url"] == "https://www.example.com/"
    assert {s["name"]: s["named_in_policy"] for s in out["services"]} == {
        "Google": True,
        "Hotjar": False,
        "Meta": True,
    }
    assert out["not_named"] == ["Hotjar"]
    assert out["unrecognized_hosts"] == ["img.shop.co.uk", "widgets.unknown-vendor.io"]


def test_unreachable_homepage_gives_no_report():
    assert thirdparty.check_third_parties("https://www.example.com/", POLICY) is None


def test_analyze_adds_third_parties_to_privacy_reports(monkeypatch):
    _serve(monkeypatch, HOMEPAGE)
    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url, None)
    )
    monkeypatch.setattr(
        analysis, "fetch_policy_text", lambda url, prefer="auto": POLICY
    )
    reply = {"scores": {k: 7 for k in ppa.SCORING_WEIGHTS}, "rationales": {}}
    monkeypatch.setattr(
        analysis, "analyze_chunk_json", lambda chunk, model, doc_type: dict(reply)
    )
    result = analysis.analyze("https://www.example.com", model="m")
    assert result.aggregate["third_parties"]["not_named"] == ["Hotjar"]
    assert result.to_dict(report="summary")["third_parties_not_named"] == ["Hotjar"]


def test_malformed_resource_urls_are_skipped():
    html = '<img src="http://[oops"><link href="//[x]/a"><script src="https://cdn.hotjar.com/x.js"></script>'
    assert thirdparty.third_party_hosts(html, "https://www.example.com/") == {
        "cdn.hotjar.com"
    }


def test_site_domain_handles_short_names_under_country_tlds():
    key = thirdparty.registrable_domain
    assert key("www.gmx.de") == key("img.gmx.de") == "gmx.de"
    assert key("assets.dev.to") == "dev.to"
    assert key("img.shop.co.uk") == key("www.shop.co.uk") == "shop.co.uk"
    assert key("www.example.com.br") == "example.com.br"


def test_own_domain_follows_the_homepage_redirect(monkeypatch):
    def fake_get(url, timeout=5):
        r = requests.Response()
        r.status_code, r.encoding, r.url = 200, "utf-8", "https://x.com/"
        r._content = b'<img src="https://abs.x.com/a.png"><script src="https://www.googletagmanager.com/gtm.js"></script>'
        return r

    monkeypatch.setattr(thirdparty, "_http_get", fake_get)
    out = thirdparty.check_third_parties(
        "https://twitter.com/", "We use Google Analytics."
    )
    assert out["checked_url"] == "https://x.com/"
    assert out["unrecognized_hosts"] == []


def test_ordinary_words_do_not_count_as_naming_a_vendor():
    text = "We group users by market segment. For clarity, we keep a heap of logs and amplitude data."
    for name in ("Segment", "Microsoft", "Heap", "Amplitude"):
        assert not thirdparty._named(text, thirdparty.KNOWN_SERVICES[name][0]), name
    assert thirdparty._named(
        "We use Twilio Segment and Microsoft Clarity.",
        thirdparty.KNOWN_SERVICES["Segment"][0],
    )
