"""Re-check a list of sites and announce policy changes as an Atom feed and/or a webhook.

Run it from cron: each run analyzes every site with the cache on, so unchanged
documents cost no LLM calls, and only documents whose text changed since the
previous run produce an entry.

    clause watch sites.txt --feed changes.xml --webhook https://hooks.example.com/clause
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

import click
import requests

from clause.analysis import analyze
from clause.cache import AnalysisCache
from clause.discovery import DOC_TYPES
from clause.models import AnalyzerError
from clause.parallel import map_bounded
from clause.stores import label_lines, parse_store_url, store_label

__all__ = ["change_entry", "render_atom", "watch_sites"]

# Enough history for a feed reader that polls daily; older entries fall off.
MAX_FEED_ENTRIES = 100
OUTBOX_NAME = "watch-webhook-outbox.json"
# Characters XML 1.0 forbids; ElementTree escapes markup but writes these through.
_XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _xml_safe(text: str) -> str:
    return _XML_INVALID.sub("", text)


_LISTED = 5


def change_entry(site: str, result_dict: dict[str, Any], *, include_minor: bool = False) -> dict[str, Any] | None:
    """Feed entry for a detailed report, or None unless its text changed since the last run.

    Changes where only dates differ (a new "Last updated" line) are skipped unless
    ``include_minor``.
    """
    changes = result_dict.get("changes") or {}
    if not changes.get("changed") or (changes.get("minor") and not include_minor):
        return None
    return {
        "site": site,
        "doc_type": result_dict["doc_type"],
        "document_url": result_dict["resolved_url"],
        "grade": result_dict.get("grade"),
        "previous_grade": changes.get("previous_grade"),
        "added_count": changes.get("added_count", 0),
        "removed_count": changes.get("removed_count", 0),
        "added": changes.get("added", [])[:_LISTED],
        "removed": changes.get("removed", [])[:_LISTED],
        "clauses_added": changes.get("clauses_added", []),
        "clauses_removed": changes.get("clauses_removed", []),
        "flows_added": changes.get("flows_added", []),
        "flows_removed": changes.get("flows_removed", []),
        "seen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def label_change_entry(site: str, cache: AnalysisCache) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(change entry, error) for an app's store label; the first run only records it."""
    label = store_label(site)
    if label["status"] != "ok":
        return None, {"site": site, "doc_type": "app_label", "status": "error", "reason": "store_unavailable"}
    lines = label_lines(label)
    previous = cache.get_snapshot(label["url"], "app_label")
    cache.set_snapshot(label["url"], "app_label", {"lines": lines})
    if previous is None:
        return None, None
    added = [line for line in lines if line not in previous["lines"]]
    removed = [line for line in previous["lines"] if line not in lines]
    if not added and not removed:
        return None, None
    return {
        "site": site,
        "doc_type": "app_label",
        "name": label["name"],
        "document_url": label["url"],
        "grade": None,
        "previous_grade": None,
        "added_count": len(added),
        "removed_count": len(removed),
        "added": added[:_LISTED],
        "removed": removed[:_LISTED],
        "clauses_added": [],
        "clauses_removed": [],
        "seen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }, None


def _title(entry: dict[str, Any]) -> str:
    if entry["doc_type"] == "app_label":
        name = entry.get("name") or entry["site"]
        return f"{name} store label changed: +{entry['added_count']} / -{entry['removed_count']} entries"
    grade = entry["grade"] or "?"
    if entry["previous_grade"] and entry["previous_grade"] != grade:
        grade = f"{entry['previous_grade']} to {grade}"
    title = f"{entry['site']} {entry['doc_type']} changed (grade {grade}): +{entry['added_count']} / -{entry['removed_count']} sentences"
    # Entries stored before clause or route tracking have no such keys.
    new = [c["label"] for c in entry.get("clauses_added", [])]
    gone = [c["label"] for c in entry.get("clauses_removed", [])]
    if new:
        title += f"; now: {', '.join(new)}"
    if gone:
        title += f"; no longer found: {', '.join(gone)}"
    shared = [c["label"] for c in entry.get("flows_added", [])]
    stopped = [c["label"] for c in entry.get("flows_removed", [])]
    if shared:
        title += f"; now: {', '.join(shared)}"
    if stopped:
        title += f"; no longer: {', '.join(stopped)}"
    return title


def render_atom(entries: list[dict[str, Any]]) -> str:
    """Atom feed, newest first. Built with ElementTree so policy text is always escaped."""
    ns = "http://www.w3.org/2005/Atom"
    feed = ET.Element("feed", xmlns=ns)
    ET.SubElement(feed, "title").text = "Policy changes"
    ET.SubElement(feed, "id").text = "urn:clause:watch"
    ET.SubElement(feed, "updated").text = (
        entries[0]["seen_at"]
        if entries
        else datetime.now(timezone.utc).isoformat(timespec="seconds")
    )
    for e in entries:
        node = ET.SubElement(feed, "entry")
        ET.SubElement(node, "title").text = _xml_safe(_title(e))
        ET.SubElement(node, "id").text = _xml_safe(
            f"urn:clause:{e['doc_type']}:{e['document_url']}:{e['seen_at']}"
        )
        ET.SubElement(node, "updated").text = e["seen_at"]
        ET.SubElement(node, "link", href=_xml_safe(e["document_url"]))
        lines = [f"Now: {c['label']}: \"{c['evidence']}\"" for c in e.get("clauses_added", [])]
        lines += [f"No longer found: {c['label']}" for c in e.get("clauses_removed", [])]
        lines += [f"Now: {c['label']}: \"{c['evidence']}\"" for c in e.get("flows_added", [])]
        lines += [f"No longer: {c['label']}" for c in e.get("flows_removed", [])]
        lines += [f"+ {s}" for s in e["added"]] + [f"- {s}" for s in e["removed"]]
        ET.SubElement(node, "summary").text = _xml_safe("\n".join(lines))
    return ET.tostring(feed, encoding="unicode", xml_declaration=True)


def _update_feed(path: Path, new: list[dict[str, Any]]) -> None:
    # Entries live in a JSON sidecar so the feed can be re-rendered without parsing XML.
    store = path.with_suffix(path.suffix + ".json")
    old = json.loads(store.read_text()) if store.exists() else []
    entries = (list(reversed(new)) + old)[:MAX_FEED_ENTRIES]
    store.write_text(json.dumps(entries, ensure_ascii=False, indent=1))
    path.write_text(render_atom(entries))


def _is_store_link(site: str) -> bool:
    try:
        parse_store_url(site)
    except ValueError:
        return False
    return True


def _site_key(site: str) -> str:
    parts = urlsplit(site if "://" in site else f"https://{site}")
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{parts.path.rstrip('/')}?{parts.query}"


def watch_sites(
    sites: list[str],
    doc_types: list[str],
    *,
    model: str | None = None,
    cache: AnalysisCache,
    include_minor: bool = False,
    jobs: int = 4,
    flows: bool = False,
) -> tuple[list[dict], list[dict]]:
    """Analyze every site and document type, ``jobs`` at once; return (change entries, errors).

    ``flows`` also extracts each privacy policy's data practices, so a change can report a kind
    of data newly shared with, or no longer shared with, a kind of recipient.
    """

    def check(item: tuple[str, str]) -> tuple[dict | None, dict | None]:
        site, doc_type = item
        try:
            if doc_type == "app_label":
                return label_change_entry(site, cache)
            result = analyze(site, doc_type=doc_type, model=model, cache=cache, flows=flows and doc_type == "privacy")
        except AnalyzerError as exc:
            return None, {"site": site, "doc_type": doc_type, **exc.to_dict()}
        except Exception as exc:  # noqa: BLE001
            # One site's model or network failure must not abort the run: the sites
            # before it already stored their new versions, so their changes would be lost.
            reason = f"{type(exc).__name__}: {exc}"
            return None, {"site": site, "doc_type": doc_type, "status": "error", "reason": reason}
        return change_entry(site, result.to_dict(report="detailed"), include_minor=include_minor), None

    # One site listed twice ("example.com", "https://example.com/") would be analyzed
    # twice at once and could report the same change twice.
    first: dict[str, str] = {}
    for site in sites:
        first.setdefault(_site_key(site), site)
    unique = list(first.values())
    # An app store link is watched for label changes: its documents are the store's, not the app's.
    items = [(site, "app_label") if _is_store_link(site) else (site, dt) for site in unique for dt in doc_types]
    outcomes = map_bounded(check, list(dict.fromkeys(items)), jobs)
    entries = [entry for entry, _ in outcomes if entry]
    errors = [error for _, error in outcomes if error]
    return entries, errors


@click.command()
@click.argument("sites_file", type=click.Path(exists=True, dir_okay=False))
@click.option(
    "--doc-type",
    type=click.Choice([*DOC_TYPES, "both"]),
    default="both",
    help="Documents to watch.",
)
@click.option(
    "--model", default=None, help="LLM model name (default: $OPENAI_MODEL or gpt-4o)."
)
@click.option(
    "--feed",
    type=click.Path(dir_okay=False),
    default=None,
    help="Atom feed file to prepend changes to.",
)
@click.option(
    "--webhook",
    default=None,
    help="URL to POST each run's changes to as JSON (only when something changed).",
)
@click.option(
    "--include-minor",
    is_flag=True,
    help='Also report changes where only dates differ (such as a new "Last updated" line).',
)
@click.option(
    "--cache-dir",
    type=click.Path(file_okay=False),
    default=None,
    help="Cache directory (holds the last-seen versions).",
)
@click.option("--jobs", type=click.IntRange(1, 16), default=4, show_default=True, help="Documents checked at once.")
@click.option(
    "--flows",
    is_flag=True,
    help="Also report kinds of data a changed privacy policy newly shares, or stops sharing (one more model call per policy).",
)
def main(
    sites_file: str,
    doc_type: str,
    model: str | None,
    feed: str | None,
    webhook: str | None,
    include_minor: bool,
    cache_dir: str | None,
    jobs: int,
    flows: bool,
) -> None:
    """Re-check the sites in SITES_FILE (one per line, # comments) and report changed policies.

    App Store and Google Play app links are checked for changes to the app's privacy label.
    """
    sites = [
        s
        for line in Path(sites_file).read_text().splitlines()
        if (s := line.split("#", 1)[0].strip())
    ]
    doc_types = list(DOC_TYPES) if doc_type == "both" else [doc_type]
    cache = AnalysisCache(cache_dir)
    entries, errors = watch_sites(
        sites, doc_types, model=model, cache=cache, include_minor=include_minor, jobs=jobs, flows=flows
    )
    if feed:
        _update_feed(Path(feed), entries)
    webhook_error = (
        _deliver(webhook, entries, cache.directory / OUTBOX_NAME) if webhook else None
    )
    out = {"changes": entries, "errors": errors}
    if webhook_error:
        out["webhook_error"] = webhook_error
    click.echo(json.dumps(out, ensure_ascii=False, indent=2))
    if webhook_error:
        raise SystemExit(1)


def _deliver(webhook: str, entries: list[dict], outbox: Path) -> str | None:
    """POST pending and new changes; on failure keep them for the next run.

    The new versions are already stored, so a change the webhook missed would
    otherwise never be reported again.
    """
    pending = json.loads(outbox.read_text()) if outbox.exists() else []
    changes = pending + entries
    if not changes:
        return None
    try:
        requests.post(webhook, json={"changes": changes}, timeout=15).raise_for_status()
    except requests.RequestException as exc:
        outbox.parent.mkdir(parents=True, exist_ok=True)
        outbox.write_text(json.dumps(changes, ensure_ascii=False))
        return f"{type(exc).__name__}: {exc}; {len(changes)} change(s) kept for the next run"
    outbox.unlink(missing_ok=True)
    return None


if __name__ == "__main__":
    main()
