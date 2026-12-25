"""Draw the README's data-practice example in dark and light versions.

    uv run python scripts/draw_flows_example.py

The diagram comes from the HTML report's own drawing code, so the README shows what
`--flows --html` draws. The practices belong to a fictional service and say so: they are an
illustration, not findings about a real company. The report's CSS variables are filled in
with each theme's colours, because GitHub shows README images without the page's styles.
"""

import re
from pathlib import Path

from clause.htmlreport import _flows_diagram

OUT = Path(__file__).resolve().parent.parent / "docs" / "assets"
SANS = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

# The report's own variables, as htmlreport._CSS sets them for each colour scheme.
THEMES = {
    "light": {"--paper": "#FFFFFF", "--ink": "#171A20", "--sub": "#393C41", "--quiet": "#5C5E62", "--raised": "#F4F4F4", "--edge": "#8E8E8E", "--bad": "#C4301E"},
    "dark": {"--paper": "#000000", "--ink": "#FFFFFF", "--sub": "#A2A3A5", "--quiet": "#8E8E8E", "--raised": "#222529", "--edge": "#8E8E8E", "--bad": "#F2705F"},
}

CSS = (
    "svg { font:400 12px var(--sans); } text { fill:var(--ink); } .node { fill:var(--sub); } .box { fill:var(--raised); } "
    ".band { fill:none; stroke:var(--edge); stroke-opacity:.45; } .band.alert { stroke:var(--bad); stroke-opacity:.6; } "
    ".head { fill:var(--quiet); font-size:11px; }"
)


def _practice(data: list[str], purposes: list[str], recipients: list[str]) -> dict:
    return {"data": data, "purposes": purposes, "recipients": recipients, "named": [], "quote": ""}


# A fictional shopping app's policy, read into practices.
PRACTICES = [
    _practice(["contact"], ["service"], ["service_providers"]),
    _practice(["contact", "identifiers"], ["marketing"], []),
    _practice(["device", "activity"], ["analytics"], ["service_providers"]),
    _practice(["device", "activity", "inferences"], ["advertising", "personalization"], ["advertisers"]),
    _practice(["location"], ["advertising"], ["advertisers", "data_buyers"]),
    _practice(["content"], ["development"], []),
    _practice(["financial"], ["service", "security"], ["service_providers"]),
    _practice(["contact"], ["legal"], ["authorities"]),
    _practice(["identifiers"], [], ["affiliates"]),
]


def _standalone(svg: str, colours: dict[str, str]) -> str:
    css = CSS.replace("var(--sans)", SANS)
    css = re.sub(r"var\((--[a-z]+)\)", lambda m: colours[m.group(1)], css)
    # A painted background: viewers ignore a CSS background on the root element.
    head = (
        f"><title>Example: a fictional app's data practices</title><style>{css}</style>"
        f'<rect width="100%" height="100%" fill="{colours["--paper"]}"/>'
    )
    return svg.replace('<svg class="flow"', '<svg xmlns="http://www.w3.org/2000/svg"', 1).replace(">", head, 1)


def main() -> None:
    svg = _flows_diagram(PRACTICES)
    for name, colours in THEMES.items():
        (OUT / f"flows-{name}.svg").write_text(_standalone(svg, colours) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
