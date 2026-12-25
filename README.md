<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.svg">
    <img src="docs/assets/banner-light.svg" width="100%"
      alt="Clause: read the fine print before you agree. An example report grades a fictional service's
      terms D and lists forced arbitration, AI training on your content, and data deletion, each with the
      quote it rests on.">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/HappyHackingSpace/clause/actions/workflows/ci.yaml"><img alt="CI" src="https://github.com/HappyHackingSpace/clause/actions/workflows/ci.yaml/badge.svg"></a>
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-3E6AE1.svg"></a>
  <a href="https://www.python.org/downloads/"><img alt="Python 3.11.5+" src="https://img.shields.io/badge/python-3.11.5%2B-3E6AE1.svg"></a>
  <a href="https://happyhackingspace.github.io/clause/"><img alt="Documentation" src="https://img.shields.io/badge/docs-online-3E6AE1.svg"></a>
</p>

<p align="center">English · <a href="README.kmr.md">Kurmancî</a></p>

Nobody reads the privacy policy or the terms before clicking "I agree". Clause does. Point it at a site:
it finds both documents, has a language model score them, and keeps only the findings whose quotes really
appear in the text. You get an A to E grade, the clauses that matter ("Forces arbitration", "Trains AI on
your content"), and the exact sentence behind each one.

## Try it

No install and no API key needed to see what Clause would read:

```console
$ uvx --from git+https://github.com/HappyHackingSpace/clause clause find github.com
https://github.com
  privacy  https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement
  terms    https://docs.github.com/site-policy/github-terms/github-terms-of-service
```

Grading needs a model: OpenAI, Gemini, or any OpenAI-compatible endpoint, local ones included.

```bash
uv tool install git+https://github.com/HappyHackingSpace/clause

export OPENAI_API_KEY=sk-...          # or, for a local Ollama server:
# export OPENAI_BASE_URL=http://localhost:11434/v1 OPENAI_API_KEY=ollama OPENAI_MODEL=qwen2.5:14b

clause github.com                     # grade the privacy policy
clause github.com --doc-type terms    # or the terms of service
clause ask github.com "Do they sell my data?"
clause github.com --doc-type both --html report.html   # one page to share
```

## What it checks

| | |
|---|---|
| **Grade** | A to E on [ToS;DR's published rules](https://docs.tosdr.org/phoenix/how-are-classifications-calculated), so grades are comparable with theirs. Categories the text never mentions are left out, not counted against it. |
| **Named clauses** | Privacy: selling data, ads targeting, AI training, data brokers, biometrics, precise location, keeping data forever, and the good ones (no sale, deletion, breach notice). Terms: forced arbitration, class-action waivers, changes without notice, termination without reason, broad content licenses, auto-renewal, no refunds, and more, covering all eight [CLAUDETTE](https://arxiv.org/abs/1805.01217) unfair-clause categories. |
| **Proof** | Every finding carries a verbatim quote, matched against the document. Invented or paraphrased quotes are dropped and counted, so you see how much the model made up. |
| **Data practices** | `--flows` lists what the privacy policy says it collects, what for, and who receives it, by name when the policy names them, each with its sentence. The HTML report draws it as a flow diagram, data to purposes to recipients, with ad and data-sale flows in red, above a table of the quotes. |
| **Laws** | Checklists for GDPR (14 items), CCPA/CPRA (15), and on request Brazil's LGPD and India's DPDP. |
| **The site itself** | Trackers on the homepage the policy never names, and whether the site declares that it honors Global Privacy Control. |
| **Apps** | An App Store or Google Play privacy label next to the app's own policy: `clause app <link> --check` flags where the policy admits to selling data, sharing a kind of data with advertisers, or collecting sensitive data that the label leaves out. |
| **Changes** | Each run is compared with the last one, down to "Now: Trains AI on your content" or, with `--flows`, "Now: Location shared with advertisers and ad networks". `clause watch` turns that into an Atom feed or webhook; `clause history` replays years of Wayback Machine captures. |
| **Your language** | `clause ask` answers in the language you ask in, and `--lang` translates a report's findings. Quotes stay in the document's own language, so they are still checked. |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/flows-dark.svg">
  <img src="docs/assets/flows-light.svg" width="100%"
    alt="Example of the --flows diagram for a fictional app: kinds of data on the left, what they are used for
    in the middle, who receives them on the right. Location and browsing data flow into advertising and on to
    advertisers and data buyers, drawn in red.">
</picture>

## Commands

| Command | What it does |
| --- | --- |
| `clause <site>` | Grade the privacy policy (`--doc-type terms` or `both`), as a summary, JSON (`--json`) or HTML (`--html`); `--lang Turkish` translates the findings, never the quotes |
| `clause find <site>` | Show which documents discovery picks, without a model |
| `clause ask <site> "<question>"` | Answer from the document, with the quotes behind the answer |
| `clause compare <site> <site> ...` | Line up several sites' grades and clauses (`--flows`: and who gets each kind of data) |
| `clause watch <sites.txt>` | Re-check sites and report changed documents (Atom feed, webhook) |
| `clause history <site>` | How a document changed over the years, from the Wayback Machine |
| `clause app <store link> ...` | An app's store privacy label, checked against its policy with `--check` |
| `clause serve` / `clause mcp` | The HTTP API, or an MCP server for AI assistants |
| `clause bench`, `clause eval`, `clause eval-flows`, `clause eval-ask`, `clause tosdr-audit` | Measure agreement with ToS;DR, LexGLUE, OPP-115 and PrivacyQA, find stale ToS;DR points |

Every command takes `--help`, and the [API reference](docs/api.md) documents each option and output field.

## Use it your way

**Python library.** Everything the CLI does:

```python
from clause import analyze

result = analyze("https://github.com", doc_type="terms")
print(result.to_dict(report="detailed"))   # the same JSON the CLI prints
```

**HTTP API.** `clause serve` (install with
`uv tool install "clause[server] @ git+https://github.com/HappyHackingSpace/clause"`) serves `/v1/analyze`,
`/v1/ask`, `/v1/find` and an SVG grade badge for your own status page. It only fetches public addresses
and rate-limits uncached analyses. See [HTTP API](docs/api.md#http-api).

**AI assistants.** `clause mcp` lets Claude and other MCP clients check a site's policy while answering you:

```bash
claude mcp add clause -e OPENAI_API_KEY=your-key -- \
  uvx --from "clause[mcp] @ git+https://github.com/HappyHackingSpace/clause" clause mcp
```

**Browser extension.** [`extension/`](extension/README.md) shows the grade and the weakest points, with
quotes, for the site you are on (Chrome, Edge, Brave, Firefox). It talks to `clause serve`, or runs the same
prompts and checks in the browser with your own endpoint.

## How Clause compares

| | Clause | [ToS;DR](https://tosdr.org) | AI summary extensions¹ | Policy scanners² |
|---|---|---|---|---|
| Any site, on demand | Yes | Only reviewed services | Yes | Yes |
| Quotes checked against the document | Yes, unbacked findings are dropped | Human-curated | Not checked | No |
| Published grading formula | Yes (ToS;DR's) | Yes | No | No |
| Accuracy you can measure yourself | Yes, on LexGLUE UNFAIR-ToS, OPP-115 and PrivacyQA | Human-reviewed | No | No |
| Privacy policies and terms | Both | Both | Mostly both | Privacy only |
| Data practices: what data, why, who gets it | Yes, each with its quote, drawn as a flow diagram | No | No | No |
| Change tracking with clause-level alerts | Yes, only when the text itself changed (Atom feed, webhook) | Partial | No | Paid monitoring |
| Regulation checklists | GDPR, CCPA/CPRA, LGPD, DPDP | No | No | Partial |
| App store label vs policy | Yes (App Store, Google Play) | No | No | No |
| Local model, no vendor backend | Yes | n/a | Rarely | No |
| CLI, library, HTTP API, MCP | All four | API | No | No |
| Open source | MIT | Yes | Rarely | No |

¹ Such as Tosly, T&C Clarity and Clear Terms. ² Such as SitePrivacyScore and Zenovay. As of December 2026,
from their public pages.

## Good to know

- **What leaves your machine.** Clause fetches the site's pages and sends the document text to the model
  you configure. There is no Clause backend and no telemetry; `--tosdr` sends only the domain to ToS;DR.
- **Cost.** The CLI caches results by a hash of the text and the analysis settings, so rerunning an
  unchanged document with the same model costs no model calls; library callers get the same by passing an
  `AnalysisCache`. A typical policy takes a handful of model calls.
- **Models.** Small local models (3B) score harshly and miss clauses; use a mid-size model for grades you
  rely on.
- **Not legal advice.** Clause is decision support. Read the quoted passages, and ask a lawyer when it
  matters.

Stuck? See [troubleshooting](https://happyhackingspace.github.io/clause/user-guide/#troubleshooting).

## Documentation

- [User guide](https://happyhackingspace.github.io/clause/user-guide/): installing, configuring, reading a report
- [API reference](https://happyhackingspace.github.io/clause/api/): every command, option, output field and endpoint
- [Changelog](docs/changelog.md)

## Contributing

Bug reports, discovery misses, new clauses and translations are all welcome. Start with
[CONTRIBUTING.md](CONTRIBUTING.md): setup, tests, how the pipeline fits together, and where things live.

Clause is part of [Happy Hacking Space](https://github.com/HappyHackingSpace), a community working on
security, AI and open source tools. Questions go to
[GitHub issues](https://github.com/HappyHackingSpace/clause/issues) or
[Discord](https://discord.gg/happyhackingspace).

## License

[MIT](LICENSE). ToS;DR data is CC BY-SA 3.0 and attributed wherever it appears.
