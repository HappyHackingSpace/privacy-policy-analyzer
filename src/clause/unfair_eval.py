"""Score named-clause detection on LexGLUE UNFAIR-ToS, the CLAUDETTE sentence labels.

Sentences go to the model in groups through the same terms prompt and quote check as a
real analysis. Each verified clause quote marks the sentences it was taken from with
that clause's CLAUDETTE label, so the scores measure the shipped pipeline, not a
separate classifier. The dataset is downloaded at run time and never bundled.
"""

import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import click
import requests

from clause.analysis import analyze_chunk_json
from clause.cache import default_cache_dir
from clause.clauses import drop_denials
from clause.evidence import _ELLIPSIS, normalize, verify_evidence

__all__ = ["LABELS", "CLAUSE_LABEL", "detokenize", "evaluate", "label_sentences", "load_split", "score"]

# Must follow the dataset's ClassLabel order: rows carry label indexes.
LABELS: tuple[str, ...] = (
    "Limitation of liability",
    "Unilateral termination",
    "Unilateral change",
    "Content removal",
    "Contract by using",
    "Choice of law",
    "Jurisdiction",
    "Arbitration",
)

# CLAUDETTE marks every unilateral change clause, with or without notice, so both of our
# change clauses predict it. Clauses with no CLAUDETTE counterpart predict nothing.
CLAUSE_LABEL: dict[str, str] = {
    "limits_liability": "Limitation of liability",
    "terminate_without_reason": "Unilateral termination",
    "changes_without_notice": "Unilateral change",
    "notice_before_changes": "Unilateral change",
    "removes_content_without_reason": "Content removal",
    "agreement_by_use": "Contract by using",
    "foreign_governing_law": "Choice of law",
    "distant_court": "Jurisdiction",
    "binding_arbitration": "Arbitration",
}

_ROWS_API = "https://datasets-server.huggingface.co/rows"
_DATASET = {"dataset": "coastalcph/lex_glue", "config": "unfair_tos"}
_PAGE = 100
# The dataset is Penn Treebank tokenized ("services , you ( or our ..."). Models quote it
# the way it would read on the page, so the text is joined back before scoring;
# otherwise a correctly copied quote fails verification.
_DETOKENIZE = (
    (re.compile(r"``\s*|\s*''"), '"'),
    (re.compile(r"`\s*"), "'"),
    # A spaced apostrophe not starting a word closes a quote or ends a plural possessive.
    (re.compile(r"\s+'(?!\w)"), "'"),
    (re.compile(r"\s+(n't|'s|'re|'ve|'ll|'d|'m)\b", re.I), r"\1"),
    (re.compile(r"\s+([,.;:!?)\]}%])"), r"\1"),
    (re.compile(r"([(\[{$])\s+"), r"\1"),
)


def detokenize(text: str) -> str:
    """Undo the dataset's tokenization: ``"do n't ( see below ) ."`` -> ``"don't (see below)."``."""
    for pattern, repl in _DETOKENIZE:
        text = pattern.sub(repl, text)
    return text.strip()


ATTRIBUTION = "Data: LexGLUE UNFAIR-ToS (Chalkidis et al., 2022), from the CLAUDETTE corpus (Lippi et al., 2019)."


def load_split(split: str, *, cache_dir: Path | None = None, get: Callable[..., Any] = requests.get) -> list[dict[str, Any]]:
    """``[{"text", "labels": [label names]}]`` for one split, detokenized; the raw rows are cached."""
    path = (cache_dir or default_cache_dir()) / f"unfair_tos_{split}.json"
    if path.exists():
        rows: list[dict[str, Any]] = json.loads(path.read_text())
    else:
        rows = _download(split, get)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows))
    # Empty rows carry no clause and would only pad the sentence count.
    return [{"text": t, "labels": r["labels"]} for r in rows if (t := detokenize(r["text"]))]


def _download(split: str, get: Callable[..., Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    offset, total = 0, None
    while total is None or offset < total:
        resp = get(_ROWS_API, params={**_DATASET, "split": split, "offset": offset, "length": _PAGE}, timeout=30)
        resp.raise_for_status()
        page = resp.json()
        total = page["num_rows_total"]
        rows += [{"text": r["row"]["text"].strip(), "labels": [LABELS[i] for i in r["row"]["labels"]]} for r in page["rows"]]
        offset += _PAGE
    return rows


def label_sentences(
    sentences: list[str], verified_clauses: dict[str, list[str]], labels: dict[str, str] = CLAUSE_LABEL
) -> list[list[str]]:
    """Labels per sentence from verified quotes: CLAUDETTE ones by default, via ``labels`` (key -> label).

    A quote labels every sentence it overlaps in the joined text, so a quote that runs
    across a sentence boundary labels both. An ellipsis quote labels the sentences of
    each in-order run of its fragments, as the quote check matches them. A quote that
    occurs several times (a sentence repeated in the terms) labels every occurrence.
    """
    spans, doc, pos = [], [], 0
    for sentence in sentences:
        n = normalize(sentence)
        spans.append((pos, pos + len(n)))
        if n:
            # Matches normalize("\n".join(sentences)): empty rows leave no extra space.
            doc.append(n)
            pos += len(n) + 1
    joined = " ".join(doc)
    predicted: list[set[str]] = [set() for _ in sentences]
    for key, quotes in verified_clauses.items():
        label = labels.get(key)
        if not label:
            continue
        for quote in quotes:
            for lo, hi in _matches(_fragments(quote), joined):
                for i, (s_lo, s_hi) in enumerate(spans):
                    if s_lo < s_hi and lo < s_hi and hi > s_lo:
                        predicted[i].add(label)
    return [sorted(p) for p in predicted]


def _fragments(quote: str) -> list[str]:
    # Same splitting as is_verbatim, so every part of a verified quote is found again.
    q = normalize(quote).strip("\"' ")
    return [f for f in (part.strip(" .,;:") for part in _ELLIPSIS.split(q)) if f]


def _matches(fragments: list[str], text: str) -> list[tuple[int, int]]:
    """Spans of each in-order run of ``fragments`` in ``text``, one run per start of the first."""
    if not fragments:
        return []
    spans: list[tuple[int, int]] = []
    start = text.find(fragments[0])
    while start >= 0:
        run, pos = [(start, start + len(fragments[0]))], start + len(fragments[0])
        for frag in fragments[1:]:
            at = text.find(frag, pos)
            if at < 0:
                run = []
                break
            run.append((at, at + len(frag)))
            pos = at + len(frag)
        spans += run
        start = text.find(fragments[0], start + 1)
    return spans


def score(
    gold: Iterable[Iterable[str]], predicted: Iterable[Iterable[str]], labels: Iterable[str] = LABELS
) -> dict[str, Any]:
    """Per-label precision, recall and F1, with micro and macro F1 over ``labels`` (the eight CLAUDETTE ones)."""
    labels = tuple(labels)
    counts = {label: {"tp": 0, "fp": 0, "fn": 0} for label in labels}
    for g, p in zip(gold, predicted, strict=True):
        g, p = set(g), set(p)
        for label in labels:
            c = counts[label]
            c["tp"] += label in g and label in p
            c["fp"] += label not in g and label in p
            c["fn"] += label in g and label not in p

    def prf(tp: int, fp: int, fn: int) -> dict[str, float]:
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        return {"precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3)}

    per_label = {label: {**prf(**c), "support": c["tp"] + c["fn"]} for label, c in counts.items()}
    total = {k: sum(c[k] for c in counts.values()) for k in ("tp", "fp", "fn")}
    # A label with no gold sentence and no prediction has no defined F1; counting it as 0
    # would punish a perfect run on a small --limit sample.
    defined = [label for label, c in counts.items() if any(c.values())]
    return {
        "micro_f1": prf(**total)["f1"],
        "macro_f1": round(sum(per_label[label]["f1"] for label in defined) / len(defined), 3) if defined else 0.0,
        "macro_labels": len(defined),
        "per_label": per_label,
    }


def evaluate(
    rows: list[dict[str, Any]],
    model: str,
    *,
    group_size: int = 20,
    progress_file: Path | None = None,
    retries: int = 3,
    analyze_fn: Callable[..., dict[str, Any] | None] | None = None,
    on_group: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Run the model over ``rows`` in groups and score its verified clause quotes.

    With ``progress_file``, each finished group is appended as one JSON line and reused
    on the next run, so an interrupted evaluation resumes without paying twice. A stored
    group is reused only for the same model and the same sentences (so another split,
    limit or group size runs afresh), and failed groups are retried.
    """
    analyze_fn = analyze_fn or analyze_chunk_json
    groups = [rows[i : i + group_size] for i in range(0, len(rows), group_size)]
    keys = [_group_key(model, [r["text"] for r in g]) for g in groups]
    stored: dict[str, dict[str, Any]] = {}
    if progress_file and progress_file.exists():
        for line in progress_file.read_text().splitlines():
            if line.strip():
                entry = json.loads(line)
                if not entry.get("failed"):
                    stored[entry.get("key", "")] = entry
    results: list[dict[str, Any]] = []
    for index, (group, key) in enumerate(zip(groups, keys, strict=True)):
        entry = stored.get(key)
        if entry is None:
            entry = {"key": key, **_run_group([r["text"] for r in group], model, retries, analyze_fn)}
            if progress_file:
                with progress_file.open("a") as fh:
                    fh.write(json.dumps(entry) + "\n")
        results.append(entry)
        if on_group:
            on_group(index + 1, len(groups))
    predicted = [labels for entry in results for labels in entry["predicted"]]
    report = score((r["labels"] for r in rows), predicted)
    report.update(
        model=model,
        sentences=len(rows),
        groups=len(groups),
        failed_groups=sum(1 for e in results if e["failed"]),
        verified_quotes=sum(e["verified"] for e in results),
        rejected_quotes=sum(e["rejected"] for e in results),
        attribution=ATTRIBUTION,
    )
    return report


def _group_key(model: str, sentences: list[str]) -> str:
    return hashlib.sha256("\n".join([model, *sentences]).encode()).hexdigest()


def _run_group(sentences: list[str], model: str, retries: int, analyze_fn) -> dict[str, Any]:
    document = "\n".join(sentences)
    reply = None
    for attempt in range(retries):
        try:
            reply = analyze_fn(document, model, "terms")
            break
        except Exception:  # noqa: BLE001 - network and provider errors vary; retry, then count the group failed
            if attempt + 1 < retries:
                time.sleep(2**attempt)
    if not isinstance(reply, dict):
        return {"failed": True, "verified": 0, "rejected": 0, "predicted": [[] for _ in sentences]}
    checked = verify_evidence(reply, document, "clauses")
    # Scored as the analysis reports clauses: a denial is not evidence.
    verified = drop_denials(checked["verified"])
    return {
        "failed": False,
        "verified": sum(map(len, verified.values())),
        "rejected": sum(map(len, checked["rejected"].values())),
        "predicted": label_sentences(sentences, verified),
    }


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--split", type=click.Choice(["test", "validation"]), default="test", show_default=True)
@click.option("--limit", type=click.IntRange(min=1), default=None, help="Score only the first N sentences.")
@click.option("--group-size", type=click.IntRange(min=1), default=20, show_default=True, help="Sentences per model call.")
@click.option("--model", default=None, help="LLM model name (default: $OPENAI_MODEL or gpt-4o).")
@click.option(
    "--progress",
    "progress_file",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="JSON lines file of finished groups; rerun with the same file to resume.",
)
@click.option("--json", "as_json", is_flag=True, help="Print only the JSON result.")
def main(split: str, limit: int | None, group_size: int, model: str | None, progress_file: Path | None, as_json: bool) -> None:
    """Score named-clause detection on LexGLUE UNFAIR-ToS (CLAUDETTE labels)."""
    model = model or os.getenv("OPENAI_MODEL", "gpt-4o")
    rows = load_split(split)[:limit]

    def show(done: int, total: int) -> None:
        if not as_json:
            click.echo(f"\r{done}/{total} groups", nl=False, err=True)

    report = evaluate(rows, model, group_size=group_size, progress_file=progress_file, on_group=show)
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return
    click.echo("", err=True)
    for label, m in report["per_label"].items():
        click.echo(f"{label:<24} P {m['precision']:.2f}  R {m['recall']:.2f}  F1 {m['f1']:.2f}  (n={m['support']})")
    click.echo(
        f"\n{report['sentences']} sentences: micro-F1 {report['micro_f1']:.3f}, macro-F1 {report['macro_f1']:.3f} "
        f"({report['model']}); quotes verified {report['verified_quotes']}, not found in the text {report['rejected_quotes']}, "
        f"failed groups {report['failed_groups']}"
    )
    click.echo(ATTRIBUTION)
