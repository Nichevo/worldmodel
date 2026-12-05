"use client";

import type { EChartsOption } from "echarts";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import EChart from "@/components/EChart";
import { api, type PerTonne, type PriceDrill as Drill, type PriceGap } from "@/lib/api";
import { cssVar, seriesColor } from "@/lib/colors";
import { priceUnit, priceValue } from "@/lib/prices";
import { money } from "@/lib/sectors";
import { mapIndicatorHref } from "@/lib/workspace";

// The fold-out under a price row on the Sectors overview: the same thing priced in different
// places (ten years, one line each, and a sentence on the gap now and usually), and what each
// seller gets and each buyer pays per tonne from the trade data (any year, with the world
// average as a bar of its own), with links on to the full chart, sector and map.

const cache = new Map<string, Promise<Drill>>();
function load(id: string, year?: number): Promise<Drill> {
  const key = `${id}|${year ?? ""}`;
  if (!cache.has(key)) {
    const p = api.sectorPriceDrill(id, year);
    p.catch(() => cache.delete(key));
    cache.set(key, p);
  }
  return cache.get(key)!;
}

const SIDE = {
  x: { title: "What each seller gets", what: "export value per tonne", who: "sellers", by: "The biggest sellers by value",
    why: "Dearer often means better grades or nearer buyers, not only a better price.", map: "Map: price per tonne" },
  m: { title: "What each buyer pays", what: "import value per tonne, with shipping", who: "buyers", by: "The biggest buyers by value",
    why: "Dearer often means better grades, longer voyages or small lots, not only a worse deal.", map: "Map: price paid per tonne" },
} as const;

const tonnesText = (t: number) => `${t >= 1e6 ? `${(t / 1e6).toFixed(1)} million` : t >= 1e4 ? Math.round(t / 1000) + " thousand" : Math.round(t).toLocaleString("en")} tonnes`;

// Why New Zealand's figure stands out: it is always listed, however little it trades, and small
// lots, special grades, re-exports and the long voyage push its value per tonne away from the rest.
function NzWhy({ s }: { s: PerTonne }) {
  const nz = s.rows.find((r) => r.entity_id === "NZL");
  if (!nz || !nz.tonnes) return null;
  const big = s.rows.filter((r) => r.entity_id !== "NZL").sort((a, b) => b.tonnes - a.tonnes)[0];
  const ratio = nz.value / s.world;
  if (ratio > 0.8 && ratio < 1.25) return null;
  const dear = ratio >= 1.25;
  const small = big && nz.tonnes < big.tonnes / 50;
  const reasons = s.side === "x"
    ? (dear ? [small ? "small lots (bags and packs rather than ship loads) cost more per tonne to sell" : null,
        "special or higher grades fetch more than the bulk product", "some of it is re-exported goods first bought from elsewhere"]
      : ["bulk or lower grades sell for less", "some may go to nearby buyers at contract prices"])
    : (dear ? ["the value includes shipping and insurance, and New Zealand is a long voyage from most sellers",
        small ? "it buys in smaller lots than the big importers" : null, "it may buy more special or higher grades"]
      : ["bulk contracts or lower grades", "nearby sellers"]);
  return (
    <p className="sx-nzwhy small">
      <b>Why New Zealand is {dear ? `${times(ratio)} times` : `${Math.round(100 * ratio)}% of`} the world average:</b>{" "}
      it {s.side === "x" ? "sold" : "bought"} {tonnesText(nz.tonnes)} (worth {money(nz.trade)})
      {big ? `, against ${tonnesText(big.tonnes)} for ${big.name}` : ""}. Likely reasons: {reasons.filter(Boolean).join("; ")}.
      {small ? " With amounts this small, a few odd shipments can move the figure a lot, so read it as a rough guide." : ""}
    </p>
  );
}

function PerTonneBars({ s, year, setYear }: { s: PerTonne; year: number | undefined; setYear: (y: number | undefined) => void }) {
  const t = SIDE[s.side];
  const rows = [...s.rows.map((r) => ({ ...r, world: false })),
    { entity_id: "_world", name: "World average", value: s.world, trade: 0, tonnes: 0, world: true }].sort((a, b) => b.value - a.value);
  const max = Math.max(...rows.map((r) => r.value));
  const first = s.years[0], last = s.years[s.years.length - 1];
  return (
    <>
      <b>{t.title}</b>
      <span className="muted"> · {s.stage_name.toLowerCase()}, {t.what}, {s.year}</span>
      {s.years.length > 1 ? (
        <label className="sx-year">
          <input type="range" min={first} max={last} step={1} value={s.year} aria-label="Year"
            onChange={(e) => { const y = +e.target.value; setYear(y === last ? undefined : y); }} />
          <b>{s.year}</b>
          {year ? <button className="link" onClick={() => setYear(undefined)}>Latest</button> : null}
        </label>
      ) : null}
      <div className="sx-sellers">
        {rows.map((r) => (
          <div key={r.entity_id} className={r.world ? "world" : r.entity_id === "NZL" ? "nz" : undefined}>
            <span className="nm">{r.name}</span>
            <span className="track"><span style={{ width: `${(100 * r.value) / max}%` }} /><i style={{ left: `${(100 * s.world) / max}%` }} /></span>
            <span className="v" title={r.world ? undefined : `${tonnesText(r.tonnes)}, worth ${money(r.trade)}`}>${priceValue(r.value)}</span>
          </div>
        ))}
      </div>
      <p className="muted">World average: all {s.count} {t.who}' value over all their tonnes (the grey bar and the dotted line). {t.by}
        {s.rows.some((r) => r.entity_id === "NZL") ? ", and New Zealand" : ""}. {t.why}</p>
      <NzWhy s={s} />
    </>
  );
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
  const [tab, setTab] = useState<"places" | "sellers" | "buyers" | null>(null);
  const [year, setYear] = useState<number | undefined>(undefined);
  useEffect(() => { setYear(undefined); setD(null); }, [id]);
  useEffect(() => {
    let live = true;
    setError(null);
    load(id, year).then((x) => live && setD(x)).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [id, year]);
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
  const s = d.sellers;
  const b = d.buyers ?? null;
  const tabs = ([["places", "Different places", !!d.local], ["sellers", "What each seller gets", !!s], ["buyers", "What each buyer pays", !!b]] as const)
    .filter((x) => x[2]);
  const shown = tab && tabs.some((x) => x[0] === tab) ? tab : tabs[0]?.[0];
  const side = shown === "buyers" ? b : s;
  const gap = d.local?.gap;
  return (
    <div className="sx-drill small" style={{ ["--sg" as string]: color }}>
      {tabs.length > 1 && (
        <div className="seg sx-drill-tabs" role="group" aria-label="Show">
          {tabs.map(([k, label]) => <button key={k} className={shown === k ? "on" : ""} aria-pressed={shown === k} onClick={() => setTab(k)}>{label}</button>)}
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
      {(shown === "sellers" || shown === "buyers") && side && <PerTonneBars s={side} year={year} setYear={setYear} />}
      {!d.local && !s && !b && <p className="muted">No local prices or trade by tonne for this one.</p>}
      <div className="sx-drill-links">
        <button className="link" onClick={() => openPrices([id, ...lines.map((l) => l.id).filter((x) => x !== id)])}>Commodity prices tab</button>
        {(s ?? b) && <Link href={`/sectors/${(s ?? b)!.sector}`}>Sector page</Link>}
        {side && <Link href={mapIndicatorHref(side.map)}>{SIDE[side.side].map}</Link>}
      </div>
    </div>
  );
}
