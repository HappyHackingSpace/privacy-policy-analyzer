import {
  CLIENT_HEADERS,
  DEFAULT_API,
  DOC_LABELS,
  DOC_TYPES,
  STORE_NAMES,
  analyzeUrl,
  appUrl,
  askRequest,
  changeSummary,
  errorMessage,
  flowRows,
  gradeClass,
  labelSections,
  quoteLink,
  resultStore,
  siteFromUrl,
  storeApp,
  verdictLabel,
  worstCategories,
} from "./lib.js";
import { loadPage } from "./browser.js";
import { DEFAULT_DIRECT, analyzeDirect, askDirect, directOrigins } from "./direct.js";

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

async function fetchReport(base, site, docType, tosdr, flows) {
  let resp;
  try {
    resp = await fetch(analyzeUrl(base, site, docType, { tosdr, flows }), { headers: CLIENT_HEADERS });
  } catch {
    return { error: errorMessage(0, null, base) };
  }
  const body = await resp.json().catch(() => null);
  return resp.ok ? { report: body } : { error: errorMessage(resp.status, body, base) };
}

async function fetchAnswer(base, site, docType, question) {
  let resp;
  try {
    const { url, init } = askRequest(base, site, docType, question);
    resp = await fetch(url, { ...init, headers: { ...init.headers, ...CLIENT_HEADERS } });
  } catch {
    return { error: errorMessage(0, null, base) };
  }
  const body = await resp.json().catch(() => null);
  return resp.ok ? { answer: body } : { error: errorMessage(resp.status, body, base) };
}

function renderQuote(docUrl, quote) {
  const quoteEl = el("p", { className: "quote", textContent: `“${quote}”` });
  const href = quoteLink(docUrl, quote);
  if (!href) return quoteEl;
  return el("a", { className: "quote-link", href, target: "_blank", rel: "noopener", title: "Show this passage in the document" }, quoteEl);
}

/** Why the data-type comparison may be incomplete (clause.stores.flows_note), or null. */
function flowsNote(policy) {
  const flows = policy?.data_flows;
  if (!flows) return null;
  if (flows.status === "failed") return "The policy's data practices could not be read, so kinds of data were not compared.";
  if ((flows.failed_parts || 0) + (flows.cut_parts || 0) || flows.truncated) {
    return "Part of the policy's data practices could not be read, so the data-type comparison may be incomplete.";
  }
  return null;
}

function renderFlows(report) {
  const flows = report.data_flows;
  const rows = flowRows(flows, shared.flows);
  const section = el("div", { className: "flows" }, el("h3", { textContent: "What it collects, why, and who gets it" }));
  for (const row of rows) {
    const uses = row.purposes.length ? row.purposes.join(", ") : "purpose not stated";
    const goesTo = row.recipients.length ? `shared with ${row.recipients.join(", ")}` : "kept by the service";
    section.append(
      el(
        "details",
        { className: "flow" },
        el("summary", {}, el("strong", { textContent: row.label }), el("span", { className: "muted", textContent: ` ${uses}; ${goesTo}` })),
        ...row.quotes.flatMap(({ quote, claims }) => [
          renderQuote(report.resolved_url, quote),
          ...(claims.length ? [el("div", { className: "muted claims", textContent: claims.join(", ") })] : []),
        ]),
      ),
    );
  }
  const notes = [];
  if (flows.status === "failed") notes.push("The model gave no usable list of data practices.");
  else if (flows.failed_parts) notes.push(`${flows.failed_parts} part(s) got no usable reply, so this list may be incomplete.`);
  if (flows.cut_parts) notes.push(`${flows.cut_parts} reply(ies) hit the model's output limit, so this list may be incomplete.`);
  if (flows.rejected) notes.push(`${flows.rejected} left out: their quotes were not found in the text.`);
  if (flows.unclear) notes.push(`${flows.unclear} left out: the model listed nearly every category.`);
  if (flows.truncated) notes.push("The policy is longer than the part read.");
  if (!rows.length && !notes.length) notes.push("No data practices found.");
  for (const note of notes) section.append(el("p", { className: "muted", textContent: note }));
  return section;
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
  if (report.reading?.words) facts.push(`${report.reading.minutes} min read`);
  if (report.cached) facts.push("text unchanged, earlier result reused");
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
  if (report.data_flows) card.append(renderFlows(report));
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

function renderAppCard(app, { report, error }) {
  const card = el("section", { className: "card" });
  if (error) {
    card.append(el("h2", {}, `${STORE_NAMES[app.store]} label`), el("p", { className: "error", textContent: error }));
    return card;
  }
  card.append(el("h2", {}, `${report.name || app.appId}: ${STORE_NAMES[app.store]} label`));
  for (const section of labelSections(report)) {
    card.append(
      el("div", { className: "label-section" }, el("strong", { textContent: section.title }), el("p", { className: "muted", textContent: section.items.join(" · ") || "None declared" })),
    );
  }
  const policy = report.policy;
  if (policy?.status === "ok") {
    const grade = policy.grade || "N/A";
    card.append(
      el(
        "h2",
        {},
        el("span", { className: `grade ${gradeClass(grade)}`, textContent: grade.length === 1 ? grade : "?" }),
        "Privacy policy",
      ),
    );
    const mismatches = report.mismatches || [];
    card.append(
      el("p", {
        className: "muted",
        textContent: mismatches.length
          ? "The policy says this, but the label does not declare it:"
          : "No mismatch found between the label and what the policy says.",
      }),
    );
    const note = flowsNote(report.policy);
    if (note) card.append(el("p", { className: "muted", textContent: note }));
    if (mismatches.length) {
      card.append(
        el(
          "ul",
          { className: "clauses" },
          ...mismatches.map((m) =>
            el(
              "li",
              { className: "clause bad" },
              el("strong", { textContent: m.label }),
              renderQuote(policy.url, m.evidence),
              el("div", { className: "muted law", textContent: `Label: ${m.store_label}` }),
            ),
          ),
        ),
      );
    }
  } else if (policy) {
    card.append(el("p", { className: "muted", textContent: `Policy not analyzed (${policy.reason}).` }));
  }
  const policyUrl = policy?.url || report.policy_url;
  if (siteFromUrl(policyUrl)) {
    card.append(el("a", { href: policyUrl, target: "_blank", rel: "noopener", textContent: "Read the privacy policy" }));
  }
  return card;
}

async function checkApp(app, pageUrl, settings) {
  const docs = document.getElementById("docs");
  const button = document.getElementById("analyze");
  if (settings.mode === "direct") {
    // Direct mode reads pages through the browser, and store pages need the server's parser.
    docs.replaceChildren(el("p", { className: "error", textContent: "Checking an app's store label needs the Clause server; switch to server mode in the settings." }));
    return;
  }
  button.disabled = true;
  docs.replaceChildren(el("p", { className: "muted", textContent: "Reading the store label and the app's privacy policy…" }));
  const base = await apiBase();
  let result;
  try {
    const resp = await fetch(appUrl(base, pageUrl), { headers: CLIENT_HEADERS });
    const body = await resp.json().catch(() => null);
    if (resp.ok) result = { report: body };
    else if (resp.status === 503) result = { error: "The store page could not be read. Try again later." };
    else result = { error: errorMessage(resp.status, body, base) };
  } catch {
    result = { error: errorMessage(0, null, base) };
  }
  docs.replaceChildren(renderAppCard(app, result));
  button.disabled = false;
}

const DOC_NAMES = { privacy: "privacy policy", terms: "terms of service" };

// The question box stays editable while an answer loads, so the card names what it answers.
function renderAnswer({ answer, error }, asked) {
  const card = el("section", { className: "card answer" });
  if (asked) {
    card.append(el("p", { className: "muted asked", textContent: `${asked.question} (${DOC_NAMES[asked.docType] ?? asked.docType})` }));
  }
  if (error) {
    card.append(el("p", { className: "error", textContent: error }));
    return card;
  }
  if (!answer.found) {
    card.append(
      el("p", {
        textContent: "The document does not answer this, or no quote backing an answer could be found in it. Try the wording a policy would use.",
      }),
    );
    return card;
  }
  const verdict = verdictLabel(answer);
  card.append(
    el("p", {}, verdict ? el("strong", { className: "verdict", textContent: `${verdict}. ` }) : null, answer.answer ?? ""),
    ...answer.quotes.map((q) => renderQuote(answer.resolved_url, q)),
  );
  if (siteFromUrl(answer.resolved_url)) {
    card.append(el("a", { href: answer.resolved_url, target: "_blank", rel: "noopener", textContent: "Read the document" }));
  }
  return card;
}

async function askQuestion(site, settings, docType, question) {
  const out = document.getElementById("answer");
  const button = document.getElementById("ask-button");
  button.disabled = true;
  const status = el("p", { className: "muted", textContent: "Reading the document…" });
  out.replaceChildren(status);
  try {
    const result =
      settings.mode === "direct"
        ? await askDirect(site, docType, question, settings, {
            shared,
            loadPage,
            onProgress: (text) => {
              status.textContent = text;
            },
          })
        : await fetchAnswer(await apiBase(), site, docType, question);
    out.replaceChildren(renderAnswer(result, { question, docType }));
  } catch (err) {
    out.replaceChildren(renderAnswer({ error: `Asking failed: ${err.message}` }, { question, docType }));
  } finally {
    button.disabled = false;
  }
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
        cache: resultStore(ext.storage.local),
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
        : await Promise.all(DOC_TYPES.map(async (dt, i) => fetchReport(await apiBase(), site, dt, i === 0, settings.flows)));
    docs.replaceChildren(...results.map((r, i) => renderCard(DOC_TYPES[i], r)));
    renderTosdr(results[0].report?.tosdr);
  } catch (err) {
    docs.replaceChildren(el("p", { className: "error", textContent: `Analysis failed: ${err.message}` }));
  } finally {
    button.disabled = false;
  }
}

function start(site, settings, run, showError) {
  if (settings.mode !== "direct") return run();
  // permissions.request must run straight from the click, before any await.
  let origins;
  try {
    origins = directOrigins(site, settings.llmBase, shared);
  } catch {
    showError("Set a valid model endpoint in the settings.");
    return;
  }
  ext.permissions.request({ origins }).then((granted) => {
    if (granted) return run();
    showError("Direct mode needs access to this site and to the model endpoint.");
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
  const form = document.getElementById("ask");
  if (!site) {
    siteLine.textContent = "Open a website to analyze its policies.";
    button.disabled = true;
    form.hidden = true;
    return;
  }
  const { direct } = await ext.storage.local.get({ direct: DEFAULT_DIRECT });
  const settings = { ...DEFAULT_DIRECT, ...direct };
  const app = storeApp(tab.url);
  if (app) {
    // On a store page the store's own policy is not what anyone wants: check the app instead.
    siteLine.textContent = `App on ${STORE_NAMES[app.store]}`;
    button.textContent = "Check this app";
    form.hidden = true;
    button.addEventListener("click", () => checkApp(app, tab.url, settings));
    return;
  }
  siteLine.textContent = site;
  shared = await loadShared();
  // Explicit click only: each uncached analysis costs LLM tokens.
  const docs = document.getElementById("docs");
  const answer = document.getElementById("answer");
  const fail = (target) => (message) => target.replaceChildren(el("p", { className: "error", textContent: message }));
  button.addEventListener("click", () => start(site, settings, () => analyze(site, settings), fail(docs)));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const question = document.getElementById("question").value.trim();
    if (!question) return;
    const docType = document.getElementById("ask-doc").value;
    start(site, settings, () => askQuestion(site, settings, docType, question), fail(answer));
  });
}

main();
