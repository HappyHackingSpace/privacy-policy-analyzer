import assert from "node:assert/strict";
import { test } from "node:test";

import {
  analyzeUrl,
  flowRows,
  appUrl,
  askRequest,
  changeSummary,
  errorMessage,
  gradeClass,
  labelSections,
  normalizeApiBase,
  quoteLink,
  resultStore,
  siteFromUrl,
  storeApp,
  verdictLabel,
  worstCategories,
} from "../lib.js";

test("siteFromUrl keeps only http(s) origins", () => {
  assert.equal(siteFromUrl("https://www.example.com/a/b?c=1#d"), "https://www.example.com");
  assert.equal(siteFromUrl("http://localhost:3000/x"), "http://localhost:3000");
  for (const url of ["chrome://extensions", "about:blank", "file:///etc/hosts", "not a url", undefined]) {
    assert.equal(siteFromUrl(url), null, String(url));
  }
});

test("normalizeApiBase accepts http(s) and strips paths", () => {
  assert.equal(normalizeApiBase(" https://api.example.org/some/path "), "https://api.example.org");
  assert.throws(() => normalizeApiBase("ftp://x"));
  assert.throws(() => normalizeApiBase("javascript:alert(1)"));
  assert.throws(() => normalizeApiBase(""));
});

test("analyzeUrl encodes the site and options", () => {
  const url = new URL(analyzeUrl("http://127.0.0.1:8000", "https://a.example?x=1&y=2", "terms", { tosdr: true }));
  assert.equal(url.pathname, "/v1/analyze");
  assert.equal(url.searchParams.get("url"), "https://a.example?x=1&y=2");
  assert.equal(url.searchParams.get("doc_type"), "terms");
  assert.equal(url.searchParams.get("report"), "detailed");
  assert.equal(url.searchParams.get("tosdr"), "true");
  assert.equal(new URL(analyzeUrl("http://h", "https://s", "privacy")).searchParams.has("tosdr"), false);
});

test("gradeClass only trusts A-E", () => {
  assert.equal(gradeClass("B"), "grade-b");
  assert.equal(gradeClass("N/A"), "grade-na");
  assert.equal(gradeClass('E" onclick="x'), "grade-na");
  assert.equal(gradeClass(null), "grade-na");
});

test("worstCategories skips unaddressed and sorts ascending", () => {
  const out = worstCategories({
    dispute_resolution: { score: 1, class: "blocker", evidence: ["binding arbitration"] },
    clarity_and_readability: { score: 8, class: "good", evidence: [] },
    billing_renewal_and_refunds: { score: 0, class: "not_addressed", evidence: [] },
    changes_and_notice: { score: 3, class: "bad" },
  }, 2);
  assert.deepEqual(out.map((c) => c.key), ["dispute_resolution", "changes_and_notice"]);
  assert.equal(out[0].label, "Dispute resolution");
  assert.equal(out[0].quote, "binding arbitration");
  assert.equal(out[1].quote, null);
});

test("errorMessage explains common failures", () => {
  assert.match(errorMessage(0, null, "http://127.0.0.1:8000"), /clause serve/);
  assert.match(errorMessage(429, null), /Rate limit/);
  assert.match(errorMessage(502, { detail: { reason: "fetch_failed" } }), /fetch/);
  assert.match(errorMessage(404, { detail: { reason: "not_found" } }), /links no such document/);
  assert.match(errorMessage(500, { detail: "boom" }), /HTTP 500/);
});

test("changeSummary only reports real changes", () => {
  assert.equal(changeSummary(null), null);
  assert.equal(changeSummary({ changed: false, since: "2026-01-01T00:00:00+00:00" }), null);
  assert.equal(
    changeSummary({ changed: true, since: "2026-12-01T10:00:00+00:00", added_count: 2, removed_count: 1, previous_grade: "B" }),
    "Changed since 2026-12-01: +2 / -1 sentences (was B).",
  );
});

test("changeSummary names clauses that appeared or went away", () => {
  const changes = {
    changed: true,
    since: "2026-12-01T10:00:00+00:00",
    added_count: 1,
    removed_count: 1,
    previous_grade: "B",
    clauses_added: [{ key: "trains_ai_on_user_content", label: "Trains AI on your content" }],
    clauses_removed: [{ key: "notice_before_changes", label: "Gives notice before changes" }],
  };
  assert.equal(
    changeSummary(changes),
    "Changed since 2026-12-01: +1 / -1 sentences (was B). Now: Trains AI on your content. No longer found: Gives notice before changes.",
  );
});

test("quoteLink points a text fragment at the quote", () => {
  assert.equal(
    quoteLink("https://example.com/privacy#top", "We sell your data, e-mail & more."),
    "https://example.com/privacy#:~:text=We%20sell%20your%20data%2C%20e%2Dmail%20%26%20more.",
  );
  const long = "one two three four five six seven eight nine ten eleven twelve";
  assert.equal(
    quoteLink("https://example.com/p", long),
    "https://example.com/p#:~:text=one%20two%20three%20four%20five,eight%20nine%20ten%20eleven%20twelve",
  );
  assert.equal(quoteLink("javascript:alert(1)", "x"), null);
  assert.equal(quoteLink("https://example.com/p", "   "), null);
});

test("questions go in a POST body, never the URL; verdict labels only for found answers", () => {
  const { url, init } = askRequest("http://127.0.0.1:8000", "https://example.com", "terms", "Can they close my account & why?");
  assert.equal(url, "http://127.0.0.1:8000/v1/ask");
  assert.equal(init.method, "POST");
  assert.equal(init.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(init.body), { url: "https://example.com", doc_type: "terms", q: "Can they close my account & why?" });
  assert.equal(verdictLabel({ found: true, verdict: "partly" }), "Partly");
  assert.equal(verdictLabel({ found: true, verdict: null }), null);
  assert.equal(verdictLabel({ found: false, verdict: "yes" }), null);
  assert.equal(verdictLabel({ found: true, verdict: "constructor" }), null);
});

test("resultStore keeps the newest results within its limit", async () => {
  const data = {};
  const area = {
    get: async (k) => (k === null ? { ...data } : k in data ? { [k]: data[k] } : {}),
    set: async (o) => void Object.assign(data, o),
    remove: async (keys) => keys.forEach((k) => delete data[k]),
  };
  let now = 0;
  const store = resultStore(area, 2, () => ++now);
  await store.set("result:a", { n: 1 });
  await store.set("result:b", { n: 2 });
  await store.set("result:c", { n: 3 });
  data.direct = { model: "kept" };
  assert.equal(await store.get("result:a"), undefined);
  assert.deepEqual(await store.get("result:c"), { n: 3 });
  assert.deepEqual(Object.keys(data).sort(), ["direct", "result:b", "result:c"]);
  await store.clear();
  assert.deepEqual(Object.keys(data), ["direct"]);
});

test("storeApp recognizes app pages on both stores, like the Python parser", () => {
  assert.deepEqual(storeApp("https://apps.apple.com/us/app/example-notes/id123456"), { store: "app_store", appId: "123456" });
  assert.deepEqual(storeApp("https://play.google.com/store/apps/details?id=com.example.notes&hl=de"), {
    store: "google_play",
    appId: "com.example.notes",
  });
  for (const url of [
    "https://apps.apple.com/us/charts",
    "https://play.google.com/store/apps/details?id=../../etc",
    "https://play.google.com.evil.example/store/apps/details?id=com.example",
    "https://example.com/app/id123",
    "chrome://extensions",
  ]) {
    assert.equal(storeApp(url), null, url);
  }
});

test("appUrl asks the server to check the label against the policy", () => {
  const url = new URL(appUrl("http://127.0.0.1:8000", "https://apps.apple.com/us/app/x/id1"));
  assert.equal(url.pathname, "/v1/app");
  assert.equal(url.searchParams.get("url"), "https://apps.apple.com/us/app/x/id1");
  assert.equal(url.searchParams.get("check"), "true");
});

test("labelSections names each section and the data types under Play categories", () => {
  assert.deepEqual(
    labelSections({
      sections: {
        tracking: [{ category: "Identifiers", purposes: [] }],
        shared: [],
        collected: [{ category: "Personal info", data_types: [{ name: "Email address" }, { name: "Phone number" }] }],
      },
    }),
    [
      { title: "Used to track you", items: ["Identifiers"] },
      { title: "Shared with third parties", items: [] },
      { title: "Collected", items: ["Personal info: Email address, Phone number"] },
    ],
  );
});

test("analyzeUrl asks for data practices for privacy policies only", () => {
  const params = (docType, opts) => new URL(analyzeUrl("http://h", "https://s", docType, opts)).searchParams;
  assert.equal(params("privacy", { flows: true }).get("flows"), "true");
  assert.equal(params("terms", { flows: true }).has("flows"), false);
  assert.equal(params("privacy").has("flows"), false);
});

test("flowRows groups practices by kind of data and keeps each quote's claims", () => {
  const tables = {
    data: { contact: "Contact details", location: "Location" },
    purposes: { advertising: "Advertising", service: "Providing the service" },
    recipients: { advertisers: "Advertisers" },
  };
  const rows = flowRows(
    {
      practices: [
        { data: ["location"], purposes: ["advertising"], recipients: ["advertisers"], named: ["Acme Ads"], quote: "Q1" },
        { data: ["contact", "location"], purposes: ["service"], recipients: [], named: [], quote: "Q2" },
        { data: ["dna"], purposes: [], recipients: [], named: [], quote: "Q3" },
      ],
    },
    tables,
  );
  assert.deepEqual(
    rows.map((r) => r.label),
    ["Contact details", "Location", "dna"],
  );
  assert.deepEqual(rows[1].purposes, ["Advertising", "Providing the service"]);
  assert.deepEqual(rows[1].recipients, ["Advertisers", "Acme Ads"]);
  assert.deepEqual(rows[1].quotes, [
    { quote: "Q1", claims: ["Advertising", "Advertisers", "Acme Ads"] },
    { quote: "Q2", claims: ["Providing the service"] },
  ]);
  assert.deepEqual(flowRows(undefined, tables), []);
});
