"""`clause find` (discovery stubbed)."""

import json

from click.testing import CliRunner

from clause import find
from clause.cli import run as cli


def _resolve(found):
    def resolve(url, doc_type="privacy"):
        hit = found.get((url, doc_type))
        return (hit, url) if hit else (url, None)

    return resolve


def test_statuses_tell_found_given_and_missing_apart(monkeypatch):
    monkeypatch.setattr(
        find,
        "resolve_document_url",
        _resolve({("https://e.com", "privacy"): "https://e.com/privacy"}),
    )
    report = find.find_documents("https://e.com")
    assert report["documents"] == {
        "privacy": {"status": "found", "url": "https://e.com/privacy"},
        "terms": {"status": "not_found", "url": None},
    }
    # A URL that already is the policy is reported as given, not as missing.
    given = find.find_documents("https://e.com/privacy-policy", ("privacy",))
    assert given["documents"]["privacy"] == {
        "status": "given",
        "url": "https://e.com/privacy-policy",
    }


def test_cli_adds_https_dedupes_and_prints_json(monkeypatch):
    calls = []

    def resolve(url, doc_type="privacy"):
        calls.append((url, doc_type))
        return (f"{url}/{doc_type}", url)

    monkeypatch.setattr(find, "resolve_document_url", resolve)
    out = CliRunner().invoke(
        cli, ["find", "e.com", "https://e.com", "--type", "terms", "--json"]
    )
    assert out.exit_code == 0, out.output
    assert json.loads(out.output) == {
        "site": "https://e.com",
        "documents": {"terms": {"status": "found", "url": "https://e.com/terms"}},
    }
    assert calls == [("https://e.com", "terms")]


def test_cli_text_marks_missing_documents(monkeypatch):
    monkeypatch.setattr(find, "resolve_document_url", _resolve({}))
    out = CliRunner().invoke(cli, ["find", "e.com", "f.com"])
    assert out.exit_code == 0, out.output
    lines = out.output.splitlines()
    assert out.output.count("not found") == 4
    assert [lines[0], lines[3]] == ["https://e.com", "https://f.com"]


def test_both_documents_are_looked_up_at_once(monkeypatch):
    import time

    def resolve(url, doc_type="privacy"):
        time.sleep(0.3)
        return (f"{url}/{doc_type}", url)

    monkeypatch.setattr(find, "resolve_document_url", resolve)
    start = time.monotonic()
    report = find.find_documents("https://e.com")
    assert list(report["documents"]) == ["privacy", "terms"]
    assert time.monotonic() - start < 0.55  # one after the other takes 0.6 s
