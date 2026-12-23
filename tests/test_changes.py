"""Change tracking between runs (network and LLM stubbed)."""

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
    assert diff_texts(V1, V1.replace(". ", ".\n")) == {"added": [], "removed": [], "added_count": 0, "removed_count": 0}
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
