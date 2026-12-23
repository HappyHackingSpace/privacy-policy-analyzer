"""Measure how often the analyzer's grade agrees with ToS;DR's reviewed grades.

ToS;DR grades a whole service from volunteer-reviewed points across its privacy
policy and terms. The benchmark analyzes both documents, merges their category
classes into one service grade with the same rules (see ``grading``), and
compares it with ToS;DR's grade. Only services ToS;DR marks as comprehensively
reviewed count: other grades rest on too few points to serve as a reference.
"""

import json
import os
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from typing import Any

import click

from privacy_policy_analyzer.analysis import analyze
from privacy_policy_analyzer.cache import AnalysisCache
from privacy_policy_analyzer.grading import letter_grade
from privacy_policy_analyzer.models import AnalysisResult, AnalyzerError
from privacy_policy_analyzer.tosdr import lookup_tosdr

__all__ = ["grade_agreement", "run_benchmark", "service_grade"]

GRADES = ("A", "B", "C", "D", "E")
_POINT_CLASSES = {"good", "neutral", "bad", "blocker"}


def grade_agreement(pairs: Iterable[tuple[str, str]]) -> dict[str, Any]:
    """Agreement between (ours, reference) letter grades.

    Returns:
        ``n``, ``exact`` and ``within_one`` (shares of pairs), ``mean_abs_error``
        (in grade steps), and ``confusion`` as ``{reference: {ours: count}}``.
        Pairs where either side is not A-E are ignored.
    """
    valid = [(o, r) for o, r in pairs if o in GRADES and r in GRADES]
    if not valid:
        return {"n": 0, "exact": None, "within_one": None, "mean_abs_error": None, "confusion": {}}
    steps = [abs(GRADES.index(o) - GRADES.index(r)) for o, r in valid]
    confusion: dict[str, Counter[str]] = defaultdict(Counter)
    for ours, ref in valid:
        confusion[ref][ours] += 1
    n = len(valid)
    return {
        "n": n,
        "exact": round(sum(s == 0 for s in steps) / n, 3),
        "within_one": round(sum(s <= 1 for s in steps) / n, 3),
        "mean_abs_error": round(sum(steps) / n, 2),
        "confusion": {ref: dict(sorted(c.items())) for ref, c in sorted(confusion.items())},
    }


def service_grade(results: Iterable[AnalysisResult]) -> str:
    """One A-E grade from the category classes of all of a service's documents."""
    classes = [
        cat.get("class")
        for result in results
        for cat in (result.aggregate.get("category_scores") or {}).values()
        if cat.get("class") in _POINT_CLASSES
    ]
    return letter_grade(classes)


def run_benchmark(
    sites: Iterable[str],
    *,
    doc_types: tuple[str, ...] = ("privacy", "terms"),
    model: str | None = None,
    cache: AnalysisCache | None = None,
    pause: float = 2.0,
    retries: int = 3,
    lookup: Callable[[str], dict[str, Any] | None] = lookup_tosdr,
    analyze_fn: Callable[..., AnalysisResult] = analyze,
    on_site: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Grade each site and compare with ToS;DR.

    The reference is looked up first, so sites without a reviewed ToS;DR grade
    cost no LLM calls. ``pause`` seconds separate ToS;DR queries and failed
    lookups back off exponentially, because api.tosdr.org rate-limits bursts.
    """
    rows: list[dict[str, Any]] = []
    for site in sites:
        url = site if "://" in site else f"https://{site}"
        row = _benchmark_site(url, doc_types, model, cache, pause, retries, lookup, analyze_fn)
        rows.append(row)
        if on_site:
            on_site(row)
        time.sleep(pause)
    graded = [(r["ours"], r["reference"]) for r in rows if r["status"] == "ok"]
    return {
        "model": model or os.getenv("OPENAI_MODEL", "gpt-4o"),
        "doc_types": list(doc_types),
        "metrics": grade_agreement(graded),
        "sites": rows,
        "attribution": "Reference grades: ToS;DR (https://tosdr.org), CC BY-SA 3.0",
    }


def _benchmark_site(url, doc_types, model, cache, pause, retries, lookup, analyze_fn) -> dict[str, Any]:
    ref = lookup(url)
    for attempt in range(retries):
        if not (ref and "error" in ref):
            break
        time.sleep(pause * 2 ** (attempt + 1))
        ref = lookup(url)
    row: dict[str, Any] = {"site": url}
    if ref and "error" in ref:
        return {**row, "status": "reference_unavailable", "detail": ref["error"]}
    if not ref:
        return {**row, "status": "not_on_tosdr"}
    row.update(service=ref.get("service"), reference=ref.get("grade"), tosdr_url=ref.get("url"))
    if not (ref.get("grade") and ref.get("comprehensively_reviewed")):
        return {**row, "status": "no_reviewed_grade"}

    results, documents = [], {}
    for doc_type in doc_types:
        try:
            result = analyze_fn(url, doc_type=doc_type, model=model, fetch_method="http", cache=cache)
        except AnalyzerError as exc:
            documents[doc_type] = {"error": exc.reason}
            continue
        results.append(result)
        documents[doc_type] = {
            "grade": result.grade,
            "overall_score": result.aggregate.get("overall_score"),
            "resolved_url": result.resolved_url,
        }
    row["documents"] = documents
    if not results:
        return {**row, "status": "analysis_failed"}
    # ToS;DR grades the whole service; a grade from only some documents is not comparable.
    status = "ok" if len(results) == len(doc_types) else "partial"
    return {**row, "status": status, "ours": service_grade(results)}


def _read_sites(lines: Iterable[str]) -> list[str]:
    return [s for line in lines if (s := line.split("#", 1)[0].strip())]


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("sites_file", type=click.File("r"))
@click.option(
    "--doc-type",
    type=click.Choice(["both", "privacy", "terms"]),
    default="both",
    show_default=True,
    help="Documents to grade; 'both' merges them into one service grade like ToS;DR.",
)
@click.option("--model", default=None, help="LLM model name (default: $OPENAI_MODEL or gpt-4o).")
@click.option("--no-cache", is_flag=True, help="Re-analyze even unchanged documents.")
@click.option("--pause", type=click.FloatRange(min=0), default=2.0, show_default=True, help="Seconds between ToS;DR queries.")
@click.option("--json", "as_json", is_flag=True, help="Print only the JSON result.")
def main(sites_file, doc_type: str, model: str | None, no_cache: bool, pause: float, as_json: bool) -> None:
    """Compare grades with ToS;DR for the sites listed in SITES_FILE (one per line, # comments)."""
    sites = _read_sites(sites_file)
    doc_types = ("privacy", "terms") if doc_type == "both" else (doc_type,)

    def show(row: dict[str, Any]) -> None:
        if not as_json:
            ours = row.get("ours", "-")
            click.echo(f"{row['site']:<40} {row['status']:<22} ours={ours} tosdr={row.get('reference') or '-'}", err=True)

    cache = None if no_cache else AnalysisCache()
    try:
        report = run_benchmark(sites, doc_types=doc_types, model=model, cache=cache, pause=pause, on_site=show)
    finally:
        if cache:
            cache.close()
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return
    m = report["metrics"]
    if not m["n"]:
        click.echo("No site had both a reviewed ToS;DR grade and an analysis.")
        return
    click.echo(
        f"\n{m['n']} sites: exact {m['exact']:.0%}, within one grade {m['within_one']:.0%}, "
        f"mean error {m['mean_abs_error']} grades ({report['model']})"
    )
    click.echo(report["attribution"])
