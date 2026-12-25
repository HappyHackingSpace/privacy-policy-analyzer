"""App store privacy labels, read from trimmed store pages (no network access needed)."""

import json
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from clause import stores
from clause.cli import run as cli
from clause.models import FetchError


def _apple_page(privacy_types):
    data = {"data": [{"shelves": [{"$kind": "Shelf", "items": privacy_types}]}]}
    return f"""<html><head><meta property="og:title" content="Example Notes App - App Store"></head><body>
    <p>The developer's <a href="https://www.apple.com/legal/privacy/">Apple Privacy Policy</a></p>
    <p>See the <a href="https://notes.example/privacy">developer’s privacy policy</a>.</p>
    <script type="application/json" id="serialized-server-data">{json.dumps(data)}</script>
    </body></html>"""


def _cat(title):
    return {
        "$kind": "PrivacyCategory",
        "identifier": title.upper(),
        "title": title,
        "dataTypes": [],
    }


APPLE = _apple_page(
    [
        {
            "$kind": "PrivacyType",
            "identifier": "DATA_USED_TO_TRACK_YOU",
            "style": "productPage",
            "categories": [_cat("Identifiers")],
            "purposes": [],
        },
        {
            "$kind": "PrivacyType",
            "identifier": "DATA_LINKED_TO_YOU",
            "style": "detailPage",
            "categories": [],
            "purposes": [
                {
                    "$kind": "PrivacyPurpose",
                    "title": "Third-Party Advertising",
                    "categories": [_cat("Location")],
                },
                {
                    "$kind": "PrivacyPurpose",
                    "title": "App Functionality",
                    "categories": [_cat("Location"), _cat("Contact Info")],
                },
            ],
        },
        {
            "$kind": "PrivacyType",
            "identifier": "SOMETHING_NEW",
            "style": "productPage",
            "categories": [_cat("Other")],
            "purposes": [],
        },
    ]
)

PLAY = """<html><body>
<h2>Data shared</h2><div>Data that may be shared with other companies or organizations</div>
<h3>Location</h3><div>Approximate location</div>
<div role="region"><div>Data shared and for what purpose</div>
<h4><span>Approximate location</span> · Optional</h4><div>Advertising or marketing, Fraud prevention, security, and compliance</div>
</div>
<h2>Data collected</h2>
<h3>Personal info</h3>
<div role="region"><h4><span>Email address</span></h4><div>App functionality, Account management</div></div>
<h2>Security practices</h2><h3>Data is encrypted in transit</h3>
</body></html>"""

PLAY_NOTHING_SHARED = """<html><body>
<h2>No data shared with third parties</h2><div>Learn more about how developers declare sharing</div>
<h2>No data collected</h2>
</body></html>"""

PLAY_DETAILS = """<html><head><meta property="og:title" content="Example Notes - Apps on Google Play"></head><body>
<a href="https://policies.google.com/privacy"><div>Privacy Policy</div></a>
<a href="https://notes.example/privacy" aria-label="Privacy Policy"><div>Privacy Policy</div></a>
</body></html>"""


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (
            "https://apps.apple.com/us/app/example-notes/id123456",
            ("app_store", "123456"),
        ),
        ("apps.apple.com/gb/app/id42?platform=iphone", ("app_store", "42")),
        (
            "https://play.google.com/store/apps/details?id=com.example.notes&hl=de",
            ("google_play", "com.example.notes"),
        ),
        (
            "https://play.google.com/store/apps/datasafety?id=org.example",
            ("google_play", "org.example"),
        ),
    ],
)
def test_store_links_are_recognized(url, expected):
    assert stores.parse_store_url(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/app/id123",
        "https://play.google.com/store/apps/details?id=../../etc",
        "https://apps.apple.com/us/charts",
        "https://play.google.com.evil.example/store/apps/details?id=com.example",
    ],
)
def test_other_links_are_refused(url):
    with pytest.raises(ValueError):
        stores.parse_store_url(url)


def test_app_store_label_maps_purposes_onto_categories():
    label = stores.parse_app_store(APPLE)
    assert label["name"] == "Example Notes App"
    assert label["policy_url"] == "https://notes.example/privacy"
    assert label["sections"] == {
        "tracking": [{"category": "Identifiers", "purposes": []}],
        "linked": [
            {
                "category": "Location",
                "purposes": ["Third-Party Advertising", "App Functionality"],
            },
            {"category": "Contact Info", "purposes": ["App Functionality"]},
        ],
    }


def test_play_label_keeps_purposes_that_contain_commas():
    label = stores.parse_google_play(PLAY)
    assert label["sections"]["shared"] == [
        {
            "category": "Location",
            "data_types": [
                {
                    "name": "Approximate location",
                    "optional": True,
                    "purposes": [
                        "Advertising or marketing",
                        "Fraud prevention, security, and compliance",
                    ],
                }
            ],
        }
    ]
    assert label["sections"]["collected"][0]["data_types"][0]["name"] == "Email address"
    assert label["security"] == ["Data is encrypted in transit"]


def test_play_label_says_when_nothing_is_shared_or_collected():
    assert stores.parse_google_play(PLAY_NOTHING_SHARED)["sections"] == {
        "shared": [],
        "collected": [],
    }


def _serve(monkeypatch, pages):
    fetched = []

    def fake(url, timeout=5):
        fetched.append(url)
        return next(
            (html for prefix, html in pages.items() if url.startswith(prefix)), None
        )

    monkeypatch.setattr(stores, "_fetch_text", fake)
    return fetched


def test_play_report_takes_name_and_policy_from_the_details_page(monkeypatch):
    _serve(
        monkeypatch,
        {
            "https://play.google.com/store/apps/datasafety": PLAY,
            "https://play.google.com/store/apps/details": PLAY_DETAILS,
        },
    )
    report = stores.store_label(
        "https://play.google.com/store/apps/details?id=com.example.notes"
    )
    assert report["status"] == "ok"
    assert report["name"] == "Example Notes"
    assert report["policy_url"] == "https://notes.example/privacy"
    assert (
        report["url"]
        == "https://play.google.com/store/apps/datasafety?id=com.example.notes&hl=en&gl=US"
    )


def test_unreadable_store_page_is_reported_as_unavailable(monkeypatch):
    _serve(monkeypatch, {})
    report = stores.store_label("https://apps.apple.com/us/app/id123456")
    assert report["status"] == "unavailable"
    out = CliRunner().invoke(cli, ["app", "https://apps.apple.com/us/app/id123456"])
    assert out.exit_code == 1
    assert "could not be read" in out.output


def test_cli_prints_the_label_and_the_policy_link(monkeypatch):
    fetched = _serve(monkeypatch, {"https://apps.apple.com/": APPLE})
    out = CliRunner().invoke(
        cli, ["app", "https://apps.apple.com/de/app/example-notes/id123456"]
    )
    assert out.exit_code == 0, out.output
    assert fetched == ["https://apps.apple.com/us/app/id123456?l=en-US"]
    assert "Data used to track you:\n  Identifiers\n" in out.output
    assert "  Location (Third-Party Advertising, App Functionality)" in out.output
    assert "Privacy policy: https://notes.example/privacy" in out.output
    as_json = json.loads(
        CliRunner()
        .invoke(cli, ["app", "https://apps.apple.com/us/app/id123456", "--json"])
        .output
    )
    assert as_json["sections"]["linked"][1] == {
        "category": "Contact Info",
        "purposes": ["App Functionality"],
    }


def test_cli_refuses_a_link_that_is_not_an_app_page():
    out = CliRunner().invoke(cli, ["app", "https://example.com/"])
    assert out.exit_code == 2
    assert "not an App Store or Google Play app link" in out.output


ADS = {
    "key": "shares_for_targeted_ads",
    "label": "Shares data for targeted ads",
    "evidence": "We share data with ad partners.",
}
SELLS = {
    "key": "sells_personal_data",
    "label": "Sells your personal data",
    "evidence": "We sell personal information.",
}
LOCATION = {
    "key": "collects_precise_location",
    "label": "Collects precise location",
    "evidence": "We collect your GPS location.",
}
AI = {
    "key": "trains_ai_on_user_data",
    "label": "Trains AI on your data",
    "evidence": "We train models on your data.",
}


def _keys(mismatches):
    return [m["key"] for m in mismatches]


def test_app_store_label_that_declares_tracking_and_location_matches_the_policy():
    label = {"store": "app_store", **stores.parse_app_store(APPLE)}
    assert stores.label_mismatches(label, [ADS, SELLS, LOCATION, AI]) == []


def test_app_store_label_without_tracking_or_location_is_flagged():
    label = {
        "store": "app_store",
        "sections": {
            "not_linked": [
                {"category": "Contact Info", "purposes": ["App Functionality"]}
            ]
        },
    }
    mismatches = stores.label_mismatches(label, [ADS, SELLS, LOCATION, AI])
    assert _keys(mismatches) == [
        "shares_for_targeted_ads",
        "sells_personal_data",
        "collects_precise_location",
    ]
    assert mismatches[0] == {
        **ADS,
        "store_label": "no data used to track you or for third-party advertising",
    }


def test_play_label_that_shares_nothing_is_flagged_against_ad_sharing_and_sales():
    label = {"store": "google_play", **stores.parse_google_play(PLAY_NOTHING_SHARED)}
    mismatches = stores.label_mismatches(label, [ADS, SELLS, LOCATION])
    assert _keys(mismatches) == [
        "shares_for_targeted_ads",
        "sells_personal_data",
        "collects_precise_location",
    ]
    assert {m["store_label"] for m in mismatches[:2]} == {
        "no data shared with third parties"
    }


def test_play_label_sharing_for_ads_but_only_approximate_location():
    label = {"store": "google_play", **stores.parse_google_play(PLAY)}
    mismatches = stores.label_mismatches(label, [ADS, SELLS, LOCATION])
    assert mismatches == [{**LOCATION, "store_label": "no precise location collected"}]


def test_a_section_the_page_did_not_show_is_not_read_as_none():
    label = {"store": "google_play", "sections": {"collected": []}}
    assert _keys(stores.label_mismatches(label, [ADS, SELLS, LOCATION])) == [
        "collects_precise_location"
    ]


def _flows(*practices):
    return {"status": "ok", "practices": list(practices)}


def _practice(data, recipients=(), quote="We do this with your data."):
    return {
        "data": list(data),
        "purposes": [],
        "recipients": list(recipients),
        "named": [],
        "quote": quote,
    }


def test_data_shared_with_advertisers_must_be_tracked_or_for_third_party_ads_on_the_app_store():
    label = {"store": "app_store", **stores.parse_app_store(APPLE)}
    flows = _flows(
        _practice(
            ["identifiers"], ["advertisers"], "IDs go to ad networks."
        ),  # tracked: declared
        _practice(
            ["location"], ["advertisers"], "Location goes to ad networks."
        ),  # Third-Party Advertising
        _practice(
            ["contact"], ["advertisers"], "Emails go to ad networks."
        ),  # App Functionality only
        _practice(
            ["health"], ["data_buyers"], "We sell health data."
        ),  # not on the label at all
        _practice(
            ["contacts"], ["service_providers"], "Your contacts go to our host."
        ),  # not sharing
    )
    mismatches = stores.flow_mismatches(label, flows)
    assert [(m["key"], m["evidence"]) for m in mismatches] == [
        ("shared:contact", "Emails go to ad networks."),
        ("shared:health", "We sell health data."),
        ("collected:health", "We sell health data."),
        ("collected:contacts", "Your contacts go to our host."),
    ]
    assert mismatches[0]["label"] == "Contact details go to advertisers"
    assert (
        mismatches[0]["store_label"]
        == "Contact Info not used to track you or for third-party advertising"
    )
    assert mismatches[1]["label"] == "Health data go to buyers of the data"
    assert mismatches[2]["store_label"] == "no Health & Fitness collected"


def test_play_compares_shared_and_sensitive_collected_data():
    label = {"store": "google_play", **stores.parse_google_play(PLAY)}
    flows = _flows(
        _practice(
            ["location"], ["advertisers"], "Location goes to ad networks."
        ),  # shared: declared
        _practice(
            ["contact"], ["advertisers"], "Emails go to ad networks."
        ),  # collected only
        _practice(
            ["device"], [], "We read your device ID."
        ),  # not sensitive: not checked
        _practice(["financial"], [], "We keep your card number."),
    )
    mismatches = stores.flow_mismatches(label, flows)
    assert [(m["key"], m["store_label"]) for m in mismatches] == [
        ("shared:contact", "no Personal info shared"),
        ("collected:financial", "no Financial info collected"),
    ]


def test_flow_checks_skip_unshown_sections_repeats_and_kinds_without_a_category():
    unshown = {"store": "google_play", "sections": {}}
    assert (
        stores.flow_mismatches(unshown, _flows(_practice(["health"], ["advertisers"])))
        == []
    )
    nothing = {"store": "google_play", **stores.parse_google_play(PLAY_NOTHING_SHARED)}
    twice = _flows(
        _practice(["location"], ["advertisers"], "A."),
        _practice(["location"], ["advertisers"], "B."),
    )
    assert [m["evidence"] for m in stores.flow_mismatches(nothing, twice)] == [
        "A.",
        "A.",
    ]
    assert (
        stores.flow_mismatches(
            nothing, _flows(_practice(["inferences", "demographic"], ["advertisers"]))
        )
        == []
    )
    # A quote a named-clause mismatch already shows gets no sharing entry; collection is still checked.
    assert [m["key"] for m in stores.flow_mismatches(nothing, twice, {"A.", "B."})] == ["collected:location"]
    assert stores.flow_mismatches(nothing, None) == []


def _fake_analyze(monkeypatch, clauses, error=None):
    calls = []

    def fake(url, **kwargs):
        calls.append((url, kwargs))
        if error:
            raise error
        flows = _flows(
            _practice(["contact"], ["advertisers"], ADS["evidence"]),
            _practice(["health"], ["advertisers"], "Health data go to ad partners."),
        )
        return SimpleNamespace(
            resolved_url=url, aggregate={"grade": "D", "clauses": clauses, "data_flows": flows}
        )

    monkeypatch.setattr(stores, "analyze", fake)
    return calls


def test_check_analyzes_the_linked_policy_as_is(monkeypatch):
    calls = _fake_analyze(monkeypatch, [ADS])
    label = {
        "store": "google_play",
        "policy_url": "https://notes.example/privacy",
        **stores.parse_google_play(PLAY_NOTHING_SHARED),
    }
    report = stores.check_policy(label, model="m")
    assert calls[0][0] == "https://notes.example/privacy"
    assert calls[0][1]["discover"] is False and calls[0][1]["doc_type"] == "privacy"
    assert report["policy"]["grade"] == "D"
    assert calls[0][1]["flows"] is True
    # The contact practice repeats the ad-sharing clause's quote, so only the health one is added.
    assert _keys(report["mismatches"]) == ["shares_for_targeted_ads", "shared:health", "collected:health"]


def test_check_without_a_policy_link_or_with_a_failed_fetch(monkeypatch):
    _fake_analyze(monkeypatch, [], error=FetchError("fetch_failed", "no text"))
    assert stores.check_policy(
        {"store": "app_store", "sections": {}, "policy_url": None}, model="m"
    )["policy"] == {
        "status": "error",
        "reason": "no_policy_link",
    }
    report = stores.check_policy(
        {"store": "app_store", "sections": {}, "policy_url": "https://x.example/p"},
        model="m",
    )
    assert report["policy"] == {
        "url": "https://x.example/p",
        "status": "error",
        "reason": "fetch_failed",
    }
    assert report["mismatches"] == []


def test_cli_check_prints_the_quote_and_what_the_label_says(monkeypatch, tmp_path):
    _serve(
        monkeypatch,
        {
            "https://play.google.com/store/apps/datasafety": PLAY_NOTHING_SHARED,
            "https://play.google.com/store/apps/details": PLAY_DETAILS,
        },
    )
    _fake_analyze(monkeypatch, [SELLS])
    url = "https://play.google.com/store/apps/details?id=com.example.notes"
    out = CliRunner().invoke(
        cli, ["app", url, "--check", "--model", "m", "--cache-dir", str(tmp_path)]
    )
    assert out.exit_code == 0, out.output
    assert (
        'Policy: Sells your personal data: "We sell personal information."'
        in out.output
    )
    assert "Label: no data shared with third parties" in out.output


def test_label_lines_name_each_declared_item_with_its_section():
    apple = {"store": "app_store", **stores.parse_app_store(APPLE)}
    assert stores.label_lines(apple) == [
        "Data used to track you: Identifiers",
        "Data linked to you: Location (Third-Party Advertising, App Functionality)",
        "Data linked to you: Contact Info (App Functionality)",
    ]
    play = {"store": "google_play", **stores.parse_google_play(PLAY_NOTHING_SHARED)}
    assert stores.label_lines(play) == ["Data shared with third parties: none", "Data collected: none"]


def _app(app_id, store="app_store", **sections):
    return {"status": "ok", "store": store, "app_id": app_id, "name": app_id.title(), "url": f"https://x/{app_id}", "sections": sections}


def _cats(*names):
    return [{"category": n, "purposes": []} for n in names]


def test_compare_labels_keeps_the_strongest_section_per_category():
    out = stores.compare_labels(
        [
            _app("a", tracking=_cats("Identifiers"), linked=_cats("Identifiers", "Location")),
            _app("b", not_linked=_cats("Location", "Diagnostics")),
            {"status": "unavailable", "store": "app_store", "app_id": "c", "url": "https://x/c"},
        ]
    )
    assert out["store"] == "app_store"
    assert [a["status"] for a in out["apps"]] == ["ok", "ok", "unavailable"]
    assert out["rows"] == [
        {"category": "Identifiers", "found": {"a": "tracking", "b": None}},
        {"category": "Location", "found": {"a": "linked", "b": "not_linked"}},
        {"category": "Diagnostics", "found": {"a": None, "b": "not_linked"}},
    ]


def test_compare_labels_on_play_and_refuses_mixed_stores():
    play = stores.compare_labels(
        [
            _app("p", "google_play", shared=[{"category": "Location", "data_types": []}], collected=[{"category": "Location", "data_types": []}]),
            _app("q", "google_play", shared=[], collected=[{"category": "Location", "data_types": []}]),
        ]
    )
    assert play["rows"] == [{"category": "Location", "found": {"p": "shared", "q": "collected"}}]
    with pytest.raises(ValueError, match="one store"):
        stores.compare_labels([_app("a"), _app("p", "google_play")])


def test_cli_lines_up_several_apps(monkeypatch):
    labels = {
        "https://apps.apple.com/us/app/id1": _app("1", tracking=_cats("Identifiers")),
        "https://apps.apple.com/us/app/id2": _app("2", linked=_cats("Contact Info")),
    }
    monkeypatch.setattr(stores, "store_label", lambda url: labels[url])
    out = CliRunner().invoke(cli, ["app", *labels])
    assert out.exit_code == 0, out.output
    lines = out.output.splitlines()
    assert lines[0].split() == ["Category", "1", "2"]
    assert lines[1].split() == ["Identifiers", "tracks", "you", "-"]
    assert lines[2].split() == ["Contact", "Info", "-", "linked"]
    assert CliRunner().invoke(cli, ["app", *labels, "--check"]).exit_code == 2
    assert CliRunner().invoke(cli, ["app", *labels, "https://example.com/"]).exit_code == 2


def test_two_links_to_one_app_show_its_label_once(monkeypatch):
    fetched = _serve(monkeypatch, {"https://apps.apple.com/": APPLE})
    out = CliRunner().invoke(
        cli, ["app", "https://apps.apple.com/us/app/example-notes/id123456", "https://apps.apple.com/app/id123456", "--json"]
    )
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["app_id"] == "123456"
    assert len(fetched) == 1


def test_a_page_that_does_not_parse_is_unavailable_not_a_crash(monkeypatch):
    broken = APPLE.replace('"title": "Location"', '"name": "Location"')
    _serve(monkeypatch, {"https://apps.apple.com/us/app/id1?": broken, "https://apps.apple.com/us/app/id2?": APPLE})
    assert stores.store_label("https://apps.apple.com/us/app/id1")["status"] == "unavailable"
    out = CliRunner().invoke(cli, ["app", "https://apps.apple.com/us/app/id1", "https://apps.apple.com/us/app/id2"])
    assert out.exit_code == 0, out.output
    assert "Not read: https://apps.apple.com/us/app/id1?l=en-US" in out.output


def test_app_page_escapes_store_text_and_shows_mismatches():
    report = {
        "status": "ok",
        "store": "google_play",
        "app_id": "com.example.notes",
        "url": "https://play.google.com/store/apps/datasafety?id=com.example.notes",
        "name": "<script>alert(1)</script>",
        "policy_url": "javascript:alert(1)",
        **stores.parse_google_play(PLAY_NOTHING_SHARED),
        "policy": {"url": "https://notes.example/privacy", "status": "ok", "grade": "D", "clauses": []},
        "mismatches": [{**SELLS, "store_label": "no data shared with third parties"}],
    }
    page = stores.render_app_html(report)
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "javascript:" not in page
    assert "Sells your personal data" in page and "Label: no data shared with third parties" in page
    assert "None declared." in page
    assert "language model" in page  # the model note appears only when the policy was analyzed
    assert '<svg class="flow"' not in page  # no practices, no diagram
    report["policy"]["data_flows"] = _flows(_practice(["location"], ["advertisers"], "We share location with ads."))
    with_flows = stores.render_app_html(report)
    assert "What the policy says it does with your data" in with_flows and '<svg class="flow"' in with_flows
    del report["policy"], report["mismatches"]
    assert "language model" not in stores.render_app_html(report)


def test_cli_writes_the_comparison_page(monkeypatch, tmp_path):
    labels = {
        "https://apps.apple.com/us/app/id1": _app("1", tracking=_cats("Identifiers")),
        "https://apps.apple.com/us/app/id2": {"status": "unavailable", "store": "app_store", "app_id": "2", "url": "https://x/2"},
    }
    monkeypatch.setattr(stores, "store_label", lambda url: labels[url])
    page = tmp_path / "apps.html"
    out = CliRunner().invoke(cli, ["app", *labels, "--html", str(page)])
    assert out.exit_code == 0, out.output
    html = page.read_text()
    assert "App Store privacy labels compared" in html and "tracks you" in html
    assert "Not read:" in html


def test_play_content_declared_as_a_data_type_under_app_activity_counts():
    label = {
        "store": "google_play",
        "sections": {
            "collected": [
                {"category": "App activity", "data_types": [{"name": "Other user-generated content", "optional": False, "purposes": []}]}
            ],
            "shared": [],
        },
    }
    flows = _flows(_practice(["content"], (), "We store the notes you create."))
    assert stores.flow_mismatches(label, flows) == []


def test_a_quote_a_clause_already_shows_is_still_checked_for_collection():
    label = {"store": "app_store", "sections": {"linked": [], "tracking": []}}
    quote = "We share your precise location with advertisers."
    flows = _flows(_practice(["location"], ["advertisers"], quote))
    keys = [m["key"] for m in stores.flow_mismatches(label, flows, {quote})]
    assert keys == ["collected:location"]


@pytest.mark.parametrize(
    "flows, expected",
    [
        (None, None),
        ({"status": "ok", "failed_parts": 0, "truncated": False}, None),
        ({"status": "failed", "failed_parts": 1}, "could not be read, so kinds of data were not compared"),
        ({"status": "ok", "failed_parts": 1}, "may be incomplete"),
        ({"status": "ok", "failed_parts": 0, "cut_parts": 1}, "may be incomplete"),
        ({"status": "ok", "failed_parts": 0, "truncated": True}, "may be incomplete"),
    ],
)
def test_an_incomplete_flow_comparison_is_disclosed(flows, expected):
    note = stores.flows_note({"status": "ok", "data_flows": flows})
    assert (note is None) if expected is None else (expected in note)
