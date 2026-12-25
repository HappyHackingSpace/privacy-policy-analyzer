"""HTTP API around ``analyze()`` for the browser extension and other clients.

Run with ``clause serve`` (or ``uvicorn clause.server:app``).
Run as ``clause serve``; needs the ``server`` extra (``uv sync --extra server``).

Analyses are slow and cost LLM tokens, so results come from the content-hash
cache whenever the policy text is unchanged, and uncached analyses are rate
limited per client. Every fetch is restricted to public addresses because the
URLs come from untrusted callers.
"""

import os
import threading
import time
from collections import defaultdict, deque
from typing import Any, Literal

import click
from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from clause import __version__
from clause.disclosures import DEFAULT_LAWS
from clause.analysis import analyze
from clause.badge import render_badge
from clause.cache import AnalysisCache
from clause.discovery import DOC_TYPES, resolve_document_url
from clause.fetching import set_public_only
from clause.find import find_documents
from clause.history import document_history
from clause.models import AnalyzerError
from clause.netguard import UnsafeURLError, ensure_public_url
from clause.prompts import normalize_language
from clause.questions import ask
from clause.stores import check_policy, parse_store_url, store_label
from clause.tosdr import lookup_tosdr

__all__ = ["CLIENT_HEADER", "app", "create_app", "main"]

_ERROR_STATUS = {"not_found": 404, "fetch_failed": 502, "no_chunks": 422, "no_valid_scores": 502, "reply_limit": 502}

# Required on /v1 calls. A web page cannot add it to an <img> or form request, and a
# fetch() with it needs a CORS preflight that only extension origins pass, so other
# sites cannot make a visitor's local server spend their LLM budget.
CLIENT_HEADER = "X-Clause-Client"
# Every request costs outbound traffic (discovery, fetches, ToS;DR) even before the
# LLM runs, so all requests share a looser limit than uncached analyses.
_REQUESTS_PER_ANALYSIS = 5


class _RateLimited(Exception):
    """Raised from the progress callback to stop before any LLM call."""


class _RateLimiter:
    """Sliding-window limit of ``limit`` events per ``window`` seconds per key."""

    def __init__(self, limit: int, window: float = 3600.0) -> None:
        self.limit = limit
        self.window = window
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        if self.limit <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            q = self._events[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            return True



class AskRequest(BaseModel):
    url: str = Field(..., description="Site homepage or direct document URL")
    q: str = Field(..., min_length=1, max_length=500, description="The question, in plain words")
    doc_type: Literal["privacy", "terms"] = "privacy"

def create_app(
    cache: AnalysisCache | None = None,
    *,
    analyses_per_hour: int | None = None,
    public_only: bool = True,
) -> FastAPI:
    """Build the API app.

    Args:
        cache: Cache to use; defaults to ``AnalysisCache()`` (``$CLAUSE_CACHE_DIR``).
        analyses_per_hour: Uncached analyses allowed per client IP per hour;
            defaults to ``$CLAUSE_RATE_LIMIT`` or 20. 0 disables the limit.
        public_only: Refuse non-public destinations (keep on for any exposed server).
    """
    cache = cache or AnalysisCache()
    limit = int(os.getenv("CLAUSE_RATE_LIMIT", "20")) if analyses_per_hour is None else analyses_per_hour
    limiter = _RateLimiter(limit)
    request_limiter = _RateLimiter(limit * _REQUESTS_PER_ANALYSIS)
    set_public_only(public_only)

    app = FastAPI(title="Clause API", version=__version__)
    # Browser extensions call from their own origins; no cookies are involved.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(chrome-extension|moz-extension|safari-web-extension)://.*$",
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/v1/badge.svg", response_class=Response)
    def badge_endpoint(
        url: str = Query(..., description="Site homepage, as analyzed before"),
        doc_type: str = Query("privacy", pattern="^(privacy|terms)$"),
    ) -> Response:
        # Read-only: no header check or rate limit needed, because a badge never starts an analysis.
        latest = cache.get_latest(url, doc_type)
        svg = render_badge("privacy policy" if doc_type == "privacy" else "terms", (latest or {}).get("grade"))
        return Response(
            svg,
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=3600", "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"},
        )

    @app.get("/v1/analyze")
    def analyze_endpoint(
        request: Request,
        url: str = Query(..., description="Site homepage or direct document URL"),
        doc_type: str = Query("privacy", pattern="^(privacy|terms)$"),
        report: str = Query("summary", pattern="^(summary|detailed|full)$"),
        tosdr: bool = Query(False, description="Include the site's ToS;DR grade"),
        law: list[Literal["gdpr", "ccpa", "lgpd", "dpdp", "none"]] | None = Query(
            None, description="Privacy notice checklist to report; repeat for several (default: gdpr and ccpa)"
        ),
        lang: str | None = Query(
            None, max_length=40, description="Translate the findings (detailed or full report) into this language, such as Turkish"
        ),
        flows: bool = Query(False, description="Privacy policies: list the data practices (detailed or full report)"),
        client_header: str | None = Header(None, alias=CLIENT_HEADER, description="Any value; blocks cross-site requests"),
    ) -> dict[str, Any]:
        if not client_header:
            raise HTTPException(status_code=403, detail=f"missing {CLIENT_HEADER} header")
        client = request.client.host if request.client else "unknown"
        if not request_limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        if "://" not in url:
            url = f"https://{url}"
        try:
            ensure_public_url(url)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if law and "none" in law and len(set(law)) > 1:
            raise HTTPException(status_code=422, detail="law=none cannot be combined with a law")
        try:
            language = normalize_language(lang)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if language and report == "summary":
            raise HTTPException(status_code=422, detail="lang translates the findings, which only report=detailed or full shows")
        if flows and report == "summary":
            raise HTTPException(status_code=422, detail="flows adds data practices, which only report=detailed or full shows")

        spent = False
        # The data-practice extraction reports from its own thread while the chunks are scored.
        spending = threading.Lock()

        def on_progress(event: str, payload: dict[str, Any]) -> None:
            # Spend a rate-limit token only when the LLM is actually about to run, and at most
            # one per request: a translation of a cached result costs one, scoring plus its
            # translation or extraction costs one too.
            nonlocal spent
            uncached = (event == "analyze_start" and not payload.get("cached")) or event in (
                "translate_start",
                "flows_start",
            )
            if not uncached:
                return
            with spending:
                if not spent:
                    if not limiter.allow(client):
                        raise _RateLimited
                    spent = True

        try:
            result = analyze(
                url,
                doc_type=doc_type,
                fetch_method="http",
                cache=cache,
                on_progress=on_progress,
                laws=DEFAULT_LAWS if law is None else [x for x in law if x != "none"],
                language=language,
                flows=flows,
            )
        except _RateLimited:
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later") from None
        except AnalyzerError as exc:
            raise HTTPException(status_code=_ERROR_STATUS.get(exc.reason, 502), detail=exc.to_dict()) from exc
        out = result.to_dict(report=report)
        if tosdr:
            out["tosdr"] = lookup_tosdr(url)
        return out

    @app.post("/v1/ask")
    def ask_endpoint(
        request: Request,
        body: AskRequest,
        client_header: str | None = Header(None, alias=CLIENT_HEADER, description="Any value; blocks cross-site requests"),
    ) -> dict[str, Any]:
        # POST, not GET: the question can be personal, and access logs record query strings.
        if not client_header:
            raise HTTPException(status_code=403, detail=f"missing {CLIENT_HEADER} header")
        if not body.q.strip():
            raise HTTPException(status_code=400, detail="the question is empty")
        client = request.client.host if request.client else "unknown"
        if not request_limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        url = body.url if "://" in body.url else f"https://{body.url}"
        try:
            ensure_public_url(url)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # Every question reaches the model (twice when it is rewritten to search a document in
        # another language), so it always counts against the analysis limit, once.
        if not limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        try:
            return ask(url, body.q, doc_type=body.doc_type, fetch_method="http", cache=cache)
        except AnalyzerError as exc:
            raise HTTPException(status_code=_ERROR_STATUS.get(exc.reason, 502), detail=exc.to_dict()) from exc
        except RuntimeError as exc:
            # The model backends raise RuntimeError only for a missing API key; the message
            # names the server's environment, which callers do not need.
            raise HTTPException(status_code=502, detail={"reason": "model_not_configured"}) from exc

    @app.get("/v1/history")
    def history_endpoint(
        request: Request,
        url: str = Query(..., description="Site homepage or direct document URL"),
        doc_type: str = Query("privacy", pattern="^(privacy|terms)$"),
        since: str | None = Query(None, pattern=r"^\d{4}(-\d{2}(-\d{2})?)?$", description="YYYY, YYYY-MM or YYYY-MM-DD"),
        limit: int = Query(12, ge=2, le=50, description="Most captures to compare"),
        client_header: str | None = Header(None, alias=CLIENT_HEADER, description="Any value; blocks cross-site requests"),
    ) -> dict[str, Any]:
        if not client_header:
            raise HTTPException(status_code=403, detail=f"missing {CLIENT_HEADER} header")
        client = request.client.host if request.client else "unknown"
        if not request_limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        if "://" not in url:
            url = f"https://{url}"
        try:
            ensure_public_url(url)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # No model, but up to 50 archive downloads: it counts like an analysis, so one
        # caller cannot get this server's address blocked by the archive.
        if not limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        report = document_history(resolve_document_url(url, doc_type)[0], since=since, limit=limit, cache=cache)
        if report["status"] != "ok":
            raise HTTPException(status_code=503, detail="the Wayback Machine could not be reached; try again later")
        return report

    @app.get("/v1/find")
    def find_endpoint(
        request: Request,
        url: str = Query(..., description="Site homepage or a page on the site"),
        doc_type: str = Query("both", pattern="^(privacy|terms|both)$"),
        client_header: str | None = Header(None, alias=CLIENT_HEADER, description="Any value; blocks cross-site requests"),
    ) -> dict[str, Any]:
        if not client_header:
            raise HTTPException(status_code=403, detail=f"missing {CLIENT_HEADER} header")
        client = request.client.host if request.client else "unknown"
        if not request_limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        if "://" not in url:
            url = f"https://{url}"
        try:
            ensure_public_url(url)
        except UnsafeURLError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return find_documents(url, DOC_TYPES if doc_type == "both" else (doc_type,))

    @app.get("/v1/app")
    def app_endpoint(
        request: Request,
        url: str = Query(..., description="App Store (apps.apple.com) or Google Play (play.google.com) app link"),
        check: bool = Query(False, description="Also analyze the linked policy and list mismatches (uses the model)"),
        client_header: str | None = Header(None, alias=CLIENT_HEADER, description="Any value; blocks cross-site requests"),
    ) -> dict[str, Any]:
        if not client_header:
            raise HTTPException(status_code=403, detail=f"missing {CLIENT_HEADER} header")
        client = request.client.host if request.client else "unknown"
        if not request_limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        try:
            parse_store_url(url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        report = store_label(url)
        if report["status"] != "ok":
            raise HTTPException(status_code=503, detail="the store page could not be read; try again later")
        if not check:
            return report
        policy_url = report.get("policy_url")
        if policy_url:
            # The developer chose this link, so it gets the same guard as a URL from the caller.
            try:
                ensure_public_url(policy_url)
            except UnsafeURLError:
                return {**report, "policy": {"url": policy_url, "status": "error", "reason": "url_not_allowed"}, "mismatches": []}
        if not limiter.allow(client):
            raise HTTPException(status_code=429, detail="rate limit exceeded; try again later")
        try:
            return check_policy(report, cache=cache, fetch_method="http")
        except RuntimeError as exc:
            # The model backends raise RuntimeError only for a missing API key; the message
            # names the server's environment, which callers do not need.
            raise HTTPException(status_code=502, detail={"reason": "model_not_configured"}) from exc

    return app


def __getattr__(name: str) -> Any:
    # Build the default app lazily so importing this module has no side effects
    # (cache directory creation, public-only fetch mode) until a server needs it.
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)


@click.command()
@click.option("--host", default=lambda: os.getenv("CLAUSE_HOST", "127.0.0.1"), show_default="127.0.0.1", help="Bind address.")
@click.option("--port", type=int, default=lambda: int(os.getenv("CLAUSE_PORT", "8000")), show_default="8000", help="Bind port.")
def main(host: str, port: int) -> None:
    """Serve the Clause HTTP API (behind a proxy, rate limits apply per proxy IP)."""
    import uvicorn

    uvicorn.run("clause.server:app", host=host, port=port)
