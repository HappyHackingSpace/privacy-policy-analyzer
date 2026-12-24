"""How a document changed over time, from the Internet Archive's Wayback Machine.

``watch`` only sees changes from the day it starts. Most policies and terms have years
of captures in the Wayback Machine, so this lists them, extracts each capture's text
the same way a live fetch does, and keeps the captures whose sentences changed. No
model is involved, and captures never change, so their text is cached for good.
"""

import json
import os
import re
import threading
import time
from typing import Any, Callable
from urllib.parse import urlencode

import click

from clause.analysis import score_text
from clause.cache import AnalysisCache
from clause.changes import diff_texts
from clause.disclosures import DEFAULT_LAWS
from clause.evidence import is_verbatim
from clause.discovery import DOC_TYPES, resolve_document_url
from clause.models import AnalyzerError
from clause.clauses import CLAUSES
from clause.fetching import _extract_text_http, _http_fetch, _response_text, extractor_id

__all__ = ["document_history", "list_captures", "main"]

_CDX = "https://web.archive.org/cdx/search/cdx"
# "id_" serves the page as captured, without the archive's toolbar and rewritten links.
_RAW_CAPTURE = "https://web.archive.org/web/{ts}id_/{url}"
_VIEW_CAPTURE = "https://web.archive.org/web/{ts}/{url}"
# Captures not in the archive's hot cache often take over 10 seconds to start.
_ARCHIVE_TIMEOUT = 30
# The archive refuses connections from clients that go much past about 15 requests a
# minute, for minutes at a time, so requests are spaced and a refusal is retried later.
_MIN_INTERVAL = 4.0
_RETRY_DELAYS = (10.0, 30.0)
_SINCE = re.compile(r"\d{4}(-\d{2}(-\d{2})?)?")


# The archive's limit is per client address, so the spacing is shared by every history
# a process runs at once (the HTTP API and MCP server can serve several).
_pace_lock = threading.Lock()
_next_slot = float("-inf")


class _Archive:
    """Spaced requests to the archive, with retries."""

    def __init__(self, sleep: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep

    def _wait_for_slot(self) -> None:
        global _next_slot
        with _pace_lock:
            now = time.monotonic()
            slot = max(now, _next_slot)
            _next_slot = slot + _MIN_INTERVAL
        if slot > now:
            self._sleep(slot - now)

    def get(self, url: str):
        for delay in (0.0, *_RETRY_DELAYS):
            if delay:
                self._sleep(delay)
            self._wait_for_slot()
            r, status = _http_fetch(url, timeout=_ARCHIVE_TIMEOUT)
            if r is not None:
                return r
            # A 403 (site excluded) or 404 (no such capture) gives the same answer every time.
            if status is not None and status < 500 and status != 429:
                return None
        return None


def list_captures(url: str, since: str | None = None, archive: _Archive | None = None) -> list[tuple[str, str]] | None:
    """Successful captures of ``url`` as ``(timestamp, captured_url)``, oldest first.

    Captures with the same content digest are collapsed. Returns None when the archive
    cannot be reached, and an empty list when it has no capture.
    """
    params = {
        "url": url,
        "output": "json",
        "fl": "timestamp,original",
        "filter": "statuscode:200",
        "collapse": "digest",
    }
    if since:
        params["from"] = since.replace("-", "")
    r = (archive or _Archive()).get(f"{_CDX}?{urlencode(params)}")
    if r is None:
        return None
    try:
        rows = r.json()
    except ValueError:
        return None
    return [(row[0], row[1]) for row in rows[1:] if len(row) >= 2]


def _spread(captures: list[tuple[str, str]], limit: int) -> list[tuple[str, str]]:
    """At most ``limit`` captures, evenly spaced and always keeping the oldest and newest."""
    if len(captures) <= limit:
        return captures
    if limit == 1:
        return captures[-1:]
    step = (len(captures) - 1) / (limit - 1)
    return [captures[round(i * step)] for i in range(limit)]


def _capture_text(ts: str, original: str, cache: AnalysisCache | None, archive: _Archive) -> str | None:
    extractor = extractor_id()
    if cache is not None and (hit := cache.get_capture_text(ts, original, extractor)) is not None:
        return hit
    r = archive.get(_RAW_CAPTURE.format(ts=ts, url=original))
    text = _response_text(r) if r is not None else None
    if text and cache is not None:
        cache.set_capture_text(ts, original, text, extractor)
    return text


def _date(ts: str) -> str:
    return f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"


def document_history(
    url: str,
    since: str | None = None,
    limit: int = 12,
    cache: AnalysisCache | None = None,
    live: bool = True,
    on_capture: Callable[[int, int], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    doc_type: str = "privacy",
    model: str | None = None,
) -> dict[str, Any]:
    """The versions of ``url`` whose text changed, oldest first.

    Args:
        url: The document URL (no discovery here).
        since: Only captures from this year, month or day on (``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD``).
        limit: Most captures to download, spread evenly over the period.
        cache: Where capture texts are kept between runs.
        live: Also compare the newest capture with the live page.
        on_capture: Called with (done, total) after each capture, for progress output.
        sleep: How to wait between archive requests (tests pass a no-op).
        doc_type: "privacy" or "terms", for the rubric when ``model`` is given.
        model: When given, each version is also graded and its named clauses found,
            so a version reports ``grade``, ``clauses``, and against the previous graded
            version ``clauses_added`` and ``clauses_removed`` (a clause counts as added only
            if its quote is new text, and as removed only if its old quote is gone). Replies are cached by
            content hash, so only versions not seen before cost model calls.

    Returns:
        ``{"url", "captures", "checked", "readable", "versions": [...]}``, where
        ``readable`` counts the checked captures whose text could be extracted. The first version is the
        baseline; each later one carries ``changes`` (as in ``diff_texts``) against the
        previous version. Captures whose text did not change, or changed only in a date
        line, are left out. ``status`` is "unavailable" when the archive could not be reached.
    """
    archive = _Archive(sleep)
    captures = list_captures(url, since, archive)
    if captures is None:
        return {"status": "unavailable", "url": url, "captures": 0, "checked": 0, "readable": 0, "versions": []}
    picked = _spread(captures, limit)
    texts: list[str | None] = []
    for i, (ts, original) in enumerate(picked, 1):
        texts.append(_capture_text(ts, original, cache, archive))
        if on_capture:
            on_capture(i, len(picked))
    candidates: list[tuple[dict[str, Any], str | None]] = [
        (
            {
                "timestamp": ts,
                "date": _date(ts),
                "archive_url": _VIEW_CAPTURE.format(ts=ts, url=original),
            },
            text,
        )
        for (ts, original), text in zip(picked, texts)
    ]
    if live:
        candidates.append(({"timestamp": "live", "date": "live", "archive_url": None}, _extract_text_http(url)))

    versions: list[dict[str, Any]] = []
    previous: str | None = None
    graded: tuple[dict[str, str], str] | None = None
    for entry, text in candidates:
        if not text:
            continue
        if previous is None:
            versions.append(entry)
        else:
            diff = diff_texts(previous, text)
            if not (diff["added_count"] or diff["removed_count"]) or diff["minor"]:
                continue
            versions.append({**entry, "changes": diff})
        previous = text
        if model:
            graded = _grade_version(versions[-1], text, doc_type, model, cache, graded)
    return {
        "status": "ok",
        "url": url,
        "captures": len(captures),
        "checked": len(picked),
        "readable": sum(1 for text in texts if text),
        "versions": versions,
    }


def _grade_version(
    version: dict[str, Any],
    text: str,
    doc_type: str,
    model: str,
    cache: AnalysisCache | None,
    before: tuple[dict[str, str], str] | None,
) -> tuple[dict[str, str], str] | None:
    """Grade one version and compare its clauses with ``before`` (evidence by clause, text).

    Returns the state the next version compares against, or ``before`` if grading failed.
    """
    try:
        # No privacy checklists: the clauses and grade are what change over time, and a
        # shorter prompt keeps a long history cheap. Terms ignore laws; analyze uses the
        # default for them, so this shares its cache entries.
        laws = () if doc_type == "privacy" else DEFAULT_LAWS
        agg = score_text(text, doc_type=doc_type, model=model, cache=cache, laws=laws).aggregate
    except AnalyzerError as exc:
        version["grade_error"] = exc.reason
        return before
    found = {c["key"]: c for c in agg.get("clauses", [])}
    version["grade"] = agg.get("grade")
    version["clauses"] = list(found)
    evidence = {k: c.get("evidence") or "" for k, c in found.items()}
    if before is not None:
        prev_evidence, prev_text = before
        catalog = CLAUSES[doc_type]
        # A model can miss a clause in one run and find it in the next. Every clause comes
        # with a verified quote, so a clause is new only if its quote was not in the
        # previous version, and gone only if its old quote is no longer in this one.
        version["clauses_added"] = [
            {k: c[k] for k in ("key", "label", "polarity", "evidence")}
            for k, c in found.items()
            if k not in prev_evidence and not is_verbatim(evidence[k], prev_text)
        ]
        version["clauses_removed"] = [
            {"key": k, "label": catalog[k][1], "polarity": catalog[k][0]}
            for k, quote in prev_evidence.items()
            if k not in found and k in catalog and not is_verbatim(quote, text)
        ]
    return evidence, text


def _short(sentence: str, width: int = 110) -> str:
    return sentence if len(sentence) <= width else sentence[: width - 3] + "..."


@click.command()
@click.argument("url")
@click.option("--doc-type", type=click.Choice(DOC_TYPES), default="privacy", show_default=True)
@click.option("--since", help="Start date: YYYY, YYYY-MM or YYYY-MM-DD.")
@click.option(
    "--limit",
    type=click.IntRange(min=2, max=200),
    default=12,
    show_default=True,
    help="Most captures to download, spread evenly over the period.",
)
@click.option("--no-discover", is_flag=True, help="Treat URL as the document itself.")
@click.option("--no-live", is_flag=True, help="Do not compare the newest capture with the live page.")
@click.option("--json", "as_json", is_flag=True, help="Print only the JSON report.")
@click.option(
    "--clauses",
    "grade",
    is_flag=True,
    help="Also grade each version and show the named clauses that appeared or went away (uses the model).",
)
@click.option("--model", help="LLM model name for --clauses (default: $OPENAI_MODEL or gpt-4o).")
@click.option("--cache-dir", type=click.Path(file_okay=False), help="Cache directory for capture texts.")
def main(
    url: str,
    doc_type: str,
    since: str | None,
    limit: int,
    no_discover: bool,
    no_live: bool,
    as_json: bool,
    grade: bool,
    model: str | None,
    cache_dir: str | None,
) -> None:
    """Show how a site's privacy policy (or terms) changed, from Wayback Machine captures."""
    if since and not _SINCE.fullmatch(since):
        raise click.BadParameter("use YYYY, YYYY-MM or YYYY-MM-DD", param_hint="--since")
    if "://" not in url:
        url = f"https://{url}"
    doc_url = url if no_discover else resolve_document_url(url, doc_type)[0]
    with AnalysisCache(cache_dir) as cache:
        report = document_history(
            doc_url,
            since=since,
            limit=limit,
            cache=cache,
            live=not no_live,
            on_capture=None if as_json else lambda i, n: click.echo(f"  capture {i}/{n}", err=True),
            doc_type=doc_type,
            model=(model or os.getenv("OPENAI_MODEL", "gpt-4o")) if grade else None,
        )
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if report["status"] != "ok":
            raise click.ClickException("the Wayback Machine could not be reached; try again later")
        click.echo(
            f"{doc_url}: {report['captures']} captures, {report['checked']} checked, {report['readable']} readable"
        )
        if not report["versions"]:
            click.echo("No readable capture.")
        for v in report["versions"]:
            changes = v.get("changes")
            graded = f"  grade {v['grade'] or '?'}" if "grade" in v else ""
            if changes is None:
                click.echo(f"\n{v['date']}  first version checked{graded}")
            else:
                click.echo(f"\n{v['date']}  +{changes['added_count']} / -{changes['removed_count']} sentences{graded}")
            for c in v.get("clauses_added", []):
                click.secho(f"  now: {c['label']}: \"{_short(c['evidence'] or '', 90)}\"", fg="yellow")
            for c in v.get("clauses_removed", []):
                click.secho(f"  no longer found: {c['label']}", fg="yellow")
            if "grade_error" in v:
                click.echo(f"  not graded: {v['grade_error']}")
            if changes is None:
                continue
            for s in changes["added"][:3]:
                click.secho(f"  + {_short(s)}", fg="green")
            for s in changes["removed"][:3]:
                click.secho(f"  - {_short(s)}", fg="red")
            if v["archive_url"]:
                click.echo(f"  {v['archive_url']}")
    if report["status"] != "ok":
        raise SystemExit(1)
