// Settings → Messaging → WhatsApp (redesign, 2026-11-27).
//
// One panel, two ways to connect:
//  - "Link my phone": scan a QR (or type a pairing code) like WhatsApp Web.
//    The server runs an explicit state machine (comms/whatsapp_qr.py) and this
//    panel renders each state with the one action that moves it forward. Linking
//    no longer waits for the gateway: the session opens at once.
//  - "Business Cloud API": Meta's official API. Verify checks the token and
//    phone-number ID against Meta and shows Meta's own error with a fix.
// Both end with "Send test message", so the user sees it work.

import { useCallback, useEffect, useRef, useState } from "react";
import {
  IconAlertTriangle, IconCircleCheck, IconCloud, IconCopy, IconDeviceMobile, IconLoader2,
  IconQrcode, IconRefresh,
} from "@tabler/icons-react";
import {
  fetchWhatsappStatus, setWhatsappMode, setWhatsappNumber, whatsappLink, whatsappTest, whatsappVerify,
} from "../../api.js";
import { Field, Input, Section } from "./shared.jsx";

const TRANSIENT = new Set(["starting", "qr", "pair_code", "pairing", "reconnecting"]);
const btn = "inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm disabled:opacity-50";
const primary = `${btn} bg-brand text-white hover:bg-brand-deep`;
const secondary = `${btn} border border-border hover:bg-surface-hover`;

export function useWhatsappStatus() {
  const [st, setSt] = useState(null);
  const refresh = useCallback(() => fetchWhatsappStatus().then((r) => { if (r) setSt(r); return r; }), []);
  const qrState = st?.qr?.state;
  useEffect(() => {
    let alive = true;
    refresh();
    const ms = TRANSIENT.has(qrState) ? 2000 : 6000;
    const id = setInterval(() => { if (alive) refresh(); }, ms);
    return () => { alive = false; clearInterval(id); };
  }, [refresh, qrState]);
  return [st, setSt, refresh];
}

export default function WhatsAppPanel({ env, setEnv, commitEnv, data, assistantName = "the assistant" }) {
  const [st, setSt, refresh] = useWhatsappStatus();
  const [busy, setBusy] = useState("");
  const mode = st?.mode || "cloud";

  async function choose(next) {
    if (next === mode || busy) return;
    setBusy("mode");
    const r = await setWhatsappMode(next);
    if (r) setSt(r);
    setBusy("");
  }

  return (
    <Section title="WhatsApp" hint={`Chat with ${assistantName} from WhatsApp. Pick how to connect; you can switch any time.`}>
      <div role="radiogroup" aria-label="How to connect WhatsApp" className="grid gap-2 sm:grid-cols-2">
        <ModeCard active={mode === "qr"} onClick={() => choose("qr")} disabled={!!busy}
                  icon={<IconQrcode size={18} stroke={1.8} />} title="Link my phone"
                  text="Scan a QR, like WhatsApp Web. Your own number, two-way, no templates. Unofficial: use your own number at your own risk." />
        <ModeCard active={mode !== "qr"} onClick={() => choose("cloud")} disabled={!!busy}
                  icon={<IconCloud size={18} stroke={1.8} />} title="Business Cloud API"
                  text="Meta's official API with a business number. Needs a Meta developer app; replies need a public URL." />
      </div>
      {!st ? <Box>Checking WhatsApp…</Box>
        : mode === "qr"
          ? <QrFlow st={st} setSt={setSt} refresh={refresh} busy={busy} setBusy={setBusy} />
          : <CloudFlow st={st} setSt={setSt} env={env} setEnv={setEnv} commitEnv={commitEnv} data={data} />}
    </Section>
  );
}

function ModeCard({ active, onClick, disabled, icon, title, text }) {
  return (
    <button type="button" role="radio" aria-checked={active} onClick={onClick} disabled={disabled}
            className={`text-left rounded-xl border p-3 transition ${active
              ? "border-brand ring-2 ring-brand/25 bg-accent-wash" : "border-border hover:border-brand/50"}`}>
      <span className="flex items-center gap-2 text-sm font-medium text-fg">{icon}{title}</span>
      <span className="block mt-1 text-xs text-fg-subtle">{text}</span>
    </button>
  );
}

const Box = ({ tone = "plain", children }) => {
  const tones = {
    plain: "border-border",
    ok: "border-success/40 bg-success/5",
    warn: "border-warning/50 bg-warning/5",
    bad: "border-danger/40 bg-danger/5",
  };
  return <div className={`rounded-xl border p-3 text-sm space-y-2.5 ${tones[tone]}`}>{children}</div>;
};

function Spinner({ children }) {
  return (
    <span className="inline-flex items-center gap-2 text-fg-soft">
      <IconLoader2 size={16} className="animate-spin text-brand" aria-hidden="true" />{children}
    </span>
  );
}

function fmtNumber(d) {
  return d ? `+${d}` : "";
}

// ── Link my phone ───────────────────────────────────────────────────────────

function QrFlow({ st, setSt, refresh, busy, setBusy }) {
  const qr = st.qr || {};
  const [phone, setPhone] = useState("");
  const [showCode, setShowCode] = useState(false);
  const [test, setTest] = useState(null);

  async function act(action, extra = {}) {
    setBusy(action); setTest(null);
    const r = await whatsappLink(action, extra.phone || "");
    if (r) setSt(r);
    setBusy("");
  }
  async function sendTest() {
    setBusy("test");
    const r = await whatsappTest();
    setTest(r || { ok: false, error: "No answer from the server." });
    if (r?.status) setSt(r.status);
    setBusy("");
  }

  const state = qr.state;
  let body;
  if (state === "unavailable") {
    body = (
      <Box tone="bad">
        <Title icon="bad">The WhatsApp library isn't installed</Title>
        <p>Install it in the app's Python, then restart: <code>pip install -U neonize</code></p>
      </Box>
    );
  } else if (state === "starting") {
    body = <Box><Spinner>Connecting to WhatsApp…</Spinner><Actions><button className={secondary} onClick={() => act("stop")}>Cancel</button></Actions></Box>;
  } else if (state === "qr") {
    body = (
      <Box>
        <Steps />
        <div className="flex flex-wrap items-start gap-4">
          <img src={qr.qr} alt="WhatsApp linking QR code" className="w-52 h-52 bg-white rounded-lg p-2 border border-border" />
          <div className="text-xs text-fg-subtle space-y-1 min-w-[10rem]">
            <p className="text-sm text-fg-soft">Scan with the phone that has your WhatsApp.</p>
            <p>{qr.qr_expires_in > 0 ? `This code refreshes in ${qr.qr_expires_in}s.` : "A new code is on its way…"}</p>
            <button className="text-brand hover:underline" onClick={() => setShowCode(true)}>Can't scan? Use a pairing code</button>
          </div>
        </div>
        {showCode && <PairCodeForm phone={phone} setPhone={setPhone} onSubmit={() => act("relink", { phone })} busy={busy} />}
      </Box>
    );
  } else if (state === "pair_code") {
    const code = qr.pair_code || "";
    body = (
      <Box>
        <Title>Type this code on your phone</Title>
        <div className="font-mono text-2xl tracking-[0.3em] text-fg select-all" data-testid="pair-code">
          {code.length === 8 ? `${code.slice(0, 4)}-${code.slice(4)}` : code}
        </div>
        <p className="text-xs text-fg-subtle">WhatsApp → Settings → Linked devices → Link a device → <b>Link with phone number instead</b>, then enter the code.</p>
        <Actions><button className={secondary} onClick={() => act("relink")}>Use a QR instead</button></Actions>
      </Box>
    );
  } else if (state === "pairing") {
    body = <Box><Spinner>Phone found. Finishing the link…</Spinner></Box>;
  } else if (state === "connected" || state === "reconnecting") {
    body = (
      <Box tone={state === "connected" ? "ok" : "warn"}>
        <Title icon={state === "connected" ? "ok" : "warn"}>
          {state === "connected" ? `Linked${qr.me ? ` as ${fmtNumber(qr.me)}` : ""}` : "Connection dropped. Reconnecting…"}
        </Title>
        <p className="text-xs text-fg-subtle">
          {st.inbound_ready
            ? (qr.recipient_is_self ? "Message yourself on WhatsApp to talk to the assistant." : `Messages from ${fmtNumber(qr.recipient)} are answered.`)
            : "Linked, but the messaging gateway is stopped, so messages aren't answered yet. Start it at the top of this tab."}
        </p>
        <Actions>
          <button className={primary} onClick={sendTest} disabled={!!busy || state !== "connected"}>
            {busy === "test" ? "Sending…" : "Send test message"}
          </button>
          <button className={secondary} onClick={() => act("unlink")} disabled={!!busy}>{busy === "unlink" ? "Unlinking…" : "Unlink"}</button>
        </Actions>
        <TestResult r={test} />
      </Box>
    );
  } else if (state === "qr_expired") {
    body = (
      <Box tone="warn">
        <Title icon="warn">The code expired before it was used</Title>
        <Actions><button className={primary} onClick={() => act("retry")} disabled={!!busy}><IconRefresh size={15} />Show a new QR</button></Actions>
      </Box>
    );
  } else if (state === "error") {
    body = (
      <Box tone="bad">
        <Title icon="bad">WhatsApp didn't connect</Title>
        <p className="text-fg-soft">{qr.error}</p>
        <Actions>
          <button className={primary} onClick={() => act("retry")} disabled={!!busy}><IconRefresh size={15} />Try again</button>
          <button className={secondary} onClick={() => act("relink")} disabled={!!busy}>Unlink and start over</button>
        </Actions>
      </Box>
    );
  } else {
    // idle / logged_out
    body = (
      <Box tone={state === "logged_out" ? "warn" : "plain"}>
        {state === "logged_out" && <Title icon="warn">This device was unlinked from your phone</Title>}
        <Steps />
        <Actions>
          <button className={primary} onClick={() => act("start")} disabled={!!busy}>
            <IconQrcode size={15} />{busy === "start" ? "Starting…" : (qr.session_saved ? "Reconnect" : "Link with QR")}
          </button>
          <button className={secondary} onClick={() => setShowCode((v) => !v)}><IconDeviceMobile size={15} />Use a pairing code</button>
        </Actions>
        {showCode && <PairCodeForm phone={phone} setPhone={setPhone} onSubmit={() => act("start", { phone })} busy={busy} />}
      </Box>
    );
  }

  return (
    <div className="space-y-2.5">
      {qr.outdated && (
        <Box tone="warn"><Title icon="warn">Outdated WhatsApp library ({qr.neonize_version})</Title>
          <p className="text-xs">WhatsApp rejects old versions. Update: <code>pip install -U neonize</code></p></Box>
      )}
      {body}
      <RecipientField qr={qr} setSt={setSt} refresh={refresh} />
    </div>
  );
}

function Steps() {
  return (
    <ol className="text-xs text-fg-subtle list-decimal pl-4 space-y-0.5">
      <li>Open WhatsApp on your phone.</li>
      <li>Settings → <b>Linked devices</b> → <b>Link a device</b>.</li>
      <li>Point the phone at the QR here (or choose "Link with phone number instead").</li>
    </ol>
  );
}

function PairCodeForm({ phone, setPhone, onSubmit, busy }) {
  return (
    <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); onSubmit(); }}>
      <input aria-label="Your WhatsApp number with country code" value={phone} onChange={(e) => setPhone(e.target.value)}
             placeholder="Your number, e.g. 919876543210" inputMode="tel"
             className="flex-1 min-w-[12rem] rounded-lg border border-border bg-bg px-3 py-1.5 text-sm outline-none focus:border-brand" />
      <button type="submit" className={secondary} disabled={!!busy || phone.replace(/\D/g, "").length < 7}>Get a pairing code</button>
    </form>
  );
}

function RecipientField({ qr, setSt }) {
  const [custom, setCustom] = useState(null);
  const [err, setErr] = useState("");
  const isSelf = !qr.recipient || qr.recipient_is_self;
  const value = custom ?? (isSelf ? "" : qr.recipient);
  async function save(v) {
    setErr("");
    const r = await setWhatsappNumber(v);
    if (r && r.ok === false) setErr(r.error || "Couldn't save.");
    if (r) setSt(r);
    setCustom(null);
  }
  return (
    <div className="rounded-xl border border-border p-3 space-y-2">
      <div className="text-sm text-fg">Who can chat with the assistant</div>
      <div className="flex flex-wrap gap-3 text-sm">
        <label className="inline-flex items-center gap-1.5">
          <input type="radio" checked={isSelf && custom === null} onChange={() => save("")} /> Only me ("Message yourself")
        </label>
        <label className="inline-flex items-center gap-1.5">
          <input type="radio" checked={!isSelf || custom !== null} onChange={() => setCustom(value || "")} /> Another number
        </label>
      </div>
      {(!isSelf || custom !== null) && (
        <input aria-label="Allowed WhatsApp number" value={value} placeholder="e.g. 919876543210"
               onChange={(e) => setCustom(e.target.value)} onBlur={() => custom !== null && save(custom)}
               className="w-full rounded-lg border border-border bg-bg px-3 py-1.5 text-sm outline-none focus:border-brand" />
      )}
      <p className="text-xs text-fg-subtle">Messages from anyone else, and from groups, are ignored. Notifications go to this chat.</p>
      {err && <p className="text-xs text-danger">{err}</p>}
    </div>
  );
}

// ── Business Cloud API ──────────────────────────────────────────────────────

function CloudFlow({ st, setSt, env, setEnv, commitEnv, data }) {
  const c = st.cloud || {};
  const [verify, setVerify] = useState(c.verified && Object.keys(c.verified).length ? c.verified : null);
  const [test, setTest] = useState(null);
  const [busy, setBusy] = useState("");
  const [copied, setCopied] = useState(false);
  const origin = typeof location !== "undefined" ? location.origin : "";
  const callback = `${origin}${c.webhook_path || "/webhooks/whatsapp"}`;
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  const secretField = (key, label, placeholder) => (
    <Field label={label}>
      <Input type="password" placeholder={data.env_set?.[key] ? "•••••• (set)" : placeholder}
             value={env[key] ?? ""} onChange={(v) => setEnv((e) => ({ ...e, [key]: v }))} onBlur={() => commitEnv(key)} />
    </Field>
  );
  const plainField = (key, label, placeholder) => (
    <Field label={label}>
      <Input placeholder={data.env_set?.[key] ? "(set)" : placeholder}
             value={env[key] ?? ""} onChange={(v) => setEnv((e) => ({ ...e, [key]: v }))} onBlur={() => commitEnv(key)} />
    </Field>
  );

  async function doVerify() {
    setBusy("verify");
    const r = await whatsappVerify();
    setVerify(r || { ok: false, error: "No answer from the server." });
    if (r?.status) setSt(r.status);
    setBusy("");
  }
  async function doTest() {
    setBusy("test");
    const r = await whatsappTest();
    setTest(r || { ok: false, error: "No answer from the server." });
    if (r?.status) setSt(r.status);
    setBusy("");
  }
  function genToken() {
    const bytes = new Uint8Array(18);
    (globalThis.crypto || window.crypto).getRandomValues(bytes);
    const t = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
    setEnv((e) => ({ ...e, NAMMA_WHATSAPP_VERIFY_TOKEN: t }));
    commitEnv("NAMMA_WHATSAPP_VERIFY_TOKEN", t);
  }
  async function copy() {
    try { await navigator.clipboard.writeText(callback); setCopied(true); timer.current = setTimeout(() => setCopied(false), 1500); } catch { /* ignore */ }
  }

  return (
    <div className="space-y-2.5">
      <Box>
        <Title>1 · Credentials</Title>
        <p className="text-xs text-fg-subtle">From your Meta app → WhatsApp → API Setup. Secrets go to the encrypted vault.</p>
        {secretField("NAMMA_WHATSAPP_TOKEN", "Access token", "not set")}
        {plainField("NAMMA_WHATSAPP_PHONE_ID", "Phone-number ID", "the long ID, not the number")}
        {plainField("NAMMA_WHATSAPP_TO", "Your number (E.164)", "e.g. 919876543210")}
        <Actions>
          <button className={primary} onClick={doVerify} disabled={!!busy || !c.token_set || !c.phone_id_set}>
            {busy === "verify" ? "Checking…" : "Verify with Meta"}
          </button>
        </Actions>
        {verify && (verify.ok
          ? <p className="text-sm text-success inline-flex items-center gap-1.5"><IconCircleCheck size={16} />
              {verify.verified_name || "Verified"}{verify.display_phone_number ? ` · ${verify.display_phone_number}` : ""}</p>
          : <ErrorLine r={verify} />)}
      </Box>
      <Box>
        <Title>2 · Replies (webhook)</Title>
        <p className="text-xs text-fg-subtle">
          To receive messages, Meta must reach this app over public HTTPS. In the Meta app → WhatsApp → Configuration,
          set the callback URL and verify token below and subscribe to <b>messages</b>. Running locally? Put a tunnel
          (e.g. Cloudflare Tunnel) in front and use its address instead of this one.
        </p>
        <div className="flex items-center gap-2">
          <code className="flex-1 min-w-0 truncate rounded-md bg-bg px-2 py-1 text-xs border border-border">{callback}</code>
          <button className={secondary} onClick={copy}><IconCopy size={14} />{copied ? "Copied" : "Copy"}</button>
        </div>
        <Field label="Verify token">
          <div className="flex gap-2">
            <Input type="password" placeholder={c.verify_token_set ? "•••••• (set)" : "any string"}
                   value={env.NAMMA_WHATSAPP_VERIFY_TOKEN ?? ""} onChange={(v) => setEnv((e) => ({ ...e, NAMMA_WHATSAPP_VERIFY_TOKEN: v }))}
                   onBlur={() => commitEnv("NAMMA_WHATSAPP_VERIFY_TOKEN")} />
            <button type="button" className={secondary} onClick={genToken}>Generate</button>
          </div>
        </Field>
        {secretField("NAMMA_WHATSAPP_APP_SECRET", "App secret (recommended)", "checks Meta's signature")}
        <p className="text-xs text-fg-subtle">
          {st.inbound_ready ? "Receiving: the gateway is running and only your number can drive the assistant."
            : "Not receiving yet: start the messaging gateway at the top of this tab."}
        </p>
      </Box>
      <Box>
        <Title>3 · Test</Title>
        <Actions>
          <button className={primary} onClick={doTest} disabled={!!busy || !c.configured}>{busy === "test" ? "Sending…" : "Send test message"}</button>
          {!c.configured && <span className="text-xs text-fg-subtle">Missing: {(c.missing || []).join(", ")}</span>}
        </Actions>
        <TestResult r={test} />
      </Box>
    </div>
  );
}

// ── small parts ─────────────────────────────────────────────────────────────

function Title({ icon, children }) {
  const I = icon === "ok" ? IconCircleCheck : icon === "warn" || icon === "bad" ? IconAlertTriangle : null;
  const tone = icon === "ok" ? "text-success" : icon === "warn" ? "text-warning" : icon === "bad" ? "text-danger" : "";
  return <div className="flex items-center gap-1.5 font-medium text-fg">{I && <I size={16} className={tone} aria-hidden="true" />}{children}</div>;
}
const Actions = ({ children }) => <div className="flex flex-wrap items-center gap-2">{children}</div>;

function ErrorLine({ r }) {
  return (
    <div className="text-sm">
      <p className="text-danger">{r.error}</p>
      {r.hint && <p className="text-xs text-fg-subtle mt-0.5">{r.hint}</p>}
    </div>
  );
}

function TestResult({ r }) {
  if (!r) return null;
  if (!r.ok) return <ErrorLine r={r} />;
  return (
    <p className="text-sm text-success" role="status">
      Sent{r.to ? ` to +${r.to}` : ""}. Check WhatsApp.{r.note ? <span className="block text-xs text-fg-subtle">{r.note}</span> : null}
    </p>
  );
}
