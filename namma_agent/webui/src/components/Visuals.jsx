import { createContext, memo, useContext, useEffect, useId, useRef, useState } from "react";
import { reportRenderError } from "../api.js";
import { IconArrowsMaximize, IconCode, IconPhoto } from "@tabler/icons-react";
import { viewImage } from "./ImageViewer.jsx";

// Inline visuals in chat messages (Phase 4):
//   ```mermaid  → diagram, rendered client-side (mermaid, securityLevel "strict")
//   ```chart    → JSON spec → SVG bar / line / pie chart (no chart library)
//   ```visual   → {"id": …} from the render_visual tool → sandboxed iframe
// Each renders only once its fence has closed (a placeholder shows while the
// block is still streaming) and falls back to the source on error. Render
// errors are reported to the server, which tells the model on its next turn.

// The chat session a message belongs to — so render errors reach the right chat.
export const RenderSessionContext = createContext(null);

function useReport(kind, source) {
  const sessionId = useContext(RenderSessionContext);
  const sent = useRef(false);
  return (error) => {
    if (sent.current) return;
    sent.current = true;
    reportRenderError({ session_id: sessionId, kind, error: String(error?.message || error).slice(0, 500),
                        snippet: String(source || "").slice(0, 400) });
  };
}

function Placeholder({ label }) {
  return (
    <div role="status" className="my-2 h-24 rounded-xl border border-dashed border-border grid place-items-center text-sm text-ink-faint dark:text-night-faint">
      {label}…
    </div>
  );
}

function Fallback({ source, error, lang }) {
  return (
    <div className="my-2">
      <div className="text-xs text-warning mb-1">Couldn't render this {lang}: {String(error?.message || error).slice(0, 160)}</div>
      <pre className="text-sm"><code>{source}</code></pre>
    </div>
  );
}

// ── mermaid ───────────────────────────────────────────────────────────────────

let mermaidPromise = null;
function loadMermaid() {
  // Lazy: the ~MBs of mermaid load only when a chat actually contains a diagram.
  mermaidPromise ||= import("mermaid").then((m) => m.default);
  return mermaidPromise;
}

const isDark = () => document.documentElement.classList.contains("dark");

// Rendered diagrams, by theme + source: switching chats re-mounts every message,
// and re-rendering each diagram (placeholder → SVG) made the chat flicker.
const SVG_CACHE = new Map();
const SVG_CACHE_MAX = 200;
const cacheKey = (code) => `${isDark() ? "d" : "l"}|${code}`;
export function _clearDiagramCache() { SVG_CACHE.clear(); }

// Models often write A[Brew (5 min)] — parentheses inside a [...] label are a
// mermaid syntax error. A failed diagram is retried once with such labels quoted
// (A["Brew (5 min)"]); a diagram that parses is never changed. Same rule on Android.
export function quoteMermaidLabels(code) {
  return code.replace(/(\b[A-Za-z0-9_]+)\[(?!["(/\\])([^\]\n"]*[()][^\]\n"]*)\]/g,
    (m, id, label) => `${id}["${label.replace(/"/g, "#quot;")}"]`);
}

export const MermaidBlock = memo(function MermaidBlock({ code }) {
  const [svg, setSvg] = useState(() => SVG_CACHE.get(cacheKey(code)) || "");
  const [error, setError] = useState(null);
  const figRef = useRef(null);
  const id = "m" + useId().replace(/[^a-zA-Z0-9]/g, "");
  const report = useReport("mermaid", code);
  useEffect(() => {
    const key = cacheKey(code);
    if (SVG_CACHE.has(key)) { setSvg(SVG_CACHE.get(key)); return undefined; }
    let live = true;
    loadMermaid().then(async (mermaid) => {
      // Plain SVG <text> labels, not HTML in <foreignObject>: an HTML label with
      // <br> isn't valid XML, so the diagram couldn't be opened as an image
      // (zoom showed a broken icon) or copied (2026-11-27).
      mermaid.initialize({ startOnLoad: false, securityLevel: "strict", htmlLabels: false,
                           flowchart: { htmlLabels: false },
                           theme: isDark() ? "dark" : "default", fontFamily: "inherit" });
      try {
        let out;
        try {
          ({ svg: out } = await mermaid.render(id, code));
        } catch (first) {
          document.getElementById("d" + id)?.remove();
          const fixed = quoteMermaidLabels(code);
          if (fixed === code) throw first;
          try { ({ svg: out } = await mermaid.render(id + "q", fixed)); }
          catch { document.getElementById("d" + id + "q")?.remove(); throw first; }
        }
        if (SVG_CACHE.size >= SVG_CACHE_MAX) SVG_CACHE.delete(SVG_CACHE.keys().next().value);
        SVG_CACHE.set(key, out);
        if (live) setSvg(out);
      } catch (e) {
        document.getElementById("d" + id)?.remove();   // mermaid leaves an error node behind
        if (live) { setError(e); report(e); }
      }
    }).catch((e) => { if (live) { setError(e); report(e); } });
    return () => { live = false; };
  }, [code]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <Fallback source={code} error={error} lang="diagram" />;
  if (!svg) return <Placeholder label="Rendering diagram" />;
  return (
    <div className="group/diagram relative my-2">
      <DiagramToolbar svg={svg} code={code} figRef={figRef} />
      <figure ref={figRef} className="overflow-x-auto rounded-xl border border-border bg-white dark:bg-night-soft p-3 cursor-zoom-in"
              aria-label="Diagram" title="Click to zoom" data-testid="diagram"
              onClick={() => viewImage(svgDataUrl(exportSvg(figRef.current, svg)), "Diagram")}
              // securityLevel "strict" makes mermaid sanitize the SVG (DOMPurify).
              dangerouslySetInnerHTML={{ __html: svg }} />
    </div>
  );
}, (a, b) => a.code === b.code);

// ── diagram toolbar (2026-11-27): copy the source, copy a PNG, zoom ─────────

// Well-formed, standalone SVG for an <img> or a canvas: serialise the rendered
// element (XMLSerializer closes every tag and adds the namespaces) rather than
// reusing the HTML string mermaid returned.
export function exportSvg(figureEl, fallback = "") {
  const el = figureEl && figureEl.querySelector && figureEl.querySelector("svg");
  if (!el || typeof XMLSerializer === "undefined") return fallback;
  const clone = el.cloneNode(true);
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("xmlns:xlink", "http://www.w3.org/1999/xlink");
  return new XMLSerializer().serializeToString(clone);
}

export function svgDataUrl(svg) {
  return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
}

// The SVG's own size (mermaid sets width="100%"; the viewBox has the real one).
export function svgSize(svg) {
  const vb = /viewBox="([\d.\s-]+)"/.exec(svg || "");
  if (vb) {
    const [, , w, h] = vb[1].trim().split(/\s+/).map(Number);
    if (w > 0 && h > 0) return { w, h };
  }
  return { w: 800, h: 600 };
}

// Render the SVG to a PNG blob at 2x on a white page (what a pasted diagram
// should look like in a doc or chat).
export async function svgToPngBlob(svg, scale = 2) {
  const { w, h } = svgSize(svg);
  const sized = svg.replace(/<svg\b([^>]*)>/, (m, attrs) =>
    `<svg${attrs.replace(/\s(width|height)="[^"]*"/g, "")} width="${w}" height="${h}">`);
  const img = new Image();
  img.decoding = "async";
  await new Promise((resolve, reject) => { img.onload = resolve; img.onerror = reject; img.src = svgDataUrl(sized); });
  const canvas = document.createElement("canvas");
  canvas.width = Math.ceil(w * scale); canvas.height = Math.ceil(h * scale);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "white"; ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  return await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
}

function DiagramToolbar({ svg, code, figRef }) {
  const current = () => exportSvg(figRef?.current, svg);
  const [note, setNote] = useState("");
  const flash = (t) => { setNote(t); setTimeout(() => setNote(""), 1600); };
  async function copyCode() {
    try { await navigator.clipboard.writeText("```mermaid\n" + code.trim() + "\n```"); flash("Code copied"); }
    catch { flash("Copy blocked"); }
  }
  async function copyImage() {
    try {
      const blob = await svgToPngBlob(current());
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      flash("Image copied");
    } catch { flash("Couldn't copy the image"); }
  }
  const btn = "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-2xs text-fg-muted hover:text-fg hover:bg-surface-hover";
  return (
    <div role="toolbar" aria-label="Diagram actions"
         className="absolute right-2 top-2 z-10 flex items-center gap-0.5 rounded-lg border border-border bg-surface-raised/95 px-1 py-0.5 shadow-soft opacity-0 group-hover/diagram:opacity-100 focus-within:opacity-100 transition-opacity">
      {note && <span role="status" className="px-1 text-2xs text-success">{note}</span>}
      <button type="button" className={btn} onClick={copyCode} aria-label="Copy the diagram's code">
        <IconCode size={13} aria-hidden="true" />Code</button>
      <button type="button" className={btn} onClick={copyImage} aria-label="Copy the diagram as an image">
        <IconPhoto size={13} aria-hidden="true" />Image</button>
      <button type="button" className={btn} onClick={() => viewImage(svgDataUrl(current()), "Diagram")} aria-label="Open the diagram in the zoom viewer">
        <IconArrowsMaximize size={13} aria-hidden="true" />Zoom</button>
    </div>
  );
}

// ── chart ─────────────────────────────────────────────────────────────────────

const PALETTE = [1, 2, 3, 4, 5, 6, 7, 8].map((i) => `rgb(var(--chart-${i}))`);

export function parseChart(source) {
  const spec = JSON.parse(source);
  const type = spec.type || "bar";
  if (!["bar", "line", "pie"].includes(type)) throw new Error(`unknown chart type "${type}" (bar, line or pie)`);
  const labels = spec.labels;
  if (!Array.isArray(labels) || !labels.length) throw new Error('"labels" must be a non-empty array');
  const series = spec.series || (spec.data ? [{ name: spec.title || "", data: spec.data }] : null);
  if (!Array.isArray(series) || !series.length) throw new Error('"series" must be a non-empty array of {name, data}');
  for (const s of series) {
    if (!Array.isArray(s.data) || s.data.length !== labels.length || s.data.some((v) => typeof v !== "number" || !isFinite(v)))
      throw new Error(`series "${s.name || "?"}" needs ${labels.length} numbers, one per label`);
  }
  return { type, title: spec.title || "", labels, series, unit: spec.unit || "" };
}

const fmt = (v) => (Math.abs(v) >= 1000 ? v.toLocaleString() : String(Math.round(v * 100) / 100));

function ChartSvg({ c }) {
  const W = 560, H = 260, pad = { l: 44, r: 12, t: 12, b: 34 };
  if (c.type === "pie") {
    const vals = c.series[0].data, total = vals.reduce((a, b) => a + Math.max(0, b), 0) || 1;
    let a0 = -Math.PI / 2;
    const cx = 130, cy = 130, r = 110;
    return (
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label={c.title || "Pie chart"}>
        {vals.map((v, i) => {
          const a1 = a0 + (Math.max(0, v) / total) * Math.PI * 2;
          const large = a1 - a0 > Math.PI ? 1 : 0;
          const d = `M${cx},${cy} L${cx + r * Math.cos(a0)},${cy + r * Math.sin(a0)} A${r},${r} 0 ${large} 1 ${cx + r * Math.cos(a1)},${cy + r * Math.sin(a1)} Z`;
          a0 = a1;
          return <path key={i} d={d} fill={PALETTE[i % PALETTE.length]}><title>{`${c.labels[i]}: ${fmt(v)}${c.unit}`}</title></path>;
        })}
        {c.labels.map((l, i) => (
          <g key={l + i} transform={`translate(280, ${24 + i * 22})`}>
            <rect width="12" height="12" rx="2" fill={PALETTE[i % PALETTE.length]} />
            <text x="18" y="10" className="fill-current text-xs">{l} — {fmt(vals[i])}{c.unit} ({Math.round((Math.max(0, vals[i]) / total) * 100)}%)</text>
          </g>
        ))}
      </svg>
    );
  }
  const all = c.series.flatMap((s) => s.data);
  const max = Math.max(0, ...all), min = Math.min(0, ...all), span = max - min || 1;
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const y = (v) => pad.t + ih - ((v - min) / span) * ih;
  const step = iw / c.labels.length;
  const ticks = [min, min + span / 2, max];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-auto" role="img" aria-label={c.title || `${c.type} chart`}>
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={pad.l} x2={W - pad.r} y1={y(t)} y2={y(t)} className="stroke-current opacity-15" />
          <text x={pad.l - 6} y={y(t) + 4} textAnchor="end" className="fill-current text-2xs opacity-70">{fmt(t)}</text>
        </g>
      ))}
      {c.labels.map((l, i) => (
        <text key={l + i} x={pad.l + step * i + step / 2} y={H - 12} textAnchor="middle" className="fill-current text-2xs opacity-80">{String(l).slice(0, 14)}</text>
      ))}
      {c.type === "bar" && c.series.map((s, si) => {
        const bw = (step * 0.7) / c.series.length;
        return s.data.map((v, i) => (
          <rect key={`${si}-${i}`} x={pad.l + step * i + step * 0.15 + bw * si} width={bw - 2}
                y={Math.min(y(v), y(0))} height={Math.abs(y(v) - y(0))} rx="2" fill={PALETTE[si % PALETTE.length]}>
            <title>{`${s.name ? s.name + " · " : ""}${c.labels[i]}: ${fmt(v)}${c.unit}`}</title>
          </rect>
        ));
      })}
      {c.type === "line" && c.series.map((s, si) => (
        <g key={si}>
          <polyline fill="none" strokeWidth="2.2" stroke={PALETTE[si % PALETTE.length]}
                    points={s.data.map((v, i) => `${pad.l + step * i + step / 2},${y(v)}`).join(" ")} />
          {s.data.map((v, i) => (
            <circle key={i} cx={pad.l + step * i + step / 2} cy={y(v)} r="3.2" fill={PALETTE[si % PALETTE.length]}>
              <title>{`${s.name ? s.name + " · " : ""}${c.labels[i]}: ${fmt(v)}${c.unit}`}</title>
            </circle>
          ))}
        </g>
      ))}
    </svg>
  );
}

export const ChartBlock = memo(function ChartBlock({ source }) {
  const report = useReport("chart", source);
  let chart = null, error = null;
  try { chart = parseChart(source); } catch (e) { error = e; }
  useEffect(() => { if (error) report(error); }, [source]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <Fallback source={source} error={error} lang="chart" />;
  return (
    <figure className="my-2 rounded-xl border border-border p-3 text-ink dark:text-night-ink">
      {chart.title && <figcaption className="text-sm font-medium mb-1">{chart.title}</figcaption>}
      <ChartSvg c={chart} />
      {chart.type !== "pie" && chart.series.length > 1 && (
        <div className="flex flex-wrap gap-3 mt-1 text-xs">
          {chart.series.map((s, i) => (
            <span key={i} className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: PALETTE[i % PALETTE.length] }} aria-hidden="true" />{s.name}
            </span>
          ))}
        </div>
      )}
    </figure>
  );
}, (a, b) => a.source === b.source);

// ── sandboxed HTML/SVG visual (render_visual) ─────────────────────────────────

// Prepended to the agent's HTML: no network at all, inline script/style only;
// errors and the content height are posted to the parent (postMessage is the
// one channel a null-origin sandboxed frame has).
const FRAME_HEAD = (id) => `<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'">
<style>html,body{margin:0;font-family:system-ui,sans-serif}</style>
<script>(function(){var id=${JSON.stringify(id)};
function post(m){try{parent.postMessage(Object.assign({source:"namma-visual",id:id},m),"*")}catch(e){}}
window.addEventListener("error",function(e){post({type:"error",message:String(e.message||e)})});
window.addEventListener("load",function(){post({type:"height",height:document.body.scrollHeight})});
})();</script>`;

export const VisualBlock = memo(function VisualBlock({ source }) {
  const [html, setHtml] = useState(null);
  const [error, setError] = useState(null);
  const [height, setHeight] = useState(320);
  const report = useReport("visual", source);
  let spec = null;
  try { spec = JSON.parse(source); } catch { /* handled below */ }
  const id = spec?.id;
  useEffect(() => {
    if (!id || !/^[a-f0-9]{8,32}$/.test(id)) { setError(new Error("invalid visual id")); return; }
    let live = true;
    fetch(`/api/visuals/${id}`).then((r) => (r.ok ? r.text() : Promise.reject(new Error(`visual ${id} not found`))))
      .then((t) => { if (live) setHtml(t); })
      .catch((e) => { if (live) setError(e); });
    const onMsg = (e) => {
      const d = e.data;
      if (!d || d.source !== "namma-visual" || d.id !== id) return;
      if (d.type === "height") setHeight(Math.min(Math.max(120, d.height + 8), spec?.max_height || 900));
      if (d.type === "error") report(d.message);
    };
    window.addEventListener("message", onMsg);
    return () => { live = false; window.removeEventListener("message", onMsg); };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <Fallback source={source} error={error} lang="visual" />;
  if (html == null) return <Placeholder label="Loading visual" />;
  return (
    <figure className="my-2 rounded-xl border border-border overflow-hidden bg-white">
      {spec?.title && <figcaption className="px-3 py-1.5 text-sm font-medium text-ink-soft border-b border-line">{spec.title}</figcaption>}
      {/* allow-scripts WITHOUT allow-same-origin: an opaque (null) origin, no access
          to the app, its cookies or storage; CSP above blocks all network. */}
      <iframe title={spec?.title || "Interactive visual"} sandbox="allow-scripts"
              srcDoc={FRAME_HEAD(id) + html} style={{ width: "100%", height, border: 0 }} />
    </figure>
  );
}, (a, b) => a.source === b.source);
