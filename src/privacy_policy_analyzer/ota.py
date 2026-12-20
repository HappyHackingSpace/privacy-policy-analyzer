"""Read privacy policies and terms from Open Terms Archive instead of crawling the site.

Open Terms Archive (https://opentermsarchive.org) keeps a declaration per service
(the exact URL and page section to record) and the recorded versions, cleaned of
navigation and cookie banners, in public GitHub repositories. Its text is often a
better analysis input than our own extraction, and it carries a version history.

The data is licensed under the Open Data Commons Attribution License (ODC-By 1.0),
so every result names its source.
"""

import io
import json
import re
import tarfile
import threading
import time
from pathlib import PurePosixPath
from urllib.parse import quote, urlsplit

from privacy_policy_analyzer.fetching import _http_get
from privacy_policy_analyzer.thirdparty import registrable_domain

__all__ = ["COLLECTIONS", "TERMS_TYPES", "find_ota_document", "markdown_to_text"]

# Searched in order; a later collection's index is downloaded only on a miss. contrib is
# the largest general one (about 390 services), pga covers the big platforms (X, YouTube),
# genai-contrib the AI assistants.
COLLECTIONS = ("contrib", "pga", "genai-contrib")
TERMS_TYPES = {"privacy": "Privacy Policy", "terms": "Terms of Service"}
ATTRIBUTION = "Open Terms Archive, Open Data Commons Attribution License (ODC-By 1.0)"

_DECLARATIONS = "https://codeload.github.com/OpenTermsArchive/{c}-declarations/tar.gz/refs/heads/main"
_VERSION_RAW = (
    "https://raw.githubusercontent.com/OpenTermsArchive/{c}-versions/main/{path}"
)
_VERSION_PAGE = "https://github.com/OpenTermsArchive/{c}-versions/blob/main/{path}"
_HISTORY_PAGE = "https://github.com/OpenTermsArchive/{c}-versions/commits/main/{path}"
# Declarations change a few times a week; a long-running server refreshes daily.
_INDEX_TTL_SECONDS = 24 * 3600

_index_lock = threading.Lock()
_index_cache: dict[str, tuple[float, dict[str, list[dict]]]] = {}


def _first_fetch_url(term: object) -> str | None:
    # A term is an object with "fetch", an object with "combine": [{fetch}, ...], or a list of those.
    if isinstance(term, list):
        term = term[0] if term else None
    if not isinstance(term, dict):
        return None
    if isinstance(term.get("fetch"), str):
        return term["fetch"]
    combined = term.get("combine")
    if isinstance(combined, list) and combined and isinstance(combined[0], dict):
        return combined[0].get("fetch")
    return None


def _build_index(archive: bytes) -> dict[str, list[dict]]:
    """Map registrable domain -> declared documents, from a declarations repo tarball."""
    index: dict[str, list[dict]] = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        for member in tar:
            name = member.name
            if (
                not member.isfile()
                or "/declarations/" not in name
                or not name.endswith(".json")
                or name.endswith(".history.json")
            ):
                continue
            try:
                declaration = json.load(tar.extractfile(member))  # type: ignore[arg-type]
            except (ValueError, AttributeError):
                continue
            if not isinstance(declaration, dict):
                continue
            service = declaration.get("name")
            terms = declaration.get("terms")
            if not isinstance(service, str) or not isinstance(terms, dict):
                continue
            # The versions repo is laid out by service ID (the file name), which can
            # differ from the display name ("Societe Generale" vs "Société Générale").
            service_id = PurePosixPath(name).stem
            for terms_type, term in terms.items():
                url = _first_fetch_url(term)
                host = urlsplit(url).hostname if url else None
                if host:
                    index.setdefault(registrable_domain(host), []).append(
                        {
                            "service": service,
                            "id": service_id,
                            "terms_type": terms_type,
                            "fetch": url,
                        }
                    )
    return index


def _index(collection: str) -> dict[str, list[dict]] | None:
    with _index_lock:
        cached = _index_cache.get(collection)
        if cached and time.monotonic() - cached[0] < _INDEX_TTL_SECONDS:
            return cached[1]
    resp = _http_get(_DECLARATIONS.format(c=collection), timeout=15)
    if resp is None:
        return None
    try:
        index = _build_index(resp.content)
    except (tarfile.TarError, OSError):
        return None
    with _index_lock:
        _index_cache[collection] = (time.monotonic(), index)
    return index


def _pick(candidates: list[dict], site_host: str) -> dict | None:
    """The declared document for this site, or None when it is not clearly the site's own.

    A document declared on the site's own host wins, then a service named like the
    domain (docs.github.com for github.com). Nothing else: another service on the same
    domain is often a different product (YouTube Kids on youtube.com) or a different
    owner (one user's page on a shared hosting domain).
    """
    bare = site_host.removeprefix("www.")
    domain = registrable_domain(site_host)
    exact = [
        c
        for c in candidates
        if (urlsplit(c["fetch"]).hostname or "").removeprefix("www.") == bare
    ]
    if len(exact) == 1:
        return exact[0]
    label = domain.split(".")[0]
    named = [
        c for c in candidates if re.sub(r"[^a-z0-9]", "", c["service"].lower()) == label
    ]
    return named[0] if len(named) == 1 else None


_MD_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MD_SETEXT = re.compile(r"^\s*[-=]{3,}\s*$", re.MULTILINE)
_MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+", re.MULTILINE)
_MD_EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")
_MD_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>])")


def markdown_to_text(md: str) -> str:
    """Plain text from OTA's markdown, so quotes the model copies match the document."""
    text = _MD_LINK.sub(r"\1", md)
    text = _MD_SETEXT.sub("", text)
    text = _MD_HEADING.sub("", text)
    text = _MD_EMPHASIS.sub(r"\2", text)
    return _MD_ESCAPE.sub(r"\1", text)


def find_ota_document(
    site_url: str, doc_type: str, collections: tuple[str, ...] = COLLECTIONS
) -> dict | None:
    """Latest Open Terms Archive version of the site's document, or None if OTA does not track it.

    Returns a dict with ``text`` (plain text) and ``source`` (service, terms type,
    declared URL, version and history links, attribution).
    """
    terms_type = TERMS_TYPES.get(doc_type)
    host = urlsplit(site_url if "//" in site_url else f"//{site_url}").hostname
    if not terms_type or not host:
        return None
    for collection in collections:
        if doc := _find_in(collection, host, terms_type):
            return doc
    return None


def _find_in(collection: str, host: str, terms_type: str) -> dict | None:
    index = _index(collection)
    if not index:
        return None
    candidates = [
        c
        for c in index.get(registrable_domain(host), [])
        if c["terms_type"] == terms_type
    ]
    chosen = _pick(candidates, host)
    if chosen is None:
        return None
    path = f"{quote(chosen['id'])}/{quote(terms_type)}.md"
    resp = _http_get(_VERSION_RAW.format(c=collection, path=path), timeout=15)
    if resp is None:
        return None
    return {
        "text": markdown_to_text(resp.text),
        "source": {
            "name": "Open Terms Archive",
            "collection": collection,
            "service": chosen["service"],
            "terms_type": terms_type,
            "declared_url": chosen["fetch"],
            "version_url": _VERSION_PAGE.format(c=collection, path=path),
            "history_url": _HISTORY_PAGE.format(c=collection, path=path),
            "attribution": ATTRIBUTION,
        },
    }
