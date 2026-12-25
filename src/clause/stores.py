"""App store privacy labels: what an app declares on the App Store and Google Play.

Both stores serve the label in the page HTML, so no browser is needed. The App Store
embeds it as JSON; Google Play renders it as headings (section, category, data type)
followed by the purposes, which this reads by tag rather than by Google's generated
class names.
"""

from __future__ import annotations

import json
import os
import re
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import click
from bs4 import BeautifulSoup

from clause.analysis import analyze
from clause.cache import AnalysisCache
from clause.fetching import _fetch_text
from clause.models import AnalyzerError
from clause.parallel import map_bounded

_STORE_TIMEOUT = 20

_APPLE_ID = re.compile(r"/id(\d+)")
_PLAY_ID = re.compile(r"[A-Za-z][\w]*(?:\.[\w]+)+")

# The App Store's own identifiers, so the keys do not depend on the storefront language.
_APPLE_SECTIONS = {
    "DATA_USED_TO_TRACK_YOU": "tracking",
    "DATA_LINKED_TO_YOU": "linked",
    "DATA_NOT_LINKED_TO_YOU": "not_linked",
    "DATA_NOT_COLLECTED": "not_collected",
}
_PLAY_SECTIONS = {
    "data shared": "shared",
    "no data shared with third parties": "shared",
    "data collected": "collected",
    "no data collected": "collected",
    "security practices": "security",
}


def parse_store_url(url: str) -> tuple[str, str]:
    """(store, app id) for an App Store or Google Play app link.

    Raises:
        ValueError: If the URL is not an app page on either store.
    """
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.hostname or "").lower()
    if host in ("apps.apple.com", "itunes.apple.com") and (
        m := _APPLE_ID.search(parsed.path)
    ):
        return "app_store", m.group(1)
    if host == "play.google.com":
        app_id = (parse_qs(parsed.query).get("id") or [""])[0]
        if _PLAY_ID.fullmatch(app_id):
            return "google_play", app_id
    raise ValueError("not an App Store or Google Play app link")


def _policy_link(soup: BeautifulSoup, store_hosts: tuple[str, ...]) -> str | None:
    """The developer's privacy policy link: an anchor about privacy that leaves the store."""
    for a in soup.find_all("a", href=True):
        href = a["href"]
        host = (urlparse(href).hostname or "").lower()
        if not href.startswith("http") or any(
            host == h or host.endswith("." + h) for h in store_hosts
        ):
            continue
        if "privacy policy" in a.get_text(" ", strip=True).lower():
            return str(href)
    return None


def _walk(node: Any, kind: str, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(node, dict):
        if node.get("$kind") == kind:
            found.append(node)
        for value in node.values():
            _walk(value, kind, found)
    elif isinstance(node, list):
        for value in node:
            _walk(value, kind, found)
    return found


def parse_app_store(html: str) -> dict[str, Any]:
    """Sections of an App Store label: category -> purposes, under tracking, linked and not_linked."""
    soup = BeautifulSoup(html, "html.parser")
    script = soup.find("script", id="serialized-server-data")
    data = json.loads(script.string or "null") if script else None
    sections: dict[str, dict[str, list[str]]] = {}
    for item in _walk(data, "PrivacyType", []):
        key = _APPLE_SECTIONS.get(str(item.get("identifier")))
        if key is None:
            continue
        cats = sections.setdefault(key, {})
        for cat in item.get("categories") or []:
            cats.setdefault(cat["title"], [])
        # The detail entries list purposes, each with its categories; flip that to category -> purposes.
        for purpose in item.get("purposes") or []:
            for cat in purpose.get("categories") or []:
                listed = cats.setdefault(cat["title"], [])
                if purpose["title"] not in listed:
                    listed.append(purpose["title"])
    title = soup.find("meta", property="og:title")
    name = (
        str(title["content"]).strip().removesuffix(" - App Store")
        if title and title.get("content")
        else None
    )
    return {
        "name": name,
        "policy_url": _policy_link(soup, ("apple.com",)),
        "sections": {
            key: [{"category": c, "purposes": p} for c, p in cats.items()]
            for key, cats in sections.items()
        },
    }


# Play joins purposes with ", " and one of its fixed purposes has commas of its own.
_PLAY_PURPOSE = re.compile(r"\s*(Fraud prevention, security, and compliance|[^,]+)")


def _purposes(h4: Any) -> list[str]:
    sibling = h4.find_next_sibling()
    if sibling is None or sibling.name in ("h2", "h3", "h4"):
        return []
    return [
        p.strip()
        for p in _PLAY_PURPOSE.findall(sibling.get_text(" ", strip=True))
        if p.strip()
    ]


def parse_google_play(html: str) -> dict[str, Any]:
    """Sections of a Play data safety label: category -> data types with purposes, under shared and collected."""
    soup = BeautifulSoup(html, "html.parser")
    sections: dict[str, list[dict[str, Any]]] = {}
    section: list[dict[str, Any]] | None = None
    category: dict[str, Any] | None = None
    for el in soup.find_all(["h2", "h3", "h4"]):
        text = el.get_text(" ", strip=True)
        if el.name == "h2":
            key = _PLAY_SECTIONS.get(text.lower())
            section = sections.setdefault(key, []) if key else None
            category = None
        elif section is None:
            continue
        elif el.name == "h3":
            category = {"category": text, "data_types": []}
            section.append(category)
        elif category is not None:
            span = el.find("span")
            category["data_types"].append(
                {
                    "name": span.get_text(" ", strip=True) if span else text,
                    "optional": "optional" in text.lower(),
                    "purposes": _purposes(el),
                }
            )
    security = [c["category"] for c in sections.pop("security", [])]
    return {"sections": sections, "security": security}


def _parsed(parse: Any, html: str | None) -> dict[str, Any] | None:
    # The page structure is the store's to change: one that no longer parses is unavailable, not a crash.
    try:
        return parse(html) if html else None
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def store_label(url: str) -> dict[str, Any]:
    """Fetch and read an app's privacy label from its App Store or Google Play page.

    Returns:
        ``status`` ("ok", or "unavailable" when the page could not be read), ``store``,
        ``app_id``, ``url`` (the page read), ``name``, ``policy_url`` (the developer's
        privacy policy, when the store links one) and ``sections``. App Store sections
        are ``tracking``, ``linked``, ``not_linked`` and ``not_collected``, each a list of
        categories with purposes. Google Play sections are ``shared`` and ``collected``,
        each a list of categories with data types and purposes (an empty list when the
        developer declares none), plus ``security``.

    Raises:
        ValueError: If the URL is not an App Store or Google Play app link.
    """
    store, app_id = parse_store_url(url)
    report: dict[str, Any] = {"status": "ok", "store": store, "app_id": app_id}
    if store == "app_store":
        # en-US titles, so the category names match the rest of the report.
        page = f"https://apps.apple.com/us/app/id{app_id}?l=en-US"
        html = _fetch_text(page, timeout=_STORE_TIMEOUT)
        label = _parsed(parse_app_store, html)
    else:
        page = f"https://play.google.com/store/apps/datasafety?id={app_id}&hl=en&gl=US"
        html = _fetch_text(page, timeout=_STORE_TIMEOUT)
        label = _parsed(parse_google_play, html)
        details = _fetch_text(
            f"https://play.google.com/store/apps/details?id={app_id}&hl=en&gl=US",
            timeout=_STORE_TIMEOUT,
        )
        if label is not None and details:
            soup = BeautifulSoup(details, "html.parser")
            title = soup.find("meta", property="og:title")
            label["name"] = (
                str(title["content"]).strip().removesuffix(" - Apps on Google Play")
                if title and title.get("content")
                else None
            )
            label["policy_url"] = _policy_link(soup, ("google.com",))
    report["url"] = page
    if not label or not label["sections"]:
        report["status"] = "unavailable"
        return report
    report.update({"name": None, "policy_url": None, **label})
    return report


_SECTION_TITLES = {
    "tracking": "Data used to track you",
    "linked": "Data linked to you",
    "not_linked": "Data not linked to you",
    "not_collected": "Data not collected",
    "shared": "Data shared with third parties",
    "collected": "Data collected",
}


def label_lines(report: dict[str, Any]) -> list[str]:
    """One self-contained line per declared item, such as "Data collected: Location: Precise location (Analytics)".

    Comparing these between two runs shows what a developer added to or removed from the label.
    """
    lines = []
    for key, cats in report["sections"].items():
        title = _SECTION_TITLES.get(key, key)
        if not cats:
            lines.append(f"{title}: none")
        for cat in cats:
            items = cat.get("data_types") or [cat]
            for item in items:
                what = f"{cat['category']}: {item['name']}" if "data_types" in cat else cat["category"]
                why = f" ({', '.join(item['purposes'])})" if item["purposes"] else ""
                lines.append(f"{title}: {what}{why}")
    return lines


# The strongest declaration wins a cell: data used to track you is also collected.
_CELL_ORDER = {
    "app_store": ("tracking", "linked", "not_linked"),
    "google_play": ("shared", "collected"),
}


def compare_labels(labels: list[dict[str, Any]]) -> dict[str, Any]:
    """Line up store labels from one store: for each data category, what each app declares.

    Returns:
        ``{"store", "apps": [{"app_id", "name", "url", "status"}], "rows": [{"category",
        "found": {app_id: section or None}}]}``. A cell is the strongest section the
        category appears in (``tracking``, ``linked``, ``not_linked`` on the App Store;
        ``shared``, ``collected`` on Google Play), or None when the app does not declare it.
        Rows with the most apps in the strongest sections come first. An app whose page
        could not be read has no cells.

    Raises:
        ValueError: If the labels come from different stores.
    """
    stores = {label["store"] for label in labels}
    if len(stores) != 1:
        raise ValueError("compare apps from one store: the App Store and Google Play use different categories")
    store = stores.pop()
    order = _CELL_ORDER[store]
    apps = [{k: label.get(k) for k in ("app_id", "name", "url", "status")} for label in labels]
    cells: dict[str, dict[str, str]] = {}
    for label in labels:
        if label["status"] != "ok":
            continue
        for section in reversed(order):  # stronger sections overwrite weaker ones
            for cat in label["sections"].get(section, []):
                cells.setdefault(cat["category"], {})[label["app_id"]] = section
    ok = [label["app_id"] for label in labels if label["status"] == "ok"]

    def weight(category: str) -> tuple[int, ...]:
        found = cells[category].values()
        return tuple(-sum(1 for s in found if s == section) for section in order) + (0,)

    rows = [
        {"category": c, "found": {app: cells[c].get(app) for app in ok}}
        for c in sorted(cells, key=lambda c: (weight(c), c))
    ]
    return {"store": store, "apps": apps, "rows": rows}


_LABEL_NOTE = "A store label is what the developer declares, not what the app was seen doing. This is not legal advice."
_STORE_NAMES = {"app_store": "App Store", "google_play": "Google Play"}


def _label_items(cat: dict[str, Any]) -> list[tuple[str, list[str]]]:
    if "data_types" in cat:
        return [(f"{cat['category']}: {d['name']}", d["purposes"]) for d in cat["data_types"]]
    return [(cat["category"], cat["purposes"])]


def render_app_html(report: dict[str, Any]) -> str:
    """One self-contained page for a ``store_label`` report, with ``check_policy`` results when present."""
    from clause.htmlreport import _MODEL_NOTE, _flows_diagram, _grade_class, _link, _page, _quote

    name = report.get("name") or report["app_id"]
    parts = [f'<p class="muted">{_link(report["url"], _STORE_NAMES[report["store"]] + " page")}</p>']
    for key, cats in report["sections"].items():
        items = [item for cat in cats for item in _label_items(cat)]
        rows = "".join(
            f"<li>{escape(what)}" + (f' <span class="muted">({escape(", ".join(why))})</span>' if why else "") + "</li>"
            for what, why in items
        )
        parts.append(f"<h3>{escape(_SECTION_TITLES.get(key, key))}</h3>" + (f'<ul class="plain">{rows}</ul>' if rows else '<p class="muted">None declared.</p>'))
    policy = report.get("policy")
    if policy and policy["status"] == "ok":
        grade = policy.get("grade") or "?"
        parts.append(
            f'<section class="doc"><h2><span class="grade {_grade_class(grade)}">{escape(grade)}</span>'
            f'{_link(policy.get("url"), "Privacy policy")}</h2>'
        )
        if report["mismatches"]:
            parts.append("<h3>The policy says this, but the label does not declare it</h3>")
            for m in report["mismatches"]:
                parts.append(
                    f'<div class="clause bad"><span class="sign" aria-hidden="true">\u2212</span><strong>{escape(m["label"])}</strong>'
                    f'{_quote(policy.get("url"), m["evidence"])}<div class="muted law">Label: {escape(m["store_label"])}</div></div>'
                )
        else:
            parts.append('<p class="muted">No mismatch found between the label and what the policy says.</p>')
        if note := flows_note(policy):
            parts.append(f'<p class="muted">{escape(note)}</p>')
        # The policy's own account next to the label's, drawn as in the policy report.
        if diagram := _flows_diagram((policy.get("data_flows") or {}).get("practices") or []):
            parts.append("<h3>What the policy says it does with your data</h3>" + diagram)
        parts.append("</section>")
    elif policy:
        parts.append(f'<p class="error">Policy not analyzed: {escape(str(policy.get("reason")))}</p>')
    elif report.get("policy_url"):
        parts.append(f'<p>{_link(report["policy_url"], "Privacy policy")}</p>')
    note = _LABEL_NOTE + (" " + _MODEL_NOTE if policy and policy["status"] == "ok" else "")
    return _page(f"{name}: privacy label", f"{name}: {_STORE_NAMES[report['store']]} privacy label", "".join(parts), note=note, verb="Read")


def render_app_compare_html(comparison: dict[str, Any]) -> str:
    """One page for ``compare_labels`` output: an app per column, a data category per row."""
    from clause.htmlreport import _link, _page

    apps = [a for a in comparison["apps"] if a["status"] == "ok"]
    head = "".join(f"<th>{_link(a['url'], a['name'] or a['app_id'])}</th>" for a in apps)
    rows = "".join(
        f"<tr><td><strong>{escape(r['category'])}</strong></td>"
        + "".join(
            f'<td class="{"muted" if r["found"][a["app_id"]] is None else ""}">{escape(_CELL_TEXT[r["found"][a["app_id"]]])}</td>'
            for a in apps
        )
        + "</tr>"
        for r in comparison["rows"]
    )
    table = f'<table class="matrix"><thead><tr><th>Data</th>{head}</tr></thead><tbody>{rows}</tbody></table>' if apps else ""
    failed = "".join(f'<p class="error">Not read: {_link(a["url"], a["url"])}</p>' for a in comparison["apps"] if a["status"] != "ok")
    store = _STORE_NAMES[comparison["store"]]
    names = ", ".join(a["name"] or a["app_id"] for a in apps)
    return _page(f"{store} labels: {names}", f"{store} privacy labels compared", table + failed, note=_LABEL_NOTE, verb="Read")


def format_label(report: dict[str, Any]) -> list[str]:
    """Plain-text lines for a store label report."""
    lines = []
    for key, cats in report["sections"].items():
        lines.append(f"{_SECTION_TITLES.get(key, key)}:" + ("" if cats else " none"))
        for cat in cats:
            if "data_types" in cat:
                for dt in cat["data_types"]:
                    why = f" ({', '.join(dt['purposes'])})" if dt["purposes"] else ""
                    lines.append(f"  {cat['category']}: {dt['name']}{why}")
            else:
                why = f" ({', '.join(cat['purposes'])})" if cat["purposes"] else ""
                lines.append(f"  {cat['category']}{why}")
    if report.get("security"):
        lines.append("Security: " + "; ".join(report["security"]))
    return lines


def _apple_declares(sections: dict[str, Any], clause: str) -> tuple[bool, str] | None:
    shown = [
        c for key in ("tracking", "linked", "not_linked") for c in sections.get(key, [])
    ]
    purposes = {p for c in shown for p in c["purposes"]}
    tracks = bool(sections.get("tracking"))
    if clause == "shares_for_targeted_ads":
        return (
            tracks or "Third-Party Advertising" in purposes,
            "no data used to track you or for third-party advertising",
        )
    if clause == "sells_personal_data":
        # Apple counts sharing data with data brokers as tracking.
        return tracks, "no data used to track you"
    if clause == "collects_precise_location":
        return any(c["category"] == "Location" for c in shown), "no location data"
    return None


def _play_declares(sections: dict[str, Any], clause: str) -> tuple[bool, str] | None:
    if (
        clause in ("shares_for_targeted_ads", "sells_personal_data")
        and "shared" in sections
    ):
        shared = sections["shared"]
        if clause == "sells_personal_data" or not shared:
            return bool(shared), "no data shared with third parties"
        ads = any(
            "Advertising or marketing" in dt["purposes"]
            for c in shared
            for dt in c["data_types"]
        )
        return ads, "no data shared for advertising or marketing"
    if clause == "collects_precise_location" and "collected" in sections:
        types = {dt["name"] for c in sections["collected"] for dt in c["data_types"]}
        return "Precise location" in types, "no precise location collected"
    return None


# clause.flows data keys -> the label categories that declare them. Kinds the labels have no
# category for (demographics, inferences) are left out rather than guessed.
_APPLE_CATEGORIES = {
    "contact": ("Contact Info",),
    "identifiers": ("Contact Info", "Identifiers"),
    "device": ("Identifiers", "Diagnostics"),
    "activity": ("Usage Data", "Browsing History", "Search History"),
    "location": ("Location",),
    "financial": ("Financial Info", "Purchases"),
    "health": ("Health & Fitness",),
    "biometric": ("Sensitive Info",),
    "content": ("User Content",),
    "contacts": ("Contacts",),
}
_PLAY_CATEGORIES = {
    "contact": ("Personal info",),
    "identifiers": ("Personal info", "Device or other IDs"),
    "device": ("Device or other IDs", "App info and performance"),
    "activity": ("App activity", "Web browsing"),
    "location": ("Location",),
    "financial": ("Financial info",),
    "health": ("Health and fitness",),
    "content": ("Messages", "Photos and videos", "Audio", "Files and docs", "Calendar"),
    "contacts": ("Contacts",),
}
# Play files some kinds under a broader category by data type: "Other user-generated content"
# (notes, bios) sits under App activity.
_PLAY_DATA_TYPES = {"content": ("Other user-generated content",)}
# Collection is checked only for sensitive kinds: app policies often cover the website too, so
# "we collect your IP address" says little about what the app itself collects.
_SENSITIVE = ("location", "health", "financial", "biometric", "contacts", "content")
# What the labels call sharing: Apple's tracking (ads and data brokers) and Play's "shared",
# which excludes service providers, legal requests and transfers in a merger.
_SHARING_RECIPIENTS = {"advertisers": "advertisers", "data_buyers": "buyers of the data"}


def _apple_categories(sections: dict[str, Any], keys: tuple[str, ...]) -> set[str]:
    return {c["category"] for key in keys for c in sections.get(key, [])}


def _play_lists(sections: dict[str, Any], keys: tuple[str, ...], data: str, cats: tuple[str, ...]) -> bool:
    types = _PLAY_DATA_TYPES.get(data, ())
    return any(
        c["category"] in cats or any(t["name"] in types for t in c.get("data_types", []))
        for key in keys
        for c in sections.get(key, [])
    )


def _shares_verdict(store: str, sections: dict[str, Any], data: str, cats: tuple[str, ...]) -> tuple[bool, str] | None:
    names = " or ".join(cats)
    if store == "app_store":
        if not any(k in sections for k in ("tracking", "linked", "not_linked", "not_collected")):
            return None
        ads = {
            c["category"]
            for key in ("linked", "not_linked")
            for c in sections.get(key, [])
            if "Third-Party Advertising" in c["purposes"]
        }
        declared = (_apple_categories(sections, ("tracking",)) | ads) & set(cats)
        return bool(declared), f"{names} not used to track you or for third-party advertising"
    if "shared" not in sections:
        return None
    return _play_lists(sections, ("shared",), data, cats), f"no {names} shared"


def _collects_verdict(store: str, sections: dict[str, Any], data: str, cats: tuple[str, ...]) -> tuple[bool, str] | None:
    names = " or ".join(cats)
    if store == "app_store":
        if not any(k in sections for k in ("tracking", "linked", "not_linked", "not_collected")):
            return None
        declared = _apple_categories(sections, ("tracking", "linked", "not_linked")) & set(cats)
        return bool(declared), f"no {names} collected"
    if "collected" not in sections:
        return None
    return _play_lists(sections, ("collected", "shared"), data, cats), f"no {names} collected"


def flow_mismatches(
    label: dict[str, Any], data_flows: dict[str, Any] | None, skip_quotes: set[str] = frozenset()
) -> list[dict[str, Any]]:
    """Data the policy says it shares with advertisers or data buyers, or (for sensitive kinds)
    collects, that the store label does not declare. One per kind of data and check.

    ``data_flows`` is the policy's ``clause.flows`` result. A quote in ``skip_quotes`` (one a
    named-clause mismatch already shows) gets no sharing entry, but its collection is still
    checked. A section the page did not show is not taken to mean "none".
    """
    from clause.flows import DATA

    store = label["store"]
    table = _APPLE_CATEGORIES if store == "app_store" else _PLAY_CATEGORIES
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for practice in (data_flows or {}).get("practices") or []:
        quote = practice["quote"]
        sharing = [_SHARING_RECIPIENTS[r] for r in practice["recipients"] if r in _SHARING_RECIPIENTS]
        for data in practice["data"]:
            cats = table.get(data)
            if not cats:
                continue
            checks = []
            # A clause mismatch with this quote already shows the sharing; collection is a separate claim.
            if sharing and quote not in skip_quotes:
                verdict = _shares_verdict(store, label["sections"], data, cats)
                checks.append(("shared", f"{DATA[data]} go to {' and '.join(sharing)}", verdict))
            if data in _SENSITIVE:
                verdict = _collects_verdict(store, label["sections"], data, cats)
                checks.append(("collected", f"{DATA[data]} collected", verdict))
            for kind, what, verdict in checks:
                if verdict is None or verdict[0] or (data, kind) in seen:
                    continue
                seen.add((data, kind))
                out.append({"key": f"{kind}:{data}", "label": what, "evidence": quote, "store_label": verdict[1]})
    return out


def flows_note(policy: dict[str, Any] | None) -> str | None:
    """Why the data-type comparison may be incomplete, or None when it ran in full."""
    flows = (policy or {}).get("data_flows")
    if not flows:
        return None
    if flows.get("status") == "failed":
        return "The policy's data practices could not be read, so kinds of data were not compared."
    missing = int(flows.get("failed_parts") or 0) + int(flows.get("cut_parts") or 0)
    if missing or flows.get("truncated"):
        return "Part of the policy's data practices could not be read, so the data-type comparison may be incomplete."
    return None


def label_mismatches(
    label: dict[str, Any], clauses: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Named clauses the policy backs with a quote that the store label does not declare.

    Only clauses a label can express are checked (ad sharing, selling data, precise location);
    a section the page did not show is not taken to mean "none".
    """
    declares = _apple_declares if label["store"] == "app_store" else _play_declares
    out = []
    for c in clauses:
        verdict = declares(label["sections"], c["key"])
        if verdict is not None and not verdict[0]:
            out.append(
                {
                    "key": c["key"],
                    "label": c["label"],
                    "evidence": c["evidence"],
                    "store_label": verdict[1],
                }
            )
    return out


def check_policy(
    label: dict[str, Any],
    *,
    model: str | None = None,
    cache: AnalysisCache | None = None,
    fetch_method: str = "auto",
) -> dict[str, Any]:
    """Analyze the policy the store links and add ``policy`` and ``mismatches`` to the label report.

    The developer chooses the policy link, so servers pass ``fetch_method="http"``: only plain
    requests go through the public-address guard.
    """
    url = label.get("policy_url")
    if not url:
        return {
            **label,
            "policy": {"status": "error", "reason": "no_policy_link"},
            "mismatches": [],
        }
    try:
        result = analyze(
            url,
            doc_type="privacy",
            model=model,
            discover=False,
            cache=cache,
            fetch_method=fetch_method,
            flows=True,
        )
    except AnalyzerError as exc:
        return {
            **label,
            "policy": {"url": url, "status": "error", "reason": exc.reason},
            "mismatches": [],
        }
    clauses = result.aggregate.get("clauses", [])
    data_flows = result.aggregate.get("data_flows")
    policy = {
        "url": result.resolved_url,
        "status": "ok",
        "grade": result.aggregate.get("grade"),
        "clauses": clauses,
        "data_flows": data_flows,
    }
    mismatches = label_mismatches(label, clauses)
    mismatches += flow_mismatches(label, data_flows, {m["evidence"] for m in mismatches})
    return {**label, "policy": policy, "mismatches": mismatches}


_CELL_TEXT = {
    "tracking": "tracks you",
    "linked": "linked",
    "not_linked": "not linked",
    "shared": "shared",
    "collected": "collected",
    None: "-",
}


def _one_link_per_app(urls: tuple[str, ...]) -> list[str]:
    """The first link to each app: different links to one app would otherwise be two columns."""
    first: dict[tuple[str, str], str] = {}
    for url in urls:
        try:
            first.setdefault(parse_store_url(url), url)
        except ValueError as e:
            raise click.BadParameter(f"{url}: {e}", param_hint="URL") from None
    return list(first.values())


def _compare_main(urls: list[str], as_json: bool, html_path: str | None) -> None:
    labels = map_bounded(store_label, urls, 4)
    try:
        comparison = compare_labels(labels)
    except ValueError as e:
        raise click.UsageError(str(e)) from None
    if html_path:
        Path(html_path).write_text(render_app_compare_html(comparison), encoding="utf-8")
    if as_json:
        click.echo(json.dumps(comparison, ensure_ascii=False, indent=2))
    else:
        ok = [a for a in comparison["apps"] if a["status"] == "ok"]
        names = [(a["name"] or a["app_id"])[:18] for a in ok]
        width = max([len("Category"), *(len(r["category"]) for r in comparison["rows"])])
        click.echo("  ".join(["Category".ljust(width), *(n.ljust(18) for n in names)]).rstrip())
        for row in comparison["rows"]:
            cells = [_CELL_TEXT[row["found"][a["app_id"]]].ljust(18) for a in ok]
            click.echo("  ".join([row["category"].ljust(width), *cells]).rstrip())
        for a in comparison["apps"]:
            if a["status"] != "ok":
                click.echo(f"Not read: {a['url']}")
    if not any(a["status"] == "ok" for a in comparison["apps"]):
        raise SystemExit(1)


@click.command()
@click.argument("urls", metavar="URL...", nargs=-1, required=True)
@click.option("--json", "as_json", is_flag=True, help="Print only the JSON report.")
@click.option(
    "--check",
    is_flag=True,
    help="Also analyze the linked policy and flag what it says that the label leaves out (uses the model).",
)
@click.option(
    "--model", help="LLM model name for --check (default: $OPENAI_MODEL or gpt-4o)."
)
@click.option(
    "--cache-dir", type=click.Path(file_okay=False), help="Cache directory for --check."
)
@click.option(
    "--html",
    "html_path",
    type=click.Path(dir_okay=False),
    help="Also write the label (or the comparison) as one self-contained HTML page.",
)
def main(
    urls: tuple[str, ...],
    as_json: bool,
    check: bool,
    model: str | None,
    cache_dir: str | None,
    html_path: str | None,
) -> None:
    """Show an app's privacy label from its App Store or Google Play page.

    With several links from one store, line up what each app declares per data category.
    """
    apps = _one_link_per_app(urls)
    if len(apps) > 1:
        if check:
            raise click.UsageError("--check takes one app link")
        _compare_main(apps, as_json, html_path)
        return
    url = apps[0]
    try:
        report = store_label(url)
    except ValueError as e:
        raise click.BadParameter(str(e), param_hint="URL") from None
    if check and report["status"] == "ok":
        with AnalysisCache(cache_dir) as cache:
            report = check_policy(
                report, model=model or os.getenv("OPENAI_MODEL", "gpt-4o"), cache=cache
            )
    if html_path and report["status"] == "ok":
        Path(html_path).write_text(render_app_html(report), encoding="utf-8")
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    elif report["status"] == "ok":
        click.echo(f"{report['name'] or report['app_id']} ({report['url']})")
        for line in format_label(report):
            click.echo(line)
        click.echo(f"Privacy policy: {report['policy_url'] or 'not linked'}")
        policy = report.get("policy")
        if policy and policy["status"] == "ok":
            click.echo(f"Policy grade: {policy['grade'] or '?'}")
            for m in report["mismatches"]:
                click.secho(f'  Policy: {m["label"]}: "{m["evidence"]}"', fg="yellow")
                click.secho(f"  Label: {m['store_label']}", fg="yellow")
            if not report["mismatches"]:
                click.echo(
                    "No mismatch found between the label and what the policy says."
                )
            if note := flows_note(policy):
                click.secho(note, fg="yellow")
        elif policy:
            click.echo(f"Policy not analyzed: {policy['reason']}")
    if report["status"] != "ok":
        if not as_json:
            raise click.ClickException(
                "the store page could not be read; check the link or try again later"
            )
        raise SystemExit(1)
