# Clause extension: privacy

The extension sends nothing to its authors. It has no analytics, no telemetry, and no server of ours.

## What it reads

Only when you click **Analyze this site** or **Ask**, it reads the address of the current tab to know
which site to analyze. It never reads the content of the page you are on.

## What it sends, and where

Everything goes to the address you set in the options, and nowhere else.

- **Server mode**: the site's address, and a question you ask, go to the `clause serve` you set (by
  default one on your own computer, `http://127.0.0.1:8000`). That server then fetches and analyzes the
  site's documents, and sends their text and your question to the model provider it is configured with
  (for example OpenAI, or a local Ollama), under that provider's privacy terms. A question travels in the
  request body, so it does not appear in the server's request log. On an App Store or Google Play app
  page, the page's address goes to the server instead, which reads the app's store label and the privacy
  policy the store links to.
- **Direct mode**: the extension fetches the site's public privacy policy and terms pages itself,
  without cookies, and sends their text, with the analysis instructions and a question you ask, to the
  model endpoint you set (for example OpenAI, or Ollama on your own computer), together with your API key
  for it.

That endpoint's own privacy terms apply to what you send it. With a local model, nothing leaves your
computer except the requests for the site's public pages.

## What it stores

- The server address, in the browser's synced extension storage.
- Direct-mode settings, including the API key, in the browser's local extension storage only. They are
  not synced to other devices.

- In direct mode, the model's replies for each analyzed document (scores, short rationales, the
  quotes behind them, and, when turned on, the listed data practices) in local extension storage, under a hash of the document text, so a document
  that has not changed is not sent to the model again. No site address, document address, or full
  policy text is stored, though the quotes can show which policy they came from. Only the 50 most
  recently stored are kept, and **Forget stored results** in the options deletes them.

Removing the extension deletes all of it from that browser. Questions and answers are not stored; a
`clause serve` you run caches its own analyses.

## Permissions

- `activeTab`: the current tab's address, when you click the toolbar button.
- `storage`: the settings and results above.
- Site access (asked for at first use): the server or model endpoint, and in direct mode the site being
  analyzed and its subdomains, where policies often live.

The Firefox listing declares browsing activity (the site's address) and website content (the policy
text in direct mode) as data the extension transmits, since both leave the extension for the endpoint you
choose.
