"""Smoke tests for the clause click CLI (no network or LLM access needed)."""

import json

import pytest
from click.testing import CliRunner

from clause import AnalysisResult, FetchError
from clause.cli import main


def test_help_exits_zero():
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "URL" in result.output
    assert "--report" in result.output
    assert "--json" in result.output


def test_bad_report_choice_is_usage_error():
    result = CliRunner().invoke(main, ["https://example.com", "--report", "nope"])
    assert result.exit_code == 2
    assert "Invalid value" in result.output


def test_unknown_option_is_usage_error():
    result = CliRunner().invoke(main, ["https://example.com", "--no-such-flag"])
    assert result.exit_code == 2


def _fake_result() -> AnalysisResult:
    return AnalysisResult(
        url="https://example.com",
        resolved_url="https://example.com/privacy",
        model="fake-model",
        num_chunks=1,
        valid_chunks=1,
        aggregate={
            "overall_score": 70.0,
            "confidence": 1.0,
            "category_scores": {},
            "top_strengths": [],
            "top_risks": [],
            "red_flags": [],
            "recommendations": [],
        },
        chunk_results=[{"index": 1}],
        timings={"discovery": 0.0, "fetch": 0.0, "analysis": 0.0, "total": 0.0},
    )


def test_json_flag_prints_only_json(monkeypatch):
    import clause.cli as cli_mod

    monkeypatch.setattr(cli_mod, "analyze", lambda url, **kwargs: _fake_result())
    result = CliRunner().invoke(main, ["https://example.com", "--json"])
    assert result.exit_code == 0
    out = json.loads(result.output)
    assert out["status"] == "ok"
    assert out["overall_score"] == 70.0
    assert out["resolved_url"] == "https://example.com/privacy"


def test_positional_and_legacy_url_option_agree(monkeypatch):
    import clause.cli as cli_mod

    seen: list[str] = []

    def fake_analyze(url, **kwargs):
        seen.append(url)
        return _fake_result()

    monkeypatch.setattr(cli_mod, "analyze", fake_analyze)
    runner = CliRunner()
    assert runner.invoke(main, ["https://a.example", "--json"]).exit_code == 0
    assert runner.invoke(main, ["--url", "https://b.example", "--json"]).exit_code == 0
    assert seen == ["https://a.example", "https://b.example"]


def test_fetch_error_prints_error_json_and_exits_1(monkeypatch):
    import clause.cli as cli_mod

    def fake_analyze(url, **kwargs):
        raise FetchError("fetch_failed", url, url + "/privacy")

    monkeypatch.setattr(cli_mod, "analyze", fake_analyze)
    result = CliRunner().invoke(main, ["https://example.com", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.output.strip().splitlines()[-1])
    assert payload == {
        "status": "error",
        "reason": "fetch_failed",
        "url": "https://example.com",
        "resolved_url": "https://example.com/privacy",
    }


def test_doc_type_both_reports_each_document(monkeypatch):
    import clause.cli as cli_mod

    def fake_analyze(url, doc_type, **kwargs):
        if doc_type == "terms":
            raise FetchError("fetch_failed", url, url + "/terms")
        return _fake_result()

    monkeypatch.setattr(cli_mod, "analyze", fake_analyze)
    result = CliRunner().invoke(main, ["https://example.com", "--doc-type", "both", "--json"])
    assert result.exit_code == 0
    out = json.loads(result.stdout)
    assert out["status"] == "partial"
    assert out["documents"]["privacy"]["overall_score"] == 70.0
    assert out["documents"]["terms"]["reason"] == "fetch_failed"


def test_doc_type_both_exits_1_when_all_fail(monkeypatch):
    import clause.cli as cli_mod

    def fake_analyze(url, doc_type, **kwargs):
        raise FetchError("fetch_failed", url, None)

    monkeypatch.setattr(cli_mod, "analyze", fake_analyze)
    result = CliRunner().invoke(main, ["https://example.com", "--doc-type", "both", "--json"])
    assert result.exit_code == 1
    assert json.loads(result.stdout)["status"] == "error"


def test_doc_type_terms_is_passed_through(monkeypatch):
    import clause.cli as cli_mod

    seen: list[str] = []

    def fake_analyze(url, doc_type, **kwargs):
        seen.append(doc_type)
        return _fake_result()

    monkeypatch.setattr(cli_mod, "analyze", fake_analyze)
    assert CliRunner().invoke(main, ["https://example.com", "--doc-type", "terms", "--json"]).exit_code == 0
    assert seen == ["terms"]


def test_cache_on_by_default_and_off_with_no_cache(monkeypatch, tmp_path):
    import clause.cli as cli_mod

    seen: list[object] = []

    def fake_analyze(url, cache=None, **kwargs):
        seen.append(cache)
        return _fake_result()

    monkeypatch.setattr(cli_mod, "analyze", fake_analyze)
    runner = CliRunner()
    assert runner.invoke(main, ["https://example.com", "--json", "--cache-dir", str(tmp_path)]).exit_code == 0
    assert runner.invoke(main, ["https://example.com", "--json", "--no-cache"]).exit_code == 0
    assert seen[0] is not None and seen[0].directory == tmp_path
    assert seen[1] is None


def test_clause_group_analyzes_a_bare_url(monkeypatch):
    import clause.cli as cli_mod

    monkeypatch.setattr(cli_mod, "analyze", lambda url, **kwargs: _fake_result())
    result = CliRunner().invoke(cli_mod.run, ["https://example.com", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output)["overall_score"] == 70.0
    leading_option = CliRunner().invoke(cli_mod.run, ["--json", "https://example.com"])
    assert json.loads(leading_option.output)["overall_score"] == 70.0


def test_clause_group_runs_subcommands():
    from clause.cli import run

    result = CliRunner().invoke(run, ["ask", "--help"])
    assert result.exit_code == 0
    assert result.output.startswith("Usage: run ask [OPTIONS] SITE QUESTION")
    assert CliRunner().invoke(run, ["--version"]).exit_code == 0


def test_clause_help_lists_commands_without_loading_extras():
    import subprocess
    import sys

    code = (
        "import sys; from click.testing import CliRunner; from clause.cli import run;"
        "out = CliRunner().invoke(run, ['--help']).output;"
        "print('serve' in out and 'tosdr-audit' in out, 'fastapi' in sys.modules, 'mcp' in sys.modules)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.split()
    assert out == ["True", "False", "False"]


def test_a_mistyped_subcommand_gets_a_suggestion_not_an_analysis(monkeypatch):
    import clause.cli as cli_mod

    monkeypatch.setattr(cli_mod, "analyze", lambda url, **kw: pytest.fail(f"analyzed {url!r}"))
    result = CliRunner().invoke(cli_mod.run, ["comapre", "a.com", "b.com"])
    assert result.exit_code == 2
    assert "Did you mean 'compare'?" in result.output


def test_clause_help_shows_the_command_list():
    from clause.cli import run

    result = CliRunner().invoke(run, ["help"])
    assert result.exit_code == 0
    assert "tosdr-audit" in result.output


def test_shell_completion_lists_subcommands():
    from click.shell_completion import ShellComplete

    from clause.cli import run

    names = [c.value for c in ShellComplete(run, {}, "clause", "_CLAUSE_COMPLETE").get_completions([], "as")]
    assert names == ["ask"]


def test_python_m_clause_cli_runs_the_group():
    import subprocess
    import sys

    out = subprocess.run([sys.executable, "-m", "clause.cli", "--help"], capture_output=True, text=True, check=True).stdout
    assert "tosdr-audit" in out


def test_both_documents_and_tosdr_are_fetched_at_once(monkeypatch):
    import time

    import clause.cli as cli_mod

    def slow_analyze(url, **kwargs):
        time.sleep(0.3)
        return _fake_result()

    def slow_tosdr(url):
        time.sleep(0.3)
        return {"service": "Example", "grade": "B"}

    monkeypatch.setattr(cli_mod, "analyze", slow_analyze)
    monkeypatch.setattr(cli_mod, "lookup_tosdr", slow_tosdr)
    started = time.monotonic()
    result = CliRunner().invoke(main, ["https://example.com", "--doc-type", "both", "--tosdr", "--json"])
    assert result.exit_code == 0
    out = json.loads(result.output)
    assert list(out["documents"]) == ["privacy", "terms"]
    assert out["tosdr"]["grade"] == "B"
    assert time.monotonic() - started < 0.6


def test_a_crash_in_one_document_surfaces_without_waiting_for_the_other(monkeypatch):
    import time

    import clause.cli as cli_mod

    def analyze(url, doc_type, **kwargs):
        if doc_type == "terms":
            raise RuntimeError("OPENAI_API_KEY is not set")
        time.sleep(1)
        return _fake_result()

    monkeypatch.setattr(cli_mod, "analyze", analyze)
    started = time.monotonic()
    result = CliRunner().invoke(main, ["https://example.com", "--doc-type", "both", "--json"])
    assert isinstance(result.exception, RuntimeError)
    assert time.monotonic() - started < 0.5


def test_tosdr_is_not_awaited_when_every_document_failed(monkeypatch):
    import time

    import clause.cli as cli_mod

    def failing(url, doc_type, **kwargs):
        raise FetchError("fetch_failed", url, None)

    def slow_tosdr(url):
        time.sleep(1)
        return {"grade": "B"}

    monkeypatch.setattr(cli_mod, "analyze", failing)
    monkeypatch.setattr(cli_mod, "lookup_tosdr", slow_tosdr)
    started = time.monotonic()
    result = CliRunner().invoke(main, ["https://example.com", "--doc-type", "both", "--tosdr", "--json"])
    assert result.exit_code == 1
    assert time.monotonic() - started < 0.5


@pytest.mark.parametrize("doc_type", ["privacy", "both"])
def test_ctrl_c_stops_the_command_at_once(doc_type):
    import signal
    import subprocess
    import sys
    import time

    # CI runners can start jobs with SIGINT ignored, which children inherit; restore the
    # handler a terminal would give so the test measures the CLI, not the runner.
    code = (
        "import signal, time, clause.cli as c;"
        "signal.signal(signal.SIGINT, signal.default_int_handler);"
        "c.analyze = lambda url, **kw: time.sleep(5);"
        f"c.run(['https://example.com', '--doc-type', '{doc_type}', '--json'])"
    )
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.5)
        proc.send_signal(signal.SIGINT)
        started = time.monotonic()
        proc.wait(timeout=10)
    finally:
        # A timeout must not leave the child running after the test.
        proc.kill()
        proc.wait()
    assert time.monotonic() - started < 1.5


def test_max_chunks_must_be_positive():
    result = CliRunner().invoke(main, ["https://example.com", "--max-chunks", "0"])
    assert result.exit_code == 2


def test_url_prompt_keeps_json_stdout_clean(monkeypatch):
    import clause.cli as cli_mod

    monkeypatch.setattr(cli_mod, "analyze", lambda url, **kwargs: _fake_result())
    result = CliRunner().invoke(main, ["--json"], input="https://example.com\n")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["status"] == "ok"
    assert "Enter a site" in result.stderr
