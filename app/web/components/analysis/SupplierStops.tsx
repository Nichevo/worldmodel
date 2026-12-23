"use client";

// Sectors > If a supplier stops: pick a seller and a product stage; who leans on it most (share of each
// buyer's imports of that stage from it) and who else sells the stage, with the gap the rest would need to fill.

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import CountryChoice from "@/components/CountryChoice";
import EChart from "@/components/EChart";
import Grid from "@/components/Grid";
import { analysis, type Stage, type Supplier } from "@/lib/analysis";
import { api } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { compact } from "@/lib/format";

export default function SupplierStops({ who, stage, set }: { who: string; stage: string; set: (who: string, stage: string) => void }) {
  const [stages, setStages] = useState<Stage[] | null>(null);
  const [got, setGot] = useState<Supplier | null>(null);
  const [year, setYear] = useState<number | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { analysis.stages().then((s) => setStages(s.stages)).catch(() => setStages([])); }, []);
  const pick = stage || stages?.[0]?.id || "";
  useEffect(() => {
    if (!pick) return;
    setError(null);
    analysis.supplier(who, pick, year).then(setGot).catch((e) => { setGot(null); setError(String(e.message || e)); });
  }, [who, pick, year]);
  const nameMap = useNames();
  const names = (id: string) => nameMap.get(id) ?? id;

  const bars = (rows: { entity_id: string; share: number | null }[], col: string, title: string) => (): EChartsOption => {
    const r = [...rows].filter((x) => x.share !== null).slice(0, 12).reverse();
    return {
      title: { text: title, textStyle: { fontSize: 13, color: cssVar("--ink") } },
      grid: { left: 120, right: 50, top: 30, bottom: 10 },
      xAxis: { type: "value", max: 100, axisLabel: { formatter: "{value}%" } },
      yAxis: { type: "category", data: r.map((x) => names(x.entity_id)) },
      series: [{ type: "bar", data: r.map((x) => Math.round((x.share ?? 0) * 1000) / 10), itemStyle: { color: col },
        label: { show: true, position: "right", formatter: "{c}%", color: cssVar("--ink-2") } }],
      tooltip: { trigger: "axis" },
    } as EChartsOption;
  };
  const reliant = useMemo(() => bars(got?.most_reliant ?? [], cssVar("--div-neg-3"), "Who leans on it most (share of their imports)"), [got, nameMap]); // eslint-disable-line react-hooks/exhaustive-deps
  const others = useMemo(() => bars(got?.others ?? [], cssVar("--series-2"), "Who else sells it (share of world exports)"), [got, nameMap]); // eslint-disable-line react-hooks/exhaustive-deps

  const bySector = useMemo(() => {
    const m = new Map<string, Stage[]>();
    for (const s of stages ?? []) m.set(s.sector_name, [...(m.get(s.sector_name) ?? []), s]);
    return [...m.entries()];
  }, [stages]);

  if (stages && !stages.length) return <p className="muted">No trade by route stored yet. A refresh reads BACI (who sells each product to whom).</p>;
  const pct = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${Math.round(v * 1000) / 10}%`);

  return (
    <Grid>
      <div className="controls">
        <CountryChoice label="If this seller stops" value={who} onChange={(id) => set(id, pick)} />
        <label>selling{" "}
          <select value={pick} onChange={(e) => set(who, e.target.value)}>
            {bySector.map(([sec, list]) => (
              <optgroup key={sec} label={sec}>{list.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</optgroup>
            ))}
          </select>
        </label>
        {got && got.years.length > 1 && (
          <label>Year{" "}
            <select value={got.year ?? ""} onChange={(e) => setYear(Number(e.target.value))}>
              {[...got.years].reverse().map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
          </label>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {got?.note && <p className="muted">{got.note}</p>}
      {got && !got.note && (
        <div className="card">
          <h3>If {got.supplier_name} stopped selling {got.stage_name.toLowerCase()} <span className="small ink-2">· {got.year}</span></h3>
          <p>
            {got.supplier_name} sold <b>{compact(got.total ?? 0)} US$</b> of it, <b>{pct(got.share_of_world)}</b> of world exports.
            {got.rest_vs_them !== null && got.rest_vs_them !== undefined && <> Everyone else together sells <b>{got.rest_vs_them.toFixed(1)}×</b> as much,
              so to cover the gap the rest would need to sell <b>{pct(got.rest_vs_them ? 1 / got.rest_vs_them : null)}</b> more.</>}
          </p>
          <div className="two-col">
            <EChart option={reliant} height={340} label={`Who leans on ${got.supplier_name} for ${got.stage_name}`} />
            <EChart option={others} height={340} label={`Who else sells ${got.stage_name}`} />
          </div>
          <table className="small">
            <thead><tr><th>Biggest buyers from {got.supplier_name}</th><th className="num">Bought</th><th className="num">Share of their imports</th></tr></thead>
            <tbody>
              {got.buyers.map((b) => (
                <tr key={b.entity_id}><td><Link href={`/entity/${b.entity_id}`}>{names(b.entity_id)}</Link></td>
                  <td className="num">{compact(b.value)} US$</td><td className="num">{pct(b.share)}</td></tr>
              ))}
            </tbody>
          </table>
          <p className="caption">
            From BACI trade by route ({got.sector_name}: {got.stage_name}). Shares are of each buyer&apos;s imports of this
            stage from every seller in the same year. It does not count stocks, other stages the buyer could use, or
            how fast the others could sell more.
          </p>
        </div>
      )}
    </Grid>
  );
}

function useNames() {
  const [m, setM] = useState<Map<string, string>>(new Map());
  useEffect(() => {
    api.entities().then((l) => setM(new Map(l.map((e) => [e.entity_id, e.short_name])))).catch(() => undefined);
  }, []);
  return m;
}
