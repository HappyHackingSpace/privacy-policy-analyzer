"""Discovery ranks localized legal links above generic matches (verification stubbed)."""

import pytest

from privacy_policy_analyzer import discovery
from privacy_policy_analyzer.discovery import (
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
