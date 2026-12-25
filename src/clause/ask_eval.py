"""Score ``clause ask`` on PrivacyQA, questions about mobile app privacy policies.

Each question goes through the same passage selection, answer prompt and quote check as
``clause ask``. Verified quotes mark the policy sentences they come from as the answer's
evidence, scored against each expert annotator's relevant sentences: the per-question F1 is
the best match over annotators, averaged over questions, as in the PrivacyQA paper. The data
(MIT licensed) is downloaded at run time and never bundled.
"""

import csv
import hashlib
import io
import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import click
import requests

from clause.analysis import ReplyTruncatedError
from clause.cache import default_cache_dir
from clause.questions import answer_from_text
from clause.unfair_eval import label_sentences

__all__ = ["evaluate", "load_questions", "question_f1"]

DATA_URL = "https://raw.githubusercontent.com/AbhilashaRavichander/PrivacyQA_EMNLP/master/data/policy_test_data.csv"
ATTRIBUTION = "Data: PrivacyQA (Ravichander et al., EMNLP 2019), MIT license."
_ANNOTATORS = tuple(f"Ann{i}" for i in range(1, 7))
_CUT_OFF: dict[str, Any] = {}


def load_questions(
    *, cache_dir: Path | None = None, get: Callable[..., Any] = requests.get
) -> list[dict[str, Any]]:
    """``[{"id", "policy", "question", "sentences", "gold": [[relevant sentence indexes] per annotator]}]``.

    The 22 MB test file repeats every policy sentence for every question; only one copy of
    each policy is kept, in one cached file.
    """
    path = (cache_dir or default_cache_dir()) / "privacyqa_test.json"
    if path.exists():
        try:
            return _expand(json.loads(path.read_text()))
        except (ValueError, KeyError):
            pass  # A damaged cache is downloaded again.
    resp = get(DATA_URL, timeout=120)
    resp.raise_for_status()
    compact = _parse(resp.content.decode("utf-8"))
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".json.part")
    partial.write_text(json.dumps(compact))
    partial.replace(path)
    return _expand(compact)


def _parse(tsv: str) -> dict[str, Any]:
    csv.field_size_limit(1 << 24)
    segments: dict[str, dict[int, str]] = {}
    questions: dict[str, dict[str, Any]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t"):
        qid, policy = row["QueryID"], row["DocID"]
        index = int(row["SentID"].rsplit("_", 1)[1])
        entry = questions.setdefault(
            qid,
            {
                "id": qid,
                "policy": policy,
                "question": row["Query"].strip(),
                "labels": {},
            },
        )
        segments.setdefault(policy, {})[index] = " ".join(row["Segment"].split())
        for annotator in _ANNOTATORS:
            label = row.get(annotator, "None")
            # "None": this annotator did not label this question.
            if label != "None":
                marked = entry["labels"].setdefault(annotator, [])
                if label == "Relevant":
                    marked.append(index)
    # Gold marks are sentence indexes, so a policy's sentences go in index order, gaps kept empty.
    policies = {
        p: [s.get(i, "") for i in range(max(s) + 1)] for p, s in segments.items()
    }
    return {
        "policies": policies,
        "questions": [
            {
                "id": q["id"],
                "policy": q["policy"],
                "question": q["question"],
                "gold": list(q["labels"].values()),
            }
            for q in questions.values()
        ],
    }


def _expand(compact: dict[str, Any]) -> list[dict[str, Any]]:
    policies = compact["policies"]
    return [{**q, "sentences": policies[q["policy"]]} for q in compact["questions"]]


def question_f1(predicted: set[int], gold: list[list[int]]) -> float:
    """Best sentence-level F1 over the annotators; an empty answer matches an annotator who marked none."""

    def f1(reference: set[int]) -> float:
        if not predicted and not reference:
            return 1.0
        overlap = len(predicted & reference)
        if not overlap:
            return 0.0
        precision, recall = overlap / len(predicted), overlap / len(reference)
        return 2 * precision * recall / (precision + recall)

    return max((f1(set(g)) for g in gold), default=0.0)


def _answer(text: str, question: str, model: str) -> dict[str, Any] | None:
    try:
        return answer_from_text(text, question, model)
    except ReplyTruncatedError:
        # The same prompt would hit the same reply limit again: fail without retrying.
        return _CUT_OFF
    except Exception:  # noqa: BLE001 - provider errors vary; retried, then the question counts as failed
        return None


def evaluate(
    questions: list[dict[str, Any]],
    model: str,
    *,
    progress_file: Path | None = None,
    retries: int = 3,
    answer: Callable[[str, str, str], dict[str, Any] | None] | None = None,
    on_question: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Ask each question and score its verified quotes as sentence evidence.

    With ``progress_file``, each answered question is appended as one JSON line and reused
    on the next run for the same model, question and policy, so an interrupted run resumes
    without paying twice. Failed questions are retried and score as an empty answer.
    """
    answer = answer or _answer
    stored: dict[str, dict[str, Any]] = {}
    if progress_file and progress_file.exists():
        for line in progress_file.read_text().splitlines():
            if line.strip() and not (entry := json.loads(line)).get("failed"):
                stored[entry["key"]] = entry
    scores: list[float] = []
    answered = failed = answered_unanswerable = unanswerable = rejected = 0
    for index, q in enumerate(questions):
        text = "\n".join(q["sentences"])
        key = hashlib.sha256(
            "\n".join([model, q["question"], text]).encode()
        ).hexdigest()
        entry = stored.get(key)
        if entry is None:
            entry = {"key": key, **_ask(text, q, model, retries, answer)}
            if progress_file:
                with progress_file.open("a") as fh:
                    fh.write(json.dumps(entry) + "\n")
        predicted = set(entry["sentences"])
        scores.append(question_f1(predicted, q["gold"]))
        answered += bool(predicted)
        failed += entry["failed"]
        rejected += entry["rejected"]
        # No annotator found an answer: saying "not in the policy" is the right reply.
        if not any(q["gold"]):
            unanswerable += 1
            answered_unanswerable += bool(predicted)
        if on_question:
            on_question(index + 1, len(questions))
    return {
        "f1": round(sum(scores) / len(scores), 3) if scores else 0.0,
        "model": model,
        "questions": len(questions),
        "answered": answered,
        "unanswerable": unanswerable,
        "answered_unanswerable": answered_unanswerable,
        "failed_questions": failed,
        "rejected_quotes": rejected,
        "attribution": ATTRIBUTION,
    }


def _ask(
    text: str, q: dict[str, Any], model: str, retries: int, answer
) -> dict[str, Any]:
    reply = None
    for attempt in range(retries):
        reply = answer(text, q["question"], model)
        if reply is not None:
            break
        if attempt + 1 < retries:
            time.sleep(2**attempt)
    if reply is None or reply is _CUT_OFF:
        return {"failed": True, "rejected": 0, "sentences": []}
    quotes = reply["quotes"] if reply.get("found") else []
    marked = label_sentences(q["sentences"], {"answer": quotes}, {"answer": "evidence"})
    return {
        "failed": False,
        "rejected": reply.get("rejected_quotes", 0),
        "sentences": [i for i, labels in enumerate(marked) if labels],
    }


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.option(
    "--limit",
    type=click.IntRange(min=1),
    default=None,
    help="Score only the first N questions.",
)
@click.option(
    "--model", default=None, help="LLM model name (default: $OPENAI_MODEL or gpt-4o)."
)
@click.option(
    "--progress",
    "progress_file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="JSON lines file of answered questions; rerun with the same file to resume.",
)
@click.option("--json", "as_json", is_flag=True, help="Print only the JSON result.")
def main(
    limit: int | None, model: str | None, progress_file: Path | None, as_json: bool
) -> None:
    """Score `clause ask` on the PrivacyQA test questions."""
    model = model or os.getenv("OPENAI_MODEL", "gpt-4o")
    questions = load_questions()[:limit]

    def show(done: int, total: int) -> None:
        if not as_json:
            click.echo(f"\r{done}/{total} questions", nl=False, err=True)

    report = evaluate(questions, model, progress_file=progress_file, on_question=show)
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return
    click.echo("", err=True)
    click.echo(
        f"{report['questions']} questions: evidence F1 {report['f1']:.3f} ({report['model']}); answered "
        f"{report['answered']}, of which {report['answered_unanswerable']} of the {report['unanswerable']} no annotator "
        f"could answer; quotes not found in the text {report['rejected_quotes']}, failed questions {report['failed_questions']}"
    )
    click.echo(ATTRIBUTION)
