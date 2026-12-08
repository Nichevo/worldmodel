"use client";

// Briefing > Worth a look: the best few new satellite finds from every watch (fields, regions,
// buildings and land, ships, slicks, events), each with how sure, why, the check against official
// figures where there is one, and the buttons to look, mark it, or put it aside for a month.

import Link from "next/link";
import { useEffect, useState } from "react";
import AskButton from "@/components/AskButton";
import { useSettings } from "@/lib/settings";
import { CONF_LABEL, confClass, notNow, setWatchMark, type MarkKind, type Worth, type WorthFind, worthALook } from "@/lib/watches";

const CHECK_CLASS: Record<string, string> = { agrees: "check-agrees", differs: "check-differs", unclear: "check-unclear", usual: "check-agrees" };

export default function WorthALook() {
  const s = useSettings();
  const [w, setW] = useState<Worth | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<Record<string, string>>({});
  const off = (s.worth_a_look_count ?? 5) <= 0;
  useEffect(() => { if (!off) worthALook(true).then(setW).catch((e) => setErr(String(e.message || e))); }, [off]);
  if (off) return null;
  const mark = (f: WorthFind, v: "yes" | "no") => {
    setDone((d) => ({ ...d, [f.id]: v === "yes" ? "Marked right" : "Marked wrong" }));
    setWatchMark((f.mark_kind || f.watch) as MarkKind, f.mark_id || f.id, v, { confidence: f.confidence, lon: f.lon, lat: f.lat, label: f.title }).catch(() => undefined);
  };
  const later = (f: WorthFind) => {
    setDone((d) => ({ ...d, [f.id]: "Put aside for a month" }));
    notNow(f.id, f.size).catch(() => undefined);
  };
  return (
    <section className="worth card" aria-label="Worth a look">
      <div className="title-row" style={{ marginBottom: 4 }}>
        <h2 style={{ margin: 0 }}>Worth a look</h2>
        {w && !w.off && <span className="muted small">{w.shown ?? 0} of {w.new ?? 0} new finds this week · {Math.max(0, (w.total ?? 0) - (w.shown ?? 0))} more on the Satellite page</span>}
        <span className="spacer" />
        <Link href="/spotting?tab=regions&view=checks" className="small muted" title="How loud each watch is, from your checks">How these are picked</Link>
      </div>
      {err && <p className="small error">{err}</p>}
      {!w && !err && <p className="muted small">Loading…</p>}
      {w && !w.items.length && (
        <p className="muted small">Nothing new worth a look this week. Finds come from the Satellite page's watches: field watch, region signals, buildings and land, dark ships, oil slicks and events.</p>)}
      {w?.items.map((f) => (
        <div key={f.id} className={`worth-item${done[f.id] ? " worth-done" : ""}`}>
          <div className="worth-head">
            <span className="chip small">{f.group}</span>
            <b>{f.title}</b>
            {f.confidence && <span className={`chip-conf ${confClass(f.confidence)}`}>{CONF_LABEL[f.confidence]}</span>}
          </div>
          <p className="small" style={{ margin: "2px 0" }}>{f.why[0]?.toUpperCase()}{f.why.slice(1)}.</p>
          {f.check_words && <p className={`small ${CHECK_CLASS[f.check ?? ""] ?? ""}`} style={{ margin: "2px 0" }}>{f.check_words}</p>}
          {done[f.id] ? <p className="small muted">{done[f.id]}.</p> : (
            <div className="chips-row small">
              <Link href={f.open}>{f.open_label}</Link>
              <AskButton title={`Worth a look: ${f.title}`} parts={() => [
                { key: "find", kind: "description", label: "The find", text: `${f.title}. How sure: ${f.confidence ?? "not given"}. Why: ${f.why}.` },
                ...(f.check_words ? [{ key: "check", kind: "description" as const, label: "Against official figures", text: f.check_words }] : []),
                ...(f.lon != null && f.lat != null ? [{ key: "where", kind: "description" as const, label: "Where", text: `${f.lat.toFixed(4)}, ${f.lon.toFixed(4)}` }] : []),
              ]} />
              <button onClick={() => mark(f, "yes")} title="Mark this find right: the watch gets louder if it is often right">✓ Looks right</button>
              <button onClick={() => mark(f, "no")} title="Mark this find wrong: a watch often wrong lets through only its surest finds">✗ Wrong</button>
              <button onClick={() => later(f)} title="Hide it for a month; it comes back only if it grows">Not now</button>
            </div>)}
        </div>))}
      {!!w?.notes?.length && <p className="caption">{w.notes.join(" ")}</p>}
      <p className="caption">Possibilities to check, not findings: each says how sure and why. At most two from one watch. <Link href="/settings#spotting">Settings &gt; Satellite</Link></p>
    </section>
  );
}
