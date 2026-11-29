"""Turn the owner's persona portraits into theme-tinted engraving masks.

The home-screen logo is a single-colour line mask (``logo-mask.png``) plus a
silhouette (``logo-fill.png``) that CSS tints from theme tokens, so it reads in
every theme, light or dark. This does the same for each persona portrait:

  public/brand/personas/<id>.png        the engraving (alpha = ink)
  public/brand/personas/<id>-bold.png   thicker lines for small sizes (<= 40 px)
  public/brand/personas/<id>-fill.png   the bust's silhouette (alpha = inside)

Sources (owner-supplied, 2026-11-27; kept outside the repo):
  seneca.jpg, cicero.jpg, aurelius.webp, augustus.jpg, julius.jpg  in ~/Downloads
(julius.jpg was first a watermarked stock preview and was skipped; the owner
replaced it with an unwatermarked engraving the same day.)

Run from the repo root:
  python namma_agent/webui/scripts/make_persona_portraits.py [SOURCE_DIR]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "public" / "brand" / "personas"
SIZE = 512

# Per portrait: file, square crop box in source pixels (head and shoulders,
# head near the top like the logo), and how the ink is extracted.
#  - "line": an engraving on a light ground; ink = darkness against the paper.
#  - "shaded": a shaded drawing on a coloured ground; the ground is keyed out
#    and the shading is turned into hatching-like ink by local contrast.
PORTRAITS = {
    "seneca": {"file": "seneca.jpg", "box": (225, 105, 975, 855), "kind": "line", "lo": 70, "hi": 215},
    "cicero": {"file": "cicero.jpg", "box": (0, 0, 559, 559), "kind": "line", "lo": 60, "hi": 215},
    "aurelius": {"file": "aurelius.webp", "box": (0, 70, 768, 838), "kind": "shaded"},
    "augustus": {"file": "augustus.jpg", "box": (66, 92, 446, 472), "kind": "line", "lo": 80, "hi": 222},
    "caesar": {"file": "julius.jpg", "box": (142, 0, 1366, 1224), "kind": "line", "lo": 60, "hi": 215},
}


def _smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _ink_line(rgb: np.ndarray, lo: int, hi: int) -> np.ndarray:
    lum = rgb @ np.array([0.299, 0.587, 0.114])
    return _smoothstep((hi - lum) / float(hi - lo))


def _ink_shaded(img: Image.Image) -> tuple[np.ndarray, np.ndarray]:
    """Shaded art on a white + green ground → (ink, ground mask)."""
    rgb = np.asarray(img, dtype=np.float32)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    lum = rgb @ np.array([0.299, 0.587, 0.114])
    green = (g - np.maximum(r, b)) > 22
    ground = green | (lum > 243)
    lum = np.where(green, 255.0, lum)
    blur = np.asarray(Image.fromarray(lum.astype(np.uint8)).filter(ImageFilter.GaussianBlur(5)), dtype=np.float32)
    edges = _smoothstep((blur - lum - 6) / 34.0)          # lines darker than their surroundings
    tone = _smoothstep((175 - lum) / 120.0) * 0.55        # the deep shadows
    ink = np.maximum(edges, tone)
    ink[ground] = 0
    return ink, ground


def _silhouette(content: np.ndarray, grow: int) -> np.ndarray:
    """The bust's inside: close the outline's gaps, flood the paper from the top
    and sides, and take what the flood can't reach. The bottom edge is a wall
    (the bust is cut there by the crop, so its inside touches that edge)."""
    h, w = content.shape
    m = Image.fromarray((content * 255).astype(np.uint8)).convert("L")
    for _ in range(max(1, grow // 4)):
        m = m.filter(ImageFilter.MaxFilter(9))
    a = np.asarray(m).copy()
    a[-2:, :] = 255
    flood = Image.fromarray(a).copy()   # a view on `a` ignores floodfill (Pillow 12)
    for x in range(0, w, 8):
        if flood.getpixel((x, 0)) == 0:
            ImageDraw.floodfill(flood, (x, 0), 128)
    for y in range(0, int(h * 0.85), 8):
        for x in (0, w - 1):
            if flood.getpixel((x, y)) == 0:
                ImageDraw.floodfill(flood, (x, y), 128)
    inside = (np.asarray(flood) != 128).astype(np.uint8) * 255
    sil = Image.fromarray(inside)
    for _ in range(max(1, grow // 4)):
        sil = sil.filter(ImageFilter.MinFilter(9))
    sil = sil.filter(ImageFilter.GaussianBlur(2))
    return np.asarray(sil, dtype=np.float32) / 255.0


# Ink coverage inside the bust. Densely shaded engravings (Caesar's hair, Seneca's
# torso) filled in at sidebar size (owner report 2026-11-27), so every portrait
# is brought to the same density: the full mask to at most FULL_DENSITY, the
# small-size mask to SMALL_DENSITY.
FULL_DENSITY = 0.40
SMALL_DENSITY = 0.27


def _density(ink: np.ndarray, fill: np.ndarray) -> float:
    return float((ink * fill).sum() / max(fill.sum(), 1.0))


def _normalize(ink: np.ndarray, fill: np.ndarray, target: float) -> np.ndarray:
    """Lighten the mid-tones (alpha ** g, g >= 1) until the ink inside the bust
    covers ``target``; never darkens a light portrait."""
    if _density(ink, fill) <= target:
        return ink
    lo, hi = 1.0, 12.0
    for _ in range(30):
        g = (lo + hi) / 2
        if _density(ink ** g, fill) > target:
            lo = g
        else:
            hi = g
    return ink ** hi


def _small_mask(ink: np.ndarray, fill: np.ndarray) -> np.ndarray:
    """The <= 40 px variant: dense portraits are lightened to SMALL_DENSITY; light
    ones get slightly thicker lines so they don't vanish."""
    if _density(ink, fill) > SMALL_DENSITY:
        return _normalize(ink, fill, SMALL_DENSITY)
    grown = Image.fromarray((ink * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3))
    out = np.asarray(grown, dtype=np.float32) / 255.0
    return out if _density(out, fill) <= SMALL_DENSITY + 0.08 else ink


def _save_alpha(alpha: np.ndarray, path: Path, size: int = SIZE) -> None:
    a = Image.fromarray(np.clip(alpha * 255, 0, 255).astype(np.uint8), "L").resize((size, size), Image.LANCZOS)
    img = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    img.putalpha(a)
    img.save(path, optimize=True)


def make(pid: str, cfg: dict, src_dir: Path) -> None:
    src = Image.open(src_dir / cfg["file"]).convert("RGB").crop(cfg["box"])
    work = src.resize((1024, 1024), Image.LANCZOS)
    if cfg["kind"] == "shaded":
        ink, ground = _ink_shaded(work)
        content = (~ground).astype(np.float32)
    else:
        ink = _ink_line(np.asarray(work, dtype=np.float32), cfg["lo"], cfg["hi"])
        content = (ink > 0.18).astype(np.float32)
    fill = _silhouette(content, grow=16)
    ink = ink * np.clip(fill * 1.4, 0, 1)                    # nothing outside the bust
    ink = _normalize(ink, fill, FULL_DENSITY)
    _save_alpha(ink, OUT / f"{pid}.png")
    # The small variant is drawn at 256 px from a 4x-smoothed copy, so its lines
    # are already thick enough for a 28 px coin without dilation.
    small = _small_mask(ink, fill)
    _save_alpha(small, OUT / f"{pid}-bold.png", 256)
    _save_alpha(fill, OUT / f"{pid}-fill.png", 256)
    print("wrote", pid)


def main() -> None:
    src_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Downloads"
    OUT.mkdir(parents=True, exist_ok=True)
    for pid, cfg in PORTRAITS.items():
        make(pid, cfg, src_dir)


if __name__ == "__main__":
    main()
