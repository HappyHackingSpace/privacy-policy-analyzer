# Clause browser extension

A Manifest V3 extension that grades the privacy policy and terms of service of the site you are on and
shows named clauses (such as "Trains AI on your content") and the weakest categories with their verified
quotes, GDPR and CCPA disclosure coverage, and (with a server) changes since the last analysis and the site's
ToS;DR grade. Clicking a quote opens the document
scrolled to that passage and highlighted (a URL text fragment). You can also ask one question, such as
"Do they sell my data?": the answer comes with the sentences behind it, checked against the document, or
says the document does not answer it.

With **List what data the privacy policy collects** turned on in the options, the privacy card also lists
each kind of data the policy names, what it is used for, and who receives it (companies by name when the
policy names them), each with its verified sentence, like `clause --flows`. It costs one more model call per
privacy policy, run while the policy is scored.

It works in one of two modes, chosen in the options:

- **Server**: the popup sends the current site to a running `clause serve`, which does the work.
- **Direct**: the extension finds, fetches, and analyzes the documents itself with your own
  OpenAI-compatible model endpoint (OpenAI, a local Ollama, Gemini's OpenAI-compatible endpoint, ...).
  No server needed. It uses the same prompts, weights, quote verification, and grading as the CLI.

On an App Store or Google Play app page, **Check this app** shows the app's store privacy label instead,
and what its privacy policy says (with a verified quote) that the label leaves out, such as selling data
when the label declares none shared. This needs server mode.

The extension never reads the page you are on. Analyses and questions run only when you click
**Analyze this site** or **Ask**, because each one costs LLM tokens.

## Try it

1. Load the extension unpacked:
   - Chrome / Edge / Brave: `chrome://extensions` → Developer mode → **Load unpacked** → this folder.
   - Firefox (140+): `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** → `manifest.json`.
2. Pick a mode in the extension's options:
   - Server: start `uv sync --extra server && uv run clause serve` (listens on `http://127.0.0.1:8000`),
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
  then common paths, and a legal hub page ("Legal") is followed to the document it links. Unlike the CLI it does not read sitemaps or render JavaScript, and its text
  extraction is simpler, so a few sites resolve differently.
- The model's replies are stored in local extension storage, keyed by the document text, model, and
  prompt: while the text is unchanged, **Analyze** rebuilds the report from them at once, without
  calling the model. Only complete runs are stored, the 50 most recently stored are kept, and **Forget
  stored results** in the options clears them.
- There is no change tracking or ToS;DR lookup; use the server for those.

## Develop

- `pipeline.js`: the analysis rules in JavaScript (quote verification, rubric-echo filtering,
  scoring, grade, prompts, chunking, link ranking, data practices).
- `shared.json`: prompts, weights, red flags, named clauses, GDPR items, data-practice keys, and discovery cues, generated from the
  Python package. Regenerate after changing them: `uv run python scripts/export_extension_data.py`.
  `tests/test_extension_data.py` fails while it is stale.
- `test/golden.json`: Python's outputs for fixed inputs (same script); `test/pipeline.test.mjs`
  checks the JavaScript against them.
- `direct.js`: the direct-mode flow, with page loading and the model call injected for tests.
- `browser.js`: page loading and text extraction (needs `DOMParser`).
- `lib.js`: helpers for the popup and options; `popup.js` and `options.js` only touch the DOM.
- `PRIVACY.md`: what the extension reads, sends, and stores; keep it in step with any change to that.

Everything from APIs, models, and pages is rendered with `textContent` only, and links must be http(s).

```bash
cd extension && npm test
```

## Publish

```bash
cd extension && npm run package   # writes ../dist/clause-extension.zip (no tests or dev files)
npx web-ext lint --source-dir . --ignore-files 'test/**' package.json README.md
```

Upload the zip to the Chrome Web Store and to addons.mozilla.org. Both ask for a privacy policy: link
[PRIVACY.md](PRIVACY.md). The Firefox manifest declares the data the extension transmits
(`data_collection_permissions`: the site's address and, in direct mode, the policy text), which Firefox
shows at install. Icons are drawn by `scripts/make_extension_icons.py`
(`uv run --with pillow python scripts/make_extension_icons.py`). Store screenshots and listing text
are not in the repository.
