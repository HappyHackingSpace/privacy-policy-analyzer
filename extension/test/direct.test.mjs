import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { TRUNCATED, analyzeDirect, askDirect, callModel, candidateUrls, directOrigins, findDocument, normalizeLlmBase, redirectedToError, registrableDomain } from "../direct.js";
import { buildReport } from "../pipeline.js";

const load = (p) => JSON.parse(readFileSync(new URL(p, import.meta.url), "utf8"));
const shared = load("../shared.json");
const golden = load("./golden.json");
const settings = { mode: "direct", llmBase: "https://llm.example/v1", model: "m", apiKey: "k" };

const POLICY = `${golden.document}\n\n${"More policy text. ".repeat(40)}`;
const pages = {
  "https://www.example.com": {
    url: "https://www.example.com/",
    text: "Home",
    links: [
      { url: "https://www.example.com/about", text: "About" },
      { url: "https://www.example.com/legal/privacy-policy", text: "Privacy Policy" },
      { url: "https://www.example.com/terms", text: "Terms" },
    ],
  },
  "https://www.example.com/legal/privacy-policy": { url: "https://www.example.com/legal/privacy-policy", text: POLICY, links: [] },
};
const loadPage = async (url) => pages[url] ?? null;

function modelReplying(...bodies) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, init });
    const body = bodies[Math.min(calls.length - 1, bodies.length - 1)];
    if (typeof body === "number") return new Response("{}", { status: body });
    return new Response(JSON.stringify({ choices: [body] }), { status: 200 });
  };
  return { calls, fetchImpl };
}
const reply = (obj, finish_reason = "stop") => ({ finish_reason, message: { content: JSON.stringify(obj) } });

test("registrable domain and permission patterns", () => {
  assert.equal(registrableDomain("help.netflix.com", shared), "netflix.com");
  assert.equal(registrableDomain("img.shop.co.uk", shared), "shop.co.uk");
  assert.equal(registrableDomain("www.gmx.de", shared), "gmx.de");
  assert.deepEqual(directOrigins("https://www.example.com/a", "http://localhost:11434/v1", shared), [
    "https://example.com/*",
    "https://*.example.com/*",
    "http://example.com/*",
    "http://*.example.com/*",
    "http://localhost:11434/*",
  ]);
  assert.equal(normalizeLlmBase(" https://api.openai.com/v1/ "), "https://api.openai.com/v1");
  assert.throws(() => normalizeLlmBase("file:///etc/passwd"));
});

test("candidates: ranked links first, then common paths", async () => {
  const urls = await candidateUrls("https://www.example.com", shared.discovery.privacy, loadPage, shared);
  assert.equal(urls[0], "https://www.example.com/legal/privacy-policy");
  const listed = new Set(urls);
  assert.ok(!listed.has("https://www.example.com/about"));
  assert.ok(listed.has("https://www.example.com/privacy"));
  // A URL that already is a policy is analyzed as-is.
  assert.deepEqual(await candidateUrls("https://x.example/privacy-policy", shared.discovery.privacy, loadPage, shared), ["https://x.example/privacy-policy"]);
});

test("analyzeDirect finds the policy and reports like the Python pipeline", async () => {
  const [r1, r2] = golden.replies.privacy;
  const { calls, fetchImpl } = modelReplying(reply(r1), reply(r2));
  const { report, error } = await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage, fetch: fetchImpl });
  assert.equal(error, undefined);
  assert.equal(report.resolved_url, "https://www.example.com/legal/privacy-policy");
  assert.equal(calls[0].url, "https://llm.example/v1/chat/completions");
  assert.equal(calls[0].init.headers.Authorization, "Bearer k");
  const body = JSON.parse(calls[0].init.body);
  assert.equal(body.messages[0].content, shared.system_prompt);
  assert.ok(body.messages[1].content.includes("<excerpt>\nPrivacy Policy"));
  const expected = buildReport([r1], POLICY, "privacy", shared);
  assert.equal(report.num_chunks, 1);
  assert.deepEqual(report.category_scores, expected.category_scores);
  assert.equal(report.grade, expected.grade);
});

test("model failures: retry, cut-off replies, configuration errors", async () => {
  const ok = reply({ scores: {} });
  const retried = modelReplying(429, 503, ok);
  const waits = [];
  const wait = async (ms) => waits.push(ms);
  assert.deepEqual(await callModel(settings, "s", "u", shared, retried.fetchImpl, wait), { scores: {} });
  assert.equal(retried.calls.length, 3);
  assert.deepEqual(waits, [2000, 4000]);
  assert.equal(await callModel(settings, "s", "u", shared, modelReplying(reply({ a: 1 }, "length")).fetchImpl), TRUNCATED);
  assert.equal(await callModel(settings, "s", "u", shared, modelReplying({ finish_reason: "stop", message: { content: "[1]" } }).fetchImpl), null);
  await assert.rejects(callModel(settings, "s", "u", shared, modelReplying(401).fetchImpl), /HTTP 401/);
  const { error } = await analyzeDirect("https://www.example.com", "privacy", settings, {
    shared,
    loadPage,
    fetch: modelReplying(401).fetchImpl,
  });
  assert.match(error, /HTTP 401/);
});

test("missing documents and empty replies become user-facing errors", async () => {
  const none = await analyzeDirect("https://nothing.example", "terms", settings, { shared, loadPage, fetch: modelReplying(reply({})).fetchImpl });
  assert.match(none.error, /Could not find/);
  const empty = await analyzeDirect("https://www.example.com", "privacy", settings, {
    shared,
    loadPage,
    fetch: modelReplying({ finish_reason: "stop", message: { content: "not json" } }).fetchImpl,
  });
  assert.match(empty.error, /no usable scores/);
  const cut = await analyzeDirect("https://www.example.com", "privacy", settings, {
    shared,
    loadPage,
    fetch: modelReplying(reply({ a: 1 }, "length")).fetchImpl,
  });
  assert.match(cut.error, /hit the 4096-token limit/);
});

test("a failed model call stops the other workers from starting new calls", async () => {
  const many = { ...pages, "https://www.example.com/legal/privacy-policy": { url: "https://www.example.com/legal/privacy-policy", text: "Policy sentence here. ".repeat(3000), links: [] } };
  let n = 0;
  const fetchImpl = async () => {
    n += 1;
    if (n === 1) return new Response("{}", { status: 401 });
    await new Promise((r) => setTimeout(r, 20));
    return new Response(JSON.stringify({ choices: [reply({ scores: {} })] }));
  };
  const small = { ...shared, analysis: { ...shared.analysis, chunk_size: 2000, chunk_overlap: 0 } };
  const out = await analyzeDirect("https://www.example.com", "privacy", settings, { shared: small, loadPage: async (u) => many[u] ?? null, fetch: fetchImpl });
  assert.match(out.error, /HTTP 401/);
  await new Promise((r) => setTimeout(r, 100));
  // The two calls already in flight finish; nothing new starts (30 chunks would mean 30 calls).
  assert.equal(n, 3);
});

test("askDirect answers from the document with verified quotes only", async () => {
  const sentence = "We keep account data for 24 months after your last login.";
  const { calls, fetchImpl } = modelReplying(
    reply({ addressed: true, verdict: null, answer: "24 months.", quotes: [sentence, "We keep it forever."] }),
  );
  const out = await askDirect("https://www.example.com", "privacy", "How long do they keep my data?", settings, {
    shared,
    loadPage,
    fetch: fetchImpl,
  });
  assert.equal(calls.length, 1);
  const sent = JSON.parse(calls[0].init.body);
  assert.equal(sent.messages[0].content, shared.ask.system);
  assert.ok(sent.messages[1].content.includes("Question: How long do they keep my data?"));
  assert.deepEqual(out.answer.quotes, [sentence]);
  assert.equal(out.answer.found, true);
  assert.equal(out.answer.rejected_quotes, 1);
  assert.equal(out.answer.resolved_url, "https://www.example.com/legal/privacy-policy");
});

test("askDirect rewrites a question in another language than a long document to pick passages", async () => {
  const selling = "We do not sell your personal information to anyone, and we never rent it out.";
  const filler = "We use cookies to remember your preferences and measure how the site is used. ".repeat(28);
  const sections = Array.from({ length: 30 }, (_, i) => `Section ${i}. ${filler}`);
  sections[22] += selling;
  const longPages = {
    ...pages,
    "https://www.example.com/legal/privacy-policy": { url: "https://www.example.com/legal/privacy-policy", text: sections.join("\n\n"), links: [] },
  };
  const deps = (fetchImpl) => ({ shared, loadPage: async (u) => longPages[u] ?? null, fetch: fetchImpl });
  const answer = reply({ addressed: true, verdict: "no", answer: "No.", quotes: [selling] });
  const turkish = "Kişisel verilerimi satıyorlar mı?";

  const rewritten = modelReplying(reply({ question: "Do they sell my personal information?" }), answer);
  const out = await askDirect("https://www.example.com", "privacy", turkish, settings, deps(rewritten.fetchImpl));
  const [search, ask] = rewritten.calls.map((c) => JSON.parse(c.init.body).messages);
  assert.equal(search[0].content, shared.ask.search_system);
  assert.ok(search[1].content.includes(`Question: ${turkish}`));
  assert.ok(ask[1].content.includes(selling) && ask[1].content.includes(`Question: ${turkish}`));
  assert.equal(out.answer.found, true);

  // A rewrite that fails after every retry falls back to the question as asked.
  const failed = modelReplying(500, 500, 500, answer);
  const fallback = await askDirect("https://www.example.com", "privacy", turkish, settings, { ...deps(failed.fetchImpl), sleep: async () => {} });
  assert.equal(failed.calls.length, 4);
  const last = JSON.parse(failed.calls[3].init.body).messages;
  assert.equal(last[0].content, shared.ask.system);
  assert.ok(!last[1].content.includes(selling));
  assert.ok(fallback.answer && !fallback.error);

  // A rewrite that drops a word of the question keeps that word for ranking.
  const lossy = modelReplying(reply({ question: "Do they keep my information?" }), answer);
  await askDirect("https://www.example.com", "privacy", "Do they sell datos personales?", settings, deps(lossy.fetchImpl));
  assert.ok(JSON.parse(lossy.calls[1].init.body).messages[1].content.includes(selling));

  // A question in the document's language goes straight to the answer.
  const english = modelReplying(answer);
  await askDirect("https://www.example.com", "privacy", "Do they sell my personal information?", settings, deps(english.fetchImpl));
  assert.equal(english.calls.length, 1);
});

test("askDirect reports a missing document, a cut-off reply, and endpoint errors", async () => {
  const deps = (fetchImpl) => ({ shared, loadPage, fetch: fetchImpl, sleep: async () => {} });
  const missing = await askDirect("https://nothing.example", "privacy", "Q?", settings, deps(modelReplying(reply({})).fetchImpl));
  assert.match(missing.error, /Could not find/);
  const cut = await askDirect("https://www.example.com", "privacy", "Q?", settings, deps(modelReplying(reply({}, "length")).fetchImpl));
  assert.match(cut.error, /token limit/);
  const bad = await askDirect("https://www.example.com", "privacy", "Q?", settings, deps(modelReplying(401).fetchImpl));
  assert.match(bad.error, /HTTP 401/);
});

function memoryCache() {
  const store = new Map();
  return { store, get: async (k) => store.get(k), set: async (k, v) => void store.set(k, v) };
}

test("analyzeDirect reuses the stored result while the text, model and prompt are unchanged", async () => {
  const cache = memoryCache();
  const good = reply({ scores: Object.fromEntries(Object.keys(shared.weights.privacy).map((k) => [k, 8])) });
  const first = modelReplying(good);
  const a = await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage, fetch: first.fetchImpl, cache });
  assert.ok(a.report && !a.report.cached);
  assert.ok(first.calls.length > 0);

  const second = modelReplying(good);
  const b = await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage, fetch: second.fetchImpl, cache });
  assert.equal(second.calls.length, 0);
  assert.equal(b.report.cached, true);
  assert.equal(b.report.overall_score, a.report.overall_score);

  const otherModel = modelReplying(good);
  await analyzeDirect("https://www.example.com", "privacy", { ...settings, model: "m2" }, { shared, loadPage, fetch: otherModel.fetchImpl, cache });
  assert.ok(otherModel.calls.length > 0);

  const edited = { ...pages, "https://www.example.com/legal/privacy-policy": { ...pages["https://www.example.com/legal/privacy-policy"], text: `${POLICY} New clause.` } };
  const changed = modelReplying(good);
  await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage: async (u) => edited[u] ?? null, fetch: changed.fetchImpl, cache });
  assert.ok(changed.calls.length > 0);
});

test("an empty reply is unusable, as in Python, and nothing is stored", async () => {
  const cache = memoryCache();
  const out = await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage, fetch: modelReplying(reply({})).fetchImpl, cache });
  assert.match(out.error, /no usable scores/);
  assert.equal(cache.store.size, 0);
});

test("a run where some parts failed is shown but not stored", async () => {
  const cache = memoryCache();
  const long = { ...pages, "https://www.example.com/legal/privacy-policy": { url: "https://www.example.com/legal/privacy-policy", text: "Policy sentence here. ".repeat(300), links: [] } };
  const small = { ...shared, analysis: { ...shared.analysis, chunk_size: 2000, chunk_overlap: 0 } };
  const good = reply({ scores: { [Object.keys(shared.weights.privacy)[0]]: 7 } });
  const { fetchImpl } = modelReplying(good, { finish_reason: "stop", message: { content: "not json" } });
  const out = await analyzeDirect("https://www.example.com", "privacy", settings, { shared: small, loadPage: async (u) => long[u] ?? null, fetch: fetchImpl, cache });
  assert.ok(out.report.valid_chunks < out.report.num_chunks);
  assert.equal(cache.store.size, 0);
});

test("a stored result keeps each site's own document URL and stores only the model's replies", async () => {
  const cache = memoryCache();
  const good = reply({ scores: Object.fromEntries(Object.keys(shared.weights.privacy).map((k) => [k, 8])) });
  const twin = {
    "https://b.example": { url: "https://b.example/", text: "Home", links: [{ url: "https://b.example/legal/privacy", text: "Privacy Policy" }] },
    "https://b.example/legal/privacy": { url: "https://b.example/legal/privacy", text: POLICY, links: [] },
  };
  await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage, fetch: modelReplying(good).fetchImpl, cache });
  const second = modelReplying(good);
  const b = await analyzeDirect("https://b.example", "privacy", settings, { shared, loadPage: async (u) => twin[u] ?? null, fetch: second.fetchImpl, cache });
  assert.equal(second.calls.length, 0);
  assert.equal(b.report.cached, true);
  assert.equal(b.report.resolved_url, "https://b.example/legal/privacy");
  const [entry] = cache.store.values();
  // The cache holds model replies only, never the site's address.
  assert.doesNotMatch(JSON.stringify(entry), /example\.com/);
});

test("direct-mode reports say how long the document takes to read", async () => {
  const good = reply({ scores: Object.fromEntries(Object.keys(shared.weights.privacy).map((k) => [k, 8])) });
  const { report } = await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage, fetch: modelReplying(good).fetchImpl });
  const words = POLICY.split(/\s+/).filter(Boolean).length;
  assert.deepEqual(report.reading, { words, minutes: Math.max(1, Math.round(words / shared.reading.words_per_minute)) });
});

const DOC = "We collect the data you give us and explain how we use it. ".repeat(120);
const page = (url, text, links = [], landed = url) => ({ url: landed, text, links: links.map(([u, t]) => ({ url: u, text: t })) });
const site = (map) => async (url) => map[url] ?? null;
const HUB = "Legal documents for our service, listed below for your reference. ".repeat(8);

test("a hub reached through the bare word is followed to the document, as in discovery.py", async () => {
  // slack.com: "Legal" leads to a short hub that lists the terms first.
  const terms = await findDocument("https://e.com", "terms", shared, site({
    "https://e.com": page("https://e.com/", "Home", [["https://e.com/legal", "Legal"]]),
    "https://e.com/legal": page("https://e.com/legal", HUB, [
      ["https://e.com/terms-of-service/user", "Terms of Service"],
      ["https://e.com/terms-of-service/api", "Terms of Service"],
      ["https://other.example/terms-of-service", "Terms of Service"],
    ]),
    "https://e.com/terms-of-service/user": page("https://e.com/terms-of-service/user", DOC),
    "https://e.com/terms-of-service/api": page("https://e.com/terms-of-service/api", DOC),
  }));
  assert.equal(terms.url, "https://e.com/terms-of-service/user");
});

test("a hub labeled with both documents is followed, as in discovery.py", async () => {
  // whatsapp.com: the footer links its "/legal/" hub as "Terms & Privacy Policy".
  const privacy = await findDocument("https://e.com", "privacy", shared, site({
    "https://e.com": page("https://e.com/", "Home", [["https://e.com/legal/", "Terms & Privacy Policy"]]),
    "https://e.com/legal/": page("https://e.com/legal/", HUB, [["https://e.com/legal/privacy-policy", "Privacy Policy"]]),
    "https://e.com/legal/privacy-policy": page("https://e.com/legal/privacy-policy", DOC),
  }));
  assert.equal(privacy.url, "https://e.com/legal/privacy-policy");
});

test("a hub is kept when its links are dead, and a long page counts as the document", async () => {
  const dead = await findDocument("https://e.com", "terms", shared, site({
    "https://e.com": page("https://e.com/", "Home", [["https://e.com/legal", "Legal"]]),
    "https://e.com/legal": page("https://e.com/legal", HUB, [["https://e.com/terms-of-service", "Terms of Service"]]),
  }));
  assert.equal(dead.url, "https://e.com/legal");
  // amazon.com's "Conditions of Use" links "Alexa Terms of Use": the long page itself is the terms.
  const long = await findDocument("https://e.com", "terms", shared, site({
    "https://e.com": page("https://e.com/", "Home", [["https://e.com/help?nodeId=508088", "Conditions of Use"]]),
    "https://e.com/help?nodeId=508088": page("https://e.com/help?nodeId=508088", DOC, [["https://e.com/help?nodeId=201809740", "Alexa Terms of Use"]]),
    "https://e.com/help?nodeId=201809740": page("https://e.com/help?nodeId=201809740", DOC),
  }));
  assert.equal(long.url, "https://e.com/help?nodeId=508088");
});

test("a long page whose URL names the other document is followed (dropbox.com's privacy link to /terms)", async () => {
  const privacy = await findDocument("https://e.com", "privacy", shared, site({
    "https://e.com": page("https://e.com/", "Home", [["https://e.com/terms", "Privacy & terms"]]),
    "https://e.com/terms": page("https://e.com/terms", DOC, [["https://e.com/privacy", "Privacy Policy"]]),
    "https://e.com/privacy": page("https://e.com/privacy", DOC),
  }));
  assert.equal(privacy.url, "https://e.com/privacy");
});

test("a short hub is still followed, and a slow lower-ranked target does not hold up a ready one", { timeout: 2000 }, async () => {
  const never = new Promise(() => {});
  const pages = {
    "https://e.com": page("https://e.com/", "Home", [["https://e.com/legal", "Legal"]]),
    "https://e.com/legal": page("https://e.com/legal", "Legal: terms, privacy.", [
      ["https://e.com/legal/user-agreement", "Terms of Service"],
      ["https://e.com/legal/conditions", "Terms of Use"],
    ]),
    "https://e.com/legal/user-agreement": page("https://e.com/legal/user-agreement", DOC),
  };
  const load = (url) => (url === "https://e.com/legal/conditions" ? never : Promise.resolve(pages[url] ?? null));
  const terms = await findDocument("https://e.com", "terms", shared, load);
  assert.equal(terms.url, "https://e.com/legal/user-agreement");
});

test("a page that redirects to an error page is not the document, as in fetching.py", async () => {
  assert.equal(redirectedToError("https://e.com/terms", { url: "https://e.com/workingcapital/error?type=404" }), true);
  assert.equal(redirectedToError("https://e.com/terms", { url: "https://e.com/legal/terms" }), false);
  assert.equal(redirectedToError("https://e.com/legal/error-reporting", { url: "https://e.com/legal/error-reporting" }), false);
  const terms = await findDocument("https://e.com", "terms", shared, site({
    "https://e.com": page("https://e.com/", "Home", [["https://e.com/legal", "Legal"]]),
    "https://e.com/legal": page("https://e.com/legal", HUB, [
      ["https://e.com/terms-of-service", "Terms of Service"],
      ["https://e.com/terms-of-use", "Terms of Use"],
    ]),
    "https://e.com/terms-of-service": page("https://e.com/terms-of-service", DOC, [], "https://e.com/error?type=404"),
    "https://e.com/terms-of-use": page("https://e.com/terms-of-use", DOC),
  }));
  assert.equal(terms.url, "https://e.com/terms-of-use");
});

// Answers by which prompt it gets, since scoring and the extraction run at the same time.
function modelByPrompt({ flows = reply({ practices: [] }), scores = reply({ scores: { retention_and_deletion: 7 } }) } = {}) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    const system = JSON.parse(init.body).messages[0].content;
    const isFlows = system === shared.flows.system;
    calls.push(isFlows ? "flows" : "score");
    const body = isFlows ? flows : scores;
    if (typeof body === "number") return new Response("{}", { status: body });
    return new Response(JSON.stringify({ choices: [body] }), { status: 200 });
  };
  return { calls, fetchImpl };
}

function memoryStore() {
  const map = new Map();
  return { map, get: async (k) => map.get(k), set: async (k, v) => map.set(k, v) };
}

const EMAIL = "We collect your email address and name when you sign up.";
const practice = { data: ["contact", "identifiers"], purposes: ["service"], recipients: [], named: [], quote: EMAIL };

test("analyzeDirect lists data practices only when asked, and only for privacy policies", async () => {
  const withFlows = { ...settings, flows: true };
  const model = modelByPrompt({ flows: reply({ practices: [practice, { ...practice, quote: "We sell everything." }] }) });
  const { report } = await analyzeDirect("https://www.example.com", "privacy", withFlows, { shared, loadPage, fetch: model.fetchImpl });
  assert.deepEqual(report.data_flows.practices, [practice]);
  assert.equal(report.data_flows.rejected, 1);
  assert.equal(report.grade !== undefined, true);
  const sent = model.calls.filter((c) => c === "flows").length;
  assert.equal(sent, 1);

  const off = modelByPrompt();
  const plain = await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage, fetch: off.fetchImpl });
  assert.equal(plain.report.data_flows, undefined);
  assert.ok(!off.calls.includes("flows"));

  const termsPages = { ...pages, "https://www.example.com/terms": { url: "https://www.example.com/terms", text: POLICY, links: [] } };
  const terms = modelByPrompt();
  const t = await analyzeDirect("https://www.example.com", "terms", withFlows, { shared, loadPage: async (u) => termsPages[u] ?? null, fetch: terms.fetchImpl });
  assert.equal(t.report.data_flows, undefined);
  assert.ok(!terms.calls.includes("flows"));
});

test("a failing extraction keeps the scores and says so", async () => {
  const model = modelByPrompt({ flows: 500 });
  const { report, error } = await analyzeDirect("https://www.example.com", "privacy", { ...settings, flows: true }, {
    shared,
    loadPage,
    fetch: model.fetchImpl,
    sleep: async () => {},
  });
  assert.equal(error, undefined);
  assert.equal(report.data_flows.status, "failed");
  assert.equal(report.data_flows.failed_parts, 1);
  assert.ok(report.category_scores.retention_and_deletion);
});

test("stored replies cover the extraction too, and turning it on later adds only its call", async () => {
  const cache = memoryStore();
  const first = modelByPrompt();
  await analyzeDirect("https://www.example.com", "privacy", settings, { shared, loadPage, fetch: first.fetchImpl, cache });
  assert.deepEqual(first.calls, ["score"]);

  const second = modelByPrompt({ flows: reply({ practices: [practice] }) });
  const on = await analyzeDirect("https://www.example.com", "privacy", { ...settings, flows: true }, { shared, loadPage, fetch: second.fetchImpl, cache });
  assert.deepEqual(second.calls, ["flows"]);
  assert.deepEqual(on.report.data_flows.practices, [practice]);

  const third = modelByPrompt();
  const again = await analyzeDirect("https://www.example.com", "privacy", { ...settings, flows: true }, { shared, loadPage, fetch: third.fetchImpl, cache });
  assert.deepEqual(third.calls, []);
  assert.deepEqual(again.report.data_flows.practices, [practice]);
});

test("a cut-off extraction keeps the complete practices and is not stored", async () => {
  const looped = `{"practices": [${JSON.stringify(practice)}, ${JSON.stringify(practice).slice(0, 40)}`;
  const cache = memoryStore();
  const first = modelByPrompt({ flows: { finish_reason: "length", message: { content: looped } } });
  const { report } = await analyzeDirect("https://www.example.com", "privacy", { ...settings, flows: true }, { shared, loadPage, fetch: first.fetchImpl, cache });
  assert.deepEqual(report.data_flows.practices, [practice]);
  assert.equal(report.data_flows.cut_parts, 1);
  const stored = [...cache.map.values()][0];
  assert.equal(stored.flows, undefined);
  // Scoring itself still treats a cut-off reply as unusable.
  assert.equal(await callModel(settings, "s", "u", shared, modelReplying(reply({ a: 1 }, "length")).fetchImpl), TRUNCATED);
});

test("a long policy's extraction calls run a few at a time", async () => {
  const long = `${POLICY}\n${"We keep records of your orders for tax purposes. ".repeat(1500)}`;
  const url = "https://www.example.com/legal/privacy-policy";
  const longPages = { ...pages, [url]: { ...pages[url], text: long } };
  let inFlight = 0;
  let most = 0;
  let flowsCalls = 0;
  const fetchImpl = async (url, init) => {
    const isFlows = JSON.parse(init.body).messages[0].content === shared.flows.system;
    if (!isFlows) return new Response(JSON.stringify({ choices: [reply({ scores: { retention_and_deletion: 7 } })] }), { status: 200 });
    flowsCalls += 1;
    inFlight += 1;
    most = Math.max(most, inFlight);
    await new Promise((resolve) => setTimeout(resolve, 5));
    inFlight -= 1;
    return new Response(JSON.stringify({ choices: [reply({ practices: [] })] }), { status: 200 });
  };
  const loadLong = async (u) => longPages[u] ?? null;
  const { report } = await analyzeDirect("https://www.example.com", "privacy", { ...settings, flows: true }, { shared, loadPage: loadLong, fetch: fetchImpl });
  assert.ok(flowsCalls > 3, `only ${flowsCalls} parts`);
  assert.ok(most <= 3, `${most} extraction calls at once`);
  assert.equal(report.data_flows.status, "ok");
});
