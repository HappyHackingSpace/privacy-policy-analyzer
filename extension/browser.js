// DOM side of direct mode: load a page and turn it into text and links. Kept apart
// from direct.js because it needs DOMParser, which only exists in the browser.

import { withoutTracking } from "./pipeline.js";

// Bigger pages are not policies; reading stops at the cap, so a hostile page cannot exhaust memory.
const MAX_PAGE_BYTES = 5_000_000;
const DROP = "script, style, noscript, template, svg, canvas, iframe, nav, header, footer, aside, form, button, [hidden], [aria-hidden='true']";
const BLOCK = new Set(["ADDRESS", "ARTICLE", "BLOCKQUOTE", "BR", "DD", "DIV", "DL", "DT", "FIGCAPTION", "H1", "H2", "H3", "H4", "H5", "H6", "HR", "LI", "MAIN", "OL", "P", "PRE", "SECTION", "TABLE", "TD", "TH", "TR", "UL"]);

/** Readable text of the main content, with line breaks between blocks (like the CLI's HTTP fallback). */
export function extractText(doc) {
  const root = (doc.querySelector("main, [role='main'], article") || doc.body)?.cloneNode(true);
  if (!root) return "";
  root.querySelectorAll(DROP).forEach((el) => el.remove());
  const parts = [];
  const walk = (node) => {
    for (const child of node.childNodes) {
      if (child.nodeType === 3) parts.push(child.data);
      else if (child.nodeType === 1) {
        const block = BLOCK.has(child.tagName);
        if (block) parts.push("\n");
        walk(child);
        if (block) parts.push("\n");
      }
    }
  };
  walk(root);
  return parts
    .join("")
    .split("\n")
    .map((line) => line.replace(/\s+/g, " ").trim())
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export function linksFrom(doc, baseUrl) {
  const links = [];
  for (const a of doc.querySelectorAll("a[href]")) {
    let url;
    try {
      url = new URL(a.getAttribute("href"), baseUrl);
    } catch {
      continue;
    }
    if (url.protocol === "http:" || url.protocol === "https:") links.push({ url: withoutTracking(url.href), text: (a.textContent || "").trim() });
  }
  return links;
}

async function readCapped(resp) {
  if (Number(resp.headers.get("content-length") || 0) > MAX_PAGE_BYTES || !resp.body) return null;
  const reader = resp.body.getReader();
  const parts = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_PAGE_BYTES) {
        await reader.cancel();
        return null;
      }
      parts.push(value);
    }
  } catch {
    return null;
  }
  return new TextDecoder().decode(await new Blob(parts).arrayBuffer());
}

/** Fetch a page without cookies and parse it; null when it is missing, not HTML, or too big. */
export async function loadPage(url) {
  let resp;
  try {
    resp = await fetch(url, { credentials: "omit", redirect: "follow" });
  } catch {
    return null;
  }
  if (!resp.ok || !(resp.headers.get("content-type") || "").includes("html")) return null;
  const html = await readCapped(resp);
  if (html === null) return null;
  const doc = new DOMParser().parseFromString(html, "text/html");
  return { url: resp.url || url, text: extractText(doc), links: linksFrom(doc, resp.url || url) };
}
