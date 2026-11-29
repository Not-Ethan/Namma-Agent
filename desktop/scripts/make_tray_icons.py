"""Generate the tray icons AND the app icon's small frames from one design.

Owner report (2026-11-27): the tray showed a navy coin while Start and the
taskbar showed the light tile with the statue, so the two never matched. Now
every size is the same picture as ``resources/icon.png``: the light rounded tile
with the navy statue.

- 128 px and up: ``icon.png`` itself, downscaled.
- Below 128 px the fine engraving turns into a grey smudge, so the small frames
  redraw the statue from the bold line mask
  (``webui/public/brand/logo-mask-bold.png``) in a deeper ink, thickened at
  16-20 px, at exactly the position it has in ``icon.png``.

Outputs (in desktop/resources/):
  icon.ico   - app icon (exe, shortcuts, taskbar, Start): 16-256 px
  tray.ico   - the same frames plus 20 and 40 px (tray at 125 % / 250 % scale)
  tray.png, tray@2x.png - 16 / 32 px for non-Windows trays

Run from the repo root:  python desktop/scripts/make_tray_icons.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "desktop" / "resources"
ICON = RES / "icon.png"
MASK_BOLD = ROOT / "namma_agent" / "webui" / "public" / "brand" / "logo-mask-bold.png"

TILE = (246, 248, 252, 255)     # icon.png's tile colour
INK = (36, 46, 92, 255)         # a touch deeper than --logo-ink so 16 px reads
INK_BBOX = (85, 49, 427, 473)   # where the statue sits in the 512 px icon.png
RADIUS = 0.205                  # icon.png's corner radius, as a share of the side
SS = 8                          # supersampling factor for the small frames


def _tile(side: int) -> Image.Image:
    img = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, side - 1, side - 1), radius=int(side * RADIUS), fill=TILE)
    return img


def _small(size: int) -> Image.Image:
    """A small frame: the tile plus the statue from the bold mask."""
    side = size * SS
    img = _tile(side)
    mask = Image.open(MASK_BOLD).convert("RGBA").getchannel("A")
    mask = mask.crop(mask.getbbox())
    x0, y0, x1, y1 = (int(v * side / 512) for v in INK_BBOX)
    mask = mask.resize((x1 - x0, y1 - y0), Image.LANCZOS)
    # Thicken the lines at the smallest sizes so they survive the downscale.
    grow = {16: 3, 20: 3}.get(size, 0)
    if grow:
        mask = mask.filter(ImageFilter.MaxFilter(grow))
    ink = Image.new("RGBA", mask.size, INK)
    img.paste(ink, (x0, y0), mask)
    return img.resize((size, size), Image.LANCZOS)


def frame(size: int) -> Image.Image:
    if size >= 128:
        return Image.open(ICON).convert("RGBA").resize((size, size), Image.LANCZOS)
    return _small(size)


def main() -> None:
    app_sizes = [16, 24, 32, 48, 64, 128, 256]
    tray_sizes = [16, 20, 24, 32, 40, 48, 64, 256]
    app = {s: frame(s) for s in sorted(set(app_sizes + tray_sizes))}
    app[256].save(RES / "icon.ico", sizes=[(s, s) for s in app_sizes],
                  append_images=[app[s] for s in app_sizes if s != 256])
    app[256].save(RES / "tray.ico", sizes=[(s, s) for s in tray_sizes],
                  append_images=[app[s] for s in tray_sizes if s != 256])
    app[16].save(RES / "tray.png")
    app[32].save(RES / "tray@2x.png")
    print("wrote", RES / "icon.ico", RES / "tray.ico", RES / "tray.png", RES / "tray@2x.png")


if __name__ == "__main__":
    main()
