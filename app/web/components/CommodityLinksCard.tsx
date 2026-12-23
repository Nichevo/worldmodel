"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import type * as echarts from "echarts";
import EChart from "@/components/EChart";
import Grid from "@/components/Grid";
import Help from "@/components/Help";
import { api, type CommodityLinks } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { px, xLabel } from "@/lib/period";

// Currency and commodities on a country page: the country's own commodity export price index
// (what it sells, weighted by BACI trade, priced by the World Bank Pink Sheet; ANZ's own index for
// New Zealand), in US dollars and its own money; its commodity terms of trade; and its currency
// set against the price of something it sells that it has followed most closely.

type Line = { name: string; points: [string, number][]; dashed?: boolean };

function lineOption(lines: Line[]): echarts.EChartsOption {
  return {
    grid: { left: 44, right: 12, top: 30, bottom: 28 },
    legend: { top: 0, textStyle: { color: cssVar("--ink-2") } },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? v.toFixed(1) : String(v)),
      axisPointer: { label: { formatter: (p) => xLabel(Number(p.value)) } } },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", axisLabel: { color: cssVar("--muted"), formatter: (v: number) => String(Math.floor(v)) },
      splitLine: { show: false } },
    yAxis: { type: "value", scale: true, axisLabel: { color: cssVar("--muted") }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
    series: lines.map((l, i) => ({
      type: "line", name: l.name, showSymbol: false, data: l.points.map(([p, v]) => [px(p), v]),
      lineStyle: { width: 2, type: l.dashed ? "dashed" : "solid", color: cssVar(`--series-${i + 1}`) },
      itemStyle: { color: cssVar(`--series-${i + 1}`) },
    })),
  };
}

const pct = (v: number | null) => (v == null ? "–" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}%`);

function change(points: [string, number][], back = 12): number | null {
  if (points.length <= back) return null;
  const a = points[points.length - 1 - back][1], b = points[points.length - 1][1];
  return a ? 100 * (b / a - 1) : null;
}

export default function CommodityLinksCard({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<CommodityLinks | null>(null);
  const [own, setOwn] = useState(true);
  useEffect(() => {
    let live = true;
    setD(null);
    api.economyLinks(entity).then((x) => live && setD(x)).catch(() => live && setD(null));
    return () => { live = false; };
  }, [entity]);
  const ex = d?.exports;
  const useLocal = own && !!ex?.local.length;
  const idxLines: Line[] = d && ex?.usd.length ? [
    { name: `Export prices${useLocal ? ` (${d.currency})` : " (US$)"}`, points: useLocal ? ex.local : ex.usd },
    ...(d.imports.usd.length ? [{ name: `Import prices${useLocal && d.imports.local.length ? ` (${d.currency})` : " (US$)"}`,
      points: useLocal && d.imports.local.length ? d.imports.local : d.imports.usd, dashed: true }] : []),
    ...(d.terms.length ? [{ name: "Terms of trade", points: d.terms }] : []),
  ] : [];
  const tieLines: Line[] = d?.tie?.currency_line && d.tie.price_line ? [
    { name: `${d.currency_name ?? d.currency} in US$`, points: d.tie.currency_line },
    { name: d.tie.name.replace(/,.*$/, ""), points: d.tie.price_line, dashed: true },
  ] : [];
  const idxOption = useCallback(() => lineOption(idxLines), [JSON.stringify(idxLines)]); // eslint-disable-line react-hooks/exhaustive-deps
  const tieOption = useCallback(() => lineOption(tieLines), [JSON.stringify(tieLines)]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d || (!idxLines.length && !tieLines.length)) return null;
  const bought = d.imports.covers;
  const headline = ex?.usd.length ? `${name}'s commodity export prices: ${pct(change(useLocal ? ex.local : ex.usd))} on a year${useLocal ? ` in ${d.currency}` : " in US$"}`
    : `${name}: currency and commodities`;
  return (
    <div className="card" id="commodity-links">
      <div className="card-head"><h3>{headline} <Help note="commodity_links" /></h3>
        <span className="small"><Link href="/currencies">Every currency</Link></span></div>
      {idxLines.length > 0 && ex && (
        <>
          {ex.local.length > 0 && (
            <div className="seg small" role="tablist">
              <button role="tab" aria-selected={own} className={own ? "on" : ""} onClick={() => setOwn(true)}>In {d.currency}</button>
              <button role="tab" aria-selected={!own} className={!own ? "on" : ""} onClick={() => setOwn(false)}>In US$</button>
            </div>)}
          <EChart option={idxOption} height={220} label={`Commodity export price index, ${name}`} />
          <Grid className="two">
            <div>
              <h4 style={{ margin: "4px 0" }}>What it sells{ex.year ? `, ${ex.year}` : ""}</h4>
              <table className="small sx-table"><thead><tr><th>Price</th><th className="c">Weight</th><th className="c">Price, year</th></tr></thead>
                <tbody>{ex.basket.map((b) => (
                  <tr key={b.price_id}><td><Link href={`/sectors?tab=prices&ids=${b.price_id}`}>{b.name}</Link></td>
                    <td className="c">{b.share.toFixed(0)}%</td><td className="c">{pct(b.year)}</td></tr>))}</tbody></table>
            </div>
            {d.imports.basket.length > 0 && (
              <div>
                <h4 style={{ margin: "4px 0" }}>What it buys{d.imports.year ? `, ${d.imports.year}` : ""}</h4>
                <table className="small sx-table"><thead><tr><th>Price</th><th className="c">Weight</th><th className="c">Price, year</th></tr></thead>
                  <tbody>{d.imports.basket.slice(0, 6).map((b) => (
                    <tr key={b.price_id}><td><Link href={`/sectors?tab=prices&ids=${b.price_id}`}>{b.name}</Link></td>
                      <td className="c">{b.share.toFixed(0)}%</td><td className="c">{pct(b.year)}</td></tr>))}</tbody></table>
                {!d.imports.usd.length && bought != null && <p className="caption">These goods are only {bought.toFixed(0)}% of what {name} buys abroad,
                  too few for an import price index or terms of trade.</p>}
              </div>)}
          </Grid>
          <p className="caption">{ex.source
            ? <>{ex.source}, 100 = five years ago. The weights are what {name} sold abroad of each in the latest CEPII BACI year</>
            : <>The app&apos;s own index: each month&apos;s World Bank Pink Sheet prices weighted by what {name} sold abroad of each
              in the latest CEPII BACI year</>}{ex.covers ? ` (these goods are ${ex.covers.toFixed(0)}% of its goods exports)` : ""}{ex.source ? "." : "; 100 = five years ago."}
            {d.terms.length > 0 && " Imports the same way; terms of trade is export prices over import prices."}</p>
        </>
      )}
      {!d.tie && d.currency && d.currency !== "USD" && (
        <p className="small ink-2">Over the last five years the {d.currency_name ?? d.currency} has not closely followed the price of any one of the main goods {name} sells.</p>)}
      {tieLines.length > 0 && d.tie && (
        <>
          <h4 style={{ margin: "8px 0 4px" }}>{d.currency_name ?? d.currency} and {d.tie.name.replace(/,.*$/, "").toLowerCase()}</h4>
          <EChart option={tieOption} height={200} label={`${d.currency} against ${d.tie.name}`} />
          <p className="caption">Both 100 five years ago. Over {d.tie.months} months their monthly changes moved together with a correlation of {d.tie.r.toFixed(2)},
            the highest of the main goods {name} sells. The dollar&apos;s own moves, which lift most currencies and prices together, are taken out.</p>
        </>
      )}
    </div>
  );
}
