"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import Flag from "@/components/Flag";
import { partValue, stressColour, stressWorld, type StressWorld } from "@/lib/stress";
import { mapLayersHref } from "@/lib/workspace";
import WeightsCheck from "@/components/WeightsCheck";
import ResearchNote from "@/components/ResearchNote";

// Every country's stress now, worst first: the score, each part, the week's change, and the
// flag where three or more parts jumped this week.
function StressPage() {
  const pick = useSearchParams().get("pick");
  const [d, setD] = useState<StressWorld | null>(null);
  const [err, setErr] = useState(false);
  const [only, setOnly] = useState(false);
  const [sort, setSort] = useState<"score" | "change">("score");
  const [filter, setFilter] = useState("");
  useEffect(() => { stressWorld().then(setD).catch(() => setErr(true)); }, []);
  const rows = useMemo(() => {
    let r = d?.countries ?? [];
    if (only) r = r.filter((x) => x.together);
    if (filter.trim()) r = r.filter((x) => x.name.toLowerCase().includes(filter.trim().toLowerCase()) || x.entity_id === filter.trim().toUpperCase());
    return sort === "change" ? [...r].sort((a, b) => b.week_change - a.week_change) : r;
  }, [d, only, sort, filter]);
  useEffect(() => { if (pick && d) document.getElementById(`stress-${pick}`)?.scrollIntoView({ block: "center" }); }, [pick, d]);
  return (
    <div>
      <h1>Stress now</h1>
      <p className="muted" style={{ maxWidth: "70ch" }}>A 0 to 10 score for each country from things this app already gathers: deaths in fighting, protests and riots,
        internet outages, travel advice, news volume against its usual week, and CrisisWatch. Each part is shown on its own 0-10 scale; the
        score is their mean (weights in contract stress_now.yaml). <b>Jumping together</b> marks countries where {d?.together ?? 3} or more parts got
        clearly worse this week. A signal to look closer, not a forecast. <Link href={mapLayersHref("Å")}>On the map</Link> <ResearchNote at="page.stress.main" /></p>
      {err && <p>Could not read the scores: is the app's server running?</p>}
      {!d && !err && <p className="muted">Working it out…</p>}
      {d && <>
        <div className="row" style={{ gap: 12, flexWrap: "wrap", margin: "8px 0" }}>
          <input type="search" placeholder="Filter countries" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter countries" />
          <label className="small"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only jumping together ({d.countries.filter((c) => c.together).length})</label>
          <label className="small">Sort by <select value={sort} onChange={(e) => setSort(e.target.value as "score" | "change")} aria-label="Sort by">
            <option value="score">Score</option><option value="change">Change on a week before</option></select></label>
          <span className="small muted">Fighting and unrest to {d.fighting_to}{d.crisiswatch_month ? `; CrisisWatch ${d.crisiswatch_month}` : ""}</span>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table className="small">
            <thead><tr><th>#</th><th>Country</th><th>Score</th><th>Week</th>
              {d.parts.map((p) => <th key={p.id} title={p.about}>{p.name}</th>)}<th>Jumping this week</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.entity_id} id={`stress-${r.entity_id}`} style={pick === r.entity_id ? { background: "var(--hover, rgba(0,0,0,0.06))" } : undefined}>
                <td>{r.rank}</td>
                <td><Flag id={r.entity_id} /> <Link href={`/entity/${r.entity_id}#stress`}>{r.name}</Link></td>
                <td><b style={{ color: stressColour(r.score) }}>{r.score.toFixed(1)}</b></td>
                <td>{r.week_change > 0 ? "+" : ""}{r.week_change.toFixed(1)}</td>
                {d.parts.map((p) => (
                  <td key={p.id} title={`${r.parts[p.id]?.score ?? 0} of 10`} style={{ color: r.jumping.includes(p.id) ? "#c92a2a" : undefined }}>
                    {partValue(p.id, r.parts[p.id]?.value ?? null)}{r.jumping.includes(p.id) ? " ↑" : ""}</td>
                ))}
                <td>{r.together && <span className="stress-flag" style={{ marginLeft: 0 }}>{r.jumping.length}</span>} {r.jumping.map((j) => d.parts.find((p) => p.id === j)?.name.toLowerCase()).join(", ")}</td>
              </tr>))}</tbody>
          </table>
        </div>
        <WeightsCheck what="countries" missing="zero" parts={d.parts.map((p) => ({ id: p.id, name: p.name, weight: p.weight }))}
          rows={d.countries.map((r) => ({ id: r.entity_id, name: r.name, href: `/entity/${r.entity_id}`,
            parts: Object.fromEntries(d.parts.map((p) => [p.id, r.parts[p.id]?.score ?? null])) }))} />
      </>}
    </div>
  );
}

export default function Page() {
  return <Suspense><StressPage /></Suspense>;
}
