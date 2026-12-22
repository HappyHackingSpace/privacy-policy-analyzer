"""Change tracking between runs (network and LLM stubbed)."""

import pytest

import privacy_policy_analyzer as ppa
from privacy_policy_analyzer import AnalysisCache, analysis
from privacy_policy_analyzer.changes import diff_texts, split_sentences

V1 = "We collect your email address. We keep data for 30 days.\n\nYou can delete your account at any time."
V2 = "We collect your email address.  We keep data for 2 years.\n\nYou can delete your account at any time. We may sell data to partners."


def test_split_sentences_normalizes_and_splits_list_items():
    text = "First sentence.  Second one!\nStill second? Third.\n\n- item one\n- item two"
    assert split_sentences(text) == [
        "First sentence.",
        "Second one!",
        "Still second?",
        "Third.",
        "- item one",
        "- item two",
    ]


def test_diff_ignores_rewrapping_and_reports_real_edits():
    assert diff_texts(V1, V1.replace(". ", ".\n")) == {"minor": False, "added": [], "removed": [], "added_count": 0, "removed_count": 0}
    d = diff_texts(V1, V2)
    assert d["removed"] == ["We keep data for 30 days."]
    assert d["added"] == ["We keep data for 2 years.", "We may sell data to partners."]


def test_diff_caps_listed_sentences_but_not_counts():
    new = " ".join(f"New sentence number {i}." for i in range(80))
    d = diff_texts("", new)
    assert len(d["added"]) == 50 and d["added_count"] == 80


def _stub(monkeypatch, text):
    monkeypatch.setattr(analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", url))
    monkeypatch.setattr(analysis, "fetch_policy_text", lambda url, prefer="auto": text)
    monkeypatch.setattr(
        analysis,
        "analyze_chunk_json",
        lambda chunk, model, doc_type: {"scores": {k: 7 for k in ppa.SCORING_WEIGHTS}, "rationales": {}},
    )


def test_analyze_reports_changes_between_runs(monkeypatch, tmp_path):
    with AnalysisCache(tmp_path) as cache:
        _stub(monkeypatch, V1)
        first = analysis.analyze("https://example.com", model="m", cache=cache)
        assert first.changes is None
        assert "changes" not in first.to_dict()

        same = analysis.analyze("https://example.com", model="m", cache=cache)
        assert same.changes["changed"] is False

        _stub(monkeypatch, V2)
        changed = analysis.analyze("https://example.com", model="m", cache=cache)

    c = changed.changes
    assert c["changed"] is True
    assert c["previous_sha256"] == first.content_sha256 != changed.content_sha256
    assert c["previous_grade"] == first.grade
    assert c["previous_overall_score"] == first.overall_score
    assert c["added"] == ["We keep data for 2 years.", "We may sell data to partners."]
    summary = changed.to_dict(report="summary")["changes"]
    assert summary["added_count"] == 2 and "added" not in summary
    assert changed.to_dict(report="detailed")["changes"]["removed"] == ["We keep data for 30 days."]


def test_no_change_tracking_without_cache(monkeypatch):
    _stub(monkeypatch, V1)
    assert analysis.analyze("https://example.com", model="m").changes is None


def test_cli_prints_change_summary(monkeypatch, tmp_path):
    from click.testing import CliRunner

    from privacy_policy_analyzer.cli import main

    args = ["https://example.com", "--model", "m", "--cache-dir", str(tmp_path)]
    _stub(monkeypatch, V1)
    assert CliRunner().invoke(main, args).exit_code == 0
    again = CliRunner().invoke(main, args)
    assert "Unchanged since" in again.stderr
    _stub(monkeypatch, V2)
    changed = CliRunner().invoke(main, args)
    assert changed.exit_code == 0, changed.output
    assert "+2 / -1 sentences" in changed.stderr


def test_only_a_changed_date_line_is_minor():
    base = "We keep data for 30 days. Last updated: March 1, 2026. Contact us."
    for new in ("Last updated: April 2, 2026.", "Last updated: 2026-04-02.", "Last updated: 2 April 2026."):
        assert diff_texts(base, base.replace("Last updated: March 1, 2026.", new))["minor"], new
    assert diff_texts("Effective date: 1 March 2026\n\nWe sell data.", "Effective date: 2 April 2026\n\nWe sell data.")["minor"]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Dates inside a sentence carry meaning: hiding these would hide real policy changes.
        ("We keep your data until December 31, 2026. Hi.", "We keep your data until December 31, 2036. Hi."),
        ("Starting March 1, 2027, we will train AI on your content. Hi.", "Starting January 1, 2026, we will train AI on your content. Hi."),
        ("You can opt out until 31/12/2026. Hi.", "You can opt out until 01/01/2026. Hi."),
        ("See section 2.1.10 for details. Hi.", "See section 4.3.12 for details. Hi."),
        ("Alpha one. Beta two. Gamma three.", "Beta two. Gamma three. Alpha one."),
        ("We keep data for 30 days. Hi.", "We keep data for 90 days. Hi."),
        ("Last updated: March 1, 2026.", "Last updated: March 1, 2026. We sell data."),
    ],
)
def test_other_changes_are_never_minor(old, new):
    assert not diff_texts(old, new)["minor"]
