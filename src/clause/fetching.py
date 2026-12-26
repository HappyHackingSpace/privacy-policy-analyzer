"""HTTP and browser-based fetching of policy page content."""

import re
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup

from clause.netguard import ensure_public_url


# Selenium timeouts (seconds)
_SELENIUM_PAGE_LOAD_TIMEOUT = 10
_SELENIUM_WAIT_TIMEOUT = 5

# Minimum character thresholds for extracted text
_MIN_TEXT_LENGTH_MAIN = 100    # <main> tag must exceed this to be considered valid
_MIN_TEXT_LENGTH_POLICY = 400  # extracted policy text must exceed this to be kept
# trafilatura drops the text of <time> elements, which loses "Last updated: <time>...</time>"
# dates (seen on duckduckgo.com/terms). Unwrapping the tag keeps its text in place.
_TIME_TAG = re.compile(rb"</?time\b[^>]*>", re.IGNORECASE)

_DEFAULT_HEADERS = {
    # Site operators look this up when they see the requests in their logs.
    "User-Agent": "clause (+https://github.com/HappyHackingSpace/clause)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


class _PublicOnlyAdapter(HTTPAdapter):
    """Checks every outgoing request, so redirects cannot reach internal hosts."""

    def send(self, request, *args, **kwargs):  # type: ignore[no-untyped-def]
        ensure_public_url(request.url or "")
        return super().send(request, *args, **kwargs)


# Every download goes through this session, so one switch guards them all.
_session = requests.Session()
_public_only = False


def set_public_only(enabled: bool) -> None:
    """Restrict all fetches to public addresses (for servers handling untrusted URLs).

    Also disables the Selenium fallback, whose browser cannot be guarded the same way.
    """
    global _session, _public_only
    _session = requests.Session()
    _public_only = enabled
    if enabled:
        adapter = _PublicOnlyAdapter()
        _session.mount("http://", adapter)
        _session.mount("https://", adapter)


def _http_get(url: str, timeout: int = 5) -> requests.Response | None:
    """HTTP GET with basic headers and redirects allowed.

    Args:
        url: The target URL to send the GET request to.
        timeout: Timeout in seconds for the request. Defaults to 5.

    Returns:
        The requests.Response object if status is OK (< 400) and contains text,
        otherwise None.
    """
    return _http_fetch(url, timeout)[0]


def _http_fetch(url: str, timeout: int = 5) -> tuple[requests.Response | None, int | None]:
    """``_http_get`` plus the status code, so a caller can tell a refusal from a dropped connection.

    The status is None when no response arrived (connection error, timeout, refused address).
    """
    try:
        r = _session.get(
            url,
            timeout=timeout,
            allow_redirects=True,
            headers=_DEFAULT_HEADERS,
            stream=True,
        )
        with r:
            if r.status_code >= 400 or (body := _read_capped(r, timeout)) is None:
                return None, r.status_code
        # Hand back a normal response: .text, .content and .json() read the capped body.
        r._content = body
        r.encoding = _encoding(r, body)
        return (r if r.text else None), r.status_code
    except Exception:
        return None, None


def _encoding(r: requests.Response, body: bytes) -> str | None:
    """The response's encoding, with UTF-8 for text that declares no charset and decodes as UTF-8.

    requests falls back to ISO-8859-1 for text/* without a charset (the App Store sends plain
    "text/html"), which turns every curly quote into mojibake. UTF-8 decoding fails on almost
    any other encoding's non-ASCII bytes, so a successful decode is a safe signal.
    """
    if "charset" in r.headers.get("Content-Type", "").lower():
        return r.encoding
    try:
        body.decode("utf-8")
    except UnicodeDecodeError:
        return r.encoding
    return "utf-8"


# URLs can come from untrusted API callers: cap what one download may cost.
# Legal pages are well under 2 MB; large homepages (netflix.com) are about 0.7 MB.
MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024
_MAX_DOWNLOAD_SECONDS = 30


def _read_capped(r: requests.Response, timeout: float) -> bytes | None:
    """Body up to MAX_DOWNLOAD_BYTES (after content decoding), or None if larger or too slow.

    ``timeout`` only bounds each socket read, so a trickling server also gets an overall deadline.
    """
    deadline = time.monotonic() + max(timeout, _MAX_DOWNLOAD_SECONDS)
    body = bytearray()
    for chunk in r.iter_content(64 * 1024):
        body += chunk
        if len(body) > MAX_DOWNLOAD_BYTES or time.monotonic() > deadline:
            return None
    return bytes(body)


def _fetch_text(url: str, timeout: int = 5) -> str | None:
    """Fetch raw text content via GET.

    Args:
        url: The target URL to fetch text from.
        timeout: Timeout in seconds for the request. Defaults to 5.

    Returns:
        The response text content as a string, or None if the request failed.
    """
    r = _http_get(url, timeout=timeout)
    return r.text if r else None


def _head_ok(url: str, timeout: int = 3) -> bool:
    """Lightweight existence probe using HEAD; redirects considered OK.

    Args:
        url: The target URL to probe.
        timeout: Timeout in seconds for the request. Defaults to 3.

    Returns:
        True if the URL exists and returns a successful status code (2xx) or
        a redirect status code (3xx), False otherwise.
    """
    try:
        r = _session.head(
            url,
            timeout=timeout,
            allow_redirects=True,
            headers=_DEFAULT_HEADERS,
        )
        ok = _exists(r.status_code) and not _redirected_to_error(r)
        # Some servers and CDNs refuse HEAD but serve GET (help.netflix.com: 403), fail on it
        # (n11.com: 520), or redirect HEAD alone to an error page (airbnb.com's /terms, served to
        # GET as a help article). A page missing outright (a 404 with no redirect) costs no second request.
        if r.status_code in _HEAD_REFUSED or r.status_code >= 500 or (getattr(r, "history", None) and not ok):
            # Stream so only the headers are read.
            with _session.get(
                url, timeout=timeout, allow_redirects=True, headers=_DEFAULT_HEADERS, stream=True
            ) as r:
                return _exists(r.status_code) and not _redirected_to_error(r)
        return ok
    except Exception:
        return False


_HEAD_REFUSED = {403, 405, 501}

# Soft 404s: paypal.com answers a missing /terms with a 200 on /workingcapital/error?type=404.
_ERROR_PAGE = re.compile(r"(?:^|[/_.?=&-])(?:404|not[-_]?found|error)(?:$|[/_.?=&-])", re.I)


def _redirected_to_error(response: Any) -> bool:
    """True when redirects ended on a page whose URL names an error."""
    if not getattr(response, "history", None):
        return False
    final = urlsplit(getattr(response, "url", "") or "")
    return bool(_ERROR_PAGE.search(final.path) or _ERROR_PAGE.search(final.query))


def _exists(status_code: int) -> bool:
    return 200 <= status_code < 300 or status_code in (301, 302, 303, 307, 308)


def _extract_text_http(url: str) -> str | None:
    """Fetch text from <main> tag, fallback to <body>.

    Args:
        url: The target URL to extract text from.

    Returns:
        The extracted policy text if its length is greater than or equal to
        _MIN_TEXT_LENGTH_POLICY, otherwise None.
    """
    r = _http_get(url)
    return _response_text(r) if r else None


def _response_text(r: requests.Response) -> str | None:
    """The document text of an HTML response, or None if too short to be a policy."""
    trafilatura = _trafilatura()
    if trafilatura:
        try:
            text = trafilatura.extract(_TIME_TAG.sub(b"", r.content), include_formatting=False) or ""
            t = text.strip()
            return t if len(t) >= _MIN_TEXT_LENGTH_POLICY else None
        except Exception:
            pass

    soup = BeautifulSoup(r.text, "html.parser")

    # Extraction Logic: Prefer <main>, fallback to <body>
    content_element = soup.find("main")
    if not content_element or not content_element.get_text(strip=True):
        content_element = soup.find("body")

    t = content_element.get_text("\n").strip() if content_element else ""
    return t if len(t) >= _MIN_TEXT_LENGTH_POLICY else None


def extractor_id() -> str:
    """Names the text extractor and its version, so text cached by another one is not reused."""
    trafilatura = _trafilatura()
    return f"trafilatura-{trafilatura.__version__}" if trafilatura else "bs4"


def _trafilatura():
    # Imported on first fetch: it costs about 0.25 s, which commands that never fetch should not pay.
    try:
        import trafilatura
    except ImportError:
        return None
    return trafilatura


# chromedriver_autoinstaller checks for the driver folder, then creates it without
# exist_ok: two documents falling back at once would crash one of them.
_driver_install_lock = threading.Lock()


def fetch_content_with_selenium(url: str) -> str | None:
    """Return visible text using headless Chrome; robust for dynamic pages."""
    if _public_only:
        return None
    # Imported here: Selenium is a fallback and costs about 0.3 s to import.
    import chromedriver_autoinstaller
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait

    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-extensions")
    opts.add_argument(
        "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36"
    )
    opts.add_argument("--blink-settings=imagesEnabled=false")  # do not load images
    opts.page_load_strategy = "eager"  # do not wait for full load
    driver = None
    try:
        # Inside the try: a missing Chrome or a failed driver download is a fetch
        # failure, not a crash.
        with _driver_install_lock:
            chromedriver_autoinstaller.install()
        driver = webdriver.Chrome(options=opts)
        driver.set_page_load_timeout(_SELENIUM_PAGE_LOAD_TIMEOUT)
        driver.get(url)
        WebDriverWait(driver, _SELENIUM_WAIT_TIMEOUT).until(
            EC.presence_of_element_located((By.TAG_NAME, "body"))
        )

        # Selenium Extraction: Prefer <main>, fallback to <body>
        try:
            content_element = driver.find_element(By.TAG_NAME, "main")
            text = content_element.get_attribute("innerText")
            if text and len(text.strip()) > _MIN_TEXT_LENGTH_MAIN:
                return text
        except Exception:
            pass

        return driver.find_element(By.TAG_NAME, "body").get_attribute("innerText")
    except Exception:
        return None
    finally:
        if driver is not None:
            driver.quit()


def fetch_policy_text(url: str, prefer: str = "auto") -> str | None:
    """Fetch policy text using HTTP first; fallback to Selenium if needed."""
    if prefer in ("auto", "http"):
        t = _extract_text_http(url)
        if t:
            return t
        if prefer == "http":
            return None
    return fetch_content_with_selenium(url)
