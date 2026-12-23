"""Several sites are analyzed at once, results stay in input order, and Ctrl-C drops queued work."""

import json
import signal
import subprocess
import sys
import time

from click.testing import CliRunner

from clause import AnalysisResult, compare, watch
from clause.cache import AnalysisCache

SLOW = 0.3


def _result(site, doc_type="privacy"):
    agg = {
        "overall_score": 80.0,
        "confidence": 1.0,
        "top_strengths": [],
        "top_risks": [],
        "red_flags": [],
    }
    return AnalysisResult(
        site, f"https://{site}/privacy", "m", 1, 1, agg, doc_type=doc_type
    )


def test_compare_analyzes_sites_at_once_in_input_order(monkeypatch, tmp_path):
    def slow(site, doc_type, model, cache):
        time.sleep(SLOW * (3 - ["a.example", "b.example", "c.example"].index(site)))
        return _result(site, doc_type)

    monkeypatch.setattr(compare, "analyze", slow)
    started = time.monotonic()
    out = CliRunner().invoke(
        compare.main,
        ["a.example", "b.example", "c.example", "--cache-dir", str(tmp_path)],
    )
    assert out.exit_code == 0, out.output
    assert time.monotonic() - started < 5 * SLOW
    assert [s["site"] for s in json.loads(out.stdout)["sites"]] == [
        "a.example",
        "b.example",
        "c.example",
    ]


def test_watch_analyzes_sites_at_once(monkeypatch, tmp_path):
    seen = []

    def slow(site, doc_type, model, cache):
        time.sleep(SLOW)
        seen.append((site, doc_type))
        return _result(site, doc_type)

    monkeypatch.setattr(watch, "analyze", slow)
    sites = [f"s{i}.example" for i in range(4)]
    started = time.monotonic()
    with AnalysisCache(tmp_path) as cache:
        watch.watch_sites(sites, ["privacy", "terms"], model="m", cache=cache, jobs=8)
    assert time.monotonic() - started < 3 * SLOW
    assert sorted(seen) == sorted((s, d) for s in sites for d in ("privacy", "terms"))


def test_ctrl_c_drops_sites_not_started_yet(tmp_path):
    code = (
        "import time; from clause import watch; from clause.cache import AnalysisCache;"
        "watch.analyze = lambda site, **kw: time.sleep(1.5);"
        f"cache = AnalysisCache({str(tmp_path)!r});"
        "watch.watch_sites([f's{i}.example' for i in range(8)], ['privacy'], cache=cache, jobs=2)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    time.sleep(1.0)
    proc.send_signal(signal.SIGINT)
    started = time.monotonic()
    proc.wait(timeout=20)
    # The two running sites finish (about 0.5 s left); the six queued ones never start (6 s).
    assert time.monotonic() - started < 2.5


def test_watch_checks_each_site_once_however_it_is_spelled(monkeypatch, tmp_path):
    seen = []

    def analyze(site, doc_type, model, cache):
        seen.append(site)
        return _result(site, doc_type)

    monkeypatch.setattr(watch, "analyze", analyze)
    sites = [
        "https://Example.com",
        "https://example.com/",
        "example.com",
        "https://example.com/Legal",
    ]
    with AnalysisCache(tmp_path) as cache:
        watch.watch_sites(sites, ["privacy"], model="m", cache=cache)
    assert sorted(seen) == ["https://Example.com", "https://example.com/Legal"]


def test_watch_keeps_the_first_spelling_and_the_list_order(monkeypatch, tmp_path):
    monkeypatch.setattr(
        watch, "analyze", lambda site, doc_type, model, cache: _result(site, doc_type)
    )
    monkeypatch.setattr(
        watch, "change_entry", lambda site, report, include_minor: {"site": site}
    )
    sites = ["b.example", "a.example", "https://b.example/"]
    with AnalysisCache(tmp_path) as cache:
        entries, _ = watch.watch_sites(sites, ["privacy"], model="m", cache=cache)
    assert [e["site"] for e in entries] == ["b.example", "a.example"]
