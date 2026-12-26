# User Guide

This guide explains how to install, run, and interpret results from **Clause** on the command line. The Python
library, HTTP API, MCP server and browser extension are covered in the [API reference](api.md).

## 📋 Table of Contents

- [Installation](#installation)
- [Basic Usage](#basic-usage)
- [Configuration](#configuration)
- [Analysis Methods](#analysis-methods)
- [Understanding Results](#understanding-results)
- [Advanced Features](#advanced-features)
- [Troubleshooting](#troubleshooting)
- [Examples](#examples)
- [Getting Help](#getting-help)

## 🚀 Installation

### Prerequisites

- Python 3.11.5 or higher
- An OpenAI API key available in your environment (or `.env`)  
- Google Chrome (required only if you plan to use Selenium fallback)  
- Optional: `trafilatura` for enhanced extraction

### Using uv (recommended)

```bash
git clone https://github.com/HappyHackingSpace/clause.git
cd clause
uv sync
# optional: activate .venv if you prefer a shell-activated workflow
# macOS/Linux: source .venv/bin/activate
# Windows: .venv\Scripts\activate
```

### Using pip

```bash
git clone https://github.com/HappyHackingSpace/clause.git
cd clause
python -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows:
.venv\Scripts\activate
pip install -e .
```

Create a `.env` file if desired:


Verify that your API key is visible to the process:

```bash
python -c "import os; print('API key set:', bool(os.getenv('OPENAI_API_KEY')))"
```

## 🔧 Basic Usage

Run the CLI with a site URL (auto-discovery will try to resolve a likely privacy policy or terms page):

```bash
# uv
uv run clause https://example.com
# or module form
python -m clause https://example.com
```

Analyze a known policy URL directly (skip auto-discovery):

```bash
uv run clause https://example.com/privacy-policy --no-discover
```

Choose a fetch method:

```bash
uv run clause https://example.com/privacy --fetch selenium
```

Control output detail:

```bash
uv run clause https://example.com --report detailed
```

## ⚙️ Configuration

### Environment Variables

You can configure the model and environment via variables or flags.

- **Required**
  - `OPENAI_API_KEY`: your OpenAI key

- **Optional**
  - `OPENAI_MODEL`: default model if `--model` is not provided (defaults to `gpt-4o`)
  - `OPENAI_BASE_URL`: OpenAI-compatible endpoint
  - `GEMINI_API_KEY`: required for `gemini*` models
  - `CLAUSE_CACHE_DIR`: cache location (default `~/.cache/clause`)
  - `CLAUSE_MAX_REPLY_TOKENS`: the model's reply budget (default 4096, 8192 for Gemini); raise it for
    reasoning models
  - `CLAUSE_RATE_LIMIT`, `CLAUSE_HOST`, `CLAUSE_PORT`, `CLAUSE_ALLOW_PRIVATE`: for `clause serve`; see the
    [API reference](api.md#http-api)

CLI flags that control analysis:

- `--doc-type {privacy|terms|both}`  
  Analyze the privacy policy (default), the terms of service, or both.

- `--model TEXT`  
  Override the OpenAI model for this run.

- `--report {summary|detailed|full}`  
  Select output verbosity.  
  - `summary`: overall score, A-E grade, confidence, top strengths/risks, red-flag count  
  - `detailed`: includes per-category details with verified evidence quotes, red flags, recommendations  
  - `full`: includes raw per-chunk results

- `--chunk-size INT`, `--chunk-overlap INT`, `--max-chunks INT`  
  Tune chunking for very long policies (tail chunks may be merged when `--max-chunks` is exceeded).

- `--fetch {auto|http|selenium}`  
  Extraction mode (auto uses HTTP first and can fall back to Selenium).

- `--no-discover`  
  Analyze the provided URL as-is (no policy URL resolution).

- `--source {site|ota|auto}`  
  Read the document from the site (default), from Open Terms Archive, or from Open Terms Archive with the
  site as fallback.

- `--law {gdpr|ccpa|lgpd|dpdp|none}`  
  Privacy notice checklists to report; repeat for several. Replaces the default `gdpr` and `ccpa`.

- `--lang LANGUAGE`  
  Translate the rationales, red flags and recommendations into this language, with one more model call.
  Give a code or a name in English or in the language itself: `tr`, `Turkish`, `Türkçe`, `ku` or
  `Kurmancî`, `pt-BR`. Any of the 367 languages in the Unicode CLDR data works. Scoring itself runs in
  English and quotes are never sent for translation, so they stay in the document's own language and are
  checked as usual. Clause names, category labels and per-chunk results stay in English. Needs
  `--report detailed` or `full`, or `--html`, since the summary has no finding text. The report's
  `translation` field gives the language code and says whether it worked; on a bad reply the English
  wording stays.

- `--flows`  
  For a privacy policy, also list what data it says it collects, what for, and who receives it. Each
  practice keeps the sentence it comes from, and practices whose sentence is not in the policy are
  dropped. The categories are the model's reading of that sentence, so check the quote: a small local
  model mislabels more often (a 3B model filed a donation processor under health data). One more model
  call per 10,000 characters, run while the chunks are scored. Needs `--report detailed` or `full`, or
  `--html`, which shows it as a table.

- `--no-cache`, `--cache-dir DIR`  
  Skip or relocate the content-hash cache (unchanged policies are not re-sent to the model).

- `--tosdr`  
  Also show the site's ToS;DR community grade (sends only the domain to api.tosdr.org).

- `--html FILE`  
  Also write a self-contained HTML report.

- `--json`  
  Print only the JSON report.

## 🔍 Analysis Methods

- **URL analysis with auto-discovery**  
  Provide a site homepage or any page; the tool attempts to find a likely policy path (e.g., `/privacy`,
  `/privacy-policy`, robots/sitemap hints, or in-page links).
  A page found only through the sitemap is used only when its text has policy wording or is too short to judge,
  so a listing whose address happens to contain "tos" or "privacy" is skipped.
  A sitemap page under a locale prefix such as `/ru/` is swapped for the same page without it when that exists.
  Only the first 15 sitemaps a robots.txt lists are read, and a page found only in a section's own sitemap (such as
  `/wirecutter/sitemapindex.xml`) is tried after the common paths.
  Requests identify themselves as `clause (+https://github.com/HappyHackingSpace/clause)`.
  When the site's legal page only links its parent company's policy (Mailchimp's links Intuit's), that policy is
  used if it names the site. The browser extension stays on the site's own domain and does not do this.

- **Direct policy URL**  
  If you already know the exact policy page, use `--no-discover` to skip discovery.

- **Extraction**  
  Content is fetched via HTTP/BeautifulSoup by default, optionally through Trafilatura when available, and can fall back
  to Selenium for client-rendered pages.

- **Chunking & scoring**  
  Extracted text is split into overlapping chunks; each chunk is scored by the model with a fixed schema. Category
  scores (each **0–10**) are aggregated with weights into a **0–100** overall score.

## 📊 Understanding Results

The CLI prints **JSON** to stdout.

In every report (the default `--report summary` included):

- `status`: `"ok"` or `"error"`
- `url`: the input URL you provided
- `resolved_url`: the discovered/verified policy URL (if discovery was used)
- `model`: OpenAI model used (e.g., `gpt-4o`)
- `chunks` / `valid_chunks`: number of chunks analyzed and number that produced valid scores
- `overall_score`: weighted 0–100 score across all categories
- `grade`: `A` to `E` from the category scores, using ToS;DR's grading rules
- `confidence`: coverage ratio (0–1), based on how many categories received valid scores
- `top_strengths` / `top_risks`: strongest/weakest categories
- `reading`: the document's word count and reading time in minutes
- `clauses`: named practices (such as "Forces arbitration" or "Limits its liability to you") with a
  `good`/`neutral`/`bad`/`blocker` polarity, each found with a verified quote
- `disclosure_coverage`, `ccpa_disclosure_coverage`, `lgpd_disclosure_coverage`, `dpdp_disclosure_coverage` (privacy
  only): the share
  of each chosen law's checklist the policy states; `--law` picks the laws
- `third_parties_not_named` (privacy only): services the homepage loads that the policy does not name
- `changes`: what changed since the last run of the same document

With `--report detailed` or `full`, also:

- `category_scores`: per-category `{score (0–10), weight, rationale}`
- `red_flags` and `recommendations`
- `clauses` items gain the verified quote (`evidence`) and the provision they touch (`law`)
- `disclosures`, `ccpa_disclosures`, `lgpd_disclosures`, `dpdp_disclosures` (privacy only): each checklist item with its
  quote
- `third_parties`, `gpc` (privacy only): the full third-party check, and whether the site declares Global
  Privacy Control support
- (`full` only) `chunks`: raw per-chunk outputs

### Dimensions (what they mean)

Each dimension is scored **0–10**; weights are applied to compute the overall score:

- **Lawful Basis & Purpose**: Whether the policy explains clear purposes for processing and, where relevant, the legal
  basis or justification.
- **Collection & Minimization**: How clearly the policy describes the types of data collected and whether collection is
  limited to what is necessary.
- **Secondary Use & Limits**: Whether the policy restricts or explains additional uses beyond the original purpose.  
- **Retention & Deletion**: Clarity on how long data is kept, deletion practices, or criteria for determining retention.
- **Third Parties & Processors**: Disclosure of processors, vendors, or third parties with whom data is shared, and
  their roles.
- **Cross-Border Transfers**: Information on transfers outside the user’s country/region and safeguards in place.  
- **User Rights & Redress**: How users can exercise rights such as access, correction, deletion, or complaint, and
  available escalation channels.
- **Security & Breach**: Security measures described and any statements about breach notification or handling.  
- **Transparency & Notice**: Overall clarity, structure, contact details, and how users are informed of updates or
  changes.
- **Sensitive Data, Children, Ads & Profiling**: How sensitive categories are handled, rules for children’s data, use of
  data for advertising, and automated decision-making/profiling.

## 🚀 Advanced Features

- **Flexible fetching** with `--fetch auto|http|selenium`  
- **Configurable chunking** via `--chunk-size`, `--chunk-overlap`, `--max-chunks`  
- **Report levels** with `--report summary|detailed|full`  
- **Model override** with `--model` or `OPENAI_MODEL`
- **Change tracking**: rerun on the same site to see which sentences were added or removed since the last run, and which
  named clauses appeared or went away
- **ToS;DR grade** for comparison with `--tosdr`
- **Data practices** with `--flows`: what the privacy policy says it collects, why, and who gets it, each with its quote
- **Undisclosed third parties**: privacy reports list trackers and other services on the homepage that the policy never
  names
- **Questions**: `clause ask <site> "<question>"` answers from the document, quoting the sentences behind it;
  the question can be in another language than the document, and the answer comes in the question's language
- **Comparison**: `clause compare <site> <site> ...` lines up grades and named clauses, and with `--flows` who gets each
  kind of data
- **Watching**: `clause watch sites.txt --feed changes.xml` reports changed documents, and changed store labels for app
  links; `--flows` adds kinds of data a policy newly shares or stops sharing
- **History**: `clause history <site> --since 2023` shows how a document changed, from Wayback Machine captures
- **App store labels**: `clause app <store link>` shows what an app declares on the App Store or Google Play, or lines
  up several apps;
  `--check` flags what its policy says that the label leaves out
- **Accuracy**: `clause bench` compares grades with ToS;DR, `clause eval` scores the named clauses on LexGLUE
  UNFAIR-ToS, `clause eval-flows` scores `--flows` on OPP-115, and `clause eval-ask` scores `clause ask` on PrivacyQA
- **HTTP API** with `uv sync --extra server && uv run clause serve`, and a browser extension in `extension/`
- **MCP server** for AI assistants with `uv sync --extra mcp && uv run clause mcp`

See the [API reference](api.md) for the output fields behind each of these.

### Tips

- **Repeatable runs**: pin `--fetch http` or `--fetch selenium`, or analyze a fixed policy URL with
  `--no-discover`. Some sites serve different text per region or session.
- **International sites**: requests send `Accept-Language: en-US,en;q=0.9` to reduce locale variance.
  Discovery also recognizes privacy and terms links in Turkish, German, Spanish, Portuguese, French, Italian,
  Czech, Polish, Dutch and Russian (for example "Gizlilik Politikası", "AGB", "Términos y condiciones", "CGU",
  "Smluvní podmínky", "Regulamin"), and documents in any language can be analyzed: quotes are checked in
  the original language.
- **Selenium**: needs Chrome or Chromium on the machine; `chromedriver-autoinstaller` fetches a matching
  driver.
- **Models**: small local models (3B) score harshly and often skip the named clauses; use at least a
  mid-size model for grades you rely on.

## 🔧 Troubleshooting

- **`OPENAI_API_KEY is not set`**  
  Set the key in your environment or a `.env` file.

- **Empty or insufficient text**  
  Allow auto-discovery (avoid `--no-discover`) or provide a better URL. Some pages may require Selenium (`--fetch
  selenium`) to render content.

- **`No document found on that site`**  
  The homepage links no privacy policy or terms that discovery recognizes. Pass the document's own URL;
  any page other than a site's root is analyzed as given.

- **Very long policies**  
  Increase `--max-chunks`, or adjust `--chunk-size`/`--chunk-overlap`. The tool merges tail chunks to stay within
  limits.

- **Very low or inconsistent scores**  
  Try `--fetch selenium`, or analyze the policy URL itself with `--no-discover`; some sites serve
  different content per region or session. A small model may also be the cause (see Tips).

- **Model issues**  
  Ensure the selected model supports JSON-style responses. The tool uses `temperature=0` for consistent scoring.

- **`Every model reply hit the token limit`**  
  Reasoning models (such as qwen3) spend the reply budget on hidden thinking. Raise
  `CLAUSE_MAX_REPLY_TOKENS`, for example to 16000, or pick a model without a thinking phase.

## 📚 Examples

Analyze a homepage with default settings:

```bash
uv run clause https://example.com
```

Analyze a known policy URL with detailed output:

```bash
uv run clause https://example.com/privacy-policy --no-discover --report detailed
```

Force Selenium for a client-rendered policy:

```bash
uv run clause https://example.com/privacy --fetch selenium
```

Tune chunking for very long policies:

```bash
uv run clause https://example.com --chunk-size 3000 --chunk-overlap 300 --max-chunks 25
```

## 🆘 Getting Help

- **Documentation**: Check the [API Reference](api.md) for detailed API documentation
- **Issues**: Report bugs on [GitHub Issues](https://github.com/HappyHackingSpace/clause/issues)
- **Discord**: Join our [Happy Hacking Space Discord](https://discord.gg/happyhackingspace)

---

*Happy analyzing! 🔍✨*
