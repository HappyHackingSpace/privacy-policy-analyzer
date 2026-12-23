import io
import json
import tarfile

import pytest
import requests

import privacy_policy_analyzer as ppa
from privacy_policy_analyzer import analysis, ota
from privacy_policy_analyzer.models import FetchError

DECLARATIONS = {
    "GitHub": {
        "terms": {
            "Privacy Policy": {
                "fetch": "https://docs.github.com/privacy",
                "select": "main",
            }
        }
    },
    "Example Mail": {
        "terms": {
            "Terms of Service": [
                {"fetch": "https://mail.example.com/tos", "select": "main"}
            ]
        }
    },
    "Example": {
        "terms": {
            "Terms of Service": {"combine": [{"fetch": "https://example.com/terms"}]}
        }
    },
    "Shop": {"terms": {"Privacy Policy": {"fetch": "https://shop.co.uk/privacy"}}},
    # OTA's service ID is the file name; the display name can differ.
    "Societe Generale": {
        "name": "Société Générale",
        "terms": {"Privacy Policy": {"fetch": "https://particuliers.sg.fr/privacy"}},
    },
    "Pages": {
        "terms": {"Privacy Policy": {"fetch": "https://someone.github.io/privacy"}}
    },
}
VERSION_MD = (
    "[Privacy Statement](#privacy)\n-----------------\n\n## Data we **share**\n\n"
    "We share data with [our partners](https://x.example/p) for ads\\. See note \\[1\\] or privacy@github.com.\n"
)


def _tarball() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        files = {
            f"contrib-declarations-main/declarations/{n}.json": json.dumps(
                {"name": n, **d}
            ).encode()
            for n, d in DECLARATIONS.items()
        }
        files["contrib-declarations-main/declarations/Broken.json"] = b"[1, 2]"
        files["contrib-declarations-main/declarations/GitHub.history.json"] = b"{}"
        files["contrib-declarations-main/README.md"] = b"x"
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


@pytest.fixture
def served(monkeypatch):
    requested = []

    def fake_get(url, timeout=5):
        requested.append(url)
        if url.startswith(
            "https://codeload.github.com/OpenTermsArchive/contrib-declarations/"
        ):
            body = _tarball()
        elif url.endswith(
            (
                "/GitHub/Privacy%20Policy.md",
                "/Societe%20Generale/Privacy%20Policy.md",
                "/Pages/Privacy%20Policy.md",
            )
        ):
            body = VERSION_MD.encode()
        else:
            return None
        r = requests.Response()
        r.status_code, r._content, r.encoding = 200, body, "utf-8"
        return r

    monkeypatch.setattr(ota, "_http_get", fake_get)
    return requested


def test_markdown_becomes_plain_text():
    assert ota.markdown_to_text(VERSION_MD).split() == (
        "Privacy Statement Data we share We share data with our partners for ads. See note [1] or privacy@github.com.".split()
    )


def test_site_maps_to_its_declared_document(served):
    doc = ota.find_ota_document("https://github.com/", "privacy")
    assert doc["source"]["service"] == "GitHub"
    assert doc["source"]["declared_url"] == "https://docs.github.com/privacy"
    assert doc["source"]["version_url"].endswith(
        "/contrib-versions/blob/main/GitHub/Privacy%20Policy.md"
    )
    assert "ODC-By" in doc["source"]["attribution"]
    assert "We share data with our partners for ads." in doc["text"]
    # Found in the first collection: no other index is downloaded, and none twice.
    ota.find_ota_document("https://www.github.com", "privacy")
    assert [u for u in served if "codeload" in u] == [
        ota._DECLARATIONS.format(c="contrib")
    ]


def test_later_collections_are_searched_on_a_miss(served):
    assert ota.find_ota_document("https://unknown.example.org", "privacy") is None
    assert [u.split("/")[4] for u in served if "codeload" in u] == [
        f"{c}-declarations" for c in ota.COLLECTIONS
    ]


def test_lookup_handles_lists_combine_ambiguity_and_missing_types(served):
    assert ota.find_ota_document("https://github.com", "terms") is None  # not declared
    assert ota.find_ota_document("https://unknown.example.org", "privacy") is None
    # Two services under example.com: the exact host wins, else the one named like the domain.
    index = ota._index("contrib")
    assert (
        ota._pick(index["example.com"], "mail.example.com")["service"] == "Example Mail"
    )
    assert ota._pick(index["example.com"], "example.com")["service"] == "Example"
    assert ota._pick(index["example.com"], "blog.example.com")["service"] == "Example"
    assert index["shop.co.uk"][0]["service"] == "Shop"


def _stub_llm(monkeypatch, site_text="Site text. We collect data."):
    fetched = []
    monkeypatch.setattr(
        analysis, "resolve_document_url", lambda url, doc_type: (url + "/privacy", None)
    )
    monkeypatch.setattr(
        analysis,
        "fetch_policy_text",
        lambda url, prefer="auto": fetched.append(url) or site_text,
    )
    reply = {"scores": {k: 7 for k in ppa.SCORING_WEIGHTS}, "rationales": {}}
    monkeypatch.setattr(
        analysis,
        "analyze_chunk_json",
        lambda chunk, model, doc_type: dict(reply, seen=chunk),
    )
    return fetched


def test_analyze_reads_ota_text_and_names_the_source(monkeypatch, served):
    fetched = _stub_llm(monkeypatch)
    result = analysis.analyze("https://github.com", model="m", source="ota")
    assert fetched == []
    assert result.resolved_url == "https://docs.github.com/privacy"
    assert result.aggregate["source"]["service"] == "GitHub"
    assert "our partners" in result.chunk_results[0]["seen"]


def test_source_ota_fails_for_untracked_sites_and_auto_falls_back(monkeypatch, served):
    fetched = _stub_llm(monkeypatch)
    with pytest.raises(FetchError) as err:
        analysis.analyze("https://unknown.example.org", model="m", source="ota")
    assert err.value.reason == "not_in_ota"
    result = analysis.analyze("https://unknown.example.org", model="m", source="auto")
    assert fetched == ["https://unknown.example.org/privacy"]
    assert "source" not in result.aggregate
    with pytest.raises(ValueError):
        analysis.analyze("https://github.com", model="m", source="nope")


def test_versions_path_uses_the_service_id_not_the_display_name(served):
    doc = ota.find_ota_document("https://particuliers.sg.fr", "privacy")
    assert doc["source"]["service"] == "Société Générale"
    assert doc["source"]["version_url"].endswith(
        "/Societe%20Generale/Privacy%20Policy.md"
    )


def test_one_service_on_a_domain_is_not_every_site_or_product_there(served):
    assert (
        ota.find_ota_document("https://someone.github.io/blog", "privacy") is not None
    )
    assert ota.find_ota_document("https://other-person.github.io", "privacy") is None
