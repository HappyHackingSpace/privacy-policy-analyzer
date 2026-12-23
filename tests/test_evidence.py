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
    assert agg["evidence_check"] == {"verified": 2, "rejected": 2, "rubric_echoes": 0}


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


def test_rubric_echoes_are_dropped_from_flags_and_notes(monkeypatch):
    import privacy_policy_analyzer as ppa
    from privacy_policy_analyzer import analysis

    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url, None))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": SOURCE * 5)
    monkeypatch.setattr(
        analysis,
        "analyze_chunk_json",
        lambda chunk, model, doc_type: {
            "scores": {k: 5 for k in ppa.SCORING_WEIGHTS},
            "rationales": {},
            # first two are copied from the rubric (seen from llama3.2 in practice)
            "red_flags": [
                "No actionable rights instructions or contacts.",
                "Unspecified third-party sharing; selling/sharing for targeted ads without clear choice/basis.",
                "Disputes must go to binding arbitration with a class-action waiver.",
            ],
            "notes": ["Contradictory or misleading statements vs. described practices.", "Retention is 30 days."],
        },
    )
    result = analysis.analyze("https://example.com", model="m")
    assert result.red_flags == ["Disputes must go to binding arbitration with a class-action waiver."]
    assert result.recommendations == ["Retention is 30 days."]
    assert result.aggregate["evidence_check"]["rubric_echoes"] == 3


def test_rubric_worded_flag_stands_when_a_verified_bad_score_backs_it():
    from privacy_policy_analyzer import analysis
    from privacy_policy_analyzer.prompts import build_user_prompt

    rubric = build_user_prompt("", doc_type="terms")
    flag = "Mandatory arbitration combined with a class-action waiver."
    backed = {
        "scores": {"dispute_resolution": 1, "clarity_and_readability": 8},
        "verified_evidence": {"dispute_resolution": ["You and we agree to resolve disputes by binding arbitration."]},
        "red_flags": [flag, "Auto-renewal without clear, easy cancellation."],
        "notes": [],
    }
    assert analysis._drop_rubric_echoes(backed, rubric, "terms") == 1
    assert backed["red_flags"] == [flag]

    # The same words with no bad, verified score behind them are only an echo.
    for unbacked in (
        {"scores": {"dispute_resolution": 1}, "verified_evidence": {}, "red_flags": [flag]},
        {"scores": {"dispute_resolution": 8}, "verified_evidence": {"dispute_resolution": ["Disputes go to small claims court."]}, "red_flags": [flag]},
    ):
        assert analysis._drop_rubric_echoes(unbacked, rubric, "terms") == 1
        assert unbacked["red_flags"] == []
