// Direct mode: find, fetch, and analyze the site's document in the extension itself,
// with the user's own OpenAI-compatible endpoint (OpenAI, Ollama, Gemini's OpenAI
// endpoint, ...). No server needed. Page loading and the model call are injected,
// so the flow is unit-tested without a browser.

import {
  buildAskPrompt,
  buildReport,
  buildUserPrompt,
  capChunks,
  checkAnswer,
  readingTime,
  isDocumentLike,
  rankCandidates,
  selectPassages,
  splitIntoChunks,
} from "./pipeline.js";

export const DEFAULT_DIRECT = { mode: "server", llmBase: "https://api.openai.com/v1", model: "gpt-4o-mini", apiKey: "" };
// How many candidate pages to try before giving up, and parallel model calls.
const MAX_PAGES = 8;
const CONCURRENCY = 3;
const RETRIES = 3;

// Same text, model and prompt give the same scores, so a repeat analysis comes from
// storage instead of costing a minute and the model's tokens (like the Python cache).
async function resultKey(docType, text, settings, shared) {
  const canonical = text.normalize("NFKC").replace(/\s+/g, " ").trim();
  const material = JSON.stringify([docType, settings.llmBase, settings.model, shared, canonical]);
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(material));
  return `result:${[...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("")}`;
}

/** Same rule as thirdparty.registrable_domain (its country second levels come from shared.json). */
export function registrableDomain(host, shared) {
  const labels = String(host).toLowerCase().replace(/\.$/, "").split(".");
  if (labels.length >= 3 && labels.at(-1).length === 2 && shared.second_level_labels.includes(labels.at(-2))) {
    return labels.slice(-3).join(".");
  }
  return labels.slice(-2).join(".");
}

/** Host permissions direct mode needs: the site's domain and subdomains, plus the model endpoint. */
export function directOrigins(site, llmBase, shared) {
  const domain = registrableDomain(new URL(site).hostname, shared);
  // Explicit schemes: each pattern must fall inside one of the manifest's optional host patterns.
  const sitePatterns = ["https", "http"].flatMap((s) => [`${s}://${domain}/*`, `${s}://*.${domain}/*`]);
  return [...sitePatterns, `${new URL(llmBase).origin}/*`];
}

/** Normalize the endpoint base URL (keeps the path, e.g. /v1); throws on anything but http(s). */
export function normalizeLlmBase(value) {
  const url = new URL(String(value || "").trim());
  if (url.protocol !== "http:" && url.protocol !== "https:") throw new Error("Endpoint URL must start with http:// or https://");
  return url.href.replace(/\/+$/, "");
}

/** Candidate document URLs, best first: the page itself if it already is one, ranked links, common paths. */
export async function candidateUrls(site, profile, loadPage, shared) {
  if (isDocumentLike(new URL(site).pathname, profile)) return [site];
  const origin = new URL(site).origin;
  const home = await loadPage(origin);
  const domain = registrableDomain(new URL(site).hostname, shared);
  const sameSite = (url) => registrableDomain(new URL(url).hostname, shared) === domain;
  const ranked = home ? rankCandidates(home.links, profile, sameSite).map((c) => c.url) : [];
  return [...new Set([...ranked, ...profile.common_paths.map((p) => origin + p)])];
}

async function findDocument(site, profile, shared, loadPage) {
  for (const url of (await candidateUrls(site, profile, loadPage, shared)).slice(0, MAX_PAGES)) {
    const page = await loadPage(url);
    if (page && page.text.length >= shared.min_document_chars) return page;
  }
  return null;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** callModel's answer for a reply cut off at the token limit: kept apart from other unusable replies so the user learns why. */
export const TRUNCATED = Symbol("truncated");

/** One chat completion as a JSON object, TRUNCATED, or null for an unusable reply. Throws on configuration errors. */
export async function callModel(settings, system, user, shared, fetchImpl = fetch, wait = sleep) {
  for (let attempt = 0; ; attempt++) {
    const resp = await fetchImpl(`${settings.llmBase}/chat/completions`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(settings.apiKey ? { Authorization: `Bearer ${settings.apiKey}` } : {}) },
      body: JSON.stringify({
        model: settings.model,
        messages: [
          { role: "system", content: system },
          { role: "user", content: user },
        ],
        temperature: 0,
        max_tokens: shared.max_reply_tokens,
        response_format: { type: "json_object" },
      }),
    });
    if ((resp.status === 429 || resp.status >= 500) && attempt < RETRIES - 1) {
      await wait(2000 * 2 ** attempt);
      continue;
    }
    if (!resp.ok) throw new Error(`The model endpoint returned HTTP ${resp.status}. Check the URL, model, and key in the settings.`);
    const choice = (await resp.json())?.choices?.[0];
    if (!choice) return null;
    // A reply cut off at the token limit is not valid JSON.
    if (choice.finish_reason === "length") return TRUNCATED;
    try {
      const parsed = JSON.parse(choice.message?.content ?? "");
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : null;
    } catch {
      return null;
    }
  }
}

async function mapLimited(items, limit, fn) {
  const out = new Array(items.length);
  let next = 0;
  let failed = false;
  const worker = async () => {
    // After one failure (a bad key, a wrong model), stop: further calls would fail too and cost tokens.
    while (next < items.length && !failed) {
      const i = next++;
      try {
        out[i] = await fn(items[i], i);
      } catch (err) {
        failed = true;
        throw err;
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return out;
}

/**
 * Analyze one document type of a site. Returns {report} in the HTTP API's "detailed"
 * shape, or {error} with a message for the user.
 * deps: {shared, loadPage(url) -> {url, text, links} | null, fetch, onProgress(text)}.
 */
export async function analyzeDirect(site, docType, settings, deps) {
  const { shared, loadPage, onProgress = () => {} } = deps;
  const profile = shared.discovery[docType];
  onProgress("Finding the document…");
  const doc = await findDocument(site, profile, shared, loadPage);
  if (!doc) return { error: "Could not find or fetch the document on this site." };
  const key = deps.cache && (await resultKey(docType, doc.text, settings, shared));
  // Like the Python cache, only the model's replies are stored: the report is rebuilt
  // from them, so it carries this site's document URL and today's checks.
  const stored = key && (await deps.cache.get(key));
  const { chunk_size, chunk_overlap, max_chunks } = shared.analysis;
  const chunks = capChunks(splitIntoChunks(doc.text, chunk_size, chunk_overlap), max_chunks);
  let done = 0;
  let replies = stored?.replies;
  if (!replies) {
    try {
      replies = await mapLimited(chunks, CONCURRENCY, async (chunk) => {
        const reply = await callModel(settings, shared.system_prompt, buildUserPrompt(chunk, docType, shared), shared, deps.fetch, deps.sleep);
        onProgress(`Analyzed ${++done} of ${chunks.length} part(s)…`);
        return reply;
      });
    } catch (err) {
      return { error: err.message };
    }
  }
  // An empty object counts as no reply, as in Python, where {} is falsy.
  const valid = replies.filter((r) => r && r !== TRUNCATED && Object.keys(r).length);
  if (!valid.length) {
    if (replies.includes(TRUNCATED)) {
      return {
        error: `Every model reply hit the ${shared.max_reply_tokens}-token limit. Reasoning models spend it on hidden thinking; pick a model without a thinking phase.`,
      };
    }
    return { error: "The model returned no usable scores." };
  }
  const report = {
    doc_type: docType,
    url: site,
    resolved_url: doc.url,
    model: settings.model,
    num_chunks: chunks.length,
    valid_chunks: valid.length,
    ...buildReport(valid, doc.text, docType, shared),
    reading: readingTime(doc.text, shared),
    cached: Boolean(stored),
  };
  // Only complete runs are stored: a partial one would pin a degraded score.
  if (key && !stored && valid.length === chunks.length) await deps.cache.set(key, { replies: valid });
  return { report };
}

/**
 * Answer one question from a site's document. Returns {answer} in the HTTP API's /v1/ask
 * shape, or {error} with a message for the user. deps as for analyzeDirect.
 */
export async function askDirect(site, docType, question, settings, deps) {
  const { shared, loadPage, onProgress = () => {} } = deps;
  onProgress("Finding the document…");
  const doc = await findDocument(site, shared.discovery[docType], shared, loadPage);
  if (!doc) return { error: "Could not find or fetch the document on this site." };
  onProgress("Reading the relevant parts…");
  const prompt = buildAskPrompt(question, selectPassages(doc.text, question, shared), shared);
  let reply;
  try {
    reply = await callModel(settings, shared.ask.system, prompt, shared, deps.fetch, deps.sleep);
  } catch (err) {
    return { error: err.message };
  }
  if (reply === TRUNCATED) {
    return {
      error: `The model's reply hit the ${shared.max_reply_tokens}-token limit. Reasoning models spend it on hidden thinking; pick a model without a thinking phase.`,
    };
  }
  return {
    answer: {
      status: "ok",
      question,
      doc_type: docType,
      url: site,
      resolved_url: doc.url,
      model: settings.model,
      ...checkAnswer(reply, doc.text, shared),
    },
  };
}
