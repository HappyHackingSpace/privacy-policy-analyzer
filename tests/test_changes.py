"""Change tracking between runs (network and LLM stubbed)."""

import pytest

import clause
from clause import AnalysisCache, analysis
from clause.changes import diff_texts, split_sentences
from clause.clauses import CLAUSES

V1 = "We collect your email address. We keep data for 30 days.\n\nYou can delete your account at any time."
V2 = "We collect your email address.  We keep data for 2 years.\n\nYou can delete your account at any time. We may sell data to partners."
# V2 without the deletion sentence: the deletion clause really goes away.
V3 = "We collect your email address.  We keep data for 2 years.\n\nWe may sell data to partners."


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
    assert diff_texts(V1, V1.replace(". ", ".\n")) == {"minor": True, "added": [], "removed": [], "added_count": 0, "removed_count": 0}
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
        lambda chunk, model, doc_type, laws=None: {"scores": {k: 7 for k in clause.SCORING_WEIGHTS}, "rationales": {}},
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

    from clause.cli import main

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
        # Policies in other scripts: no [a-z] words must not mean "only a date changed".
        ("我们不出售您的数据。", "我们出售您的数据。"),
        ("Мы не продаём ваши данные.", "Мы продаём ваши данные."),
        ("Price list:\n\n$5\n\nHi.", "Price list:\n\n$500\n\nHi."),
    ],
)
def test_other_changes_are_never_minor(old, new):
    assert not diff_texts(old, new)["minor"]


def _stub_clauses(monkeypatch, text, clauses):
    _stub(monkeypatch, text)
    monkeypatch.setattr(
        analysis,
        "analyze_chunk_json",
        lambda chunk, model, doc_type, laws=None: {
            "scores": {k: 7 for k in clause.SCORING_WEIGHTS},
            "rationales": {},
            "clauses": clauses,
        },
    )


def test_changes_name_clauses_that_appeared_or_went_away(monkeypatch, tmp_path):
    with AnalysisCache(tmp_path) as cache:
        _stub_clauses(monkeypatch, V1, {"account_and_data_deletion": "You can delete your account at any time"})
        analysis.analyze("https://example.com", model="m", cache=cache)
        _stub_clauses(monkeypatch, V3, {"sells_personal_data": "We may sell data to partners"})
        changed = analysis.analyze("https://example.com", model="m", cache=cache)

    c = changed.changes
    assert c["clauses_added"] == [
        {"key": "sells_personal_data", "label": "Sells your personal data", "polarity": "blocker", "evidence": "We may sell data to partners"}
    ]
    assert c["clauses_removed"] == [{"key": "account_and_data_deletion", "label": "Lets you delete your data", "polarity": "good"}]
    assert changed.to_dict(report="summary")["changes"]["clauses_added"][0]["key"] == "sells_personal_data"


def test_snapshots_from_before_clause_tracking_report_no_clause_changes(monkeypatch, tmp_path):
    with AnalysisCache(tmp_path) as cache:
        cache.set_snapshot("https://example.com/privacy", "privacy", {"sha256": "old", "text": V1, "seen_at": "2026-01-01"})
        _stub_clauses(monkeypatch, V2, {"sells_personal_data": "We may sell data to partners"})
        changed = analysis.analyze("https://example.com", model="m", cache=cache)
    assert changed.changes["changed"] is True
    assert "clauses_added" not in changed.changes and "clauses_removed" not in changed.changes


def test_a_clause_new_to_the_catalog_is_not_reported_as_added(monkeypatch, tmp_path):
    with AnalysisCache(tmp_path) as cache:
        catalog = [k for k in CLAUSES["privacy"] if k != "sells_personal_data"]
        snapshot = {"sha256": "old", "text": V1, "seen_at": "2026-01-01", "clauses": [], "clause_catalog": catalog, "model": "m"}
        cache.set_snapshot("https://example.com/privacy", "privacy", snapshot)
        _stub_clauses(monkeypatch, V2, {"sells_personal_data": "We may sell data to partners"})
        changed = analysis.analyze("https://example.com", model="m", cache=cache)
    assert changed.changes["clauses_added"] == [] and changed.changes["clauses_removed"] == []


def test_a_different_model_reports_no_clause_changes(monkeypatch, tmp_path):
    with AnalysisCache(tmp_path) as cache:
        _stub_clauses(monkeypatch, V1, {"account_and_data_deletion": "You can delete your account at any time"})
        analysis.analyze("https://example.com", model="m", cache=cache)
        _stub_clauses(monkeypatch, V2, {"sells_personal_data": "We may sell data to partners"})
        changed = analysis.analyze("https://example.com", model="other", cache=cache)
    assert changed.changes["changed"] is True and "clauses_added" not in changed.changes


def test_cli_names_clause_changes(monkeypatch, tmp_path):
    from click.testing import CliRunner

    from clause.cli import main

    args = ["https://example.com", "--model", "m", "--cache-dir", str(tmp_path)]
    _stub_clauses(monkeypatch, V1, {"account_and_data_deletion": "You can delete your account at any time"})
    assert CliRunner().invoke(main, args).exit_code == 0
    _stub_clauses(monkeypatch, V3, {"sells_personal_data": "We may sell data to partners"})
    changed = CliRunner().invoke(main, args)
    assert "Now: Sells your personal data" in changed.stderr
    assert "No longer found: Lets you delete your data" in changed.stderr


def test_typography_and_rewrapping_alone_do_not_alert_watchers(monkeypatch, tmp_path):
    from clause.watch import change_entry

    old = "We'd love for you to read it. If you don't, fine. We keep data for 30 days."
    new = "We’d love for you to read it.\nIf you don’t, fine.  We keep data for 30 days."
    assert diff_texts(old, new)["added_count"] == 0
    with AnalysisCache(tmp_path) as cache:
        _stub(monkeypatch, old)
        analysis.analyze("https://example.com", model="m", cache=cache)
        _stub(monkeypatch, new)
        result = analysis.analyze("https://example.com", model="m", cache=cache)
    assert result.changes["changed"] is True and result.changes["minor"] is True
    assert change_entry("example.com", result.to_dict(report="detailed")) is None


def test_a_clause_missed_in_one_run_is_not_reported_as_a_change(monkeypatch, tmp_path):
    deletion = {"account_and_data_deletion": "You can delete your account at any time"}
    with AnalysisCache(tmp_path) as cache:
        _stub_clauses(monkeypatch, V1, deletion)
        analysis.analyze("https://example.com", model="m", cache=cache)
        # V2 still says it, but this run misses the deletion clause and finds nothing else.
        _stub_clauses(monkeypatch, V2, {})
        missed = analysis.analyze("https://example.com", model="m", cache=cache)
    assert missed.changes["clauses_removed"] == []
    with AnalysisCache(tmp_path / "b") as cache:
        _stub_clauses(monkeypatch, V1, {})
        analysis.analyze("https://example.com", model="m", cache=cache)
        # The first run missed it; V2 states it in a sentence V1 already had.
        _stub_clauses(monkeypatch, V2, deletion)
        found = analysis.analyze("https://example.com", model="m", cache=cache)
    assert found.changes["clauses_added"] == []


def test_snapshots_without_clause_quotes_still_report_removals(monkeypatch, tmp_path):
    with AnalysisCache(tmp_path) as cache:
        snapshot = {
            "sha256": "old",
            "text": V1,
            "seen_at": "2026-01-01",
            "clauses": ["account_and_data_deletion"],
            "clause_catalog": list(CLAUSES["privacy"]),
            "model": "m",
        }
        cache.set_snapshot("https://example.com/privacy", "privacy", snapshot)
        _stub_clauses(monkeypatch, V2, {})
        changed = analysis.analyze("https://example.com", model="m", cache=cache)
    assert [c["key"] for c in changed.changes["clauses_removed"]] == ["account_and_data_deletion"]
