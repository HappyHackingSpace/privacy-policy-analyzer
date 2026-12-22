"""Look up a site's community grade on ToS;DR as a second opinion.

ToS;DR (https://tosdr.org) grades services from volunteer-reviewed points. Its
content is CC BY-SA 3.0, so every result carries the attribution and a link
back. Only the site's domain is sent to the API, never the policy text.
"""

from typing import Any
from urllib.parse import quote, urlparse

import requests

from privacy_policy_analyzer.fetching import _DEFAULT_HEADERS, _session

__all__ = ["lookup_tosdr"]

_SEARCH_URL = "https://api.tosdr.org/search/v5/?query={query}"
_SERVICE_URL = "https://tosdr.org/en/service/{id}"
_ATTRIBUTION = "ToS;DR (https://tosdr.org), CC BY-SA 3.0"


def _host(url: str) -> str:
    host = (urlparse(url if "//" in url else f"//{url}").hostname or "").lower()
    return host.removeprefix("www.")


def _covers(service_domains: list[str], host: str) -> bool:
    return any(host == d or host.endswith(f".{d}") for d in (x.lower() for x in service_domains))


def lookup_tosdr(url: str, timeout: int = 5) -> dict[str, Any] | None:
    """Return ToS;DR's grade for the site behind ``url``, or None if unknown.

    The search API matches loosely (searching example.com also returns ICANN),
    so a service only counts when one of its own domains is the site's host or
    a parent of it.

    Returns:
        ``{"service", "service_id", "grade", "comprehensively_reviewed", "url", "attribution"}``;
        ``grade`` is "A".."E", or None when ToS;DR has not graded the service.
        ``{"error", "attribution"}`` when ToS;DR could not be asked (network
        error, rate limit, or invalid response), so callers can tell "not on
        ToS;DR" from "ToS;DR did not answer".
    """
    host = _host(url)
    if not host:
        return None
    labels = host.split(".")
    # Search the host first, then its parent domain (docs.github.com -> github.com).
    queries = [host] + ([".".join(labels[-2:])] if len(labels) > 2 else [])
    try:
        for query in queries:
            if match := _search(query, host, timeout):
                return match
    except _Unavailable as exc:
        return {"error": f"ToS;DR is unavailable ({exc})", "attribution": _ATTRIBUTION}
    return None


class _Unavailable(Exception):
    pass


def _get_json(url: str, timeout: int) -> Any:
    try:
        resp = _session.get(url, timeout=timeout, headers=_DEFAULT_HEADERS)
    except requests.RequestException as exc:
        raise _Unavailable("network error") from exc
    if resp.status_code != 200:
        raise _Unavailable(f"HTTP {resp.status_code}")
    try:
        return resp.json()
    except ValueError as exc:
        raise _Unavailable("invalid response") from exc


def _search(query: str, host: str, timeout: int) -> dict[str, Any] | None:
    data = _get_json(_SEARCH_URL.format(query=quote(query)), timeout)
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, list):
        raise _Unavailable("invalid response")
    for svc in services:
        if isinstance(svc, dict) and _covers(svc.get("urls") or [], host):
            rating = svc.get("rating")
            return {
                "service": svc.get("name"),
                "service_id": svc.get("id"),
                "grade": rating if rating in {"A", "B", "C", "D", "E"} else None,
                "comprehensively_reviewed": bool(svc.get("is_comprehensively_reviewed")),
                "url": _SERVICE_URL.format(id=svc.get("id")),
                "attribution": _ATTRIBUTION,
            }
    return None
