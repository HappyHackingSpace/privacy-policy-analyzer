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

from privacy_policy_analyzer.evidence import _MIN_FRAGMENT, is_verbatim, normalize
from privacy_policy_analyzer.fetching import fetch_policy_text
from privacy_policy_analyzer.tosdr import _ATTRIBUTION, _get_json, _Unavailable, lookup_tosdr

__all__ = ["audit_points", "main"]

_SERVICE_API = "https://api.tosdr.org/service/v3/?id={id}"
_POINT_API = "https://api.tosdr.org/point/v1/?id={id}"
_POINT_EDIT = "https://edit.tosdr.org/points/{id}"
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
    for point in service.get("points") or []:
        if not isinstance(point, dict) or point.get("status") != "approved":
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
        "attribution": _ATTRIBUTION,
    }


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
def main(site: str, as_csv: bool) -> None:
    """List the ToS;DR points of SITE whose quotes are no longer in the live document."""
    report = audit_points(site)
    if "error" in report:
        click.echo(json.dumps(report), err=True)
        raise SystemExit(1)
    click.echo(_to_csv(report) if as_csv else json.dumps(report, ensure_ascii=False, indent=2), nl=not as_csv)


if __name__ == "__main__":
    main()
