"""Discovery ranks localized legal links above generic matches (verification stubbed)."""

from types import SimpleNamespace

import pytest

from clause import discovery
from clause.discovery import (
    _get_url_priority,
    _pick_best_verified_candidate,
    get_profile,
)


@pytest.fixture(autouse=True)
def _verify_everything(monkeypatch):
    monkeypatch.setattr(discovery, "_light_verify", lambda url: True)


@pytest.mark.parametrize(
    ("doc_type", "candidates", "expected"),
    [
        # hurriyet.com.tr: a contact link came first and won the tie.
        (
            "terms",
            [
                ("https://x.com.tr/bizeulasin/", "bize ulaşın"),
                ("https://x.com.tr/kullanim-kosullari/", "kullanım  koşulları"),
            ],
            "https://x.com.tr/kullanim-kosullari/",
        ),
        (
            "privacy",
            [
                ("https://x.com.tr/kunye/", "künye"),
                ("https://x.com.tr/veri-politikasi/", "gizlilik politikası"),
            ],
            "https://x.com.tr/veri-politikasi/",
        ),
        (
            "terms",
            [("https://x.de/hilfe", "hilfe"), ("https://x.de/agb", "agb")],
            "https://x.de/agb",
        ),
        (
            "privacy",
            [
                ("https://x.es/aviso", "aviso"),
                ("https://x.es/politica-de-privacidad", "política de privacidad"),
            ],
            "https://x.es/politica-de-privacidad",
        ),
        (
            "terms",
            [
                ("https://x.fr/aide", "aide"),
                ("https://x.fr/cgu", "conditions générales d'utilisation"),
            ],
            "https://x.fr/cgu",
        ),
        # seznam.cz links its documents in Czech only.
        (
            "privacy",
            [("https://o.x.cz/napoveda/", "nápověda"), ("https://o.x.cz/ochrana-udaju/", "ochrana údajů")],
            "https://o.x.cz/ochrana-udaju/",
        ),
        (
            "terms",
            [("https://o.x.cz/napoveda/", "nápověda"), ("https://o.x.cz/smluvni-podminky/", "smluvní podmínky")],
            "https://o.x.cz/smluvni-podminky/",
        ),
        (
            "privacy",
            [("https://x.pl/pomoc", "pomoc"), ("https://x.pl/polityka-prywatnosci", "polityka prywatności")],
            "https://x.pl/polityka-prywatnosci",
        ),
        (
            "terms",
            [("https://x.pl/pomoc", "pomoc"), ("https://x.pl/regulamin", "regulamin")],
            "https://x.pl/regulamin",
        ),
        (
            "terms",
            [("https://x.nl/hulp", "hulp"), ("https://x.nl/algemene-voorwaarden", "algemene voorwaarden")],
            "https://x.nl/algemene-voorwaarden",
        ),
        (
            "privacy",
            [("https://x.ru/help", "помощь"), ("https://x.ru/legal/privacy-ru", "политика конфиденциальности")],
            "https://x.ru/legal/privacy-ru",
        ),
        (
            "terms",
            [("https://x.ru/help", "помощь"), ("https://x.ru/legal/rules", "пользовательское соглашение")],
            "https://x.ru/legal/rules",
        ),
        # cnn.com: a podcast episode named like the document loses to the exact label.
        (
            "terms",
            [
                ("https://x.com/audio/podcasts/terms-of-service-with-clare-duffy", "Terms of Service with Clare Duffy"),
                ("https://x.com/terms", "Terms of Use"),
            ],
            "https://x.com/terms",
        ),
        # mailchimp.com: equally weak footer links; the whole page before a section of an offer page.
        (
            "terms",
            [
                ("https://x.com/legal/promotional-offer-terms/#Free_Trial", "free trial terms"),
                ("https://x.com/legal/terms/", "terms"),
            ],
            "https://x.com/legal/terms/",
        ),
        # stripe.com: "/privacy" labeled "Privacy and terms" names the other document.
        (
            "terms",
            [("https://x.com/legal/ssa", "product terms"), ("https://x.com/privacy", "privacy and terms")],
            "https://x.com/legal/ssa",
        ),
        # coinbase.com: the hub's label mentions privacy; the policy's address names it.
        (
            "privacy",
            [("https://x.com/legal", "legal & privacy"), ("https://x.com/legal/privacy", "privacy")],
            "https://x.com/legal/privacy",
        ),
        # wp.pl: the exact label "Regulamin" beats a longer label that contains it.
        (
            "terms",
            [
                ("https://onas.x.pl/regulamin-dodawania-opinii.html", "regulamin dodawania opinii"),
                ("https://onas.x.pl/zasady.html", "regulamin"),
            ],
            "https://onas.x.pl/zasady.html",
        ),
        # An exact "Datenschutz" beats the privacy settings.
        (
            "privacy",
            [
                ("https://x.de/datenschutz-einstellungen", "datenschutzeinstellungen"),
                ("https://x.de/datenschutz", "datenschutz"),
            ],
            "https://x.de/datenschutz",
        ),
        # A real English policy link still wins over a localized one.
        (
            "privacy",
            [
                ("https://x.de/datenschutz", "datenschutz"),
                ("https://x.de/privacy-policy", "privacy policy"),
            ],
            "https://x.de/privacy-policy",
        ),
    ],
)
def test_localized_links_win_ties(doc_type, candidates, expected):
    assert (
        _pick_best_verified_candidate(candidates, profile=get_profile(doc_type))
        == expected
    )


@pytest.mark.parametrize("word", ["kullanimlari", "magbook", "secgu"])
def test_patterns_do_not_match_inside_other_words(word):
    assert _get_url_priority(
        f"https://x.com/{word}", get_profile("terms")
    ) >= _get_url_priority("https://x.com/kullanim-kosullari", get_profile("terms"))


@pytest.mark.parametrize(
    ("base", "href", "expected"),
    [
        # n11.com redirects to its own address with ":443".
        ("https://www.n11.com:443/", "/genel/gizlilik-politikasi", "https://www.n11.com/genel/gizlilik-politikasi"),
        ("http://x.com:80/", "/privacy", "http://x.com/privacy"),
        ("https://[::1]:443/", "/privacy", "https://[::1]/privacy"),
        # Other ports are part of the address.
        ("https://x.com:8443/", "/privacy", "https://x.com:8443/privacy"),
        ("http://x.com:443/", "/privacy", "http://x.com:443/privacy"),
    ],
)
def test_links_drop_the_default_port(base, href, expected):
    page = f'<a href="{href}">Privacy Policy</a>'
    links = discovery._collect_link_candidates(page, base, profile=get_profile("privacy"))
    assert [url for url, _ in links] == [expected]


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        # linkedin.com and microsoft.com tag their footer links.
        ("/legal/privacy-policy?trk=footer", "https://x.com/legal/privacy-policy"),
        ("/privacy?icid=DSM_Footer_Company_Privacy", "https://x.com/privacy"),
        ("/privacy?utm_source=a&lang=en&fbclid=b#top", "https://x.com/privacy?lang=en#top"),
        # Parameters that pick the page stay, spelled as they were.
        ("/p?id=12%20b&utm=x", "https://x.com/p?id=12%20b&utm=x"),
    ],
)
def test_links_drop_tracking_parameters(href, expected):
    page = f'<a href="{href}">Privacy Policy</a>'
    links = discovery._collect_link_candidates(page, "https://x.com/", profile=get_profile("privacy"))
    assert [url for url, _ in links] == [expected]


@pytest.mark.parametrize(
    ("url", "live", "expected"),
    [
        ("https://x.com/ru/privacy/policy.html", True, "https://x.com/privacy/policy.html"),
        ("https://x.com/ar_eg/policies/privacy-policy/", True, "https://x.com/policies/privacy-policy/"),
        ("https://x.com/pt-BR/legal/terms", True, "https://x.com/legal/terms"),
        # No page without the prefix: the localized one stays.
        ("https://x.com/ru/privacy/policy.html", False, "https://x.com/ru/privacy/policy.html"),
        # Not a locale, or nothing after it.
        ("https://x.com/legal/privacy", True, "https://x.com/legal/privacy"),
        ("https://x.com/ru/", True, "https://x.com/ru/"),
    ],
)
def test_sitemap_picks_prefer_the_default_locale(monkeypatch, url, live, expected):
    monkeypatch.setattr(discovery, "_head_ok", lambda u, **kw: live)
    assert discovery._default_locale(url) == expected


def test_an_unreadable_hub_named_for_the_other_document_falls_back_to_common_paths(monkeypatch):
    # dropbox.com links "/terms" as "Privacy & terms", then throttles the request for it.
    monkeypatch.setattr(discovery, "_http_get", lambda url, **kw: None)
    monkeypatch.setattr(discovery, "_head_ok", lambda url, **kw: url == "https://x.com/privacy")
    got = discovery._past_hub("https://x.com/terms", "privacy & terms", get_profile("privacy"), "https://x.com/")
    assert got == "https://x.com/privacy"
    # A hub that names neither document stays the pick.
    assert discovery._past_hub("https://x.com/legal", "legal", get_profile("privacy"), "https://x.com/") == "https://x.com/legal"


def test_a_hub_labeled_with_both_documents_is_followed(monkeypatch):
    # whatsapp.com links its "/legal/" hub as "Terms & Privacy Policy".
    hub = '<p>Legal</p><a href="/legal/privacy-policy">Privacy Policy</a>'
    monkeypatch.setattr(
        discovery,
        "_http_get",
        lambda url, **kw: SimpleNamespace(text=hub, url=url, content=hub.encode()) if url == "https://x.com/legal/" else None,
    )
    monkeypatch.setattr(discovery, "_response_text", lambda resp: "Legal")
    monkeypatch.setattr(discovery, "_head_ok", lambda url, **kw: True)
    got = discovery._past_hub("https://x.com/legal/", "terms & privacy policy", get_profile("privacy"), "https://x.com/")
    assert got == "https://x.com/legal/privacy-policy"
    # A label naming only this document is still enough on its own.
    assert discovery._past_hub("https://x.com/legal/", "privacy policy", get_profile("privacy"), "https://x.com/") == "https://x.com/legal/"


def test_a_hub_in_the_visitors_language_leads_to_the_default_copy(monkeypatch):
    # spotify.com's privacy hub, served in Turkish, links "/tr-tr/legal/privacy-policy/".
    hub = '<a href="/tr-tr/legal/privacy-policy/">Gizlilik Politikası</a>'
    monkeypatch.setattr(
        discovery,
        "_http_get",
        lambda url, **kw: SimpleNamespace(text=hub, url="https://x.com/tr-tr/privacy-hub", content=hub.encode()),
    )
    monkeypatch.setattr(discovery, "_response_text", lambda resp: "Gizlilik")
    monkeypatch.setattr(discovery, "_head_ok", lambda url, **kw: True)
    assert discovery._past_hub("https://x.com/privacy", "", get_profile("privacy"), "https://x.com/") == "https://x.com/legal/privacy-policy/"


@pytest.mark.parametrize(
    ("policy_text", "expected"),
    [
        # mailchimp.com's /legal/ hub links "Privacy" to Intuit's statement, which names Mailchimp.
        ("Intuit Global Privacy Statement. This applies to Mailchimp and our other offerings.", "https://www.parent.com/privacy/statement"),
        # A reCAPTCHA notice's "Privacy Policy" leads to a policy that never names the site.
        ("Google Privacy Policy. When you use our services you trust us with your information.", "https://shop.com/legal/"),
    ],
)
def test_a_hub_leads_to_the_parent_company_policy_that_names_the_site(monkeypatch, policy_text, expected):
    hub = '<a href="/legal/terms/">Terms</a><a href="https://www.parent.com/privacy/statement">Privacy</a>'
    pages = {"https://shop.com/legal/": hub, "https://www.parent.com/privacy/statement": "policy"}
    monkeypatch.setattr(
        discovery,
        "_http_get",
        lambda url, **kw: SimpleNamespace(text=pages[url], url=url, content=b"") if url in pages else None,
    )
    texts = {"policy": policy_text.replace("Mailchimp", "Shop")}
    monkeypatch.setattr(discovery, "_response_text", lambda resp: texts.get(resp.text, "Legal"))
    monkeypatch.setattr(discovery, "_head_ok", lambda url, **kw: True)
    assert discovery._past_hub("https://shop.com/legal/", "legal", get_profile("privacy"), "https://shop.com/") == expected
