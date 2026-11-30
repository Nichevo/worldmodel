"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type PlaneEmergency } from "@/lib/api";
import { useSettings } from "@/lib/settings";
import { mapLayersHref } from "@/lib/workspace";

const CODE_NOTE: Record<string, string> = {
  "7700": "General emergency: most end in an ordinary landing (a sick passenger, a warning light)",
  "7600": "Radio failure: the crew cannot talk to air traffic control and follow set rules",
  "7500": "Unlawful interference: very often a mistyped code the crew corrects within a minute",
};

// Planes heard squawking an emergency code in the last days, each plane and code once.
export default function PlaneEmergencies() {
  const on = useSettings().plane_emergencies !== false;
  const [days, setDays] = useState(7);
  const [rows, setRows] = useState<PlaneEmergency[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    api.emergencies(days).then((r) => { if (live) { setRows(r.rows); setFailed(false); } }).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [days]);
  return (
    <section className="card">
      <div className="card-head">
        <h3>Plane emergencies</h3>
        <label className="small">In the last{" "}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="How many days">
            {[1, 3, 7, 14, 30].map((d) => <option key={d} value={d}>{d === 1 ? "day" : `${d} days`}</option>)}
          </select></label>
      </div>
      <p className="small muted">Planes heard squawking 7700, 7600 or 7500 while the Planes now or Military planes layer was on, or while the app collected planes.
        {!on && " Switched off in Settings > Transport, so nothing new is written."}</p>
      <ul className="small muted">{Object.entries(CODE_NOTE).map(([c, n]) => <li key={c}><b>{c}</b> {n}</li>)}</ul>
      {failed && <p className="small">Could not read the list: is the app's server running?</p>}
      {rows && !rows.length && <p className="small muted">None heard in this time.</p>}
      {rows && rows.length > 0 && (
        <div style={{ overflowX: "auto" }}><table className="small">
          <thead><tr><th>When</th><th>Code</th><th>Flight</th><th>Plane</th><th>Height</th><th>Where</th><th>Heard by</th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={`${r.id}-${r.code}-${r.at}`}>
              <td>{new Date(r.at * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</td>
              <td style={{ color: "#c92a2a", fontWeight: 600 }} title={r.what}>{r.code}</td>
              <td>{[r.callsign, r.airline].filter(Boolean).join(" · ") || r.id}</td>
              <td>{[r.model, r.reg].filter(Boolean).join(" · ") || "—"}{r.country ? ` (${r.country})` : ""}</td>
              <td>{r.altitude_m != null ? `${Math.round(r.altitude_m).toLocaleString()} m` : "—"}</td>
              <td>{r.lat.toFixed(2)}, {r.lon.toFixed(2)}</td>
              <td>{r.source}</td>
            </tr>))}</tbody>
        </table></div>
      )}
      <p className="small"><Link href={mapLayersHref("F")}>Planes now on the map</Link> (planes in an emergency have a red ring)</p>
    </section>
  );
}
