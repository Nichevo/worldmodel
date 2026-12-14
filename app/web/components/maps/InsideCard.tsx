"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { big, mapx, type Inside } from "@/lib/mapextra";
import type { Area } from "@/lib/query";

// What the app holds inside a drawn area: people (and which countries), every dot layer's places with their
// biggest, and the crops and farm animals of the box round it (api area.py).
export default function InsideCard({ area, actions }: { area: Area | null; actions?: React.ReactNode }) {
  const [d, setD] = useState<Inside | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const key = JSON.stringify(area);
  useEffect(() => {
    setD(null);
    setErr(null);
    if (!area) return;
    mapx.inside(area).then(setD).catch((e) => setErr(String(e.message || e)));
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!area) return null;
  return (
    <div className="card" aria-live="polite">
      <div className="card-head"><h3>Inside this area</h3>{d && <span className="small muted">{big(d.km2)} km²</span>}</div>
      {err && <p className="error small">{err}</p>}
      {!d && !err && <p className="muted small">Adding up…</p>}
      {d && <>
        <table className="summary-table small"><tbody>
          <tr><td>People</td><td className="num"><b>{d.people == null ? "–" : `about ${big(d.people)}`}</b></td></tr>
          {(d.countries?.length ?? 0) > 1 && <tr><td>In</td><td className="num">{d.countries.slice(0, 5).map((c) => `${c.name} ${big(c.people)}`).join(", ")}</td></tr>}
          {d.places.map((p) => (
            <tr key={p.layer_id}><td>{p.count === 1 ? p.one : p.many}</td>
              <td className="num"><b>{p.count.toLocaleString()}</b>{p.size ? ` · ${big(p.size)} ${p.size_unit ?? ""}` : ""}
                <div className="muted">{p.items.slice(0, 3).map((i) => i.name).filter(Boolean).join(", ")}</div></td></tr>))}
          {d.farming?.crops.slice(0, 4).map((c) => (
            <tr key={c.id}><td>{c.name}</td><td className="num">{big(c.amount)} {c.unit}{c.of_world ? ` (${(c.of_world * 100).toFixed(2)}% of world)` : ""}</td></tr>))}
          {d.farming?.animals.slice(0, 3).map((c) => (
            <tr key={c.id}><td>{c.name}</td><td className="num">{big(c.amount)} {c.unit}{c.of_world ? ` (${(c.of_world * 100).toFixed(2)}% of world)` : ""}</td></tr>))}
        </tbody></table>
        {!d.places.length && <p className="muted small">No places from the map&apos;s dot layers inside.</p>}
        <p className="small"><Link href={`/?at=${(d.box[0] + d.box[2]) / 2},${(d.box[1] + d.box[3]) / 2},7`}>On the main map</Link>{actions}</p>
        {d.notes.map((n) => <p key={n} className="caption">{n}</p>)}
      </>}
    </div>
  );
}
