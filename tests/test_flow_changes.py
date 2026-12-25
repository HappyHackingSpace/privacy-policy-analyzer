"""Data-practice routes in change tracking: reported only when the text itself changed them."""

import hashlib

from clause import analysis, watch
from clause.cache import AnalysisCache
from clause.htmlreport import render_html

URL = "https://shop.example/privacy"
OLD = "We use your email to send receipts. We share your location with ad partners."
NEW = "We use your email to send receipts. We now share your email with data brokers."


def _flows(*practices, **extra):
    return {"status": "ok", "practices": list(practices), "failed_parts": 0, "cut_parts": 0, "truncated": False, **extra}


def _practice(data, recipients, quote):
    return {"data": data, "purposes": [], "recipients": recipients, "named": [], "quote": quote}


def _track(cache, text, flows, model="m"):
    agg = {"overall_score": 50.0, "grade": "C", "clauses": [], "data_flows": flows}
    digest = hashlib.sha256(text.encode()).hexdigest()
    return analysis._track_changes(cache, URL, "privacy", text, digest, agg, model)


LOCATION_ADS = _practice(["location"], ["advertisers"], "We share your location with ad partners.")
EMAIL_BROKERS = _practice(["contact"], ["data_buyers"], "We now share your email with data brokers.")


def test_a_new_route_from_new_text_and_a_route_whose_text_is_gone_are_reported(tmp_path):
    with AnalysisCache(tmp_path) as cache:
        assert _track(cache, OLD, _flows(LOCATION_ADS)) is None
        changes = _track(cache, NEW, _flows(EMAIL_BROKERS))
    assert changes["flows_added"] == [
        {
            "data": "contact",
            "recipient": "data_buyers",
            "label": "Contact details shared with buyers of the data (sold)",
            "evidence": "We now share your email with data brokers.",
        }
    ]
    assert changes["flows_removed"] == [
        {"data": "location", "recipient": "advertisers", "label": "Location shared with advertisers and ad networks"}
    ]


def test_a_different_reading_of_unchanged_sentences_is_not_a_change(tmp_path):
    reread = _practice(["contact"], ["advertisers"], "We use your email to send receipts.")
    with AnalysisCache(tmp_path) as cache:
        _track(cache, OLD, _flows(LOCATION_ADS))
        # The location sentence is gone, but this run reads the receipts sentence as ad sharing.
        changes = _track(cache, OLD.replace("location", "precise location"), _flows(reread))
    assert changes["flows_added"] == []
    # The old quote no longer appears word for word, so its route is reported as dropped.
    assert [c["data"] for c in changes["flows_removed"]] == ["location"]


def test_a_route_whose_sentence_is_still_there_is_not_removed(tmp_path):
    with AnalysisCache(tmp_path) as cache:
        _track(cache, OLD, _flows(LOCATION_ADS))
        changes = _track(cache, OLD + " Cookies help us.", _flows())
    assert changes["flows_removed"] == []


def test_an_incomplete_extraction_or_another_model_compares_no_routes(tmp_path):
    with AnalysisCache(tmp_path) as cache:
        _track(cache, OLD, _flows(LOCATION_ADS))
        assert "flows_added" not in _track(cache, NEW, _flows(EMAIL_BROKERS, cut_parts=1))
    with AnalysisCache(tmp_path / "b") as cache:
        _track(cache, OLD, _flows(LOCATION_ADS))
        assert "flows_added" not in _track(cache, NEW, _flows(EMAIL_BROKERS), model="other")
    with AnalysisCache(tmp_path / "c") as cache:
        _track(cache, OLD, None)
        assert "flows_added" not in _track(cache, NEW, _flows(EMAIL_BROKERS))


def test_routes_from_a_first_flows_run_on_an_unchanged_document_are_kept(tmp_path):
    with AnalysisCache(tmp_path) as cache:
        _track(cache, OLD, None)
        assert _track(cache, OLD, _flows(LOCATION_ADS))["changed"] is False
        changes = _track(cache, NEW, _flows(EMAIL_BROKERS))
    assert [c["data"] for c in changes["flows_removed"]] == ["location"]


def test_routes_keep_the_data_kept_in_house_out():
    routes = analysis.flow_routes(_flows(_practice(["contact"], [], "We keep it."), LOCATION_ADS, _practice(["bogus"], ["advertisers"], "x")))
    assert routes == {"location>advertisers": ["We share your location with ad partners."]}
    assert analysis.flow_routes(_flows(truncated=True)) is None and analysis.flow_routes({"status": "failed"}) is None


def test_feed_and_report_name_the_route_changes():
    changes = {
        "changed": True,
        "since": "2026-12-01T00:00:00+00:00",
        "added_count": 1,
        "removed_count": 1,
        "previous_grade": "C",
        "flows_added": [{"data": "contact", "recipient": "data_buyers", "label": "Contact details shared with buyers of the data (sold)", "evidence": "We sell it."}],
        "flows_removed": [{"data": "location", "recipient": "advertisers", "label": "Location shared with advertisers and ad networks"}],
    }
    report = {"doc_type": "privacy", "resolved_url": URL, "grade": "D", "changes": changes}
    entry = watch.change_entry("shop.example", report)
    title = watch._title(entry)
    assert "now: Contact details shared with buyers of the data (sold)" in title
    assert "no longer: Location shared with advertisers and ad networks" in title
    feed = watch.render_atom([entry])
    assert 'Now: Contact details shared with buyers of the data (sold): "We sell it."' in feed
    page = render_html("https://shop.example", {"privacy": {"status": "ok", "resolved_url": URL, "changes": changes}})
    assert "No longer: Location shared with advertisers and ad networks" in page
