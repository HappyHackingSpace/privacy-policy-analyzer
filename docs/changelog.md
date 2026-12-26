# Changelog

All notable changes to the Clause project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- `--flows` reads a policy in 10,000-character parts instead of 40,000. On the first 20 OPP-115 policies a
  3B local model found 41 verified practices instead of 10, and micro-F1 rose from 0.14 to 0.35 for collected
  data, 0.12 to 0.27 for shared data and 0.05 to 0.33 for purposes.
- The docs site's home page matches the README: banner, a first command that needs no key, what Clause
  checks, and cards to the guides. Links to the API reference's category tables now resolve.
- `clause ask` answers in the language of the question; quotes stay in the document's language.
- The README is now a short introduction with a banner (`scripts/draw_banner.py`), and the setup, tests,
  architecture and project layout moved to `CONTRIBUTING.md`, which the docs site includes as its
  contributing page. Tips and troubleshooting moved to the user guide.
- Discovery fetches a sitemap index's child sitemaps at once, and `clause find` looks up both document
  types at once: spotify.com takes 8.7 s instead of 15.4 s.
- The MCP server introduces itself as `clause`, and the extension package is `clause-extension.zip`; the
  Firefox add-on ID stays, so installed copies keep updating.
- Renamed the project to Clause: the package is `clause`, and one `clause` command replaces the `ppa-*`
  commands (`clause <url>`, `clause ask`, `clause serve`, ...).
- Environment variables are now `CLAUSE_*` (for example `CLAUSE_CACHE_DIR`, `CLAUSE_MAX_REPLY_TOKENS`);
  `PPA_*` ones are no longer read.
- The cache moved to `~/.cache/clause`; the old `~/.cache/privacy-policy-analyzer` can be deleted.
- The HTTP API's client header is now `X-Clause-Client`, so update the extension and server together.
- Clause needs Python 3.11.5 or newer: 3.10 is past end of life, and patched filelock and soupsieve
  releases no longer support it.

### Added
- Discovery recognizes privacy and terms links in Czech, Polish, Dutch and Russian, in the CLI and the
  extension, so seznam.cz resolves to its "Ochrana údajů" and "Smluvní podmínky" pages.
- `clause eval-ask` scores `clause ask` on the PrivacyQA test questions: sentence-level evidence F1 against the
  expert annotators, and how often a question nobody could answer still got an answer.
- `clause eval-flows` scores the data-practice extraction on OPP-115: kinds of data collected, kinds
  shared with third parties, and purposes, per policy against the annotators' majority.
- The `clause app --check --html` page draws the policy's data practices as a flow diagram under the
  mismatches, so the label and the policy's own account sit side by side.
- Change tracking with `--flows` (in `clause`, `clause watch` and the library) reports kinds of data a
  changed privacy policy newly shares or stops sharing, such as "Now: Location shared with advertisers and ad
  networks". A route counts only when its quote is new text, or for a removal when its quotes are gone, so a
  different model reading of the same sentences is not a change.
- `clause compare --flows` lines up the sites' data practices: for each kind of data, who gets it and
  why at each site, with a quote, and "not read" kept apart from "not mentioned".
- The HTML report draws `--flows` data practices as a flow diagram, from kinds of data to purposes to
  recipients, with advertising and data-sale flows in red. Static SVG, no script. The README shows it for a
  fictional app (`scripts/draw_flows_example.py`).
- `clause app --check` compares the label with the policy's data practices too: each kind of data the
  policy says goes to advertisers or data buyers, and each sensitive kind it collects, must appear on the
  label.
- The browser extension can list a privacy policy's data practices too (an option, in both modes), as
  `--flows` does.
- `--flows` (and `flows` in the library, HTTP API and MCP tool) lists a privacy policy's data practices:
  what it collects, what for, and who receives it, each with a verified quote, as JSON and as a table in
  the HTML report.
- `--lang` (library `language=`, API `lang=`, MCP `language`) translates the rationales, red flags and
  recommendations of a detailed report with one more model call. Scoring stays in English and quotes are
  never translated, so they are still checked against the document.
- `clause find`: print a site's privacy policy and terms links, found without a model or API key.
- The same report as the MCP tool `find_documents` and the endpoint `GET /v1/find`.
- Named clauses for ID or face-scan checks (`requires_id_or_face_scan`) and ad-blocker bans (`bans_ad_blockers`).
- `clause history`: how a document changed over time, from Wayback Machine captures, with no model needed.
- `clause history --clauses`: the grade of each version and the named clauses that appeared or went away.
- The MCP server's `document_history` tool, the same report for AI assistants.
- `GET /v1/history` in the HTTP API.
- `clause app`: an app's App Store or Google Play privacy label, and the policy link the store shows.
- `clause app --check`: analyzes the linked policy and lists what it says, with a verified quote, that
  the store label leaves out (ad sharing, selling data, precise location).
- The MCP server's `app_label`, `check_app_label` and `compare_app_labels` tools, the same reports for AI
  assistants.
- `GET /v1/app` in the HTTP API.
- `clause watch` reports changes to an app's store label when the list has App Store or Google Play links.
- `clause app` with several links from one store lines up what each app declares per data category.
- `clause app --html`: the label, the check, or the comparison as one self-contained page.
- The extension checks an app's store label against its policy on App Store and Google Play pages (server
  mode).
- Brazil's LGPD checklist (`lgpd_disclosures`), and `--law` (`laws=`, `law=` in the API) to choose
  which privacy notice checklists to report.
- India's DPDP Act checklist (`dpdp_disclosures`), opt-in with `--law dpdp`.
- Five terms clauses (`limits_liability`, `removes_content_without_reason`, `distant_court`,
  `foreign_governing_law`, `agreement_by_use`), so the terms list covers all eight CLAUDETTE categories.
- `clause eval`: precision, recall and F1 of the terms clauses on LexGLUE UNFAIR-ToS, resumable.
- Change reports name the clauses that appeared (`clauses_added`) or went away (`clauses_removed`), in
  JSON, the watch feed and webhook, the HTML report, and the extension.
- Auto-discovery of likely privacy policy URLs (common paths, robots/sitemaps, in-page links)
- Web content extraction via requests + BeautifulSoup; optional Trafilatura; Selenium fallback for dynamic pages
- OpenAI-powered analysis (Chat Completions) with a fixed JSON scoring schema
- Weighted scoring across ten dimensions aggregated to a 0–100 overall score
- CLI (argparse) with `summary`, `detailed`, and `full` report modes
- Tunable chunking (`--chunk-size`, `--chunk-overlap`, `--max-chunks`) and fetch strategy (`--fetch auto|http|selenium`)
- Comprehensive documentation with MkDocs and Material theme
- JSON output suitable for pipelines, dashboards, or audits
- Pre-commit hooks configuration
- CI workflows (GitHub Actions) and automated release pipeline
- Project metadata and tooling via `pyproject.toml`
- Integration with the Happy Hacking Space organization

### Changed
- Nothing yet

### Deprecated
- Nothing yet

### Removed
- Nothing yet

### Fixed
- Requests name the project: the User-Agent is `clause (+https://github.com/HappyHackingSpace/clause)` instead of the
  old name with a placeholder link, so site operators can find out what is fetching their pages.
- Discovery reads at most the first 15 sitemaps a robots.txt lists: booking.com lists 445, and one lookup took over
  ten minutes of CPU. It now takes about 20 seconds.
- An abbreviation ("tos", "agb", "eula", "cgu") names a document only at the root or in a legal folder (`/agb`,
  `/en-us/legal/tos`), in the CLI and the extension: booking.com's airport pages for Tromsø (`/airport/no/tos.ar.html`)
  and Augsburg are no longer taken for its terms.
- A document found only in a section's own sitemap (nytimes.com's `/wirecutter/sitemapindex.xml`) is tried after the
  common paths, since it covers that section alone: nytimes.com's privacy policy is `/privacy/privacy-policy`, not
  Wirecutter's.
- Discovered links drop campaign and click tags (`utm_*`, `trk`, `icid`, `gclid`, `fbclid` and a few more), in the CLI
  and the extension: linkedin.com's privacy policy no longer carries `?trk=...` into the report, the cache key and
  change tracking.
- A legal hub that links its parent company's policy leads to it when that policy names the site: mailchimp.com's
  privacy resolves to Intuit's statement instead of the `/legal/` hub. CLI and library only; the extension has
  permission for the site's own domain alone.
- A path with a news date (`/22-04-13/`, `/2022/04/13/`) is an article, not a legal document, in the CLI and the
  extension: corriere.it's terms no longer resolve to a medical Q&A whose slug is "tos".
- An exact label in another language ("Regulamin", "Datenschutz", "Gizlilik Politikası") counts like "Privacy
  Policy" does, in the CLI and the extension: wp.pl's terms resolve to `/zasady.html` instead of its rules for posting
  reviews. A hub served in the visitor's language leads to the copy without the locale prefix when that exists.
- A path segment that ends in "-archive" (avito.ru's `/legal/rules/terms-of-use-archive/v12032026/`) marks a past
  version, which ranks after the current document. The extension now reads this rule from `shared.json` instead of
  keeping its own copy.
- A link labeled with both documents ("Terms & Privacy Policy") is no longer taken as the document on its label
  alone, in the CLI and the extension: whatsapp.com's `/legal/` hub is followed to `/legal/privacy-policy`.
- Among equally ranked homepage links, one whose address names the document comes first, in the CLI and the
  extension: coinbase.com resolves to `/legal/privacy` instead of the hub labeled "Legal & privacy", which the site
  often throttles when it is fetched.
- The extension applies the CLI's rule that an abbreviation (AGB, ToS, EULA, CGU) names the terms only as a whole
  path segment, so a listing such as ebay.de's "/b/AGB-Polyester-..." no longer counts as a terms page there either.
- Among equally ranked homepage links, one whose address names only the other document comes last, in the CLI
  and the extension: stripe.com's terms resolve to its services agreement instead of `/privacy` labeled "Privacy
  and terms".
- When a hub link named for the other document cannot be read (dropbox.com's "Privacy & terms" on `/terms`,
  when the site throttles), discovery tries the common paths such as `/privacy` instead of returning the terms as the
  privacy policy.
- A document found through the sitemap under a locale prefix ("/ru/", "/ar_eg/") is replaced by the same page
  without it when that exists: adobe.com and canva.com resolve to their default English policy and terms instead of
  the Russian and Egyptian Arabic copies.
- Links found on a page drop an explicit default port, as browsers do, so n11.com's documents are reported
  without ":443" and share cache entries with the same address written without it.
- Among a homepage's equally ranked links, discovery tries a whole page before a section of one, then the
  shorter path, in the CLI and the extension: mailchimp.com's terms resolve to `/legal/terms/` instead of a free
  trial's promotional terms.
- A link labeled exactly "Privacy Policy", "Terms of Use" or "Terms and Conditions" ranks as high as a URL with
  that name, so cnn.com resolves to `/terms` instead of a podcast episode called "Terms of Service with Clare Duffy".
- The existence check also confirms with GET when a server fails HEAD with a 5xx error, so n11.com's privacy
  policy and terms (HEAD answers 520) are found.
- Discovery reads a site's sitemaps three at a time and ranks their matches together, with help, blog and news
  pages after the rest, so canva.com resolves to its policies instead of a help article about policy updates.
- Among equally good sitemap matches the shorter path wins, so adobe.com resolves to its privacy policy rather
  than its policy for younger users, and to its general terms rather than 2012 enterprise licensing terms.
- In a sitemap, an abbreviation (tos, eula, agb, cgu) names the document only as a whole path segment, so a
  listing such as ebay.com's `/b/AGB-Polyester-Clothing-for-Women` is no longer taken for the terms.
- The existence check confirms with GET when HEAD is redirected to an error page, so airbnb.com's terms
  (served to GET as a help article) are found.
- Discovery no longer takes a sitemap page whose address only happens to contain the word, such as
  booking.com's Tromso airport page (`/airport/no/tos.ar.html`) or a pharmacy product on yandex.ru: a page found
  only through the sitemap needs policy wording in its text, unless the text is too short to judge.
- A named clause the model missed in one run is no longer reported as "Now:" or "No longer found:" on
  the next change: an added clause needs a quote that is new text, and a removed one needs its old quote to
  be gone from the document.
- A quote that denies a practice is no longer evidence for it: "We do not sell your personal information"
  made small models report "Sells your personal data", and `clause app --check` then flagged it against the
  label. Applies to the CLI, the extension and `clause eval`.
- Pages that send no charset (the App Store does) are read as UTF-8 when they are, instead of as
  ISO-8859-1: App Store purposes read "Developer's Advertising or Marketing" again rather than mojibake.
- A data-practice reply cut off at the token limit keeps the practices completed before the cut instead
  of losing them all (a 3B model looping on one entry gave 0 practices on DuckDuckGo's policy, now 8),
  and says so with `cut_parts`.
- The extension's excerpt-tag check no longer backtracks on a long run of spaces after a `<` (most of a
  second for 10,000 spaces), as the Python one was fixed to.
- A page with a long run of spaces after a `<` no longer stalls building the prompt: the excerpt-tag check
  backtracked quadratically (13 seconds for 40,000 spaces).
- The HTML report marks translated rationales and red flags with their language (`lang`), so screen
  readers do not read them with an English voice.
- `clause ask` with a question in another language than a long document no longer gets only the
  document's first passages: one more model call rewrites the question in the document's language to
  pick the passages.
- The extension's direct mode follows a legal hub to the document it links, as the Python discovery does,
  instead of analyzing the hub page, and skips a page that redirects to an error page.
- Discovery's last-resort guesses include `/legal` for terms, and a guessed page goes through the hub step:
  spotify.com, whose homepage is a script-only app, now resolves both documents.
- Discovery ranks a past version (`/policy-archives/...`, a dated segment like `/2015-05-25`) after the
  site's current documents and never takes one unchecked; the extension does the same.
- Discovery no longer accepts a guessed path that redirects to an error page (paypal.com sent `/terms` to
  `/workingcapital/error?type=404` with a 200).
- When discovery's best link is only a hub ("Legal" on slack.com, "Privacy & terms" on dropbox.com), it follows
  that page once to the document it links on the same host. Long pages count as the document itself.
- When a site's homepage links no privacy policy or terms, analysis stops with `not_found` (HTTP 404) instead of
  grading the homepage as if it were the document. Other pages are still analyzed as given.
- Sitemap discovery takes only URLs that name the document (`/privacy`, `privacy-policy`), not ones that mention
  the word in a longer title (`/shop/privacy-cell-phone` on ebay.com). A long title in any path segment marks an
  article, not only in the last one.
- Discovery no longer prints `DEBUG:` lines to stderr on every run; they go to the `clause.discovery` logger at
  debug level.
- Links are judged against the site a page redirects to, so on zoom.us (which lands on zoom.com) the site's own
  links are no longer treated as another site's.
- URLs named `privacy-statement`, `privacystatement` or `privacy-notice` rank as policies, so zoom.com resolves to
  its privacy statement instead of a product page about privacy.
- "Our Privacy Policy" and "Read the Terms of Use" count as exact labels, so on termly.io the site's own policy
  beats its "Privacy Policy Generator" page.
- A better-ranked link whose existence check failed (a slow server, such as proton.me) gets one longer second
  check before a worse link wins, so discovery no longer settles for a blog post over the policy.
- "Privacy Notice", "Privacy Statement" and "Terms & Conditions" count as policy labels, so mozilla.org resolves to
  its privacy notice instead of its cookie settings.
- A link whose last path segment is a long title (`private-tour-sintra-cape-town-privacy-policy-estoril`) no
  longer scores as a policy from its URL, so booking.com's sitemap no longer yields a tour page.
- "eula" inside a word (`santa-eulalia`) no longer marks a link as terms of service; `/eula` itself is still found.
- `clause history` no longer reuses capture texts from another text extractor (a trafilatura upgrade), which
  showed sentences that never changed when compared with the live page. Captures are fetched again once.
- Discovery counts link text only when it is a short label, so a homepage card that says "a privacy-first
  platform" no longer outranks the site's privacy link (github.com).
- `clause history` no longer waits about 40 seconds retrying a refusal that cannot change, such as a site
  excluded from the Wayback Machine (403) or a missing capture (404). It still retries 429, 5xx and dropped
  connections.
- Sitemap discovery picks the best match, not the first one listed, so a `/blog/privacy-tips` post no longer
  wins over `/privacy-policy`.
- On a site whose hostname contains a cue word (`data-protection.example`), discovery no longer treats every
  link as a policy candidate: only the path and query are matched.
- Sitemaps without the sitemaps.org namespace, gzipped ones at URLs without `.gz`, and `.gz` ones the server
  already decoded were read as empty, so discovery missed the policies they list.
- A change to a policy in Chinese, Russian or another non-Latin script is no longer marked minor, so `clause watch`
  alerts on it and `clause history` lists it.
- Discovery prefers the site's own policy over a partner's (a reCAPTCHA notice's "Google Privacy Policy" link),
  and counts the link text, so "Privacy Policy" on `/p/123` beats a bare `/legal` page.
- Ctrl-C during `clause watch` or `clause compare` no longer lets queued sites run when it lands while
  the sites are still being queued.
- Change reports and `clause watch` no longer report sentences that differ only in quote style, case or
  spacing, and a change with no changed sentence is `minor`.
- Discovery no longer misses a footer policy link on pages with more than 100 links that mention
  privacy or terms (privacyguides.org picked an article instead of its policy).

### Security
- Nothing yet

---

## Legend

- **Added** for new features
- **Changed** for changes in existing functionality
- **Deprecated** for soon-to-be removed features
- **Removed** for now removed features
- **Fixed** for any bug fixes
- **Security** for vulnerability fixes
