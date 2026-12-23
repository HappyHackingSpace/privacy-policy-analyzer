import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { TRUNCATED, analyzeDirect, askDirect, callModel, candidateUrls, directOrigins, normalizeLlmBase, registrableDomain } from "../direct.js";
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
  const urls = await candidateUrls("https://www.example.com", shared.discovery.privacy, loadPage);
  assert.equal(urls[0], "https://www.example.com/legal/privacy-policy");
  assert.ok(!urls.includes("https://www.example.com/about"));
  assert.ok(urls.includes("https://www.example.com/privacy"));
  // A URL that already is a policy is analyzed as-is.
  assert.deepEqual(await candidateUrls("https://x.example/privacy-policy", shared.discovery.privacy, loadPage), ["https://x.example/privacy-policy"]);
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

test("askDirect reports a missing document, a cut-off reply, and endpoint errors", async () => {
  const deps = (fetchImpl) => ({ shared, loadPage, fetch: fetchImpl, sleep: async () => {} });
  const missing = await askDirect("https://nothing.example", "privacy", "Q?", settings, deps(modelReplying(reply({})).fetchImpl));
  assert.match(missing.error, /Could not find/);
  const cut = await askDirect("https://www.example.com", "privacy", "Q?", settings, deps(modelReplying(reply({}, "length")).fetchImpl));
  assert.match(cut.error, /token limit/);
  const bad = await askDirect("https://www.example.com", "privacy", "Q?", settings, deps(modelReplying(401).fetchImpl));
  assert.match(bad.error, /HTTP 401/);
});
