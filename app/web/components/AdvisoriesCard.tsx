"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import CardAsk from "@/components/CardAsk";
import { ADV_COLOUR, ADV_LEVEL, REGISTER_IDS } from "@/lib/advisories";
import { api, type AdvisoryCountry } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import { useSettings } from "@/lib/settings";
import { mapLayersHref } from "@/lib/workspace";
import { dayText } from "@/lib/format";

// Four governments' travel advice for one country side by side, on one 1-4 scale, with each
// register's own words, the day it was last changed and the level changes saved since.
export default function AdvisoriesCard({ entity, name }: { entity: string; name: string }) {
  const on = useSettings().advisories_on !== false;
  const [d, setD] = useState<AdvisoryCountry | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!on) return;
    let live = true;
    let t: ReturnType<typeof setTimeout> | undefined;
    const read = () => api.advisory(entity).then((r) => {
      if (!live) return;
      setD(r); setFailed(false);
      if (r.updating) t = setTimeout(read, 30_000);
    }).catch(() => live && setFailed(true));
    read();
    return () => { live = false; if (t) clearTimeout(t); };
  }, [entity, on]);
  if (!on) return null;
  if (failed && !d) return null;
  const rows = d?.rows ?? {};
  const any = REGISTER_IDS.some((k) => rows[k]);
  if (d && !any && !d.updating) return null;
  const regs = new Map((d?.registers ?? []).map((r) => [r.id, r]));
  const name_ = (k: string) => regs.get(k as "nz")?.short ?? k.toUpperCase();
  return (
    <div className="card" id="advisories">
      <div className="card-head">
        <h3>Travel advice</h3>
        {d && any && <CardAsk onAsk={() => openAsk({ title: `Travel advice: ${name}`, entity, parts: [{ key: "advisories", kind: "notes",
          label: "Travel advice from four governments (1 normal precautions to 4 do not travel)",
          text: REGISTER_IDS.filter((k) => rows[k]).map((k) => `${regs.get(k)?.name ?? k}: level ${rows[k]!.level} (${rows[k]!.words ?? ""})${rows[k]!.parts ? ", higher in some areas" : ""}, updated ${rows[k]!.updated ?? "?"}`).join("\n")
            + (d.changes.length ? `\nChanges: ${d.changes.map((c) => `${dayText(c.date)} ${name_(c.register)} ${c.from} to ${c.to}`).join("; ")}` : "") }] })} />}
        <Link href={mapLayersHref("Á")} className="small">World map →</Link>
      </div>
      {!d && <p className="small muted">Loading…</p>}
      {d && !any && <p className="small muted">Reading the four registers for the first time; this takes a minute or two.</p>}
      {d && any && (
        <div className="adv-grid">
          {REGISTER_IDS.map((k) => {
            const r = rows[k];
            const reg = regs.get(k);
            return (
              <div key={k} className="adv-cell" style={{ borderTopColor: r ? ADV_COLOUR[r.level] : "var(--grid)" }}>
                <div className="small muted">{reg?.name ?? k}</div>
                {r ? <>
                  <div className="adv-level"><span className="adv-dot" style={{ background: ADV_COLOUR[r.level] }} />
                    {r.level ? `${r.level} · ${ADV_LEVEL[r.level]}` : ADV_LEVEL[0]}</div>
                  {r.words && r.words.toLowerCase() !== ADV_LEVEL[r.level]?.toLowerCase() && <div className="small">“{r.words}”</div>}
                  {r.parts && <div className="small" style={{ color: ADV_COLOUR[3] }}>Higher levels apply in some areas</div>}
                  <div className="small muted">{r.updated ? `Changed ${dayText(r.updated)}` : ""}{r.url && <>{r.updated ? " · " : ""}<a href={r.url} target="_blank" rel="noreferrer">Their page</a></>}</div>
                </> : <div className="small muted">{reg?.error ? "Could not be read this time" : "No advice for this place"}</div>}
              </div>
            );
          })}
        </div>
      )}
      {d && d.changes.length > 0 && (
        <details className="small" style={{ marginTop: 8 }}>
          <summary>Level changes saved ({d.changes.length})</summary>
          <ul>
            {d.changes.map((c, i) => (
              <li key={i}>{dayText(c.date)}: {name_(c.register)} {c.from ?? "?"} → <b style={{ color: ADV_COLOUR[c.to] }}>{c.to} {ADV_LEVEL[c.to]?.toLowerCase()}</b>
                {c.url && <> · <a href={c.url} target="_blank" rel="noreferrer">page</a></>}</li>
            ))}
          </ul>
        </details>
      )}
      <p className="small muted" style={{ marginTop: 6 }}>On one scale: 1 normal precautions, 2 increased caution, 3 reconsider travel (avoid non-essential travel), 4 do not travel. Changes are saved from the day this app first read each register.</p>
    </div>
  );
}
