"""App store privacy labels: what an app declares on the App Store and Google Play.

Both stores serve the label in the page HTML, so no browser is needed. The App Store
embeds it as JSON; Google Play renders it as headings (section, category, data type)
followed by the purposes, which this reads by tag rather than by Google's generated
class names.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import click
from bs4 import BeautifulSoup

from clause.fetching import _fetch_text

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
        label = parse_app_store(html) if html else None
    else:
        page = f"https://play.google.com/store/apps/datasafety?id={app_id}&hl=en&gl=US"
        html = _fetch_text(page, timeout=_STORE_TIMEOUT)
        label = parse_google_play(html) if html else None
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


@click.command()
@click.argument("url")
@click.option("--json", "as_json", is_flag=True, help="Print only the JSON report.")
def main(url: str, as_json: bool) -> None:
    """Show an app's privacy label from its App Store or Google Play page."""
    try:
        report = store_label(url)
    except ValueError as e:
        raise click.BadParameter(str(e), param_hint="URL") from None
    if as_json:
        click.echo(json.dumps(report, ensure_ascii=False, indent=2))
    elif report["status"] == "ok":
        click.echo(f"{report['name'] or report['app_id']} ({report['url']})")
        for line in format_label(report):
            click.echo(line)
        click.echo(f"Privacy policy: {report['policy_url'] or 'not linked'}")
    if report["status"] != "ok":
        if not as_json:
            raise click.ClickException(
                "the store page could not be read; check the link or try again later"
            )
        raise SystemExit(1)
