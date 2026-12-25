---
hide:
  - navigation
---

# Clause

![Clause: read the fine print before you agree. An example report grades a fictional service's terms D and lists forced arbitration, AI training on your content, and data deletion, each with the quote it rests on.](assets/banner-light.svg#only-light)
![Clause: read the fine print before you agree. An example report grades a fictional service's terms D and lists forced arbitration, AI training on your content, and data deletion, each with the quote it rests on.](assets/banner-dark.svg#only-dark)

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
| **Grade** | A to E on [ToS;DR's published rules](https://docs.tosdr.org/phoenix/how-are-classifications-calculated), from ten weighted categories for [privacy policies](api.md#privacy-categories-weights) and for [terms](api.md#terms-of-service-categories-weights). Categories the text never mentions are left out, not counted against it. |
| **Named clauses** | Privacy: selling data, ads targeting, AI training, data brokers, biometrics, precise location, keeping data forever, and the good ones (no sale, deletion, breach notice). Terms: forced arbitration, class-action waivers, changes without notice, termination without reason, broad content licenses, auto-renewal, no refunds, and more, covering all eight [CLAUDETTE](https://arxiv.org/abs/1805.01217) unfair-clause categories. |
| **Proof** | Every finding carries a verbatim quote, matched against the document. Invented or paraphrased quotes are dropped and counted, so you see how much the model made up. |
| **Data practices** | `--flows` lists what the privacy policy says it collects, what for, and who receives it, by name when the policy names them, each with its sentence. The HTML report draws it as a flow diagram, data to purposes to recipients, with ad and data-sale flows in red, above a table of the quotes. |
| **Laws** | Checklists for GDPR (14 items), CCPA/CPRA (15), and on request Brazil's LGPD and India's DPDP. |
| **The site itself** | Trackers on the homepage the policy never names, and whether the site declares that it honors Global Privacy Control. |
| **Apps** | An App Store or Google Play privacy label next to the app's own policy: `clause app <link> --check` flags where the policy admits to selling data, sharing a kind of data with advertisers, or collecting sensitive data that the label leaves out. |
| **Changes** | Each run is compared with the last one, down to "Now: Trains AI on your content" or, with `--flows`, "Now: Location shared with advertisers and ad networks". `clause watch` turns that into an Atom feed or webhook; `clause history` replays years of Wayback Machine captures. |
| **Your language** | `clause ask` answers in the language you ask in, and `--lang` translates a report's findings. Quotes stay in the document's own language, so they are still checked. |

![Example of the --flows diagram for a fictional app: kinds of data on the left, what they are used for in the middle, who receives them on the right. Location and browsing data flow into advertising and on to advertisers and data buyers, drawn in red.](assets/flows-light.svg#only-light)
![Example of the --flows diagram for a fictional app: kinds of data on the left, what they are used for in the middle, who receives them on the right. Location and browsing data flow into advertising and on to advertisers and data buyers, drawn in red.](assets/flows-dark.svg#only-dark)

## Where to go next

<div class="grid cards" markdown>

- **[User guide](user-guide.md)**

    Install, configure a model, every command and option, tips and troubleshooting.

- **[API reference](api.md)**

    The library, the report fields, the HTTP API, the MCP server, and the browser extension.

- **[Contributing](contributing.md)**

    Set up a clone, run the checks CI runs, and see how the pipeline fits together.

- **[Changelog](changelog.md)**

    What changed, release by release.

</div>

Clause gives information, not legal advice. It is
[MIT licensed](https://github.com/HappyHackingSpace/clause/blob/main/LICENSE) and made by
[Happy Hacking Space](https://github.com/HappyHackingSpace). Report bugs on
[GitHub Issues](https://github.com/HappyHackingSpace/clause/issues) or talk to us on
[Discord](https://discord.gg/happyhackingspace).
