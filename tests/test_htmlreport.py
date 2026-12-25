"""Self-contained HTML report."""

import re
from pathlib import Path

from click.testing import CliRunner

from clause import AnalysisResult, FetchError
from clause.cli import main
from clause.htmlreport import quote_link, render_html

HOSTILE = '<script>alert(1)</script>"'


def _report(**over):
    doc = {
        "status": "ok",
        "resolved_url": "https://example.com/privacy",
        "model": "m",
        "overall_score": 61.2,
        "confidence": 1.0,
        "top_strengths": [],
        "top_risks": [],
        "grade": "C",
        "category_scores": {
            "retention_and_deletion": {"score": 3, "rationale": HOSTILE, "evidence": ["We keep data - forever, & ever"]},
            "cross_border_transfers": {"score": None, "rationale": "not addressed", "evidence": []},
        },
        "clauses": [
            {"key": "sells_personal_data", "label": "Sells your personal data", "polarity": "blocker", "evidence": HOSTILE, "law": HOSTILE},
            {"key": "trains_ai_on_user_data", "label": "Trains AI on your data", "polarity": "bad", "evidence": "We train.", "law": None},
        ],
        "red_flags": [HOSTILE],
        "disclosures": {"dpo_contact": {"status": "not_found"}, "recipients": {"status": "found"}},
        "disclosure_coverage": 0.5,
        "ccpa_disclosures": {"ccpa_right_to_opt_out": {"status": "not_found"}},
        "ccpa_disclosure_coverage": 0.0,
        "evidence_check": {"verified": 3, "rejected": 1},
    }
    return {**doc, **over}


def test_page_escapes_everything_and_loads_nothing_external():
    page = render_html("https://example.com", {"privacy": _report(resolved_url="javascript:alert(1)")})
    assert "<script" not in page
    assert "href=\"javascript" not in page
    # The only URLs in attributes are the document's own (none here: it is not http).
    assert not re.search(r'(?:src|href)="(?!https?://example\.com)', page)
    assert "Content-Security-Policy" in page
    assert "Sells your personal data" in page and "Not seen: dpo contact." in page
    assert "0% of CCPA privacy notice items found. Not seen: right to opt out." in page


def test_clause_law_is_shown_escaped_and_only_when_known():
    page = render_html("https://example.com", {"privacy": _report()})
    assert page.count('class="muted law"') == 1
    assert '<div class="muted law">&lt;script&gt;alert(1)&lt;/script&gt;&quot;</div>' in page


def test_quotes_link_to_their_passage():
    page = render_html("https://example.com", {"privacy": _report()})
    assert 'href="https://example.com/privacy#:~:text=We%20keep%20data%20%2D%20forever%2C%20%26%20ever"' in page
    long = "one two three four five six seven eight nine ten eleven"
    assert quote_link("https://e.com/p#old", long) == "https://e.com/p#:~:text=one%20two%20three%20four%20five,seven%20eight%20nine%20ten%20eleven"
    assert quote_link("file:///etc/passwd", "x") is None


def test_weakest_category_comes_first_and_unaddressed_last():
    page = render_html("https://example.com", {"privacy": _report()})
    assert page.index("Retention and deletion") < page.index("Cross border transfers")
    assert "not addressed" in page


def test_cli_writes_html_for_both_documents_including_errors(monkeypatch, tmp_path: Path):
    import clause.cli as cli_mod

    def fake(url, doc_type, **kw):
        if doc_type == "terms":
            raise FetchError("fetch_failed", url)
        return AnalysisResult(url, "https://example.com/privacy", "m", 1, 1, _report())

    monkeypatch.setattr(cli_mod, "analyze", fake)
    out = tmp_path / "r.html"
    result = CliRunner().invoke(main, ["https://example.com", "--doc-type", "both", "--json", "--html", str(out)])
    assert result.exit_code == 0, result.output
    page = out.read_text(encoding="utf-8")
    assert "Privacy policy: 61/100" in page
    assert "Not analyzed: fetch_failed" in page


def test_changed_report_lists_clauses_that_appeared_or_went_away():
    changes = {
        "changed": True,
        "since": "2026-12-01T00:00:00+00:00",
        "added_count": 1,
        "removed_count": 0,
        "previous_grade": "B",
        "clauses_added": [{"key": "sells_personal_data", "label": HOSTILE, "polarity": "blocker", "evidence": "x"}],
        "clauses_removed": [{"key": "breach_notification", "label": "Tells you about breaches", "polarity": "good"}],
    }
    page = render_html("https://example.com", {"privacy": _report(changes=changes)})
    assert "<li>Now: &lt;script&gt;alert(1)&lt;/script&gt;&quot;</li>" in page
    assert "<li>No longer found: Tells you about breaches</li>" in page


def test_translated_findings_are_marked_with_their_language():
    translated = _report(
        category_scores={"retention_and_deletion": {"score": 3, "rationale": "Saklama süresi belirsiz.", "evidence": []}},
        red_flags=["Süresiz saklama."],
        translation={"language": "pt-BR", "status": "translated"},
    )
    page = render_html("https://example.com", {"privacy": translated})
    assert '<div class="muted" lang="pt-BR">Saklama süresi belirsiz.</div>' in page
    assert '<li lang="pt-BR">Süresiz saklama.</li>' in page
    # The labels around them stay English, and a failed translation is English throughout.
    assert '<html lang="en">' in page
    failed = _report(translation={"language": "tr", "status": "failed"})
    assert 'lang="tr"' not in render_html("https://example.com", {"privacy": failed})


def test_a_language_code_cannot_break_out_of_its_attribute():
    hostile = _report(translation={"language": '"><script>x</script>', "status": "translated"})
    page = render_html("https://example.com", {"privacy": hostile})
    assert "<script>x" not in page


def test_data_practices_are_one_row_per_kind_of_data():
    flows = {
        "status": "ok",
        "practices": [
            {"data": ["location"], "purposes": ["advertising"], "recipients": ["advertisers"], "named": [HOSTILE], "quote": "We share location."},
            {"data": ["contact", "location"], "purposes": ["service"], "recipients": [], "named": [], "quote": "We use your email."},
        ],
        "verified": 2,
        "rejected": 1,
        "truncated": False,
    }
    page = render_html("https://example.com", {"privacy": _report(data_flows=flows)})
    assert "What it collects, why, and who gets it" in page
    contact, location = page.index("<strong>Contact details"), page.index("<strong>Location")
    assert contact < location  # the fixed category order, not the order of the reply
    row = page[location : page.index("</tr>", location)]
    assert "Advertising, Providing the service" in row
    assert "Advertisers and ad networks" in row and "&lt;script&gt;" in row and "<script>" not in row
    contact_row = page[contact : page.index("</tr>", contact)]
    assert "kept by the service" in contact_row
    assert "1 practice(s) left out" in page
    # Both practices behind the location row keep their quote.
    assert "We share location." in row and "We use your email." in row


def test_no_practices_means_no_table():
    empty = {"status": "ok", "practices": [], "verified": 0, "rejected": 0, "truncated": False}
    assert "What it collects" not in render_html("https://example.com", {"privacy": _report(data_flows=empty)})


def test_extraction_notices_show_without_a_table():
    rejected = {"status": "ok", "practices": [], "verified": 0, "rejected": 2, "failed_parts": 0, "truncated": True}
    page = render_html("https://example.com", {"privacy": _report(data_flows=rejected)})
    assert "2 practice(s) left out" in page and "longer than the part read" in page and "<th>Used for" not in page
    failed = {"status": "failed", "practices": [], "verified": 0, "rejected": 0, "failed_parts": 1, "truncated": False}
    assert "no usable list" in render_html("https://example.com", {"privacy": _report(data_flows=failed)})


def test_every_quote_in_a_row_shows_the_claims_it_backs():
    practices = [
        {"data": ["contact"], "purposes": ["service"], "recipients": [], "named": [], "quote": "One."},
        {"data": ["contact"], "purposes": ["marketing"], "recipients": [], "named": [], "quote": "Two."},
        {"data": ["contact"], "purposes": [], "recipients": ["advertisers"], "named": ["Acme Ads"], "quote": "Three."},
        {"data": ["contact"], "purposes": ["legal"], "recipients": ["authorities"], "named": [], "quote": "Four."},
    ]
    flows = {"status": "ok", "practices": practices, "verified": 4, "rejected": 0, "unclear": 1, "failed_parts": 0, "truncated": False}
    page = render_html("https://example.com", {"privacy": _report(data_flows=flows)})
    row = page[page.index("<strong>Contact details") : page.index("</tr>", page.index("<strong>Contact details"))]
    assert "Advertisers and ad networks, Acme Ads" in row
    # The fourth quote is still in the row, with the claims it backs, behind a details toggle.
    assert "<details>" in row and row.index("<details>") < row.index("Four.")
    assert "Legal obligations, Law enforcement and authorities" in row[row.index("Four.") :]
    assert "1 practice(s) left out: the model listed nearly every category" in page


def test_a_cut_off_extraction_is_noted():
    cut = {"status": "ok", "practices": [], "verified": 0, "rejected": 0, "failed_parts": 0, "cut_parts": 1, "truncated": False}
    assert "output limit, so this list may be incomplete" in render_html("https://example.com", {"privacy": _report(data_flows=cut)})


def _practice(data, purposes, recipients):
    return {"data": data, "purposes": purposes, "recipients": recipients, "named": [], "quote": "q"}


def test_the_flow_diagram_draws_data_to_purposes_to_recipients():
    from clause.htmlreport import _flows_diagram

    svg = _flows_diagram(
        [
            _practice(["location"], ["advertising"], ["advertisers"]),
            _practice(["contact"], [], []),
            _practice(["bogus"], ["bogus"], ["bogus"]),
        ]
    )
    assert svg.startswith('<svg class="flow"') and 'role="img"' in svg
    for label in ("Location", "Contact details", "Advertising", "Purpose not stated", "Advertisers and ad", "Kept by the service"):
        assert label in svg
    assert "bogus" not in svg
    # data -> Advertising and Advertising -> advertisers are the alert bands; contact's two are not.
    assert svg.count('class="band alert"') == 2 and svg.count('class="band"') == 2
    assert "2 kind(s) of data flowing to 2 purpose(s) and 2 kind(s) of recipient" in svg


def test_no_diagram_without_practices_and_long_labels_wrap():
    from clause.htmlreport import _flows_diagram, _wrap

    assert _flows_diagram([]) == "" and _flows_diagram([_practice(["bogus"], [], [])]) == ""
    assert _wrap("Messages, files and other content you create") == ["Messages, files and other", "content you create"]
    assert _wrap("a " * 40)[1].endswith("\u2026") and len(_wrap("a " * 40)) == 2


def test_the_report_puts_the_diagram_above_the_table():
    flows = {"status": "ok", "practices": [_practice(["location"], ["advertising"], ["advertisers"])], "verified": 1, "rejected": 0, "failed_parts": 0, "truncated": False}
    page = render_html("https://example.com", {"privacy": _report(data_flows=flows)})
    assert page.index('<svg class="flow"') < page.index("<th>Used for</th>")


def test_a_practice_with_no_known_kind_of_data_changes_nothing():
    from clause.htmlreport import _flows_diagram

    contact = _practice(["contact"], [], [])
    assert _flows_diagram([contact, _practice(["bogus"], [], [])]) == _flows_diagram([contact])


def test_the_diagram_draws_no_route_that_no_practice_states():
    from clause.htmlreport import _flows_diagram

    # Location stays with the service; contact details go to advertisers. One shared
    # "Providing the service" box would draw Location -> advertisers.
    svg = _flows_diagram(
        [_practice(["location"], ["service"], []), _practice(["contact"], ["service"], ["advertisers"])]
    )
    assert svg.count(">Providing the service<") == 2
    assert svg.count('class="band"') + svg.count('class="band alert"') == 4
    # Practices with the same purpose and recipients still share one box.
    shared = _flows_diagram(
        [_practice(["location"], ["service"], ["advertisers"]), _practice(["contact"], ["service"], ["advertisers"])]
    )
    assert shared.count(">Providing the service<") == 1
