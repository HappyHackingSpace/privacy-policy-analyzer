"""Scoring `clause ask` on PrivacyQA (data and model stubbed)."""

from click.testing import CliRunner

from clause import ask_eval

HEADER = "Folder\tDocID\tQueryID\tSentID\tSplit\tQuery\tSegment\tAny_Relevant\tAnn1\tAnn2\tAnn3\tAnn4\tAnn5\tAnn6"
SENTENCES = [
    "We collect your email.",
    "We never sell your data.",
    "Contact us  at help@example.com.",
]


def _tsv():
    labels = {
        "q0": [
            ("Relevant", "Relevant", "None"),
            ("Irrelevant", "Relevant", "None"),
            ("Irrelevant", "Irrelevant", "None"),
        ],
        "q1": [("Irrelevant", "Irrelevant", "Irrelevant")] * 3,
    }
    questions = {"q0": "Do you collect my email?", "q1": "Do you use blockchain?"}
    rows = [HEADER]
    for q, marks in labels.items():
        for i, (sentence, (a1, a2, a3)) in enumerate(
            zip(SENTENCES, marks, strict=True)
        ):
            rows.append(
                f"f\tApp _1\tApp _1_{q}\tApp _1_{q}_{i}\ttest\t{questions[q]}\t{sentence}\tx\t{a1}\t{a2}\t{a3}\tNone\tNone\tNone"
            )
    return "\n".join(rows)


class _Response:
    content = _tsv().encode()

    def raise_for_status(self):
        pass


def test_loader_keeps_one_copy_of_each_policy_and_each_annotators_marks(tmp_path):
    gets = []
    questions = ask_eval.load_questions(
        cache_dir=tmp_path, get=lambda url, timeout: gets.append(url) or _Response()
    )
    again = ask_eval.load_questions(
        cache_dir=tmp_path, get=lambda url, timeout: gets.append(url) or _Response()
    )
    assert questions == again and gets == [ask_eval.DATA_URL]
    first, second = questions
    assert first["sentences"] == [
        "We collect your email.",
        "We never sell your data.",
        "Contact us at help@example.com.",
    ]
    # Ann3 labeled nothing for q0, so only two annotators count; all three marked none for q1.
    assert first["gold"] == [[0], [0, 1]] and second["gold"] == [[], [], []]


def test_a_damaged_cache_is_downloaded_again(tmp_path):
    (tmp_path / "privacyqa_test.json").write_text('{"policies": ')
    assert (
        len(
            ask_eval.load_questions(
                cache_dir=tmp_path, get=lambda url, timeout: _Response()
            )
        )
        == 2
    )


def test_question_f1_takes_the_best_annotator_and_rewards_an_empty_answer_to_none():
    assert ask_eval.question_f1({0}, [[0], [0, 1]]) == 1.0
    assert round(ask_eval.question_f1({1, 2}, [[0], [0, 1]]), 3) == 0.5
    assert ask_eval.question_f1(set(), [[], [3]]) == 1.0
    assert (
        ask_eval.question_f1(set(), [[3]]) == 0.0
        and ask_eval.question_f1({3}, []) == 0.0
    )


def test_evaluate_marks_quoted_sentences_and_resumes(tmp_path):
    questions = ask_eval.load_questions(
        cache_dir=tmp_path, get=lambda url, timeout: _Response()
    )
    calls = []

    def answer(text, question, model):
        calls.append(question)
        if "blockchain" in question:
            # Claims an answer with a quote: a wrong answer to a question nobody could answer.
            return {
                "found": True,
                "quotes": ["We never sell your data."],
                "rejected_quotes": 1,
            }
        return {
            "found": True,
            "quotes": ["We collect your email."],
            "rejected_quotes": 0,
        }

    progress = tmp_path / "progress.jsonl"
    report = ask_eval.evaluate(questions, "m", progress_file=progress, answer=answer)
    again = ask_eval.evaluate(questions, "m", progress_file=progress, answer=answer)
    assert report["f1"] == 0.5  # 1.0 for q0, 0.0 for q1
    assert (
        report["answered"] == 2
        and report["unanswerable"] == 1
        and report["answered_unanswerable"] == 1
    )
    assert report["rejected_quotes"] == 1 and report["failed_questions"] == 0
    assert again == report and len(calls) == 2


def test_a_not_found_answer_marks_nothing_and_failures_are_retried(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(ask_eval.time, "sleep", lambda s: None)
    questions = ask_eval.load_questions(
        cache_dir=tmp_path, get=lambda url, timeout: _Response()
    )
    report = ask_eval.evaluate(
        questions[1:],
        "m",
        answer=lambda *a: {"found": False, "quotes": [], "rejected_quotes": 0},
    )
    assert report["f1"] == 1.0 and report["answered"] == 0
    calls = []
    report = ask_eval.evaluate(questions[:1], "m", answer=lambda *a: calls.append(1))
    assert report["failed_questions"] == 1 and report["f1"] == 0.0 and len(calls) == 3


def test_cli_prints_the_score(monkeypatch, tmp_path):
    questions = ask_eval.load_questions(
        cache_dir=tmp_path, get=lambda url, timeout: _Response()
    )
    monkeypatch.setattr(ask_eval, "load_questions", lambda: questions)
    monkeypatch.setattr(
        ask_eval,
        "_answer",
        lambda *a: {"found": False, "quotes": [], "rejected_quotes": 0},
    )
    out = CliRunner().invoke(ask_eval.main, ["--limit", "2", "--model", "m"])
    assert out.exit_code == 0, out.output
    assert (
        "2 questions: evidence F1 0.500 (m)" in out.output and "PrivacyQA" in out.output
    )


def test_a_cut_off_reply_fails_at_once(tmp_path, monkeypatch):
    questions = ask_eval.load_questions(
        cache_dir=tmp_path, get=lambda url, timeout: _Response()
    )
    calls = []

    def cut_off(*args):
        calls.append(1)
        raise ask_eval.ReplyTruncatedError("m")

    monkeypatch.setattr(ask_eval, "answer_from_text", cut_off)
    report = ask_eval.evaluate(questions[:1], "m")
    assert report["failed_questions"] == 1 and len(calls) == 1


def test_sentences_keep_their_index_when_rows_come_out_of_order(tmp_path):
    header, *rows = _tsv().split("\n")
    # One question only, so no later question's rows can fill a sentence the first pass skipped.
    shuffled = "\n".join([header, rows[1], rows[0], rows[2]])

    class Shuffled(_Response):
        content = shuffled.encode()

    (only,) = ask_eval.load_questions(
        cache_dir=tmp_path, get=lambda url, timeout: Shuffled()
    )
    assert only["sentences"] == [
        "We collect your email.",
        "We never sell your data.",
        "Contact us at help@example.com.",
    ]
    assert [sorted(marks) for marks in only["gold"]] == [[0], [0, 1]]
