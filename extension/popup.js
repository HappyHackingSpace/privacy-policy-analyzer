import {
  CLIENT_HEADERS,
  DEFAULT_API,
  DOC_LABELS,
  DOC_TYPES,
  analyzeUrl,
  changeSummary,
  errorMessage,
  gradeClass,
  quoteLink,
  siteFromUrl,
  worstCategories,
} from "./lib.js";
import { loadPage } from "./browser.js";
import { DEFAULT_DIRECT, analyzeDirect, directOrigins } from "./direct.js";

const ext = globalThis.browser ?? globalThis.chrome;

// Builds DOM nodes from text only: API data never goes through innerHTML.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  Object.assign(node, props);
  for (const child of children) {
    if (child != null) node.append(child);
  }
  return node;
}

async function apiBase() {
  const { apiBase } = await ext.storage.sync.get({ apiBase: DEFAULT_API });
  return apiBase;
}

async function fetchReport(base, site, docType, tosdr) {
  let resp;
  try {
    resp = await fetch(analyzeUrl(base, site, docType, { tosdr }), { headers: CLIENT_HEADERS });
  } catch {
    return { error: errorMessage(0, null, base) };
  }
  const body = await resp.json().catch(() => null);
  return resp.ok ? { report: body } : { error: errorMessage(resp.status, body, base) };
}

function renderQuote(docUrl, quote) {
  const quoteEl = el("p", { className: "quote", textContent: `“${quote}”` });
  const href = quoteLink(docUrl, quote);
  if (!href) return quoteEl;
  return el("a", { className: "quote-link", href, target: "_blank", rel: "noopener", title: "Show this passage in the document" }, quoteEl);
}

function renderCard(docType, { report, error }) {
  const card = el("section", { className: "card" });
  if (error) {
    card.append(el("h2", {}, DOC_LABELS[docType]), el("p", { className: "error", textContent: error }));
    return card;
  }
  const grade = report.grade || "N/A";
  card.append(
    el(
      "h2",
      {},
      el("span", { className: `grade ${gradeClass(grade)}`, textContent: grade.length === 1 ? grade : "?" }),
      `${DOC_LABELS[docType]}: ${Math.round(report.overall_score)}/100`,
    ),
  );
  const facts = [`${report.red_flags?.length ?? 0} red flag(s)`];
  if (typeof report.disclosure_coverage === "number") {
    facts.push(`${Math.round(report.disclosure_coverage * 100)}% of GDPR disclosures found`);
  }
  if (typeof report.ccpa_disclosure_coverage === "number") {
    facts.push(`${Math.round(report.ccpa_disclosure_coverage * 100)}% of CCPA disclosures`);
  }
  card.append(el("p", { className: "muted", textContent: facts.join(" · ") }));
  const clauses = report.clauses || [];
  if (clauses.length) {
    card.append(
      el(
        "ul",
        { className: "clauses" },
        ...clauses.map((c) =>
          el(
            "li",
            { className: `clause ${c.polarity}` },
            el("strong", { textContent: c.label }),
            renderQuote(report.resolved_url, c.evidence),
            ...(c.law ? [el("div", { className: "muted law", textContent: c.law })] : []),
          ),
        ),
      ),
    );
  }
  const change = changeSummary(report.changes);
  if (change) card.append(el("p", { className: "change", textContent: change }));
  for (const risk of worstCategories(report.category_scores)) {
    card.append(
      el(
        "div",
        { className: "risk" },
        el("strong", { textContent: `${risk.label}: ${risk.score}/10` }),
        risk.quote ? renderQuote(report.resolved_url, risk.quote) : null,
      ),
    );
  }
  if (siteFromUrl(report.resolved_url)) {
    card.append(el("a", { href: report.resolved_url, target: "_blank", rel: "noopener", textContent: "Read the document" }));
  }
  return card;
}

function renderTosdr(info) {
  const line = document.getElementById("tosdr");
  if (typeof info?.error === "string") {
    line.textContent = info.error;
    return;
  }
  if (!info || !siteFromUrl(info.url)) return;
  line.replaceChildren(
    `ToS;DR community grade: ${info.grade ?? "not graded"} `,
    el("a", { href: info.url, target: "_blank", rel: "noopener", textContent: "(source, CC BY-SA)" }),
  );
}

// Loaded before the button is enabled: the click handler needs it synchronously for the permission request.
let shared;
async function loadShared() {
  const resp = await fetch(new URL("./shared.json", import.meta.url));
  return resp.json();
}

async function analyzeInExtension(site, settings, status) {
  const progress = {};
  return Promise.all(
    DOC_TYPES.map((dt) =>
      analyzeDirect(site, dt, settings, {
        shared,
        loadPage,
        onProgress: (text) => {
          progress[dt] = `${DOC_LABELS[dt]}: ${text}`;
          status.textContent = Object.values(progress).join(" ");
        },
      }),
    ),
  );
}

async function analyze(site, settings) {
  const docs = document.getElementById("docs");
  const button = document.getElementById("analyze");
  button.disabled = true;
  const status = el("p", { className: "muted", textContent: "Analyzing… the first run for a site can take a minute." });
  docs.replaceChildren(status);
  try {
    const results =
      settings.mode === "direct"
        ? await analyzeInExtension(site, settings, status)
        : await Promise.all(DOC_TYPES.map(async (dt, i) => fetchReport(await apiBase(), site, dt, i === 0)));
    docs.replaceChildren(...results.map((r, i) => renderCard(DOC_TYPES[i], r)));
    renderTosdr(results[0].report?.tosdr);
  } catch (err) {
    docs.replaceChildren(el("p", { className: "error", textContent: `Analysis failed: ${err.message}` }));
  } finally {
    button.disabled = false;
  }
}

function start(site, settings) {
  if (settings.mode !== "direct") return analyze(site, settings);
  // permissions.request must run straight from the click, before any await.
  let origins;
  try {
    origins = directOrigins(site, settings.llmBase, shared);
  } catch {
    document.getElementById("docs").replaceChildren(el("p", { className: "error", textContent: "Set a valid model endpoint in the settings." }));
    return;
  }
  ext.permissions.request({ origins }).then((granted) => {
    if (granted) return analyze(site, settings);
    document.getElementById("docs").replaceChildren(el("p", { className: "error", textContent: "Direct mode needs access to this site and to the model endpoint." }));
  });
}

async function main() {
  document.getElementById("options").addEventListener("click", (e) => {
    e.preventDefault();
    ext.runtime.openOptionsPage();
  });
  const [tab] = await ext.tabs.query({ active: true, currentWindow: true });
  const site = siteFromUrl(tab?.url);
  const siteLine = document.getElementById("site");
  const button = document.getElementById("analyze");
  if (!site) {
    siteLine.textContent = "Open a website to analyze its policies.";
    button.disabled = true;
    return;
  }
  siteLine.textContent = site;
  const { direct } = await ext.storage.local.get({ direct: DEFAULT_DIRECT });
  const settings = { ...DEFAULT_DIRECT, ...direct };
  shared = await loadShared();
  // Explicit click only: each uncached analysis costs LLM tokens.
  button.addEventListener("click", () => start(site, settings));
}

main();
