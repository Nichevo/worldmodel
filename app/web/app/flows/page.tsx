"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import CountryChoice from "@/components/CountryChoice";
import { CardGuard, Cards } from "@/components/Grid";
import FlowMap from "@/components/maps/FlowMap";
import { big, mapx, type FlowKind, type Flows } from "@/lib/mapextra";

// Flows (Explore > Flows): who sends people, goods, arms and money where. Pick a country and a kind; arcs run
// to or from it, wider for bigger flows. All from figures the app already holds (lib/mapextra, api flows.py).
export default function FlowsPage() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><FlowsView /></Suspense>;
}

function FlowsView() {
  const params = useSearchParams();
  const router = useRouter();
  const kind = params.get("kind") ?? "migrants";
  const entity = params.get("e") ?? "NZL";
  const direction = (params.get("dir") ?? "in") as "in" | "out";
  const top = Number(params.get("top") ?? 15);
  const yearP = params.get("year");
  const [kinds, setKinds] = useState<FlowKind[]>([]);
  const [d, setD] = useState<Flows | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const set = (patch: Record<string, string | number | null>) => {
    const q = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(patch)) { if (v == null) q.delete(k); else q.set(k, String(v)); }
    router.replace(`/flows?${q}`);
  };
  useEffect(() => { mapx.kinds().then((r) => setKinds(r.kinds)).catch(() => undefined); }, []);
  useEffect(() => {
    setErr(null);
    mapx.flows({ kind, entity, direction, top, year: yearP ? Number(yearP) : undefined }).then(setD).catch((e) => setErr(String(e.message || e)));
  }, [kind, entity, direction, top, yearP]);
  const k = kinds.find((x) => x.id === kind);
  return (
    <Cards>
      <div className="title-row">
        <h1>Flows</h1>
        <span className="muted small">who sends people, goods and arms where</span>
      </div>
      <div className="row wrap" style={{ gap: 10, marginBottom: 10 }}>
        <label className="small">Kind <select value={kind} onChange={(e) => set({ kind: e.target.value, year: null })}>
          {(kinds.length ? kinds : [{ id: "migrants", name: "Migrants" } as FlowKind]).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        <CountryChoice value={entity} onChange={(id) => set({ e: id, year: null })} />
        <div className="seg" role="group" aria-label="Direction">
          {(["in", "out"] as const).map((v) => <button key={v} className={direction === v ? "on" : ""} aria-pressed={direction === v}
            onClick={() => set({ dir: v, year: null })}>{v === "in" ? "Coming in" : "Going out"}</button>)}
        </div>
        <label className="small">Top <input type="range" min={5} max={50} step={5} value={top} onChange={(e) => set({ top: e.target.value })} /> {top}</label>
        {d && d.years.length > 1 && <label className="small">Year <select value={d.year ?? ""} onChange={(e) => set({ year: e.target.value })}>
          {[...d.years].reverse().map((y) => <option key={y} value={y}>{kind === "arms" ? `${y - 4}–${y}` : y}</option>)}</select></label>}
      </div>
      {err && <p className="error">{err}</p>}
      <div className="grid-2" style={{ display: "grid", gridTemplateColumns: "minmax(0, 2.2fr) minmax(260px, 1fr)", gap: 12 }}>
        <CardGuard><FlowMap data={d} onPick={(id) => set({ e: id, year: null })} /></CardGuard>
        <div className="card" style={{ marginTop: 0 }}>
          {!d ? <p className="muted">Loading…</p> : <>
            <h3 style={{ marginTop: 0 }}>{k ? k[direction] : d.title}: {d.name}</h3>
            <p className="small muted">{d.source}{d.year ? `, ${kind === "arms" ? `${d.year - 4}–${d.year}` : d.year}` : ""}
              {d.total ? ` · ${big(d.total, d.unit)} in all, ${d.partners} countries` : ""}</p>
            {!d.items.length ? <p className="muted small">No figures for {d.name} of this kind{kind === "nz_trade" ? " (New Zealand only)" : kind === "power" ? " (Europe only)" : ""}.</p> : (
              <table className="summary-table small">
                <thead><tr><th>{direction === "in" ? "From" : "To"}</th><th className="num">{d.unit}</th><th className="num">Share</th></tr></thead>
                <tbody>{d.items.map((i) => (
                  <tr key={i.entity_id}><td><button className="link" onClick={() => set({ e: i.entity_id, year: null })}>{i.name}</button></td>
                    <td className="num">{big(i.value)}</td><td className="num">{i.share != null ? `${(i.share * 100).toFixed(1)}%` : ""}</td></tr>))}</tbody>
              </table>)}
            <p className="caption">Click a country (on the map or here) to put it in the middle. <Link href={`/entity/${entity}`}>{d.name}&apos;s page</Link></p>
          </>}
        </div>
      </div>
      <p className="caption">Arcs are drawn between capitals (or the middle of a country), wider for bigger flows. Migrants are people living in a country by where they were born (UN, every five years); refugees by the country they fled (UNHCR); arms are SIPRI&apos;s trend-indicator values delivered over five years (what the weapons can do, not their price); sanctions count people and firms listed. Goods trade is each country&apos;s biggest partners (CEPII BACI); New Zealand&apos;s own figures by partner are a kind of their own, and newer.</p>
    </Cards>
  );
}
