"""Evidence quotes must occur in the chunk they were drawn from."""

import pytest

from privacy_policy_analyzer import aggregate_chunk_results
from privacy_policy_analyzer.evidence import is_verbatim, verify_evidence

SOURCE = """We retain your personal data for as long as your account is active
and for 30 days after deletion.\u00a0You may request access at privacy@example.com.

Any dispute will be resolved by binding arbitration \u2014 you waive the right
to participate in a class action."""


@pytest.mark.parametrize(
    "quote",
    [
        "We retain your personal data for as long as your account is active",
        # whitespace, case, and line breaks differ from the source
        "we RETAIN your personal data for as long as your account is active and for 30 days after deletion.",
        # curly quotes and straight dash added by the model
        "\u201cbinding arbitration - you waive the right to participate in a class action.\u201d",
        # ellipsis skipping words, fragments in order
        "Any dispute will be resolved ... waive the right to participate in a class action",
    ],
)
def test_verbatim_quotes_match(quote):
    assert is_verbatim(quote, SOURCE)


@pytest.mark.parametrize(
    "quote",
    [
        "We sell your personal data to advertisers.",  # invented
        "We retain your data for as long as your account is active",  # paraphrased
        "class action ... Any dispute will be resolved",  # fragments out of order
        "30 days",  # too short to prove anything
        "",
    ],
)
def test_invented_or_weak_quotes_rejected(quote):
    assert not is_verbatim(quote, SOURCE)


def test_verify_evidence_splits_and_accepts_lists():
    result = {
        "evidence": {
            "retention_and_deletion": "for 30 days after deletion.",
            "dispute_resolution": ["binding arbitration", "Disputes go to small claims court."],
            "bogus": 42,
        }
    }
    checked = verify_evidence(result, SOURCE)
    assert checked["verified"] == {
        "retention_and_deletion": ["for 30 days after deletion."],
        "dispute_resolution": ["binding arbitration"],
    }
    assert checked["rejected"] == {"dispute_resolution": ["Disputes go to small claims court."]}


def test_verify_evidence_without_evidence_key():
    assert verify_evidence({}, SOURCE) == {"verified": {}, "rejected": {}}


def test_aggregate_keeps_only_verified_quotes():
    item = {
        "scores": {"retention_and_deletion": 6},
        "rationales": {},
        "verified_evidence": {"retention_and_deletion": ["for 30 days after deletion."]},
        "rejected_evidence": {"retention_and_deletion": ["We keep data forever."]},
    }
    agg = aggregate_chunk_results([item, dict(item)])
    assert agg["category_scores"]["retention_and_deletion"]["evidence"] == ["for 30 days after deletion."]
    assert agg["evidence_check"] == {"verified": 2, "rejected": 2}


def test_quote_without_list_bullets_matches_bulleted_source():
    # Real case (TikTok terms, llama3.2): the model dropped the "- " bullets when quoting.
    source = (
        "6.2 TikTok's rights\nWe can suspend or terminate your account at any time and without prior "
        "notice to you, if:\n- we believe you breach these Terms;\n- the law requires us to do so; or\n"
        "\u2022 we need to deal with a security issue."
    )
    quote = (
        "We can suspend or terminate your account at any time and without prior notice to you, if: "
        "we believe you breach these Terms; the law requires us to do so; or we need to deal with a security issue."
    )
    assert is_verbatim(quote, source)
    assert not is_verbatim("We can suspend your account if we feel like it.", source)
