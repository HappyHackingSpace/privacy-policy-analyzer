# Contributing to Clause

Thanks for helping. This guide gets you from a fresh clone to a merged pull request: setup, the checks CI
runs, how the pipeline fits together, and where to make the common kinds of change.

## Set up

You need [uv](https://docs.astral.sh/uv/), Python 3.11.5 or later (uv can install it), and Node.js LTS
for the browser extension's tests.

```bash
git clone https://github.com/HappyHackingSpace/clause.git
cd clause
uv sync --dev --all-extras        # library, CLI, HTTP API and MCP extras, dev tools
uv run pre-commit install         # optional: lint, format and docs checks on every commit
cp .env.example .env              # only needed to run real analyses
```

Run it from the clone with `uv run clause <site>`. `uv run clause find <site>` needs no model, which makes it
the quickest way to check a discovery change against a real site.

## The checks CI runs

```bash
uv run pytest -q                              # Python tests: no network, model or browser needed
uv run make lint                              # ruff and pyupgrade
(cd extension && node --test test/*.test.mjs) # extension tests
```

CI runs the Python tests on the oldest (3.11) and newest supported Python, plus CodeQL. A few more checks
are worth running when they apply:

- After changing discovery patterns, prompts, clauses or checklists, regenerate the data the extension
  shares with Python. A test fails while it is stale.

  ```bash
  uv run python scripts/export_extension_data.py
  ```

- After a Babel update changes its CLDR data, regenerate the languages `--lang` accepts. A test fails
  while the table is stale.

  ```bash
  uv run python scripts/export_languages.py
  ```

- After editing the docs, build the site and read the warnings:

  ```bash
  uv run mkdocs build -d /tmp/clause-site
  ```

## How it works

```mermaid
flowchart TD
    A["Site or document URL"] --> B{"--source"}
    B -- "ota, or auto with a copy" --> C["Open Terms Archive copy"]
    B -- "site, or auto without a copy" --> D{"Already a policy URL,<br/>or --no-discover?"}
    D -- "yes" --> F
    D -- "no" --> E["Discovery: ranked links on the page and homepage,<br/>then sitemaps, then common paths<br/>(top candidates checked in parallel)"]
    E --> F["Fetch the text over HTTP<br/>(Selenium for pages that need scripts)"]
    C --> G["Split into chunks"]
    F --> G
    G --> H{"Same text as a cached run?"}
    H -- "yes" --> J
    H -- "no" --> I["Score the chunks in parallel with the LLM<br/>(Gemini or any OpenAI-compatible API)"]
    I --> J["Check each reply: quotes must appear verbatim,<br/>notes that echo the rubric are dropped"]
    J --> K["Aggregate: weighted score, A to E grade,<br/>named clauses, GDPR, CCPA, LGPD and DPDP checklists"]
    K --> L["Privacy policies: third parties the policy does not name,<br/>Global Privacy Control"]
    L --> M["Changes since the last version seen"]
    M --> N["Report: JSON, terminal summary, or HTML"]
```

The extension (`extension/`) is a port of the same pipeline to JavaScript. Its prompts, patterns, clauses
and checklists come from `extension/shared.json`, which the export script writes from the Python code, and
its tests compare its output with Python's on the same inputs (`extension/test/golden.json`).

## Where things live

```
clause/
├── src/clause/                    # Importable library and the `clause` command
│   ├── __init__.py                # Public API (analyze, ask, AnalysisResult, ...)
│   ├── __main__.py                # `python -m clause`
│   ├── cli.py                     # `clause` and its subcommands
│   ├── analysis.py                # analyze(): load, chunk, score with the LLM, aggregate
│   ├── discovery.py               # Finding the policy or terms URL (links, sitemaps, paths)
│   ├── fetching.py                # HTTP and Selenium text extraction
│   ├── netguard.py                # Refusing non-public addresses (SSRF protection)
│   ├── ota.py                     # Open Terms Archive as a document source
│   ├── prompts.py                 # LLM prompts and rubrics
│   ├── scoring.py                 # Category weights and aggregation
│   ├── grading.py                 # A to E grade
│   ├── evidence.py                # Checking quotes against the document
│   ├── clauses.py                 # Named clauses (selling data, arbitration, ...)
│   ├── disclosures.py             # GDPR, CCPA, LGPD and DPDP checklists
│   ├── flows.py                   # `--flows`: data collected, why, and who gets it
│   ├── thirdparty.py              # Trackers the policy does not name
│   ├── gpc.py                     # Global Privacy Control
│   ├── changes.py                 # Differences between two versions
│   ├── cache.py                   # On-disk cache (URLs, chunk scores, last versions)
│   ├── reading.py                 # Reading time
│   ├── translation.py             # `--lang`: findings in another language
│   ├── find.py                    # `clause find`
│   ├── questions.py               # `clause ask`
│   ├── compare.py                 # `clause compare`
│   ├── watch.py                   # `clause watch`
│   ├── history.py                 # `clause history` (Wayback Machine)
│   ├── stores.py                  # `clause app` (App Store and Google Play labels)
│   ├── server.py                  # `clause serve` (HTTP API)
│   ├── mcp_server.py              # `clause mcp` (MCP server)
│   ├── bench.py                   # `clause bench` (agreement with ToS;DR)
│   ├── unfair_eval.py             # `clause eval` (LexGLUE UNFAIR-ToS scores)
│   ├── flows_eval.py              # `clause eval-flows` (OPP-115 scores for --flows)
│   ├── ask_eval.py                # `clause eval-ask` (PrivacyQA scores for `clause ask`)
│   ├── tosdr.py                   # ToS;DR grade lookup
│   ├── tosdr_audit.py             # `clause tosdr-audit`
│   ├── htmlreport.py              # Self-contained HTML reports
│   ├── badge.py                   # SVG grade badges
│   ├── parallel.py                # Running per-site work a few at a time
│   └── models.py                  # Result and error types
├── extension/                     # Browser extension (Chrome and Firefox)
├── benchmarks/                    # Site lists for `clause bench`
├── scripts/                       # Extension data and language table export, icon, banner and README example drawing
├── tests/                         # pytest suite (no network or LLM needed)
├── docs/                          # MkDocs site: user guide, API reference, changelog, assets
├── .github/workflows/             # CI, docs, release, Dependabot
├── pyproject.toml                 # Project configuration
├── requirements.txt               # Legacy requirements
├── .env.example                   # Environment template
├── RESULTS.md                     # Early real-world runs (Facebook, TikTok)
├── LICENSE
├── CONTRIBUTING.md
└── README.md
```

## Common changes

**A site resolves to the wrong document.** Reproduce it with `uv run clause find <site>`, then look at
[`discovery.py`](https://github.com/HappyHackingSpace/clause/blob/main/src/clause/discovery.py).
The candidate score is `_score_candidate`; the tests in `tests/test_discovery_speed.py` and
`tests/test_terms.py` show how to stub pages, so a fix comes with a test and no network. If the extension's
direct mode needs the same fix, port it to `extension/pipeline.js` or `extension/direct.js`.

**A new named clause.** Add it to
[`clauses.py`](https://github.com/HappyHackingSpace/clause/blob/main/src/clause/clauses.py)
with its rating, and map it to the matching ToS;DR case in `TOSDR_CASES` (`tosdr_audit.py`) where one
exists. Add a test, regenerate the extension data, and add the clause to the tables in
[`docs/api.md`](https://github.com/HappyHackingSpace/clause/blob/main/docs/api.md#named-clauses).

**A new legal checklist.** Follow the existing ones in [`disclosures.py`](https://github.com/HappyHackingSpace/clause/blob/main/src/clause/disclosures.py)
and `tests/test_laws.py`. Each item adds to every chunk's prompt, so new checklists are opt-in with `--law`.

**A translation of the discovery cues.** The localized keywords and URL patterns are in `discovery.py`;
`tests/test_localized_discovery.py` has one case per language.

## Pull requests

- One change per pull request, with an issue it fixes (`Fixes #123` in the description).
- A bug fix comes with a test that fails without the fix.
- Add a line under `## [Unreleased]` in
  [`docs/changelog.md`](https://github.com/HappyHackingSpace/clause/blob/main/docs/changelog.md),
  and update the README or the docs when the change makes them wrong.
- Commit messages are one line in the conventional style the history uses: `fix: ...`, `feat: ...`,
  `docs: ...`, `test: ...`, `refactor: ...`, `perf: ...`.
- Comments explain why the code does something, not what it does.

Reviews usually include an automated pass from CodeRabbit and CodeQL; answer or fix each finding.

## Conduct and security

Everyone taking part follows the
[Code of Conduct](https://github.com/HappyHackingSpace/clause/blob/main/CODE_OF_CONDUCT.md).
Report security problems privately as described in
[SECURITY.md](https://github.com/HappyHackingSpace/clause/blob/main/SECURITY.md), not in a public issue.

Contributions are released under the project's [MIT license](https://github.com/HappyHackingSpace/clause/blob/main/LICENSE).
