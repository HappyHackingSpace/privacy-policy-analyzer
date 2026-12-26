import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  aggregateChunkResults,
  askTerms,
  buildAskPrompt,
  buildFlowsPrompt,
  buildReport,
  buildSearchPrompt,
  buildUserPrompt,
  capChunks,
  checkAnswer,
  checkReply,
  denies,
  flowsParts,
  salvageReply,
  isDocumentLike,
  isVerbatim,
  letterGrade,
  normalize,
  parseFlows,
  pyRound,
  isArticleSlug,
  namesDocument,
  rankCandidates,
  scoreCandidate,
  rankPassages,
  readsLike,
  searchQuestion,
  splitIntoChunks,
  summarizeFlows,
  readingTime,
  withoutTracking,
} from "../pipeline.js";
import { registrableDomain, serviceName } from "../direct.js";

const load = (p) => JSON.parse(readFileSync(new URL(p, import.meta.url), "utf8"));
const shared = load("../shared.json");
const golden = load("./golden.json");

test("normalize and isVerbatim match Python", () => {
  for (const [input, expected] of golden.normalize) assert.equal(normalize(input), expected, input);
  for (const [quote, expected] of golden.is_verbatim) {
    assert.equal(isVerbatim(quote, golden.document, shared.min_quote_chars), expected, quote);
  }
});

test("letter grades and rounding match Python", () => {
  for (const [classes, expected] of golden.letter_grade) assert.equal(letterGrade(classes), expected, classes.join());
  for (const [scores, expected] of golden.rounding) {
    const items = scores.map((v) => ({ scores: { retention_and_deletion: v } }));
    const report = aggregateChunkResults(items, shared.weights.privacy, shared);
    assert.equal(report.category_scores.retention_and_deletion.score, expected, scores.join());
  }
  assert.equal(pyRound(2.675, 2), 2.67);
  assert.equal(pyRound(0.125, 2), 0.12);
  assert.equal(pyRound(0.375, 2), 0.38);
});

test("checked replies and reports match Python", () => {
  for (const [docType, replies] of Object.entries(golden.replies)) {
    const expected = golden.reports[docType];
    replies.forEach((reply, i) => {
      assert.deepEqual(checkReply(reply, golden.document, docType, shared), expected.checked[i], `${docType} reply ${i}`);
    });
    assert.deepEqual(buildReport(replies, golden.document, docType, shared), expected.aggregate, docType);
  }
});

test("odd scores, red flag order, and site domains match Python", () => {
  const odd = aggregateChunkResults(
    [{ scores: { retention_and_deletion: 7.0, security_and_breach: true, collection_and_minimization: 7.5, user_rights_and_redress: -1, transparency_and_notice: "8", cross_border_transfers: 10 } }],
    shared.weights.privacy,
    shared,
  );
  assert.deepEqual(odd, golden.odd_scores);
  const flags = aggregateChunkResults([{ scores: {}, red_flags: ["\uff5e wave", "\u{1f600} grin", "a flag", "\u00e9 accent"] }], shared.weights.privacy, shared);
  assert.deepEqual(flags.red_flags, golden.red_flag_order);
  for (const [host, expected] of golden.registrable_domain) assert.equal(registrableDomain(host, shared), expected, host);
});

test("prompt is built and defanged like Python", () => {
  assert.equal(buildUserPrompt(golden.prompt.input, "terms", shared), golden.prompt.output);
});

test("buildUserPrompt keeps the whole chunk when there is no cap", () => {
  const chunk = "A".repeat(9999) + "END";
  assert.ok(buildUserPrompt(chunk, "terms", { ...shared, prompt_max_len: null }).includes(chunk));
});

test("tracking parameters are dropped as in discovery.py", () => {
  for (const [url, expected] of golden.untracked) assert.equal(withoutTracking(url), expected, url);
});

test("whether a URL names the document matches discovery.py", () => {
  for (const [docType, rows] of Object.entries(golden.names_document)) {
    for (const [url, expected] of rows) assert.equal(namesDocument(url, shared.discovery[docType], docType), expected, `${docType} ${url}`);
  }
});

test("link ranking matches discovery.py", () => {
  for (const [docType, cands] of Object.entries(golden.candidates)) {
    const profile = shared.discovery[docType];
    assert.deepEqual(cands.map(([url]) => isDocumentLike(url, profile)), golden.ranking[docType].document_like);
    // Python ranks every candidate; rankCandidates also drops irrelevant links, so compare the relevant order.
    const ranked = rankCandidates(cands.map(([url, text]) => ({ url, text })), profile).map((c) => c.url);
    assert.deepEqual(ranked, golden.ranking[docType].ranked.filter((u) => ranked.includes(u)));
    const home = rankCandidates(cands.map(([url, text]) => ({ url, text })), profile, undefined, { homeTies: { docType, discovery: shared.discovery } }).map((c) => c.url);
    assert.deepEqual(home, golden.ranking[docType].home_ranked.filter((u) => home.includes(u)));
  }
});

test("chunks overlap, respect the size, and cap like analyze()", () => {
  const text = Array.from({ length: 60 }, (_, i) => `Paragraph ${i} says something about data.`).join("\n\n");
  const chunks = splitIntoChunks(text, 400, 50);
  assert.ok(chunks.length > 5);
  assert.ok(chunks.every((c) => c.length <= 400));
  // Cuts fall on paragraph ends, and each chunk repeats the end of the previous one.
  assert.ok(chunks.slice(0, -1).every((c) => c.endsWith("about data.")));
  assert.ok(chunks.slice(1).every((c, i) => chunks[i].endsWith(c.split("\n\n")[0])));
  assert.equal(chunks.join(" ").includes("Paragraph 59"), true);
  assert.deepEqual(capChunks(["a", "b", "c", "d"], 2), ["a", "b c d"]);
  assert.deepEqual(splitIntoChunks("", 100, 10), []);
});

test("reply keys named like object builtins are ignored, not fatal", () => {
  const doc = golden.document;
  const reply = {
    scores: { retention_and_deletion: 5 },
    evidence: { constructor: "We keep account data for 24 months", __proto__: "We collect your email address" },
    disclosures: { toString: "We collect your email address" },
  };
  const report = buildReport([JSON.parse(JSON.stringify(reply))], doc, "privacy", shared);
  assert.equal(report.category_scores.retention_and_deletion.score, 5);
  assert.equal(report.evidence_check.verified, 1);
});

test("question answering matches Python: terms, passage ranking, answer checks, and the prompt", () => {
  const ask = golden.ask;
  for (const [text, expected] of ask.terms) assert.deepEqual(askTerms(text, shared), expected, text);
  for (const [question, top, expected] of ask.rank) {
    assert.deepEqual(rankPassages(ask.chunks, question, top, shared), expected, `${question} top ${top}`);
  }
  for (const [reply, expected] of ask.check) {
    assert.deepEqual(checkAnswer(reply, golden.document, shared), expected, JSON.stringify(reply));
  }
  const [tieChunks, tieQuestion, tieExpected] = ask.tie;
  assert.deepEqual(rankPassages(tieChunks, tieQuestion, 2, shared), tieExpected);
  assert.equal(buildAskPrompt(ask.prompt.question, ask.prompt.passages, shared), ask.prompt.output);
});

test("rewriting a question for passage search matches Python", () => {
  const ask = golden.ask;
  for (const [question, expected] of ask.reads_like) {
    assert.equal(readsLike(question, ask.chunks, shared), expected, question);
  }
  for (const [question, text, expected] of ask.search_prompt) {
    assert.equal(buildSearchPrompt(question, text, shared), expected, question);
  }
  for (const [reply, expected] of ask.search_reply) {
    assert.equal(searchQuestion(reply, shared), expected, JSON.stringify(reply));
  }
});

test("reading time matches Python", () => {
  for (const [text, expected] of golden.reading) {
    assert.deepEqual(readingTime(text, shared), expected, JSON.stringify(text));
  }
});

test("link ranking prefers the site's own policy and trusts the anchor text", () => {
  const profile = shared.discovery.privacy;
  const own = (url) => new URL(url).hostname === "ex.com";
  const ranked = (links) => rankCandidates(links, profile, own).map((c) => c.url);
  assert.equal(
    ranked([
      { url: "https://policies.google.com/privacy", text: "Privacy Policy" },
      { url: "https://ex.com/privacy", text: "Privacy" },
    ])[0],
    "https://ex.com/privacy",
  );
  assert.equal(
    ranked([
      { url: "https://ex.com/legal", text: "Legal" },
      { url: "https://ex.com/p/123", text: "Privacy Policy" },
    ])[0],
    "https://ex.com/p/123",
  );
});

test("a card that mentions privacy is not a policy link", () => {
  const ranked = rankCandidates(
    [
      { url: "https://github.com/logseq/logseq", text: "logseq / logseq a privacy-first, open-source platform for knowledge management" },
      { url: "https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement", text: "Privacy" },
    ],
    shared.discovery.privacy,
  );
  assert.ok(ranked[0].url.endsWith("github-general-privacy-statement"));
});

test("a cue word in the hostname does not make every link a candidate", () => {
  const links = [
    { url: "https://data-protection.example/about", text: "About" },
    { url: "https://data-protection.example/legal/privacy", text: "x" },
  ];
  assert.deepEqual(
    rankCandidates(links, shared.discovery.privacy).map((c) => c.url),
    ["https://data-protection.example/legal/privacy"],
  );
});

test("our privacy policy beats a product named after it", () => {
  const ranked = rankCandidates(
    [
      { url: "https://termly.io/products/privacy-policy-generator/", text: "Privacy Policy Generator" },
      { url: "https://termly.io/our-privacy-policy/", text: "Our Privacy Policy" },
    ],
    shared.discovery.privacy,
  );
  assert.equal(ranked[0].url, "https://termly.io/our-privacy-policy/");
});

test("an article slug that mentions a policy ranks after the policy", () => {
  const ranked = rankCandidates(
    [
      { url: "https://e.com/attractions/prhgvzvmraqx-private-tour-sintra-cape-town-privacy-policy-estoril.ar.html", text: "Sintra tour" },
      { url: "https://e.com/content/privacy.html", text: "Privacy" },
    ],
    shared.discovery.privacy,
  );
  assert.equal(ranked[0].url, "https://e.com/content/privacy.html");
});

test("article slugs: titles keep their dots, segments are decoded, URL-only articles are dropped", () => {
  assert.ok(isArticleSlug("https://e.com/the.ultimate.guide.to.your.privacy-policy.today.html"));
  assert.ok(!isArticleSlug("https://e.com/privacy-policy-%E6%97%A5%E6%9C%AC%E8%AA%9E"));
  assert.ok(!isArticleSlug("https://e.com/privacy-policy-%E0%A4%A"));
  const links = [{ url: "https://e.com/the-ultimate-guide-to-your-privacy-policy-today", text: "Read more" }];
  assert.deepEqual(rankCandidates(links, shared.discovery.privacy), []);
});

test("a long title in any path segment marks an article", () => {
  assert.ok(isArticleSlug("https://e.com/b/Targus-Computer-Screen-Privacy-Filters-for-Universal/170597/bn_9026033"));
  assert.ok(!isArticleSlug("https://e.com/help/policies/member-behaviour-policies/user-privacy-notice-privacy-policy?id=4260"));
});

test("past versions rank after the current document, as in discovery.py", () => {
  const profile = shared.discovery.terms;
  const current = scoreCandidate("https://e.com/legal", "Legal", profile);
  for (const [url, archived] of [
    ["https://e.com/policy-archives/terms-of-service-api/2015-05-25", true],
    ["https://e.com/privacy/previous-versions", true],
    ["https://e.com/legal/rules/terms-of-use-archive/v12032026/", true],
    ["https://e.com/legal/policy_archive", true],
    ["https://e.com/legal/archived-terms", false],
    ["https://e.com/terms-of-service/user", false],
    ["https://e.com/blog/2024/privacy", false],
  ]) {
    assert.equal(scoreCandidate(url, "Terms of Service", profile)[0] === 1, archived, url);
  }
  assert.equal(current[0], 0);
});

test("data practices match the Python extraction", () => {
  const flows = golden.flows;
  for (const [site, expected] of flows.service_name) assert.equal(serviceName(site, shared), expected, String(site));
  for (const [reply, site, expected] of flows.parse) {
    assert.deepEqual(parseFlows(reply, flows.source, serviceName(site, shared), shared), expected, `${JSON.stringify(reply)} ${site}`);
  }
  for (const [text, expected] of flows.prompt) assert.equal(buildFlowsPrompt(text, shared), expected, text);
  for (const [n, lengths] of flows.parts) {
    const text = "\u{1F600}" + "x".repeat(Math.max(n - 1, 0));
    assert.deepEqual(flowsParts(text, shared).map((p) => [...p].length), lengths, String(n));
  }
  for (const [text, expected] of flows.salvage) assert.deepEqual(salvageReply(text), expected, String(text));
  for (const [replies, text, site, expected] of flows.extract) {
    const parts = flowsParts(text, shared);
    const outcomes = parts.map((part, i) =>
      replies[i] ? [parseFlows(replies[i], part, serviceName(site, shared), shared), Boolean(replies[i].cut_off)] : null,
    );
    assert.deepEqual(summarizeFlows(outcomes, text, shared), expected);
  }
});

test("a run of spaces after a bracket is defanged in linear time", () => {
  const start = performance.now();
  buildUserPrompt("<" + " ".repeat(9000) + "X", "terms", shared);
  // The backtracking pattern took most of a second here; the linear one under a millisecond.
  assert.ok(performance.now() - start < 100);
});

test("clause denials match the Python decisions", () => {
  for (const [key, quote, expected] of golden.denials) assert.equal(denies(key, quote, shared), expected, `${key}: ${quote}`);
});
