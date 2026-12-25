# API Reference

The analyzer is an importable Python library with a thin `clause` command-line interface on top.
Both analyze a site's **privacy policy**, its **terms of service**, or both, and return the same JSON.

## 📋 Table of Contents

- [Library](#library)
- [Command](#command)
- [Options](#options)
- [Output Schemas](#output-schemas)
- [Privacy Categories & Weights](#privacy-categories-weights)
- [Terms of Service Categories & Weights](#terms-of-service-categories-weights)
- [Letter Grade](#letter-grade)
- [Evidence Verification](#evidence-verification)
- [Caching](#caching)
- [Change Tracking](#change-tracking)
- [Named Clauses](#named-clauses)
- [GDPR Disclosure Checklist](#gdpr-disclosure-checklist), [CCPA/CPRA](#ccpacpra-checklist), [LGPD](#lgpd-checklist) and [DPDP](#dpdp-checklist)
- [Open Terms Archive](#open-terms-archive)
- [ToS;DR Cross-check](#tosdr-cross-check)
- [Benchmark](#benchmark)
- [Watching for changes](#watching-for-changes)
- [Comparing sites](#comparing-sites)
- [Finding a site's documents](#finding-a-sites-documents)
- [Asking a question](#asking-a-question)
- [MCP Server](#mcp-server)
- [HTTP API](#http-api)
- [Browser Extension](#browser-extension)
- [Environment Variables](#environment-variables)
- [Exit Codes](#exit-codes)
- [Examples](#examples)

## Library

```python
from clause import AnalysisCache, AnalyzerError, analyze

try:
    with AnalysisCache() as cache:  # optional; omit for no on-disk side effects
        result = analyze("https://example.com", doc_type="terms", cache=cache)
except AnalyzerError as exc:
    print(exc.to_dict())  # {"status": "error", "reason": ..., "url": ..., "resolved_url": ...}
else:
    print(result.grade, result.overall_score, result.top_risks)
    print(result.to_dict(report="detailed"))
```

`analyze(url, *, doc_type="privacy", model=None, chunk_size=10000, chunk_overlap=350, max_chunks=30,
fetch_method="auto", discover=True, max_workers=5, on_progress=None, cache=None, source="site",
laws=("gdpr", "ccpa"), language=None, flows=False)` returns an
`AnalysisResult`. It raises `FetchError` (`fetch_failed`; `not_found` when a site's homepage links no such
document, rather than grading the homepage; or `not_in_ota` with `source="ota"`) or `AnalysisError` (`no_chunks`,
`no_valid_scores`, or `reply_limit` when every reply hit `CLAUSE_MAX_REPLY_TOKENS`), both subclasses of
`AnalyzerError`, and `ValueError` for an unknown `doc_type`, `source`, or law, or a `language` that is not
a known language.

`language` (a code or a name: `"tr"`, `"Turkish"`, `"Türkçe"`, `"pt-BR"`) translates the rationales, red
flags and recommendations with one more model call after scoring, and adds
`translation: {"language": "tr", "status": "translated" | "failed"}`. Quotes are never translated.
`clause.prompts.normalize_language` resolves a code or name to the code, or raises `ValueError`.

`flows=True` extracts a privacy policy's data practices while the chunks are scored, with one more model call
per 10,000 characters (at most 16, run `max_workers` at a time), and adds `data_flows` to the detailed report:

```json
{"status": "ok", "verified": 1, "rejected": 0, "unclear": 0, "failed_parts": 0, "cut_parts": 0, "truncated": false,
 "practices": [{"data": ["location"], "purposes": ["advertising"], "recipients": ["advertisers"],
                "named": ["Acme Ads"], "quote": "We share your precise location with Acme Ads ..."}]}
```

The keys come from fixed lists adapted from OPP-115, `clause.flows.DATA`, `PURPOSES` and `RECIPIENTS`, which
map each key to a label. Empty `recipients` means the data stays with the service. A practice is kept only when
its quote is found in the policy (`rejected` counts the others), and a company in `named` only when its name
appears in the policy. `unclear` counts practices left out because the model listed nearly every key in the
prompt's order, which small models do instead of reading the sentence. `status` is `failed` when no reply was usable, and `failed_parts` counts the parts of a
long policy without one; a failed extraction never fails the analysis. A reply cut off at the output token
limit (small models sometimes repeat one entry until they hit it) still gives the practices completed before
the cut; `cut_parts` counts such replies, which are not cached. `truncated` says the policy was longer
than the parts read. Terms of service get no `data_flows`. The HTML report (`--html`) draws the practices as
a static SVG flow diagram (kinds of data, to purposes, to recipients, band width by number of practices, flows
into advertising or to advertisers and data buyers in the alert color), followed by the table of quotes.

Building blocks: `resolve_document_url(url, doc_type)`, `resolve_privacy_url(url)`,
`fetch_policy_text(url, prefer="auto")`, `split_text_into_chunks(text)`,
`analyze_chunk_json(chunk, model, doc_type)` (returns `None` for an unusable reply and raises
`ReplyTruncatedError` when the reply hit `CLAUSE_MAX_REPLY_TOKENS`), `aggregate_chunk_results(results, weights)`,
`content_hash(text)`, `SCORING_WEIGHTS`, `TERMS_SCORING_WEIGHTS`, `DOC_TYPES`.

## Command

```bash
uv run clause [OPTIONS] [URL]
# or
python -m clause [OPTIONS] [URL]
```

`URL` is a site homepage or a direct policy / terms URL. It is prompted for (on stderr) when omitted.

## Options

- `--doc-type {privacy|terms|both}` (default: `privacy`)
  Which document to analyze. `both` analyzes each and prints a combined report.
- `--model TEXT`
  LLM model (defaults to `OPENAI_MODEL` or `gpt-4o`). Names starting with `gemini` use Google Gemini.
- `--chunk-size INT` (default: `10000`), `--chunk-overlap INT` (default: `350`)
  Character-based chunking.
- `--max-chunks INT` (default: `30`)
  Hard cap for analyzed chunks; remaining tail chunks are merged.
- `--report {summary|detailed|full}` (default: `summary`)
  Output verbosity level.
- `--fetch {auto|http|selenium}` (default: `auto`)
  Extraction method. `auto` tries HTTP first and falls back to Selenium.
- `--source {site|ota|auto}` (default: `site`)
  Where the document text comes from: the site itself, [Open Terms Archive](#open-terms-archive), or
  Open Terms Archive with the site as fallback.
- `--no-discover`
  Analyze the given URL as-is (skip auto-discovery).
- `--no-cache`, `--cache-dir DIR`
  Disable the on-disk cache, or move it. Without the cache there is no change tracking.
- `--law gdpr|ccpa|lgpd|dpdp|none`
  Privacy notice checklists to report; repeat for several. Replaces the default `gdpr` and `ccpa`; `none`
  reports none and cannot be combined with a law.
- `--lang LANGUAGE`
  Translate the rationales, red flags and recommendations (`Turkish`, `pt-BR`) with one more model call.
  Quotes, clause names and category labels are not translated. A code or name from the Unicode CLDR
  data (`tr`, `Turkish`, `Türkçe`), with an optional region (`pt-BR`); nothing else reaches the prompt.
  Needs `--report detailed` or `full`, or `--html`.
- `--flows`
  Add `data_flows`, the privacy policy's data practices (see [the library](#library)). Needs
  `--report detailed` or `full`, or `--html`; refused with `--doc-type terms`.
- `--tosdr`
  Add the site's ToS;DR community grade (sends only the domain to `api.tosdr.org`).
- `--json`
  Print only the JSON report (no progress or performance output).
- `--html FILE`
  Also write a self-contained HTML report at the `detailed` level: named clauses, categories weakest
  first, red flags, GDPR coverage, and each quote linked to its passage in the document. The page has no
  scripts and loads nothing from the network, so it can be attached or mailed as is.

## Output Schemas

The CLI prints **JSON** to stdout.

### `summary`

```json
{
  "status": "ok",
  "doc_type": "privacy",
  "url": "https://example.com",
  "resolved_url": "https://example.com/privacy",
  "content_sha256": "3f1c…",
  "cached": false,
  "model": "gpt-4o",
  "chunks": 3,
  "valid_chunks": 3,
  "overall_score": 72.4,
  "grade": "C",
  "confidence": 0.9,
  "top_strengths": [["user_rights_and_redress", 8.7], ["security_and_breach", 8.2], ["transparency_and_notice", 7.9]],
  "top_risks": [["cross_border_transfers", 3.1], ["retention_and_deletion", 4.0], ["secondary_use_and_limits", 5.2]],
  "red_flags_count": 2,
  "reading": { "words": 4512, "minutes": 19 },
  "clauses": [{ "label": "Shares data for targeted ads", "polarity": "bad" }],
  "disclosure_coverage": 0.71,
  "changes": { "changed": false, "since": "2026-12-01T10:00:00+00:00" }
}
```

`disclosure_coverage` and `ccpa_disclosure_coverage` appear for privacy policies only. `changes` appears once the document has been
seen before (see [Change Tracking](#change-tracking)); in `summary` it omits the sentence lists.

`content_sha256` hashes the normalized document text, so it changes exactly when the policy text does.

### `detailed`

Adds:

- `category_scores`: `{ [category]: { "score": 0–10 | null, "class": "good" | "neutral" | "bad" | "blocker" | "not_addressed", "weight": number, "rationale": string, "evidence": string[] } }`.
  A category the document never addresses has `score: null` and class `not_addressed`; it is left out of
  `overall_score`, `top_strengths`, `top_risks`, and the grade.
- `red_flags`: `string[]`
- `recommendations`: `string[]`
- `clauses`: `[{ "key": string, "label": string, "polarity": "good" | "neutral" | "bad" | "blocker", "evidence": string, "law": string | null }]`, worst first (see [Named Clauses](#named-clauses))
- `evidence_check`: `{ "verified": int, "rejected": int, "rubric_echoes": int }`
- `disclosures` (privacy only): `{ [item]: { "status": "found" | "not_found", "reference": "GDPR Art. …", "evidence": string[] | null } }`
- `disclosure_coverage` (privacy only): share of checklist items found, 0 to 1
- `reading`: `{ "words": int, "minutes": int }`, the document's length and the whole minutes it takes to
  read at 238 words per minute (the average adult reading speed for non-fiction). Words are split on
  whitespace, so languages written without spaces between words count low.
- `ccpa_disclosures`, `ccpa_disclosure_coverage` (privacy only): the same for the [CCPA/CPRA checklist](#ccpacpra-checklist)
- `lgpd_disclosures`, `lgpd_disclosure_coverage` (privacy only, with `laws` including `"lgpd"`): the same for the
  [LGPD checklist](#lgpd-checklist).
- `dpdp_disclosures`, `dpdp_disclosure_coverage` (privacy only, with `laws` including `"dpdp"`): the same for the
  [DPDP checklist](#dpdp-checklist). Each checklist field appears only for the chosen laws.
- `third_parties` (privacy only, absent when the homepage cannot be fetched): `{ "checked_url": string, "services": [{ "name": string, "hosts": string[], "named_in_policy": bool }], "not_named": string[], "unrecognized_hosts": string[], "note": string }`. The summary report carries `third_parties_not_named`.
- `gpc` (privacy only): `{ "declared": bool, "checked_url": string, "mentioned_in_policy": bool }`. `declared` is
  true only when `/.well-known/gpc.json` holds `{"gpc": true}`; the file is optional, so `false` does not
  prove the site ignores [Global Privacy Control](https://globalprivacycontrol.org).

### `full`

Like `detailed`, but `chunks` holds the per-chunk model outputs (with `verified_evidence` and
`rejected_evidence`) instead of the chunk count.

### `--doc-type both`

```json
{
  "status": "ok | partial | error",
  "url": "https://example.com",
  "documents": {
    "privacy": { "...": "one report as above, or an error payload" },
    "terms": { "...": "..." }
  }
}
```

## Privacy Categories & Weights

Each category is scored **0–10** per chunk; scores are averaged and weighted into the **0–100 overall score**.

| Category | Weight | What is assessed |
|---|---|---|
| `lawful_basis_and_purpose` | 12 | Purposes and justifications; purpose limitation; consent clarity |
| `collection_and_minimization` | 10 | Specificity and necessity of the data collected |
| `secondary_use_and_limits` | 8 | Limits on further use; no vague blanket purposes |
| `retention_and_deletion` | 8 | Concrete periods or criteria; deletion |
| `third_parties_and_processors` | 12 | Recipients, purposes, controller/processor roles |
| `cross_border_transfers` | 8 | Destinations and safeguards |
| `user_rights_and_redress` | 14 | How to exercise rights, timelines, contacts, escalation |
| `security_and_breach` | 12 | Measures, breach handling, security/DPO contact |
| `transparency_and_notice` | 8 | Plain language, structure, change notices |
| `sensitive_children_ads_profiling` | 8 | Sensitive and children's data, ads/selling, profiling |

## Terms of Service Categories & Weights

Drawn from the CLAUDETTE unfair-clause categories, ToS;DR topics, and the EU Unfair Contract Terms
Directive (93/13/EEC). Higher scores are fairer to the user. Categories the excerpt does not address are
returned as `null` and excluded from averages.

| Category | Weight | What is assessed |
|---|---|---|
| `changes_and_notice` | 12 | Unilateral changes, advance notice, right to exit |
| `termination_and_suspension` | 10 | Termination without reason or notice; data export and refunds |
| `dispute_resolution` | 14 | Mandatory arbitration, class-action and jury waivers, opt-outs |
| `jurisdiction_and_governing_law` | 6 | Distant forum or law overriding local consumer protection |
| `liability_and_indemnity` | 12 | Blanket liability exclusions; one-sided indemnification |
| `content_ownership_and_license` | 12 | Ownership, license scope, moral rights, AI training |
| `content_moderation_and_removal` | 8 | Removal without reason, notice, or appeal |
| `billing_renewal_and_refunds` | 10 | Auto-renewal, cancellation, price changes, refunds |
| `consent_and_contract_formation` | 6 | Consent by mere use; terms incorporated by reference |
| `clarity_and_readability` | 10 | Plain language, structure, summaries |

## Letter Grade

Each addressed category becomes one point: **good** (score ≥ 7), **neutral** (≥ 4), **bad** (≥ 2), or
**blocker** (< 2). The grade follows
[ToS;DR's rating rules](https://docs.tosdr.org/phoenix/how-are-classifications-calculated):
with `balance = goods − bads − 3 × blockers`, the first match wins:
**E** (balance ≤ −10 or blockers > goods), **D** (blockers ≥ 3 or bads > goods), **C** (balance < 5),
**B** (bads remain), **A** (no bads or blockers). With no addressed categories the grade is `N/A`.

## Evidence Verification

The model is asked for one verbatim supporting quote per category. Each quote is matched against the
document text, after normalizing case, whitespace, curly quotes, dashes, list bullets, and
`...` gaps (fragments must appear in order; quotes under 12 characters are rejected). Only verified
quotes reach `category_scores[*].evidence`; the rest are counted in `evidence_check.rejected`.

Small models often copy the rubric's own examples back as findings. Red flags and notes that appear
verbatim in the rubric are dropped and counted in `evidence_check.rubric_echoes`, unless the same reply
scored one of the categories that rubric line is about as bad or blocker and backed it with a verified
quote: then the document really has the problem and the finding stays.

Policy text is placed inside `<excerpt>` tags and treated as untrusted data; tag lookalikes in the text
are neutralized so a page cannot end the data block early and inject instructions.

## Caching

Per-chunk LLM results are cached by `content_sha256` plus doc type, model, prompt version, and chunking
parameters. An unchanged policy is not re-sent to the model; a changed policy or prompt misses the cache
automatically. Only complete runs are cached, and the cache stores the model's raw replies: quote
verification runs again on every read, so verifier fixes also apply to cached policies. Discovered document URLs are remembered for 30 days and
rediscovered if they stop working. The cache is JSON (not pickle) in `$CLAUSE_CACHE_DIR`, else
`$XDG_CACHE_HOME/clause`, else `~/.cache/clause`. The library only
caches when you pass an `AnalysisCache`; the CLI caches by default.

## Change Tracking

With the cache on, each run stores the analyzed text per document URL. The next run reports whether the
text changed since then, and if it did, which sentences were added or removed (up to 50 each; the counts
are exact) along with the previous score and grade:

```json
"changes": {
  "changed": true,
  "since": "2026-12-01T10:00:00+00:00",
  "previous_sha256": "9a0b…",
  "previous_overall_score": 74.0,
  "previous_grade": "B",
  "minor": false,
  "added_count": 2,
  "removed_count": 1,
  "added": ["We may use your content to train our models."],
  "removed": ["We do not use your content to train our models."]
}
```

The first run for a document has no `changes` key; an unchanged document reports
`{"changed": false, "since": …}`. `minor` is true when no sentence changed except date lines,
such as "Last updated: March 1, 2026" or "Effective date: …". Sentences that differ only in case, quote
style, dashes or spacing count as unchanged, so a site switching to curly quotes is minor too. A date inside any other sentence (a
retention deadline, the day a new practice starts) always counts as a real change.

A changed document also reports `clauses_added`, the [named clauses](#named-clauses) found now but not
in the previous version (`key`, `label`, `polarity` and the verified `evidence`), and `clauses_removed`,
those found before but not now (`key`, `label`, `polarity`). Both stay in the `summary` level. Only
clauses both runs could report are compared, so a clause added to the catalog in a later release is not
reported as new, and when the model differs from the previous run neither field appears. Each change must
also show in the text, since a model can miss a quote in one run and find it in the next: a clause counts as
added only when its quote is new text, absent from the previous version, and as removed only when the quote
that backed it is gone. A change the text does not support is left out rather than reported.

With `flows=True` (`--flows`) both runs also record which kinds of data go to which kinds of recipient, and a
changed document reports `flows_added` (`data`, `recipient`, `label` such as "Location shared with advertisers
and ad networks", and the `evidence` quote) and `flows_removed` (`data`, `recipient`, `label`). These are
grounded in the text rather than in two model readings: a route counts as added only when its quote is new
text, absent from the previous version, and as removed only when none of the quotes that backed it remains.
Data the service keeps in-house is not a route. Both runs need a complete extraction (no failed or cut-off
part, not truncated) by the same model; otherwise neither field appears. A first `--flows` run on an
unchanged document records its routes for the next change.
Versions stored before clause tracking have no clause list, so the first change after upgrading reports
neither field.

## Named Clauses

Scores say how good a document is; clauses say what it contains. The model reports a verbatim quote for
each listed practice the excerpt states, and a clause is reported only when its quote is verified, so a
missing clause means it was not seen, not that the document rules it out. Clauses do not change the score
or grade.

A verified quote that denies the practice it is offered for ("We do not sell your personal information" as
evidence for `sells_personal_data`) is dropped: for the clauses that assert a practice (selling, ad sharing,
AI training, buying data, biometrics, precise location, ID checks), a quote whose verbs for that practice are
all negated within their part of the sentence is not evidence. Clauses worded as negations (`no_refunds`,
`changes_without_notice`, `bans_ad_blockers`) are not filtered. `clause.clauses.denies(key, quote)` gives
the decision.

| Privacy policy | Polarity | Terms of service | Polarity |
|---|---|---|---|
| `sells_personal_data` | blocker | `trains_ai_on_user_content` | bad |
| `shares_for_targeted_ads` | bad | `binding_arbitration` | bad |
| `trains_ai_on_user_data` | bad | `class_action_waiver` | bad |
| `buys_data_from_third_parties` | bad | `changes_without_notice` | bad |
| `collects_biometric_data` | bad | `terminate_without_reason` | bad |
| `collects_precise_location` | bad | `broad_content_license` | bad |
| `keeps_data_indefinitely` | bad | `auto_renewal` | neutral |
| `requires_id_or_face_scan` | bad | `no_refunds` | bad |
| `does_not_sell_data` | good | `user_keeps_ownership` | good |
| `account_and_data_deletion` | good | `notice_before_changes` | good |
| `breach_notification` | good | `limits_liability` | bad |
| | | `removes_content_without_reason` | bad |
| | | `distant_court` | bad |
| | | `foreign_governing_law` | neutral |
| | | `agreement_by_use` | neutral |
| | | `bans_ad_blockers` | bad |

The terms clauses cover all eight unfair-clause categories of CLAUDETTE (the LexGLUE UNFAIR-ToS labels):
arbitration, unilateral change, content removal, jurisdiction, choice of law, limitation of liability,
unilateral termination, and contract by using.

Each clause also carries `law`, the provision it touches, where there is a clear one. For privacy
policies that is a GDPR article or a CCPA section (for example `sells_personal_data`: Civ. Code §
1798.120, the right to opt out of sale; `keeps_data_indefinitely`: GDPR Art. 5(1)(e), storage
limitation). For terms it is the point of the EU Unfair Terms Directive 93/13/EEC Annex that lists the
clause as possibly unfair: 1(q) for `binding_arbitration`, `class_action_waiver` and `distant_court`, 1(b) for
`limits_liability`, 1(j) for `changes_without_notice`, 1(g) for `terminate_without_reason`, and 1(h)
for `auto_renewal`. The Annex is
an indicative list, so a listed clause may be unfair, depending on the contract and country. Clauses with
no single obvious provision, such as AI training, have `law: null`. The full mapping is `CLAUSE_LAW` in
`clauses.py`; it is a pointer for readers, not legal advice.

## GDPR Disclosure Checklist

For privacy policies the model also reports a verbatim quote for each information item that GDPR
Articles 13 and 14 require (controller identity, DPO contact, purposes and legal basis, legitimate
interests, recipients, international transfers, retention period, data subject rights, withdrawing
consent, complaint to a supervisory authority, whether data is required, automated decision-making,
categories of data, and source of data). An item counts as `found` only when its quote is verified
against the text. This is a checklist of what the policy says, not legal advice.

### CCPA/CPRA Checklist

The same check for the contents California requires of a privacy policy (Cal. Code Regs. tit. 11,
§ 7011, and Civil Code §§ 1798.100, .120, .125), reported as `ccpa_disclosures` with keys prefixed
`ccpa_`: categories collected, sources, purposes, third-party recipients, sale or sharing, sensitive
information and the right to limit it, minors under 16, the rights to know, delete, and correct, the right
to opt out, non-discrimination, request methods and verification, authorized agents, opt-out preference
signals, retention, and the last-updated date. Whether the CCPA applies to a business depends on its size
and activities, which the analyzer cannot know.

### LGPD Checklist

Brazil's Lei Geral de Proteção de Dados (Lei 13.709/2018), opt-in. The chosen laws replace the default
pair, so all three are `--law gdpr --law ccpa --law lgpd` on the command line,
`laws=("gdpr", "ccpa", "lgpd")` in the library, and `law=gdpr&law=ccpa&law=lgpd` in the API. Reported as `lgpd_disclosures` with keys
prefixed `lgpd_`: the information Art. 9 says the data subject must be given (purpose, how and for how
long data is processed, the controller's identity and contact, shared use and its purpose, the processing
agents' responsibilities, and the Art. 18 rights) and the data protection officer's identity and contact
(Art. 41 §1). Small processing agents can be exempt from appointing that officer (ANPD Resolution
CD/ANPD 2/2022), so `not_found` there is not necessarily a gap. Checklists are opt-in beyond GDPR and CCPA because each item adds a line to every chunk's
prompt and possibly a quote to its reply.

### DPDP Checklist

India's Digital Personal Data Protection Act, 2023, opt-in with `--law dpdp` (`laws=("dpdp",)`,
`law=dpdp`). Reported as `dpdp_disclosures` with keys prefixed `dpdp_`: an itemised description of the
personal data and the specified purpose (s. 5(1)(i), with the minimum contents in Rule 3 of the DPDP Rules,
2025), how to withdraw consent (s. 6(4)), grievance redressal (s. 13), how to complain to the Data
Protection Board (s. 5(1)(iii)), how to exercise the rights in ss. 11-14 (Rule 3(c)(ii)), and the business contact of the data protection
officer or another person who answers questions (s. 8(9)). Section 5 governs the notice given with a
consent request, which may be separate from the published policy, so `not_found` is a prompt to check that
notice too. Most of the Act's obligations apply from May 2027.

## Open Terms Archive

With `--source ota` or `--source auto`, the document text comes from
[Open Terms Archive](https://opentermsarchive.org) (OTA) instead of the site. OTA records the terms of
over 400 services with a declared page section, so its text has no navigation or cookie banners, and it
works for sites that block scrapers. The site's registrable domain is matched against the declared URLs
of the `contrib`, `pga`, and `genai-contrib` collections, in that order; a domain with several services
uses the one named like the domain, or none if that is ambiguous. The report then has a `source` field:

```json
"source": {"name": "Open Terms Archive", "collection": "contrib", "service": "GitHub",
           "terms_type": "Privacy Policy", "declared_url": "https://docs.github.com/...",
           "version_url": "https://github.com/OpenTermsArchive/contrib-versions/blob/main/GitHub/Privacy%20Policy.md",
           "history_url": "https://github.com/OpenTermsArchive/contrib-versions/commits/main/GitHub/Privacy%20Policy.md",
           "attribution": "Open Terms Archive, Open Data Commons Attribution License (ODC-By 1.0)"}
```

OTA data is licensed under ODC-By 1.0: keep the attribution when you republish results. The declarations
index (a few hundred KB per collection) is downloaded from GitHub on first use and refreshed daily.

## ToS;DR Cross-check

`--tosdr` (CLI) or `tosdr=true` (API) adds the site's grade from the community-run
[ToS;DR](https://tosdr.org) project as a second opinion:

```json
"tosdr": {
  "service": "TikTok",
  "service_id": 1448,
  "grade": "E",
  "comprehensively_reviewed": true,
  "url": "https://tosdr.org/en/service/…",
  "attribution": "ToS;DR, CC BY-SA 3.0"
}
```

`grade` is `null` when ToS;DR has not graded the service; `tosdr` is `null` when the site is unknown,
and `{"error": "ToS;DR is unavailable (HTTP 429)", "attribution": …}` when ToS;DR could not be asked
(network error, rate limit, or invalid response).

### Stale ToS;DR points

`clause tosdr-audit SITE` checks each approved ToS;DR point of the site's service against the live document,
with the same quote verifier the analyzer uses, and lists the points whose quote is no longer there:

```bash
uv run clause tosdr-audit duckduckgo.com          # JSON: checked, current, stale, unchecked
uv run clause tosdr-audit duckduckgo.com --csv    # stale points only, for curators
```

Each stale point has `point_id`, `title`, `classification`, `document_url`, `quote`, and `edit_url` (the
point on edit.tosdr.org). Points without a document or quote, or with a quote under 12 characters (too
short to verify), are listed under `unchecked` with a `reason`. A quote that is not found can also mean the page's text was not fully extracted or was
reformatted (a date written differently, for example), so each one needs a human look. No model is
used; requests are paced to ToS;DR's limit of five per five seconds. The report also lists `case_ids`,
the cases the service already has points for. ToS;DR's API lists approved points only, so a case that
someone has proposed but that is not yet approved can still be suggested.

`--suggest` also analyzes the site's privacy policy and terms (this uses the model; the cache makes
reruns free) and adds `suggestions`: ToS;DR cases that a verified named clause supports but the service
has no point for yet, each with `case_id`, `case_url`, `clause`, `label`, `document_url`, and the
verified `quote`, ready for a curator to review and file. Only clauses with a clear ToS;DR counterpart
are mapped (`TOSDR_CASES` in `tosdr_audit.py`).

## Benchmark

`clause bench` measures how often the analyzer agrees with ToS;DR's human-reviewed grades:

```bash
uv run clause bench benchmarks/tosdr_sites.txt              # privacy policy + terms, merged
uv run clause bench benchmarks/tosdr_sites.txt --doc-type terms --json
```

For each listed site it looks up ToS;DR first and analyzes only sites ToS;DR marks as comprehensively
reviewed, so the others cost no LLM calls. With the default `--doc-type both`, the category classes of
the privacy policy and the terms are merged into one service grade with the [same rules](#letter-grade),
because ToS;DR grades the whole service. The result reports exact agreement, agreement within one
grade, mean error in grade steps, and a confusion table (`{tosdr_grade: {our_grade: count}}`). Sites where
one of the documents could not be analyzed are reported as `partial` and left out of the metrics.
ToS;DR queries are spaced by `--pause` seconds (default 2) and retried with backoff when rate-limited.
Results are cached like any other run, so re-running after a model or prompt change only re-analyzes
what changed.

### Clause detection on UNFAIR-ToS

`clause eval` scores the terms clauses on [LexGLUE UNFAIR-ToS](https://huggingface.co/datasets/coastalcph/lex_glue),
1,607 test sentences from online terms of service, each labeled with the [CLAUDETTE](http://claudette.eui.eu)
unfair-clause categories it contains:

```bash
uv run clause eval --progress eval.jsonl                 # test split, all sentences
uv run clause eval --limit 200 --model gpt-4o-mini --json
```

The dataset text is tokenized ("services , you ( or our ..."), so it is joined back to how it reads on a
page before scoring; a model that quotes the page text correctly would otherwise fail the quote check.
Sentences go to the model in groups of `--group-size` (default 20) through the same terms prompt and
quote check as a real analysis. Each verified clause quote labels the sentences it overlaps with its
category (`CLAUSE_LABEL` in `unfair_eval.py`; both change clauses count as "Unilateral change", because
CLAUDETTE labels every such clause). The result has precision, recall, F1 and support per category,
`micro_f1`, `macro_f1` (averaged over the `macro_labels` categories that have a gold sentence or a
prediction in the sample, since F1 is undefined for the others), `verified_quotes`, `rejected_quotes`
(quotes not found in the text: invented, cut too short to prove anything, or broken by tokenization the
cleanup missed), and `failed_groups`. With `--progress`, every finished group is written to that JSON
lines file and reused when the command is run again, so an interrupted run resumes without paying
twice. A stored group is reused only for the same model and the same sentences, so another split,
`--limit` or `--group-size` starts afresh, and failed groups are retried.

The LexGLUE paper's UNFAIR-ToS scores add a ninth "no unfair term" class, so they are not directly
comparable with these. The dataset
is downloaded from the Hugging Face datasets server on the first run and kept in the cache directory; it is
not bundled.

### Data practices on OPP-115

`clause eval-flows` scores the [data-practice extraction](#library) (`--flows`) on
[OPP-115](https://usableprivacy.org/data), 115 website privacy policies whose collection and sharing
practices three annotators labeled with the kind of data, the purpose and the third party:

```bash
uv run clause eval-flows --limit 20 --model gpt-4o-mini
uv run clause eval-flows --json > opp115.json             # all 115 policies
```

Each policy goes through the same extraction, quote check and cut-off salvage as an analysis. Scores are per
policy, in three tasks: `collected` (kinds of data the policy says it collects or shares, since data it shares
it also holds), `shared` (kinds it says it shares with any third party) and `purposes`, each with precision, recall, F1 and support per label,
`micro_f1` and `macro_f1` as in `clause eval`. A label is gold for a policy when at least two of the three
annotators marked it, from the consolidated annotations at overlap 0.75; "Does Not" annotations count for
nothing. Only labels with a counterpart are scored: OPP-115's contact, personal identifier, device (cookies,
IP addresses and device IDs, computer information), online activity, location, financial, health and
demographic data, and its service, security, analytics, personalization, advertising, marketing and legal
purposes (`DATA_TYPES` and `PURPOSES` in `flows_eval.py`). OPP-115 does not tell advertisers from other third
parties, so recipients are scored only as shared or not. The result also has `verified_practices`,
`rejected_practices`, `failed_policies` (no usable reply; scored as predicting nothing) and
`incomplete_policies` (read only in part: a failed or cut-off part, or longer than the parts read, so some
misses may be gaps). Replies are cached
per policy part like an analysis's, so an interrupted run resumes without paying twice.

Published OPP-115 results label segments, not whole policies, so they are not directly comparable. The
policies date from 2015 and 2016, and the corpus is about 100 MB: it is downloaded on the first run, reduced to
the texts and labels in the cache directory, and not bundled. Its annotations are for research, teaching and
scholarship only; publications that use it must cite Wilson et al., "The Creation and Analysis of a Website
Privacy Policy Corpus", ACL 2016.

### Questions on PrivacyQA

`clause eval-ask` scores [`clause ask`](#asking-a-question) on the test split of
[PrivacyQA](https://github.com/AbhilashaRavichander/PrivacyQA_EMNLP): 400 questions that users asked about 8
mobile apps, each with the policy sentences two to six legal experts marked as relevant to the answer:

```bash
uv run clause eval-ask --limit 50 --model gpt-4o-mini
uv run clause eval-ask --progress ask.jsonl --json      # all 400 questions
```

Each question goes through the same passage selection, prompt and quote check as `clause ask`. The verified
quotes mark the policy sentences they come from, and `f1` is the sentence-level F1 against the annotator it
matches best, averaged over questions, as in the PrivacyQA paper. A "not in the policy" answer scores 1 against
an annotator who marked no sentence and 0 otherwise. The result also has `answered`, `unanswerable` (questions
no annotator could answer), `answered_unanswerable` (of those, how many still got an answer),
`rejected_quotes` and `failed_questions`. With `--progress`, every answered question is written to that JSON
lines file and reused on the next run for the same model, so an interrupted run resumes without paying twice.

The paper's models label every policy sentence, while `clause ask` quotes only the sentences its answer rests
on, so a correct answer with one quote still loses recall against an annotator who marked five. The data is MIT
licensed; it is downloaded on the first run, reduced to one copy of each policy in the cache directory, and not
bundled.

## Watching for changes

`clause watch` re-checks a list of sites (one per line, `#` comments) and reports the documents whose text
changed since its previous run:

```bash
uv run clause watch sites.txt                                   # prints {"changes": [...], "errors": [...]}
uv run clause watch sites.txt --doc-type terms --feed changes.xml --webhook https://hooks.example.com/clause
uv run clause watch sites.txt --flows --feed changes.xml        # also: "now: Location shared with advertisers ..."
```

Each change entry has `site`, `doc_type`, `document_url`, `grade`, `previous_grade`, `added_count`,
`removed_count`, up to five `added` and `removed` sentences, `clauses_added` and `clauses_removed`,
`flows_added` and `flows_removed` (empty unless `--flows`; see [Change Tracking](#change-tracking)), and
`seen_at`. The feed entry title names the clauses, as in
"example.com terms changed (grade C to D): +3 / -1 sentences; now: Trains AI on your content". The first run for a document
only records it. Changes where only a "Last updated" style line or formatting differs are skipped; `--include-minor` reports them too. `--feed` prepends entries to an Atom feed (the newest 100 are kept, with a `.json`
sidecar next to the feed); `--webhook` POSTs `{"changes": [...]}` when anything changed. If the webhook
fails, the changes are kept in the cache directory and sent with the next run's, and the command exits
with status 1. A site that fails (fetch, model, or key errors) is listed under `errors` without stopping
the others. `--jobs` (default 4) sets how many documents are checked at once; lower it if the model
provider rate-limits you. The last-seen versions live in the cache, so keep `--cache-dir` the same between
runs.

An App Store or Google Play app link in the list is watched for changes to the app's
[store label](#app-store-labels) instead, with no model. Its entries have `doc_type: "app_label"`, the app's
`name`, `document_url` (the store page), and `added` and `removed` label lines such as "Data collected:
Location: Precise location (Advertising or marketing)"; `grade` is `null`. The feed title reads "Example
Notes store label changed: +1 / -0 entries". A store page that cannot be read is listed under `errors`
with `reason: "store_unavailable"`, and the stored label is kept.

## Document history

`clause history <site>` shows how a document changed before you started watching it, from the Internet
Archive's Wayback Machine. It discovers the document (or takes the URL as is with `--no-discover`), lists its
captures (`--since YYYY`, `YYYY-MM` or `YYYY-MM-DD`), downloads at most `--limit` of them (default 12, spread
evenly and always including the oldest and newest), extracts each one's text as a live fetch would, and
compares each with the previous version. Captures whose sentences did not change, or changed only in a "Last
updated" style line, are left out; the newest capture is also compared with the live page unless
`--no-live`.

```bash
uv run clause history reddit.com --since 2023
uv run clause history https://example.com/terms --no-discover --doc-type terms --json
```

`--json` prints `{"status", "url", "captures", "checked", "readable", "versions": [...]}`: each version has
`timestamp`, `date`, `archive_url` (`null` for the live page) and, after the first, `changes` in the same
shape as a change report (`added`, `removed`, `added_count`, `removed_count`, `minor`). `readable` counts the
checked captures whose text could be extracted. The archive refuses clients that send much more than about
15 requests a minute, so requests are spaced 4 seconds apart and a refused one is retried; a first run with
the default limit takes one to two minutes. Captures never change, so their texts are cached for good and reruns
only fetch the capture list. When the archive cannot be reached, `status` is `"unavailable"` and the command
exits with status 1. Library: `clause.history.document_history(url, since=..., limit=...)`.

Without `--clauses` no model is involved. With it, each version is also graded and its
[named clauses](#named-clauses) found (with `--model`, as in `clause <url>`), so a version also reports
`grade`, `clauses`, and against the previous graded version `clauses_added` (with the verified quote) and
`clauses_removed`; a version that could not be graded has `grade_error`. A model can miss a clause in one run
and find it in the next, so a clause counts as added only if its quote is not in the previous version, and as
removed only if its old quote is gone from this one. The privacy checklists are left out of these prompts to
keep a long history cheap, and replies are cached by content hash like any analysis, so a rerun costs nothing.

```bash
uv run clause history reddit.com --since 2023 --clauses --model gpt-4o-mini
```

Library: `score_text(text, doc_type=..., model=...)` in `clause.analysis` grades text that did not come
from a fetch.

## App store labels

`clause app <link>` reads the privacy label an app declares on its App Store or Google Play page, and the
privacy policy link the store shows. Both stores serve the label in the page itself, so no browser or model
is needed.

```bash
uv run clause app https://apps.apple.com/us/app/signal-private-messenger/id874139669
uv run clause app "https://play.google.com/store/apps/details?id=org.thoughtcrime.securesms" --json
```

`--json` prints `{"status", "store", "app_id", "url", "name", "policy_url", "sections"}`. `store` is
`app_store` or `google_play`, and `url` is the page that was read (the US storefront in English, so category
names are the same for every app).

- App Store `sections` are `tracking`, `linked`, `not_linked` and `not_collected`, each a list of
  `{"category", "purposes"}`. The product page does not list purposes for tracking data, so those are empty.
- Google Play `sections` are `shared` and `collected`, each a list of `{"category", "data_types"}` with
  `{"name", "optional", "purposes"}` per data type. An empty list means the developer declared that no data
  is shared (or collected). Play also adds `security`, the declared security practices.

A link that is not an app page on either store is refused. When the page cannot be read, or has no label,
`status` is `"unavailable"` and the command exits with status 1. Library:
`clause.stores.store_label(url)`.

`--check` (with `--model`) also analyzes the linked policy as `clause <url> --no-discover` would, and adds
`policy` (`url`, `status`, `grade`, `clauses`, `data_flows`; or `status: "error"` and a `reason`, such as
`no_policy_link`) and `mismatches`. A mismatch is something the policy states with a verified quote that the
label does not declare, with `key`, `label`, `evidence` and `store_label` (what the label says instead). It
comes from a [named clause](#named-clauses):

| Clause | App Store label must show | Google Play label must show |
| --- | --- | --- |
| `shares_for_targeted_ads` | data used to track you, or a Third-Party Advertising purpose | shared data with the purpose Advertising or marketing |
| `sells_personal_data` | data used to track you (Apple counts sharing with data brokers as tracking) | some shared data |
| `collects_precise_location` | a Location category | Precise location under data collected |

or from the policy's [data practices](#library) (`--check` turns them on, one more model call), with keys such as
`shared:contact` and `collected:health`:

- `shared:<data>`: the policy says this kind of data goes to advertisers or buyers of the data, and the label
  does not declare it as used to track you or for Third-Party Advertising (App Store) or as shared (Google
  Play, whose "shared" leaves out service providers and legal requests, as this check does).
- `collected:<data>`: the policy says it collects a sensitive kind (location, health, financial, biometric,
  contacts, or content you create), and no matching label category declares it. Other kinds are not checked,
  because app policies often cover a website too.

Each kind of data maps to the label categories that declare it (`contact` to Contact Info or Personal info,
`content` to User Content or Messages, Photos and videos, Audio, Files and docs, Calendar, ...); kinds with no
label category (demographics, inferences) are not compared. On Google Play, content also counts when declared
as the "Other user-generated content" data type under App activity. A quote a named-clause mismatch already
shows gets no `shared:` entry, but its `collected:` check still runs. When the data practices could not be
read in full (`data_flows` failed, or has `failed_parts`, `cut_parts` or `truncated`), the output says the
comparison may be incomplete instead of only "No mismatch found"; `clause.stores.flows_note(policy)` gives
that wording. Other clauses have no label equivalent and are not compared, and a section
the page did not show is not read as "none". A policy often covers a website as well as the app, so a mismatch is a question to ask the
developer, not proof that the label is false.

```bash
uv run clause app "https://play.google.com/store/apps/details?id=com.example.app" --check --model gpt-4o-mini
```

Several links from one store line the apps up instead (no `--check`):

```bash
uv run clause app https://apps.apple.com/us/app/id874139669 https://apps.apple.com/us/app/id310633997
```

`--json` then prints `{"store", "apps": [{"app_id", "name", "url", "status"}], "rows": [{"category",
"found": {app_id: section}}]}`. A cell is the strongest section the category appears in for that app
(`tracking`, then `linked`, then `not_linked` on the App Store; `shared`, then `collected` on Google Play),
or `null` when the app does not declare it. Rows with the most apps in the strongest sections come first.
An app whose page could not be read is listed with its `status` and has no cells. Links from both stores
are refused, because their categories differ. Library: `clause.stores.compare_labels(labels)`.

`--html PATH` also writes a self-contained page (no scripts, no external requests): the label, with the
policy's grade, mismatches and data-practice flow diagram when `--check` ran, or the comparison table for
several links. Library:
`render_app_html(report)` and `render_app_compare_html(comparison)` in `clause.stores`.

Library: `clause.stores.check_policy(label, model=...)`, `label_mismatches(label, clauses)` and
`flow_mismatches(label, data_flows)`. Pass
`fetch_method="http"` to `check_policy` when the store link comes from someone you do not trust: the policy
link is the developer's choice, and only plain requests go through the public-address guard.

## Comparing sites

`clause compare` analyzes the same document type for two or more sites and lines them up:

```bash
uv run clause compare signal.org whatsapp.com telegram.org                  # privacy policies, JSON
uv run clause compare github.com gitlab.com --doc-type terms --html compare.html
uv run clause compare signal.org whatsapp.com --flows --html compare.html  # plus who gets each kind of data
```

The output is `{"doc_type", "sites", "clauses"}`. Each `sites` entry has `site`, `status`, `grade`,
`overall_score`, and `resolved_url`, or `status: "error"` and a `reason`. Each `clauses` entry has `key`,
`label`, `polarity`, `law`, and `found`: site to verified quote, or `null` when the clause was not seen in
that site's text. Only clauses seen at one site or more are listed, worst first. A site that could not be
analyzed has no entry in `found`, and the HTML page lists it under the table instead of as a column, since
"not seen" would be a false claim there. Results are cached like `clause`'s, so comparing again is free when
the documents have not changed. Sites are analyzed `--jobs` (default 4) at a time, and the output keeps the
order they were given in. The command exits with status 1 only when no site could be analyzed.

With `--flows` (privacy policies only), each site's [data practices](#library) are extracted too, one more
model call per site, and lined up per kind of data. Each analyzed site gets `flows`: `ok`, `incomplete` (part
of the extraction failed or was cut off) or `failed`. The output gets `data`: one entry per kind of data any
site mentions, in taxonomy order, with `key`, `label` and `found`: site to `{"purposes", "recipients",
"named", "quote"}` (all its practices for that kind of data merged, with the first quote), or `null`. A `null`
means "not mentioned" for a site whose extraction ran, and "not read" for one whose `flows` is `failed`; the
HTML page shows which, under a "Who gets your data" table.

## Finding a site's documents

`clause find` runs only the discovery step of an analysis: it prints the privacy policy and terms links
a site points to. It uses no model, so it needs no API key:

```bash
uv run clause find github.com linkedin.com
uv run clause find duckduckgo.com --type terms --json
```

Each document has a `status`: `found` (discovered from the site), `given` (the URL already is that
document) or `not_found` (`url` is then `null`). Several sites give a JSON list. Library:
`clause.find.find_documents(url, doc_types=("privacy", "terms"))`.

## Asking a question

`clause ask` answers one question from a site's privacy policy or terms:

```bash
uv run clause ask signal.org "Do they sell my data?"
uv run clause ask github.com "Can they close my account without a reason?" --doc-type terms
```

```python
from clause import ask

answer = ask("signal.org", "How long do they keep my messages?")
```

It finds the document like `clause` does, picks the passages that share the most words with the question
(TF-IDF, no extra model or index), and asks the model to answer from those passages with verbatim quotes.
A question in another language than the document shares no words with it, so when most of its words do
not occur in a long document, one more model call first rewrites it in the document's language to pick the
passages; the model still answers the question as asked. A short document is sent whole and needs neither.
The answer is written in the language of the question, while quotes stay in the document's language, so
they are checked as usual.
Each quote must be one unbroken passage: a quote shortened with `...` is rejected, since a gap could skip
a "not", and so is a quote cut from a sentence whose negation ("not", "never", "without", ...) it leaves
out. Quotes are checked against the whole document, like [evidence](#evidence-verification). The output is
`{"status", "question", "doc_type", "url", "resolved_url", "model", "found", "verdict", "answer",
"quotes", "rejected_quotes"}`:

- `found` is `true` only when the model says the passages answer the question and at least one of its
  quotes is verified. Otherwise `verdict` and `answer` are `null` and `quotes` is empty: an answer the
  document does not back is not given.
- `verdict` is `yes`, `no`, or `partly` for yes/no questions, else `null`.
- `rejected_quotes` counts quotes that did not match the document or were shortened.

A question whose answer sits in a passage that shares no words with it can be missed; rephrase it with the
document's likely wording. The command exits with status 1 and an error object when the document could not
be found or fetched, or the model's reply hit the token limit (`reply_limit`).

## MCP Server

`clause mcp` speaks the [Model Context Protocol](https://modelcontextprotocol.io) over stdio (install with
the `mcp` extra). Tools:

- `analyze_document(url, doc_type="privacy", report="detailed", source="site", laws=None, language=None,
  flows=False)`: the
  same report as the CLI's `--report summary|detailed`, including named clauses with their quotes.
  `language` translates the findings of a detailed report, as `--lang` does, and `flows` adds the data
  practices, as `--flows` does. Errors (document not
  found, no usable scores) come back as tool errors with a readable message.
- `ask_document(url, question, doc_type="privacy", source="site")`: the [`clause ask`](#asking-a-question)
  answer, with verified quotes, or `found: false` when the document does not back an answer.
- `document_history(url, doc_type="privacy", since=None, limit=12)`: the [`clause history`](#document-history)
  report, the versions whose sentences changed with links to their Wayback Machine captures. No model is
  used; it takes a minute or two because the archive only allows slow requests.
- `tosdr_grade(url)`: the site's ToS;DR community grade (sends only the domain).
- `app_label(url)`: the [`clause app`](#app-store-labels) label of an App Store or Google Play app, and the
  policy link the store shows. No model is used.
- `check_app_label(url)`: the same with `--check`, so the linked policy is analyzed and `mismatches` lists
  what it says that the label leaves out. The developer chooses the policy link, so it gets the same
  public-address guard as a URL from the client, and a refused link comes back as
  `policy: {"status": "error", "reason": "url_not_allowed"}`.
- `compare_app_labels(urls)`: the comparison [`clause app`](#app-store-labels) prints for several links, for
  2 to 10 apps from one store. No model is used.
- `find_documents(url)`: the [`clause find`](#finding-a-sites-documents) report, the privacy policy and
  terms links of a site. No model is used.

`analyze_document`, `ask_document` and `check_app_label` are deliberately not marked read-only, because they
spend model tokens: clients that run read-only tools without asking will still ask before each call.
`tosdr_grade`, `document_history`, `app_label`, `compare_app_labels` and `find_documents` are read-only.

The URL comes from a model that may have read hostile text, so only public addresses are fetched, as in
the HTTP API. `--allow-private` (or `CLAUSE_ALLOW_PRIVATE=1`) lifts that for trusted local use. The model
and cache follow the usual [environment variables](#environment-variables).

Most clients take a JSON entry like this one (Claude Desktop, Cursor, and others):

```json
{
  "mcpServers": {
    "clause": {
      "command": "uvx",
      "args": ["--from", "clause[mcp] @ git+https://github.com/HappyHackingSpace/clause", "clause", "mcp"],
      "env": { "OPENAI_API_KEY": "your-key" }
    }
  }
}
```

## HTTP API

Install the optional extra and start the server:

```bash
uv sync --extra server
uv run clause serve            # http://127.0.0.1:8000, interactive docs at /docs
```

- `GET /healthz`: liveness check.
- `GET /v1/badge.svg?url=…&doc_type=privacy|terms`: an SVG badge with the grade from the site's last
  analysis in the cache (by the API, `clause`, or `clause watch`), or "not graded". Only analyses started from
  the site's homepage count, so analyzing a page on a shared host (a repository file, a user page) never
  changes the host's badge. It never starts an
  analysis, so it needs no `X-Clause-Client` header and an `<img>` tag cannot spend model tokens. Cached
  by clients for an hour.
- `GET /v1/analyze?url=…&doc_type=privacy|terms&report=summary|detailed|full&tosdr=false&law=…&lang=…&flows=false`:
  returns the same JSON as the CLI. `law` is `gdpr`, `ccpa`, `lgpd`, `dpdp` or `none`, repeatable, default `gdpr`
  and `ccpa`. `lang` works like `--lang` and needs `report=detailed` or `full`; anything but a known
  language is refused with 422. `flows=true` works like `--flows`, with the same report requirement. A request
  spends at most one analysis from the hourly budget, whatever it asks for. Send an `X-Clause-Client` header with any value.
- `POST /v1/ask` with a JSON body `{"url": …, "q": …, "doc_type": "privacy" | "terms"}`: the
  [`clause ask`](#asking-a-question) answer, with the same header, guards, and errors. The question goes in
  the body rather than the URL because access logs record URLs. It is at most 500 characters, and every
  question counts toward the rate limit for uncached analyses, since each one is a model call. A server
  with no model API key configured answers 502 with `{"reason": "model_not_configured"}`.
- `GET /v1/history?url=…&doc_type=privacy|terms&since=YYYY[-MM[-DD]]&limit=12`: the
  [`clause history`](#document-history) report, with the same header and guards. `limit` is 2 to 50. No
  model runs, but each request counts toward the rate limit for analyses, because it downloads up to `limit`
  archive captures. The archive's own limit is per address, so concurrent requests share one spacing. 503
  when the Wayback Machine cannot be reached.
- `GET /v1/app?url=…&check=false`: the [`clause app`](#app-store-labels) label for an App Store or Google
  Play link, with the same header. 400 for any other link, 503 when the store page cannot be read.
  `check=true` adds `policy` and `mismatches` as `--check` does and counts toward the rate limit for
  analyses; the developer chooses the policy link, so a non-public one is not fetched and comes back as
  `policy: {"status": "error", "reason": "url_not_allowed"}`.
- `GET /v1/find?url=…&doc_type=both|privacy|terms`: the [`clause find`](#finding-a-sites-documents)
  report, with the same header and address guard. No model runs, so it counts only toward the general
  request limit.

```bash
curl -H 'X-Clause-Client: curl' 'http://127.0.0.1:8000/v1/analyze?url=example.com&doc_type=terms'
curl -H 'X-Clause-Client: curl' -H 'Content-Type: application/json' \
  -d '{"url": "example.com", "q": "Do they sell my data?"}' http://127.0.0.1:8000/v1/ask
```


The header stops other web pages from using a local server: a page cannot add it to an image or form
request, and a script that adds it needs a CORS preflight that only browser extensions pass.

Errors: `400` for URLs that are not public http(s) addresses, `403` without the `X-Clause-Client` header,
`404` (`not_found`) when a site links no such document, `422` for invalid parameters or a document with no text, `429` when a rate limit is reached, `502` when
the site or the model fails.

The server only fetches public internet addresses: every request, including redirects, is checked, and
private, loopback, link-local, and reserved addresses are refused. Each download is capped at 10 MB
(after decompression, sitemaps included) and 30 seconds. Uncached analyses count toward
the per-client rate limit (`CLAUSE_RATE_LIMIT` per hour, default 20, `0` disables it); all requests,
cached or not, share a limit five times higher, checked before any outbound request. CORS allows browser
extension origins only. Selenium is not used by the server.

## Browser Extension

[`extension/`](https://github.com/HappyHackingSpace/clause/tree/main/extension) is a
Manifest V3 extension for Chrome, Edge, Brave, and Firefox. Its popup shows both grades for the site in
the current tab, the weakest categories with their verified quotes (each links to its passage), and
GDPR disclosure coverage, and it answers one question at a time like `clause ask`. An option adds the privacy
policy's data practices, like `--flows`. In server mode it asks the HTTP API, which adds change tracking and the ToS;DR
grade; in direct mode it runs the analysis itself against your OpenAI-compatible endpoint, using
prompts and rules exported from this package (`scripts/export_extension_data.py`) and tested against
Python's outputs. It never reads the page you are on and analyzes only on click. See its README.

## Environment Variables

- `OPENAI_API_KEY`: required for OpenAI-compatible models
- `OPENAI_BASE_URL`: optional, for OpenAI-compatible endpoints
- `OPENAI_MODEL`: optional default model
- `GEMINI_API_KEY`: required for `gemini*` models
- `CLAUSE_CACHE_DIR`: optional cache location
- `CLAUSE_MAX_REPLY_TOKENS`: output token limit per model reply (default 4096; 8192 for Gemini, whose 2.5 models
  also think by default). Reasoning models (such as
  qwen3 or deepseek-r1 on Ollama) spend it on hidden thinking before the JSON starts; when every reply
  is cut off, the analysis fails with `reply_limit`. Raise it substantially (16000 or more) or use a
  non-reasoning model.
- `CLAUSE_RATE_LIMIT`, `CLAUSE_HOST`, `CLAUSE_PORT`: HTTP API rate limit (per client per hour), bind address, and port

## Exit Codes

- `0`: success (JSON printed); with `--doc-type both`, at least one document was analyzed
- `1`: analysis failed (a JSON error payload is printed)
- `2`: invalid command-line usage

## Examples

```bash
# Privacy policy via auto-discovery
uv run clause https://example.com

# Terms of service, detailed report
uv run clause https://example.com --doc-type terms --report detailed

# Both documents, machine-readable
uv run clause https://example.com --doc-type both --json

# A known policy URL as-is, forcing Selenium for a client-rendered page
uv run clause https://example.com/privacy --no-discover --fetch selenium

# Terms of service with the ToS;DR community grade for comparison
uv run clause https://example.com --doc-type terms --tosdr

# Tune chunking for very long policies
uv run clause https://example.com --chunk-size 3000 --chunk-overlap 300 --max-chunks 25
```
