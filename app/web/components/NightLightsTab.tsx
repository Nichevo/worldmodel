"use client";

// Satellite > Night lights: NASA Black Marble. Your places this month against the same month a
// year before, and disasters night by night (lights going out, and coming back).

import Link from "next/link";
import { useEffect, useState } from "react";
import { type LightsEvent, type LightsPlace, nightLights } from "@/lib/watches";
import { Guarded } from "@/components/Grid";
import ResearchNote from "@/components/ResearchNote";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const pct = (v: number | null) => (v == null ? "" : `${v > 0 ? "+" : ""}${Math.round(v * 100)}%`);
const monthName = (m: string | null) => (m ? new Date(`${m}-15T00:00:00Z`).toLocaleDateString(undefined, { month: "long", year: "numeric", timeZone: "UTC" }) : "");

export default function NightLightsTab() {
  const [d, setD] = useState<{ places: LightsPlace[]; events: LightsEvent[]; latest: string | null; has_key: boolean; on: boolean; attribution: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { nightLights().then(setD).catch((e) => setErr(errText(e))); }, []);
  if (err) return <p className="small error">{err}</p>;
  if (!d) return <p className="small muted">Reading what was kept…</p>;
  return (
    <Guarded>
      {!d.has_key && (
        <div className="card"><p className="small">Night lights need a free NASA Earthdata token (EARTHDATA_TOKEN). <Link href="/data#keys">Keys you can add</Link></p></div>)}
      {!d.on && <div className="card"><p className="small">Night lights are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p></div>}
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Your places at night{d.latest ? `: ${monthName(d.latest)} against a year before` : ""}</h3>
        {d.places.some((p) => p.mean != null) ? (
          <table className="summary-table small"><thead><tr><th>Place</th><th>Light</th><th>A year before</th><th>Change</th><th>Lit share</th></tr></thead>
            <tbody>{d.places.map((p) => (
              <tr key={p.place}><td><Link href={`/?at=${(p.box[0] + p.box[2]) / 2},${(p.box[1] + p.box[3]) / 2},9`}>{p.place}</Link></td>
                <td>{p.mean ?? <span className="muted">no clear reading</span>}</td><td>{p.year_before ?? ""}</td>
                <td className={p.change != null && Math.abs(p.change) >= 0.2 ? (p.change > 0 ? "check-agrees" : "check-differs") : ""}>{pct(p.change)}</td>
                <td>{p.lit_share != null ? `${Math.round(p.lit_share * 100)}%` : ""}</td></tr>))}
            </tbody></table>) : <p className="small muted">Nothing read yet. Once a token is added, the monthly pictures are read in the background (NASA is a few weeks behind).</p>}
        <p className="caption">Mean light in nW/cm²/sr over the place&apos;s 500 m squares, moonlight and snow removed. Add places on What changed? with &quot;Watch the map&apos;s view&quot;. <ResearchNote at="page.sureness.lights" label="Research: lights and GDP" /></p>
      </div>
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Disasters: lights before and after</h3>
        {d.events.length ? (
          <table className="summary-table small"><thead><tr><th>Event</th><th>Day</th><th>Before</th><th>Since</th><th>Change</th><th>Night by night</th></tr></thead>
            <tbody>{d.events.map((e) => {
              const nights = Object.entries(e.nights);
              const most = Math.max(1, ...nights.map(([, v]) => v.mean));
              return (
                <tr key={e.id}><td><Link href={`/spotting?tab=events&event=${e.id}`}>{e.name}</Link></td><td>{e.when}</td><td>{e.before ?? ""}</td><td>{e.after ?? ""}</td>
                  <td className={e.drop != null && e.drop >= 0.3 ? "check-differs" : ""}>{e.drop != null ? pct(-e.drop) : <span className="muted">too few clear nights</span>}</td>
                  <td><div style={{ display: "flex", alignItems: "flex-end", gap: 2, height: 28 }}>{nights.map(([day, v]) => (
                    <div key={day} title={`${day}: ${v.mean}`} style={{ width: 6, height: `${(v.mean / most) * 100}%`, minHeight: 1, background: day < e.when ? "#868e96" : "#f59f00" }} />))}</div></td></tr>);
            })}</tbody></table>) : <p className="small muted">No disaster read yet: red and orange GDACS events of the last two weeks are read night by night once a token is added.</p>}
        <p className="caption">Clear nights only (NASA&apos;s quality flag). A drop is power out or people gone; a slow climb back shows recovery. {d.attribution}</p>
      </div>
    </Guarded>
  );
}
