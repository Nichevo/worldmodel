"use client";

import type { EChartsOption } from "echarts";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import EChart from "@/components/EChart";
import { api, type PriceDrill as Drill, type PriceGap } from "@/lib/api";
import { cssVar, seriesColor } from "@/lib/colors";
import { priceUnit, priceValue } from "@/lib/prices";
import { mapIndicatorHref } from "@/lib/workspace";

// The fold-out under a price row on the Sectors overview: the same thing priced in different
// places (ten years, one line each, and a sentence on the gap now and usually), and what each
// seller gets per tonne from the trade data, with links on to the full chart, sector and map.

const cache = new Map<string, Promise<Drill>>();
function load(id: string): Promise<Drill> {
  if (!cache.has(id)) {
    const p = api.sectorPriceDrill(id);
    p.catch(() => cache.delete(id));
    cache.set(id, p);
  }
  return cache.get(id)!;
}

const month = (ym: string) => new Date(+ym.slice(0, 4), +ym.slice(5, 7) - 1, 1).toLocaleString("en", { month: "short", year: "numeric" });
const times = (r: number) => (r >= 10 ? r.toFixed(0) : r.toFixed(1)).replace(/\.0$/, "");

const moved = (v: number) => (Math.abs(v) < 0.5 ? "about unchanged" : `${v > 0 ? "up" : "down"} ${Math.abs(v)}%`);

function gapText(g: PriceGap): string {
  if (g.mode === "ratio") {
    const now = g.now >= 1 ? `${times(g.now)} times` : `${Math.round(100 * g.now)}% of`;
    const usual = g.usual >= 1 ? `${times(g.usual)} times` : `${Math.round(100 * g.usual)}% of`;
    return `${g.place} is ${now} the ${g.other} price; over ten years it was usually ${usual}.`;
  }
  const u = priceUnit(g.unit);
  const amt = (v: number) => (u.startsWith("$/") ? `$${priceValue(Math.abs(v))} a ${u.slice(2)}`
    : u === "index" ? `${priceValue(Math.abs(v))} points` : `${priceValue(Math.abs(v))} ${g.unit}`);
  const side = (v: number) => (Math.abs(v) < 1e-9 ? "the same as" : `${amt(v)} ${v > 0 ? "above" : "below"}`);
  return `${g.place} is ${side(g.now)} ${g.other}; over ten years it was usually ${side(g.usual)}.`;
}

export default function PriceDrill({ id, color, openPrices }: { id: string; color: string; openPrices: (ids: string[]) => void }) {
  const [d, setD] = useState<Drill | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"places" | "sellers" | null>(null);
  useEffect(() => {
    let live = true;
    setD(null); setError(null);
    load(id).then((x) => live && setD(x)).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [id]);
  const lines = d?.local?.lines ?? [];
  const option = useCallback((): EChartsOption => {
    const muted = cssVar("--muted");
    const months = [...new Set(lines.flatMap((l) => l.points.map((p) => p[0])))].sort();
    return {
      animation: false,
      grid: { left: 4, right: 8, top: 26, bottom: 4, containLabel: true },
      legend: { top: 0, left: 0, itemWidth: 14, itemHeight: 3, textStyle: { color: muted, fontSize: 11 } },
      xAxis: { type: "category", data: months, axisLabel: { color: muted, fontSize: 10, interval: (_i: number, v: string) => v.endsWith("-01"), formatter: (v: string) => v.slice(0, 4) },
        axisTick: { show: false } },
      yAxis: { type: "value", scale: true, axisLabel: { color: muted, fontSize: 10, formatter: (v: number) => priceValue(v) },
        splitLine: { lineStyle: { color: cssVar("--grid") } } },
      tooltip: { trigger: "axis", confine: true, valueFormatter: (v) => (typeof v === "number" ? priceValue(v) : String(v)) },
      series: lines.map((l, i) => ({ type: "line" as const, name: l.place, showSymbol: false, lineStyle: { width: 1.8 },
        color: seriesColor(i), data: l.points.map((p) => [p[0], p[1]]) })),
    };
  }, [lines]);
  if (error) return <div className="sx-drill small error">{error}</div>;
  if (!d) return <div className="sx-drill small muted">Loading…</div>;
  const shown = tab ?? (d.local ? "places" : "sellers");
  const s = d.sellers;
  const max = s ? Math.max(...s.rows.map((r) => r.value), s.world) : 1;
  const gap = d.local?.gap;
  return (
    <div className="sx-drill small" style={{ ["--sg" as string]: color }}>
      {d.local && s && (
        <div className="seg sx-drill-tabs" role="group" aria-label="Show">
          <button className={shown === "places" ? "on" : ""} aria-pressed={shown === "places"} onClick={() => setTab("places")}>Different places</button>
          <button className={shown === "sellers" ? "on" : ""} aria-pressed={shown === "sellers"} onClick={() => setTab("sellers")}>What each seller gets</button>
        </div>
      )}
      {shown === "places" && d.local && (
        <>
          <b>{d.local.name}</b>
          <span className="muted"> · {priceUnit(lines[0].unit)}, last ten years</span>
          <EChart option={option} height={170} label={`${d.local.name} in ${lines.map((l) => l.place).join(", ")}, monthly`} />
          {gap?.mode === "places" && gap.rows.map((g) => <p key={g.other} className="sx-gap">{gapText(g)} <span className="muted">({month(g.date)})</span></p>)}
          {gap?.mode === "currency" && (
            <p className="sx-gap">On a year to {month(gap.date)}: {moved(gap.nzd_y1)} in NZ dollars, {moved(gap.world_y1)} in world prices.{" "}
              {Math.abs(gap.nzd_y1 - gap.world_y1) >= 0.5
                ? `The exchange rate ${gap.nzd_y1 > gap.world_y1 ? "added" : "took off"} about ${Math.max(1, Math.round(Math.abs(gap.nzd_y1 - gap.world_y1)))} percentage point${Math.round(Math.abs(gap.nzd_y1 - gap.world_y1)) > 1 ? "s" : ""}.`
                : "The exchange rate made little difference."}</p>
          )}
        </>
      )}
      {shown === "sellers" && s && (
        <>
          <b>What each seller gets</b>
          <span className="muted"> · {s.stage_name.toLowerCase()}, export value per tonne, {s.year}</span>
          <div className="sx-sellers">
            {s.rows.map((r) => (
              <div key={r.entity_id} className={r.entity_id === "NZL" ? "nz" : undefined}>
                <span className="nm">{r.name}</span>
                <span className="track"><span style={{ width: `${(100 * r.value) / max}%` }} /><i style={{ left: `${(100 * s.world) / max}%` }} /></span>
                <span className="v">${priceValue(r.value)}</span>
              </div>
            ))}
          </div>
          <p className="muted">Line: world average ${priceValue(s.world)} a tonne ({s.sellers} sellers). The biggest sellers by value
            {s.rows.some((r) => r.entity_id === "NZL") ? ", and New Zealand" : ""}. Dearer often means better grades or nearer buyers, not only a better price.</p>
        </>
      )}
      {!d.local && !s && <p className="muted">No local prices or trade by tonne for this one.</p>}
      <div className="sx-drill-links">
        <button className="link" onClick={() => openPrices([id, ...lines.map((l) => l.id).filter((x) => x !== id)])}>Commodity prices tab</button>
        {s && <Link href={`/sectors/${s.sector}`}>Sector page</Link>}
        {s && <Link href={mapIndicatorHref(s.map)}>Map: price per tonne</Link>}
      </div>
    </div>
  );
}
