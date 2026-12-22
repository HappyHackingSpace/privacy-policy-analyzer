# Policy Analyzer browser extension

A Manifest V3 extension that grades the privacy policy and terms of service of the site you are on and
shows named clauses (such as "Trains AI on your content") and the weakest categories with their verified
quotes, GDPR and CCPA disclosure coverage, and (with a server) changes since the last analysis and the site's
ToS;DR grade. Clicking a quote opens the document
scrolled to that passage and highlighted (a URL text fragment).

It works in one of two modes, chosen in the options:

- **Server**: the popup sends the current site to a running `ppa-server`, which does the work.
- **Direct**: the extension finds, fetches, and analyzes the documents itself with your own
  OpenAI-compatible model endpoint (OpenAI, a local Ollama, Gemini's OpenAI-compatible endpoint, ...).
  No server needed. It uses the same prompts, weights, quote verification, and grading as the CLI.

The extension never reads the page you are on. Analyses run only when you click **Analyze this site**,
because each one costs LLM tokens.

## Try it

1. Load the extension unpacked:
   - Chrome / Edge / Brave: `chrome://extensions` → Developer mode → **Load unpacked** → this folder.
   - Firefox (128+): `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** → `manifest.json`.
2. Pick a mode in the extension's options:
   - Server: start `uv sync --extra server && uv run ppa-server` (listens on `http://127.0.0.1:8000`),
     or enter another server's URL.
   - Direct: enter the endpoint base URL, model, and API key. For Ollama use `http://localhost:11434/v1`,
     no key, and start Ollama with `OLLAMA_ORIGINS=chrome-extension://*,moz-extension://*` so it
     accepts requests from extensions.
3. Open any website, click the toolbar icon, then **Analyze this site**.

The browser asks for permission to contact the server or endpoint, and in direct mode also for the
site's domain (and its subdomains, where policies often live).

## Direct mode details

- The API key is kept in the browser's local extension storage (not synced) and is sent only to the
  endpoint you set. The policy text is sent to that endpoint for analysis.
- Pages are fetched without cookies, so the analysis sees the public version of the document.
- Discovery follows the CLI's rules: the page's links ranked by the same patterns and anchor keywords,
  then common paths. Unlike the CLI it does not read sitemaps or render JavaScript, and its text
  extraction is simpler, so a few sites resolve differently.
- Results are not cached and there is no change tracking or ToS;DR lookup; use the server for those.

## Develop

- `pipeline.js`: the analysis rules in JavaScript (quote verification, rubric-echo filtering,
  scoring, grade, prompts, chunking, link ranking).
- `shared.json`: prompts, weights, red flags, named clauses, GDPR items, and discovery cues, generated from the
  Python package. Regenerate after changing them: `uv run python scripts/export_extension_data.py`.
  `tests/test_extension_data.py` fails while it is stale.
- `test/golden.json`: Python's outputs for fixed inputs (same script); `test/pipeline.test.mjs`
  checks the JavaScript against them.
- `direct.js`: the direct-mode flow, with page loading and the model call injected for tests.
- `browser.js`: page loading and text extraction (needs `DOMParser`).
- `lib.js`: helpers for the popup and options; `popup.js` and `options.js` only touch the DOM.

Everything from APIs, models, and pages is rendered with `textContent` only, and links must be http(s).

```bash
cd extension && npm test
```
