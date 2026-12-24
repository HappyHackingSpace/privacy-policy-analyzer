"""App store privacy labels, read from trimmed store pages (no network access needed)."""

import json

import pytest
from click.testing import CliRunner

from clause import stores
from clause.cli import run as cli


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
