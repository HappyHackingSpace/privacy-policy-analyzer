// Pure helpers shared by the popup and options pages (unit-tested with node --test).

export const DEFAULT_API = "http://127.0.0.1:8000";
// The API refuses requests without it, so other web pages cannot trigger analyses.
export const CLIENT_HEADERS = { "X-Clause-Client": "extension" };
export const DOC_TYPES = ["privacy", "terms"];
export const DOC_LABELS = { privacy: "Privacy policy", terms: "Terms of service" };

/** Origin of an http(s) page, or null for browser-internal pages (chrome://, about:, file:). */
export function siteFromUrl(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.origin : null;
}

/** Normalize a user-entered API base URL; throws on anything but http(s). */
export function normalizeApiBase(value) {
  const parsed = new URL(String(value || "").trim());
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("API URL must start with http:// or https://");
  }
  return parsed.origin;
}

export function analyzeUrl(apiBase, site, docType, { tosdr = false, flows = false } = {}) {
  const url = new URL("/v1/analyze", apiBase);
  url.searchParams.set("url", site);
  url.searchParams.set("doc_type", docType);
  url.searchParams.set("report", "detailed");
  if (tosdr) url.searchParams.set("tosdr", "true");
  // The API lists data practices for privacy policies only.
  if (flows && docType === "privacy") url.searchParams.set("flows", "true");
  return url.toString();
}

export const STORE_NAMES = { app_store: "App Store", google_play: "Google Play" };

/** The app on an App Store or Google Play page, or null (same rules as clause.stores.parse_store_url). */
export function storeApp(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  const host = parsed.hostname.toLowerCase();
  if (host === "apps.apple.com" || host === "itunes.apple.com") {
    const m = parsed.pathname.match(/\/id(\d+)/);
    return m ? { store: "app_store", appId: m[1] } : null;
  }
  if (host === "play.google.com") {
    const id = parsed.searchParams.get("id") || "";
    return /^[A-Za-z]\w*(\.\w+)+$/.test(id) ? { store: "google_play", appId: id } : null;
  }
  return null;
}

/** GET /v1/app with check=true: the label, the policy's grade, and what the label leaves out. */
export function appUrl(apiBase, pageUrl) {
  const url = new URL("/v1/app", apiBase);
  url.searchParams.set("url", pageUrl);
  url.searchParams.set("check", "true");
  return url.toString();
}

const LABEL_SECTIONS = {
  tracking: "Used to track you",
  linked: "Linked to you",
  not_linked: "Not linked to you",
  not_collected: "Not collected",
  shared: "Shared with third parties",
  collected: "Collected",
};

/** One {title, items} per label section; Play items name the data types under each category. */
export function labelSections(report) {
  return Object.entries(report?.sections || {}).map(([key, cats]) => ({
    title: LABEL_SECTIONS[key] ?? humanize(key),
    items: cats.map((c) => (c.data_types ? `${c.category}: ${c.data_types.map((d) => d.name).join(", ")}` : c.category)),
  }));
}

/** The question goes in the body: servers log request URLs, and a question can be personal. */
export function askRequest(apiBase, site, docType, question) {
  return {
    url: new URL("/v1/ask", apiBase).toString(),
    init: {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: site, doc_type: docType, q: question }),
    },
  };
}

/** Short label for an answer's verdict, or null for open questions and unanswered ones. */
export function verdictLabel(answer) {
  const labels = { yes: "Yes", no: "No", partly: "Partly" };
  return answer?.found && Object.hasOwn(labels, answer.verdict) ? labels[answer.verdict] : null;
}

export function gradeClass(grade) {
  return /^[A-E]$/.test(grade || "") ? `grade-${grade.toLowerCase()}` : "grade-na";
}

export function humanize(key) {
  const text = String(key).replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The n lowest-scoring categories the document actually addresses. */
export function worstCategories(categoryScores, n = 3) {
  return Object.entries(categoryScores || {})
    .filter(([, v]) => v && v.class !== "not_addressed")
    .sort(([, a], [, b]) => a.score - b.score)
    .slice(0, n)
    .map(([key, v]) => ({ key, label: humanize(key), score: v.score, cls: v.class, quote: (v.evidence || [])[0] || null }));
}

/** User-facing text for a failed API call. */
export function errorMessage(status, body, apiBase) {
  if (status === 0) return `Cannot reach the API at ${apiBase}. Start it with "clause serve" or set its URL in the options.`;
  if (status === 429) return "Rate limit reached on the API. Try again later.";
  if (status === 400) return "This site cannot be analyzed (only public http(s) sites are allowed).";
  const reason = body && body.detail && typeof body.detail === "object" ? body.detail.reason : null;
  if (reason === "fetch_failed") return "Could not fetch the document from the site.";
  if (reason === "not_found") return "This site links no such document. Open the document itself and try again.";
  if (reason === "no_valid_scores") return "The model returned no usable scores.";
  if (reason === "reply_limit") return "The model's replies hit the server's token limit.";
  return `The API returned an error (HTTP ${status}).`;
}

/** One-line summary of a change report, or null when there is nothing to say. */
export function changeSummary(changes) {
  if (!changes || !changes.changed) return null;
  const since = (changes.since || "").slice(0, 10);
  let text = `Changed since ${since}: +${changes.added_count} / -${changes.removed_count} sentences (was ${changes.previous_grade ?? "?"}).`;
  const labels = (list) => (list || []).map((c) => c.label).join(", ");
  if (labels(changes.clauses_added)) text += ` Now: ${labels(changes.clauses_added)}.`;
  if (labels(changes.clauses_removed)) text += ` No longer found: ${labels(changes.clauses_removed)}.`;
  return text;
}

// Text fragments match whole words; a start and end anchor survive small
// differences in the middle of long quotes better than the full sentence does.
const FRAGMENT_WORDS = 5;

function fragmentPart(words) {
  // "-", "," and "&" are text-fragment syntax, so they must be percent-encoded.
  return encodeURIComponent(words.join(" ")).replace(/[-,&]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`);
}

/** Link that opens the document scrolled to the quote and highlighted, or null. */
export function quoteLink(docUrl, quote) {
  if (!siteFromUrl(docUrl)) return null;
  const words = String(quote || "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return null;
  const url = new URL(docUrl);
  const text =
    words.length <= FRAGMENT_WORDS * 2
      ? fragmentPart(words)
      : `${fragmentPart(words.slice(0, FRAGMENT_WORDS))},${fragmentPart(words.slice(-FRAGMENT_WORDS))}`;
  url.hash = "";
  return `${url.toString()}#:~:text=${text}`;
}

/**
 * Direct-mode results in extension storage, newest `limit` kept: the model's replies
 * (scores, rationales, quotes) under a hash key, next to the settings, so clearing
 * touches only them.
 */
export function resultStore(area, limit = 50, now = Date.now) {
  const isResult = (k) => k.startsWith("result:");
  return {
    async get(key) {
      const { [key]: hit } = await area.get(key);
      return hit?.value;
    },
    async set(key, value) {
      await area.set({ [key]: { value, at: now() } });
      const all = await area.get(null);
      const keys = Object.keys(all).filter(isResult).sort((a, b) => all[a].at - all[b].at);
      if (keys.length > limit) await area.remove(keys.slice(0, keys.length - limit));
    },
    async clear() {
      await area.remove(Object.keys(await area.get(null)).filter(isResult));
    },
  };
}

/**
 * Rows for a data_flows report, one per kind of data in the catalog's order: its label, the
 * purposes and recipients (named companies included), and each quote with the claims it backs.
 * ``tables`` is shared.flows (key -> label for data, purposes and recipients).
 */
export function flowRows(dataFlows, tables) {
  const rows = new Map();
  const label = (table, key) => table[key] ?? key;
  for (const practice of dataFlows?.practices || []) {
    const purposes = (practice.purposes || []).map((k) => label(tables.purposes, k));
    const recipients = [...(practice.recipients || []).map((k) => label(tables.recipients, k)), ...(practice.named || [])];
    for (const data of practice.data || []) {
      if (!rows.has(data)) rows.set(data, { purposes: new Set(), recipients: new Set(), quotes: new Map() });
      const row = rows.get(data);
      for (const p of purposes) row.purposes.add(p);
      for (const r of recipients) row.recipients.add(r);
      if (practice.quote) {
        const claims = row.quotes.get(practice.quote) || new Set();
        for (const c of [...purposes, ...recipients]) claims.add(c);
        row.quotes.set(practice.quote, claims);
      }
    }
  }
  const order = Object.keys(tables.data);
  const rank = (key) => (order.includes(key) ? order.indexOf(key) : order.length);
  return [...rows.entries()]
    .sort(([a], [b]) => rank(a) - rank(b))
    .map(([key, row]) => ({
      label: label(tables.data, key),
      purposes: [...row.purposes],
      recipients: [...row.recipients],
      quotes: [...row.quotes.entries()].map(([quote, claims]) => ({ quote, claims: [...claims] })),
    }));
}
