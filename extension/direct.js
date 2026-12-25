// Direct mode: find, fetch, and analyze the site's document in the extension itself,
// with the user's own OpenAI-compatible endpoint (OpenAI, Ollama, Gemini's OpenAI
// endpoint, ...). No server needed. Page loading and the model call are injected,
// so the flow is unit-tested without a browser.

import {
  buildAskPrompt,
  buildFlowsPrompt,
  buildReport,
  buildSearchPrompt,
  buildUserPrompt,
  capChunks,
  checkAnswer,
  flowsParts,
  parseFlows,
  pathPart,
  readingTime,
  salvageReply,
  isArticleSlug,
  isDocumentLike,
  namesDocument,
  rankCandidates,
  scoreCandidate,
  rankPassages,
  readsLike,
  searchQuestion,
  splitIntoChunks,
  summarizeFlows,
  urlPriority,
} from "./pipeline.js";

export const DEFAULT_DIRECT = { mode: "server", llmBase: "https://api.openai.com/v1", model: "gpt-4o-mini", apiKey: "", flows: false };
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

/** The site's own name as policies spell it in companies' names (clause.flows._service_name). */
export function serviceName(site, shared) {
  let host;
  try {
    host = new URL(site).hostname;
  } catch {
    return null;
  }
  const label = host ? registrableDomain(host, shared).split(".")[0] : "";
  return [...label].length >= 3 ? label : null;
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

const sameSiteAs = (site, shared) => {
  const domain = registrableDomain(new URL(site).hostname, shared);
  return (url) => registrableDomain(new URL(url).hostname, shared) === domain;
};

/** Candidate links ({url, text}), best first: the page itself if it already is one (given: true), ranked links, common paths. */
async function candidateLinks(site, profile, loadPage, shared) {
  const docType = Object.keys(shared.discovery).find((t) => shared.discovery[t] === profile);
  if (isDocumentLike(new URL(site).pathname, profile)) return [{ url: site, text: "", given: true }];
  const origin = new URL(site).origin;
  const home = await loadPage(origin);
  const ranked = home ? rankCandidates(home.links, profile, sameSiteAs(site, shared), { homeTies: { docType, discovery: shared.discovery } }) : [];
  const seen = new Set();
  return [...ranked, ...profile.common_paths.map((p) => ({ url: origin + p, text: "" }))].filter(
    ({ url }) => !seen.has(url) && seen.add(url),
  );
}

/** Candidate document URLs, best first: the page itself if it already is one, ranked links, common paths. */
export async function candidateUrls(site, profile, loadPage, shared) {
  return (await candidateLinks(site, profile, loadPage, shared)).map((c) => c.url);
}

// As discovery._HUB_MAX_CHARS: hubs measured under 2,100 characters, documents over 9,000.
const HUB_MAX_CHARS = 5000;
const MAX_HUB_TARGETS = 5;
const better = (a, b) => (a[0] - b[0] || a[1] - b[1] || a[2] - b[2]) < 0;
const withoutFragment = (url) => url.split("#")[0].replace(/\/+$/, "");

/**
 * As discovery._past_hub: a page reached only through the bare word ("Legal", "Privacy & terms")
 * is often a hub that links the document. Its clearly better links on the same host are tried,
 * and the first that loads with enough text wins; otherwise the page itself is kept.
 */
async function pastHub(link, page, docType, shared, loadPage, site) {
  const profile = shared.discovery[docType];
  const sameSite = sameSiteAs(site, shared);
  const score = scoreCandidate(link.url, link.text, profile, sameSite);
  const bare = urlPriority(docType, profile);
  // As discovery._past_hub: a label naming both documents ("Terms & Privacy Policy") is not strong.
  const label = String(link.text || "").toLowerCase();
  const both = Object.entries(shared.discovery).some(([t, p]) => t !== docType && urlPriority(label, p) <= urlPriority(t, p));
  const strongUrl = !isArticleSlug(link.url) && urlPriority(pathPart(link.url), profile) < bare;
  if (score[2] <= -2 || strongUrl || (score[1] < bare && !both)) return page;
  // Judged by where it landed: /terms may redirect to the privacy policy itself.
  const landed = page.url || link.url;
  const wrongType =
    Object.entries(shared.discovery).some(([t, p]) => t !== docType && namesDocument(landed, p, t)) &&
    !namesDocument(landed, profile, docType);
  if (page.text.length >= HUB_MAX_CHARS && !wrongType) return page;
  const here = withoutFragment(landed);
  const hosts = new Set([new URL(landed).hostname, new URL(site).hostname]);
  const targets = rankCandidates(page.links || [], profile, sameSite)
    .filter(({ url }) => withoutFragment(url) !== here && hosts.has(new URL(url).hostname))
    .filter(({ url, text }) => better(scoreCandidate(url, text, profile, sameSite), score))
    .slice(0, MAX_HUB_TARGETS);
  // All started at once, taken in rank order: a slow lower-ranked page does not hold up a ready one.
  const loading = targets.map(({ url }) => loadPage(url).then((p) => usable(url, p, shared)));
  for (const pending of loading) {
    const target = await pending;
    if (target) return target;
  }
  return page;
}

// As fetching._ERROR_PAGE: paypal.com answers a missing /terms with a 200 on /workingcapital/error?type=404.
const ERROR_PAGE = /(?:^|[/_.?=&-])(?:404|not[-_]?found|error)(?:$|[/_.?=&-])/i;

/** As fetching._redirected_to_error: true when the page landed elsewhere, on a URL that names an error. */
export function redirectedToError(requested, page) {
  if (!page.url || withoutFragment(page.url) === withoutFragment(requested)) return false;
  const landed = new URL(page.url);
  return ERROR_PAGE.test(landed.pathname) || ERROR_PAGE.test(landed.search.slice(1));
}

/** The loaded page if it can be the document: enough text, and not an error page reached by redirect. */
function usable(url, page, shared) {
  return page && page.text.length >= shared.min_document_chars && !redirectedToError(url, page) ? page : null;
}

/** The site's document page ({url, text, links}) for docType, or null. */
export async function findDocument(site, docType, shared, loadPage) {
  const profile = shared.discovery[docType];
  for (const link of (await candidateLinks(site, profile, loadPage, shared)).slice(0, MAX_PAGES)) {
    const page = await loadPage(link.url);
    if (!page || redirectedToError(link.url, page)) continue;
    // The hub step comes before the length check: a short hub still links the document.
    const doc = link.given ? page : await pastHub(link, page, docType, shared, loadPage, site);
    if (doc !== page) return doc; // a hub's target, already checked by usable()
    if (usable(link.url, page, shared)) return page;
  }
  return null;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** callModel's answer for a reply cut off at the token limit: kept apart from other unusable replies so the user learns why. */
export const TRUNCATED = Symbol("truncated");

/** One chat completion as a JSON object, TRUNCATED, or null for an unusable reply. Throws on configuration errors. */
/** A reply cut off at the token limit, with its text, for callers that ask for it (partial: true). */
export class CutOff {
  constructor(text) {
    this.text = text;
  }
}

export async function callModel(settings, system, user, shared, fetchImpl = fetch, wait = sleep, { partial = false } = {}) {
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
    if (choice.finish_reason === "length") return partial ? new CutOff(choice.message?.content ?? "") : TRUNCATED;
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
/**
 * The policy's data practices (clause.flows.extract_flows): one model call per part, with
 * stored replies reused. Never throws: a failing call makes its part count as failed, and the
 * replies come back for storing only when every part got one.
 */
async function extractFlowsDirect(text, site, settings, deps, storedReplies) {
  const { shared } = deps;
  const parts = flowsParts(text, shared);
  let replies = Array.isArray(storedReplies) && storedReplies.length === parts.length ? storedReplies : null;
  if (!replies) {
    // A long policy has up to max_parts parts: a few at a time, as the chunks are scored.
    replies = await mapLimited(parts, CONCURRENCY, async (part) => {
      try {
        const prompt = buildFlowsPrompt(part, shared);
        const reply = await callModel(settings, shared.flows.system, prompt, shared, deps.fetch, deps.sleep, { partial: true });
        // Small models can loop on one entry until the limit; the entries before it still count.
        const usable = reply instanceof CutOff ? salvageReply(reply.text) : reply;
        return usable && Array.isArray(usable.practices) ? usable : null;
      } catch {
        return null;
      }
    });
  }
  const own = serviceName(site, shared);
  const outcomes = replies.map((reply, i) => (reply ? [parseFlows(reply, parts[i], own, shared), Boolean(reply.cut_off)] : null));
  // A reply recovered from a cut-off one is not stored: a higher token limit may finish it.
  const storable = replies.every((r) => r && !r.cut_off);
  return { flows: summarizeFlows(outcomes, text, shared), replies: storable ? replies : null };
}

export async function analyzeDirect(site, docType, settings, deps) {
  const { shared, loadPage, onProgress = () => {} } = deps;
  const profile = shared.discovery[docType];
  onProgress("Finding the document…");
  const doc = await findDocument(site, docType, shared, loadPage);
  if (!doc) return { error: "Could not find or fetch the document on this site." };
  const key = deps.cache && (await resultKey(docType, doc.text, settings, shared));
  // Like the Python cache, only the model's replies are stored: the report is rebuilt
  // from them, so it carries this site's document URL and today's checks.
  const stored = key && (await deps.cache.get(key));
  // Runs while the chunks are scored, as in Python; it never rejects.
  const flowsJob =
    docType === "privacy" && settings.flows ? extractFlowsDirect(doc.text, site, settings, deps, stored?.flows) : null;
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
  const extracted = flowsJob && (await flowsJob);
  if (extracted) report.data_flows = extracted.flows;
  // Only complete runs are stored: a partial one would pin a degraded score.
  const complete = valid.length === chunks.length;
  const newFlows = extracted?.replies && extracted.replies !== stored?.flows ? extracted.replies : null;
  if (key && complete && (!stored || newFlows)) {
    await deps.cache.set(key, { replies: valid, ...((newFlows ?? stored?.flows) ? { flows: newFlows ?? stored.flows } : {}) });
  }
  return { report };
}

/**
 * Answer one question from a site's document. Returns {answer} in the HTTP API's /v1/ask
 * shape, or {error} with a message for the user. deps as for analyzeDirect.
 */
export async function askDirect(site, docType, question, settings, deps) {
  const { shared, loadPage, onProgress = () => {} } = deps;
  onProgress("Finding the document…");
  const doc = await findDocument(site, docType, shared, loadPage);
  if (!doc) return { error: "Could not find or fetch the document on this site." };
  onProgress("Reading the relevant parts…");
  const { passage_size, passage_overlap, passages } = shared.ask;
  const chunks = splitIntoChunks(doc.text, passage_size, passage_overlap);
  let search = question;
  // Passages are picked by the question's words, so a question in another language than the
  // document matches nothing and would get the first passages. A short document goes whole.
  if (chunks.length > passages && !readsLike(question, chunks, shared)) {
    try {
      const prompt = buildSearchPrompt(question, doc.text, shared);
      const rewritten = await callModel(settings, shared.ask.search_system, prompt, shared, deps.fetch, deps.sleep);
      const found = rewritten === TRUNCATED ? null : searchQuestion(rewritten, shared);
      // Both together, so a rewrite that drops a word of the question cannot lose its passage.
      if (found) search = `${question} ${found}`;
    } catch {
      // The answer call reports endpoint errors; a failed rewrite only means plain passage picking.
    }
  }
  const excerpts = rankPassages(chunks, search, passages, shared).map((i) => chunks[i]);
  const prompt = buildAskPrompt(question, excerpts, shared);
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
