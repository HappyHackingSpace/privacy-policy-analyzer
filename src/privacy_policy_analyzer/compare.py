"""Compare the same document type across sites: grades side by side, and which named
clauses each one contains, each backed by its verified quote.

A clause missing for a site means it was not seen in that site's analyzed text, never
that the site rules it out, so the output keeps "not seen" (None) distinct from a quote.
"""

import json
from pathlib import Path
from typing import Any

import click

from privacy_policy_analyzer.analysis import analyze
from privacy_policy_analyzer.cache import AnalysisCache
from privacy_policy_analyzer.clauses import CLAUSE_LAW, CLAUSES, POLARITIES
from privacy_policy_analyzer.discovery import DOC_TYPES
from privacy_policy_analyzer.htmlreport import render_compare_html
from privacy_policy_analyzer.models import AnalyzerError

__all__ = ["compare_reports", "main"]


def compare_reports(
    doc_type: str, reports: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Line up ``detailed`` reports (site -> report or error dict) for one document type.

    Returns:
        ``{"doc_type", "sites": [{"site", "status", "grade", "overall_score", "resolved_url"}
        or {"site", "status": "error", "reason"}], "clauses": [{"key", "label", "polarity",
        "law", "found": {site: quote or None}}]}``. Clauses seen at no site are left out;
        the rest come worst first, then in catalog order.
    """
    sites: list[dict[str, Any]] = []
    found: dict[str, dict[str, str]] = {}
    for site, report in reports.items():
        if report.get("status") == "error":
            sites.append(
                {"site": site, "status": "error", "reason": report.get("reason")}
            )
            continue
        sites.append(
            {
                "site": site,
                "status": "ok",
                "grade": report.get("grade"),
                "overall_score": report.get("overall_score"),
                "resolved_url": report.get("resolved_url"),
            }
        )
        for clause in report.get("clauses") or []:
            found.setdefault(clause["key"], {})[site] = clause["evidence"]

    catalog = CLAUSES[doc_type]
    order = list(catalog)
    keys = sorted(
        (k for k in found if k in catalog),
        key=lambda k: (-POLARITIES.index(catalog[k][0]), order.index(k)),
    )
    clauses = [
        {
            "key": k,
            "label": catalog[k][1],
            "polarity": catalog[k][0],
            "law": CLAUSE_LAW[doc_type].get(k),
            "found": {
                s["site"]: found[k].get(s["site"]) for s in sites if s["status"] == "ok"
            },
        }
        for k in keys
    ]
    return {"doc_type": doc_type, "sites": sites, "clauses": clauses}


@click.command()
@click.argument("sites", nargs=-1, required=True)
@click.option(
    "--doc-type", type=click.Choice(DOC_TYPES), default="privacy", show_default=True
)
@click.option(
    "--model", default=None, help="LLM model name (default: $OPENAI_MODEL or gpt-4o)."
)
@click.option(
    "--html",
    "html_path",
    type=click.Path(dir_okay=False),
    default=None,
    help="Also write the comparison as one HTML page.",
)
@click.option(
    "--cache-dir",
    type=click.Path(file_okay=False),
    default=None,
    help="Cache directory (reruns of unchanged documents are free).",
)
def main(
    sites: tuple[str, ...],
    doc_type: str,
    model: str | None,
    html_path: str | None,
    cache_dir: str | None,
) -> None:
    """Compare the privacy policies (or terms) of two or more SITES side by side."""
    if len(set(sites)) < 2:
        raise click.UsageError("Give at least two different sites to compare.")
    reports: dict[str, dict[str, Any]] = {}
    with AnalysisCache(cache_dir) as cache:
        for site in dict.fromkeys(sites):
            click.echo(f"Analyzing {site}...", err=True)
            try:
                reports[site] = analyze(
                    site, doc_type=doc_type, model=model, cache=cache
                ).to_dict(report="detailed")
            except AnalyzerError as exc:
                reports[site] = exc.to_dict()
    comparison = compare_reports(doc_type, reports)
    if html_path:
        Path(html_path).write_text(render_compare_html(comparison), encoding="utf-8")
    click.echo(json.dumps(comparison, ensure_ascii=False, indent=2))
    if not any(s["status"] == "ok" for s in comparison["sites"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
