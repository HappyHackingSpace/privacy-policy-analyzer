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
  card.append(el("p", { className: "muted", textContent: facts.join(" · ") }));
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

async function analyze(site) {
  const docs = document.getElementById("docs");
  const button = document.getElementById("analyze");
  button.disabled = true;
  docs.replaceChildren(el("p", { className: "muted", textContent: "Analyzing… the first run for a site can take a minute." }));
  const base = await apiBase();
  const results = await Promise.all(DOC_TYPES.map((dt, i) => fetchReport(base, site, dt, i === 0)));
  docs.replaceChildren(...results.map((r, i) => renderCard(DOC_TYPES[i], r)));
  renderTosdr(results[0].report?.tosdr);
  button.disabled = false;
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
  // Explicit click only: each uncached analysis costs LLM tokens on the API side.
  button.addEventListener("click", () => analyze(site));
}

main();
