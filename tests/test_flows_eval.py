"""Scoring --flows on OPP-115 (corpus and model stubbed)."""

import io
import json
import zipfile

from click.testing import CliRunner

from clause import flows_eval
from clause.cache import AnalysisCache


def _row(annotator, category, **attributes):
    values = {k.replace("_", " "): {"value": v} for k, v in attributes.items()}
    return [
        "id",
        "batch",
        annotator,
        "1",
        "0",
        category,
        json.dumps(values),
        "date",
        "url",
    ]


COLLECT, SHARE = "First Party Collection/Use", "Third Party Sharing/Collection"


def test_gold_needs_two_annotators_and_ignores_denials_and_unmapped_values():
    rows = [
        _row("a", COLLECT, Personal_Information_Type="Contact", Purpose="Marketing"),
        _row(
            "b",
            COLLECT,
            Personal_Information_Type="Contact",
            Purpose="Basic service/feature",
        ),
        _row("a", COLLECT, Personal_Information_Type="Location"),
        _row(
            "a",
            SHARE,
            Personal_Information_Type="IP address and device IDs",
            Purpose="Advertising",
        ),
        _row(
            "c",
            SHARE,
            Personal_Information_Type="Cookies and tracking elements",
            Purpose="advertising",
        ),
        _row(
            "b",
            SHARE,
            Personal_Information_Type="Health",
            **{"Does/Does Not": "Does Not"},
        ),
        _row(
            "c",
            SHARE,
            Personal_Information_Type="Health",
            **{"Does/Does Not": "Does Not"},
        ),
        _row("a", COLLECT, Personal_Information_Type="Generic personal information"),
        _row("b", COLLECT, Personal_Information_Type="Generic personal information"),
        _row("a", "Data Retention", Personal_Information_Type="Contact"),
    ]
    assert flows_eval.gold_labels(rows) == {
        # Location has one annotator; both device types count for "device", from two annotators,
        # and shared data counts as collected.
        "collected": {"contact", "device"},
        "shared": {"device"},
        "purposes": {"advertising"},
    }


def test_policy_text_turns_segments_and_breaks_into_lines():
    raw = "Privacy Policy <br> <br> We use &amp; share <b>data</b>. <br>|||Cookies   help."
    assert (
        flows_eval.policy_text(raw)
        == "Privacy Policy\n\nWe use & share data .\n\nCookies help."
    )


def _practice(data, purposes, recipients, quote):
    return {
        "data": data,
        "purposes": purposes,
        "recipients": recipients,
        "named": [],
        "quote": quote,
    }


def test_predictions_split_collected_from_shared():
    flows = {
        "practices": [
            _practice(["contact", "inferences"], ["marketing"], [], "a"),
            _practice(["device"], ["advertising", "development"], ["advertisers"], "b"),
        ]
    }
    assert flows_eval.predicted_labels(flows) == {
        "collected": {"contact", "device"},
        "shared": {"device"},
        "purposes": {"marketing", "advertising"},
    }


POLICY_TEXT = "We collect your email address to send receipts. We share your IP address with ad networks."
POLICIES = [
    {
        "policy": "1_a.example",
        "text": POLICY_TEXT,
        "gold": {
            "collected": ["contact", "device"],
            "shared": ["device"],
            "purposes": ["service"],
        },
    },
    {
        "policy": "2_b.example",
        "text": "Nothing here.",
        "gold": {"collected": ["location"], "shared": [], "purposes": []},
    },
]


def test_evaluate_scores_each_task_and_counts_failures(tmp_path):
    calls = []

    def complete(system, user, model):
        calls.append(user)
        if "Nothing here." in user:
            return None
        return {
            "practices": [
                {
                    "data": ["contact"],
                    "purposes": ["service"],
                    "recipients": [],
                    "named": [],
                    "quote": "We collect your email address to send receipts.",
                },
                {
                    "data": ["device"],
                    "purposes": ["advertising"],
                    "recipients": ["advertisers"],
                    "named": [],
                    "quote": "We share your IP address with ad networks.",
                },
                {
                    "data": ["health"],
                    "purposes": [],
                    "recipients": [],
                    "named": [],
                    "quote": "Invented sentence.",
                },
            ]
        }

    with AnalysisCache(tmp_path) as cache:
        report = flows_eval.evaluate(POLICIES, "m", cache=cache, complete=complete)
        again = flows_eval.evaluate(POLICIES, "m", cache=cache, complete=complete)
    assert report["collected"]["per_label"]["contact"] == {
        "precision": 1.0,
        "recall": 1.0,
        "f1": 1.0,
        "support": 1,
    }
    assert (
        report["collected"]["per_label"]["location"]["support"] == 1
    )  # missed: the failed policy predicts nothing
    assert report["shared"]["micro_f1"] == 1.0
    assert report["purposes"]["per_label"]["advertising"]["precision"] == 0.0
    assert (
        report["failed_policies"] == 1
        and report["verified_practices"] == 2
        and report["rejected_practices"] == 1
    )
    assert "OPP-115" in report["attribution"]
    # The first policy's reply came from the cache the second time; the failed one was asked again.
    assert len(calls) == 3 and again["collected"] == report["collected"]


def _archive():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "OPP-115/sanitized_policies/1_a.example.html", "Hello <br>|||World"
        )
        archive.writestr("OPP-115/sanitized_policies/2_unlabelled.html", "No labels")
        rows = [
            _row("a", COLLECT, Personal_Information_Type="Contact"),
            _row("b", COLLECT, Personal_Information_Type="Contact"),
        ]
        out = io.StringIO()
        import csv

        csv.writer(out).writerows(rows)
        archive.writestr(f"{flows_eval._CONSOLIDATED}1_a.example.csv", out.getvalue())
    return buffer.getvalue()


class _Response:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


def test_corpus_is_read_once_and_cached_compactly(tmp_path):
    gets = []

    def get(url, timeout):
        gets.append(url)
        return _Response(_archive())

    first = flows_eval.load_corpus(cache_dir=tmp_path, get=get)
    second = flows_eval.load_corpus(cache_dir=tmp_path, get=get)
    assert (
        first
        == second
        == [
            {
                "policy": "1_a.example",
                "text": "Hello\n\nWorld",
                "gold": {"collected": ["contact"], "shared": [], "purposes": []},
            }
        ]
    )
    assert gets == [flows_eval.CORPUS_URL]


def test_cli_prints_the_three_tasks(monkeypatch, tmp_path):
    monkeypatch.setattr(flows_eval, "load_corpus", lambda cache_dir: POLICIES)
    monkeypatch.setattr(flows_eval, "_complete", lambda *a: None)
    out = CliRunner().invoke(
        flows_eval.main, ["--limit", "1", "--model", "m", "--cache-dir", str(tmp_path)]
    )
    assert out.exit_code == 0, out.output
    for title in (
        "Kinds of data collected",
        "Kinds of data shared with third parties",
        "Purposes",
        "1 policies (m)",
        "OPP-115",
    ):
        assert title in out.output


def test_a_damaged_corpus_cache_is_rebuilt_and_partial_reads_are_counted(tmp_path):
    (tmp_path / "opp115.json").write_text('[{"policy": "1_a.ex')
    corpus = flows_eval.load_corpus(
        cache_dir=tmp_path, get=lambda url, timeout: _Response(_archive())
    )
    assert [p["policy"] for p in corpus] == ["1_a.example"] and not (
        tmp_path / "opp115.json.part"
    ).exists()
    long_policy = {
        **POLICIES[0],
        "text": "We collect your email address to send receipts. " * 1000
        + "Last words.",
    }

    def complete(system, user, model):
        return {
            "practices": [
                {
                    "data": ["contact"],
                    "purposes": [],
                    "recipients": [],
                    "named": [],
                    "quote": "We collect your email address to send receipts.",
                }
            ]
        }

    report = flows_eval.evaluate([long_policy], "m", complete=complete)
    assert report["incomplete_policies"] == 0  # every part read
    # The 49,000-character policy takes more than one part; only the last one fails.
    report = flows_eval.evaluate(
        [long_policy],
        "m",
        complete=lambda *a: None if "Last words." in a[1] else complete(*a),
    )
    assert report["incomplete_policies"] == 1 and report["failed_policies"] == 0
