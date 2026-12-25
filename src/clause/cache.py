"""On-disk cache for discovered document URLs, per-chunk LLM results, and the
last-seen version of each document.

Policies change rarely, so re-scoring identical text wastes money and time.
LLM results are keyed by a hash of the normalized document text together with
everything that changes the output (model, rubric, prompt text, chunking), so a
policy update or a prompt change misses the cache by construction.
"""

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from diskcache import Cache, JSONDisk

from clause.prompts import SYSTEM_SCORER, SYSTEM_TRANSLATOR, build_translation_prompt, build_user_prompt
from clause.disclosures import DEFAULT_LAWS

__all__ = ["AnalysisCache", "content_hash", "default_cache_dir"]

_WS = re.compile(r"\s+")
_URL_TTL_SECONDS = 30 * 24 * 3600


def default_cache_dir() -> Path:
    """``$CLAUSE_CACHE_DIR``, else ``$XDG_CACHE_HOME/clause``, else ``~/.cache/...``."""
    if env := os.getenv("CLAUSE_CACHE_DIR"):
        return Path(env).expanduser()
    base = os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(base).expanduser() / "clause"


def content_hash(text: str) -> str:
    """SHA-256 of the text after Unicode and whitespace normalization.

    Extraction often differs only in whitespace between fetches; that must not
    count as a new policy version.
    """
    canonical = _WS.sub(" ", unicodedata.normalize("NFKC", text or "")).strip()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# Bump when what the model sees changes without the template text changing, so stale
# results are not reused. 2: chunks are no longer cut to 6000 characters.
_PROMPT_REVISION = "2"


def _prompt_version(doc_type: str, laws: tuple[str, ...]) -> str:
    template = _PROMPT_REVISION + SYSTEM_SCORER + build_user_prompt("", doc_type=doc_type, laws=laws)
    return hashlib.sha256(template.encode("utf-8")).hexdigest()[:16]


def _site_key(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    return f"{parsed.netloc.lower()}{path}"


class AnalysisCache:
    """Thin wrapper over a JSON-serialized ``diskcache.Cache``.

    JSON instead of diskcache's default pickle, so a tampered cache directory
    cannot execute code on load.
    """

    def __init__(self, directory: str | Path | None = None) -> None:
        self.directory = Path(directory) if directory else default_cache_dir()
        self._cache = Cache(str(self.directory), disk=JSONDisk)

    def close(self) -> None:
        self._cache.close()

    def __enter__(self) -> "AnalysisCache":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- discovered document URLs (#40) ---

    def get_resolved_url(self, url: str, doc_type: str) -> str | None:
        value = self._cache.get(f"url:{doc_type}:{_site_key(url)}")
        return value if isinstance(value, str) else None

    def set_resolved_url(self, url: str, doc_type: str, resolved_url: str) -> None:
        self._cache.set(f"url:{doc_type}:{_site_key(url)}", resolved_url, expire=_URL_TTL_SECONDS)

    def forget_resolved_url(self, url: str, doc_type: str) -> None:
        self._cache.delete(f"url:{doc_type}:{_site_key(url)}")

    # --- Wayback Machine capture texts; a capture never changes, so no expiry ---

    # The extractor is in the key: a capture is compared with the live page, which is always
    # extracted fresh, and an extractor upgrade would otherwise show sentences that never changed.

    def get_capture_text(self, timestamp: str, url: str, extractor: str = "") -> str | None:
        value = self._cache.get(f"wayback:{extractor}:{timestamp}:{url}")
        return value if isinstance(value, str) else None

    def set_capture_text(self, timestamp: str, url: str, text: str, extractor: str = "") -> None:
        self._cache.set(f"wayback:{extractor}:{timestamp}:{url}", text)

    # --- per-chunk LLM results keyed by content hash (#41) ---

    @staticmethod
    def results_key(
        digest: str,
        *,
        doc_type: str,
        model: str,
        chunk_size: int,
        chunk_overlap: int,
        max_chunks: int,
        laws: tuple[str, ...] = DEFAULT_LAWS,
    ) -> str:
        # The laws reach the key through the prompt, so the default key is what it always was.
        params = json.dumps(
            [doc_type, model, _prompt_version(doc_type, laws), chunk_size, chunk_overlap, max_chunks]
        )
        return f"results:{digest}:{hashlib.sha256(params.encode()).hexdigest()[:16]}"

    # --- translated findings, keyed by model, language and the English wording ---

    @staticmethod
    def translation_key(model: str, language: str, texts: list[str]) -> str:
        params = json.dumps(
            [SYSTEM_TRANSLATOR, build_translation_prompt([], language), model, texts], ensure_ascii=False
        )
        return f"translation:{hashlib.sha256(params.encode()).hexdigest()[:32]}"

    def get_translation(self, key: str) -> list[str] | None:
        value = self._cache.get(key)
        return value if isinstance(value, list) else None

    def set_translation(self, key: str, texts: list[str]) -> None:
        self._cache.set(key, texts)

    # --- data-practice extraction replies, keyed in clause.flows by model, prompt and text ---

    def get_flows(self, key: str) -> dict[str, Any] | None:
        value = self._cache.get(key)
        return value if isinstance(value, dict) else None

    def set_flows(self, key: str, reply: dict[str, Any]) -> None:
        self._cache.set(key, reply)

    def get_results(self, key: str) -> list[dict[str, Any]] | None:
        value = self._cache.get(key)
        return value if isinstance(value, list) else None

    def set_results(self, key: str, results: list[dict[str, Any]]) -> None:
        self._cache.set(key, results)

    # --- latest grade per site, for badges ---

    @staticmethod
    def _host_key(url: str) -> str:
        host = (urlparse(url if "//" in url else f"//{url}").hostname or "").removeprefix("www.")
        return host

    def get_latest(self, url: str, doc_type: str) -> dict[str, Any] | None:
        value = self._cache.get(f"latest:{doc_type}:{self._host_key(url)}")
        return value if isinstance(value, dict) else None

    def set_latest(self, url: str, doc_type: str, entry: dict[str, Any]) -> None:
        self._cache.set(f"latest:{doc_type}:{self._host_key(url)}", entry)

    # --- last-seen document version, for change tracking ---

    def get_snapshot(self, document_url: str, doc_type: str) -> dict[str, Any] | None:
        value = self._cache.get(f"snapshot:{doc_type}:{_site_key(document_url)}")
        return value if isinstance(value, dict) else None

    def set_snapshot(self, document_url: str, doc_type: str, snapshot: dict[str, Any]) -> None:
        self._cache.set(f"snapshot:{doc_type}:{_site_key(document_url)}", snapshot)
