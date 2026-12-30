"""Draws the PNG icons (same picture as frontend/public/icon.svg): uv run python scripts/icons.py"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "frontend" / "public"
S = 2048


def draw(scale: float, rounded: bool) -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, S, S), radius=S * 0.226 if rounded else 0, fill="#123c2c")

    def box(r: float) -> tuple[float, float, float, float]:
        r = r / 512 * S * scale
        return (S / 2 - r, S / 2 - r, S / 2 + r, S / 2 + r)

    d.ellipse(box(168), fill="#f4f7f1")
    d.ellipse(box(129), fill="#dbe4d8")
    d.ellipse(box(123), fill="#f4f7f1")
    for start, color in ((-90, "#ff6a3d"), (30, "#ffc53d"), (150, "#2fa866")):
        d.pieslice(box(108), start, start + 120, fill=color)
    return img


for name, size, scale, rounded in (
    ("icon-192.png", 192, 1.0, True),
    ("icon-512.png", 512, 1.0, True),
    ("icon-maskable.png", 512, 0.88, False),
    ("apple-touch-icon.png", 180, 1.0, False),
):
    icon = draw(scale, rounded).resize((size, size), Image.Resampling.LANCZOS)
    (icon if rounded else icon.convert("RGB")).save(OUT / name, optimize=True)
