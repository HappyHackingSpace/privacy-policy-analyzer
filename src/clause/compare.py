"""Compare the same document type across sites: grades side by side, which named clauses
each one contains, and (with ``--flows``) what each says it does with each kind of data, each
backed by its verified quote.

A clause missing for a site means it was not seen in that site's analyzed text, never
that the site rules it out, so the output keeps "not seen" (None) distinct from a quote.
"""

import json
from pathlib import Path
from typing import Any

import click

from clause.analysis import analyze
from clause.cache import AnalysisCache
from clause.clauses import CLAUSE_LAW, CLAUSES, POLARITIES
from clause.discovery import DOC_TYPES
from clause.flows import DATA
from clause.htmlreport import render_compare_html
from clause.models import AnalyzerError
from clause.parallel import map_bounded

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

        When the reports carry ``data_flows``, each analyzed site also gets ``flows``
        (``"ok"``, ``"incomplete"`` or ``"failed"``) and the result gets ``"data": [{"key",
        "label", "found": {site: {"purposes", "recipients", "named", "quote"} or None}}]``, one
        row per kind of data any site mentions, in taxonomy order. A site whose extraction
        failed has None everywhere, which its ``flows`` status says is "not read", not "not seen".
    """
    sites: list[dict[str, Any]] = []
    found: dict[str, dict[str, str]] = {}
    data: dict[str, dict[str, dict[str, Any]]] = {}
    for site, report in reports.items():
        if report.get("status") == "error":
            sites.append(
                {"site": site, "status": "error", "reason": report.get("reason")}
            )
            continue
        entry = {
            "site": site,
            "status": "ok",
            "grade": report.get("grade"),
            "overall_score": report.get("overall_score"),
            "resolved_url": report.get("resolved_url"),
        }
        sites.append(entry)
        for clause in report.get("clauses") or []:
            found.setdefault(clause["key"], {})[site] = clause["evidence"]
        if (flows := report.get("data_flows")) is not None:
            entry["flows"] = _flows_status(flows)
            for practice in flows.get("practices") or []:
                for kind in practice.get("data") or []:
                    _merge(data.setdefault(kind, {}).setdefault(site, _empty_cell()), practice)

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
    result = {"doc_type": doc_type, "sites": sites, "clauses": clauses}
    if any("flows" in s for s in sites):
        order = list(DATA)
        result["data"] = [
            {
                "key": kind,
                "label": DATA[kind],
                "found": {s["site"]: data[kind].get(s["site"]) for s in sites if s["status"] == "ok"},
            }
            for kind in sorted((k for k in data if k in DATA), key=order.index)
        ]
    return result


def _flows_status(flows: dict[str, Any]) -> str:
    if flows.get("status") == "failed":
        return "failed"
    partial = flows.get("failed_parts") or flows.get("cut_parts") or flows.get("truncated")
    return "incomplete" if partial else "ok"


def _empty_cell() -> dict[str, Any]:
    return {"purposes": [], "recipients": [], "named": [], "quote": None}


def _merge(cell: dict[str, Any], practice: dict[str, Any]) -> None:
    """Add one practice to a site's cell; the first quote stands for the row."""
    for field in ("purposes", "recipients", "named"):
        for value in practice.get(field) or []:
            if value not in cell[field]:
                cell[field].append(value)
    if cell["quote"] is None:
        cell["quote"] = practice.get("quote")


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
@click.option("--jobs", type=click.IntRange(1, 16), default=4, show_default=True, help="Sites analyzed at once.")
@click.option(
    "--flows",
    is_flag=True,
    default=False,
    help="Also line up what data each privacy policy says it collects, why, and who gets it (one more model call per site).",
)
def main(
    sites: tuple[str, ...],
    doc_type: str,
    model: str | None,
    html_path: str | None,
    cache_dir: str | None,
    jobs: int,
    flows: bool,
) -> None:
    """Compare the privacy policies (or terms) of two or more SITES side by side."""
    if len(set(sites)) < 2:
        raise click.UsageError("Give at least two different sites to compare.")
    if flows and doc_type != "privacy":
        raise click.UsageError("--flows reads privacy policies; leave out --doc-type terms.")
    unique = list(dict.fromkeys(sites))
    with AnalysisCache(cache_dir) as cache:

        def report_for(site: str) -> dict[str, Any]:
            click.echo(f"Analyzing {site}...", err=True)
            try:
                result = analyze(site, doc_type=doc_type, model=model, cache=cache, flows=flows)
                return result.to_dict(report="detailed")
            except AnalyzerError as exc:
                return exc.to_dict()

        reports = dict(zip(unique, map_bounded(report_for, unique, jobs)))
    comparison = compare_reports(doc_type, reports)
    if html_path:
        Path(html_path).write_text(render_compare_html(comparison), encoding="utf-8")
    click.echo(json.dumps(comparison, ensure_ascii=False, indent=2))
    if not any(s["status"] == "ok" for s in comparison["sites"]):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
