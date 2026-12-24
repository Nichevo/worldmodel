"use client";

// Sectors > Shipyards: who builds the world's ships (UNCTAD, yearly by country), who breaks them up,
// the monthly pulse of the yards (US, Europe, China), China's own yearly figures, and the big yards
// (each on the Shipyards map layer, with its hulls afloat counted from radar every month).
import Link from "next/link";
import type { EChartsOption } from "echarts";
import { useCallback, useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import { Guarded } from "@/components/Grid";
import { openAsk } from "@/lib/ai";
import { chrome } from "@/lib/charts";
import { cssVar } from "@/lib/colors";
import { gt, shipyardSector, type ShipyardSector, type YearTable } from "@/lib/shipyards";

const TOP = 6;
const OTHER = "#adb5bd";
const pct = (v: number | null | undefined, d = 1) => (v == null ? "–" : `${v.toFixed(d)}%`);

function BuiltChart({ t, label }: { t: YearTable; label: string }) {
  const top = t.rows.slice(0, TOP);
  const option = useCallback((): EChartsOption => {
    const base = chrome();
    const years = t.years.map(String);
    const other = years.map((y) => {
      const w = t.world[y];
      if (w == null) return null;
      const sum = top.reduce((a, r) => a + (r.years[y] ?? 0), 0);
      return Math.max(0, (w - sum) / 1e6);
    });
    return {
      ...base,
      grid: { left: 8, right: 16, top: 34, bottom: 8, containLabel: true },
      legend: { top: 0, left: 0, icon: "roundRect", itemWidth: 12, itemHeight: 8, textStyle: { color: cssVar("--ink-2") } },
      tooltip: { ...(base.tooltip as object), trigger: "axis", confine: true, valueFormatter: (v: unknown) => (v == null ? "–" : `${Number(v).toFixed(1)} m GT`) },
      xAxis: { type: "category", data: years, axisLabel: { color: cssVar("--muted") }, axisLine: { lineStyle: { color: cssVar("--axis") } }, axisTick: { show: false } },
      yAxis: { type: "value", name: "million gross tonnes", nameTextStyle: { color: cssVar("--muted") }, axisLabel: { color: cssVar("--muted") },
        splitLine: { lineStyle: { color: cssVar("--grid") } } },
      series: [
        ...top.map((r) => ({ type: "bar" as const, name: r.name, stack: "t", barMaxWidth: 28, itemStyle: { color: r.colour },
          data: years.map((y) => (r.years[y] == null ? null : r.years[y] / 1e6)) })),
        { type: "bar" as const, name: "Everyone else", stack: "t", barMaxWidth: 28, itemStyle: { color: OTHER }, data: other },
      ],
    };
  }, [t, top]);
  if (!t.years.length) return null;
  return <EChart option={option} height={280} label={label} />;
}

function Table({ t, what }: { t: YearTable; what: string }) {
  const rows = t.rows.slice(0, 12);
  return (
    <div className="table-scroll">
      <table className="small">
        <thead><tr><th>Country</th><th className="num">{what} {t.last}</th><th className="num">Share of the world</th><th className="num">Share in {t.last ? t.last - 5 : ""}</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td><i className="dot-sw" style={{ background: r.colour }} /> <Link href={`/entity/${r.id}`}>{r.name}</Link></td>
              <td className="num">{gt(r.last)}</td><td className="num">{pct(r.share)}</td><td className="num muted">{pct(r.five_before)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Monthly({ d }: { d: ShipyardSector }) {
  const shown = d.monthly.filter((m) => m.series.some((s) => s.points.length));
  const option = useCallback((m: ShipyardSector["monthly"][number]) => (): EChartsOption => {
    const base = chrome();
    return {
      ...base,
      grid: { left: 8, right: 16, top: 28, bottom: 8, containLabel: true },
      legend: { top: 0, left: 0, textStyle: { color: cssVar("--ink-2") } },
      tooltip: { ...(base.tooltip as object), trigger: "axis", confine: true },
      xAxis: { type: "category", axisLabel: { color: cssVar("--muted"), hideOverlap: true }, axisLine: { lineStyle: { color: cssVar("--axis") } } },
      yAxis: { type: "value", scale: true, axisLabel: { color: cssVar("--muted") }, splitLine: { lineStyle: { color: cssVar("--grid") } } },
      series: m.series.slice(0, 7).map((s) => ({ type: "line" as const, name: s.name, showSymbol: false, data: s.points,
        lineStyle: { width: s.id === "USA" || s.id === "eu" || s.id === "CHN" ? 2.2 : 1.2 } })),
    };
  }, []);
  if (!shown.length) return <p className="muted small">No monthly figures stored yet: a refresh reads them (Settings &gt; Shipyards).</p>;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: "1rem" }}>
      {shown.map((m) => (
        <div key={m.id}>
          <h4 style={{ margin: ".2rem 0" }}>{m.name}</h4>
          <EChart option={option(m)} height={200} label={`${m.name}, ${m.unit}`} />
          <p className="caption">{m.unit}</p>
        </div>
      ))}
    </div>
  );
}

export default function SectorShipyards() {
  const [d, setD] = useState<ShipyardSector | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { shipyardSector().then(setD).catch((e) => setError(String((e as Error).message || e))); }, []);
  const lead = useMemo(() => (d?.built.rows ?? []).slice(0, 3), [d]);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const b = d.built;
  const world = b.last ? b.world[String(b.last)] : null;
  const ask = () => openAsk({ title: "Who builds the world's ships", page: "/sectors?tab=shipyards",
    parts: [{ key: "data", kind: "data", label: "Ships built and broken up", text: [
      `World ships built ${b.last}: ${gt(world)}`,
      ...b.rows.slice(0, 12).map((r) => `${r.name}: ${gt(r.last)} (${pct(r.share)} of world; ${pct(r.five_before)} five years before)`),
      ...d.recycled.rows.slice(0, 8).map((r) => `Broken up in ${r.name}: ${gt(r.last)} (${pct(r.share)})`),
      ...d.china_miit.map((m) => `China (MIIT) ${m.year}: completed ${m.completed} m dwt, new orders ${m.ordered} m dwt, order book ${m.on_order} m dwt`),
    ].join("\n") }] });
  return (
    <Guarded>
      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="card-head">
          <h3>Ships built, by country</h3>
          <span className="chips-row small"><Link href="/?show=shipyards">Yards on the map</Link><Link href="/spotting?tab=shipyards">Watched yards</Link><CardAsk onAsk={ask} /></span>
        </div>
        {b.years.length ? (
          <>
            <p className="ink-2" style={{ marginTop: 0 }}>
              {gt(world)} of merchant ships were finished in {b.last}
              {lead.length ? <>: {lead.map((r, i) => <span key={r.id}>{i ? (i === lead.length - 1 ? " and " : ", ") : ""}<b style={{ color: r.colour }}>{r.name}</b> {pct(r.share, 0)}</span>)}</> : null}.
            </p>
            <BuiltChart t={b} label="Merchant ships built each year by country, million gross tonnes" />
            <Table t={b} what="Built" />
          </>
        ) : <p className="muted">No figures stored yet. A refresh reads them from UNCTAD (Settings &gt; Shipyards: Shipyard figures).</p>}
        <p className="caption">Gross tonnage of merchant ships of 100 GT and more completed in each country&apos;s yards (warships are not counted). UNCTADstat, from Clarksons Research.</p>
      </div>

      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="card-head"><h3>The yards month by month</h3></div>
        <Monthly d={d} />
        <p className="caption">United States: Federal Reserve industrial production for ship and boat building (FRED IPG3366S). Europe: Eurostat&apos;s production index for
          building ships and boats (published only for the EU, Germany, Spain, France, Italy, Lithuania and Türkiye). China: there is no free monthly ship figure outside
          China, so this is the growth of railway, ship and aircraft making together (statistics bureau monthly release). Japan&apos;s monthly yard figures stopped in 2025.</p>
      </div>

      <div className="card">
        <div className="card-head"><h3>China&apos;s own figures</h3></div>
        {d.china_miit.length ? (
          <table className="small">
            <thead><tr><th>Year</th><th className="num">Completed</th><th className="num">New orders</th><th className="num">Order book</th></tr></thead>
            <tbody>
              {d.china_miit.map((m) => (
                <tr key={m.year}>
                  <td>{m.url ? <a href={m.url} target="_blank" rel="noreferrer">{m.year}</a> : m.year}</td>
                  <td className="num">{m.completed} m <span className="muted">({pct(m.completed_share, 0)})</span></td>
                  <td className="num">{m.ordered} m <span className="muted">({pct(m.ordered_share, 0)})</span></td>
                  <td className="num">{m.on_order} m <span className="muted">({pct(m.on_order_share, 0)})</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
        <p className="caption">Million deadweight tonnes, with China&apos;s share of the world. China&apos;s Ministry of Industry and Information Technology, as reported each January (typed in).</p>
      </div>

      <div className="card">
        <div className="card-head"><h3>Where ships are broken up</h3></div>
        {d.recycled.rows.length ? <Table t={d.recycled} what="Broken up" /> : <p className="muted small">No figures stored yet.</p>}
        <p className="caption">Gross tonnage of ships broken up (recycled) in each country. UNCTADstat, from Clarksons Research.</p>
      </div>

      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="card-head"><h3>The big yards</h3><span className="small"><Link href="/spotting?tab=shipyards">Hulls afloat, checked monthly</Link></span></div>
        <div className="table-scroll">
          <table className="small">
            <thead><tr><th>Yard</th><th>Country</th><th>Owner</th><th>Builds</th></tr></thead>
            <tbody>
              {d.yards.map((y) => (
                <tr key={y.id}>
                  <td><Link href={`/spotting?tab=shipyards&yard=${y.id}`}>{y.name}</Link>{y.navy ? <span className="muted"> (navy)</span> : null}</td>
                  <td><i className="dot-sw" style={{ background: y.colour }} /> {y.c}</td><td>{y.owner ?? ""}</td><td>{y.builds}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="caption">Typed in by hand; the map layer also has every OpenStreetMap shipyard of 50 ha or more (any size in New Zealand and Australia).</p>
      </div>
    </Guarded>
  );
}
