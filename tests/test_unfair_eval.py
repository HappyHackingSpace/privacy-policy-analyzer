"""UNFAIR-ToS evaluation (dataset and model stubbed)."""

import json

from click.testing import CliRunner

from clause import unfair_eval
from clause.clauses import CLAUSES
from clause.unfair_eval import CLAUSE_LABEL, LABELS, detokenize, evaluate, label_sentences, load_split, score

ROWS = [
    {"text": "we may terminate your account at any time for any reason .", "labels": ["Unilateral termination"]},
    {"text": "these terms are governed by the laws of california .", "labels": ["Choice of law"]},
    {"text": "welcome to our service .", "labels": []},
]


def test_every_mapped_clause_exists_and_every_label_is_reachable():
    assert set(CLAUSE_LABEL) <= set(CLAUSES["terms"])
    assert set(CLAUSE_LABEL.values()) == set(LABELS)


def test_a_quote_labels_the_sentences_it_comes_from():
    sentences = [r["text"] for r in ROWS]
    verified = {
        "terminate_without_reason": ["terminate your account at any time"],
        "foreign_governing_law": ["governed by the laws of california . welcome to our service"],
        "trains_ai_on_user_content": ["welcome to our service"],
    }
    assert label_sentences(sentences, verified) == [["Unilateral termination"], ["Choice of law"], ["Choice of law"]]


def test_an_ellipsis_quote_labels_each_sentence_a_fragment_is_in():
    sentences = [r["text"] for r in ROWS]
    verified = {"binding_arbitration": ["terminate your account at any time ... governed by the laws"]}
    assert label_sentences(sentences, verified) == [["Arbitration"], ["Arbitration"], []]


def test_score_reports_per_label_and_micro_macro_f1():
    gold = [["Arbitration"], ["Arbitration"], [], ["Jurisdiction"]]
    predicted = [["Arbitration"], [], ["Arbitration"], ["Jurisdiction"]]
    out = score(gold, predicted)
    assert out["per_label"]["Arbitration"] == {"precision": 0.5, "recall": 0.5, "f1": 0.5, "support": 2}
    assert out["per_label"]["Jurisdiction"]["f1"] == 1.0
    assert out["micro_f1"] == round(2 * (2 / 3) * (2 / 3) / (4 / 3), 3)
    assert out["macro_f1"] == round(1.5 / 2, 3)


def _reply(clauses):
    return lambda document, model, doc_type: {"clauses": clauses}


def test_evaluate_scores_only_verified_quotes():
    reply = _reply({"terminate_without_reason": "terminate your account at any time", "distant_court": "courts of delaware"})
    out = evaluate(ROWS, "m", group_size=3, analyze_fn=reply)
    assert out["per_label"]["Unilateral termination"]["f1"] == 1.0
    assert out["per_label"]["Choice of law"]["recall"] == 0.0
    assert (out["verified_quotes"], out["rejected_quotes"], out["failed_groups"]) == (1, 1, 0)


def test_evaluate_resumes_from_the_progress_file(tmp_path):
    progress = tmp_path / "p.jsonl"
    calls = []

    def stub(document, model, doc_type):
        calls.append(document)
        return {"clauses": {}}

    evaluate(ROWS, "m", group_size=2, progress_file=progress, analyze_fn=stub)
    assert len(calls) == 2 and len(progress.read_text().splitlines()) == 2
    evaluate(ROWS, "m", group_size=2, progress_file=progress, analyze_fn=stub)
    assert len(calls) == 2
    evaluate(ROWS, "other-model", group_size=2, progress_file=progress, analyze_fn=stub)
    assert len(calls) == 4


def test_resume_retries_failed_groups(tmp_path, monkeypatch):
    monkeypatch.setattr(unfair_eval.time, "sleep", lambda s: None)
    progress = tmp_path / "p.jsonl"

    def down(document, model, doc_type):
        raise RuntimeError("provider down")

    assert evaluate(ROWS, "m", group_size=3, progress_file=progress, analyze_fn=down)["failed_groups"] == 1
    up = _reply({"terminate_without_reason": "terminate your account at any time"})
    out = evaluate(ROWS, "m", group_size=3, progress_file=progress, analyze_fn=up)
    assert out["failed_groups"] == 0 and out["per_label"]["Unilateral termination"]["f1"] == 1.0


def test_progress_from_another_split_or_limit_is_not_reused(tmp_path):
    progress = tmp_path / "p.jsonl"
    invented = lambda document, model, doc_type: {"clauses": {"distant_court": "nowhere to be found in here"}}  # noqa: E731
    nothing = lambda document, model, doc_type: {"clauses": {}}  # noqa: E731
    evaluate(ROWS[:2], "m", group_size=3, progress_file=progress, analyze_fn=invented)
    out = evaluate(ROWS, "m", group_size=3, progress_file=progress, analyze_fn=nothing)
    assert (out["sentences"], out["rejected_quotes"]) == (3, 0)
    other = [{"text": "a sentence from another split.", "labels": []}]
    assert evaluate(other, "m", group_size=3, progress_file=progress, analyze_fn=nothing)["rejected_quotes"] == 0


def test_an_ellipsis_quote_only_labels_its_in_order_run():
    sentences = ["we may terminate your account at any time.", "we may update this page.", "we may send you emails."]
    verified = {"terminate_without_reason": ["we may ... terminate your account"]}
    assert label_sentences(sentences, verified) == [["Unilateral termination"], [], []]


def test_empty_rows_do_not_shift_quote_positions():
    sentences = ["we may terminate your account.", "", "for any reason at all."]
    verified = {"terminate_without_reason": ["terminate your account. for any reason"]}
    assert label_sentences(sentences, verified) == [["Unilateral termination"], [], ["Unilateral termination"]]


def test_macro_f1_skips_labels_with_no_gold_and_no_predictions():
    gold = [["Arbitration"], [], []]
    out = score(gold, gold)
    assert (out["micro_f1"], out["macro_f1"], out["macro_labels"]) == (1.0, 1.0, 1)
    assert score([[]], [[]])["macro_f1"] == 0.0


def test_a_group_that_keeps_failing_counts_as_failed(monkeypatch):
    monkeypatch.setattr(unfair_eval.time, "sleep", lambda s: None)

    def boom(document, model, doc_type):
        raise RuntimeError("provider down")

    out = evaluate(ROWS, "m", group_size=3, analyze_fn=boom)
    assert out["failed_groups"] == 1 and out["micro_f1"] == 0.0


class _Resp:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def test_load_split_pages_through_the_api_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(unfair_eval, "_PAGE", 2)
    pages = []

    def get(url, params, timeout):
        pages.append(params["offset"])
        rows = [{"row": {"text": "a .\n", "labels": [7]}}, {"row": {"text": "b .", "labels": []}}, {"row": {"text": "c .", "labels": [0, 6]}}]
        return _Resp({"num_rows_total": 3, "rows": rows[params["offset"] : params["offset"] + 2]})

    rows = load_split("test", cache_dir=tmp_path, get=get)
    assert pages == [0, 2]
    assert rows == [
        {"text": "a.", "labels": ["Arbitration"]},
        {"text": "b.", "labels": []},
        {"text": "c.", "labels": ["Limitation of liability", "Jurisdiction"]},
    ]
    assert load_split("test", cache_dir=tmp_path, get=None) == rows


def test_cli_prints_json(monkeypatch):
    monkeypatch.setattr(unfair_eval, "load_split", lambda split: ROWS)
    monkeypatch.setattr(unfair_eval, "analyze_chunk_json", _reply({"agreement_by_use": "welcome to our service"}))
    result = CliRunner().invoke(unfair_eval.main, ["--json", "--model", "m"])
    assert result.exit_code == 0, result.output
    out = json.loads(result.output)
    assert out["sentences"] == 3 and out["failed_groups"] == 0
    assert out["per_label"]["Contract by using"]["precision"] == 0.0


def test_detokenize_restores_page_text():
    raw = "academia , inc. ( `` academia.edu '' ) do n't charge you ; it 's free ( see below ) ."
    assert detokenize(raw) == 'academia, inc. ("academia.edu") don\'t charge you; it\'s free (see below).'
    assert detokenize("the ` services ' are users ' content .") == "the 'services' are users' content."
