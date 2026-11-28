"use client";

// How far the power plant grounds (outlines from OpenStreetMap) have got: the squares of the
// world read so far, the key countries, the outlines in the map by kind of plant, and what the
// last refreshes did. Shown in the Places in view panel and on the Power plants Details page.

import { useEffect, useState } from "react";
import { get } from "@/lib/api";
import { fuelColour } from "@/lib/fuels";

type Status = {
  state: "off" | "done" | "stuck" | "working" | "not_started"; say: string; switched_on: boolean; outlines: number;
  progress: { squares: number; read: number; last_read: string | null; this_run?: number; stopped?: string;
    areas?: Record<string, { read: number; of: number }> } | null;
  by_fuel: { fuel: string; n: number }[]; stored_at: string | null;
  tries: { at: string | null; status: string; note: string; seconds: number | null }[];
};
const LOOK: Record<Status["state"], [string, string]> = {
  done: ["Complete", "#2f9e44"], working: ["Part read", "#f59f00"], stuck: ["Stuck", "#e03131"],
  not_started: ["Not started", "#868e96"], off: ["Switched off", "#868e96"],
};
const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "");
const TRY: Record<string, string> = { new: "read more", unchanged: "nothing new", error: "failed", skipped: "skipped" };

export default function SiteFetchStatus({ open: startOpen = false }: { open?: boolean }) {
  const [s, setS] = useState<Status | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState(startOpen);
  const load = () => get<Status>("/power-sites/status").then((r) => { setS(r); setErr(null); }).catch((e) => setErr(String(e?.message ?? e)));
  useEffect(() => { load(); }, []);
  if (err) return <p className="small muted">Power plant grounds status could not be read: {err}</p>;
  if (!s) return null;
  const [label, colour] = LOOK[s.state];
  const p = s.progress;
  const pct = p ? Math.round((100 * p.read) / Math.max(1, p.squares)) : 0;
  return (
    <div className="small" style={{ border: "1px solid var(--border, #ddd)", borderRadius: 6, padding: "4px 8px", margin: "4px 0 8px" }}>
      <button className="link small" onClick={() => setOpen(!open)} aria-expanded={open} style={{ display: "flex", gap: 6, alignItems: "center" }}>
        <i style={{ width: 9, height: 9, borderRadius: 9, background: colour, display: "inline-block" }} />
        <b>Plant grounds (outlines): {label}</b>
        <span className="muted">{s.outlines.toLocaleString()} outlines on the map{p ? ` · ${pct}% of the world read` : ""}</span>
        <span className="muted">{open ? "▴" : "▾"}</span>
      </button>
      {open && (
        <div style={{ marginTop: 4 }}>
          <p style={{ margin: "2px 0" }}>{s.say}</p>
          {p && (
            <>
              <div aria-label={`${p.read} of ${p.squares} squares read`} style={{ height: 6, background: "var(--muted-bg, #eee)", borderRadius: 3, margin: "4px 0" }}>
                <div style={{ width: `${pct}%`, height: "100%", background: colour, borderRadius: 3 }} />
              </div>
              <p style={{ margin: "2px 0" }}>{p.read.toLocaleString()} of {p.squares.toLocaleString()} squares of the world read
                {p.last_read ? `, newest on ${p.last_read}` : ""}.</p>
              {p.areas && <p style={{ margin: "2px 0" }}>{Object.entries(p.areas).map(([name, a]) => (
                <span key={name} style={{ marginRight: 10, whiteSpace: "nowrap" }}>{a.read >= a.of ? "✓" : "…"} {name} {a.read}/{a.of}</span>))}</p>}
            </>
          )}
          {s.by_fuel.length > 0 && <p style={{ margin: "2px 0", display: "flex", flexWrap: "wrap", gap: "2px 10px" }}>{s.by_fuel.map((f) => (
            <span key={f.fuel} style={{ whiteSpace: "nowrap" }}><i style={{ width: 8, height: 8, borderRadius: 2, background: fuelColour(f.fuel), display: "inline-block", marginRight: 4 }} />
              {f.fuel} {f.n.toLocaleString()}</span>))}</p>}
          {s.tries.length > 0 && (
            <table className="small" style={{ marginTop: 4 }}>
              <thead><tr><th>Refresh</th><th>Result</th><th></th></tr></thead>
              <tbody>{s.tries.map((t, i) => (
                <tr key={i}><td style={{ whiteSpace: "nowrap" }}>{when(t.at)}</td><td>{TRY[t.status] ?? t.status}</td>
                  <td className="muted">{t.note.replace(/^osm_power_sites: /, "")}</td></tr>))}</tbody>
            </table>
          )}
          <p className="caption" style={{ margin: "4px 0 0" }}>Outlines come from OpenStreetMap through the public Overpass servers, read a square at a time
            (New Zealand, Australia, the UK and the US first). Each refresh reads for up to 20 minutes and carries on where the last one stopped;
            run <code>.\refresh.bat --only osm_power_sites</code> to read more now. <button className="link small" onClick={load}>Check again</button></p>
        </div>
      )}
    </div>
  );
}
