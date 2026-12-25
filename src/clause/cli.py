"""Click CLI for Clause (thin wrapper over the library).

Installed as the ``clause`` console script::

    clause https://example.com --report detailed
    clause https://example.com --doc-type both
    clause ask https://example.com "Do they sell my data?"
"""

import difflib
import importlib
import re
import json
import os
import queue
import threading
from collections.abc import Callable
from typing import Any

import click

from clause.analysis import SOURCES, analyze
from clause.cache import AnalysisCache
from clause.disclosures import CHECKLISTS, DEFAULT_LAWS, normalize_laws
from clause.discovery import DOC_TYPES
from clause.htmlreport import render_html
from clause.models import AnalyzerError
from clause.prompts import normalize_language
from clause.tosdr import lookup_tosdr


def _language_option(ctx: click.Context, param: click.Parameter, value: str | None) -> str | None:
    try:
        return normalize_language(value)
    except ValueError as exc:
        raise click.BadParameter(str(exc)) from exc



@click.command()
@click.argument("url", required=False)
@click.option("--url", "url_option", default=None, hidden=True, help="Site or policy URL to analyze (legacy spelling; prefer the positional argument).")
@click.option("--doc-type", type=click.Choice([*DOC_TYPES, "both"]), default="privacy", help="Document to analyze: privacy policy, terms of service, or both.")
@click.option("--model", default=lambda: os.getenv("OPENAI_MODEL", "gpt-4o"), help="LLM model name.")
@click.option("--chunk-size", default=10000, type=int, help="Character-based chunk size.")
@click.option("--chunk-overlap", default=350, type=int, help="Overlap between chunks.")
@click.option("--max-chunks", default=30, type=click.IntRange(min=1), help="Hard cap for analyzed chunks.")
@click.option("--report", type=click.Choice(["summary", "detailed", "full"]), default="summary", help="Report detail level.")
@click.option("--fetch", "fetch_method", type=click.Choice(["auto", "http", "selenium"]), default="auto", help="Fetch method preference.")
@click.option("--source", type=click.Choice(SOURCES), default="site", help="Document text from the site, from Open Terms Archive (ota), or OTA with the site as fallback (auto).")
@click.option(
    "--law",
    "laws",
    multiple=True,
    type=click.Choice([*CHECKLISTS, "none"]),
    help="Privacy notice checklist to report; repeat for several. Replaces the default (gdpr and ccpa); none skips them.",
)
@click.option(
    "--lang",
    "language",
    default=None,
    callback=_language_option,
    help="Translate rationales, red flags and recommendations (detailed or full report, --html) into this language, for example Turkish or pt-BR; quotes stay as written.",
)
@click.option(
    "--flows",
    is_flag=True,
    help="Also list what data the privacy policy says it collects, why, and who receives it (detailed or full report, --html); one more model call.",
)
@click.option("--no-discover", is_flag=True, help="Skip auto-discovery; analyze the given URL as-is.")
@click.option("--no-cache", is_flag=True, help="Ignore and do not update the on-disk cache.")
@click.option("--cache-dir", type=click.Path(file_okay=False), default=None, help="Cache directory (default: $CLAUSE_CACHE_DIR or ~/.cache/clause).")
@click.option("--tosdr", "with_tosdr", is_flag=True, help="Also show the site's ToS;DR community grade (sends only the domain to api.tosdr.org).")
@click.option("--json", "json_output", is_flag=True, help="Print only the JSON report (no progress or performance output).")
@click.option("--html", "html_path", type=click.Path(dir_okay=False, writable=True), default=None, help="Also write a self-contained HTML report (detailed level) to this file.")
def main(
    url: str | None,
    url_option: str | None,
    doc_type: str,
    model: str,
    chunk_size: int,
    chunk_overlap: int,
    max_chunks: int,
    report: str,
    fetch_method: str,
    source: str,
    laws: tuple[str, ...],
    language: str | None,
    flows: bool,
    no_discover: bool,
    no_cache: bool,
    cache_dir: str | None,
    with_tosdr: bool,
    json_output: bool,
    html_path: str | None,
) -> None:
    """Grade a site's privacy policy or terms of service.

    URL is the site homepage or a direct privacy policy / terms URL.
    """
    url = url or url_option
    if not url:
        # stderr, so the prompt never mixes into JSON on stdout
        url = click.prompt("Enter a site (or policy) URL", err=True)

    doc_types = list(DOC_TYPES) if doc_type == "both" else [doc_type]

    def progress_for(dt: str) -> Any:
        label = "Privacy Policy" if dt == "privacy" else "Terms of Service"
        # Both documents run at once, so each line says which one it is about.
        tag = f"{label}: " if len(doc_types) > 1 else ""

        def on_progress(event: str, payload: dict[str, Any]) -> None:
            _report_progress(event, payload, label, tag)

        return None if json_output else on_progress

    def _report_progress(event: str, payload: dict[str, Any], label: str, tag: str) -> None:
        if event == "resolve_start":
            click.secho(f"\n[1/3] Resolving {label} URL...", fg="cyan")
        elif event == "resolved":
            click.echo(
                f"      {tag}Resolved to: {click.style(payload['resolved_url'], fg='green')}"
                f" ({payload['seconds']:.2f}s)"
            )
        elif event == "fetch_start":
            click.secho(f"[2/3] {tag}Fetching Policy Content...", fg="cyan")
        elif event == "fetched":
            click.echo(
                f"      {tag}Content length: {payload['chars']} chars"
                f" ({payload['seconds']:.2f}s)"
            )
        elif event == "changes":
            if payload["changed"]:
                click.secho(
                    f"      {tag}Changed since {payload['since']}: +{payload['added_count']} / "
                    f"-{payload['removed_count']} sentences (was grade {payload['previous_grade']},"
                    f" score {payload['previous_overall_score']})",
                    fg="magenta",
                    err=True,
                )
                for word, key in (
                    ("Now", "clauses_added"),
                    ("No longer found", "clauses_removed"),
                    ("Now", "flows_added"),
                    ("No longer", "flows_removed"),
                ):
                    if payload.get(key):
                        labels = ", ".join(c["label"] for c in payload[key])
                        click.secho(f"      {tag}{word}: {labels}", fg="magenta", err=True)
            else:
                click.echo(f"      {tag}Unchanged since {payload['since']}", err=True)
        elif event == "analyze_start":
            if payload.get("cached"):
                click.secho(
                    f"[3/3] {tag}Reusing cached scores for {payload['num_chunks']} chunk(s) (unchanged text)",
                    fg="cyan",
                )
            else:
                click.secho(
                    f"[3/3] {tag}Analyzing {payload['num_chunks']} chunk(s) in parallel...",
                    fg="cyan",
                )

    error_messages = {
        "fetch_failed": "Error: Failed to fetch policy content.",
        "not_found": "Error: No document found on that site. Pass the document's own URL to analyze it.",
        "no_chunks": "Error: No text chunks produced.",
        "not_in_ota": "Error: Open Terms Archive does not track this document (try --source auto).",
        "no_valid_scores": "Error: No valid scores returned by model.",
        "reply_limit": (
            "Error: Every model reply hit the token limit (reasoning models spend it on hidden thinking). "
            "Raise CLAUSE_MAX_REPLY_TOKENS, for example to 16000."
        ),
    }

    if "none" in laws and len(set(laws)) > 1:
        raise click.UsageError("--law none cannot be combined with a law.")
    if language and report == "summary" and not html_path:
        # The summary has no finding text, so a translation would be a model call nobody sees.
        raise click.UsageError("--lang translates the findings, which only --report detailed or full and --html show.")
    if flows and report == "summary" and not html_path:
        raise click.UsageError("--flows adds data practices, which only --report detailed or full and --html show.")
    if flows and doc_type == "terms":
        raise click.UsageError("--flows reads privacy policies; use it with --doc-type privacy or both.")
    chosen_laws = normalize_laws([law for law in laws if law != "none"]) if laws else DEFAULT_LAWS
    results = {}
    errors: dict[str, AnalyzerError] = {}
    cache = None if no_cache else AnalysisCache(cache_dir)

    def run_one(dt: str) -> tuple[str, Any, AnalyzerError | None]:
        try:
            result = analyze(
                url,
                doc_type=dt,
                model=model,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                max_chunks=max_chunks,
                fetch_method=fetch_method,
                discover=not no_discover,
                on_progress=progress_for(dt),
                cache=cache,
                source=source,
                laws=chosen_laws,
                language=language,
                flows=flows,
            )
        except AnalyzerError as exc:
            return dt, None, exc
        return dt, result, None

    # The documents and the ToS;DR lookup are independent network and model work.
    tosdr_job = _in_background([lambda: lookup_tosdr(url)]) if with_tosdr else None
    for dt, result, exc in _run_all([lambda dt=dt: run_one(dt) for dt in doc_types]):
        if exc is None:
            results[dt] = result
        else:
            click.secho(error_messages.get(exc.reason, f"Error: {exc.reason}."), fg="red", err=True)
            errors[dt] = exc
    tosdr = _take(tosdr_job)[1] if tosdr_job and results else None
    if cache:
        cache.close()

    if html_path and results:
        detailed = {
            dt: results[dt].to_dict(report="detailed") if dt in results else errors[dt].to_dict()
            for dt in doc_types
        }
        with open(html_path, "w", encoding="utf-8") as fh:
            fh.write(render_html(url, detailed, tosdr))

    if len(doc_types) == 1:
        if errors:
            click.echo(json.dumps(errors[doc_type].to_dict()))
            raise SystemExit(1)
        out = results[doc_type].to_dict(report=report)
        if tosdr is not None:
            out["tosdr"] = tosdr
        click.echo(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        # Partial success is still useful output; only fail when nothing was analyzed.
        status = "error" if not results else "partial" if errors else "ok"
        documents = {
            dt: results[dt].to_dict(report=report) if dt in results else errors[dt].to_dict()
            for dt in doc_types
        }
        combined: dict[str, Any] = {"status": status, "url": url, "documents": documents}
        if tosdr is not None:
            combined["tosdr"] = tosdr
        click.echo(json.dumps(combined, ensure_ascii=False, indent=2))
        if not results:
            raise SystemExit(1)

    if json_output:
        return

    # --- Performance summary (stderr, won't pollute JSON stdout) ---
    for dt, result in results.items():
        t = result.timings
        click.secho("\n" + "=" * 40, fg="yellow", err=True)
        click.secho(f"Performance Summary ({dt})", bold=True, err=True)
        click.secho("-" * 40, fg="yellow", err=True)
        click.echo(f"  Discovery:    {t['discovery']:>6.2f}s", err=True)
        click.echo(f"  Fetching:     {t['fetch']:>6.2f}s", err=True)
        click.echo(f"  LLM Analysis: {t['analysis']:>6.2f}s", err=True)
        click.echo(f"  Total:        {t['total']:>6.2f}s", err=True)
        if result.num_chunks:
            click.echo(f"  Per chunk:    {(t['analysis'] / result.num_chunks):>6.2f}s", err=True)
        click.secho("=" * 40 + "\n", fg="yellow", err=True)


def _in_background(jobs: list[Callable[[], Any]]) -> "queue.Queue[tuple[int, Any, BaseException | None]]":
    """Start each job on a daemon thread; outcomes arrive on the queue as they finish.

    Daemon threads, not an executor: an executor's exit waits for every job, so Ctrl-C
    or one document's crash would wait for the other document's model calls.
    """
    done: queue.Queue[tuple[int, Any, BaseException | None]] = queue.Queue()

    def work(i: int, job: Callable[[], Any]) -> None:
        try:
            done.put((i, job(), None))
        except BaseException as exc:
            done.put((i, None, exc))

    for i, job in enumerate(jobs):
        threading.Thread(target=work, args=(i, job), daemon=True).start()
    return done


def _take(done: "queue.Queue[tuple[int, Any, BaseException | None]]") -> tuple[int, Any]:
    """The next finished job's index and result, raising its exception at once."""
    i, value, exc = done.get()
    if exc is not None:
        raise exc
    return i, value


def _run_all(jobs: list[Callable[[], Any]]) -> list[Any]:
    """Run the jobs at once and return their results in job order."""
    if len(jobs) == 1:
        return [jobs[0]()]
    done = _in_background(jobs)
    ordered: list[Any] = [None] * len(jobs)
    for _ in jobs:
        i, value = _take(done)
        ordered[i] = value
    return ordered


# Each subcommand's module is imported only when it runs: the server and MCP
# modules need optional extras, and `clause <url>` should not pay for them.
SUBCOMMANDS = {
    "ask": ("questions", "Answer a question from a policy, quoting the text."),
    "find": ("find", "Find a site's privacy policy and terms links, without a model."),
    "compare": ("compare", "Line up several sites' grades and named clauses."),
    "watch": ("watch", "Re-check sites and report changed documents."),
    "serve": ("server", "Run the HTTP API (needs the server extra)."),
    "mcp": ("mcp_server", "Run the MCP server for AI assistants (needs the mcp extra)."),
    "bench": ("bench", "Measure agreement with ToS;DR grades."),
    "eval": ("unfair_eval", "Score clause detection on LexGLUE UNFAIR-ToS."),
    "eval-flows": ("flows_eval", "Score data-practice extraction on the OPP-115 corpus."),
    "eval-ask": ("ask_eval", "Score question answering on PrivacyQA."),
    "history": ("history", "Show how a document changed, from Wayback Machine captures."),
    "app": ("stores", "Show an app's privacy label from the App Store or Google Play."),
    "tosdr-audit": ("tosdr_audit", "Check a site's ToS;DR points against its current text."),
}


_BARE_WORD = re.compile(r"[a-z][a-z-]*")


class _ClauseGroup(click.Group):
    """`clause <url>` analyzes; `clause <subcommand> ...` runs that subcommand."""

    def list_commands(self, ctx: click.Context) -> list[str]:
        return ["analyze", *SUBCOMMANDS]

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        if cmd_name == "analyze":
            return main
        if cmd_name in SUBCOMMANDS:
            command: click.Command = importlib.import_module(f"clause.{SUBCOMMANDS[cmd_name][0]}").main
            return command
        return None

    def format_commands(self, ctx: click.Context, formatter: click.HelpFormatter) -> None:
        rows = [("analyze", "Grade a document (the default: clause <url>)."), *((n, h) for n, (_, h) in SUBCOMMANDS.items())]
        with formatter.section("Commands"):
            formatter.write_dl(rows)

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        # Shell completion parses the words typed so far; it must see the subcommands.
        if ctx.resilient_parsing:
            return super().parse_args(ctx, args)
        first = args[0] if args else None
        if first == "help":
            args = ["--help"]
        elif first is not None and _BARE_WORD.fullmatch(first) and first not in self.list_commands(ctx):
            # "comapre" is a typo, not a site: sites have a dot ("localhost" has no near command).
            if near := difflib.get_close_matches(first, list(SUBCOMMANDS), n=1):
                ctx.fail(f"No such command '{first}'. Did you mean '{near[0]}'?")
        if not args or args[0] not in [*self.list_commands(ctx), *ctx.help_option_names, "--version"]:
            args = ["analyze", *args]
        return super().parse_args(ctx, args)


@click.group(cls=_ClauseGroup, context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_name="clause", prog_name="clause")
def run() -> None:
    """Clause: grade privacy policies and terms of service, quoting the text behind each finding.

    Run `clause <url>` to grade a site, or `clause <command> --help` for a command's options.
    """


if __name__ == "__main__":
    run()
