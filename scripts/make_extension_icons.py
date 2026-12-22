"""Draw the extension's toolbar and store icons.

    uv run --with pillow python scripts/make_extension_icons.py

Drawn large and scaled down, so the 16 px icon stays sharp. The quotation mark stands
for what sets the tool apart: every finding comes with a quote checked against the page.
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "extension" / "icons"
SIZES = (16, 32, 48, 128)
N = 512
BLUE = (62, 106, 225, 255)  # the theme's --action
WHITE = (255, 255, 255, 255)


def _quote_mark(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float) -> None:
    # A dot with a tail sweeping down-left: one half of a closing quotation mark.
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=WHITE)
    draw.polygon(
        [(cx + r * 0.98, cy + r * 0.05), (cx + r * 0.2, cy + r * 2.3), (cx - r * 0.55, cy + r * 2.15), (cx + r * 0.1, cy + r * 0.6)],
        fill=WHITE,
    )


def main() -> None:
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, N - 1, N - 1), radius=int(N * 0.22), fill=BLUE)
    for cx in (N * 0.36, N * 0.64):
        _quote_mark(draw, cx, N * 0.38, N * 0.105)
    OUT.mkdir(exist_ok=True)
    for size in SIZES:
        img.resize((size, size), Image.LANCZOS).save(OUT / f"icon-{size}.png")


if __name__ == "__main__":
    main()
