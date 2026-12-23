"""Find ToS;DR points whose quotes no longer appear in the live document.

Services rewrite their terms, and points keep quoting text that is gone. This checks
each approved point's quote against the current document with the same verifier the
analyzer uses for model quotes, so curators get a short list to re-review. No model
is involved. A quote reported as not found may also mean the page's text could not be
fully extracted, so every finding links to the point for a human to check.
"""

import csv
import io
import json
import re
import time
from typing import Any, Callable

import click
from bs4 import BeautifulSoup

from clause.analysis import analyze
from clause.cache import AnalysisCache
from clause.discovery import DOC_TYPES
from clause.evidence import _MIN_FRAGMENT, is_verbatim, normalize
from clause.fetching import fetch_policy_text
from clause.models import AnalyzerError
from clause.tosdr import _ATTRIBUTION, _get_json, _Unavailable, lookup_tosdr

__all__ = ["TOSDR_CASES", "audit_points", "main", "suggest_points"]

_SERVICE_API = "https://api.tosdr.org/service/v3/?id={id}"
_POINT_API = "https://api.tosdr.org/point/v1/?id={id}"
_POINT_EDIT = "https://edit.tosdr.org/points/{id}"
_CASE_PAGE = "https://edit.tosdr.org/cases/{id}"

# Named clauses that say the same as a ToS;DR case. Clauses without a clear counterpart
# (selling data, indefinite retention, breach notice, broad license, auto-renewal, governing
# law, agreement by use) are left out: a loose match would send curators wrong suggestions.
TOSDR_CASES: dict[str, dict[str, int]] = {
    "privacy": {
        "shares_for_targeted_ads": 220,  # Your personal data is used to employ targeted third-party advertising
        "trains_ai_on_user_data": 504,  # ... used for automated decision-making, profiling or AI training
        "buys_data_from_third_parties": 382,  # Information is gathered about you through third parties
        "collects_biometric_data": 397,  # Your biometric data is collected
        "collects_precise_location": 373,  # Location data may be collected, used and/or shared
        "does_not_sell_data": 193,  # This service claims that your personal data is not being sold
        "account_and_data_deletion": 195,  # You can request access, correction and/or deletion of your data
    },
    "terms": {
        "trains_ai_on_user_content": 504,
        "binding_arbitration": 339,  # You are forced into binding arbitration in case of disputes
        "class_action_waiver": 117,  # You waive your right to a class action
        "changes_without_notice": 121,  # Terms may be changed any time at their discretion, without notice to you
        "terminate_without_reason": 201,  # Your account can be deleted or permanently suspended without prior notice and without a reason
        "no_refunds": 398,  # This service has a no refund policy with some exceptions
        "user_keeps_ownership": 183,  # You maintain ownership of your content
        "notice_before_changes": 122,  # The terms may be changed at any time, but you will receive notification of the changes
        "limits_liability": 293,  # The service assumes no liability for any damages the user incurs
        "removes_content_without_reason": 202,  # Specific content can be deleted without reason and may be removed without prior notice
        "distant_court": 163,  # The court of law governing the terms is in location X
    },
}
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?)])")
# The API allows 5 requests per 5 seconds (X-RateLimit-Limit / -Reset).
_PACE_SECONDS = 1.0


def _quote_text(raw: str) -> str:
    # Quotes are cut from ToS;DR's stored HTML and can carry tags ("...sold.</h4> <p>We...").
    # Tags become spaces so block ends do not glue words, but an inline tag must not leave
    # a space before punctuation ("<a>newsletter</a>, we" would read "newsletter , we").
    text = BeautifulSoup(raw, "html.parser").get_text(" ")
    return _SPACE_BEFORE_PUNCT.sub(r"\1", text).strip()


def _point_quote(point_id: Any, timeout: int, sleep: Callable[[float], None]) -> Any:
    url = _POINT_API.format(id=point_id)
    for attempt in range(2):
        sleep(_PACE_SECONDS)
        try:
            return (_get_json(url, timeout) or {}).get("quote_text")
        except _Unavailable as exc:
            if attempt or "429" not in str(exc):
                raise
            sleep(5 * _PACE_SECONDS)
    return None


def audit_points(
    url: str,
    *,
    timeout: int = 10,
    fetch_text: Callable[[str], str | None] = lambda u: fetch_policy_text(u, prefer="http"),
    sleep: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Check every approved, quoted ToS;DR point of the site's service against the live text.

    Returns:
        ``{"service", "service_url", "checked", "current", "stale": [...], "unchecked": [...],
        "attribution"}``, or ``{"error": ...}`` when the service or ToS;DR is unavailable.
    """
    sleep = sleep or time.sleep
    found = lookup_tosdr(url, timeout=timeout)
    if not found:
        return {"error": "ToS;DR has no service for this site"}
    if "error" in found:
        return {"error": found["error"]}
    try:
        service = _get_json(_SERVICE_API.format(id=found["service_id"]), timeout)
    except _Unavailable as exc:
        return {"error": f"ToS;DR is unavailable ({exc})"}
    if not isinstance(service, dict):
        return {"error": "ToS;DR is unavailable (invalid response)"}
    documents = {d.get("id"): d.get("url") for d in service.get("documents") or [] if isinstance(d, dict)}
    texts: dict[Any, str | None] = {}
    stale: list[dict[str, Any]] = []
    unchecked: list[dict[str, Any]] = []
    current = 0
    case_ids: set[int] = set()
    for point in service.get("points") or []:
        if not isinstance(point, dict):
            continue
        # Pending points count too, should the API ever list them (today it returns approved
        # points only): suggesting a case someone already proposed is noise.
        if point.get("status") != "declined" and isinstance((point.get("case") or {}).get("id"), int):
            case_ids.add(point["case"]["id"])
        if point.get("status") != "approved":
            continue
        item = {
            "point_id": point.get("id"),
            "title": (point.get("title") or "").strip(),
            "classification": (point.get("case") or {}).get("classification"),
            "edit_url": _POINT_EDIT.format(id=point.get("id")),
        }
        doc_url = documents.get(point.get("document_id"))
        if not doc_url:
            unchecked.append({**item, "reason": "no_document"})
            continue
        try:
            quote = _point_quote(point.get("id"), timeout, sleep)
        except _Unavailable:
            unchecked.append({**item, "reason": "point_unavailable"})
            continue
        quote = _quote_text(quote) if isinstance(quote, str) else ""
        if not quote:
            unchecked.append({**item, "reason": "no_quote"})
            continue
        # The verifier never accepts quotes this short (they would match almost anywhere).
        if len(normalize(quote).strip(" .,;:\"'")) < _MIN_FRAGMENT:
            unchecked.append({**item, "quote": quote, "reason": "too_short"})
            continue
        if doc_url not in texts:
            texts[doc_url] = fetch_text(doc_url)
        text = texts[doc_url]
        if not text:
            unchecked.append({**item, "document_url": doc_url, "reason": "document_unavailable"})
            continue
        if is_verbatim(quote, text):
            current += 1
        else:
            stale.append({**item, "document_url": doc_url, "quote": quote})
    return {
        "service": found["service"],
        "service_url": found["url"],
        "checked": current + len(stale),
        "current": current,
        "stale": stale,
        "unchecked": unchecked,
        "case_ids": sorted(case_ids),
        "attribution": _ATTRIBUTION,
    }


def suggest_points(case_ids: set[int] | list[int], reports: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """ToS;DR cases our verified clauses support that the service has no point for yet.

    Args:
        case_ids: Cases the service already has points for (``audit_points()["case_ids"]``).
        reports: doc_type -> detailed report with ``clauses`` and ``resolved_url``.
    """
    existing = set(case_ids)
    suggestions: list[dict[str, Any]] = []
    for doc_type, report in reports.items():
        for clause in report.get("clauses") or []:
            case_id = TOSDR_CASES.get(doc_type, {}).get(clause.get("key"))
            if case_id is None or case_id in existing:
                continue
            existing.add(case_id)
            suggestions.append(
                {
                    "case_id": case_id,
                    "case_url": _CASE_PAGE.format(id=case_id),
                    "clause": clause["key"],
                    "label": clause["label"],
                    "document_url": report.get("resolved_url"),
                    "quote": clause["evidence"],
                }
            )
    return suggestions


def _to_csv(report: dict[str, Any]) -> str:
    out = io.StringIO()
    fields = ["point_id", "title", "classification", "document_url", "quote", "edit_url"]
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(report["stale"])
    return out.getvalue()


@click.command()
@click.argument("site")
@click.option("--csv", "as_csv", is_flag=True, help="Print only the stale points as CSV, for curators.")
@click.option(
    "--suggest",
    is_flag=True,
    help="Also analyze the site's documents (uses the model) and suggest ToS;DR cases it has no point for.",
)
def main(site: str, as_csv: bool, suggest: bool) -> None:
    """List the ToS;DR points of SITE whose quotes are no longer in the live document."""
    if suggest and as_csv:
        raise click.UsageError("--csv lists stale points only; use JSON output with --suggest.")
    report = audit_points(site)
    if "error" in report:
        click.echo(json.dumps(report), err=True)
        raise SystemExit(1)
    if suggest:
        reports, errors = {}, {}
        with AnalysisCache() as cache:
            for doc_type in DOC_TYPES:
                try:
                    reports[doc_type] = analyze(site, doc_type=doc_type, fetch_method="http", cache=cache).to_dict(
                        report="detailed"
                    )
                except AnalyzerError as exc:
                    errors[doc_type] = exc.reason
        report["suggestions"] = suggest_points(report["case_ids"], reports)
        if errors:
            report["analysis_errors"] = errors
    click.echo(_to_csv(report) if as_csv else json.dumps(report, ensure_ascii=False, indent=2), nl=not as_csv)


if __name__ == "__main__":
    main()
