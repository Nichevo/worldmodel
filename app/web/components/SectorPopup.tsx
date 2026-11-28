"use client";

import type { EChartsOption } from "echarts";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import EChart from "@/components/EChart";
import { api, type Indicator, type SectorMapPopup } from "@/lib/api";
import { cssVar, seriesColor } from "@/lib/colors";
import { compact } from "@/lib/format";
import { amount, money } from "@/lib/sectors";

// A country popup's extra part for a sector figure: the sector's world price over the years
// (line) with the country's own volume under it (bars: tonnes of the stage it trades most,
// else US dollars; production for a production figure), its biggest buyers, and links on.
const cache = new Map<string, Promise<SectorMapPopup>>();
function load(indicator: string, entity: string): Promise<SectorMapPopup> {
  const key = `${indicator}|${entity}`;
  if (!cache.has(key)) {
    const p = api.sectorPopup(indicator, entity);
    p.catch(() => cache.delete(key));
    cache.set(key, p);
  }
  return cache.get(key)!;
}

export default function SectorPopup({ indicator, entity, small = false }: { indicator: Indicator; entity: string; small?: boolean }) {
  const [d, setD] = useState<SectorMapPopup | null>(null);
  useEffect(() => {
    let live = true;
    setD(null);
    load(indicator.indicator_id, entity).then((x) => live && setD(x)).catch(() => {});
    return () => { live = false; };
  }, [indicator.indicator_id, entity]);
  const m = indicator.sector?.measure ?? "x";
  // The bars: production for a production figure, else tonnes of the side shown (exports unless imports), else US dollars.
  const side = m === "m" ? "m" : "x";
  const bars = !d ? null
    : m === "p" && d.series.p.length ? { pts: d.series.p, unit: d.production_unit ?? "tonnes", label: `Production (${(d.production_of ?? "").toLowerCase()})` }
    : d.series[`${side}q`].length ? { pts: d.series[`${side}q`], unit: "tonnes", label: `${side === "m" ? "Imports" : "Exports"}, tonnes (${d.tonnes_of.toLowerCase()})` }
    : d.series[side].length ? { pts: d.series[side], unit: "US dollars", label: `${side === "m" ? "Imports" : "Exports"}, US$` } : null;
  const option = useCallback((): EChartsOption => {
    const price = d?.price;
    const muted = cssVar("--muted");
    const ax = { axisLabel: { color: muted, fontSize: 9, formatter: (v: number) => compact(v) }, splitLine: { show: false } };
    return {
      animation: false,
      grid: { left: 2, right: 2, top: 14, bottom: 2, containLabel: true },
      xAxis: { type: "category", data: [...new Set([...(bars?.pts ?? []).map((p) => p[0]), ...(price?.points ?? []).map((p) => p[0])])].sort()
        .filter((y) => !bars || y >= bars.pts[0]?.[0] - 1).map(String), axisLabel: { color: muted, fontSize: 9 } },
      yAxis: [{ type: "value", ...ax }, { type: "value", ...ax, show: !!price }],
      tooltip: { trigger: "axis", confine: true, valueFormatter: (v) => (typeof v === "number" ? compact(v) : String(v)) },
      series: [
        ...(bars ? [{ type: "bar" as const, name: bars.label, data: bars.pts.map((p) => [String(p[0]), p[1]]), itemStyle: { color: seriesColor(0), opacity: 0.55 } }] : []),
        ...(price ? [{ type: "line" as const, name: `${price.name} (${price.unit})`, yAxisIndex: 1, showSymbol: false,
          data: price.points.map((p) => [String(p[0]), p[1]]), lineStyle: { width: 2 }, color: seriesColor(1) }] : []),
      ],
    };
  }, [d, bars]);
  if (!d) return null;
  const last = bars?.pts[bars.pts.length - 1];
  const buyers = (m === "m" ? d.partners.sellers : d.partners.buyers) ?? [];
  return (
    <div className="sector-popup small">
      {(bars || d.price) && (
        <>
          <EChart option={option} height={small ? 90 : 120} label={`${d.label}: ${d.name}'s volume and the world price`} />
          <div className="popup-legend muted">
            {bars && <span><i style={{ background: "var(--series-1)", opacity: 0.55 }} />{bars.label}{last ? `: ${amount(last[1], bars.unit)} in ${last[0]}` : ""}</span>}
            {d.price && <span><i style={{ background: "var(--series-2)" }} />{d.price.name}, yearly average</span>}
          </div>
        </>
      )}
      {buyers.length > 0 && (
        <div className="muted">{m === "m" ? "Biggest sellers to it" : "Biggest buyers"} ({buyers[0].year}): {buyers.map((b) => `${b.name} ${money(b.value).replace("US$ ", "$")}`).join(", ")}</div>
      )}
      <div className="sector-popup-links">
        {d.sector && <Link href={`/sectors/${d.sector}?country=${entity}`}>Sector page</Link>}
        <Link href={`/sectors?tab=country&country=${entity}`}>{d.name} by sector</Link>
      </div>
    </div>
  );
}
