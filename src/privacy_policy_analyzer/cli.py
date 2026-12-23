"""Click CLI for the policy analyzer (thin wrapper over the library).

Installed as the ``ppa`` console script::

    ppa https://example.com --report detailed
    ppa https://example.com --doc-type both
"""

import json
import os
from typing import Any

import click

from privacy_policy_analyzer.analysis import SOURCES, analyze
from privacy_policy_analyzer.cache import AnalysisCache
from privacy_policy_analyzer.discovery import DOC_TYPES
from privacy_policy_analyzer.htmlreport import render_html
from privacy_policy_analyzer.models import AnalyzerError
from privacy_policy_analyzer.tosdr import lookup_tosdr


@click.command()
@click.argument("url", required=False)
@click.option("--url", "url_option", default=None, hidden=True, help="Site or policy URL to analyze (legacy spelling; prefer the positional argument).")
@click.option("--doc-type", type=click.Choice([*DOC_TYPES, "both"]), default="privacy", help="Document to analyze: privacy policy, terms of service, or both.")
@click.option("--model", default=lambda: os.getenv("OPENAI_MODEL", "gpt-4o"), help="LLM model name.")
@click.option("--chunk-size", default=10000, type=int, help="Character-based chunk size.")
@click.option("--chunk-overlap", default=350, type=int, help="Overlap between chunks.")
@click.option("--max-chunks", default=30, type=int, help="Hard cap for analyzed chunks.")
@click.option("--report", type=click.Choice(["summary", "detailed", "full"]), default="summary", help="Report detail level.")
@click.option("--fetch", "fetch_method", type=click.Choice(["auto", "http", "selenium"]), default="auto", help="Fetch method preference.")
@click.option("--source", type=click.Choice(SOURCES), default="site", help="Document text from the site, from Open Terms Archive (ota), or OTA with the site as fallback (auto).")
@click.option("--no-discover", is_flag=True, help="Skip auto-discovery; analyze the given URL as-is.")
@click.option("--no-cache", is_flag=True, help="Ignore and do not update the on-disk cache.")
@click.option("--cache-dir", type=click.Path(file_okay=False), default=None, help="Cache directory (default: $PPA_CACHE_DIR or ~/.cache/privacy-policy-analyzer).")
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
    no_discover: bool,
    no_cache: bool,
    cache_dir: str | None,
    with_tosdr: bool,
    json_output: bool,
    html_path: str | None,
) -> None:
    """Policy Analyzer – privacy policy and terms of service scoring.

    URL is the site homepage or a direct privacy policy / terms URL.
    """
    url = url or url_option
    if not url:
        url = click.prompt("Enter a site (or policy) URL")

    doc_types = list(DOC_TYPES) if doc_type == "both" else [doc_type]
    current = {"doc_type": doc_types[0]}

    def on_progress(event: str, payload: dict[str, Any]) -> None:
        if json_output:
            return
        if event == "resolve_start":
            label = "Privacy Policy" if current["doc_type"] == "privacy" else "Terms of Service"
            click.secho(f"\n[1/3] Resolving {label} URL...", fg="cyan")
        elif event == "resolved":
            click.echo(
                f"      Resolved to: {click.style(payload['resolved_url'], fg='green')}"
                f" ({payload['seconds']:.2f}s)"
            )
        elif event == "fetch_start":
            click.secho("[2/3] Fetching Policy Content...", fg="cyan")
        elif event == "fetched":
            click.echo(
                f"      Content length: {payload['chars']} chars"
                f" ({payload['seconds']:.2f}s)"
            )
        elif event == "changes":
            if payload["changed"]:
                click.secho(
                    f"      Changed since {payload['since']}: +{payload['added_count']} / "
                    f"-{payload['removed_count']} sentences (was grade {payload['previous_grade']},"
                    f" score {payload['previous_overall_score']})",
                    fg="magenta",
                    err=True,
                )
            else:
                click.echo(f"      Unchanged since {payload['since']}", err=True)
        elif event == "analyze_start":
            if payload.get("cached"):
                click.secho(
                    f"[3/3] Reusing cached scores for {payload['num_chunks']} chunk(s) (unchanged text)",
                    fg="cyan",
                )
            else:
                click.secho(
                    f"[3/3] Analyzing {payload['num_chunks']} chunk(s) in parallel...",
                    fg="cyan",
                )

    error_messages = {
        "fetch_failed": "Error: Failed to fetch policy content.",
        "no_chunks": "Error: No text chunks produced.",
        "not_in_ota": "Error: Open Terms Archive does not track this document (try --source auto).",
        "no_valid_scores": "Error: No valid scores returned by model.",
        "reply_limit": (
            "Error: Every model reply hit the token limit (reasoning models spend it on hidden thinking). "
            "Raise PPA_MAX_REPLY_TOKENS, for example to 16000."
        ),
    }

    results = {}
    errors: dict[str, AnalyzerError] = {}
    cache = None if no_cache else AnalysisCache(cache_dir)
    for dt in doc_types:
        current["doc_type"] = dt
        try:
            results[dt] = analyze(
                url,
                doc_type=dt,
                model=model,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                max_chunks=max_chunks,
                fetch_method=fetch_method,
                discover=not no_discover,
                on_progress=on_progress,
                cache=cache,
                source=source,
            )
        except AnalyzerError as exc:
            click.secho(error_messages.get(exc.reason, f"Error: {exc.reason}."), fg="red", err=True)
            errors[dt] = exc
    if cache:
        cache.close()

    tosdr = lookup_tosdr(url) if with_tosdr and results else None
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


if __name__ == "__main__":
    main()
