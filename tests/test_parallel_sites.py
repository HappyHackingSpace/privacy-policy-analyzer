"""Several sites are analyzed at once, results stay in input order, and Ctrl-C drops queued work."""

import json
import signal
import subprocess
import sys
import threading
import time

import pytest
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
    def slow(site, doc_type, model, cache, flows=False):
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

    def slow(site, doc_type, model, cache, flows=False):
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
    # Each site prints when it starts. Counting starts, rather than timing the exit, keeps
    # the test exact on a loaded CI runner where the interpreter itself starts slowly.
    # CI runners start jobs with SIGINT ignored, which children inherit; restore Python's handler.
    code = (
        "import signal; signal.signal(signal.SIGINT, signal.default_int_handler);"
        "import time; from clause import watch; from clause.cache import AnalysisCache;"
        "from clause.models import FetchError\n"
        # A per-site failure, which watch records and moves past, so only Ctrl-C can stop the run.
        "def analyze(site, **kw):\n"
        "    print('start', flush=True); time.sleep(1.0); raise FetchError('fetch_failed', site)\n"
        "watch.analyze = analyze;"
        f"cache = AnalysisCache({str(tmp_path)!r});"
        "watch.watch_sites([f's{i}.example' for i in range(8)], ['privacy'], cache=cache, jobs=2)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        assert proc.stdout.readline().strip() == "start"
        proc.send_signal(signal.SIGINT)
        rest = proc.communicate(timeout=20)[0]
    finally:
        # A timeout must not leave the child running after the test (seen for an hour under load).
        proc.kill()
        proc.wait()
    # Only the two sites already running finish; the six queued ones never start.
    assert 1 + rest.count("start") <= 2


def test_watch_checks_each_site_once_however_it_is_spelled(monkeypatch, tmp_path):
    seen = []

    def analyze(site, doc_type, model, cache, flows=False):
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
        watch, "analyze", lambda site, doc_type, model, cache, flows=False: _result(site, doc_type)
    )
    monkeypatch.setattr(
        watch, "change_entry", lambda site, report, include_minor: {"site": site}
    )
    sites = ["b.example", "a.example", "https://b.example/"]
    with AnalysisCache(tmp_path) as cache:
        entries, _ = watch.watch_sites(sites, ["privacy"], model="m", cache=cache)
    assert [e["site"] for e in entries] == ["b.example", "a.example"]


def test_ctrl_c_while_queuing_cancels_the_queued_items(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from clause import parallel

    release = threading.Event()
    ran: list[int] = []

    def fn(i):
        ran.append(i)
        release.wait(5)

    real_submit = ThreadPoolExecutor.submit
    calls = []

    def submit(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 4:
            # Items 0 and 1 hold both workers and item 2 waits in the queue.
            threading.Timer(0.2, release.set).start()
            raise KeyboardInterrupt
        return real_submit(self, *args, **kwargs)

    monkeypatch.setattr(ThreadPoolExecutor, "submit", submit)
    with pytest.raises(KeyboardInterrupt):
        parallel.map_bounded(fn, list(range(6)), jobs=2)
    assert sorted(ran) == [0, 1]
