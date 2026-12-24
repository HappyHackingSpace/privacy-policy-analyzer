"""Draw the README banner in dark and light versions.

    uv run python scripts/draw_banner.py

Plain SVG with system fonts, because GitHub shows README images without web fonts. The report
on the right is for a fictional service and says so: the quotes are illustrations, not
findings about a real company.
"""

from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "assets"
W, H = 1280, 640
SANS = (
    "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
)
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"

# The extension's palette: neutral greys, one action blue, state colours only for state.
THEMES = {
    "dark": {
        "bg": "#000000",
        "card": "#171A20",
        "raised": "#222529",
        "line": "#393C41",
        "text": "#FFFFFF",
        "text2": "#A2A3A5",
        "text3": "#8E8E8E",
        "action": "#3E6AE1",
        "action_ink": "#7C9CF0",
        "bad": "#ED4E3B",
        "bad_ink": "#F2705F",
        "good": "#12BB00",
        "good_ink": "#12BB00",
    },
    "light": {
        "bg": "#FFFFFF",
        "card": "#F4F4F4",
        "raised": "#E8E8E9",
        "line": "#DDDEDF",
        "text": "#171A20",
        "text2": "#393C41",
        "text3": "#5C5E62",
        "action": "#3E6AE1",
        "action_ink": "#3457B1",
        "bad": "#ED4E3B",
        "bad_ink": "#C4301E",
        "good": "#12BB00",
        "good_ink": "#0B7A00",
    },
}

CLAUSES = [
    (
        "bad",
        "Forces arbitration",
        "\u201cAny dispute will be resolved by binding arbitration.\u201d",
    ),
    (
        "bad",
        "Trains AI on your content",
        "\u201cWe may use your content to train our models.\u201d",
    ),
    (
        "good",
        "Deletes your data on request",
        "\u201cYou can delete your account and data at any time.\u201d",
    ),
]


def _mark(x: float, y: float, size: float, fill: str) -> str:
    """The extension icon: a rounded tile with a closing quotation mark."""
    r = size * 0.105
    parts = [
        f'<rect x="{x}" y="{y}" width="{size}" height="{size}" rx="{size * 0.22:.1f}" fill="{fill}"/>'
    ]
    for fx in (0.36, 0.64):
        cx, cy = x + size * fx, y + size * 0.38
        tail = [
            (cx + r * 0.98, cy + r * 0.05),
            (cx + r * 0.2, cy + r * 2.3),
            (cx - r * 0.55, cy + r * 2.15),
            (cx + r * 0.1, cy + r * 0.6),
        ]
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="#FFFFFF"/>'
        )
        parts.append(
            '<polygon points="'
            + " ".join(f"{px:.1f},{py:.1f}" for px, py in tail)
            + '" fill="#FFFFFF"/>'
        )
    return "".join(parts)


def _banner(t: dict[str, str]) -> str:
    left = 80
    card_x, card_y, card_w, card_h = 676, 56, 524, 528
    pad = card_x + 36
    rows = []
    for i, (kind, label, quote) in enumerate(CLAUSES):
        y = card_y + 218 + i * 74
        rows.append(
            f'<circle cx="{pad + 6}" cy="{y - 6}" r="6" fill="{t[kind]}" stroke="{t[kind + "_ink"]}"/>'
            f'<text x="{pad + 24}" y="{y}" font-size="19" font-weight="600" fill="{t["text"]}">{label}</text>'
            # A verified quote is good news on any clause, so it stays neutral.
            f'<text x="{card_x + card_w - 36}" y="{y}" font-size="14" fill="{t["text3"]}" text-anchor="end">'
            "\u2713 quote found</text>"
            f'<text x="{pad + 24}" y="{y + 28}" font-size="15.5" font-style="italic" fill="{t["text2"]}">{quote}</text>'
        )
    stats = [
        ("9", "quotes verified"),
        ("2", "dropped, not in text"),
        ("10", "categories scored"),
    ]
    stat_svg = []
    for i, (value, label) in enumerate(stats):
        x = pad + i * 156
        stat_svg.append(
            f'<text x="{x}" y="{card_y + card_h - 52}" font-size="26" font-weight="300" fill="{t["text"]}">{value}</text>'
            f'<text x="{x}" y="{card_y + card_h - 28}" font-size="13" fill="{t["text3"]}">{label}</text>'
        )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" font-family="{SANS}">
<title>Clause: read the fine print before you agree</title>
<rect width="{W}" height="{H}" fill="{t["bg"]}"/>
{_mark(left, 92, 56, t["action"])}
<text x="{left + 76}" y="132" font-size="34" font-weight="600" fill="{t["text"]}">Clause</text>
<text x="{left}" y="252" font-size="54" font-weight="400" letter-spacing="-1.2" fill="{t["text"]}">Read the fine print</text>
<text x="{left}" y="316" font-size="54" font-weight="400" letter-spacing="-1.2" fill="{t["text"]}">before you agree.</text>
<text x="{left}" y="376" font-size="20" fill="{t["text2"]}">Grades privacy policies and terms of service A to E,</text>
<text x="{left}" y="404" font-size="20" fill="{t["text2"]}">and quotes the line behind every finding.</text>
<rect x="{left}" y="452" width="330" height="52" rx="10" fill="{t["raised"]}"/>
<text x="{left + 22}" y="485" font-family="{MONO}" font-size="19" fill="{t["text3"]}">$</text>
<text x="{left + 44}" y="485" font-family="{MONO}" font-size="19" fill="{t["text"]}">clause github.com</text>
<rect x="{card_x}" y="{card_y}" width="{card_w}" height="{card_h}" rx="16" fill="{t["card"]}"/>
<text x="{pad}" y="{card_y + 48}" font-size="15" fill="{t["text3"]}">acme.example \u00b7 Terms of service</text>
<text x="{card_x + card_w - 36}" y="{card_y + 48}" font-size="15" fill="{t["text3"]}" text-anchor="end">19-minute read</text>
<text x="{pad - 4}" y="{card_y + 144}" font-size="96" font-weight="300" fill="{t["text"]}">D</text>
<text x="{pad + 80}" y="{card_y + 108}" font-size="30" font-weight="300" fill="{t["text"]}">38<tspan dx="6" font-size="17" fill="{t["text3"]}">/ 100</tspan></text>
<text x="{pad + 80}" y="{card_y + 136}" font-size="15" fill="{t["bad_ink"]}">4 bad clauses, 1 good</text>
<line x1="{pad}" y1="{card_y + 172}" x2="{card_x + card_w - 36}" y2="{card_y + 172}" stroke="{t["line"]}"/>
{"".join(rows)}
<line x1="{pad}" y1="{card_y + card_h - 96}" x2="{card_x + card_w - 36}" y2="{card_y + card_h - 96}" stroke="{t["line"]}"/>
{"".join(stat_svg)}
<text x="{card_x + card_w}" y="{card_y + card_h + 30}" font-size="13" fill="{t["text3"]}" text-anchor="end">Example report for a fictional service</text>
</svg>
"""


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, theme in THEMES.items():
        (OUT / f"banner-{name}.svg").write_text(_banner(theme), encoding="utf-8")


if __name__ == "__main__":
    main()
