import sys
from pathlib import Path

import pytest

# Allow running the tests without installing the package (e.g. plain `pytest`
# from a checkout): put `src/` on sys.path so `clause` imports.
SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


@pytest.fixture(autouse=True)
def _isolated_cache_dir(tmp_path, monkeypatch):
    """Keep the CLI's default on-disk cache out of the real home directory."""
    monkeypatch.setenv("CLAUSE_CACHE_DIR", str(tmp_path / "clause-cache"))


@pytest.fixture(autouse=True)
def _no_homepage_fetch(monkeypatch):
    """The third-party check fetches the homepage; tests opt in by patching _http_get."""
    from clause import thirdparty

    monkeypatch.setattr(thirdparty, "_http_get", lambda url, timeout=5: None)


@pytest.fixture(autouse=True)
def _no_gpc_fetch(monkeypatch):
    """The GPC check fetches /.well-known/gpc.json; tests opt in by patching gpc._http_get."""
    from clause import gpc

    monkeypatch.setattr(gpc, "_http_get", lambda url, timeout=5: None)


@pytest.fixture(autouse=True)
def _no_ota_fetch(monkeypatch):
    """Open Terms Archive lookups go to GitHub; tests opt in by patching ota._http_get."""
    from clause import ota

    monkeypatch.setattr(ota, "_http_get", lambda url, timeout=5: None)
    monkeypatch.setattr(ota, "_index_cache", {})
