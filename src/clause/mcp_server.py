"""MCP server: lets AI assistants check a site's privacy policy or terms as a tool.

Run as ``clause mcp`` (needs the ``mcp`` extra) and
spoken to over stdio. The URL comes from a model that may have read hostile text, so
by default only public addresses are fetched, as in the HTTP API.
"""

import os
from typing import Any, Literal

import click
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from clause import __version__
from clause.disclosures import DEFAULT_LAWS
from clause.analysis import analyze
from clause.cache import AnalysisCache
from clause.discovery import resolve_document_url
from clause.fetching import set_public_only
from clause.history import _SINCE, document_history
from clause.models import AnalyzerError
from clause.netguard import UnsafeURLError, ensure_public_url
from clause.prompts import normalize_language
from clause.questions import ask
from clause.find import find_documents as find_site_documents
from clause.parallel import map_bounded
from clause.stores import check_policy, compare_labels, parse_store_url, store_label
from clause.tosdr import lookup_tosdr

__all__ = ["create_server", "main"]

INSTRUCTIONS = """\
Grades a website's privacy policy or terms of service and lists named clauses (for
example "Trains AI on your content" or "Forces arbitration"). Every quote in a report
was checked against the document text; scores and grades are a language model's
judgment, not legal advice. Cite quotes when telling the user what a document says.
A missing clause means it was not seen, not that the document rules it out.
To answer one specific question, use ask_document: it answers only with verified quotes.
To learn which privacy policy and terms pages a site links, use find_documents (no model).
To see how a document changed over the years, use document_history (no model, but slow).
For a mobile app, app_label shows its App Store or Google Play privacy label, and
check_app_label also compares the label with the app's privacy policy, and
compare_app_labels lines up several apps from one store."""

_ERRORS = {
    "fetch_failed": "Could not find or fetch the document on that site.",
    "not_found": "The site links no such document; ask the user for the document's own URL.",
    "no_chunks": "The document had no analyzable text.",
    "not_in_ota": "Open Terms Archive does not track this document.",
    "no_valid_scores": "The model returned no usable scores.",
    "reply_limit": "Every model reply hit the token limit; the server needs a higher CLAUSE_MAX_REPLY_TOKENS.",
}


def create_server(cache: AnalysisCache | None = None, *, public_only: bool = True) -> MCPServer:
    """Build the server; ``public_only=False`` also allows private and local addresses."""
    cache = cache or AnalysisCache()
    set_public_only(public_only)
    server = MCPServer("clause", version=__version__, instructions=INSTRUCTIONS)
    # Not marked read-only: clients may run read-only tools without asking, and an analysis
    # spends model tokens (and updates the local cache). It changes nothing on the site.
    spends_tokens = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True)
    lookup_only = ToolAnnotations(read_only_hint=True, open_world_hint=True)

    def _checked(url: str) -> str:
        if "://" not in url:
            url = f"https://{url}"
        if public_only:
            try:
                ensure_public_url(url)
            except UnsafeURLError as exc:
                raise ToolError(f"URL not allowed: {exc}") from exc
        return url

    @server.tool(annotations=spends_tokens)
    def analyze_document(
        url: str,
        doc_type: Literal["privacy", "terms"] = "privacy",
        report: Literal["summary", "detailed"] = "detailed",
        source: Literal["site", "ota", "auto"] = "site",
        laws: list[Literal["gdpr", "ccpa", "lgpd", "dpdp"]] | None = None,
        language: str | None = None,
        flows: bool = False,
    ) -> dict[str, Any]:
        """Grade a site's privacy policy or terms of service.

        Args:
            url: Site homepage (the document is found automatically) or a direct document URL.
            doc_type: "privacy" for the privacy policy, "terms" for the terms of service.
            report: "detailed" adds category scores, rationales, quotes, and clauses with quotes.
            source: "site" reads the live page; "ota" reads Open Terms Archive; "auto" tries OTA first.
            laws: Privacy notice checklists to report: "gdpr", "ccpa" (the default pair) "lgpd" (Brazil) and "dpdp" (India).
            language: Translate the rationales, red flags and recommendations into this language, such as
                "Turkish" (detailed report only); quotes stay as written.
            flows: For a privacy policy, also list what data it says it collects, why, and who receives
                it, each with a verified quote (detailed report only; one more model call).
        """
        url = _checked(url)
        try:
            language = normalize_language(language)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        if language and report == "summary":
            raise ToolError("language translates the findings, which only the detailed report shows")
        if flows and report == "summary":
            raise ToolError("flows adds data practices, which only the detailed report shows")
        try:
            result = analyze(
                url,
                doc_type=doc_type,
                fetch_method="http",
                cache=cache,
                source=source,
                laws=DEFAULT_LAWS if laws is None else laws,
                language=language,
                flows=flows,
            )
        except AnalyzerError as exc:
            raise ToolError(_ERRORS.get(exc.reason, f"Analysis failed: {exc.reason}")) from exc
        return result.to_dict(report=report)

    @server.tool(annotations=spends_tokens)
    def ask_document(
        url: str,
        question: str,
        doc_type: Literal["privacy", "terms"] = "privacy",
        source: Literal["site", "ota", "auto"] = "site",
    ) -> dict[str, Any]:
        """Answer a question from a site's privacy policy or terms, such as "Do they sell my data?".

        The answer comes with quotes verified against the document. ``found`` is false when no
        quote supports an answer: report that the document does not say, rather than guessing.

        Args:
            url: Site homepage (the document is found automatically) or a direct document URL.
            question: The question, in plain words.
            doc_type: "privacy" for the privacy policy, "terms" for the terms of service.
            source: "site" reads the live page; "ota" reads Open Terms Archive; "auto" tries OTA first.
        """
        url = _checked(url)
        if not question.strip():
            raise ToolError("The question is empty.")
        try:
            return ask(url, question, doc_type=doc_type, fetch_method="http", cache=cache, source=source)
        except AnalyzerError as exc:
            raise ToolError(_ERRORS.get(exc.reason, f"Analysis failed: {exc.reason}")) from exc

    @server.tool(name="document_history", annotations=lookup_only)
    def document_history_tool(
        url: str,
        doc_type: Literal["privacy", "terms"] = "privacy",
        since: str | None = None,
        limit: int = 12,
    ) -> dict[str, Any]:
        """How a site's privacy policy or terms changed over time, from Wayback Machine captures.

        Returns the versions whose sentences changed, oldest first, each with the added and
        removed sentences and a link to the capture. No model is used. Takes a minute or two,
        since the archive only allows slow requests.

        Args:
            url: Site homepage (the document is found automatically) or a direct document URL.
            doc_type: "privacy" for the privacy policy, "terms" for the terms of service.
            since: Only captures from this date on: YYYY, YYYY-MM or YYYY-MM-DD.
            limit: Most captures to compare (2 to 50), spread evenly over the period.
        """
        url = _checked(url)
        if since and not _SINCE.fullmatch(since):
            raise ToolError("since must be YYYY, YYYY-MM or YYYY-MM-DD.")
        if not 2 <= limit <= 50:
            raise ToolError("limit must be between 2 and 50.")
        doc_url = resolve_document_url(url, doc_type)[0]
        report = document_history(doc_url, since=since, limit=limit, cache=cache)
        if report["status"] != "ok":
            raise ToolError("The Wayback Machine could not be reached; try again later.")
        return report

    @server.tool(annotations=lookup_only)
    def find_documents(url: str) -> dict[str, Any]:
        """The privacy policy and terms of service links of a site, found without a model.

        Each document has a status: "found" (discovered from the site), "given" (the URL
        already is that document) or "not_found" (its url is then null).

        Args:
            url: Site homepage or a page on the site.
        """
        return find_site_documents(_checked(url))

    def _label(url: str) -> dict[str, Any]:
        try:
            report = store_label(url)
        except ValueError as exc:
            raise ToolError("url must be an App Store (apps.apple.com) or Google Play (play.google.com) app link.") from exc
        if report["status"] != "ok":
            raise ToolError("The store page could not be read; check the link or try again later.")
        return report

    @server.tool(annotations=lookup_only)
    def app_label(url: str) -> dict[str, Any]:
        """An app's privacy label from its App Store or Google Play page, and the policy link the store shows.

        No model is used. App Store sections are tracking, linked and not_linked (categories
        with purposes); Google Play sections are shared and collected (data types with
        purposes), where an empty list means the developer declared none.

        Args:
            url: The app's App Store (apps.apple.com) or Google Play (play.google.com) link.
        """
        return _label(url)

    @server.tool(annotations=spends_tokens)
    def check_app_label(url: str) -> dict[str, Any]:
        """Compare an app's store privacy label with its privacy policy.

        Analyzes the policy the store links and lists mismatches: what the policy states with a
        verified quote (data shared for targeted ads, data sold, precise location, a kind of data
        going to advertisers, sensitive data collected) that the label does not declare. A mismatch is a question for the developer, not
        proof that the label is false: the policy may also cover a website.

        Args:
            url: The app's App Store (apps.apple.com) or Google Play (play.google.com) link.
        """
        label = _label(url)
        policy_url = label.get("policy_url")
        if policy_url and public_only:
            # The developer chose this link, so it gets the same guard as a URL from the client.
            try:
                ensure_public_url(policy_url)
            except UnsafeURLError:
                return {**label, "policy": {"url": policy_url, "status": "error", "reason": "url_not_allowed"}, "mismatches": []}
        return check_policy(label, cache=cache, fetch_method="http")

    @server.tool(annotations=lookup_only)
    def compare_app_labels(urls: list[str]) -> dict[str, Any]:
        """Line up the store privacy labels of 2 to 10 apps from one store, per data category.

        No model is used. Each row is a data category; each cell is what that app declares
        for it: tracking, linked or not_linked on the App Store, shared or collected on
        Google Play, or null when the app does not declare it.

        Args:
            urls: App Store (apps.apple.com) or Google Play (play.google.com) app links, all from one store.
        """
        first: dict[tuple[str, str], str] = {}
        for url in urls:
            try:
                first.setdefault(parse_store_url(url), url)
            except ValueError as exc:
                raise ToolError(f"Not an App Store or Google Play app link: {url}") from exc
        if not 2 <= len(first) <= 10:
            raise ToolError("Give 2 to 10 different apps.")
        try:
            return compare_labels(map_bounded(store_label, list(first.values()), 4))
        except ValueError as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(annotations=lookup_only)
    def tosdr_grade(url: str) -> dict[str, Any]:
        """The site's community grade from ToS;DR (tosdr.org), for comparison. Sends only the domain."""
        return lookup_tosdr(url) or {"grade": None, "note": "ToS;DR has no entry for this site."}

    return server


@click.command()
@click.option(
    "--allow-private",
    is_flag=True,
    default=lambda: os.getenv("CLAUSE_ALLOW_PRIVATE") == "1",
    help="Also fetch private and local addresses (only for trusted, local use).",
)
def main(allow_private: bool) -> None:
    """Run the MCP server over stdio."""
    create_server(public_only=not allow_private).run("stdio")


if __name__ == "__main__":
    main()
