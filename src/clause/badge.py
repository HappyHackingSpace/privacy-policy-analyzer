"""Flat SVG grade badges, for READMEs and status pages.

Badges are rendered from grades already in the cache and never start an analysis:
an <img> tag on someone else's page must not be able to spend LLM tokens.
"""

from html import escape

__all__ = ["render_badge"]

# Same state colours as the extension and HTML report: A-B ok, C wait, D-E alert.
# They are light fills, so their text is dark ink; the grey and the label keep white text.
GRADE_COLORS = {"A": "#12bb00", "B": "#12bb00", "C": "#fbb01b", "D": "#ed4e3b", "E": "#ed4e3b"}
_GREY = "#5c5e62"
_INK = "#171a20"
_WHITE = "#ffffff"


def _width(text: str) -> int:
    # Rough Verdana 11px advance; generous so text never touches the edge.
    return 10 + round(7 * len(text))


def render_badge(label: str, grade: str | None) -> str:
    """SVG badge reading ``label | grade X`` (or ``not graded``)."""
    value = f"grade {grade}" if grade in GRADE_COLORS else "not graded"
    color = GRADE_COLORS.get(grade or "", _GREY)
    value_ink = _INK if grade in GRADE_COLORS else _WHITE
    lw, vw = _width(label), _width(value)
    total = lw + vw
    label, value = escape(label), escape(value)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{total}" height="20" role="img" '
        f'aria-label="{label}: {value}"><title>{label}: {value}</title>'
        f'<clipPath id="r"><rect width="{total}" height="20" rx="4"/></clipPath><g clip-path="url(#r)">'
        f'<rect width="{lw}" height="20" fill="{_INK}"/><rect x="{lw}" width="{vw}" height="20" fill="{color}"/></g>'
        '<g text-anchor="middle" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11">'
        f'<text x="{lw / 2:g}" y="14" fill="{_WHITE}">{label}</text>'
        f'<text x="{lw + vw / 2:g}" y="14" fill="{value_ink}">{value}</text></g></svg>'
    )
