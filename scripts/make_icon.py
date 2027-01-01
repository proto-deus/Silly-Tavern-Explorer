"""Generate the ST Explorer application icon (PNG + ICO).

Run with:  python scripts/make_icon.py

Produces ``src/resources/icons/app.png`` (256x256) and ``app.ico``.  The icon
is a stylised dark "card" silhouette with a blue accent — no external assets
required, just Pillow.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path(__file__).resolve().parent.parent / "src" / "resources" / "icons"

# Theme colours (mirrors DARK_THEME in src/ui/styles.py).
BG = (33, 33, 40, 255)          # #212128
CARD = (60, 60, 72, 255)       # #3c3c48
ACCENT = (108, 182, 255, 255)  # #6cb6ff
TEXT = (224, 224, 224, 255)    # #e0e0e0

SIZE = 256


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "C:\\Windows\\Fonts\\segoeuib.ttf",
        "C:\\Windows\\Fonts\\arialbd.ttf",
        "C:\\Windows\\Fonts\\arial.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _rounded_rect(draw: ImageDraw.ImageDraw, box, radius, **kwargs):
    try:
        draw.rounded_rectangle(box, radius=radius, **kwargs)
    except AttributeError:
        # Pillow < 8.2 fallback (no rounded_rectangle).
        draw.rectangle(box, **kwargs)


def make_icon() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Background tile.
    _rounded_rect(draw, [0, 0, SIZE, SIZE], radius=40, fill=BG)

    # Card silhouette (offset up-left to leave room for the accent edge).
    card_box = [48, 40, 208, 216]
    _rounded_rect(draw, card_box, radius=18, fill=CARD)

    # Accent border on the right edge (like a bookmark).
    _rounded_rect(draw, [178, 40, 208, 216], radius=18, fill=ACCENT)

    # "ST" monogram centred on the card.
    font = _load_font(96)
    text = "ST"
    try:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        tx = (SIZE - tw) // 2 - bbox[0]
        ty = (SIZE - th) // 2 - bbox[1] - 8
    except AttributeError:
        tw, th = font.getsize(text)
        tx = (SIZE - tw) // 2
        ty = (SIZE - th) // 2 - 8
    draw.text((tx, ty), text, font=font, fill=TEXT)

    return img


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    img = make_icon()
    png_path = OUT_DIR / "app.png"
    ico_path = OUT_DIR / "app.ico"
    img.save(png_path, "PNG")
    # Multiple sizes embedded in the .ico for crisp display at all scales.
    img.save(ico_path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"Wrote {png_path}")
    print(f"Wrote {ico_path}")


if __name__ == "__main__":
    main()
