"""Self-contained HTML report: one file, no scripts, no external requests.

Meant to be attached to a ticket or sent to someone without the tool. Every value
comes from a fetched web page or a model, so everything is escaped, and links are
only emitted for http(s) URLs.
"""

from datetime import datetime, timezone
from html import escape
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

from clause.disclosures import CHECKLISTS
from clause.flows import DATA, PURPOSES, RECIPIENTS

__all__ = ["quote_link", "render_compare_html", "render_html"]

DOC_LABELS = {"privacy": "Privacy policy", "terms": "Terms of service"}
POLARITY_SIGNS = {"good": "+", "neutral": "·", "bad": "−", "blocker": "!"}

# Text fragments match whole words; start and end anchors survive small differences
# in the middle of a long quote better than the full sentence (same as the extension).
_FRAGMENT_WORDS = 5

_CSS = """
:root { color-scheme: light dark;
  --paper:#fff; --surface:#fff; --raised:#f4f4f4; --line:#eee; --edge:#8e8e8e;
  --ink:#171a20; --sub:#393c41; --quiet:#5c5e62; --blue:#3457b1;
  --ok:#12bb00; --wait:#fbb01b; --alert:#ed4e3b; --ok-ink:#0b7a00; --wait-ink:#8a5a00; --bad:#c4301e;
  --state-edge:1px;
  --sans: "Inter", system-ui, -apple-system, "Segoe UI", "Noto Sans", sans-serif; }
@media (prefers-color-scheme: dark) { :root {
  --paper:#000; --surface:#171a20; --raised:#222529; --line:#393c41;
  --ink:#fff; --sub:#a2a3a5; --quiet:#8e8e8e; --blue:#7c9cf0;
  --ok-ink:#12bb00; --wait-ink:#fbb01b; --bad:#f2705f; --state-edge:0px; } }
body { background:var(--paper); color:var(--ink); font:400 15px/1.55 var(--sans);
  font-variant-numeric:tabular-nums; margin:0; }
main { max-width:760px; margin:0 auto; padding:32px 20px 64px; }
h1 { font-size:24px; font-weight:500; margin:0 0 4px; letter-spacing:-.025em; }
h2 { font-size:18px; font-weight:500; letter-spacing:-.02em; margin:0; display:flex; align-items:center; gap:12px; }
h3 { font-size:13px; font-weight:500; color:var(--quiet); margin:24px 0 8px; }
a { color:inherit; text-underline-offset:2px; }
.muted { color:var(--quiet); font-size:13px; }
.claims { margin:2px 0 6px calc(1.2em + 11px); } details summary { cursor:pointer; margin-top:4px; }
section.doc { background:var(--surface); border:1px solid var(--line); border-radius:12px; padding:20px; margin-top:20px; }
/* Grades read as state (A-B ok, C wait, D-E alert); the letter is always shown, and dark ink passes AA on each. */
.grade { display:inline-grid; place-items:center; width:40px; height:40px; border-radius:100px;
  font-weight:600; font-size:20px; color:#171a20; background:var(--raised); }
.grade-a,.grade-b{background:var(--ok);box-shadow:inset 0 0 0 var(--state-edge) var(--ok-ink)}
.grade-c{background:var(--wait);box-shadow:inset 0 0 0 var(--state-edge) var(--wait-ink)}
.grade-d,.grade-e{background:var(--alert);box-shadow:inset 0 0 0 var(--state-edge) var(--bad)}
.grade-na{color:var(--ink)}
ul.plain { list-style:none; padding:0; margin:0; }
.clause { margin:10px 0; }
.law { font-size:.85em; margin:4px 0 0 calc(1.2em + 12px); }
.sign { font-weight:600; display:inline-block; width:1.2em; }
.good .sign { color:var(--ok-ink); } .bad .sign, .blocker .sign, .blocker strong { color:var(--bad); }
blockquote { margin:4px 0 0 1.2em; padding-left:10px; border-left:1px solid var(--edge); color:var(--sub); }
blockquote a { text-decoration:none; } blockquote a:hover { color:var(--ink); }
table { width:100%; border-collapse:collapse; font-size:14px; }
td, th { text-align:left; padding:8px 6px; border-top:1px solid var(--line); vertical-align:top; }
th { font-weight:500; color:var(--quiet); font-size:13px; }
.score { white-space:nowrap; }
.bar { height:4px; background:var(--raised); border-radius:2px; margin-top:4px; }
.bar i { display:block; height:4px; border-radius:2px; background:var(--ink); }
.error { color:var(--bad); }
.change { background:var(--raised); border-radius:10px; padding:6px 10px; }
.change-clauses { margin:6px 0 0; padding-left:22px; }
.change::before { content:""; display:inline-block; width:6px; height:6px; border-radius:50%; background:var(--blue); margin:0 8px 2px 0; }
.matrix th .grade { width:28px; height:28px; font-size:15px; vertical-align:middle; margin-right:6px; }
.matrix td blockquote { margin-left:0; }
.matrix .site { overflow-wrap:anywhere; }
.matrix .law { margin-left:1.2em; }
footer { margin-top:32px; }
svg.flow { width:100%; height:auto; display:block; margin:8px 0 4px; font:400 12px/1 var(--sans); }
.flow text { fill:var(--ink); } .flow .node { fill:var(--sub); } .flow .box { fill:var(--raised); }
.flow .band { fill:none; stroke:var(--edge); stroke-opacity:.45; } .flow .band.alert { stroke:var(--bad); stroke-opacity:.6; }
.flow .head { fill:var(--quiet); font-size:11px; }
"""


def _is_http(url: Any) -> bool:
    return isinstance(url, str) and urlsplit(url).scheme in ("http", "https")


def _fragment_part(words: list[str]) -> str:
    # "-", "," and "&" are text-fragment syntax, so they must stay percent-encoded.
    return quote(" ".join(words), safe="").replace("-", "%2D")


def quote_link(doc_url: str | None, text: str) -> str | None:
    """Link that opens ``doc_url`` scrolled to ``text`` and highlighted, or None."""
    words = (text or "").split()
    if not _is_http(doc_url) or not words:
        return None
    if len(words) <= _FRAGMENT_WORDS * 2:
        fragment = _fragment_part(words)
    else:
        first, last = words[:_FRAGMENT_WORDS], words[-_FRAGMENT_WORDS:]
        fragment = f"{_fragment_part(first)},{_fragment_part(last)}"
    return urlunsplit(urlsplit(doc_url)._replace(fragment="")) + f"#:~:text={fragment}"


def _link(url: Any, label: str) -> str:
    if not _is_http(url):
        return escape(label)
    return f'<a href="{escape(url)}" rel="noopener noreferrer">{escape(label)}</a>'


def _quote(doc_url: str | None, text: str) -> str:
    href = quote_link(doc_url, text)
    body = escape(f"“{text}”")
    if href:
        body = f'<a href="{escape(href)}" rel="noopener noreferrer" title="Show this passage">{body}</a>'
    return f"<blockquote>{body}</blockquote>"


_QUOTES_PER_ROW = 3


_FLOW_WIDTH = 760
_FLOW_LEFT, _FLOW_MID, _FLOW_MID_END, _FLOW_RIGHT = 182, 292, 468, 572
_FLOW_SLOT, _FLOW_GAP, _FLOW_TOP = 30, 8, 22
# Where the data ends up when the policy names no purpose or no recipient.
_NOT_STATED, _KEPT = "not stated", "kept"
_ALERT_PURPOSES, _ALERT_RECIPIENTS = {"advertising"}, {"advertisers", "data_buyers"}


def _wrap(label: str, width: int = 26) -> list[str]:
    """Up to two lines of at most about ``width`` characters; the rest is cut with an ellipsis."""
    lines, line = [], ""
    for word in label.split():
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    lines.append(line)
    if len(lines) > 2:
        lines = [lines[0], lines[1][: width - 1].rstrip() + "\u2026"]
    return lines


def _flow_text(x: float, y: float, label: str, anchor: str) -> str:
    lines = _wrap(label)
    first = y - (len(lines) - 1) * 7 + 4
    spans = "".join(
        f'<tspan x="{x:.1f}" y="{first + i * 14:.1f}">{escape(line)}</tspan>' for i, line in enumerate(lines)
    )
    return f'<text text-anchor="{anchor}">{spans}</text>'


def _flows_diagram(practices: list[dict[str, Any]]) -> str:
    """A static flow diagram: kinds of data, to purposes, to who receives them, sized by practices.

    A purpose gets one box per set of recipients it leads to, so every drawn path (data, box,
    recipient) is one some practice states: merged boxes would draw routes nobody stated.
    Inline SVG with no script, so the report stays self-contained; the table after it carries
    the same facts with their quotes, for screen readers and for checking.
    """
    recipient_order, purpose_order = list(RECIPIENTS) + [_KEPT], list(PURPOSES) + [_NOT_STATED]
    left: dict[tuple[str, Any], int] = {}
    right: dict[tuple[Any, str], int] = {}
    for practice in practices:
        kinds_here = [d for d in practice.get("data") or [] if d in DATA]
        if not kinds_here:
            continue
        purposes = [p for p in practice.get("purposes") or [] if p in PURPOSES] or [_NOT_STATED]
        recipients = [r for r in practice.get("recipients") or [] if r in RECIPIENTS] or [_KEPT]
        to = tuple(sorted(set(recipients), key=recipient_order.index))
        for purpose in purposes:
            box = (purpose, to)
            for data in kinds_here:
                left[(data, box)] = left.get((data, box), 0) + 1
            for recipient in to:
                right[(box, recipient)] = right.get((box, recipient), 0) + 1
    if not left:
        return ""

    kinds = [d for d in DATA if any(pair[0] == d for pair in left)]
    boxes = sorted(
        {box for _, box in left},
        key=lambda b: (purpose_order.index(b[0]), [recipient_order.index(r) for r in b[1]]),
    )
    recipients = [r for r in recipient_order if any(pair[1] == r for pair in right)]

    def total(pairs: dict[tuple[Any, Any], int], node: Any, side: int) -> int:
        return sum(w for pair, w in pairs.items() if pair[side] == node)

    values = {
        "d": {d: total(left, d, 0) for d in kinds},
        "p": {b: max(total(left, b, 1), total(right, b, 0)) for b in boxes},
        "r": {r: total(right, r, 1) for r in recipients},
    }
    biggest = max(sum(v.values()) for v in values.values())
    unit = min(10.0, 360 / biggest)

    def place(column: str, nodes: list[Any]) -> dict[Any, tuple[float, float]]:
        y, out = _FLOW_TOP, {}
        for node in nodes:
            slot = max(_FLOW_SLOT, values[column][node] * unit)
            out[node] = (y, slot)
            y += slot + _FLOW_GAP
        return out

    at = {"d": place("d", kinds), "p": place("p", boxes), "r": place("r", recipients)}
    height = max(y + slot for column in at.values() for y, slot in column.values()) + 6

    def bands(pairs: dict[tuple[str, str], int], src: str, dst: str, x0: float, x1: float, alert: set[str]) -> str:
        out_used: dict[str, float] = {}
        in_used: dict[str, float] = {}
        paths = []
        src_nodes, dst_nodes = list(at[src]), list(at[dst])
        for a, b in sorted(pairs, key=lambda pair: (src_nodes.index(pair[0]), dst_nodes.index(pair[1]))):
            w = pairs[(a, b)] * unit
            (ya, sa), (yb, sb) = at[src][a], at[dst][b]
            y0 = ya + (sa - values[src][a] * unit) / 2 + out_used.get(a, 0) + w / 2
            y1 = yb + (sb - values[dst][b] * unit) / 2 + in_used.get(b, 0) + w / 2
            out_used[a] = out_used.get(a, 0) + w
            in_used[b] = in_used.get(b, 0) + w
            mid = (x0 + x1) / 2
            # A box is keyed by (purpose, recipients); the purpose decides its colour.
            cls = "band alert" if (b[0] if isinstance(b, tuple) else b) in alert else "band"
            paths.append(
                f'<path class="{cls}" stroke-width="{w:.2f}" '
                f'd="M{x0},{y0:.1f} C{mid},{y0:.1f} {mid},{y1:.1f} {x1},{y1:.1f}"/>'
            )
        return "".join(paths)

    parts = [
        bands(left, "d", "p", _FLOW_LEFT + 6, _FLOW_MID, _ALERT_PURPOSES),
        bands(right, "p", "r", _FLOW_MID_END, _FLOW_RIGHT, _ALERT_RECIPIENTS),
        f'<text class="head" x="{_FLOW_LEFT + 6}" y="12" text-anchor="end">Data</text>',
        f'<text class="head" x="{(_FLOW_MID + _FLOW_MID_END) / 2}" y="12" text-anchor="middle">Used for</text>',
        f'<text class="head" x="{_FLOW_RIGHT}" y="12">Goes to</text>',
    ]
    for d, (y, slot) in at["d"].items():
        parts.append(f'<rect class="node" x="{_FLOW_LEFT}" y="{y:.1f}" width="6" height="{slot:.1f}" rx="2"/>')
        parts.append(_flow_text(_FLOW_LEFT - 6, y + slot / 2, DATA[d], "end"))
    for (p, _), (y, slot) in at["p"].items():
        parts.append(
            f'<rect class="box" x="{_FLOW_MID}" y="{y:.1f}" width="{_FLOW_MID_END - _FLOW_MID}" height="{slot:.1f}" rx="6"/>'
        )
        label = PURPOSES.get(p, "Purpose not stated")
        parts.append(_flow_text((_FLOW_MID + _FLOW_MID_END) / 2, y + slot / 2, label, "middle"))
    for r, (y, slot) in at["r"].items():
        parts.append(f'<rect class="node" x="{_FLOW_RIGHT}" y="{y:.1f}" width="6" height="{slot:.1f}" rx="2"/>')
        parts.append(_flow_text(_FLOW_RIGHT + 14, y + slot / 2, RECIPIENTS.get(r, "Kept by the service"), "start"))
    summary = (
        f"{len(kinds)} kind(s) of data flowing to {len({b[0] for b in boxes})} purpose(s) and {len(recipients)} "
        "kind(s) of recipient; the table below lists each with its quote."
    )
    return (
        f'<svg class="flow" viewBox="0 0 {_FLOW_WIDTH} {height:.0f}" role="img" aria-label="{escape(summary)}">'
        + "".join(parts)
        + "</svg>"
    )


def _flows_section(url: str | None, flows: dict[str, Any]) -> str:
    """One row per kind of data: what it is used for, who receives it, and the quotes behind it."""
    rows: dict[str, dict[str, Any]] = {}
    for practice in flows.get("practices") or []:
        for data in practice.get("data") or []:
            row = rows.setdefault(data, {"purposes": {}, "recipients": {}, "quotes": {}})
            row["purposes"].update(dict.fromkeys(practice.get("purposes") or []))
            row["recipients"].update(dict.fromkeys(practice.get("recipients") or []))
            row["recipients"].update(dict.fromkeys(practice.get("named") or []))
            # Each quote keeps the claims it backs, so every purpose and recipient shows its source.
            if practice.get("quote"):
                claims = row["quotes"].setdefault(practice["quote"], {})
                claims.update(dict.fromkeys(PURPOSES.get(k, k) for k in practice.get("purposes") or []))
                claims.update(dict.fromkeys(RECIPIENTS.get(k, k) for k in practice.get("recipients") or []))
                claims.update(dict.fromkeys(practice.get("named") or []))

    def names(keys: dict[str, None], table: dict[str, str], empty: str) -> str:
        shown = [table.get(k, k) for k in keys]
        return escape(", ".join(shown)) if shown else f'<span class="muted">{empty}</span>'

    def quotes(row: dict[str, Any]) -> str:
        items = [
            _quote(url, q) + (f'<div class="muted claims">{escape(", ".join(claims))}</div>' if claims else "")
            for q, claims in row["quotes"].items()
        ]
        shown, rest = items[:_QUOTES_PER_ROW], items[_QUOTES_PER_ROW:]
        if rest:
            # <details> needs no script, which the report must stay without.
            shown.append(f"<details><summary class=\"muted\">{len(rest)} more</summary>{''.join(rest)}</details>")
        return "".join(shown)

    order = list(DATA)
    body = "".join(
        f"<tr><td><strong>{escape(DATA.get(data, data))}</strong>{quotes(row)}</td>"
        f'<td>{names(row["purposes"], PURPOSES, "not stated")}</td>'
        f'<td>{names(row["recipients"], RECIPIENTS, "kept by the service")}</td></tr>'
        for data, row in sorted(rows.items(), key=lambda kv: order.index(kv[0]) if kv[0] in order else len(order))
    )
    notes = []
    if flows.get("status") == "failed":
        notes.append("The model gave no usable list of data practices.")
    elif flows.get("failed_parts"):
        notes.append(f"{int(flows['failed_parts'])} part(s) of the policy got no usable reply, so this list may be incomplete.")
    if flows.get("cut_parts"):
        notes.append(
            f"{int(flows['cut_parts'])} reply(ies) hit the model's output limit, so this list may be incomplete."
        )
    if flows.get("rejected"):
        notes.append(f"{int(flows['rejected'])} practice(s) left out: their quotes were not found in the text.")
    if flows.get("unclear"):
        notes.append(
            f"{int(flows['unclear'])} practice(s) left out: the model listed nearly every category, "
            "so its reading of the sentence is unclear."
        )
    if flows.get("truncated"):
        notes.append("The policy is longer than the part read for this list.")
    if not rows and not notes:
        return ""
    table = (
        "<table><thead><tr><th>Data</th><th>Used for</th><th>Shared with</th></tr></thead>"
        f"<tbody>{body}</tbody></table>"
        if rows
        else ""
    )
    return (
        "<h3>What it collects, why, and who gets it</h3>"
        + _flows_diagram(flows.get("practices") or [])
        + table
        + "".join(f'<p class="muted">{escape(n)}</p>' for n in notes)
    )


def _label(key: str) -> str:
    return key.replace("_", " ").capitalize()


def _grade_class(grade: Any) -> str:
    return f"grade-{grade.lower()}" if grade in ("A", "B", "C", "D", "E") else "grade-na"


def _doc_section(doc_type: str, doc: dict[str, Any]) -> str:
    title = DOC_LABELS.get(doc_type, doc_type)
    if doc.get("status") == "error":
        return (
            f'<section class="doc"><h2>{escape(title)}</h2>'
            f'<p class="error">Not analyzed: {escape(str(doc.get("reason")))}</p></section>'
        )
    url = doc.get("resolved_url")
    grade = doc.get("grade") or "N/A"
    parts = [
        f'<section class="doc"><h2><span class="grade {_grade_class(grade)}">'
        f"{escape(grade if len(grade) == 1 else '?')}</span>{escape(title)}: "
        f"{round(doc.get('overall_score') or 0)}/100</h2>",
        f'<p class="muted">{_link(url, str(url or ""))}</p>',
    ]
    reading = doc.get("reading") or {}
    if reading.get("words"):
        parts.append(
            f'<p class="muted">{int(reading["minutes"])}-minute read ({int(reading["words"])} words)</p>'
        )
    changes = doc.get("changes") or {}
    if changes.get("changed"):
        parts.append(
            f'<p class="change">Changed since {escape(str(changes.get("since", ""))[:10])}: '
            f"+{int(changes.get('added_count') or 0)} / -{int(changes.get('removed_count') or 0)} sentences "
            f"(was {escape(str(changes.get('previous_grade') or '?'))}).</p>"
        )
        moved = [("Now", c["label"]) for c in changes.get("clauses_added") or []]
        moved += [("No longer found", c["label"]) for c in changes.get("clauses_removed") or []]
        moved += [("Now", c["label"]) for c in changes.get("flows_added") or []]
        moved += [("No longer", c["label"]) for c in changes.get("flows_removed") or []]
        if moved:
            parts.append(
                '<ul class="change-clauses">' + "".join(f"<li>{w}: {escape(label)}</li>" for w, label in moved) + "</ul>"
            )
    clauses = doc.get("clauses") or []
    if clauses:
        items = "".join(
            f'<li class="clause {escape(c["polarity"])}"><span class="sign" aria-hidden="true">'
            f'{POLARITY_SIGNS.get(c["polarity"], "")}</span><strong>{escape(c["label"])}</strong>'
            f'<span class="muted"> ({escape(c["polarity"])})</span>{_quote(url, c["evidence"])}'
            + (f'<div class="muted law">{escape(c["law"])}</div>' if c.get("law") else "")
            + "</li>"
            for c in clauses
        )
        parts.append(f'<h3>What it says</h3><ul class="plain">{items}</ul>')
    if doc.get("data_flows"):
        parts.append(_flows_section(url, doc["data_flows"]))
    translation = doc.get("translation") or {}
    # Translated findings sit among English labels; marking them lets screen readers switch voice.
    lang = (
        f' lang="{escape(str(translation["language"]))}"'
        if translation.get("status") == "translated" and translation.get("language")
        else ""
    )
    categories = doc.get("category_scores") or {}
    if categories:
        rows = []
        ordered = sorted(categories.items(), key=lambda kv: (kv[1].get("score") is None, kv[1].get("score") or 0))
        for key, cat in ordered:
            score = cat.get("score")
            shown = '<span class="muted">not addressed</span>' if score is None else f"{score:g}/10"
            bar = "" if score is None else f'<div class="bar"><i style="width:{max(0, min(100, score * 10)):g}%"></i></div>'
            evidence = "".join(_quote(url, q) for q in (cat.get("evidence") or [])[:1])
            rows.append(
                f'<tr><td><strong>{escape(_label(key))}</strong><div class="muted"{lang}>'
                f'{escape(str(cat.get("rationale") or ""))}</div>{evidence}</td>'
                f'<td class="score">{shown}{bar}</td></tr>'
            )
        parts.append(
            '<h3>Categories, weakest first</h3><table><thead><tr><th>Category</th><th>Score</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
    flags = doc.get("red_flags") or []
    if flags:
        parts.append("<h3>Red flags</h3><ul>" + "".join(f"<li{lang}>{escape(str(f))}</li>" for f in flags) + "</ul>")
    third = (doc.get("third_parties") or {}).get("not_named") or []
    if third:
        parts.append(
            "<h3>Loaded by the homepage but not named in the policy</h3><ul>"
            + "".join(f"<li>{escape(str(t))}</li>" for t in third)
            + "</ul>"
        )
    for key, (law, _, field, coverage_field) in CHECKLISTS.items():
        prefix = "" if key == "gdpr" else f"{key}_"
        disclosures = doc.get(field) or {}
        if not disclosures:
            continue
        missing = [k.removeprefix(prefix) for k, d in disclosures.items() if d.get("status") != "found"]
        line = f"{round((doc.get(coverage_field) or 0) * 100)}% of {law} privacy notice items found."
        if missing:
            line += " Not seen: " + ", ".join(escape(_label(k).lower()) for k in missing) + "."
        parts.append(f"<h3>{law} disclosures</h3><p>{line}</p>")
    check = doc.get("evidence_check") or {}
    meta = [f"Model {escape(str(doc.get('model', '')))}"]
    if check:
        meta.append(f"{int(check.get('verified') or 0)} quotes verified, {int(check.get('rejected') or 0)} rejected")
    if doc.get("content_sha256"):
        meta.append(f"text sha256 {escape(str(doc['content_sha256'])[:12])}")
    source = doc.get("source") or {}
    if source.get("attribution"):
        meta.append(escape(str(source["attribution"])))
    parts.append(f'<p class="muted">{" · ".join(meta)}</p></section>')
    return "".join(parts)


def render_html(url: str, documents: dict[str, dict[str, Any]], tosdr: dict[str, Any] | None = None) -> str:
    """Render ``detailed`` reports (doc_type -> report or error dict) as one HTML page."""
    host = urlsplit(url if "//" in url else f"//{url}").hostname or url
    body = "".join(_doc_section(dt, doc) for dt, doc in documents.items())
    extra = ""
    if tosdr and tosdr.get("grade"):
        extra = f"<p>ToS;DR community grade: {escape(str(tosdr['grade']))} ({_link(tosdr.get('url'), 'source, CC BY-SA')})</p>"
    return _page(f"{host}: policy report", host, extra + body)


_MODEL_NOTE = (
    "Scores come from a language model; every quote below was checked against the document text. "
    "This is not legal advice."
)


def _page(title: str, heading: str, body: str, note: str = _MODEL_NOTE, verb: str = "Analyzed") -> str:
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<meta name=\"referrer\" content=\"no-referrer\">"
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f"<title>{escape(title)}</title><style>{_CSS}</style></head><body><main>"
        f"<h1>{escape(heading)}</h1><p class=\"muted\">{escape(verb)} {when}. {escape(note)}</p>"
        f"{body}<footer class=\"muted\">Generated by clause.</footer></main></body></html>"
    )


def _compare_data(comparison: dict[str, Any], sites: list[dict[str, Any]], head: str) -> str:
    """The data-practice rows of a comparison: who gets each kind of data at each site, and why."""
    if "data" not in comparison:
        return ""

    def cell(site: dict[str, Any], found: dict[str, Any] | None) -> str:
        if site.get("flows") == "failed":
            return '<td class="muted">not read</td>'
        if not found:
            return '<td class="muted">not mentioned</td>'
        who = [RECIPIENTS.get(k, k) for k in found["recipients"]] + found["named"]
        why = [PURPOSES.get(k, k) for k in found["purposes"]]
        return (
            f'<td><strong>{escape(", ".join(who)) if who else "kept by the service"}</strong>'
            + (f'<div class="muted">{escape(", ".join(why))}</div>' if why else "")
            + (_quote(site.get("resolved_url"), found["quote"]) if found.get("quote") else "")
            + "</td>"
        )

    rows = "".join(
        f"<tr><td><strong>{escape(row['label'])}</strong></td>"
        + "".join(cell(s, row["found"].get(s["site"])) for s in sites)
        + "</tr>"
        for row in comparison["data"]
    )
    notes = "".join(
        f'<p class="muted">{escape(s["site"])}: '
        + ("its data practices could not be read." if s["flows"] == "failed" else "part of its data practices could not be read.")
        + "</p>"
        for s in sites
        if s.get("flows") in ("failed", "incomplete")
    )
    table = (
        f'<table class="matrix"><thead><tr><th>Data</th>{head}</tr></thead><tbody>{rows}</tbody></table>'
        if rows
        else '<p class="muted">No data practices were found in these documents.</p>'
    )
    return f"<h2>Who gets your data</h2>{table}{notes}"


def render_compare_html(comparison: dict[str, Any]) -> str:
    """Render ``compare_reports()`` output as one page: a site per column, a clause per row."""
    doc_title = DOC_LABELS.get(comparison["doc_type"], comparison["doc_type"])
    # A site that could not be analyzed gets no column: "not seen" there would be a false claim.
    sites = [s for s in comparison["sites"] if s["status"] == "ok"]
    failed = [s for s in comparison["sites"] if s["status"] != "ok"]
    head = "".join(
        f'<th class="site"><span class="grade {_grade_class(s.get("grade"))}">{escape(str(s.get("grade") or "?"))}</span>'
        f'{_link(s.get("resolved_url"), s["site"])}<div class="muted">{escape(str(s.get("overall_score")))}/100</div></th>'
        for s in sites
    )
    rows = []
    for clause in comparison["clauses"]:
        cells = "".join(
            f"<td>{_quote(s.get('resolved_url'), quote_text)}</td>"
            if (quote_text := clause["found"].get(s["site"]))
            else '<td class="muted">not seen</td>'
            for s in sites
        )
        law = f'<div class="muted law">{escape(clause["law"])}</div>' if clause.get("law") else ""
        rows.append(
            f'<tr class="clause {escape(clause["polarity"])}"><td><span class="sign" aria-hidden="true">'
            f'{POLARITY_SIGNS.get(clause["polarity"], "")}</span><strong>{escape(clause["label"])}</strong>'
            f"{law}</td>{cells}</tr>"
        )
    if rows:
        table = f'<table class="matrix"><thead><tr><th>Clause</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>'
    elif sites:
        table = '<p class="muted">None of the named clauses was seen in these documents.</p>'
    else:
        table = ""
    not_analyzed = "".join(
        f'<p class="error">Not analyzed: {escape(s["site"])} ({escape(str(s.get("reason")))})</p>' for s in failed
    )
    intro = (
        '<p class="muted">"Not seen" means the clause was not found in the analyzed text, '
        "not that the document rules it out.</p>"
    )
    body = intro + table + _compare_data(comparison, sites, head) + not_analyzed
    names = ", ".join(s["site"] for s in sites)
    return _page(f"{doc_title}: {names}", f"{doc_title} compared", body)
