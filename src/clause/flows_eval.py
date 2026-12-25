"""Score data-practice extraction (``--flows``) on OPP-115, the annotated privacy policy corpus.

Each policy goes through the same extraction, quote check and cut-off salvage as a real
analysis. The scores are per policy: which kinds of data it says it collects, which it says
it shares with third parties, and for what purposes, against what at least two of the
corpus's three annotators marked. The corpus is downloaded at run time and never bundled:
its annotations are for research, teaching and scholarship only.
"""

import csv
import html
import io
import json
import os
import re
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import click
import requests

from clause.analysis import ReplyTruncatedError, complete_json
from clause.cache import AnalysisCache, default_cache_dir
from clause.flows import extract_flows, salvage_reply
from clause.unfair_eval import score

__all__ = [
    "DATA_TYPES",
    "PURPOSES",
    "evaluate",
    "gold_labels",
    "load_corpus",
    "policy_text",
]

CORPUS_URL = "https://usableprivacy.org/static/data/OPP-115_v1_0.zip"
ATTRIBUTION = (
    "Data: OPP-115 (Wilson et al., ACL 2016), Usable Privacy Policy Project, for research, "
    "teaching and scholarship only."
)
_CONSOLIDATED = "OPP-115/consolidation/threshold-0.75-overlap-similarity/"
_POLICIES = "OPP-115/sanitized_policies/"
_COLLECTION, _SHARING = "First Party Collection/Use", "Third Party Sharing/Collection"
# Two of the three annotators, the usual agreement bar for this corpus.
_AGREEMENT = 2

# OPP-115 "Personal Information Type" values with a counterpart in clause.flows.DATA. Generic,
# Other, Unspecified, User profile, Social media and Survey data have none and are not scored.
DATA_TYPES: dict[str, str] = {
    "Contact": "contact",
    "Personal identifier": "identifiers",
    "Cookies and tracking elements": "device",
    "IP address and device IDs": "device",
    "Computer information": "device",
    "User online activities": "activity",
    "Location": "location",
    "Financial": "financial",
    "Health": "health",
    "Demographic": "demographic",
}
# OPP-115 "Purpose" values (their case varies between categories) to clause.flows.PURPOSES.
PURPOSES: dict[str, str] = {
    "basic service/feature": "service",
    "additional service/feature": "service",
    "service operation and security": "security",
    "analytics/research": "analytics",
    "personalization/customization": "personalization",
    "advertising": "advertising",
    "marketing": "marketing",
    "legal requirement": "legal",
}
_DATA_LABELS = tuple(dict.fromkeys(DATA_TYPES.values()))
_PURPOSE_LABELS = tuple(dict.fromkeys(PURPOSES.values()))
_TAGS = re.compile(r"<[^>]+>")


def policy_text(raw: str) -> str:
    """Plain text of a sanitized OPP-115 policy: ``|||`` separates segments, ``<br>`` lines."""
    text = re.sub(r"<br\s*/?>", "\n", raw.replace("|||", "\n\n"), flags=re.IGNORECASE)
    lines = (
        " ".join(line.split())
        for line in html.unescape(_TAGS.sub(" ", text)).splitlines()
    )
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def gold_labels(rows: Iterable[list[str]]) -> dict[str, set[str]]:
    """``{"collected", "shared", "purposes"}`` label sets that at least two annotators agree on.

    ``rows`` are one policy's consolidated annotation rows (annotator id in column 2,
    category in 5, attribute JSON in 6). "Does Not" annotations deny a practice and count
    for nothing. Shared kinds also count as collected.
    """
    votes: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        category, annotator = row[5], row[2]
        if category not in (_COLLECTION, _SHARING):
            continue
        attributes = json.loads(row[6])
        if (attributes.get("Does/Does Not") or {}).get("value") == "Does Not":
            continue
        kind = DATA_TYPES.get(
            (attributes.get("Personal Information Type") or {}).get("value", "")
        )
        if kind:
            votes.setdefault(
                ("collected" if category == _COLLECTION else "shared", kind), set()
            ).add(annotator)
        purpose = PURPOSES.get(
            (attributes.get("Purpose") or {}).get("value", "").lower()
        )
        if purpose:
            votes.setdefault(("purposes", purpose), set()).add(annotator)
    gold: dict[str, set[str]] = {"collected": set(), "shared": set(), "purposes": set()}
    for (task, label), annotators in votes.items():
        if len(annotators) >= _AGREEMENT:
            gold[task].add(label)
    # Data a service shares it also holds; predictions count every practice's data as collected.
    gold["collected"] |= gold["shared"]
    return gold


def load_corpus(
    *, cache_dir: Path | None = None, get: Callable[..., Any] = requests.get
) -> list[dict[str, Any]]:
    """``[{"policy", "text", "gold": {task: [labels]}}]`` for the 115 policies, in file order.

    The 100 MB archive is read once; only the texts and gold labels are kept, as one cached file.
    """
    path = (cache_dir or default_cache_dir()) / "opp115.json"
    if path.exists():
        try:
            return json.loads(path.read_text())
        except ValueError:
            pass  # A damaged cache is rebuilt from the archive.
    resp = get(CORPUS_URL, timeout=120)
    resp.raise_for_status()
    policies = []
    with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
        names = set(archive.namelist())
        for name in sorted(
            n for n in names if n.startswith(_POLICIES) and n.endswith(".html")
        ):
            policy = name[len(_POLICIES) : -len(".html")]
            labels = f"{_CONSOLIDATED}{policy}.csv"
            if labels not in names:
                continue
            rows = csv.reader(io.StringIO(archive.read(labels).decode("utf-8")))
            gold = gold_labels(rows)
            policies.append(
                {
                    "policy": policy,
                    "text": policy_text(archive.read(name).decode("utf-8")),
                    "gold": {task: sorted(labels) for task, labels in gold.items()},
                }
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    # Written aside and moved into place, so an interrupted run never leaves a half file behind.
    partial = path.with_suffix(".json.part")
    partial.write_text(json.dumps(policies))
    partial.replace(path)
    return policies


def _complete(system: str, user: str, model: str) -> dict[str, Any] | None:
    try:
        return complete_json(system, user, model)
    except ReplyTruncatedError as exc:
        # As in analyze: a reply cut off at the limit still gives its completed practices.
        return salvage_reply(exc.partial)
    except Exception:  # noqa: BLE001 - provider errors vary; the policy counts as failed, the run goes on
        return None


def predicted_labels(flows: dict[str, Any]) -> dict[str, set[str]]:
    """The same label sets, from one policy's ``extract_flows`` result."""
    practices = flows.get("practices") or []
    return {
        "collected": {d for p in practices for d in p["data"] if d in _DATA_LABELS},
        "shared": {
            d
            for p in practices
            if p["recipients"]
            for d in p["data"]
            if d in _DATA_LABELS
        },
        "purposes": {
            u for p in practices for u in p["purposes"] if u in _PURPOSE_LABELS
        },
    }


def evaluate(
    policies: list[dict[str, Any]],
    model: str,
    *,
    cache: AnalysisCache | None = None,
    complete: Callable[[str, str, str], dict[str, Any] | None] | None = None,
    on_policy: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Run the extraction on each policy and score the three label sets.

    With ``cache``, replies are stored per policy part as in an analysis, so an interrupted
    run resumes without paying twice. A policy whose extraction failed counts as predicting
    nothing, and is counted in ``failed_policies``; one read only in part (a failed or cut-off
    part, or too long) is counted in ``incomplete_policies``, since its misses may be the gaps.
    """
    complete = complete or _complete
    predicted: list[dict[str, set[str]]] = []
    failed = incomplete = verified = rejected = 0
    for index, policy in enumerate(policies):
        flows = extract_flows(policy["text"], model, complete, cache)
        failed += flows["status"] == "failed"
        incomplete += flows["status"] != "failed" and bool(
            flows.get("failed_parts")
            or flows.get("cut_parts")
            or flows.get("truncated")
        )
        verified += flows["verified"]
        rejected += flows["rejected"]
        predicted.append(predicted_labels(flows))
        if on_policy:
            on_policy(index + 1, len(policies))
    labels = {
        "collected": _DATA_LABELS,
        "shared": _DATA_LABELS,
        "purposes": _PURPOSE_LABELS,
    }
    return {
        **{
            task: score(
                (p["gold"][task] for p in policies),
                (q[task] for q in predicted),
                labels[task],
            )
            for task in labels
        },
        "model": model,
        "policies": len(policies),
        "failed_policies": failed,
        "incomplete_policies": incomplete,
        "verified_practices": verified,
        "rejected_practices": rejected,
        "attribution": ATTRIBUTION,
    }


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.option(
    "--limit",
    type=click.IntRange(min=1),
    default=None,
    help="Score only the first N policies.",
)
@click.option(
    "--model", default=None, help="LLM model name (default: $OPENAI_MODEL or gpt-4o)."
)
@click.option(
    "--cache-dir",
    type=click.Path(file_okay=False),
    default=None,
    help="Cache directory: holds the corpus and the replies, so a rerun resumes where it stopped.",
)
@click.option("--json", "as_json", is_flag=True, help="Print only the JSON result.")
def main(
    limit: int | None, model: str | None, cache_dir: str | None, as_json: bool
) -> None:
    """Score data-practice extraction (--flows) on the OPP-115 privacy policy corpus."""
    model = model or os.getenv("OPENAI_MODEL", "gpt-4o")
    with AnalysisCache(cache_dir) as cache:
        policies = load_corpus(cache_dir=cache.directory)[:limit]

        def show(done: int, total: int) -> None:
            if not as_json:
                click.echo(f"\r{done}/{total} policies", nl=False, err=True)

        report = evaluate(policies, model, cache=cache, on_policy=show)
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return
    click.echo("", err=True)
    titles = {
        "collected": "Kinds of data collected",
        "shared": "Kinds of data shared with third parties",
        "purposes": "Purposes",
    }
    for task, title in titles.items():
        result = report[task]
        click.echo(
            f"{title}: micro-F1 {result['micro_f1']:.3f}, macro-F1 {result['macro_f1']:.3f}"
        )
        for label, m in result["per_label"].items():
            click.echo(
                f"  {label:<16} P {m['precision']:.2f}  R {m['recall']:.2f}  F1 {m['f1']:.2f}  (n={m['support']})"
            )
    click.echo(
        f"\n{report['policies']} policies ({report['model']}); practices verified {report['verified_practices']}, "
        f"not found in the text {report['rejected_practices']}, failed policies {report['failed_policies']}, "
        f"read only in part {report['incomplete_policies']}"
    )
    click.echo(ATTRIBUTION)
