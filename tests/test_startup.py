"""The commands must start fast: heavy SDKs load only when a call needs them."""

import subprocess
import sys

from privacy_policy_analyzer import analysis

HEAVY = (
    "openai",
    "google.genai",
    "selenium",
    "langchain_text_splitters",
    "fastapi",
    "trafilatura",
)


def test_importing_the_cli_skips_heavy_sdks():
    code = (
        "import sys, privacy_policy_analyzer.cli; print(' '.join(m for m in %r if m in sys.modules))"
        % (HEAVY,)
    )
    loaded = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.split()
    assert loaded == []


def test_openai_client_is_reused_across_calls(monkeypatch):
    made = []

    class Client:
        def __init__(self, **kw):
            made.append(kw)

    monkeypatch.setattr("openai.OpenAI", Client)
    analysis._openai_client.cache_clear()
    first = analysis._openai_client("k", None)
    assert analysis._openai_client("k", None) is first
    assert len(made) == 1
    analysis._openai_client.cache_clear()
