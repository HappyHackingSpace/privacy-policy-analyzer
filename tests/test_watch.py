from xml.etree import ElementTree as ET

import requests
from click.testing import CliRunner

import clause
from clause import analysis, watch

ATOM = "{http://www.w3.org/2005/Atom}"


def _stub(monkeypatch, texts):
    """Each analyze() call fetches the next text in ``texts``."""
    versions = iter(texts)
    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", None)
    )
    monkeypatch.setattr(
        analysis, "fetch_policy_text", lambda url, prefer="auto": next(versions)
    )
    reply = {"scores": {k: 7 for k in clause.SCORING_WEIGHTS}, "rationales": {}}
    monkeypatch.setattr(
        analysis, "analyze_chunk_json", lambda chunk, model, doc_type, laws=None, language=None: dict(reply)
    )


def test_only_changed_documents_produce_entries(monkeypatch, tmp_path):
    v1 = "We collect your email. We keep it for a year."
    v2 = "We collect your email. We sell it to partners <b>&amp; affiliates</b>."
    _stub(monkeypatch, [v1, v1, v2])
    cache = clause.AnalysisCache(tmp_path / "c")
    for expected in (0, 0):  # first sight, then unchanged
        entries, errors = watch.watch_sites(
            ["https://a.example"], ["privacy"], model="m", cache=cache
        )
        assert (len(entries), errors) == (expected, [])
    entries, _ = watch.watch_sites(
        ["https://a.example"], ["privacy"], model="m", cache=cache
    )
    (entry,) = entries
    assert entry["document_url"] == "https://a.example/privacy"
    assert entry["added"] == ["We sell it to partners <b>&amp; affiliates</b>."]
    assert entry["removed"] == ["We keep it for a year."]

    feed = tmp_path / "changes.xml"
    watch._update_feed(feed, entries)
    root = ET.fromstring(feed.read_text())
    (node,) = root.findall(f"{ATOM}entry")
    assert node.find(f"{ATOM}link").get("href") == "https://a.example/privacy"
    # Policy text is escaped, never injected as markup into the feed.
    assert (
        "+ We sell it to partners <b>&amp; affiliates</b>."
        in node.find(f"{ATOM}summary").text
    )


def test_feed_keeps_newest_first_and_caps_history(monkeypatch, tmp_path):
    monkeypatch.setattr(watch, "MAX_FEED_ENTRIES", 3)
    feed = tmp_path / "f.xml"

    def entry(n):
        return {
            "site": f"s{n}",
            "doc_type": "terms",
            "document_url": f"https://s{n}.example/t",
            "grade": "C",
            "previous_grade": "B",
            "added_count": 1,
            "removed_count": 0,
            "added": ["x"],
            "removed": [],
            "seen_at": f"2026-01-0{n}T00:00:00+00:00",
        }

    watch._update_feed(feed, [entry(1), entry(2)])
    watch._update_feed(feed, [entry(3), entry(4)])
    titles = [
        e.find(f"{ATOM}title").text
        for e in ET.fromstring(feed.read_text()).findall(f"{ATOM}entry")
    ]
    assert [t.split()[0] for t in titles] == ["s4", "s3", "s2"]
    assert "grade B to C" in titles[0]


def test_cli_posts_changes_to_webhook(monkeypatch, tmp_path):
    sites = tmp_path / "sites.txt"
    sites.write_text("# watched\nhttps://a.example  # comment\n")
    change = {"site": "https://a.example", "doc_type": "privacy"}
    monkeypatch.setattr(
        watch,
        "watch_sites",
        lambda s, d, model, cache, include_minor, jobs: (
            ([change], []) if s == ["https://a.example"] else ([], [])
        ),
    )
    posted = {}

    class Resp:
        def raise_for_status(self):
            pass

    monkeypatch.setattr(
        watch.requests,
        "post",
        lambda url, json, timeout: posted.update(url=url, json=json) or Resp(),
    )
    out = CliRunner().invoke(
        watch.main,
        [
            str(sites),
            "--webhook",
            "https://hooks.example/x",
            "--cache-dir",
            str(tmp_path / "c"),
        ],
    )
    assert out.exit_code == 0, out.output
    assert posted == {"url": "https://hooks.example/x", "json": {"changes": [change]}}


def test_an_unexpected_error_on_one_site_keeps_the_others(monkeypatch, tmp_path):
    v1, v2 = "We collect your email. We keep it.", "We collect your email. We sell it."
    texts = {
        "https://a.example": iter([v1, v2]),
        "https://b.example": iter(["B first version.", "B changed its policy text."]),
    }
    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url, url)
    )
    monkeypatch.setattr(
        analysis, "fetch_policy_text", lambda url, prefer="auto": next(texts[url])
    )
    def llm(chunk, model, doc_type, laws=None, language=None):
        # Sites run in parallel, so fail by content (site b's second run), not call order.
        if "B changed" in chunk:
            raise RuntimeError("OPENAI_API_KEY is not set")
        return {"scores": {k: 7 for k in clause.SCORING_WEIGHTS}, "rationales": {}}

    monkeypatch.setattr(analysis, "analyze_chunk_json", llm)
    cache = clause.AnalysisCache(tmp_path / "c")
    sites = ["https://a.example", "https://b.example"]
    watch.watch_sites(sites, ["privacy"], model="m", cache=cache)
    entries, errors = watch.watch_sites(sites, ["privacy"], model="m", cache=cache)
    assert [e["site"] for e in entries] == ["https://a.example"]
    assert errors == [
        {
            "site": "https://b.example",
            "doc_type": "privacy",
            "status": "error",
            "reason": "RuntimeError: OPENAI_API_KEY is not set",
        }
    ]


def test_failed_webhook_keeps_changes_for_the_next_run(monkeypatch, tmp_path):
    sites = tmp_path / "sites.txt"
    sites.write_text("https://a.example\n")
    runs = iter([[{"site": "1"}], [{"site": "2"}]])
    monkeypatch.setattr(
        watch, "watch_sites", lambda s, d, model, cache, include_minor, jobs: (next(runs), [])
    )
    posted = []

    class Resp:
        def __init__(self, ok):
            self.ok = ok

        def raise_for_status(self):
            if not self.ok:
                raise requests.HTTPError("503")

    outcomes = iter([False, True])
    monkeypatch.setattr(
        watch.requests,
        "post",
        lambda url, json, timeout: posted.append(json) or Resp(next(outcomes)),
    )
    args = [
        str(sites),
        "--webhook",
        "https://hooks.example/x",
        "--cache-dir",
        str(tmp_path / "c"),
    ]
    first = CliRunner().invoke(watch.main, args)
    assert first.exit_code == 1
    assert "webhook" in first.output
    second = CliRunner().invoke(watch.main, args)
    assert second.exit_code == 0, second.output
    assert posted == [
        {"changes": [{"site": "1"}]},
        {"changes": [{"site": "1"}, {"site": "2"}]},
    ]
    assert not (tmp_path / "c" / "watch-webhook-outbox.json").exists()


def test_control_characters_do_not_break_the_feed(tmp_path):
    feed = tmp_path / "f.xml"
    entry = {
        "site": "s\x00",
        "doc_type": "terms",
        "document_url": "https://s.example/t\x1f",
        "grade": "C",
        "previous_grade": None,
        "added_count": 1,
        "removed_count": 0,
        "added": ["bad\x08 char\x0c here\ufffe"],
        "removed": [],
        "seen_at": "2026-01-01T00:00:00+00:00",
    }
    watch._update_feed(feed, [entry])
    node = ET.fromstring(feed.read_text()).find(f"{ATOM}entry")
    assert node.find(f"{ATOM}summary").text == "+ bad char here"


def test_date_only_edits_are_skipped_unless_asked_for(monkeypatch, tmp_path):
    v1 = "We collect your email. Last updated: March 1, 2026."
    v2 = "We collect your email. Last updated: April 2, 2026."
    _stub(monkeypatch, [v1, v2, v1])
    cache = clause.AnalysisCache(tmp_path / "c")
    site = ["https://a.example"]
    watch.watch_sites(site, ["privacy"], model="m", cache=cache)
    assert watch.watch_sites(site, ["privacy"], model="m", cache=cache) == ([], [])
    entries, _ = watch.watch_sites(site, ["privacy"], model="m", cache=cache, include_minor=True)
    assert len(entries) == 1


def test_entries_name_clauses_that_appeared_or_went_away(tmp_path):
    result = {
        "doc_type": "terms",
        "resolved_url": "https://a.example/terms",
        "grade": "D",
        "changes": {
            "changed": True,
            "previous_grade": "C",
            "added_count": 1,
            "removed_count": 0,
            "added": ["We may train AI on your <content>."],
            "removed": [],
            "clauses_added": [{"key": "trains_ai_on_user_content", "label": "Trains AI on your content", "polarity": "bad", "evidence": "train AI on your <content>"}],
            "clauses_removed": [{"key": "notice_before_changes", "label": "Gives notice before changes", "polarity": "good"}],
        },
    }
    entry = watch.change_entry("a.example", result)
    feed = tmp_path / "changes.xml"
    watch._update_feed(feed, [entry])
    node = ET.fromstring(feed.read_text()).find(f"{ATOM}entry")
    assert node.find(f"{ATOM}title").text.endswith(
        "; now: Trains AI on your content; no longer found: Gives notice before changes"
    )
    summary = node.find(f"{ATOM}summary").text
    assert summary.startswith('Now: Trains AI on your content: "train AI on your <content>"\nNo longer found: Gives notice')


def test_feed_entries_stored_before_clause_tracking_still_render(tmp_path):
    old = {
        "site": "a.example", "doc_type": "privacy", "document_url": "https://a.example/privacy", "grade": "B",
        "previous_grade": "B", "added_count": 1, "removed_count": 0, "added": ["x."], "removed": [],
        "seen_at": "2026-12-01T00:00:00+00:00",
    }
    assert "<entry>" in watch.render_atom([old])


def _label(collected):
    return {
        "status": "ok",
        "store": "google_play",
        "app_id": "com.example.notes",
        "url": "https://play.google.com/store/apps/datasafety?id=com.example.notes&hl=en&gl=US",
        "name": "Example Notes",
        "policy_url": None,
        "sections": {
            "shared": [],
            "collected": [{"category": "Personal info", "data_types": collected}],
        },
        "security": [],
    }


EMAIL = {"name": "Email address", "optional": False, "purposes": ["Account management"]}
LOCATION = {"name": "Precise location", "optional": False, "purposes": ["Advertising or marketing"]}


def test_store_links_are_watched_for_label_changes(monkeypatch, tmp_path):
    labels = iter([_label([EMAIL]), _label([EMAIL]), _label([LOCATION]), {"status": "unavailable"}])
    monkeypatch.setattr(watch, "store_label", lambda url: next(labels))
    monkeypatch.setattr(watch, "analyze", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("not a site")))
    cache = clause.AnalysisCache(tmp_path / "c")
    app = "https://play.google.com/store/apps/details?id=com.example.notes"
    for _ in range(2):  # first sight, then unchanged
        assert watch.watch_sites([app], ["privacy", "terms"], cache=cache) == ([], [])
    (entry,), errors = watch.watch_sites([app], ["privacy", "terms"], cache=cache)
    assert errors == []
    assert entry["doc_type"] == "app_label" and entry["name"] == "Example Notes"
    assert entry["added"] == ["Data collected: Personal info: Precise location (Advertising or marketing)"]
    assert entry["removed"] == ["Data collected: Personal info: Email address (Account management)"]
    assert watch._title(entry) == "Example Notes store label changed: +1 / -1 entries"
    # An unreadable store page is an error and keeps the stored label.
    entries, (error,) = watch.watch_sites([app], ["privacy"], cache=cache)
    assert entries == [] and error["reason"] == "store_unavailable"
    assert cache.get_snapshot(_label([])["url"], "app_label")["lines"][-1].endswith("(Advertising or marketing)")
