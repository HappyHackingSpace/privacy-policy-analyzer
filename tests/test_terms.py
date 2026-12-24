"""Terms-of-service rubric, weights, and discovery (no network access needed)."""

import pytest

from clause import TERMS_SCORING_WEIGHTS, aggregate_chunk_results
from clause.discovery import (
    _collect_link_candidates,
    _is_document_like,
    _pick_best_verified_candidate,
    get_profile,
    resolve_document_url,
)
from clause.prompts import build_user_prompt

FOOTER = """
<footer>
  <a href="/about">About</a>
  <a href="/legal/privacy-policy">Privacy Policy</a>
  <a href="/legal/terms-of-service">Terms of Service</a>
  <a href="/cookies">Cookies</a>
</footer>
"""


@pytest.mark.parametrize(
    ("doc_type", "expected"),
    [
        ("privacy", "https://example.com/legal/privacy-policy"),
        ("terms", "https://example.com/legal/terms-of-service"),
    ],
)
def test_footer_link_picked_per_doc_type(doc_type, expected):
    profile = get_profile(doc_type)
    candidates = _collect_link_candidates(FOOTER, "https://example.com/", profile=profile)
    assert _pick_best_verified_candidate(candidates, profile=profile) == expected


def test_footer_link_survives_a_page_full_of_cue_words():
    # privacyguides.org: 169 links mention privacy, and the policy link sits in the footer.
    articles = "".join(f'<a href="/en/basics/privacy-{i}/">Privacy tip {i}</a>' for i in range(150))
    page = f"<main>{articles}</main><footer><a href=\"/en/privacy/\">Privacy Policy</a></footer>"
    profile = get_profile("privacy")
    candidates = _collect_link_candidates(page, "https://example.org/en/", profile=profile)
    assert len(candidates) == 100
    assert ("https://example.org/en/privacy/", "privacy policy") in candidates


def test_direct_terms_url_is_used_as_is():
    url = "https://example.com/terms-of-use"
    assert resolve_document_url(url, "terms") == (url, None)


def test_unknown_doc_type_rejected():
    with pytest.raises(ValueError):
        resolve_document_url("https://example.com", "cookies")
    with pytest.raises(ValueError):
        build_user_prompt("x", doc_type="cookies")


def test_terms_prompt_lists_every_category():
    prompt = build_user_prompt("You agree to binding arbitration.", doc_type="terms")
    assert "You agree to binding arbitration." in prompt
    for key in TERMS_SCORING_WEIGHTS:
        assert f'"{key}"' in prompt
    assert '"lawful_basis_and_purpose"' not in prompt


def test_terms_weights_sum_to_100():
    assert sum(TERMS_SCORING_WEIGHTS.values()) == 100


def test_terms_aggregation_ignores_unaddressed_categories():
    scores = {k: None for k in TERMS_SCORING_WEIGHTS}
    scores["dispute_resolution"] = 2
    agg = aggregate_chunk_results([{"scores": scores, "rationales": {}}], TERMS_SCORING_WEIGHTS)
    assert set(agg["category_scores"]) == set(TERMS_SCORING_WEIGHTS)
    assert agg["category_scores"]["dispute_resolution"]["score"] == 2.0
    assert agg["confidence"] == 0.1


@pytest.mark.parametrize(
    "url",
    [
        "https://help.netflix.com/legal/termsofuse",  # seen in the wild, no separators
        "https://example.com/terms_of_service",
        "https://example.com/termsandconditions",
        "https://example.com/terms-of-use",
    ],
)
def test_terms_patterns_accept_unhyphenated_urls(url):
    from clause.discovery import _get_url_priority

    assert _get_url_priority(url, get_profile("terms")) <= 1


def test_netflix_footer_picks_terms_of_use_over_privacy(monkeypatch):
    from clause import discovery
    from clause.discovery import _pick_best_verified_candidate

    monkeypatch.setattr(discovery, "_light_verify", lambda url: False)

    candidates = [
        ("https://help.netflix.com/legal/privacy", "privacy"),
        ("https://help.netflix.com/legal/termsofuse", "terms of use"),
        ("https://help.netflix.com/legal/notices", "legal notices"),
    ]
    assert _pick_best_verified_candidate(candidates, profile=get_profile("terms")) == "https://help.netflix.com/legal/termsofuse"


def test_unaddressed_terms_categories_do_not_count_as_zero():
    # The terms prompt asks for null on categories an excerpt does not cover.
    nulls = {k: None for k in TERMS_SCORING_WEIGHTS}
    agg = aggregate_chunk_results(
        [
            {"scores": {**nulls, "dispute_resolution": 9, "liability_and_indemnity": 9}, "rationales": {k: "not addressed" for k in nulls}},
            {"scores": {**nulls, "billing_renewal_and_refunds": 2}, "rationales": {"billing_renewal_and_refunds": "No refunds on renewal."}},
        ],
        TERMS_SCORING_WEIGHTS,
    )
    w = TERMS_SCORING_WEIGHTS
    expected = (9 * w["dispute_resolution"] + 9 * w["liability_and_indemnity"] + 2 * w["billing_renewal_and_refunds"]) / (
        w["dispute_resolution"] + w["liability_and_indemnity"] + w["billing_renewal_and_refunds"]
    )
    assert agg["overall_score"] == pytest.approx(expected * 10, abs=0.01)
    assert [k for k, _ in agg["top_risks"]] == ["billing_renewal_and_refunds", "dispute_resolution", "liability_and_indemnity"]
    assert agg["category_scores"]["changes_and_notice"] == {
        "score": None, "class": "not_addressed", "weight": w["changes_and_notice"], "rationale": "", "evidence": []
    }
    assert agg["category_scores"]["billing_renewal_and_refunds"]["rationale"] == "No refunds on renewal."


def test_wikipedia_footer_picks_the_privacy_policy_not_the_donor_policy(monkeypatch):
    from clause import discovery

    monkeypatch.setattr(discovery, "_light_verify", lambda url: False)
    base = "https://foundation.wikimedia.org/wiki/Special:MyLanguage/Policy:"
    candidates = [  # footer order on wikipedia.org
        (base + "Donor_privacy_policy?uselang=en", "donor privacy policy"),
        (base + "Terms_of_Use", "terms of use"),
        (base + "Privacy_policy", "privacy policy"),
    ]
    assert discovery._pick_best_verified_candidate(candidates, profile=get_profile("privacy")) == base + "Privacy_policy"
    assert discovery._pick_best_verified_candidate(candidates, profile=get_profile("terms")) == base + "Terms_of_Use"


@pytest.mark.parametrize("url", ["https://w.example/wiki/Policy:Privacy_policy", "https://x.example/data_protection"])
def test_privacy_patterns_accept_underscores(url):
    from clause.discovery import _get_url_priority

    profile = get_profile("privacy")
    # Ranked as a policy name, ahead of a generic "privacy" hub page.
    assert _get_url_priority(url, profile) < _get_url_priority("https://x.example/privacy", profile)


def test_the_site_own_policy_beats_a_partner_policy_link():
    # reCAPTCHA notices link Google's policy as "Privacy Policy" on many sites.
    page = '<a href="/privacy">Privacy</a><a href="https://policies.google.com/privacy-policy">Privacy Policy</a>'
    profile = get_profile("privacy")
    candidates = _collect_link_candidates(page, "https://example.org/", profile=profile)
    assert candidates[0][0] == "https://example.org/privacy"
    # A partner's link is never taken unchecked, however well its URL scores.
    only_partner = [("https://policies.google.com/privacy-policy", "privacy policy")]
    assert _pick_best_verified_candidate(only_partner, profile=profile, site="https://example.org/") is None


def test_anchor_text_counts_when_the_url_does_not_name_the_document():
    page = '<a href="/legal">Legal</a><a href="/terms">Terms</a><a href="/p/123">Privacy Policy</a>'
    profile = get_profile("privacy")
    candidates = _collect_link_candidates(page, "https://example.org/", profile=profile)
    assert candidates[0][0] == "https://example.org/p/123"


def test_a_card_that_mentions_privacy_is_not_a_policy_link():
    # github.com's homepage lists "logseq: a privacy-first, open-source platform ..." next to its footer links.
    page = (
        '<a href="/logseq/logseq">logseq / logseq a privacy-first, open-source platform for knowledge management</a>'
        '<a href="https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement">Privacy</a>'
    )
    candidates = _collect_link_candidates(page, "https://github.com/", profile=get_profile("privacy"))
    assert candidates[0][0].endswith("github-general-privacy-statement")


def test_a_cue_word_in_the_hostname_does_not_make_every_link_a_candidate():
    page = '<a href="/about">About</a><a href="/legal/privacy">x</a>'
    candidates = _collect_link_candidates(page, "https://data-protection.example/", profile=get_profile("privacy"))
    assert [url for url, _ in candidates] == ["https://data-protection.example/legal/privacy"]


def test_our_privacy_policy_beats_a_product_named_after_it():
    # termly.io links its generator and template before its own policy.
    page = (
        '<a href="/products/privacy-policy-generator/">Privacy Policy Generator</a>'
        '<a href="/resources/templates/privacy-policy-template/">Privacy Policy Template</a>'
        '<a href="/our-privacy-policy/">Our Privacy Policy</a>'
    )
    candidates = _collect_link_candidates(page, "https://termly.io/", profile=get_profile("privacy"))
    assert candidates[0][0] == "https://termly.io/our-privacy-policy/"


@pytest.mark.parametrize(
    ("label", "doc_type"),
    [("Privacy Notice", "privacy"), ("Privacy Statement", "privacy"), ("Terms & Conditions", "terms")],
)
def test_standard_policy_names_count_as_labels(label, doc_type):
    # mozilla.org links "Cookie settings" under /privacy/ before "this Privacy Notice".
    page = (
        '<a href="/en-US/privacy/websites/cookie-settings/">Cookie settings</a>'
        '<a href="/pricing-terms">Pricing terms</a>'
        f'<a href="/doc/1">{label.replace("&", "&amp;")}</a>'
    )
    candidates = _collect_link_candidates(page, "https://www.mozilla.org/", profile=get_profile(doc_type))
    assert candidates[0][0] == "https://www.mozilla.org/doc/1"


def test_eula_inside_a_word_is_not_a_terms_cue():
    profile = get_profile("terms")
    assert not _is_document_like("/things-to-do/poi/es/santa-eulalia-2.ar.html", profile)
    page = '<a href="/things-to-do/santa-eulalia">Santa Eulalia</a><a href="/eula">EULA</a>'
    candidates = _collect_link_candidates(page, "https://e.com/", profile=profile)
    assert [url for url, _ in candidates] == ["https://e.com/eula"]


def test_a_privacy_statement_url_beats_a_product_page_about_privacy():
    # zoom.com links "AI privacy and security" before its privacy statement.
    page = (
        '<a href="/en/products/ai-assistant/resources/privacy-security/">AI privacy and security</a>'
        '<a href="/en/trust/privacy/privacy-statement/">Privacy</a>'
    )
    candidates = _collect_link_candidates(page, "https://www.zoom.com/", profile=get_profile("privacy"))
    assert candidates[0][0] == "https://www.zoom.com/en/trust/privacy/privacy-statement/"
