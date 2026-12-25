"""Chunking, LLM scoring backends, and the high-level analyze() orchestrator."""

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from functools import lru_cache
from collections.abc import Callable, Iterable
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from dotenv import load_dotenv
from tenacity import retry, retry_if_not_exception_type, stop_after_attempt, wait_random_exponential

from clause.cache import AnalysisCache, content_hash
from clause.changes import diff_texts
from clause.discovery import get_profile, resolve_document_url
from clause.clauses import CLAUSES, aggregate_clauses, drop_denials
from clause.disclosures import DEFAULT_LAWS, aggregate_disclosures, normalize_laws
from clause.gpc import check_gpc
from clause.evidence import is_verbatim, verify_evidence
from clause.fetching import fetch_policy_text
from clause.ota import find_ota_document
from clause.thirdparty import check_third_parties
from clause.models import AnalysisError, AnalysisResult, FetchError
from clause.grading import classify
from clause.reading import reading_time
from clause.prompts import RED_FLAGS, SYSTEM_SCORER, build_user_prompt, echo_rubric, normalize_language
from clause.flows import DATA, RECIPIENTS, extract_flows, salvage_reply
from clause.translation import translate_findings
from clause.scoring import WEIGHTS_BY_DOC_TYPE, aggregate_chunk_results, is_score

logger = logging.getLogger(__name__)

# A full reply (10 scores, rationales and quotes, plus 29 GDPR and CCPA disclosure quotes for
# privacy, and named clauses) can pass 3000 tokens; 4096 is the output cap of the smallest
# common models. Opting into more laws (44 items with LGPD and the DPDP Act) makes the limit likelier to bite.
_MAX_REPLY_TOKENS = 4096


class ReplyTruncatedError(Exception):
    """A model reply hit the output token limit, so its JSON is cut off. Retrying hits it again.

    ``partial`` holds the cut-off text when the backend returned it, for callers that can use
    the complete part (a list of items before the cut).
    """

    def __init__(self, model: str | None = None, partial: str | None = None) -> None:
        super().__init__(*([model] if model is not None else []))
        self.partial = partial


# Gemini 2.5 models think by default, and thinking counts against the output limit.
_GEMINI_MAX_REPLY_TOKENS = 8192


def _max_reply_tokens(default: int = _MAX_REPLY_TOKENS) -> int:
    # Reasoning models (qwen3, deepseek-r1, gpt-oss on Ollama) spend this budget on hidden
    # thinking before the JSON starts, so they need a larger one.
    raw = os.getenv("CLAUSE_MAX_REPLY_TOKENS")
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value <= 0:
        # A typo such as "16k" must not fail every chunk (and be retried five times first).
        logger.warning("CLAUSE_MAX_REPLY_TOKENS=%r is not a positive integer; using %d", raw, default)
        return default
    return value


# Where the document text comes from (see analyze()).
SOURCES = ("site", "ota", "auto")

load_dotenv()

# Progress callback: receives an event name and a payload dict.
ProgressCallback = Callable[[str, dict[str, Any]], None]


def split_text_into_chunks(
    text: str, chunk_size: int = 3500, chunk_overlap: int = 350
) -> list[str]:
    """Split text into chunks using paragraph-first recursive boundaries.

    Args:
        text: The text to split.
        chunk_size: Target size of each chunk in characters. Defaults to 3500.
        chunk_overlap: Overlap between adjacent chunks in characters. Defaults to 350.

    Returns:
        A list of split text chunks.
    """
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    return splitter.split_text(text or "")


@retry(
    retry=retry_if_not_exception_type(ReplyTruncatedError),
    stop=stop_after_attempt(5),
    wait=wait_random_exponential(min=2, max=30),
    reraise=True
)
def _complete_json_gemini(system: str, user: str, model: str) -> dict[str, Any] | None:
    """One JSON reply from the Google Gemini API, or None if it does not parse.

    Raises:
        RuntimeError: If GEMINI_API_KEY environment variable is not configured.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set. Configure your .env file.")

    from google import genai
    from google.genai import types as genai_types

    client = genai.Client(api_key=api_key)
    resp = client.models.generate_content(
        model=model,
        contents=user,
        config=genai_types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            temperature=0.0,
            max_output_tokens=_max_reply_tokens(_GEMINI_MAX_REPLY_TOKENS),
        ),
    )
    candidates = resp.candidates or []
    if candidates and candidates[0].finish_reason == genai_types.FinishReason.MAX_TOKENS:
        limit = _max_reply_tokens(_GEMINI_MAX_REPLY_TOKENS)
        logger.warning("model %s hit the %d-token reply limit; chunk skipped", model, limit)
        try:
            partial = resp.text
        except Exception:
            partial = None
        raise ReplyTruncatedError(model, partial)
    content = (resp.text or "").strip()
    try:
        return json.loads(content)  # type: ignore[no-any-return]
    except Exception:
        return None


# One client per endpoint so parallel chunk calls reuse its connection pool
# instead of a fresh TLS handshake each time.
@lru_cache(maxsize=4)
def _openai_client(api_key: str, base_url: str | None) -> Any:
    from openai import OpenAI

    return OpenAI(api_key=api_key, base_url=base_url)


@retry(
    retry=retry_if_not_exception_type(ReplyTruncatedError),
    stop=stop_after_attempt(5),
    wait=wait_random_exponential(min=2, max=30),
    reraise=True
)
def _complete_json_openai(system: str, user: str, model: str) -> dict[str, Any] | None:
    """One JSON reply from an OpenAI-compatible API, or None if it does not parse.

    Raises:
        RuntimeError: If OPENAI_API_KEY environment variable is not configured.
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set. Configure your .env file.")
    # An empty OPENAI_BASE_URL (a blank line in .env) means the default endpoint, not base_url="".
    client = _openai_client(api_key, os.getenv("OPENAI_BASE_URL") or None)
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0,
        max_tokens=_max_reply_tokens(),
        response_format={"type": "json_object"},
    )
    choice = resp.choices[0]
    if choice.finish_reason == "length":
        # Cut-off JSON cannot be parsed; say why the chunk is lost instead of dropping it silently.
        logger.warning("model %s hit the %d-token reply limit; chunk skipped", model, _max_reply_tokens())
        raise ReplyTruncatedError(model, choice.message.content)
    content = (choice.message.content or "").strip()
    try:
        return json.loads(content)  # type: ignore[no-any-return]
    except Exception:
        return None


def complete_json(system: str, user: str, model: str) -> dict[str, Any] | None:
    """One JSON object from the model: Gemini for ``gemini*`` names, else the OpenAI-compatible API.

    Raises:
        ReplyTruncatedError: If the reply hit ``CLAUSE_MAX_REPLY_TOKENS``.
    """
    if model.lower().startswith("gemini"):
        reply = _complete_json_gemini(system, user, model)
    else:
        reply = _complete_json_openai(system, user, model)
    # JSON mode still lets some models return a bare list, string or number.
    return reply if isinstance(reply, dict) else None


def _complete_or_none(system: str, user: str, model: str) -> dict[str, Any] | None:
    # A cut-off translation or extraction must not throw away a finished analysis.
    try:
        return complete_json(system, user, model)
    except ReplyTruncatedError:
        return None


def analyze_chunk_json(
    text_chunk: str, model: str, doc_type: str = "privacy", laws: tuple[str, ...] = DEFAULT_LAWS
) -> dict[str, Any] | None:
    """Analyze a text chunk with the LLM and return one JSON object.

    Automatically selects the backend based on the model name:
    - Models starting with ``gemini`` → Google Gemini API (GEMINI_API_KEY)
    - All other models → OpenAI-compatible API (OPENAI_API_KEY + OPENAI_BASE_URL)

    Args:
        text_chunk: The text content chunk to analyze.
        model: The LLM model name to use.
        doc_type: "privacy" or "terms"; selects the rubric.
        laws: Disclosure checklists to ask for (privacy only).

    Returns:
        The scored and analyzed dictionary if successful, None otherwise.

    Raises:
        ReplyTruncatedError: If the reply hit ``CLAUSE_MAX_REPLY_TOKENS``.
    """
    return complete_json(SYSTEM_SCORER, build_user_prompt(text_chunk, doc_type=doc_type, laws=laws), model)


def _refuse_homepage(url: str) -> None:
    """Raise when discovery found no document and ``url`` is a site's root.

    Fetching the root would grade the homepage as if it were the policy. Any other page is
    still analyzed as given: it may be a policy whose URL has no telling words ("/p/123").
    """
    parts = urlsplit(url)
    if parts.path in ("", "/") and not parts.query:
        raise FetchError("not_found", url, None)


def _load_document(
    url: str,
    doc_type: str,
    *,
    fetch_method: str,
    discover: bool,
    cache: AnalysisCache | None,
    source: str,
    emit: Callable[[str, dict[str, Any]], None],
) -> tuple[str, str, dict[str, Any] | None, float, float]:
    """Resolve and fetch one document: (resolved_url, text, ota_doc, discovery_seconds, fetch_seconds).

    Raises:
        FetchError: ``not_in_ota``, ``not_found`` (no document linked from a homepage) or
            ``fetch_failed``.
    """
    # --- Phase 1: Resolve URL ---
    emit("resolve_start", {"url": url})
    start_discovery = time.time()
    ota_doc = find_ota_document(url, doc_type) if source != "site" else None
    if source == "ota" and ota_doc is None:
        raise FetchError("not_in_ota", url, None)
    remembered_url = cache.get_resolved_url(url, doc_type) if cache and discover and not ota_doc else None
    if ota_doc:
        resolved_url = ota_doc["source"]["declared_url"]
    elif remembered_url:
        resolved_url = remembered_url
    elif discover:
        resolved_url, origin = resolve_document_url(url, doc_type)
        if cache and origin is not None:
            cache.set_resolved_url(url, doc_type, resolved_url)
        elif origin is None and resolved_url == url:
            _refuse_homepage(url)
    else:
        resolved_url = url
    discovery_time = time.time() - start_discovery
    emit("resolved", {"resolved_url": resolved_url, "seconds": discovery_time})

    # --- Phase 2: Fetch content ---
    emit("fetch_start", {"resolved_url": resolved_url})
    start_fetch = time.time()
    content = ota_doc["text"] if ota_doc else fetch_policy_text(resolved_url, prefer=fetch_method)
    if not content and remembered_url and cache:
        # The site moved its policy since we remembered it: discover again once.
        cache.forget_resolved_url(url, doc_type)
        resolved_url, origin = resolve_document_url(url, doc_type)
        if origin is not None:
            cache.set_resolved_url(url, doc_type, resolved_url)
        elif resolved_url == url:
            _refuse_homepage(url)
        content = fetch_policy_text(resolved_url, prefer=fetch_method)
    fetch_time = time.time() - start_fetch
    emit("fetched", {"chars": len(content) if content else 0, "seconds": fetch_time})

    if not content:
        raise FetchError("fetch_failed", url, resolved_url)
    return resolved_url, content, ota_doc, discovery_time, fetch_time


def _in_background(fn: Callable[..., Any], *args: Any) -> "Future[Any]":
    """Run ``fn`` on a daemon thread.

    Not an executor: its workers are joined at interpreter exit, so an analysis that
    fails would keep the process waiting for site checks nobody reads.
    """
    future: Future[Any] = Future()

    def run() -> None:
        try:
            future.set_result(fn(*args))
        except BaseException as exc:
            future.set_exception(exc)

    threading.Thread(target=run, daemon=True).start()
    return future


class ScoredText(NamedTuple):
    aggregate: dict[str, Any]
    chunk_results: list[dict[str, Any]]
    content_sha256: str
    cached: bool
    num_chunks: int
    seconds: float


def score_text(
    content: str,
    *,
    doc_type: str,
    model: str,
    chunk_size: int = 10000,
    chunk_overlap: int = 350,
    max_chunks: int = 30,
    max_workers: int = 5,
    cache: AnalysisCache | None = None,
    laws: tuple[str, ...] = DEFAULT_LAWS,
    emit: ProgressCallback | None = None,
    url: str = "",
    resolved_url: str | None = None,
) -> "ScoredText":
    """Chunk, score and aggregate one document's text.

    The part of ``analyze`` after fetching, for text that comes from elsewhere (an
    archived version, for example). Model replies are cached by content hash as in
    ``analyze``; ``url`` and ``resolved_url`` only label errors.

    Raises:
        AnalysisError: If the text yields no chunk or no valid model reply.
    """
    emit = emit or (lambda event, payload: None)
    chunks = split_text_into_chunks(
        content, chunk_size=chunk_size, chunk_overlap=chunk_overlap
    )
    if not chunks:
        raise AnalysisError("no_chunks", url, resolved_url)

    # Merge overflow chunks into the last allowed slot
    if len(chunks) > max_chunks:
        head = chunks[: max_chunks - 1]
        tail = " ".join(chunks[max_chunks - 1 :])
        chunks = head + [tail]

    # --- Phase 3: LLM analysis ---
    digest = content_hash(content)
    cache_key = AnalysisCache.results_key(
        digest,
        doc_type=doc_type,
        model=model,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        max_chunks=max_chunks,
        laws=laws,
    )
    cached_results = cache.get_results(cache_key) if cache else None
    emit("analyze_start", {"num_chunks": len(chunks), "cached": cached_results is not None})
    start_analysis = time.time()
    raw: list[dict[str, Any]] = cached_results or []

    truncated = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(analyze_chunk_json, chunk, model, doc_type, laws): i
            for i, chunk in enumerate(chunks, 1)
            if cached_results is None
        }
        for future in futures:
            try:
                res = future.result()
            except ReplyTruncatedError:
                truncated += 1
                continue
            if res:
                res["index"] = futures[future]
                raw.append(res)

    # Cache the model's raw replies and only complete runs: checks below run on
    # every read, so verifier fixes also apply to cached policies, and a partial
    # run would pin a degraded score.
    if cache and cached_results is None and len(raw) == len(chunks):
        cache.set_results(cache_key, raw)

    rubric = echo_rubric(doc_type, laws)
    # Check quotes against the whole document, not the chunk: a cache hit can come from
    # text that differs only in whitespace, which splits into different chunks.
    results = [_check_reply(dict(res), content, doc_type, rubric) for res in raw]

    analysis_time = time.time() - start_analysis
    emit("analyzed", {"seconds": analysis_time, "valid_chunks": len(results)})

    if not results:
        # Every reply cut off usually means a reasoning model spent the budget thinking.
        raise AnalysisError("reply_limit" if truncated else "no_valid_scores", url, resolved_url)

    agg = aggregate_report(results, doc_type, laws)
    agg["reading"] = reading_time(content)
    return ScoredText(agg, results, digest, cached_results is not None, len(chunks), analysis_time)


def analyze(
    url: str,
    *,
    doc_type: str = "privacy",
    model: str | None = None,
    chunk_size: int = 10000,
    chunk_overlap: int = 350,
    max_chunks: int = 30,
    fetch_method: str = "auto",
    discover: bool = True,
    max_workers: int = 5,
    on_progress: ProgressCallback | None = None,
    cache: AnalysisCache | None = None,
    source: str = "site",
    laws: Iterable[str] = DEFAULT_LAWS,
    language: str | None = None,
    flows: bool = False,
) -> AnalysisResult:
    """Analyze a site's privacy policy or terms of service end to end.

    Resolves the document URL (unless ``discover`` is False), fetches the policy
    text, chunks it, scores every chunk with the LLM in parallel, and
    aggregates the scores into one report.

    Args:
        url: Site homepage or direct document URL; a bare domain such as
            ``example.com`` means ``https://example.com``.
        doc_type: "privacy" (privacy policy) or "terms" (terms of service).
        model: LLM model name; defaults to env ``OPENAI_MODEL`` or ``gpt-4o``.
        chunk_size: Character-based chunk size.
        chunk_overlap: Overlap between adjacent chunks in characters.
        max_chunks: Hard cap for analyzed chunks (overflow merges into the last).
        fetch_method: ``"auto"``, ``"http"``, or ``"selenium"``.
        discover: If False, analyze ``url`` as-is without auto-discovery.
        max_workers: Parallel LLM requests.
        on_progress: Optional callback receiving (event, payload) pairs:
            ``resolve_start``, ``resolved``, ``fetch_start``, ``fetched``,
            ``analyze_start``, ``analyzed``, ``flows_start`` right before an uncached
            data-practice extraction call, and ``translate_start`` right before an
            uncached translation call.
        cache: Optional ``AnalysisCache``. When given, the discovered document
            URL and the per-chunk LLM results are reused for unchanged text, and
            the result reports what changed since the previous run.
        source: ``"site"`` discovers and fetches the document on the site;
            ``"ota"`` reads the latest Open Terms Archive version instead;
            ``"auto"`` tries Open Terms Archive first and falls back to the site.
        laws: Disclosure checklists for privacy policies, from ``"gdpr"``, ``"ccpa"``,
            ``"lgpd"`` and ``"dpdp"``; each adds its items to every chunk's prompt. Empty asks for none.
        language: Language code or name (``"tr"``, ``"Turkish"``, ``"Türkçe"``, ``"pt-BR"``) to
            translate the rationales, red flags and recommendations into, with one more model
            call. Quotes, clause names and per-chunk results stay as they are. None keeps English.
        flows: For a privacy policy, also extract what data it says it collects, why, and who
            receives it (``data_flows`` in the report), with one more model call per 40,000
            characters. It runs while the chunks are scored. Ignored for terms of service.

    Returns:
        An AnalysisResult with the aggregated report, per-chunk results,
        and per-phase timings.

    Raises:
        ValueError: If ``doc_type``, ``source``, a law or the language is invalid, or ``max_chunks``
            is less than 1.
        FetchError: If the policy content could not be fetched (``fetch_failed``),
            or with ``source="ota"``, Open Terms Archive does not track it (``not_in_ota``).
        AnalysisError: If no chunks were produced (``no_chunks``) or the model
            returned no valid scores (``no_valid_scores``, or ``reply_limit`` when every
            reply was cut off at the output token limit).
    """
    def _emit(event: str, payload: dict[str, Any]) -> None:
        if on_progress is not None:
            on_progress(event, payload)

    get_profile(doc_type)  # fail fast on an unknown doc_type, before any network call
    laws = normalize_laws(laws)
    language = normalize_language(language)
    if doc_type != "privacy":
        # Terms of service have no disclosure checklists; dropping the laws keeps one cache entry.
        laws = DEFAULT_LAWS
    if "://" not in url:
        # Discovery and fetching need a scheme: "example.com" alone resolves to nothing.
        url = f"https://{url}"
    if source not in SOURCES:
        raise ValueError(f"unknown source {source!r}; expected one of {', '.join(SOURCES)}")
    if max_chunks < 1:
        raise ValueError(f"max_chunks must be at least 1, got {max_chunks}")
    if model is None:
        model = os.getenv("OPENAI_MODEL", "gpt-4o")

    start_total = time.time()
    resolved_url, content, ota_doc, discovery_time, fetch_time = _load_document(
        url, doc_type, fetch_method=fetch_method, discover=discover, cache=cache, source=source, emit=_emit
    )

    # The site checks fetch the homepage and /.well-known/gpc.json; they need only the
    # text, so they run while the model scores instead of after it.
    third_parties_job = _in_background(check_third_parties, url, content) if doc_type == "privacy" else None
    gpc_job = _in_background(check_gpc, url, content) if doc_type == "privacy" else None
    flows_job = None
    if flows and doc_type == "privacy":

        def complete_flows(system: str, user: str, model: str) -> dict[str, Any] | None:
            # Called only on a cache miss: the HTTP API charges its budget here.
            _emit("flows_start", {})
            try:
                return complete_json(system, user, model)
            except ReplyTruncatedError as exc:
                # Small models can loop on one entry until the limit; the entries before it still count.
                return salvage_reply(exc.partial)
            except Exception as exc:
                # The extraction is an add-on: a failing backend must not take the finished
                # scores down with it. It reports "failed" instead.
                logger.warning("data-practice extraction failed: %s", type(exc).__name__)
                return None

        flows_job = _in_background(extract_flows, content, model, complete_flows, cache, max_workers, url)

    scored = score_text(
        content,
        doc_type=doc_type,
        model=model,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        max_chunks=max_chunks,
        max_workers=max_workers,
        cache=cache,
        laws=laws,
        emit=_emit,
        url=url,
        resolved_url=resolved_url,
    )
    agg, digest, analysis_time = scored.aggregate, scored.content_sha256, scored.seconds
    if third_parties_job and gpc_job:
        if (third_parties := third_parties_job.result()) is not None:
            agg["third_parties"] = third_parties
        agg["gpc"] = gpc_job.result()
    if flows_job:
        agg["data_flows"] = flows_job.result()
    if ota_doc:
        agg["source"] = ota_doc["source"]
    changes = None
    if cache:
        changes = _track_changes(cache, resolved_url, doc_type, content, digest, agg, model)
    # Badges show the grade per site. Only an analysis started from the homepage speaks for the
    # site: anyone could analyze github.com/someone/repo/privacy.md and claim github.com's badge.
    if cache and _is_site_root(url):
        cache.set_latest(
            url,
            doc_type,
            {
                "grade": agg.get("grade"),
                "overall_score": agg.get("overall_score"),
                "resolved_url": resolved_url,
                "analyzed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            },
        )
    if changes is not None:
        _emit("changes", changes)
    if language:

        def complete_translation(system: str, user: str, model: str) -> dict[str, Any] | None:
            # Called only on a translation cache miss: the HTTP API charges its budget here.
            _emit("translate_start", {"language": language})
            return _complete_or_none(system, user, model)

        # After change tracking, so stored snapshots and badges stay in English.
        translate_findings(agg, language, model, complete_translation, cache)
    # Measured last: the background jobs can outlast scoring, and translation runs after both.
    total_time = time.time() - start_total
    return AnalysisResult(
        url=url,
        resolved_url=resolved_url,
        model=model,
        doc_type=doc_type,
        content_sha256=digest,
        cached=scored.cached,
        num_chunks=scored.num_chunks,
        valid_chunks=len(scored.chunk_results),
        aggregate=agg,
        chunk_results=scored.chunk_results,
        changes=changes,
        timings={
            "discovery": discovery_time,
            "fetch": fetch_time,
            "analysis": analysis_time,
            "total": total_time,
        },
    )


def _is_site_root(url: str) -> bool:
    parts = urlsplit(url if "//" in url else f"https://{url}")
    return parts.path in ("", "/") and not parts.query


def _track_changes(
    cache: AnalysisCache,
    document_url: str,
    doc_type: str,
    text: str,
    digest: str,
    aggregate: dict[str, Any],
    model: str = "",
) -> dict[str, Any] | None:
    """Compare with the last-seen version of this document and remember this one.

    Returns None on the first run for a document, otherwise a dict with
    ``changed``, ``since`` (when the previous version was seen), and, when the
    text changed, the previous score/grade plus added and removed sentences.
    """
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    previous = cache.get_snapshot(document_url, doc_type)
    routes = flow_routes(aggregate.get("data_flows"))
    if previous and previous.get("sha256") == digest:
        if routes is not None and previous.get("flow_routes") is None and previous.get("model") == model:
            # A first run with --flows on an unchanged document: remember its routes for the next change.
            cache.set_snapshot(document_url, doc_type, {**previous, "flow_routes": routes})
        return {"changed": False, "since": previous.get("seen_at")}
    snapshot = {
        "sha256": digest,
        "text": text,
        "seen_at": now,
        "overall_score": aggregate.get("overall_score"),
        "grade": aggregate.get("grade"),
        "clauses": [c["key"] for c in aggregate.get("clauses", [])],
        "clause_evidence": {c["key"]: c["evidence"] for c in aggregate.get("clauses", [])},
        "clause_catalog": list(CLAUSES[doc_type]),
        "model": model,
    }
    if routes is not None:
        snapshot["flow_routes"] = routes
    cache.set_snapshot(document_url, doc_type, snapshot)
    if not previous:
        return None
    return {
        "changed": True,
        "since": previous.get("seen_at"),
        "previous_sha256": previous.get("sha256"),
        "previous_overall_score": previous.get("overall_score"),
        "previous_grade": previous.get("grade"),
        **diff_texts(previous.get("text", ""), text),
        **_clause_changes(previous, aggregate.get("clauses", []), doc_type, model, text),
        **_flow_changes(previous, routes, text, model),
    }


def flow_routes(flows: dict[str, Any] | None) -> dict[str, list[str]] | None:
    """Which kinds of data go to which kinds of recipient, ``"data>recipient"`` to quotes.

    None unless the extraction read the whole policy: a partial one would make every route it
    missed look removed. Practices that keep the data in-house are not routes.
    """
    if not flows or flows.get("status") != "ok":
        return None
    if flows.get("failed_parts") or flows.get("cut_parts") or flows.get("truncated"):
        return None
    routes: dict[str, list[str]] = {}
    for practice in flows.get("practices") or []:
        for data in practice.get("data") or []:
            for recipient in practice.get("recipients") or []:
                if data in DATA and recipient in RECIPIENTS:
                    quotes = routes.setdefault(f"{data}>{recipient}", [])
                    if practice.get("quote") and practice["quote"] not in quotes:
                        quotes.append(practice["quote"])
    return routes


def _route_label(route: str) -> str:
    data, _, recipient = route.partition(">")
    label = RECIPIENTS[recipient]
    return f"{DATA[data]} shared with {label[0].lower()}{label[1:]}"


def _flow_changes(
    previous: dict[str, Any], routes: dict[str, list[str]] | None, text: str, model: str
) -> dict[str, Any]:
    """Routes the new version adds or drops, each backed by the text itself.

    A route counts as added only when its quote is new (not in the previous text), and as
    removed only when none of its old quotes remains: a model reading the same sentence
    differently on a re-run is not a change in the document. Both versions need a complete
    extraction by the same model.
    """
    before = previous.get("flow_routes")
    if routes is None or not isinstance(before, dict) or previous.get("model") != model:
        return {}
    old_text = previous.get("text", "")
    added = []
    for route, quotes in routes.items():
        fresh = [q for q in quotes if not is_verbatim(q, old_text)]
        if route not in before and fresh:
            data, _, recipient = route.partition(">")
            added.append({"data": data, "recipient": recipient, "label": _route_label(route), "evidence": fresh[0]})
    removed = []
    for route, quotes in before.items():
        data, _, recipient = route.partition(">")
        if route in routes or data not in DATA or recipient not in RECIPIENTS:
            continue
        if not any(is_verbatim(q, text) for q in quotes):
            removed.append({"data": data, "recipient": recipient, "label": _route_label(route)})
    return {"flows_added": added, "flows_removed": removed}


def _clause_changes(
    previous: dict[str, Any], clauses: list[dict[str, Any]], doc_type: str, model: str, text: str
) -> dict[str, Any]:
    """Named clauses found now but not in the previous version, and the reverse.

    Only clauses both runs could report are compared: a clause added to the catalog
    since, or a different model, would otherwise read as a change in the document. Each
    change must also show in the text: a clause whose quote the previous version already
    had was missed last time, not added, and one whose old quote is still there was missed
    this time, not removed. Snapshots from before clause tracking have no list and yield
    nothing; those from before quotes were kept report removals by key alone.
    """
    if not isinstance(previous.get("clauses"), list) or previous.get("model") != model:
        return {}
    catalog = {k: v for k, v in CLAUSES[doc_type].items() if k in set(previous.get("clause_catalog") or ())}
    before = set(previous["clauses"])
    old_text = previous.get("text", "")
    old_quotes = previous.get("clause_evidence") or {}
    now = {c["key"] for c in clauses if c["key"] in catalog}
    return {
        "clauses_added": [
            {k: c[k] for k in ("key", "label", "polarity", "evidence")}
            for c in clauses
            if c["key"] in now and c["key"] not in before and not is_verbatim(c["evidence"], old_text)
        ],
        "clauses_removed": [
            {"key": key, "label": catalog[key][1], "polarity": catalog[key][0]}
            for key in previous["clauses"]
            if key not in now and key in catalog and not (key in old_quotes and is_verbatim(old_quotes[key], text))
        ],
    }


_GUIDANCE_LINE = re.compile(r"^- (\w+): (.+)$", re.MULTILINE)


def _rubric_lines(rubric: str, doc_type: str) -> list[tuple[str, tuple[str, ...]]]:
    """Rubric lines a finding may repeat, each with the categories it is about."""
    guidance = [(m[2], (m[1],)) for m in _GUIDANCE_LINE.finditer(rubric)]
    return [*RED_FLAGS.get(doc_type, ()), *guidance]


def _drop_rubric_echoes(result: dict[str, Any], rubric: str, doc_type: str = "privacy") -> int:
    """Remove red flags and notes that merely repeat the prompt's own wording.

    Small models often paste rubric bullets ("No actionable rights instructions
    or contacts.") back as findings; text found verbatim in the prompt says
    nothing about the policy. A repeated line still stands when the model scored
    one of its categories bad or worse and backed that with a verified quote,
    because then the document really has the problem. Returns how many entries
    were dropped.
    """
    scores = result.get("scores") or {}
    backed_bad = {
        k
        for k, quotes in (result.get("verified_evidence") or {}).items()
        if quotes and is_score(scores.get(k)) and classify(scores[k]) in ("bad", "blocker")
    }
    lines = _rubric_lines(rubric, doc_type)

    def is_echo(item: Any) -> bool:
        if not (isinstance(item, str) and is_verbatim(item, rubric)):
            return False
        about = {cat for text, cats in lines if is_verbatim(item, text) for cat in cats}
        return not (about & backed_bad)

    dropped = 0
    for key in ("red_flags", "notes"):
        items = result.get(key)
        if isinstance(items, list):
            kept = [x for x in items if not is_echo(x)]
            dropped += len(items) - len(kept)
            result[key] = kept
    return dropped


def aggregate_report(
    results: list[dict[str, Any]], doc_type: str, laws: tuple[str, ...] = DEFAULT_LAWS
) -> dict[str, Any]:
    """Scores, named clauses, and (for privacy) the chosen disclosure checklists from checked replies."""
    agg = aggregate_chunk_results(results, WEIGHTS_BY_DOC_TYPE[doc_type])
    agg["clauses"] = aggregate_clauses(results, doc_type)
    if doc_type == "privacy":
        agg.update(aggregate_disclosures(results, laws))
    return agg


def _check_reply(res: dict[str, Any], document: str, doc_type: str, rubric: str) -> dict[str, Any]:
    """Verify quotes against the document text and drop rubric echoes."""
    checked = verify_evidence(res, document)
    res["verified_evidence"] = checked["verified"]
    res["rejected_evidence"] = checked["rejected"]
    res["verified_clauses"] = drop_denials(verify_evidence(res, document, "clauses")["verified"])
    if doc_type == "privacy":
        res["verified_disclosures"] = verify_evidence(res, document, "disclosures")["verified"]
    res["rubric_echoes"] = _drop_rubric_echoes(res, rubric, doc_type)
    return res
