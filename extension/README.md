# Policy Analyzer browser extension

A thin Manifest V3 client: the popup sends the current site to a running `ppa-server` and shows the
privacy policy and terms of service grades, the weakest categories with their verified quotes, GDPR
disclosure coverage, changes since the last analysis, and the site's ToS;DR grade. Clicking a quote
opens the document scrolled to that passage and highlighted (a URL text fragment).

The extension never reads page content and holds no API keys. Analyses run only when you click
**Analyze this site**, because each uncached analysis costs LLM tokens on the server.

## Try it

1. Start the API: `uv sync --extra server && uv run ppa-server` (listens on `http://127.0.0.1:8000`).
2. Load the extension unpacked:
   - Chrome / Edge / Brave: `chrome://extensions` → Developer mode → **Load unpacked** → this folder.
   - Firefox (128+): `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** → `manifest.json`.
3. Open any website, click the toolbar icon, then **Analyze this site**.

To use another API server, open the extension's options and enter its URL; the browser asks for
permission to contact that origin.

## Develop

`lib.js` holds the pure logic; `popup.js` and `options.js` only touch the DOM and browser APIs.
API data is rendered with `textContent` only, and links must be http(s).

```bash
cd extension && npm test
```
