"""Discovery of a site's legal document URLs (links, sitemaps, common paths)."""

import gzip
import io
import logging
import re
import defusedxml.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib.parse import unquote, urldefrag, urljoin, urlparse, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from clause.fetching import MAX_DOWNLOAD_BYTES, _fetch_text, _head_ok, _http_get, _response_text
from clause.flows import _service_name
from clause.thirdparty import registrable_domain

# Discovery used to print these to stderr on every run; they are for debugging only.
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Priority-based regex patterns for privacy URL discovery.
# Lower index = higher priority. The resolver picks the URL matching the
# lowest-index pattern, so "privacy-policy" (idx 0) always beats a generic
# "privacy" (idx 7) hub page.
# ---------------------------------------------------------------------------
_PRIVACY_REGEX_PATTERNS = [
    # Spaces too, for link labels: "Privacy Policy" names the document as surely as "/privacy-policy".
    re.compile(r"privacy[-_\s]policy\b", re.IGNORECASE),     # 1. Target: Full legal text (also MediaWiki's Privacy_policy)
    re.compile(r"\bprivacy/policy\b", re.IGNORECASE),        # 2
    re.compile(r"privacy[-_]policy[-_][a-z]+", re.IGNORECASE),  # 3
    # The other standard names: zoom.com/.../privacy-statement/, microsoft's privacystatement.
    re.compile(r"privacy[-_\s]?(?:statement|notice)\b", re.IGNORECASE),
    re.compile(r"\bdata[-_]protection\b", re.IGNORECASE),    # 4
    # 5. The same in other languages, in URLs ("veri-politikasi") and anchors ("Gizlilik Politikası").
    #    No \b next to non-ASCII letters: the extension runs these in JavaScript, where \b is ASCII-only.
    re.compile(
        r"gizlilik|veri[-_\s]+politikas|aydınlatma[-_\s]+metni|aydinlatma[-_\s]+metni|\bkvkk\b"
        r"|datenschutz|privacidad|privacidade|confidentialit[eé]|informativa[-_\s]+(?:sulla[-_\s]+)?privacy"
        # Czech (seznam.cz's "ochrana-udaju"), Polish, Dutch, Russian.
        r"|ochran[auy][-_\s]+(?:osobn[ií]ch[-_\s]+)?[uú]daj|soukrom[ií]|prywatno[sś]|ochrona[-_\s]+danych"
        r"|privacyverklaring|privacybeleid|конфиденциальност|персональных[-_\s]+данных",
        re.IGNORECASE,
    ),
    re.compile(r"\bsecurity[-_]policy\b", re.IGNORECASE),    # 6
    re.compile(r"\blegal[-_]notice\b", re.IGNORECASE),       # 7
    re.compile(r"\bprivacy\b", re.IGNORECASE),               # 8. Target: Menu/Hub page
    re.compile(r"\blegal\b", re.IGNORECASE),                 # 9
    re.compile(r"\bterms\b", re.IGNORECASE),                 # 10
]

_PRIVACY_CUES = (
    "privacy",
    "privacy-policy",
    "privacy_notice",
    "privacy-notice",
    "gizlilik",
    "gizlilik-politik",
    "veri koruma",
    "privacidad",
    "politica de privacidad",
    "privacidade",
    "politica de privacidade",
    "datenschutz",
    "confidentialité",
    "politique de confidentialité",
    "informativa privacy",
    "informativa sulla privacy",
    "個人情報",
    "プライバシー",
    "隐私",
    "隱私",
    "개인정보",
    "privatsphäre",
    "ochrana osobních údajů",
    "ochrana-udaju",
    "soukromí",
    "prywatności",
    "privacyverklaring",
    "privacybeleid",
    "конфиденциальност",
    "персональных данных",
)

# Link labels that name the policy itself. "Notice" and "statement" are as standard as
# "policy" (mozilla.org, microsoft.com, github.com); "cookie settings" is not one.
_PRIVACY_KEYWORDS = [
    "privacy policy",
    "privacy-policy",
    "privacy notice",
    "privacy statement",
    # Full names in the languages discovery reads, so an exact label wins as in English. No
    # abbreviations: a keyword inside a longer label also earns a bonus.
    "gizlilik politikası",
    "datenschutzerklärung",
    "datenschutz",
    "política de privacidad",
    "política de privacidade",
    "politique de confidentialité",
    "informativa sulla privacy",
    "polityka prywatności",
    "privacyverklaring",
    "ochrana osobních údajů",
    "политика конфиденциальности",
]

_COMMON_PATHS = [
    "/privacy",
    "/privacy-policy",
    "/privacy_policy",
    "/legal/privacy",
    "/legal/privacy-policy",
    "/policies/privacy",
    "/en/privacy",
    "/en/privacy-policy",
    "/tr/gizlilik",
    "/tr/gizlilik-politikasi",
]

_TERMS_REGEX_PATTERNS = [
    # Spaces too, for link labels: cnn.com's "Terms of Use" on /terms must beat a podcast episode
    # at "/audio/podcasts/terms-of-service-with-clare-duffy".
    re.compile(r"terms[-_\s]?of[-_\s]?(?:service|use)\b", re.IGNORECASE),
    re.compile(r"terms[-_\s]?(?:and|&)[-_\s]?conditions\b", re.IGNORECASE),
    re.compile(r"\bterms/(?:service|use)\b", re.IGNORECASE),
    re.compile(r"\buser-agreement\b", re.IGNORECASE),
    re.compile(r"\b(?:tos|eula)\b", re.IGNORECASE),
    re.compile(r"\bconditions-of-use\b", re.IGNORECASE),
    # The same in other languages, in URLs ("kullanim-kosullari") and anchors ("Kullanım Koşulları").
    # No \b next to non-ASCII letters: the extension runs these in JavaScript, where \b is ASCII-only.
    re.compile(
        r"kullan[iı]m[-_\s]+(?:ko[sş]ullar|[sş]artlar)|hizmet[-_\s]+[sş]artlar|nutzungsbedingungen|\bagb\b"
        r"|t[eé]rminos[-_\s]+(?:y[-_\s]+condiciones|de[-_\s]+uso)|condiciones[-_\s]+(?:de[-_\s]+uso|generales)"
        r"|termos[-_\s]+de[-_\s]+uso|conditions[-_\s]+g[eé]n[eé]rales|\bcgu\b|termini[-_\s]+e[-_\s]+condizioni"
        # Czech (seznam.cz's "smluvni-podminky"), Polish, Dutch, Russian.
        r"|(?:smluvn[ií]|obchodn[ií]|v[sš]eobecn[eé])[-_\s]+podm[ií]nky|podm[ií]nky[-_\s]+(?:pou[zž]it[ií]|u[zž][ií]v[aá]n[ií])"
        r"|regulamin|warunki[-_\s]+(?:korzystania|u[zż]ytkowania)|gebruiksvoorwaarden|algemene[-_\s]+voorwaarden"
        r"|пользовательское[-_\s]+соглашение|условия[-_\s]+использования|правила[-_\s]+пользования",
        re.IGNORECASE,
    ),
    re.compile(r"\bterms\b", re.IGNORECASE),
    re.compile(r"\blegal\b", re.IGNORECASE),
]

_TERMS_CUES = (
    "terms",
    "user agreement",
    "user-agreement",
    # No "eula": cues match inside words ("santa-eulalia"); the \beula\b pattern finds the real ones.
    "conditions of use",
    "conditions-of-use",
    "kullanım koşulları",
    "kullanim-kosullari",
    "hizmet şartları",
    "términos",
    "terminos",
    "termos de uso",
    "nutzungsbedingungen",
    "conditions générales",
    "conditions d'utilisation",
    "termini e condizioni",
    "利用規約",
    "服务条款",
    "服務條款",
    "이용약관",
    "podmínky",
    "podminky",
    "regulamin",
    "voorwaarden",
    "пользовательское соглашение",
    "условия использования",
)

_TERMS_KEYWORDS = [
    "terms of service",
    "terms of use",
    "terms and conditions",
    "terms & conditions",
    "user agreement",
    # As for privacy: full names only (wp.pl labels its terms just "Regulamin").
    "kullanım koşulları",
    "allgemeine geschäftsbedingungen",
    "nutzungsbedingungen",
    "términos y condiciones",
    "términos de uso",
    "termos de uso",
    "conditions générales d'utilisation",
    "termini e condizioni",
    "regulamin",
    "algemene voorwaarden",
    "gebruiksvoorwaarden",
    "obchodní podmínky",
    "smluvní podmínky",
    "пользовательское соглашение",
]

_TERMS_COMMON_PATHS = [
    "/terms",
    "/terms-of-service",
    "/terms-of-use",
    "/terms-and-conditions",
    "/tos",
    "/legal/terms",
    "/legal/terms-of-service",
    "/policies/terms",
    "/en/terms",
    "/tr/kullanim-kosullari",
    # Last: often a hub, which the hub step follows (spotify.com's redirects to the user agreement).
    "/legal",
]


@dataclass(frozen=True)
class DocumentProfile:
    """Discovery cues for one legal document type.

    Patterns are ordered by priority (lower index wins), cues decide whether a
    URL or anchor is relevant at all, and keywords give an anchor-text bonus.
    """

    doc_type: str
    patterns: tuple[re.Pattern[str], ...]
    cues: tuple[str, ...]
    keywords: tuple[str, ...]
    common_paths: tuple[str, ...]


PROFILES: dict[str, DocumentProfile] = {
    "privacy": DocumentProfile(
        "privacy",
        tuple(_PRIVACY_REGEX_PATTERNS),
        _PRIVACY_CUES,
        tuple(_PRIVACY_KEYWORDS),
        tuple(_COMMON_PATHS),
    ),
    "terms": DocumentProfile(
        "terms",
        tuple(_TERMS_REGEX_PATTERNS),
        _TERMS_CUES,
        tuple(_TERMS_KEYWORDS),
        tuple(_TERMS_COMMON_PATHS),
    ),
}
DOC_TYPES: tuple[str, ...] = tuple(PROFILES)

_PRIVACY = PROFILES["privacy"]


def get_profile(doc_type: str) -> DocumentProfile:
    """Return the discovery profile for ``doc_type`` ("privacy" or "terms")."""
    try:
        return PROFILES[doc_type]
    except KeyError:
        raise ValueError(f"unknown doc_type {doc_type!r}; expected one of {DOC_TYPES}") from None


# Priority/discovery configurations
_NO_MATCH_PRIORITY = 999


def _is_document_like(s: str, profile: DocumentProfile = _PRIVACY) -> bool:
    """Heuristic check for document-type cues in a string.

    Args:
        s: The string to check.
        profile: Which document type's cues to look for. Defaults to privacy.

    Returns:
        True if any cue of the profile is found in the string, False otherwise.
    """
    s = (s or "").lower()
    return any(k in s for k in profile.cues)


def _light_verify(url: str) -> bool:
    """Low-cost check that a URL likely points to a privacy policy page.

    Args:
        url: The candidate URL to verify.

    Returns:
        True if the URL passes the lightweight HEAD existence probe, False otherwise.
    """
    return _head_ok(url, timeout=3)  # only check for existence


# Each check may wait up to its 3 s timeout, so one after another a few dead links
# stall discovery for seconds; checked together they cost about one round trip.
_VERIFY_WORKERS = 8


# A failed check is often a slow server, not a missing page (proton.me/legal/privacy once
# took 14 s, then 0.3 s): a better-ranked URL that failed gets one longer second look
# before a worse one wins.
_RECHECK_TIMEOUT = 10
_MAX_RECHECKS = 2


def _first_verified(urls: list[str]) -> str | None:
    """The first URL, in the given order, that passes the existence check."""
    if not urls:
        return None
    executor = ThreadPoolExecutor(max_workers=min(_VERIFY_WORKERS, len(urls)))
    failed: list[str] = []
    try:
        for url, ok in zip(urls, executor.map(_light_verify, urls)):
            if ok:
                break
            failed.append(url)
        else:
            return None
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    retry = failed[:_MAX_RECHECKS]
    if retry:
        with ThreadPoolExecutor(max_workers=len(retry)) as pool:
            for earlier, ok in zip(retry, pool.map(lambda u: _head_ok(u, timeout=_RECHECK_TIMEOUT), retry)):
                if ok:
                    return earlier
    return url


# booking.com lists 445 sitemaps, each with children of about 25,000 URLs: reading them all
# took over ten minutes of CPU. Sites list their main sitemaps first.
_MAX_SITEMAPS = 15


def _get_sitemaps_from_robots(base_url: str) -> list[str]:
    """Extract the first sitemap URLs from robots.txt; also try the default /sitemap.xml."""
    parsed = urlparse(base_url)
    robots = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    out: list[str] = []
    txt = _fetch_text(robots)
    if txt:
        for line in txt.splitlines():
            line = line.strip()
            if line.lower().startswith("sitemap:"):
                sm = line.split(":", 1)[1].strip()
                if sm and sm not in out:
                    out.append(sm)
                    if len(out) == _MAX_SITEMAPS:
                        break
    default_sm = f"{parsed.scheme}://{parsed.netloc}/sitemap.xml"
    if default_sm not in out:
        out.append(default_sm)
    seen, uniq = set(), []
    for u in out:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq


def _fetch_sitemap_urls(
    url: str, max_urls: int = 50, profile: DocumentProfile = _PRIVACY, _visited: set[str] | None = None
) -> list[str]:
    """Return URLs matching the profile found in the sitemap (gz and index supported)."""
    # Sitemap indexes can list themselves or each other; fetch each URL once.
    top = _visited is None
    visited = set() if top else _visited
    if url in visited:
        return []
    visited.add(url)
    r = _http_get(url)
    if not r:
        return []
    data = r.content
    # By the bytes, not the URL: requests already undoes Content-Encoding, and a compressed
    # sitemap can sit at a URL with no ".gz" ending.
    if data[:2] == b"\x1f\x8b":
        try:
            # Read one byte past the cap so a gzip bomb is refused, not inflated in memory.
            data = gzip.GzipFile(fileobj=io.BytesIO(data)).read(MAX_DOWNLOAD_BYTES + 1)
        except Exception:
            return []
        if len(data) > MAX_DOWNLOAD_BYTES:
            return []
    try:
        root = ET.fromstring(data)
    except Exception:
        return []
    # Any namespace or none: some sitemaps leave out the sitemaps.org one.
    locs = [el for el in root.iter() if isinstance(el.tag, str) and el.tag.rsplit("}", 1)[-1] == "loc"]
    urls: list[str] = []
    if root.tag.endswith("sitemapindex"):
        children = [(loc.text or "").strip() for loc in locs[:5]]

        def fetch(child: str) -> list[str]:
            return _fetch_sitemap_urls(child, max_urls=max_urls, profile=profile, _visited=visited)

        # The top index's children at once (spotify.com: 14 files, 5.4 s one by one). Nested
        # indexes stay sequential, so a walk never runs more than five threads.
        if top and len(children) > 1:
            with ThreadPoolExecutor(max_workers=len(children)) as pool:
                found = list(pool.map(fetch, children))
        else:
            found = map(fetch, children)
        for child_urls in found:
            urls.extend(child_urls)
            if len(urls) >= max_urls:
                break
    else:
        for loc in locs:
            u = (loc.text or "").strip()
            if u and _names_document(u, profile):
                urls.append(u)
                if len(urls) >= max_urls:
                    break
    seen, uniq = set(), []
    for u in urls:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq


def _path_part(url: str) -> str:
    """Path and query of ``url``: on "data-protection.example" the hostname would make every link match."""
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}"


# A policy's path segments are a few words each ("global-privacy-policy-statement"); a longer
# one is an article or listing whose title holds the words (booking.com's sitemap lists
# "private-tour-sintra-cape-town-privacy-policy-estoril").
_MAX_SLUG_WORDS = 6
_SLUG_WORD = re.compile(r"[^\W_]+")
# A file extension, with the language code booking.com puts before it (".ar.html").
_SLUG_EXTENSION = re.compile(r"(?:\.[a-z]{2}(?:-[a-z]{2,4})?)?\.(?:html?|php|aspx?|jsp)$", re.IGNORECASE)


# A news date in the path marks an article: corriere.it's sitemap has a medical Q&A at
# ".../22-04-13/tos/", where "tos" is "terapia ormonale sostitutiva". A full "2015-05-25" is
# left to the archive rule: slack.com dates its past policy versions that way.
_DATED_PATH = re.compile(r"/(?:\d{2}[-_]\d{2}[-_]\d{2}|(?:19|20)\d{2}/\d{2}/\d{2})(?=/|$)")


def _is_article_slug(url: str) -> bool:
    # Any segment, not only the last: ebay.com's sitemap has
    # "/b/Targus-Computer-Screen-Privacy-Filters-for-Universal/170597/bn_9026033".
    # Decoded first: "fran%C3%A7ais" is one word, not three.
    path = unquote(urlsplit(url).path)
    if _DATED_PATH.search(path):
        return True
    segments = path.split("/")
    return any(len(_SLUG_WORD.findall(_SLUG_EXTENSION.sub("", seg))) > _MAX_SLUG_WORDS for seg in segments)


# A past version, not the one in force: slack.com/policy-archives/terms-of-service-api/2015-05-25,
# avito.ru/legal/rules/terms-of-use-archive/v12032026/. Shared with the extension.
_ARCHIVE_SEGMENT = re.compile(
    r"(?:[a-z0-9_-]*[-_])?(?:archives?|archived)|(?:past|previous|prior|old)-versions?|\d{4}-\d{2}-\d{2}|(?:19|20)\d{6}",
    re.I,
)


def _is_archived(url: str) -> bool:
    return any(_ARCHIVE_SEGMENT.fullmatch(seg) for seg in unquote(urlsplit(url).path).split("/"))


_ABBREVIATIONS = ("tos", "eula", "agb", "cgu")
_ABBREVIATION = re.compile(r"\b(?:" + "|".join(_ABBREVIATIONS) + r")\b", re.IGNORECASE)
# An abbreviation is also a code: booking.com's "/airport/no/tos.ar.html" is Tromsø's airport,
# "/airport/de/agb.ar.html" Augsburg's. It names the document only at the root ("/agb") or in
# one of these folders ("/legal/tos/"), locale segments aside. Shared with the extension.
_LEGAL_FOLDERS = ("legal", "policies", "policy", "privacy", "terms")


def _abbreviation_in_place(segments: list[str]) -> bool:
    """Whether a path's segments hold an abbreviation where a site files its documents."""
    for i, seg in enumerate(segments):
        if seg in _ABBREVIATIONS:
            parents = [s for s in segments[:i] if s and not _LOCALE_SEGMENT.fullmatch(s)]
            if not parents or parents[-1] in _LEGAL_FOLDERS:
                return True
    return False


def _names_document(url: str, profile: DocumentProfile) -> bool:
    """Whether a sitemap URL's path names the document, not just mentions the word.

    A shop's sitemap is mostly listings ("/shop/privacy-cell-phone" on ebay.com), so a URL
    counts only through a policy-name pattern ("privacy-policy", "terms-of-service") or a
    segment that is the word itself ("/privacy", "/legal/terms.html", "/datenschutz").
    """
    if _is_article_slug(url):
        return False
    path = urlsplit(url).path
    segments = [_SLUG_EXTENSION.sub("", unquote(seg)).lower() for seg in path.split("/")]
    # The bare document word ("privacy", "terms") marks where generic mentions start.
    bare = _get_url_priority(profile.doc_type, profile)
    if _get_url_priority(path, profile) < bare:
        # An abbreviation names the document only as a whole segment ("/agb", "/legal/tos.html");
        # inside a slug it is a word of a title (ebay.com's "/b/AGB-Polyester-Clothing-for-Women",
        # a yandex.ru product "inflyunet-ehjr-stop-tos-30324").
        if _get_url_priority(_ABBREVIATION.sub("", path), profile) < bare or _abbreviation_in_place(segments):
            return True
    return any(seg in profile.cues for seg in segments)


def _get_url_priority(url: str, profile: DocumentProfile = _PRIVACY) -> int:
    """Return the priority index of a URL based on regex patterns. Lower is better.

    Args:
        url: The URL to evaluate.
        profile: Which document type's patterns to use. Defaults to privacy.

    Returns:
        The priority index (0-based) based on the matching regex pattern,
        or _NO_MATCH_PRIORITY if no pattern matches.
    """
    for idx, pattern in enumerate(profile.patterns):
        if pattern.search(url):
            return idx
    return _NO_MATCH_PRIORITY


def _collect_link_candidates(
    html_content: str,
    base_url: str,
    limit: int = 100,
    profile: DocumentProfile = _PRIVACY,
) -> list[tuple[str, str]]:
    """Collect all link candidates for the profile's document type from HTML.

    Args:
        html_content: The HTML page content to extract links from.
        base_url: The base URL of the page to resolve relative URLs.
        limit: Maximum number of candidate links to collect. Defaults to 100.
        profile: Which document type to collect links for. Defaults to privacy.

    Returns:
        Up to ``limit`` (full_url, anchor_text) tuples, de-duplicated, best-scoring first.
    """
    if not html_content:
        return []

    soup = BeautifulSoup(html_content, "html.parser")
    candidates: dict[str, str] = {}  # url -> best_anchor_text

    for a in soup.find_all("a", href=True):
        href = a["href"]
        try:
            full_url = _without_tracking(_without_default_port(urljoin(base_url, href)))
        except Exception as e:
            logger.debug("URL join error for %r: %s", href, e)
            continue

        if not full_url.startswith("http"):
            continue

        # Get anchor text
        anchor_text = (a.get_text(strip=True) or "").lower()

        # select candidates based on privacy-likeness or priority instead of just any link
        # An article's URL alone does not make it a candidate; its link text still can.
        url_path = "" if _is_article_slug(full_url) else _path_part(full_url)
        url_priority = _get_url_priority(url_path, profile)
        anchor_priority = _get_url_priority(anchor_text, profile)
        if (
            _is_document_like(url_path, profile)
            or _is_document_like(anchor_text, profile)
            or url_priority < _NO_MATCH_PRIORITY
            or anchor_priority < _NO_MATCH_PRIORITY
        ):
            existing = candidates.get(full_url, "")
            if (
                not existing
                or (any(kw in anchor_text for kw in profile.keywords) and not any(kw in existing for kw in profile.keywords))
            ):
                candidates[full_url] = anchor_text

    # Keep the best-scoring links, not the first ones: footer links come last, and a site
    # about privacy can have more than `limit` links that mention it before the footer.
    ranked = sorted(candidates.items(), key=lambda c: _score_candidate(c[0], c[1], profile, base_url))
    return ranked[:limit]


_MAX_LABEL_WORDS = 8
# "Our Privacy Policy" names the site's own policy as plainly as "Privacy Policy" does; on
# termly.io it must beat "Privacy Policy Generator", which only contains the keyword.
_LEADING_FILLER = re.compile(r"^(?:(?:view|read|see|our|the|your)\s+)+")


def _score_candidate(
    url: str,
    anchor_text: str = "",
    profile: DocumentProfile = _PRIVACY,
    site: str | None = None,
) -> tuple[int, int, int]:
    """Score a candidate URL and anchor text.

    Args:
        url: The candidate URL to score.
        anchor_text: The anchor text associated with the candidate URL. Defaults to "".
        profile: Which document type to score for. Defaults to privacy.
        site: The page the link was found on; links to another site rank after its own.

    Returns:
        A tuple of (off_site, priority_index, anchor_bonus) where lower values are better.
        off_site is 1 for a link to another registrable domain than ``site`` or to a past
        version ("/policy-archives/", "/2015-05-25"). The priority
        is the better of the URL's and the anchor text's, so "Privacy Policy" on "/p/123"
        beats a bare "/legal". anchor_bonus is -2 if the anchor is exactly one of the
        profile's keywords, -1 if it contains one, otherwise 0.
    """
    anchor_lower = (anchor_text or "").lower()
    # Only a label counts ("Privacy Policy", "Gizlilik Politikası"): a card whose text says
    # "a privacy-first platform" (github.com's homepage) is not a link to a policy.
    label = anchor_lower if len(anchor_lower.split()) <= _MAX_LABEL_WORDS else ""
    url_priority = _NO_MATCH_PRIORITY if _is_article_slug(url) else _get_url_priority(_path_part(url), profile)
    priority = min(url_priority, _get_url_priority(label, profile))
    # A reCAPTCHA notice links "Google Privacy Policy" on many sites; it is not the site's own.
    # A past version is not the one in force either: both rank last and are never trusted unchecked.
    off_site = int(
        _is_archived(url)
        or site is not None
        and registrable_domain(urlsplit(url).hostname or "") != registrable_domain(urlsplit(site).hostname or "")
    )
    anchor_bonus = 0

    # Explicit anchor text ("privacy policy", "terms of service") beats a URL-only match
    if _LEADING_FILLER.sub("", anchor_lower.strip()) in profile.keywords:
        # "Privacy policy" beats "Donor privacy policy" (wikipedia.org lists both).
        anchor_bonus = -2
    elif any(kw in anchor_lower for kw in profile.keywords):
        anchor_bonus = -1  # Lower is better, so -1 boosts the score

    return (off_site, priority, anchor_bonus)


def _without_default_port(url: str) -> str:
    """The URL without an explicit default port, as browsers write it.

    n11.com redirects to "https://www.n11.com:443/", so every relative link on the page would
    carry ":443" into the report, the cache key and comparisons with the same page without it.
    """
    parts = urlsplit(url)
    default = {"http": 80, "https": 443}.get(parts.scheme)
    if default is None or parts.port != default:
        return url
    host = parts.netloc.rsplit(":", 1)[0]
    return urlunsplit(parts._replace(netloc=host))


# Campaign and click tags, not part of the page: linkedin.com's footer links
# "/legal/privacy-policy?trk=...", microsoft.com's "/privacy?icid=DSM_Footer_Company_Privacy".
# Left on, one page counts as several in the cache and in change tracking. Mirrored in the extension.
_TRACKING_PARAM = re.compile(r"utm_\w+|icid|trk|gclid|fbclid|msclkid|mc_[ce]id|_hs(?:enc|mi)", re.IGNORECASE)


def _without_tracking(url: str) -> str:
    """The URL without tracking parameters; the others are kept as they were spelled."""
    parts = urlsplit(url)
    pairs = parts.query.split("&") if parts.query else []
    kept = [p for p in pairs if not _TRACKING_PARAM.fullmatch(unquote(p.split("=", 1)[0]))]
    return url if len(kept) == len(pairs) else urlunsplit(parts._replace(query="&".join(kept)))


def _home_tiebreak(url: str, profile: DocumentProfile) -> tuple[bool, bool, bool, int]:
    """Among a homepage's equally scored links: not the other document, one that names this one,
    a whole page, the shorter path.

    stripe.com labels "/privacy" "Privacy and terms" and its services agreement "/legal/ssa"
    "Product terms"; coinbase.com labels its hub "/legal" "Legal & privacy" and "/legal/privacy"
    "Privacy"; mailchimp.com's footer lists "/legal/promotional-offer-terms/#Promotional_14-Day..."
    before "/legal/terms/". A hub's links keep page order instead (see _past_hub).
    """
    names_this = _names_document(url, profile)
    other = not names_this and any(_names_document(url, p) for p in PROFILES.values() if p is not profile)
    return other, not names_this, "#" in url, len(_SLUG_WORD.findall(urlsplit(url).path))


def _pick_best_verified_candidate(
    candidates: list[tuple[str, str]],
    max_verify: int = 5,
    profile: DocumentProfile = _PRIVACY,
    site: str | None = None,
) -> str | None:
    """Score candidates, verify top ones, and return the best verified candidate URL.

    Args:
        candidates: A list of (url, anchor_text) candidates.
        max_verify: Maximum number of candidates to verify. Defaults to 5.
        profile: Which document type to rank for. Defaults to privacy.
        site: The page the links came from, so its own links rank first.

    Returns:
        The best verified document URL, or None if no candidate is verified.
    """
    if not candidates:
        return None

    scored = sorted(
        ((url, text, _score_candidate(url, text, profile, site)) for url, text in candidates),
        key=lambda x: (x[2], *_home_tiebreak(x[0], profile)),
    )

    # Verify the top candidates in rank order; one that already scores very well is
    # taken without a check (sorting puts it first, so nothing is verified then).
    to_verify: list[str] = []
    trusted = None
    for url, _text, score in scored[:max_verify]:
        # Only the site's own link is trusted unchecked: an off-site one may be a partner's policy.
        if score[0] == 0 and score[1] <= 1:
            trusted = url
            break
        to_verify.append(url)
    best = _first_verified(to_verify) or trusted
    if best:
        logger.debug("Selected %s from %d candidates", best, len(candidates))
    return best


_HUB_MAX_CHARS = 5000


# Words every privacy policy or terms page uses, in the languages discovery knows. A sitemap
# match is judged by its URL alone, and a listing's slug can hold the word: booking.com's
# Tromso airport page ("/airport/no/tos.ar.html"), a yandex.ru pharmacy product
# ("...-stop-tos-30324"). Their text has none of these words; every policy measured had dozens.
_POLICY_WORDS = re.compile(
    r"privacy|personal (?:data|information)|terms|agree|liabilit"
    r"|privacidad|privacidade|datos personales|dados pessoais|t[ée]rminos|termos|condiciones|condi[çc][õo]es"
    r"|confidentialit|données personnelles|conditions|datenschutz|privatsphäre|personenbezogen|bedingungen|haftung"
    r"|riservatezza|dati personali|termini|condizioni|persoonsgegevens|voorwaarden"
    r"|prywatno|dane osobowe|regulamin|warunki|gizlilik|veri koruma|ki[şs]isel|ko[şs]ul|[şs]artlar|s[öo]zle[şs]me"
    r"|osobn[ií]ch [uú]daj|soukrom|podm[ií]nk"
    r"|конфиденциальн|персональн|соглашени|услови|ответственност"
    r"|الخصوصية|البيانات الشخصية|شروط|个人信息|隐私|隱私|個人資料|個人資訊|條款|条款|個人情報|プライバシー|規約|개인정보|약관",
    re.IGNORECASE,
)
# Text this long is enough to judge; shorter (or none, as on pages built by script) is not.
_JUDGE_MIN_CHARS = 1000
# A sitemap full of matching listings must not cost a page fetch each.
_MAX_OFF_TOPIC = 3


# Sitemaps read at once. Each may be an index whose children are read at once too.
_SITEMAP_BATCH = 3
# A leading locale segment: "ru", "ar_eg", "de-de", "pt-BR".
_LOCALE_SEGMENT = re.compile(r"[a-z]{2}(?:[-_][a-z]{2})?", re.IGNORECASE)


def _default_locale(url: str) -> str:
    """The same page without a leading locale segment, if it exists; otherwise the URL itself.

    A sitemap sample can hold one locale only: adobe.com's first lists "/ru/privacy/policy.html",
    canva.com's "/ar_eg/policies/privacy-policy/". Requests ask for English, and the page without
    the prefix is the site's default.
    """
    parts = urlsplit(url)
    first, _, rest = parts.path.lstrip("/").partition("/")
    if not rest or not _LOCALE_SEGMENT.fullmatch(first):
        return url
    plain = urlunsplit(parts._replace(path="/" + rest))
    return plain if _head_ok(plain) else url
_ARTICLE_SECTION = re.compile(r"help|blog|news|support|faq|community|articles?|stories|press", re.IGNORECASE)


def _in_article_section(url: str) -> bool:
    return any(_ARTICLE_SECTION.fullmatch(seg) for seg in urlsplit(url).path.split("/"))


def _off_topic(url: str) -> bool:
    """True when the page has text enough to judge and none of it is policy vocabulary."""
    resp = _http_get(url)
    text = (_response_text(resp) or "") if resp else ""
    return len(text) >= _JUDGE_MIN_CHARS and not _POLICY_WORDS.search(text)


_MAX_PARENT_TRIES = 2


def _parent_document(
    links: list[tuple[str, str]], profile: DocumentProfile, site: str, hub_score: tuple[int, int, int]
) -> str | None:
    """A link on a hub to the parent company's document that covers this site, if any.

    mailchimp.com's /legal/ hub links "Privacy" to Intuit's statement. A reCAPTCHA notice
    links Google's "Privacy Policy" just as plainly, so the page must name this site.
    """
    if not (brand := _service_name(site)):
        return None
    names_site = re.compile(rf"\b{re.escape(brand)}\b", re.IGNORECASE)
    bare = _get_url_priority(profile.doc_type, profile)
    scored = sorted(
        (score, u)
        for u, t in links
        if (score := _score_candidate(u, t, profile, site))[0] == 1
        and not _is_archived(u)
        and score[1] <= bare
        and score[1:] < hub_score[1:]
    )
    for _score, u in scored[:_MAX_PARENT_TRIES]:
        resp = _http_get(u)
        if resp and names_site.search(_response_text(resp) or ""):
            return u
    return None


def _past_hub(url: str, anchor_text: str, profile: DocumentProfile, site: str) -> str:
    """The document a weak pick links to, or the pick itself.

    A pick whose only evidence is the bare word ("Privacy & terms" on dropbox.com's /terms,
    "Legal" on slack.com) is often a hub that links the document. Its page is fetched once
    and a clearly better link on it wins; strong picks are returned without a fetch.
    """
    score = _score_candidate(url, anchor_text, profile, site)
    bare = _get_url_priority(profile.doc_type, profile)
    others = [p for p in PROFILES.values() if p.doc_type != profile.doc_type]
    # An exact label ("Privacy Policy") is strong evidence however generic the URL is; a label
    # that names both documents is not (whatsapp.com's "/legal/" hub, "Terms & Privacy Policy").
    label = anchor_text.lower()
    both = any(_get_url_priority(label, o) <= _get_url_priority(o.doc_type, o) for o in others)
    strong_url = not _is_article_slug(url) and _get_url_priority(_path_part(url), profile) < bare
    if score[2] <= -2 or strong_url or (score[1] < bare and not both):
        return url
    if not (resp := _http_get(url)):
        # Unread, a link that names the other document is that document: dropbox.com's
        # "Privacy & terms" on /terms, when the site throttles the second request.
        if any(_names_document(url, o) for o in others) and not _names_document(url, profile):
            origin = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
            return _first_verified([origin + p for p in profile.common_paths]) or url
        return url
    # A long page is the document itself, named in words the patterns lack (amazon.com's
    # "Conditions of Use"), unless its URL names the other document type (dropbox.com's
    # /terms when looking for the privacy policy). Hubs measured under 2,100 characters,
    # documents over 9,000.
    # Judged by where it landed: /terms may redirect to the privacy policy itself.
    landed = resp.url or url
    wrong_type = any(_names_document(landed, o) for o in others) and not _names_document(landed, profile)
    if len(_response_text(resp) or "") >= _HUB_MAX_CHARS and not wrong_type:
        return url
    here = urldefrag(landed)[0].rstrip("/")
    # Same host as the hub or the site: legal.yahoo.com's terms link a regional shop's
    # terms (tw.buy.yahoo.com) under an exact "Terms of Service" label.
    hosts = {urlsplit(landed).hostname, urlsplit(site).hostname}
    links = _collect_link_candidates(resp.text, landed, limit=100, profile=profile)
    # Ties keep page order: a hub lists its main document first (slack.com: user terms, then API terms).
    better = sorted(
        (
            (_score_candidate(u, t, profile, site), u)
            for u, t in links
            # A link to a section of this page ("/legal/#privacy") is the same document.
            if urldefrag(u)[0].rstrip("/") != here and urlsplit(u).hostname in hosts
        ),
        key=lambda pair: pair[0],
    )
    # Every target is checked, even a strong one: a dead link must not replace a live hub.
    # A hub served in the visitor's language (spotify.com's, in Turkey) links that locale's copy.
    if target := _first_verified([u for s, u in better if s < score][:5]):
        return _default_locale(target)
    return _parent_document(links, profile, site, score) or url


def resolve_document_url(input_url: str, doc_type: str = "privacy") -> tuple[str, str | None]:
    """Resolve a likely legal document URL using link-based discovery, sitemaps, or common paths.

    Args:
        input_url: The site or document URL to start from.
        doc_type: "privacy" or "terms".

    Returns:
        A tuple of (resolved_url, original_input_url).

    Raises:
        ValueError: If ``doc_type`` is unknown.
    """
    profile = get_profile(doc_type)

    parsed = urlparse(input_url)

    # If input already looks like the requested document. Only the path and query count:
    # a hostname such as privacyguides.org says nothing about the page.
    if _is_document_like(f"{parsed.path}?{parsed.query}", profile):
        return input_url, None

    base = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")

    # === PHASE 1: Link-based discovery ===
    # Collect links from input page and homepage
    candidates_set: dict[str, str] = {}  # url -> anchor_text
    # Links are judged against the site the page landed on: zoom.us redirects to zoom.com,
    # whose own links would otherwise all count as another site's.
    site = base

    # "https://site.com/" and its root are one page: fetch it once.
    for page_url in [input_url] if input_url.rstrip("/") == base else [input_url, base]:
        if not (resp := _http_get(page_url)):
            continue
        site = resp.url

        for url, text in _collect_link_candidates(resp.text, resp.url, limit=100, profile=profile):
            candidates_set.setdefault(url, text)

    if candidates_set:
        candidates_list = [(url, text) for url, text in candidates_set.items()]
        best_url = _pick_best_verified_candidate(candidates_list, max_verify=5, profile=profile, site=site)
        if best_url:
            return _past_hub(best_url, candidates_set[best_url], profile, site), input_url

    # === PHASE 2: Sitemap-based discovery ===
    sitemaps = _get_sitemaps_from_robots(base)
    sectional: list[list[str]] = []
    # A few sitemaps at once, ranked together: canva.com's first holds only help articles
    # ("/help/updates-to-privacy-policy/"), its second the policies.
    for start in range(0, len(sitemaps), _SITEMAP_BATCH):
        batch = sitemaps[start : start + _SITEMAP_BATCH]
        with ThreadPoolExecutor(max_workers=len(batch)) as pool:
            lists = list(pool.map(lambda sm: _fetch_sitemap_urls(sm, max_urls=50, profile=profile), batch))
        # A section's own sitemap (nytimes.com's /wirecutter/sitemapindex.xml) lists the documents
        # of that section alone: they wait until the site's common paths are tried.
        own = {u for sm, urls in zip(batch, lists) for u in urls if not _in_sitemap_folder(u, sm)}
        sectional.append([u for urls in lists for u in urls if u not in own])
        if cand := _sitemap_pick([u for urls in lists for u in urls if u in own], profile, base):
            return cand, input_url

    # === PHASE 3: Common paths (last resort) ===
    if candidate_url := _first_verified([base + path for path in profile.common_paths]):
        logger.debug("Found via common path: %s", candidate_url)
        return _past_hub(candidate_url, "", profile, base), input_url

    # Batch by batch, as above: each gets its own allowance of off-topic pages.
    for urls in sectional:
        if cand := _sitemap_pick(urls, profile, base):
            return cand, input_url
    return input_url, None


def _in_sitemap_folder(url: str, sitemap: str) -> bool:
    """Whether ``url`` lies under the folder of a sitemap filed below the root ("/wirecutter/")."""
    folder = urlsplit(sitemap).path.rsplit("/", 1)[0]
    # A locale folder ("/en/sitemap.xml") is the whole site in one language, not a section.
    if not folder or _LOCALE_SEGMENT.fullmatch(folder.strip("/")):
        return False
    return urlsplit(url).path.startswith(folder + "/")


def _sitemap_pick(urls: list[str], profile: DocumentProfile, base: str) -> str | None:
    """The best live, on-topic document among sitemap URLs, as its default-locale copy."""
    # Sitemap order says nothing: a "/blog/privacy-tips" post can come before "/privacy-policy".
    # Among equals a page outside a help or news section wins, then the shorter path: adobe.com
    # lists "/privacy/policy-youngerusers.html" before "/privacy/policy.html".
    found = sorted(
        dict.fromkeys(urls),
        key=lambda u: (
            _score_candidate(u, "", profile, base),
            _in_article_section(u),
            len(_SLUG_WORD.findall(urlsplit(u).path)),
        ),
    )
    for _ in range(_MAX_OFF_TOPIC):
        if not (cand := _first_verified(found)):
            break
        if not _off_topic(cand):
            logger.debug("Found via sitemap: %s", cand)
            return _default_locale(cand)
        found = found[found.index(cand) + 1 :]
    return None


def resolve_privacy_url(input_url: str) -> tuple[str, str | None]:
    """Resolve a likely privacy policy URL (see ``resolve_document_url``)."""
    return resolve_document_url(input_url, "privacy")
