"""Make the Android launcher icon from the desktop app's icon.

The desktop icon (desktop/resources/icon.png) is the engraved bust on a pale
rounded square. Android's adaptive icon wants a background colour plus a
foreground layer whose middle 66dp of 108dp is always visible, so this crops
the engraving, centres it in that safe zone and writes one PNG per density,
plus a monochrome layer (ink as alpha) for themed icons.

    python mobile/android/tools/make_launcher.py
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "desktop" / "resources" / "icon.png"
RES = ROOT / "mobile" / "android" / "app" / "src" / "main" / "res"
BG = (246, 248, 252)
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}
ART_DP = 66          # the engraving fits the 66dp safe zone, so no launcher mask clips it


def art() -> Image.Image:
    im = Image.open(SRC).convert("RGBA")
    rgb = Image.new("RGBA", im.size, BG + (255,))
    rgb.alpha_composite(im)
    # Ink = anything clearly darker than the paper.
    gray = rgb.convert("L")
    bbox = gray.point(lambda v: 255 if v < 200 else 0).getbbox()
    crop = rgb.crop(bbox)
    side = max(crop.size)
    sq = Image.new("RGBA", (side, side), BG + (255,))
    sq.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
    return sq


def main() -> None:
    sq = art()
    ink = sq.convert("L").point(lambda v: max(0, min(255, int((BG[0] - v) * 255 / (BG[0] - 40)))))
    for name, k in DENSITIES.items():
        layer = round(108 * k)
        box = round(ART_DP * k)
        off = (layer - box) // 2
        fg = Image.new("RGBA", (layer, layer), (0, 0, 0, 0))
        fg.paste(sq.resize((box, box), Image.LANCZOS), (off, off))
        mono = Image.new("RGBA", (layer, layer), (0, 0, 0, 0))
        white = Image.new("RGBA", (box, box), (255, 255, 255, 255))
        white.putalpha(ink.resize((box, box), Image.LANCZOS))
        mono.paste(white, (off, off))
        out = RES / f"mipmap-{name}"
        out.mkdir(parents=True, exist_ok=True)
        fg.save(out / "ic_launcher_foreground.png", optimize=True)
        mono.save(out / "ic_launcher_monochrome.png", optimize=True)
        print(out.name, layer)


if __name__ == "__main__":
    main()
