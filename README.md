# Clause

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.11.5+](https://img.shields.io/badge/python-3.11.5+-blue.svg)](https://www.python.org/downloads/)
[![GitHub stars](https://img.shields.io/github/stars/HappyHackingSpace/clause.svg)](
  https://github.com/HappyHackingSpace/clause/stargazers
)
[![GitHub forks](https://img.shields.io/github/forks/HappyHackingSpace/clause.svg)](
  https://github.com/HappyHackingSpace/clause/network
)

English · [Kurmancî](README.kmr.md)

**Clause** reads a website's privacy policy and terms of service and grades them, quoting the text behind every
finding.

Give it a site: it finds the document, fetches clean text, has a language model score it against a rubric,
keeps only the findings whose quotes really appear in the text, and turns the scores into an A to E grade with
named clauses ("Trains AI on your content", "Forces arbitration"), legal checklists, and recommendations. For
mobile apps it reads the App Store or Google Play privacy label and flags where the app's policy admits to
selling data, sharing it for targeted ads, or collecting precise location while the label declares none. It runs as a CLI, a Python library, an HTTP API, an MCP server for AI assistants, and a browser extension, with
any OpenAI-compatible model, including local ones.

```bash
uv run clause github.com                    # grade the privacy policy
uv run clause github.com --doc-type terms   # or the terms of service
uv run clause ask github.com "Do they sell my data?"
uv run clause app "https://play.google.com/store/apps/details?id=org.telegram.messenger" --check
```

### How Clause compares

| | Clause | [ToS;DR](https://tosdr.org) | AI summary extensions¹ | Policy scanners² |
|---|---|---|---|---|
| Any site, on demand | Yes | Only reviewed services | Yes | Yes |
| Quotes checked against the document | Yes, unbacked findings are dropped | Human-curated | Not checked | No |
| Published grading formula | Yes (ToS;DR's) | Yes | No | No |
| Privacy policies and terms | Both | Both | Mostly both | Privacy only |
| Change tracking with clause-level alerts | Yes (Atom feed, webhook) | Partial | No | Paid monitoring |
| Regulation checklists | GDPR, CCPA/CPRA, LGPD, DPDP | No | No | Partial |
| App store label vs policy | Yes (App Store, Google Play) | No | No | No |
| Local model, no vendor backend | Yes | n/a | Rarely | No |
| CLI, library, HTTP API, MCP | All four | API | No | No |
| Open source | MIT | Yes | Rarely | No |

¹ Such as Tosly, T&C Clarity and Clear Terms. ² Such as SitePrivacyScore and Zenovay. As of December 2026,
from their public pages.

> **Part of [Happy Hacking Space](https://github.com/HappyHackingSpace) - A community-driven
> organization focused on security, AI, and software development.**

## Architecture & How It Works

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

## Features

- **Multi-LLM Provider Engine**: Seamlessly switch between **Google Gemini** (using official `google-genai` SDK) and **OpenAI GPT** models based on model name prefix.
- **Privacy policies and terms of service**: `--doc-type privacy|terms|both`. Terms are scored on a
  separate rubric (unilateral changes, termination, arbitration and class-action waivers, jurisdiction,
  liability, content license, moderation, billing and auto-renewal, consent by use, clarity), drawing on
  the CLAUDETTE unfair-clause categories, ToS;DR topics, and the EU Unfair Contract Terms Directive.
- **Verified evidence**: every category asks the model for a verbatim supporting quote, and each quote is
  matched against the document text (case, whitespace, curly quotes, dashes, list bullets, and `...` gaps
  are normalized). Invented or paraphrased quotes are dropped and counted in `evidence_check`. Red flags and
  notes that only repeat the rubric's own wording (common with small local models) are dropped too and
  counted as `rubric_echoes`.
- **Named clauses**: specific practices a reader cares about, reported only with a verified quote and
  marked `good`, `neutral`, `bad`, or `blocker` like ToS;DR points. For privacy policies: selling data,
  sharing for targeted ads, training AI on your data, data from brokers, biometrics, precise location,
  indefinite retention, ID or face-scan checks, and the good counterparts (no sale, deletion, breach notice). For terms: training
  AI on your content, forced arbitration, class-action waiver, changes without notice, termination without
  reason, broad content license, auto-renewal, no refunds, liability limits, content removal without
  reason, a court of the provider's choosing, governing law, agreement by mere use, ad-blocker bans, and the good
  counterparts. The terms list covers all eight CLAUDETTE unfair-clause categories.
- **GDPR disclosure checklist** (privacy policies): the 14 disclosures GDPR Art. 13/14 require of a
  privacy notice (controller contact, DPO, purposes and legal basis, recipients, transfers, retention,
  rights, complaint to an authority, automated decisions, data sources, ...). Each item is `found` only with
  a verified quote; `not_found` means no such passage was seen, not a legal finding. `disclosure_coverage`
  is the found share.
- **CCPA/CPRA checklist** (privacy policies): the 15 items California requires of a privacy policy
  (categories collected, sources, purposes, recipients, sale or sharing, sensitive data, minors under 16,
  the rights to know, delete, correct, and opt out, non-discrimination, how to make requests, authorized
  agents, opt-out preference signals, retention, last update), reported the same way as
  `ccpa_disclosures` and `ccpa_disclosure_coverage`.
- **LGPD checklist** (privacy policies, opt-in): the 8 items Brazil's LGPD requires (Art. 9 I-VII and
  the data protection officer's contact, Art. 41 §1), as `lgpd_disclosures` and
  `lgpd_disclosure_coverage`. `--law` picks the checklists and replaces the default `gdpr` and `ccpa`, so
  add LGPD with `--law gdpr --law ccpa --law lgpd`; `--law none` reports none. Each item adds to every
  chunk's prompt, which is why the default stays small.
- **India DPDP checklist** (privacy policies, opt-in with `--law dpdp`): the 7 items India's Digital Personal
  Data Protection Act, 2023 asks a notice and policy to cover (itemised data and purpose, consent withdrawal,
  grievance redressal, complaints to the Data Protection Board, how to exercise the ss. 11-14 rights, and the contact person
  of s. 8(9)), as `dpdp_disclosures` and `dpdp_disclosure_coverage`.
- **Open Terms Archive as a source** (`--source ota|auto`): read the cleaned, versioned copy
  [Open Terms Archive](https://opentermsarchive.org) keeps for over 400 services instead of scraping the
  site; the report links the version and its history, with attribution.
- **Third parties the policy does not name** (privacy policies): the site's homepage HTML is checked for
  known trackers, analytics, ads, and support widgets (Google, Meta, Hotjar, and about 30 more), and
  `third_parties.not_named` lists the ones the policy never mentions. Static HTML only, so services a tag
  manager injects later are not seen; `unrecognized_hosts` lists the other third-party hosts.
- **Global Privacy Control** (privacy policies): `gpc.declared` says whether the site declares in
  `/.well-known/gpc.json` that it honors the browser's "do not sell or share" signal, and
  `gpc.mentioned_in_policy` whether the policy mentions it. The file is optional, so `false` alone does not
  mean the signal is ignored.
- **Reading time**: `reading` gives the document's word count and the minutes it takes to read at an
  average adult pace, so a 40-minute policy is visible as such.
- **A-E letter grade**: each category the document addresses becomes a ToS;DR-style point (good ≥ 7,
  neutral ≥ 4, bad ≥ 2, blocker < 2) and the grade follows
  [ToS;DR's published rules](https://docs.tosdr.org/phoenix/how-are-classifications-calculated), so grades
  are comparable with theirs. Categories the text never mentions are left out, not counted against it.
- **ToS;DR second opinion**: `--tosdr` adds the site's community grade from [ToS;DR](https://tosdr.org)
  (CC BY-SA 3.0, attributed and linked in the output) next to ours. Only the domain is sent.
- **Content-hash cache**: per-chunk LLM results are cached by a hash of the normalized policy text plus
  model, rubric, prompt version, and chunking, so re-running an unchanged policy costs nothing and any
  policy or prompt change re-scores automatically. Discovered document URLs are remembered for 30 days
  (and rediscovered if they stop working). Stored as JSON under `~/.cache/clause`
  (override with `CLAUSE_CACHE_DIR` or `--cache-dir`; disable with `--no-cache`).
- **Change tracking**: with the cache on, each run compares the document with the version seen last time.
  When the text changed, the report's `changes` lists the added and removed sentences (whitespace and
  re-wrapping ignored) with the previous score and grade, so you see *what* changed and whether it got worse.
  It also names the clauses that appeared or went away, such as "Now: Trains AI on your content", in the
  report, the `clause watch` feed and webhook, the HTML report, and the extension.
- **Auto-discovery**: Footer links → robots.txt/sitemaps → common paths, per document type. A link that
  only reaches a legal hub ("Legal", "Privacy & terms") is followed one page further to the document it
  links (in the extension's direct mode too); archived versions, article titles and redirects to error
  pages are skipped, and a homepage that links no document is reported as `not_found` instead of being
  graded as if it were one.
- **HTTP-first extraction**: `trafilatura` (clean text) or `BeautifulSoup` fallback; **Selenium** for dynamic pages.
- **Structured scoring (JSON)**: Per-category (0–10) scores + rationales; aggregated to 0–100 overall in `scoring.py`.
- **Configurable chunking**: Paragraph-aware recursive splitting; `--max-chunks` hard cap to control cost/latency.
- **Simple CLI**: one `clause` command; choose `summary`, `detailed`, or `full` reports.
- **Fast**: commands start in about a third of a second because the LLM SDKs and Selenium load only when a
  run needs them; discovery checks candidate links and a sitemap index's children in parallel and
  fetches the homepage once per document, `clause find` looks up both documents at once, chunks are scored in parallel over one reused connection, `--doc-type both` analyzes the two
  documents at the same time, and unchanged documents come from the cache with no model calls (in the
  browser extension's direct mode too).

## Project Layout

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
│   ├── thirdparty.py              # Trackers the policy does not name
│   ├── gpc.py                     # Global Privacy Control
│   ├── changes.py                 # Differences between two versions
│   ├── cache.py                   # On-disk cache (URLs, chunk scores, last versions)
│   ├── reading.py                 # Reading time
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
│   ├── tosdr.py                   # ToS;DR grade lookup
│   ├── tosdr_audit.py             # `clause tosdr-audit`
│   ├── htmlreport.py              # Self-contained HTML reports
│   ├── badge.py                   # SVG grade badges
│   ├── parallel.py                # Running per-site work a few at a time
│   └── models.py                  # Result and error types
├── extension/                     # Browser extension (Chrome and Firefox)
├── benchmarks/                    # Site lists for `clause bench`
├── scripts/                       # Extension data export and icon drawing
├── tests/                         # pytest suite (no network or LLM needed)
├── docs/                          # MkDocs site: user guide, API reference, changelog
├── .github/workflows/             # CI, docs, release, Dependabot
├── pyproject.toml                 # Project configuration
├── requirements.txt               # Legacy requirements
├── .env.example                   # Environment template
├── RESULTS.md                     # Benchmarks & real-world scores (GitHub, TikTok, Meta)
├── LICENSE
└── README.md
```

## Requirements

- Python **3.11.5 or higher**
- An **OpenAI API key** (for GPT models) and/or **Google Gemini API key** (for Gemini models)
- (Optional) **Chrome/Chromium** on the machine (Selenium fallback; driver auto-installs)

## Installation

### Using uv (Recommended)

```bash
# Clone the repository
git clone https://github.com/HappyHackingSpace/clause.git
cd clause

# Install dependencies
uv sync

# Activate the virtual environment
source .venv/bin/activate  # On macOS/Linux
# or
.venv\Scripts\activate     # On Windows
```

### Using pip

```bash
# Clone the repository
git clone https://github.com/HappyHackingSpace/clause.git
cd clause

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On macOS/Linux
# or
venv\Scripts\activate     # On Windows

# Install dependencies
pip install -e .
```

## Configuration

Copy `.env.example` → `.env` and set your credentials:

```
OPENAI_API_KEY=sk-************************
OPENAI_MODEL=gpt-4o

# Optional: any OpenAI-compatible endpoint, e.g. a local Ollama server
# OPENAI_BASE_URL=http://localhost:11434/v1

# Required if using Gemini models (e.g. gemini-2.5-flash)
GEMINI_API_KEY=AIzaSy*********************
```

## Usage

### CLI quick start (auto-discovery, summary report)

The package installs a `clause` command. To use it anywhere without cloning:

```bash
uv tool install git+https://github.com/HappyHackingSpace/clause
clause github.com
```

From a clone:

```bash
# Using uv
uv run clause https://www.example.com/ --report summary

# In an activated environment (uv sync or pip install -e .)
clause https://www.example.com/ --report summary

# python -m also works
python -m clause https://www.example.com/
```

### Commands

`clause <url>` grades a document; everything else is a subcommand. `clause <command> --help` lists its options.

| Command | What it does |
| --- | --- |
| `clause <url>` | Grade a site's privacy policy or terms (`--doc-type privacy\|terms\|both`) |
| `clause find <site> ...` | Print the privacy policy and terms links discovery picks, without a model or API key |
| `clause ask <site> "<question>"` | Answer a question from the document, quoting the sentences behind the answer |
| `clause compare <site> <site> ...` | Line up several sites' grades and named clauses |
| `clause watch <sites.txt>` | Re-check sites and report changed documents as an Atom feed or webhook |
| `clause history <site>` | Show how a document changed over the years, from Wayback Machine captures |
| `clause app <store link> ...` | Show an app's App Store or Google Play privacy label, or line up several apps' labels |
| `clause serve` | Run the HTTP API (needs `uv sync --extra server`) |
| `clause mcp` | Run the MCP server for AI assistants (needs `uv sync --extra mcp`) |
| `clause bench <sites.txt>` | Measure how often our grade agrees with ToS;DR's reviewed grades |
| `clause tosdr-audit <site>` | Check a site's ToS;DR points against its current text |
| `clause eval` | Score clause detection on the LexGLUE UNFAIR-ToS sentences |

### Library usage

Everything the CLI does is available as an importable API:

```python
from clause import analyze, AnalyzerError

try:
    result = analyze("https://www.example.com/")  # model defaults to env OPENAI_MODEL or gpt-4o
except AnalyzerError as exc:  # FetchError or AnalysisError
    print(exc.to_dict())
else:
    print(result.overall_score)          # 0-100 weighted score
    print(result.top_risks)              # lowest-scoring categories
    print(result.to_dict(report="detailed"))  # same JSON the CLI prints

terms = analyze("https://www.example.com/", doc_type="terms")  # terms of service rubric
```

Lower-level building blocks are exported too: `resolve_document_url(url, doc_type)`, `resolve_privacy_url(url)`,
`fetch_policy_text(url, prefer="auto")`, `split_text_into_chunks(text)`,
`analyze_chunk_json(chunk, model)`, and `aggregate_chunk_results(results)`.

### Machine-readable output

```bash
clause https://www.example.com/ --json > report.json
```

`--json` prints only the JSON report (no progress banner or performance summary).

### Shareable HTML report

```bash
clause https://www.example.com/ --doc-type both --html report.html
```

One self-contained page (no scripts, nothing loaded from the network) with the named clauses, categories
weakest first, and every quote linked to its passage in the document.

### Detailed JSON (category scores, rationales, red flags)

```bash
uv run clause https://www.example.com/ --report detailed
```

### Force a specific fetch method

- HTTP only (faster/cleaner when available):

```bash
uv run clause https://www.example.com/ --fetch http --report detailed
```

- Selenium only (for heavily dynamic pages):

```bash
uv run clause https://www.example.com/ --fetch selenium --report detailed
```

### Terms of service, or both documents

```bash
uv run clause https://www.example.com/ --doc-type terms --report detailed
uv run clause https://www.example.com/ --doc-type both --json
```

With `--doc-type both` the output is `{"status": "ok" | "partial" | "error", "url": ..., "documents":
{"privacy": {...}, "terms": {...}}}`; a document that fails carries its error payload, and the
exit code is 1 only when every document failed.

### Skip auto-discovery (analyze a known policy URL as-is)

```bash
uv run clause https://www.example.com/legal/privacy --no-discover --report detailed
```

### Tuning chunking and cost/latency

```bash
# Larger chunks = fewer requests (cheaper/faster), but slightly coarser analysis
uv run clause https://example.com --chunk-size 3500 --chunk-overlap 350 --max-chunks 30 --report summary
```

## HTTP API

For the browser extension and other clients (needs the `server` extra):

```bash
uv sync --extra server
uv run clause serve --host 127.0.0.1 --port 8000
curl -H 'X-Clause-Client: curl' "http://127.0.0.1:8000/v1/analyze?url=example.com&doc_type=terms&report=detailed&tosdr=true"
```

- `GET /v1/analyze?url=&doc_type=privacy|terms&report=summary|detailed|full&tosdr=false` returns the same JSON
  as the CLI. It needs an `X-Clause-Client` header (any value) so other web pages cannot use a local server.
  Errors come back as `400` (URL not allowed), `403` (no `X-Clause-Client` header), `404` (the site links no
  such document), `422` (bad parameters), `429` (rate limit), or `502` (`detail` holds the usual error payload).
- `GET /v1/badge.svg?url=&doc_type=privacy|terms` returns an SVG grade badge for READMEs and status pages,
  such as `![privacy policy grade](https://your-server/v1/badge.svg?url=example.com)`. It shows the grade
  from the site's last analysis started from its homepage (by the API, the CLI, or `clause watch` with the
  same cache directory), so a page someone controls on a shared host cannot set the host's badge. It
  never starts an analysis, so it needs no header; a site not analyzed yet shows "not graded".
- `GET /healthz` returns the status and version.
- `POST /v1/ask`, `GET /v1/history`, `GET /v1/app` and `GET /v1/find` serve `clause ask`, `history`, `app` and
  `find`; see the [API reference](docs/api.md#http-api).
- Results come from the content-hash cache when the policy is unchanged. Uncached analyses are limited
  per client IP (`CLAUSE_RATE_LIMIT`, default 20 per hour; behind a reverse proxy that is the proxy's IP), and
  all requests share a limit five times higher.
- Every fetch, including each redirect hop, must resolve to a public address (no loopback, private,
  link-local, or metadata endpoints), and the Selenium fallback is off. DNS is resolved separately for
  the check and the request, so also run an exposed server behind an egress firewall.
- CORS allows browser-extension origins only. Configure with `CLAUSE_HOST`, `CLAUSE_PORT`, `CLAUSE_CACHE_DIR`.

## Benchmark

`uv run clause bench benchmarks/tosdr_sites.txt` compares the analyzer's grades with ToS;DR's
human-reviewed grades and prints the agreement. `uv run clause eval --progress eval.jsonl` scores the
named clauses on LexGLUE UNFAIR-ToS, the public set of terms sentences labeled with the eight CLAUDETTE
unfair-clause categories, and reports precision, recall and F1 per category with the count of quotes not
found in the text. See the [API reference](docs/api.md#benchmark).

## Stale ToS;DR points

`uv run clause tosdr-audit duckduckgo.com --csv` lists the site's ToS;DR points whose quotes no longer appear
in the live document, with links for curators to fix them. No model is needed. `--suggest` also analyzes
the site and proposes ToS;DR cases its verified clauses support that have no point yet. See the
[API reference](docs/api.md#stale-tosdr-points).

## Comparing sites

`uv run clause compare signal.org whatsapp.com --html compare.html` puts the sites' privacy policies (or
`--doc-type terms`) side by side: grades, and which named clauses each one contains, with the verified
quote, or "not seen". Sites are analyzed four at a time (`--jobs`). See the
[API reference](docs/api.md#comparing-sites).

## Asking a question

`uv run clause ask signal.org "Do they sell my data?"` answers one question from the privacy policy (or
`--doc-type terms`) with the sentences that support the answer, each checked against the document. When
no quote checks out, it says the document does not answer the question instead of guessing. See the
[API reference](docs/api.md#asking-a-question).

## Watching for changes

`uv run clause watch sites.txt --feed changes.xml --webhook https://hooks.example.com/clause` re-checks every
site and reports only documents whose text changed since the previous run, as an Atom feed and/or a
JSON webhook. Run it from cron; unchanged documents are served from the cache, and edits that only change a
"Last updated" style line are skipped. App Store and Google Play links in the list are watched for changes
to the app's store label, with no model. See the
[API reference](docs/api.md#watching-for-changes).

`uv run clause history reddit.com --since 2023` looks back instead: it reads the document's Wayback Machine
captures, keeps the ones whose sentences changed, and prints what was added and removed, with a link to each
capture. No model is needed, and capture texts are cached, so reruns are fast. `--clauses` also grades each
version and names the clauses that appeared or went away (such as "Trains AI on your content" with its quote),
counting a clause only when its quoted text actually changed. See
[Document history](docs/api.md#document-history).

## App store labels

`uv run clause app https://apps.apple.com/us/app/signal-private-messenger/id874139669` prints what the
developer declared on the App Store (data used to track you, linked to you, not linked to you, with
purposes) or on Google Play (data shared and collected, with data types and purposes), and the privacy
policy the store links to. No model or browser is needed. `--check` also analyzes that policy and flags what it
says, with a verified quote, that the label leaves out: data shared for targeted ads, data sold, or precise
location. Give several links from one store to line them up: one row per data category, and what each app
declares for it (tracks you, linked to you, shared, collected). `--html page.html` saves either as one page
to share. See
[App store labels](docs/api.md#app-store-labels).

## Use from AI assistants (MCP)

`clause mcp` is a [Model Context Protocol](https://modelcontextprotocol.io) server, so assistants such as
Claude can check a site's policy or terms, or an app's store label, while answering you. It needs the `mcp`
extra. For Claude Code:

```bash
claude mcp add clause -e OPENAI_API_KEY=your-key -- \
  uvx --from "clause[mcp] @ git+https://github.com/HappyHackingSpace/clause" clause mcp
```

See the [API reference](docs/api.md#mcp-server) for the tools and other clients.

## Browser extension

[`extension/`](extension/README.md) is a Manifest V3 extension (Chrome, Edge, Brave, Firefox) that shows
the grades and weakest categories with verified quotes for the site you are on. It either asks a running
`clause serve`, or works on its own with your OpenAI-compatible endpoint (OpenAI, Ollama, ...), running the
same prompts, quote checks, and grading in the browser. On an App Store or Google Play page it checks the
app's store label against its policy instead (server mode). Load it unpacked; see its README.

## CLI Options (summary)

- `URL` **(positional)**: Site homepage or direct privacy policy / terms URL
  (prompted interactively if omitted; the legacy `--url` spelling still works).
- `--doc-type` *(default: `privacy`)*: `privacy` | `terms` | `both`.
- `--model` *(default: env `OPENAI_MODEL` or `gpt-4o`)*: OpenAI chat model name.
- `--fetch` *(default: `auto`)*: `auto` | `http` | `selenium`.
- `--source` *(default: `site`)*: `site` | `ota` (read the [Open Terms Archive](https://opentermsarchive.org)
  version) | `auto` (Open Terms Archive first, the site as fallback).
- `--no-discover`: Analyze the given URL without discovery.
- `--law` *(default: `gdpr` and `ccpa`)*: Privacy notice checklist to report, `gdpr` | `ccpa` | `lgpd` | `dpdp`
  | `none`; repeat for several. Giving it replaces the default.
- `--chunk-size` *(default: 10000)* and `--chunk-overlap` *(default: 350)*.
- `--json`: Print only the JSON report (for scripting/piping).
- `--html FILE`: Also write a self-contained HTML report (detailed level) to `FILE`.
- `--tosdr`: Add `"tosdr": {"service", "service_id", "grade", "comprehensively_reviewed", "url", "attribution"}` (or `null`).
- `--no-cache`: Ignore and do not update the cache. `--cache-dir DIR` picks another cache location.
- `--max-chunks` *(default: 30)*: Hard cap; tail chunks are merged to keep requests bounded.
- `--report` *(default: `summary`)*: `summary` | `detailed` | `full`.

## Output

- Every report carries `doc_type`, `content_sha256` (hash of the normalized text, usable as a version id),
  and `cached`. From the second cached run on, it also carries `changes`: `changed`, `since`, and for a
  changed document `previous_overall_score`, `previous_grade`, `minor` (only a "Last updated" line or formatting changed), `added_count`,
  `removed_count` (plus the
  `added` / `removed` sentences in `detailed` and `full`).
- **summary**: overall score, grade, confidence, top strengths/risks, red-flags count, named clauses
  (`label` and `polarity`), and for privacy policies `disclosure_coverage` and `ccpa_disclosure_coverage`.
- **detailed**: adds per-category scores (0–10) with their point class, rationales, verified evidence quotes (up to 3 per
  category), deduped red flags, named `clauses` with their quotes, recommendations, `evidence_check` (`verified` / `rejected` quote counts), and
  for privacy policies `disclosures` (`{item: {"status", "reference", "evidence"}}`).
- **full**: includes all per-chunk JSON items along with the aggregated report.

## Notes & Tips

- **Determinism**: For consistent runs, pin `--fetch http` or `--fetch selenium` and/or use
  `--no-discover` with a fixed policy URL.
- **International sites**: The HTTP client sets `Accept-Language: en-US,en;q=0.9` to reduce
  locale variance. Discovery also recognizes privacy and terms links in Turkish, German, Spanish,
  Portuguese, French, and Italian (for example "Gizlilik Politikası", "AGB", "Términos y condiciones",
  "CGU"), and documents in any language can be analyzed: quotes are checked in the original language.
- **Selenium**: Ensure Chrome/Chromium exists; `chromedriver-autoinstaller` will fetch a matching
  driver automatically.

## Troubleshooting

- **`ImportError: lxml.html.clean ...`**
  Ensure `lxml[html_clean]` is installed (it’s included in `requirements.txt`).
- **Very low or inconsistent scores**
  Try `--fetch selenium` or analyze the explicit policy URL with `--no-discover`. Some sites
  serve different content per region/session. Small local models (3B) also score harshly and often skip
  the named clauses; use at least a mid-size model for grades you rely on.
- **"No document found on that site"** (`not_found`)
  The homepage links no privacy policy or terms that discovery recognizes (some sites hide them behind
  a script or a bot check). Pass the document's own URL; any page other than a site's root is analyzed
  as given.
- **"Every model reply hit the token limit"** (`reply_limit`)
  Reasoning models spend the reply budget on hidden thinking. Set `CLAUSE_MAX_REPLY_TOKENS` higher (for
  example 16000), or pick a model without a thinking phase.

## Security & Ethics

This tool provides **automated analysis heuristics** and LLM-generated assessments. Treat results
as decision support, not legal advice. Always review the original policy and consult qualified
counsel for compliance-critical use cases.

## Documentation

- 📖 **[Full Documentation](https://happyhackingspace.github.io/clause/)** - Complete user
  guide and API reference
- 🚀 **[Quick Start Guide](https://happyhackingspace.github.io/clause/user-guide/)** - Get
  up and running quickly
- 🔧 **[API Reference](https://happyhackingspace.github.io/clause/api/)** - Detailed API
  documentation
- 🤝 **[Contributing](https://happyhackingspace.github.io/clause/contributing/)** - How to
  contribute to the project

## About Happy Hacking Space

This project is part of [Happy Hacking Space](https://github.com/HappyHackingSpace), a
community-driven organization focused on:

- 🔒 **Security Research** - Tools and techniques for security professionals
- 🤖 **AI & Machine Learning** - Practical AI applications and research
- 💻 **Software Development** - Open source tools and libraries
- 🌐 **Community Building** - Bringing together developers, researchers, and security experts

### Other Projects

- [vulnerable-target](https://github.com/HappyHackingSpace/vulnerable-target) - Intentionally
  vulnerable environments for security training
- [events](https://github.com/HappyHackingSpace/events) - Community events directory
- [site](https://github.com/HappyHackingSpace/site) - Happy Hacking Space website

## Contributing

We welcome contributions! Please see our
[Contributing Guide](https://happyhackingspace.github.io/clause/contributing/) for details.

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add some amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## Support

- 🐛 **Bug Reports**: [GitHub Issues](https://github.com/HappyHackingSpace/clause/issues)
- 💬 **Discussions**: [GitHub Discussions](https://github.com/HappyHackingSpace/clause/discussions)
- 📧 **Contact**: [Happy Hacking Space](https://github.com/HappyHackingSpace)

## Star History

[![Star History Chart](https://api.star-history.com/svg?repos=HappyHackingSpace/clause&type=Date)](https://star-history.com/#HappyHackingSpace/clause&Date)

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

- Built with ❤️ by the [Happy Hacking Space](https://github.com/HappyHackingSpace) community
- Powered by OpenAI's GPT models
- Uses [trafilatura](https://github.com/adbar/trafilatura) for web content extraction
- Inspired by the need for better privacy policy transparency
