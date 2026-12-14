"""App icons (PWA manifest + iOS home screen) from Aria's idle avatar.

Run from apps/web when the avatar changes:
    uv run --no-project --with pillow python scripts/make_icons.py
The PNGs are committed; the build does not need Pillow.
"""

from pathlib import Path

from PIL import Image, ImageDraw

PUBLIC = Path(__file__).resolve().parent.parent / "public"
SOURCE = PUBLIC / "avatar" / "idle.png"
OUT = PUBLIC / "icons"

# Lavanda palette (src/design/theme.css): soft lilac behind the portrait.
BACKGROUND_TOP = (237, 230, 248)  # --color-primary-soft
BACKGROUND_BOTTOM = (214, 200, 240)

# Head and shoulders in the 512 px avatar (left, top, right, bottom).
CROP = (106, 104, 406, 404)


def background(size: int) -> Image.Image:
    """Vertical gradient, opaque: iOS paints transparent icon pixels black."""
    img = Image.new("RGB", (size, size))
    draw = ImageDraw.Draw(img)
    for y in range(size):
        t = y / max(1, size - 1)
        color = tuple(round(a + (b - a) * t) for a, b in zip(BACKGROUND_TOP, BACKGROUND_BOTTOM))
        draw.line([(0, y), (size, y)], fill=color)
    return img


def icon(size: int, portrait_share: float) -> Image.Image:
    """`portrait_share`: width of the portrait over the icon's (maskable icons need a
    safe zone: launchers may cut everything outside the central 80 % circle)."""
    portrait = Image.open(SOURCE).convert("RGBA").crop(CROP)
    side = round(size * portrait_share)
    portrait = portrait.resize((side, side), Image.Resampling.LANCZOS)
    img = background(size).convert("RGBA")
    # Anchored at the bottom: the shoulders reach the edge like a profile photo.
    img.alpha_composite(portrait, ((size - side) // 2, size - side))
    return img.convert("RGB")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    icon(180, 1.0).save(OUT / "apple-touch-icon.png", optimize=True)
    icon(192, 1.0).save(OUT / "icon-192.png", optimize=True)
    icon(512, 1.0).save(OUT / "icon-512.png", optimize=True)
    icon(512, 0.8).save(OUT / "icon-maskable-512.png", optimize=True)
    print(f"Icons written to {OUT}")


if __name__ == "__main__":
    main()
