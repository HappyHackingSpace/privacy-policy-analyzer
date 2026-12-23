# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [unreleased]

### Added

- Auto-discover privacy policy + HTTP-first fetch (w/ small refactor)
- Add new structure codebase
- Add Selenium timeouts and minimum text length thresholds
- Add OPENAI_BASE_URL to .env.example for configuration clarity
- Add click library for command-line interface enhancements
- Add native google gemini api integration to analyze_chunk_json
- Analyze terms of service with --doc-type terms|both (#112)
- Cache LLM results by content hash and remember discovered URLs (#114)
- Add A-E grade using ToS;DR rating rules (#115)
- Report sentence-level policy changes since the last run (#117)
- Show the site's ToS;DR grade as a second opinion with --tosdr (#118)
- Add GDPR Art. 13/14 disclosure checklist backed by verified quotes (#119)
- Add HTTP API with SSRF guard, rate limit, and extension CORS (#120)
- Add Manifest V3 browser extension for the HTTP API (#123)
- Add ppa-bench to measure grade agreement with ToS;DR (#125)
- Link each quote in the extension to its passage in the document (#135)
- Flag third parties on the homepage that the privacy policy does not name (#136)
- Add ppa-watch to report policy changes as an Atom feed or webhook (#137)
- Read documents from Open Terms Archive with --source ota|auto (#138)
- Let the extension analyze on its own with an OpenAI-compatible endpoint (#139)
- Report named clauses such as AI training and arbitration with verified quotes (#157)
- Write a self-contained HTML report with --html (#158)
- Add ppa-mcp so AI assistants can analyze policies as a tool (#159)
- Serve SVG grade badges from cached analyses (#160)
- Skip date-only edits in ppa-watch alerts (#161)
- Add ppa-tosdr-audit to list ToS;DR points whose quotes are gone (#162)
- Check whether sites declare Global Privacy Control support (#164)
- Add a CCPA/CPRA disclosure checklist next to the GDPR one (#165)
- Rank privacy and terms links in other languages during discovery (#166)
- Suggest ToS;DR cases backed by verified clauses with --suggest (#169)
- Point each named clause to the GDPR, CCPA or unfair-terms provision it touches (#170)
- Add ppa-compare to line up sites' grades and named clauses (#171)
- Make the extension ready for store submission (#172)
- Restyle the extension, report and badge with a neutral palette and state-colored grades (#176)
- Add ppa-ask to answer a question from a policy with verified quotes (#177)
- Ask questions from the extension and the HTTP API (#191)
- Report how long each document takes to read (#202)

### Fixed

- Restrict supported Python version to >=3.10.11
- Remove RESULTS.MD duplicate that breaks case-insensitive checkouts (#67)
- Fence policy text in prompts against prompt injection (#116)
- Drop red flags and notes that echo the rubric text (#121)
- Cache raw model replies and re-verify quotes on every read (#122)
- Match underscored policy URLs and prefer exact policy anchors in discovery (#126)
- Keep the text of time elements such as update dates (#163)
- Say when replies hit the token limit and let it be raised (#167)
- Accept bare domains such as example.com in analyze() (#168)
- Fall back to GET when a server refuses HEAD during discovery (#110)
- Treat an empty OPENAI_BASE_URL as unset and show it in .env.example (#111)

### Documentation

- Align CLI docs; fix JSON examples and typos
- Enhance comments for privacy regex patterns and function return values
- Add real-world benchmark results for GitHub, TikTok, and Meta
- Add architecture sequence diagram and update README to document Multi-LLM provider support
- Add simplified PlantUML workflow diagram and integrate into README
- Add comprehensive test results for Facebook and TikTok privacy analyses
- Integrate interactive mermaid sequence diagram into README and configure OpenAI base_url
- Generate and embed premium PlantUML workflow flowchart in README
- Remove redundant mermaid sequence diagram and promote clean workflow flowchart
- Add star history chart to README
- Add Kurmancî README (#74)
- Document the ppa CLI, library, terms, evidence, changes, GDPR checklist, API, and extension (#124)
- Replace the stale workflow image with a Mermaid diagram of the current pipeline (#197)
- List every module in the README project layout (#199)
- Bring the docs home page and user guide up to date (#201)
- Catch AnalyzerError in the README library example (#173)

### Performance

- Load SDKs on first use, reuse the OpenAI client, drop unused dependencies (#192)
- Check discovery candidates in parallel and fetch the homepage once (#194)
- Analyze both documents and look up ToS;DR at the same time (#195)
- Reuse stored direct-mode results while the document is unchanged (#196)
- Analyze several sites at once in clause compare and clause watch (#198)
- Run the third-party and GPC checks while the model scores (#200)

### Changed

- Update imports to use analyzer instead of src.analyzer
- Use a constant for Selenium wait timeout
- Streamline link collection logic in resolve_privacy_url function
- Simplify common path verification logic in resolve_privacy_url function
- Remove obsolete resolve_privacy_url function for cleaner codebase
- Apply modern typing, centralize constants, and improve docstrings in main.py
- Improve candidate scoring, resolve debug print statements to click.secho, and add docstrings to url resolution
- Add detailed docstrings to chunk analysis functions
- Eliminate lambda functions in sorting and enrich docstrings in scoring.py
- Add tenacity retry to LLM analysis functions for handling rate limits
- Remove dead helpers left behind by old resolve_privacy_url (#21)
- Restructure into importable library + click CLI (#66)
- Theme the extension with the Happy Hacking Space palette (#140)
- Rename the project to Clause with one clause command (#193)

### Testing

- Add unit tests and conftest path bootstrap

### Miscellaneous Tasks

- Remove idea folder and add it gitignore
- *(ci)* Move poetry installation to uv
- *(ci)* Remove run tests
- Rename repository references to privacy-policy-analyzer
- *(deps)* Bump lxml-html-clean from 0.4.2 to 0.4.4
- *(deps)* Bump virtualenv from 20.34.0 to 20.36.1
- *(deps)* Bump urllib3 from 2.5.0 to 2.6.3
- *(deps)* Bump orjson from 3.11.3 to 3.11.6
- Resolve uv.lock merge conflict by regenerating
- Add google-genai dependency and regenerate lockfile
- Simplify .env.example template with basic key options
- *(deps)* Bump the minor-and-patch group with 15 updates (#49)
- *(deps)* Bump urllib3 from 2.6.3 to 2.8.0 (#55)
- *(deps)* Bump anyio from 4.10.0 to 4.14.2 (#57)
- *(deps)* Bump certifi from 2026.7.22 to 2026.10.19 (#60)
- *(deps)* Bump pyasn1 from 0.6.3 to 0.6.5 (#61)
- *(deps)* Bump pygments from 2.19.2 to 2.20.0 (#27)
- *(deps)* Bump actions/setup-python from 5 to 6 (#58)
- *(deps)* Bump actions/checkout from 4 to 7 (#48)
- *(deps)* Bump astral-sh/setup-uv from 4 to 7 (#46)
- *(deps)* Bump gitpython from 3.2.0 to 3.2.1 (#71)
- *(deps)* Bump openai from 1.106.1 to 3.24.0 (#52)
- *(deps)* Bump langchain-text-splitters from 0.3.11 to 1.1.3 (#50)
- *(deps-dev)* Bump pytest from 8.4.2 to 9.1.1 (#51)
- *(deps)* Bump pymdown-extensions from 10.16.1 to 11.0.1 (#70)
- *(deps)* Bump virtualenv from 20.36.1 to 21.14.13 (#59)
- *(deps)* Bump cryptography from 48.0.0 to 50.0.0 (#56)
- *(deps)* Bump lxml from 5.3.2 to 6.2.1 (#53)
- *(deps)* Bump lxml-html-clean from 0.4.4 to 0.4.7 (#128)
- Remove the stale poetry.lock and its install steps (#203)

### Ci

- Dependabot auto-merge with compatibility checks (#45)
