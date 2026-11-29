import Logo from "./Logo.jsx";

// A persona's portrait, drawn the way the home-screen logo is (2026-11-27):
// a solid coin in the theme's coin colours with the engraving as a
// single-colour mask on top, so it reads in every theme, light or dark.
//
//  - `/brand/personas/<id>.png`  → engraving masks (make_persona_portraits.py):
//    <id>.png (lines), <id>-bold.png (small sizes), <id>-fill.png (silhouette);
//  - `/brand/personas/<id>.svg`  → an original coin drawing, shown as is;
//  - the default persona ("core") → the brand logo itself;
//  - anything else              → a monogram in a chart tone.
const TONES = ["--chart-1", "--chart-2", "--chart-3", "--chart-5", "--chart-6", "--chart-7"];

export function personaTone(id = "") {
  let h = 0;
  for (const ch of String(id)) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return TONES[h % TONES.length];
}

export function monogram(name = "") {
  const words = String(name).trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "?";
  return (words.length === 1 ? words[0].slice(0, 2) : words[0][0] + words[1][0]).toUpperCase();
}

const MASK_RE = /^\/brand\/personas\/([a-z0-9_-]+)\.png$/;

export function portraitMasks(url, size) {
  const m = MASK_RE.exec(url || "");
  if (!m) return null;
  const base = `/brand/personas/${m[1]}`;
  return { ink: size <= 40 ? `${base}-bold.png` : `${base}.png`, fill: `${base}-fill.png` };
}

const ringCls = (active) => (active ? "ring-2 ring-accent ring-offset-2 ring-offset-surface-sunken" : "");

export default function PersonaPortrait({ persona = {}, size = 28, active = false, title = "", className = "" }) {
  const a11y = title ? { role: "img", "aria-label": title, title } : { "aria-hidden": true };
  if (persona.id === "core") {
    return (
      <span {...a11y} className={`inline-flex shrink-0 rounded-full ${ringCls(active)} ${className}`} data-portrait="logo">
        <Logo size={size} variant="medallion" solid />
      </span>
    );
  }
  const masks = portraitMasks(persona.portrait, size);
  if (masks) {
    const layer = (url) => ({ WebkitMaskImage: `url(${url})`, maskImage: `url(${url})` });
    return (
      <span {...a11y} data-portrait="mask"
            className={`persona-coin brand-medallion brand-medallion-solid relative inline-block shrink-0 rounded-full ${ringCls(active)} ${className}`}
            style={{ width: size, height: size }}>
        <span className="persona-coin-fill absolute inset-0" style={layer(masks.fill)} />
        <span className="persona-coin-ink absolute inset-0" style={layer(masks.ink)} />
      </span>
    );
  }
  if (persona.portrait) {
    return (
      <img {...a11y} src={persona.portrait} alt={title || ""} width={size} height={size} data-portrait="coin"
           className={`rounded-full object-cover shrink-0 ${ringCls(active)} ${className}`} />
    );
  }
  const tone = personaTone(persona.id);
  return (
    <span {...a11y} data-portrait="monogram"
          style={{ width: size, height: size, backgroundColor: `rgb(var(${tone}) / 0.16)`, color: `rgb(var(${tone}))` }}
          className={`grid place-items-center rounded-full text-2xs font-semibold tracking-wide shrink-0 ${ringCls(active)} ${className}`}>
      {monogram(persona.name)}
    </span>
  );
}
