"use client";

import { useEffect, useState } from "react";
import { api, type NewsdeskUpdate, type NewsdeskUpdates, type WarUpdateKind } from "@/lib/api";

// Newsdesk's war updates (posts of the last 24 hours from the public Telegram channels it reads, in English where
// translated, tagged escalation, calming or development) for one war, by its countries. Unchecked posts: they are
// never counted as events, and say so.

export const UPDATE_KINDS: { id: WarUpdateKind; label: string; color: string }[] = [
  { id: "escalation", label: "Escalation", color: "#c92a2a" },
  { id: "calming", label: "Calming", color: "#2b8a3e" },
  { id: "development", label: "Development", color: "#575a66" },
];
export const updateColor = (k: string) => UPDATE_KINDS.find((x) => x.id === k)?.color ?? "#868e96";

const ago = (t: string | null) => {
  const ms = t ? Date.parse(t) : NaN;
  if (!Number.isFinite(ms)) return "";
  const h = (Date.now() - ms) / 3_600_000;
  return h < 1 ? `${Math.max(1, Math.round(h * 60))} min ago` : `${Math.round(h)} h ago`;
};

// Counts by kind among updates naming any of these countries.
export function countUpdates(us: NewsdeskUpdate[], countries: string[]) {
  const want = new Set(countries);
  const n: Record<WarUpdateKind, number> = { escalation: 0, calming: 0, development: 0 };
  for (const u of us) if (u.countries.some((c) => want.has(c))) n[u.kind] += 1;
  return n;
}

export function UpdateCounts({ n }: { n: Record<WarUpdateKind, number> }) {
  const all = n.escalation + n.calming + n.development;
  if (!all) return <span className="muted small">none</span>;
  return (
    <span className="small" style={{ whiteSpace: "nowrap" }} title={`${n.escalation} escalation, ${n.calming} calming, ${n.development} other developments (unchecked Telegram posts, last 24 hours)`}>
      {all}{n.escalation ? <span style={{ color: updateColor("escalation") }}> · ▲{n.escalation}</span> : null}
      {n.calming ? <span style={{ color: updateColor("calming") }}> · ▼{n.calming}</span> : null}
    </span>
  );
}

export default function WarUpdates({ war, names }: { war: string; names: Record<string, string> }) {
  const [d, setD] = useState<NewsdeskUpdates | null>(null);
  const [kind, setKind] = useState<WarUpdateKind | "">("");
  const [all, setAll] = useState(false);
  useEffect(() => {
    let live = true;
    setD(null);
    api.newsdeskUpdates({ war, limit: 200 }).then((x) => live && setD(x)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [war]);
  if (!d || d.off || !d.ok) return null;  // Newsdesk off, not installed or not written yet: nothing to show here
  const shown = d.updates.filter((u) => !kind || u.kind === kind);
  const n = countUpdates(d.updates, d.countries ?? []);
  return (
    <div className="card">
      <div className="title-row">
        <h3 style={{ margin: 0 }}>War updates, last 24 hours</h3>
        <span className="muted small">{d.updates.length} posts · <span style={{ color: updateColor("escalation") }}>{n.escalation} escalation</span> · <span style={{ color: updateColor("calming") }}>{n.calming} calming</span> · {n.development} other</span>
        <span className="spacer" />
        <div className="seg small" role="group" aria-label="Kind of update">
          <button className={!kind ? "on" : ""} aria-pressed={!kind} onClick={() => setKind("")}>All</button>
          {UPDATE_KINDS.map((k) => <button key={k.id} className={kind === k.id ? "on" : ""} aria-pressed={kind === k.id} onClick={() => setKind(k.id)}>{k.label}</button>)}
        </div>
      </div>
      {shown.length === 0 ? <p className="muted small">No posts naming {(d.countries ?? []).map((c) => names[c] ?? c).join(" or ")} in the last 24 hours{kind ? " of this kind" : ""}.</p> : (
        <ul className="small" style={{ listStyle: "none", paddingLeft: 0, margin: "8px 0 0" }}>
          {shown.slice(0, all ? 200 : 12).map((u) => (
            <li key={u.id} style={{ borderLeft: `3px solid ${updateColor(u.kind)}`, paddingLeft: 8, marginBottom: 8 }}>
              <span className="muted">{ago(u.at)} · {u.channel ?? "Telegram"} · <span style={{ color: updateColor(u.kind) }}>{u.kind}</span>
                {u.countries.length ? ` · ${u.countries.map((c) => names[c] ?? c).join(", ")}` : ""}</span><br />
              {u.url ? <a href={u.url} target="_blank" rel="noreferrer">{u.text}</a> : u.text}
              {u.original && <div className="muted" lang={u.language ?? undefined}>{u.original}</div>}
            </li>))}
        </ul>)}
      {shown.length > 12 && <button className="link small" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${shown.length}`}</button>}
      <p className="caption">Unchecked posts from the public Telegram channels Newsdesk reads, translated to English by its local model (the original
        below), with a kind from their words. Matched to this war by country, so a post about another fight in the same country can show.
        Never counted as events. {d.home && <a href={`${d.home}/updates`} target="_blank" rel="noreferrer">All updates in Newsdesk</a>}</p>
    </div>
  );
}
