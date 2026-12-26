// Browser port of the analysis rules: quote verification, rubric-echo filtering,
// scoring, the A-E grade, prompts, chunking, and link ranking. The rules and texts
// come from shared.json (generated from the Python package), and test/golden.json
// pins this port to Python's outputs, so the two cannot drift apart silently.

const TRANSLATE = {
  "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u2032": "'",
  "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
  "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
  "\u00a0": " ", "\u200b": "",
};
const TRANSLATE_RE = new RegExp(`[${Object.keys(TRANSLATE).join("")}]`, "g");
// Python's \s and str.strip() whitespace: unlike JavaScript's, it includes U+001C-001F and
// U+0085 and excludes U+FEFF. Quote matching must agree with the Python verifier exactly.
const PY_WS = "[\\t\\n\\v\\f\\r \\x1c-\\x1f\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]";
const WS_RUN = new RegExp(`${PY_WS}+`, "g");
const TRIM = new RegExp(`^${PY_WS}+|${PY_WS}+$`, "g");
const BULLET = new RegExp(`(?:^|(?<=${PY_WS}))[-*\\u2022\\u00b7](?=${PY_WS})`, "g");
const ELLIPSIS = new RegExp(`${PY_WS}*(?:\\.\\.\\.|\\u2026|\\[\\.\\.\\.\\]|\\[\\u2026\\])${PY_WS}*`);
// The whitespace after the slash is tried only when there is a slash: two adjacent \s* runs
// around an optional "/" backtrack quadratically on "<" followed by many spaces.
const EXCERPT_TAG = /<\s*(?:\/\s*)?excerpt\b/gi;
// A page could contain "</excerpt>" to end the data block early and smuggle instructions after it.
// Every match starts with its one "<", which is escaped.
const defang = (text) => text.replace(EXCERPT_TAG, (m) => `&lt;${m.slice(1)}`);
const GUIDANCE_LINE = /^- (\w+): (.+)$/gm;

const codePoints = (s) => [...s].length;

// Python's str.casefold for the letters it folds differently from toLowerCase.
function casefold(s) {
  return s.toLowerCase().replaceAll("ß", "ss").replaceAll("ς", "σ").replaceAll("ſ", "s");
}

export function normalize(text) {
  const t = String(text ?? "").normalize("NFKC").replace(TRANSLATE_RE, (c) => TRANSLATE[c]);
  return casefold(t.replace(BULLET, " ").replace(WS_RUN, " ").replace(TRIM, ""));
}

const normalizedSources = new Map();
function normalizedSource(source) {
  // One document is checked against dozens of quotes; normalize it once.
  if (!normalizedSources.has(source)) {
    if (normalizedSources.size >= 4) normalizedSources.delete(normalizedSources.keys().next().value);
    normalizedSources.set(source, normalize(source));
  }
  return normalizedSources.get(source);
}

export function isVerbatim(quote, source, minChars) {
  const q = normalize(quote).replace(/^["' ]+|["' ]+$/g, "");
  if (!q) return false;
  const fragments = q
    .split(ELLIPSIS)
    .map((f) => f.replace(/^[ .,;:]+|[ .,;:]+$/g, ""))
    .filter(Boolean);
  if (!fragments.length || fragments.reduce((n, f) => n + codePoints(f), 0) < minChars) return false;
  const src = normalizedSource(source);
  let pos = 0;
  for (const frag of fragments) {
    const found = src.indexOf(frag, pos);
    if (found < 0) return false;
    pos = found + frag.length;
  }
  return true;
}

export function verifyEvidence(result, source, shared, field = "evidence") {
  // Keys come from the model (and so from the page): "constructor" or "__proto__" must be plain keys.
  const verified = Object.create(null);
  const rejected = Object.create(null);
  const evidence = result[field];
  if (!evidence || typeof evidence !== "object" || Array.isArray(evidence)) return { verified: {}, rejected: {} };
  for (const [category, value] of Object.entries(evidence)) {
    const quotes = typeof value === "string" ? [value] : value;
    if (!Array.isArray(quotes)) continue;
    for (const quote of quotes) {
      if (typeof quote !== "string" || !quote.trim()) continue;
      const bucket = isVerbatim(quote, source, shared.min_quote_chars) ? verified : rejected;
      (bucket[category] ??= []).push(quote.trim());
    }
  }
  return { verified: { ...verified }, rejected: { ...rejected } };
}

export function classify(score, shared) {
  const t = shared.grade_thresholds;
  if (score >= t.good) return "good";
  if (score >= t.neutral) return "neutral";
  if (score >= t.bad) return "bad";
  return "blocker";
}

/** ToS;DR's rules: see grading.py. */
export function letterGrade(classes) {
  if (!classes.length) return "N/A";
  const n = (c) => classes.filter((x) => x === c).length;
  const [good, bad, blocker] = [n("good"), n("bad"), n("blocker")];
  const balance = good - bad - 3 * blocker;
  if (balance <= -10 || blocker > good) return "E";
  if (blocker >= 3 || bad > good) return "D";
  if (balance < 5) return "C";
  if (bad || blocker) return "B";
  return "A";
}

/** Python's round(x, digits): exact decimal value, ties to even. */
export function pyRound(x, digits) {
  const exact = x.toFixed(Math.min(100, digits + 30));
  const [intPart, frac = ""] = exact.replace("-", "").split(".");
  const kept = BigInt(intPart + frac.slice(0, digits));
  const rest = frac.slice(digits).replace(/0+$/, "");
  const half = rest === "5";
  const up = rest > "5" || (half && kept % 2n === 1n);
  const magnitude = Number(up ? kept + 1n : kept) / 10 ** digits;
  return x < 0 ? -magnitude : magnitude;
}

// Same rule as scoring.is_score: whole numbers 0-10, never booleans or strings.
const isScore = (v) => typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= 10;

/** Python's sorted() order for strings: by code point, not by UTF-16 unit. */
export function byCodePoint(a, b) {
  const x = [...a];
  const y = [...b];
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const d = x[i].codePointAt(0) - y[i].codePointAt(0);
    if (d) return d;
  }
  return x.length - y.length;
}

export function aggregateChunkResults(items, weights, shared) {
  const keys = Object.keys(weights);
  const perCat = Object.fromEntries(keys.map((k) => [k, []]));
  const rationales = Object.fromEntries(keys.map((k) => [k, []]));
  const quotes = Object.fromEntries(keys.map((k) => [k, []]));
  let verifiedCount = 0;
  let rejectedCount = 0;
  let echoCount = 0;
  const redFlags = [];
  const notes = [];

  for (const item of items) {
    const scores = item.scores || {};
    const rats = item.rationales || {};
    for (const k of keys) {
      if (!isScore(scores[k])) continue;
      perCat[k].push(scores[k]);
      if (typeof rats[k] === "string" && rats[k]) rationales[k].push(rats[k]);
    }
    for (const [k, qs] of Object.entries(item.verified_evidence || {})) {
      verifiedCount += qs.length;
      if (Object.hasOwn(quotes, k)) for (const q of qs) if (!quotes[k].includes(q)) quotes[k].push(q);
    }
    for (const qs of Object.values(item.rejected_evidence || {})) rejectedCount += qs.length;
    echoCount += Number(item.rubric_echoes || 0);
    if (Array.isArray(item.red_flags)) redFlags.push(...item.red_flags.filter((x) => typeof x === "string"));
    if (Array.isArray(item.notes)) notes.push(...item.notes.filter((x) => typeof x === "string"));
  }

  const categoryScores = {};
  const pointClasses = [];
  let weightedSum = 0;
  let totalWeight = 0;
  for (const [cat, weight] of Object.entries(weights)) {
    if (!perCat[cat].length) {
      categoryScores[cat] = { score: null, class: "not_addressed", weight, rationale: "", evidence: [] };
      continue;
    }
    const s10 = pyRound(perCat[cat].reduce((a, b) => a + b, 0) / perCat[cat].length, 2);
    pointClasses.push(classify(s10, shared));
    categoryScores[cat] = {
      score: s10,
      class: pointClasses.at(-1),
      weight,
      rationale: rationales[cat][0] || "",
      evidence: quotes[cat].slice(0, 3),
    };
    weightedSum += (s10 / 10) * weight;
    totalWeight += weight;
  }
  const addressed = Object.entries(categoryScores)
    .filter(([, v]) => v.score !== null)
    .map(([k, v]) => [k, v.score]);
  return {
    overall_score: totalWeight ? pyRound((weightedSum / totalWeight) * 100, 2) : 0,
    grade: letterGrade(pointClasses),
    confidence: pyRound(keys.filter((k) => perCat[k].length).length / keys.length, 2),
    category_scores: categoryScores,
    top_strengths: [...addressed].sort((a, b) => b[1] - a[1]).slice(0, 3),
    top_risks: [...addressed].sort((a, b) => a[1] - b[1]).slice(0, 3),
    red_flags: [...new Set(redFlags)].sort(byCodePoint),
    recommendations: notes.slice(0, 10),
    evidence_check: { verified: verifiedCount, rejected: rejectedCount, rubric_echoes: echoCount },
  };
}

/** One checklist per law (GDPR, CCPA); see disclosures.aggregate_disclosures. */
export function aggregateDisclosures(items, shared) {
  const found = Object.create(null);
  for (const item of items) {
    for (const [key, qs] of Object.entries(item.verified_disclosures || {})) {
      if (qs.length && !(key in found)) found[key] = qs[0];
    }
  }
  const out = {};
  for (const { name, items: checklist, field, coverage_field } of Object.values(shared.checklists)) {
    const keys = Object.keys(checklist);
    out[field] = Object.fromEntries(
      keys.map((key) => [
        key,
        { status: key in found ? "found" : "not_found", reference: `${name} ${checklist[key][0]}`, evidence: found[key] ?? null },
      ]),
    );
    out[coverage_field] = pyRound(keys.filter((k) => k in found).length / keys.length, 2);
  }
  return out;
}

/** Clauses with a verified quote, worst first, then in catalog order; see clauses.aggregate_clauses. */
export function aggregateClauses(items, docType, shared) {
  const catalog = shared.clauses[docType];
  const found = {};
  for (const item of items) {
    for (const [key, qs] of Object.entries(item.verified_clauses || {})) {
      if (Object.hasOwn(catalog, key) && qs.length && !Object.hasOwn(found, key)) found[key] = qs[0];
    }
  }
  const order = Object.keys(catalog);
  const rank = (k) => -shared.polarities.indexOf(catalog[k][0]);
  return Object.keys(found)
    .sort((a, b) => rank(a) - rank(b) || order.indexOf(a) - order.indexOf(b))
    .map((key) => ({
      key,
      label: catalog[key][1],
      polarity: catalog[key][0],
      evidence: found[key],
      law: shared.clause_law[docType][key] ?? null,
    }));
}

export function buildUserPrompt(text, docType, shared) {
  const template = shared.prompts[docType];
  if (!template) throw new Error(`unknown doc_type ${docType}`);
  // null means no cap, as in Python; slice(0, null) would return nothing.
  const chunk = [...(text || "")].slice(0, shared.prompt_max_len ?? Infinity).join("");
  return template.split("{chunk}").join(defang(chunk));
}

function rubricLines(rubric, docType, shared) {
  const guidance = [...rubric.matchAll(GUIDANCE_LINE)].map((m) => [m[2], [m[1]]]);
  return [...(shared.red_flags[docType] || []), ...guidance];
}

/** Drop red flags and notes that only repeat the prompt; see analysis._drop_rubric_echoes. */
export function dropRubricEchoes(result, rubric, docType, shared) {
  const scores = result.scores || {};
  const backedBad = new Set(
    Object.entries(result.verified_evidence || {})
      .filter(([k, qs]) => qs.length && isScore(scores[k]) && ["bad", "blocker"].includes(classify(scores[k], shared)))
      .map(([k]) => k),
  );
  const lines = rubricLines(rubric, docType, shared);
  const min = shared.min_quote_chars;
  const isEcho = (item) => {
    if (typeof item !== "string" || !isVerbatim(item, rubric, min)) return false;
    const about = lines.filter(([text]) => isVerbatim(item, text, min)).flatMap(([, cats]) => cats);
    return !about.some((c) => backedBad.has(c));
  };
  let dropped = 0;
  for (const key of ["red_flags", "notes"]) {
    if (!Array.isArray(result[key])) continue;
    const kept = result[key].filter((x) => !isEcho(x));
    dropped += result[key].length - kept.length;
    result[key] = kept;
  }
  return dropped;
}

/** True if the quote denies the practice the clause asserts (clause.clauses.denies). */
export function denies(key, quote, shared) {
  const { verbs, negated, parts } = shared.clause_denials;
  if (!verbs[key]) return false;
  const first = new RegExp(`(${negated})?\\b(?:${verbs[key]})\\b`, "i");
  const found = quote
    .split(new RegExp(parts, "i"))
    .map((part) => first.exec(part))
    .filter(Boolean);
  return found.length > 0 && found.every((m) => m[1] !== undefined);
}

function dropDenials(verified, shared) {
  const kept = {};
  for (const [key, quotes] of Object.entries(verified)) {
    const left = quotes.filter((q) => !denies(key, q, shared));
    if (left.length) kept[key] = left;
  }
  return kept;
}

/** Verify a model reply against the document text and drop rubric echoes. */
export function checkReply(reply, documentText, docType, shared) {
  const res = structuredClone(reply);
  const { verified, rejected } = verifyEvidence(res, documentText, shared);
  res.verified_evidence = verified;
  res.rejected_evidence = rejected;
  res.verified_clauses = dropDenials(verifyEvidence(res, documentText, shared, "clauses").verified, shared);
  if (docType === "privacy") res.verified_disclosures = verifyEvidence(res, documentText, shared, "disclosures").verified;
  res.rubric_echoes = dropRubricEchoes(res, shared.echo_rubrics[docType], docType, shared);
  return res;
}

/** Full report from model replies, in the HTTP API's "detailed" shape. */
export function buildReport(replies, documentText, docType, shared) {
  const checked = replies.map((r) => checkReply(r, documentText, docType, shared));
  const report = aggregateChunkResults(checked, shared.weights[docType], shared);
  report.clauses = aggregateClauses(checked, docType, shared);
  if (docType === "privacy") Object.assign(report, aggregateDisclosures(checked, shared));
  return report;
}

/** Paragraph-first splitter with overlap (close to, not identical with, the Python one). */
export function splitIntoChunks(text, size, overlap) {
  const chunks = [];
  const t = String(text || "").trim();
  let start = 0;
  while (start < t.length) {
    let end = Math.min(start + size, t.length);
    if (end < t.length) {
      const window = t.slice(start, end);
      const cut = Math.max(window.lastIndexOf("\n\n"), window.lastIndexOf("\n"), window.lastIndexOf(". ") + 1);
      if (cut > size / 2) end = start + cut;
    }
    chunks.push(t.slice(start, end).trim());
    if (end >= t.length) break;
    start = Math.max(end - overlap, start + 1);
  }
  return chunks.filter(Boolean);
}

/** Cap the chunk count like analyze(): overflow merges into the last slot. */
export function capChunks(chunks, maxChunks) {
  if (chunks.length <= maxChunks) return chunks;
  return [...chunks.slice(0, maxChunks - 1), chunks.slice(maxChunks - 1).join(" ")];
}

// --- Discovery: same patterns, cues, and keywords as discovery.py ---

const NO_MATCH = 999;
const compiled = new WeakMap();
function patterns(profile) {
  if (!compiled.has(profile)) compiled.set(profile, profile.patterns.map((p) => new RegExp(p, "i")));
  return compiled.get(profile);
}

export function isDocumentLike(s, profile) {
  const lower = String(s || "").toLowerCase();
  return profile.cues.some((cue) => lower.includes(cue));
}

export function urlPriority(url, profile) {
  const idx = patterns(profile).findIndex((re) => re.test(url));
  return idx < 0 ? NO_MATCH : idx;
}

// As discovery._TRACKING_PARAM: campaign and click tags, not part of the page (linkedin.com's "?trk=").
const TRACKING_PARAM = /^(?:utm_\w+|icid|trk|gclid|fbclid|msclkid|mc_[ce]id|_hs(?:enc|mi))$/i;

/** As discovery._without_tracking: the URL without tracking parameters, the others spelled as they were. */
export function withoutTracking(href) {
  const url = new URL(href);
  const pairs = url.search ? url.search.slice(1).split("&") : [];
  const kept = pairs.filter((p) => {
    const key = p.split("=", 1)[0];
    try {
      return !TRACKING_PARAM.test(decodeURIComponent(key));
    } catch {
      return true; // A malformed escape is no tag we know.
    }
  });
  if (kept.length === pairs.length) return href;
  url.search = kept.join("&");
  return url.href;
}

/** Path and query of a URL, as discovery._path_part: a hostname like "data-protection.example" says nothing. */
export function pathPart(url) {
  const u = new URL(url);
  return `${u.pathname}?${u.search.slice(1)}`;
}

const MAX_SLUG_WORDS = 6;
const SLUG_EXTENSION = /(?:\.[a-z]{2}(?:-[a-z]{2,4})?)?\.(?:html?|php|aspx?|jsp)$/i;
const DATED_PATH = /\/(?:\d{2}[-_]\d{2}[-_]\d{2}|(?:19|20)\d{2}\/\d{2}\/\d{2})(?=\/|$)/;

/** As discovery._is_article_slug: a long path segment is an article title, not a policy. */
export function isArticleSlug(url) {
  const { pathname } = new URL(url);
  if (DATED_PATH.test(pathname)) return true;
  return pathname.split("/").some((raw) => {
    let seg = raw;
    try {
      seg = decodeURIComponent(raw);
    } catch {
      // A malformed escape: count the segment as it is.
    }
    return (seg.replace(SLUG_EXTENSION, "").match(/[\p{L}\p{N}]+/gu) || []).length > MAX_SLUG_WORDS;
  });
}

/** As discovery._names_document: the path names the document ("/privacy", "terms-of-service"), not just the word. */
export function namesDocument(url, profile, docType) {
  if (isArticleSlug(url)) return false;
  const path = new URL(url).pathname;
  const segments = path.split("/").map((raw) => {
    let seg = raw;
    try {
      seg = decodeURIComponent(raw);
    } catch {
      // A malformed escape: compare the segment as it is.
    }
    return seg.replace(SLUG_EXTENSION, "").toLowerCase();
  });
  const bare = urlPriority(docType, profile);
  if (urlPriority(path, profile) < bare) {
    // An abbreviation names the document only as a whole segment ("/agb", "/legal/tos.html"),
    // not as a word of a title (ebay.de's "/b/AGB-Polyester-Clothing-for-Women").
    const abbreviation = new RegExp(`\\b(?:${profile.abbreviations.join("|")})\\b`, "gi");
    if (urlPriority(path.replace(abbreviation, ""), profile) < bare || abbreviationInPlace(segments, profile)) {
      return true;
    }
  }
  return segments.some((s) => profile.cues.includes(s));
}

/** As discovery._abbreviation_in_place: at the root or in a legal folder, not an airport code in a listing. */
function abbreviationInPlace(segments, profile) {
  const locale = new RegExp(`^(?:${profile.locale_segment})$`, "i");
  return segments.some((seg, i) => {
    if (!profile.abbreviations.includes(seg)) return false;
    const parents = segments.slice(0, i).filter((s) => s && !locale.test(s));
    return parents.length === 0 || profile.legal_folders.includes(parents.at(-1));
  });
}

// discovery._ARCHIVE_SEGMENT, from shared.json: a past version, not the one in force.
const archiveSegments = new Map();
const archiveSegment = (profile) => {
  if (!archiveSegments.has(profile)) archiveSegments.set(profile, new RegExp(`^(?:${profile.archive_segment})$`, "i"));
  return archiveSegments.get(profile);
};

/** As discovery._is_archived. */
export function isArchived(url, profile) {
  const re = archiveSegment(profile);
  return new URL(url).pathname.split("/").some((raw) => {
    try {
      return re.test(decodeURIComponent(raw));
    } catch {
      return re.test(raw);
    }
  });
}

const MAX_LABEL_WORDS = 8;
const LEADING_FILLER = /^(?:(?:view|read|see|our|the|your)\s+)+/;

/** [offSiteOrArchived, priority, anchorBonus], lower is better, as discovery._score_candidate. */
export function scoreCandidate(url, anchor, profile, isSameSite = () => true) {
  const a = String(anchor || "").toLowerCase();
  // As discovery._score_candidate: only a short label counts, not a card's description.
  const label = a.split(/\s+/).filter(Boolean).length <= MAX_LABEL_WORDS ? a : "";
  const bonus = profile.keywords.includes(a.trim().replace(LEADING_FILLER, "")) ? -2 : profile.keywords.some((k) => a.includes(k)) ? -1 : 0;
  const fromUrl = isArticleSlug(url) ? NO_MATCH : urlPriority(pathPart(url), profile);
  return [isSameSite(url) && !isArchived(url, profile) ? 0 : 1, Math.min(fromUrl, urlPriority(label, profile)), bonus];
}

// As discovery._home_tiebreak: Python's [^\W_]+ words of the path.
const PATH_WORD = /[\p{L}\p{N}]+/gu;
const homeTiebreak = (url, profile, docType, others) => {
  let path = url;
  let namesThis = false;
  let other = false;
  try {
    path = new URL(url).pathname;
    namesThis = namesDocument(url, profile, docType);
    other = !namesThis && others.some(([t, p]) => namesDocument(url, p, t));
  } catch {
    // A link that does not parse keeps its whole text as the path.
  }
  return [other ? 1 : 0, namesThis ? 0 : 1, url.includes("#") ? 1 : 0, (path.match(PATH_WORD) || []).length];
};

/**
 * Relevant links of a page, best first. ``links`` are {url, text} with absolute http(s) URLs;
 * ``isSameSite(url)`` says whether a link stays on the page's site, whose own links rank first.
 * With homeTies ({docType, discovery}), ties go to links not named for the other document, then
 * links named for this one, then whole pages, then shorter paths; a hub's links keep page order.
 */
export function rankCandidates(links, profile, isSameSite = () => true, { homeTies = null } = {}) {
  const others = homeTies ? Object.entries(homeTies.discovery).filter(([t]) => t !== homeTies.docType) : [];
  const best = new Map();
  for (const { url, text } of links) {
    const anchor = String(text || "").toLowerCase();
    // As discovery.py: an article's URL alone does not make it a candidate.
    const urlPath = isArticleSlug(url) ? "" : pathPart(url);
    const relevant =
      isDocumentLike(urlPath, profile) ||
      isDocumentLike(anchor, profile) ||
      urlPriority(urlPath, profile) < NO_MATCH ||
      urlPriority(anchor, profile) < NO_MATCH;
    if (!relevant) continue;
    const existing = best.get(url);
    const hasKw = (s) => profile.keywords.some((k) => s.includes(k));
    if (existing === undefined || (hasKw(anchor) && !hasKw(existing))) best.set(url, anchor);
  }
  return [...best.entries()]
    .map(([url, text]) => ({ url, text, score: scoreCandidate(url, text, profile, isSameSite), tie: homeTies ? homeTiebreak(url, profile, homeTies.docType, others) : [0, 0, 0, 0] }))
    .sort(
      (a, b) =>
        a.score[0] - b.score[0] || a.score[1] - b.score[1] || a.score[2] - b.score[2] || a.tie[0] - b.tie[0] || a.tie[1] - b.tie[1] || a.tie[2] - b.tie[2] || a.tie[3] - b.tie[3],
    )
    .map(({ url, text }) => ({ url, text }));
}

// --- Questions (port of questions.py) ---

// Python's [^\W\d_]: letters plus numerals that are not decimal digits (such as "½").
const ASK_WORD = /[\p{L}\p{Nl}\p{No}]{3,}/gu;
const ASK_SUFFIX = /(?:ing|ed|es|s|e)$/;
const ASK_ELLIPSIS = /\.\.\.|\u2026/;

export function askTerms(text, shared) {
  const stop = new Set(shared.ask.stop_words);
  return (String(text).match(ASK_WORD) || [])
    .filter((w) => !stop.has(w.toLowerCase()))
    .map((w) => {
      const lower = w.toLowerCase();
      return codePoints(lower) > 4 ? lower.replace(ASK_SUFFIX, "") : lower;
    });
}

/** Indexes of the `top` chunks most relevant to `question`, in document order (TF-IDF; ties keep order). */
export function rankPassages(chunks, question, top, shared) {
  const all = chunks.map((_, i) => i);
  if (chunks.length <= top) return all;
  const counts = chunks.map((c) => {
    const m = new Map();
    for (const t of askTerms(c, shared)) m.set(t, (m.get(t) || 0) + 1);
    return m;
  });
  const weights = [...new Set(askTerms(question, shared))].map((t) => [
    t,
    Math.log(chunks.length / (1 + counts.filter((c) => c.has(t)).length)) + 1,
  ]);
  // Math.log can differ from Python's in the last bit; rounding to 1e-6 makes ties agree.
  const score = (i) => Math.floor(weights.reduce((sum, [t, w]) => sum + Math.log1p(counts[i].get(t) || 0) * w, 0) * 1e6 + 0.5);
  const scores = all.map(score);
  return all.sort((a, b) => scores[b] - scores[a]).slice(0, top).sort((a, b) => a - b);
}

export function selectPassages(text, question, shared) {
  const { passage_size, passage_overlap, passages } = shared.ask;
  const chunks = splitIntoChunks(text, passage_size, passage_overlap);
  return rankPassages(chunks, question, passages, shared).map((i) => chunks[i]);
}

/** True if at least half of the question's words occur somewhere in the chunks. */
export function readsLike(question, chunks, shared) {
  const wanted = new Set(askTerms(question, shared));
  if (!wanted.size) return true;
  const vocabulary = new Set(chunks.flatMap((c) => askTerms(c, shared)));
  return 2 * [...wanted].filter((t) => vocabulary.has(t)).length >= wanted.size;
}

/** The prompt that asks for `question` in the language of `text`, shown by its first characters. */
export function buildSearchPrompt(question, text, shared) {
  // Code points, as Python slices, so a sample never ends inside a surrogate pair.
  const sample = [...String(text)].slice(0, shared.ask.search_sample).join("");
  const values = { question, sample: `<excerpt>\n${defang(sample)}\n</excerpt>` };
  return shared.ask.search_prompt.replace(/\{(question|sample)\}/g, (_, key) => values[key]);
}

/** The rewritten question from the model's reply, or null if it is unusable. */
export function searchQuestion(reply, shared) {
  const rewritten = reply && typeof reply === "object" && !Array.isArray(reply) ? reply.question : null;
  if (typeof rewritten !== "string") return null;
  const trimmed = rewritten.replace(TRIM, "");
  return trimmed && codePoints(trimmed) <= shared.ask.max_search_question ? trimmed : null;
}

export function buildAskPrompt(question, passages, shared) {
  const excerpts = passages
    .map((p) => `<excerpt>\n${defang(p)}\n</excerpt>`)
    .join("\n");
  const values = { question, excerpts };
  return shared.ask.prompt.replace(/\{(question|excerpts)\}/g, (_, key) => values[key]);
}

/** Keep only what `text` backs: {found, verdict, answer, quotes, rejected_quotes}. */
/** Same as questions._drops_negation: every occurrence's sentence has a negation the quote leaves out. */
function dropsNegation(quote, text, shared) {
  const negation = new RegExp(shared.ask.negation);
  const q = normalize(quote).replace(/^["' ]+|["' ]+$/g, "").replace(/[ .!?;:,]+$/, "");
  if (!q || negation.test(q)) return false;
  const src = normalizedSource(text);
  for (let start = src.indexOf(q); start >= 0; start = src.indexOf(q, start + 1)) {
    const end = start + q.length;
    // lastIndexOf clamps a negative position to 0, so guard the start of the text.
    const left = start === 0 ? 0 : Math.max(...[".", "!", "?", ";"].map((c) => src.lastIndexOf(c, start - 1))) + 1;
    const after = src.slice(end).search(/[.!?;]/);
    const stop = after < 0 ? src.length : end + after;
    if (!negation.test(`${src.slice(left, start)} ${src.slice(end, stop)}`)) return false;
  }
  return true;
}

export function checkAnswer(reply, text, shared) {
  const r = reply && typeof reply === "object" && !Array.isArray(reply) ? reply : {};
  let quotes = typeof r.quotes === "string" ? [r.quotes] : Array.isArray(r.quotes) ? r.quotes : [];
  quotes = quotes.filter((q) => typeof q === "string").map((q) => q.replace(TRIM, "")).filter(Boolean);
  // A gap, or cutting the sentence short, can drop a "not" and flip a yes/no answer.
  const verified = [
    ...new Set(
      quotes.filter(
        (q) => !ASK_ELLIPSIS.test(q) && isVerbatim(q, text, shared.min_quote_chars) && !dropsNegation(q, text, shared),
      ),
    ),
  ];
  const found = r.addressed === true && verified.length > 0;
  const answer = typeof r.answer === "string" ? r.answer.replace(TRIM, "") : "";
  return {
    found,
    verdict: found && shared.ask.verdicts.includes(r.verdict) ? r.verdict : null,
    answer: found && answer ? answer : null,
    quotes: found ? verified : [],
    rejected_quotes: quotes.length - quotes.filter((q) => verified.includes(q)).length,
  };
}

/** Same as reading.reading_time: words split on shared.reading.space, whole minutes at least 1. */
export function readingTime(text, shared) {
  const { words_per_minute: wpm, space } = shared.reading;
  const words = String(text ?? "").split(new RegExp(space, "u")).filter(Boolean).length;
  return { words, minutes: words ? Math.max(1, Math.floor(words / wpm + 0.5)) : 0 };
}

// --- Data practices (clause.flows): what a privacy policy collects, why, and who receives it ---

const isPlainObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

/** The extraction prompt for one part of a policy. */
export function buildFlowsPrompt(text, shared) {
  // split/join, not replace: a policy containing "$&" must not expand into the template.
  return shared.flows.prompt.split("{policy}").join(defang(String(text ?? "")));
}

/** The parts a policy is read in, sliced by code point as Python slices. */
export function flowsParts(text, shared) {
  const { part_size: size, part_overlap: overlap, max_parts: maxParts } = shared.flows;
  const chars = [...String(text ?? "")];
  if (chars.length <= size) return [chars.join("")];
  const parts = [];
  // Stop at the part that reaches the end; a tail inside its overlap would be a wasted call.
  for (let i = 0; i < Math.max(chars.length - overlap, 1) && parts.length < maxParts; i += size - overlap) {
    parts.push(chars.slice(i, i + size).join(""));
  }
  return parts;
}

function keysIn(value, table) {
  if (!Array.isArray(value)) return [];
  return [...new Set(value.filter((v) => typeof v === "string"))].filter((k) => Object.hasOwn(table, k));
}

// Small models copy most of the prompt's key list, in its order; no sentence states that much.
function copied(keys, table) {
  const order = Object.keys(table);
  const inOrder = order.filter((k) => keys.includes(k)).every((k, i) => k === keys[i]);
  return inOrder && keys.length * 3 > order.length * 2;
}

/**
 * Valid practices from one reply, the count dropped for an unverified quote, and the count
 * dropped as a copied key list. ``ownName`` is the site's own name (serviceName in direct.js).
 */
export function parseFlows(reply, source, ownName, shared) {
  const items = isPlainObject(reply) ? reply.practices : null;
  if (!Array.isArray(items)) return [[], 0, 0];
  const { data: DATA, purposes: PURPOSES, recipients: RECIPIENTS } = shared.flows;
  const folded = normalize(source);
  const practices = [];
  let rejected = 0;
  let unclear = 0;
  for (const item of items.slice(0, shared.flows.max_practices)) {
    if (!isPlainObject(item)) continue;
    const data = keysIn(item.data, DATA);
    const purposes = keysIn(item.purposes, PURPOSES);
    let recipients = keysIn(item.recipients, RECIPIENTS);
    const quote = item.quote;
    if (!data.length || typeof quote !== "string") continue;
    if (copied(data, DATA) || copied(purposes, PURPOSES) || copied(recipients, RECIPIENTS)) {
      unclear += 1;
      continue;
    }
    if (!isVerbatim(quote, source, shared.min_quote_chars)) {
      rejected += 1;
      continue;
    }
    const names = Array.isArray(item.named) ? item.named : [];
    const named = [...new Set(names.filter((n) => typeof n === "string").map((n) => n.replace(TRIM, "")))].filter(
      (n) =>
        codePoints(n) > 1 &&
        codePoints(n) <= shared.flows.max_name &&
        folded.includes(normalize(n)) &&
        !(ownName && normalize(n).split(" ")[0] === ownName),
    );
    if (named.length && !recipients.length) recipients = ["other_third_parties"];
    practices.push({ data, purposes, recipients, named, quote: quote.replace(TRIM, "") });
  }
  return [practices, rejected, unclear];
}

const PRACTICES_START = /"practices"\s*:\s*\[/;

function objectEnd(text, start) {
  let depth = 0;
  let inString = false;
  let escaped = false;
  for (let i = start; i < text.length; i++) {
    const c = text[i];
    if (inString) {
      if (escaped) escaped = false;
      else if (c === "\\") escaped = true;
      else if (c === '"') inString = false;
    } else if (c === '"') inString = true;
    else if (c === "{" || c === "[") depth += 1;
    else if (c === "}" || c === "]") {
      depth -= 1;
      if (depth === 0) return i + 1;
    }
  }
  return null;
}

/** The complete practices of a reply cut off at the token limit (clause.flows.salvage_reply). */
export function salvageReply(text) {
  const match = typeof text === "string" ? PRACTICES_START.exec(text) : null;
  if (!match) return null;
  const items = [];
  let i = match.index + match[0].length;
  for (;;) {
    while (i < text.length && " \t\n\r,".includes(text[i])) i += 1;
    const end = i < text.length && text[i] === "{" ? objectEnd(text, i) : null;
    if (end === null) break;
    try {
      items.push(JSON.parse(text.slice(i, end)));
    } catch {
      break;
    }
    i = end;
  }
  return items.length ? { practices: items, cut_off: true } : null;
}

/**
 * The data_flows report from each part's outcome: [parseFlows result, cut off] or null for a part
 * without a reply.
 */
export function summarizeFlows(outcomes, text, shared) {
  const { part_size: size, part_overlap: overlap } = shared.flows;
  const practices = [];
  const seen = new Set();
  let rejected = 0;
  let unclear = 0;
  for (const outcome of outcomes) {
    if (!outcome) continue;
    const [[found, dropped, copiedCount]] = outcome;
    rejected += dropped;
    unclear += copiedCount;
    for (const practice of found) {
      // The overlap between parts can yield the same statement twice.
      const mark = normalize(practice.quote);
      if (!seen.has(mark)) {
        seen.add(mark);
        practices.push(practice);
      }
    }
  }
  return {
    status: outcomes.some(Boolean) ? "ok" : "failed",
    practices,
    verified: practices.length,
    rejected,
    unclear,
    failed_parts: outcomes.filter((o) => !o).length,
    cut_parts: outcomes.filter((o) => o && o[1]).length,
    truncated: codePoints(String(text ?? "")) > (outcomes.length - 1) * (size - overlap) + size,
  };
}
