"use client";

// Satellite > Farming regions and checks: sample fields in each farming region (NZ's ten and the
// world's big grain, oilseed, rice and pasture regions) rolled into one line against the usual range,
// each checked against rain and soil moisture; built-up land in NZ growth areas against homes
// consented; and how loud each watch is, from your checks. Opens with a plain "What this shows" key.

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import type * as echarts from "echarts";
import EChart from "@/components/EChart";
import { Guarded } from "@/components/Grid";
import QuietRoundWords from "@/components/QuietRoundWords";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark } from "@/components/WorldMap";
import { ATTRIBUTION, ESRI_ATTRIBUTION, ESRI_NOW, tileUrl } from "@/lib/maplook";
import { useFarmChoices } from "@/components/FarmPick";
import { farmCaption, farmLegend, farmTiles, type FarmOptions } from "@/lib/farm";
import { useSettings } from "@/lib/settings";
import { api, type PriceSeries } from "@/lib/api";
import {
  CONF_LABEL, confClass, type CropOutlook, dropSample, LEVEL_LABEL, officialCheck, type OfficialRow, priceOutlook, type PriceOutlook, regionDetail, regionList,
  type AheadPoint, type GuessCheck, type LayeredYear, type RegionPace, type RegionPct, type RegionSeason, type RegionSignal, type RegionSummary, runRegions, type UsdaForecast, type WeatherAhead,
  setWatchRule, watchRules, type WatchRule,
} from "@/lib/watches";

type Detail = Awaited<ReturnType<typeof regionDetail>>;
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const VERDICT_COLOUR: Record<string, string> = { browner: "#c2410c", greener: "#2b8a3e", usual: "#52514e", off_season: "#868e96" };
const CHECK_CLASS: Record<string, string> = { agrees: "check-agrees", differs: "check-differs", unclear: "check-unclear" };
// What the region map shows under the sample fields (as on Satellite > What changed?, and remembered with it).
const UNDER: { id: string; label: string }[] = [{ id: "plain", label: "Plain map" }, { id: "photo", label: "Satellite photo" }, { id: "s2", label: "Satellite 10 m" }];
const UNDER_KEY = "worldmodel-sat-under";
const SAMPLE_LINE = "#ffd43b";
const AHEAD_KEY = "wm.regions.forecasts";
const TILES = { gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))" };
const GROUPS = ["New Zealand", "Australia", "North America", "Latin America", "Europe and the Black Sea", "Asia", "Africa"];

function Swatch({ colour, band }: { colour: string; band?: boolean }) {
  return <span aria-hidden style={{ display: "inline-block", width: 18, height: band ? 10 : 3, background: colour, opacity: band ? 0.7 : 1,
    verticalAlign: "middle", marginRight: 4, borderRadius: 2 }} />;
}

// Where the regions are, drawn over the map's Crops and animals layer (MapSPAM crops, FAO GLW farm animals),
// each box outlined in its verdict colour; a click opens the region below.
type CropView = "crops" | "animals" | "grains" | "off";
const CROP_VIEWS: [CropView, string, string][] = [
  ["crops", "Main crop", "Each 10 km square coloured by the crop on most of its farmland"],
  ["grains", "Wheat, maize, rice, soybeans", "Where each of the four big grains and oilseeds is grown most"],
  ["animals", "Main farm animal", "Each square coloured by the farm animal with most livestock units"],
  ["off", "Plain map", "Region boxes only"],
];
function RegionsMap({ regions, open, onOpen, fit }: { regions: RegionSignal[]; open: string | null; onOpen: (id: string) => void; fit: boolean }) {
  const mapRef = useRef<import("maplibre-gl").Map | null>(null);
  const fitKey = fit ? regions.map((r) => r.id).join(",") : "";
  useEffect(() => { // filtered: move the map onto the regions left
    const m = mapRef.current;
    if (!m || !fitKey || !regions.length) return;
    const ws = regions.map((r) => r.box[0]), ss = regions.map((r) => r.box[1]), es = regions.map((r) => r.box[2]), ns = regions.map((r) => r.box[3]);
    m.fitBounds([[Math.min(...ws), Math.min(...ss)], [Math.max(...es), Math.max(...ns)]], { padding: 60, duration: 600, maxZoom: 5 });
  }, [fitKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const [view, setView] = useState<CropView>("crops");
  const choices = useFarmChoices(view !== "off");
  const opts: FarmOptions | null = view === "off" ? null : view === "grains" ? { mode: "pick", items: ["wheat", "maize", "rice", "soybeans"], shade: "share" }
    : { mode: view, items: [], shade: "share" };
  if (opts?.mode === "pick" && choices) opts.items = opts.items.filter((i) => choices.crops.some((c) => c.id === i)); // only crops the data has
  const raster = opts && choices?.loaded && (opts.mode !== "pick" || opts.items.length)
    ? { tiles: farmTiles(opts, choices.vintage), attribution: "Crops: MapSPAM 2020 (IFPRI); farm animals: FAO GLW 4", maxzoom: 10, over: true, opacity: 0.85 } : null;
  const key = farmLegend(opts ?? { mode: "crops", items: [], shade: "share" }, raster ? choices : null);
  const areas = useMemo(() => ({ key: `regions|${open}|${regions.map((r) => `${r.id}:${r.verdict}`).join(",")}`, data: { type: "FeatureCollection" as const,
    features: regions.map((r) => { const [w, so, e, n] = r.box; const c = VERDICT_COLOUR[r.verdict ?? ""] ?? "#52514e";
      return { type: "Feature" as const, geometry: { type: "Polygon" as const, coordinates: [[[w, so], [e, so], [e, n], [w, n], [w, so]]] },
        properties: { key: r.id, color: c, opacity: open === r.id ? 0.25 : 0.08, line: c, lw: open === r.id ? 3.5 : 2, lo: 0.95, sort: 2,
          label: `<b>${r.name}</b><br/>${r.grows ?? ""}<br/>${r.label ?? ""}` } }; }) } }), [regions, open]);
  return (
    <div className="card">
      <h3>Where the regions are, and what is farmed round them</h3>
      <div className="chips-row small">
        <div className="seg small" role="group" aria-label="Show under the regions">
          {CROP_VIEWS.map(([v, l, t]) => <button key={v} className={view === v ? "on" : ""} aria-pressed={view === v} title={t} onClick={() => setView(v)}>{l}</button>)}
        </div>
      </div>
      <div className="map-box" style={{ height: "min(72vh, 640px)", aspectRatio: "auto", width: "100%" }}>
        <WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} areas={areas} onArea={onOpen} raster={raster} hideScale
          onMap={(m) => { mapRef.current = m; }}
          legend={key.map((k) => ({ ...k, shape: "dot" as const }))} />
      </div>
      <p className="caption">Boxes: the part of each region the sample squares are picked from, outlined
        <span style={{ color: VERDICT_COLOUR.browner }}> orange when browner</span>, <span style={{ color: VERDICT_COLOUR.greener }}>green when greener</span>, grey
        otherwise. Click a box to open that region below. {raster && opts ? farmCaption(opts) : view !== "off" && choices && !choices.loaded
          ? "The crop and animal map is not loaded yet (Data > refresh, source farm_grid)." : ""}</p>
    </div>);
}

// Beside a region's greenness: rain month by month, how much the region has warmed since 1950,
// and the prices of what it grows, so a browner or greener season can be read against them.
// Forecast lines after a price: the World Bank's yearly averages (actual and forecast) and the OECD-FAO
// world price ten years ahead, each yearly figure drawn at mid-year so it sits in the monthly line.
const WB_COLOUR = "#e8590c";
const OECD_COLOUR = "#0c8599";
const midYear = (y: number) => `${y}-07-01`;
function forecastSeries(o: PriceOutlook | null, id: string): echarts.SeriesOption[] {
  const f = o?.series[id];
  const out: echarts.SeriesOption[] = [];
  if (f?.wb) out.push({ name: `World Bank (${f.wb.edition})`, type: "line", color: WB_COLOUR, symbol: "circle", symbolSize: 5, lineStyle: { type: "dashed", width: 1.5, color: WB_COLOUR },
    data: f.wb.points.map(([y, v]) => [midYear(y), v]) });
  if (f?.oecd) {
    const from = f.oecd.base_year ?? 0;
    out.push({ name: f.oecd.edition.replace("Agricultural Outlook ", ""), type: "line", color: OECD_COLOUR, symbol: "none", lineStyle: { type: "dotted", width: 2, color: OECD_COLOUR },
      data: f.oecd.points.filter(([y]) => y >= from).map(([y, v]) => [midYear(y), v]) });
  }
  return out;
}
const LEAN: Record<CropOutlook["lean"], [string, string]> = {
  above: ["Points above forecast", "#c2410c"], below: ["Points below forecast", "#2b8a3e"], none: ["No sign against it yet", "#52514e"], unknown: ["Too early to say", "#868e96"],
};

function Alongside({ d, outlook }: { d: Detail; outlook: PriceOutlook | null }) {
  const [prices, setPrices] = useState<PriceSeries | null>(null);
  const ids = (d.sectors ?? []).flatMap((x) => x.prices.slice(0, 1)).slice(0, 4);
  const idKey = ids.join(",");
  useEffect(() => {
    let live = true;
    setPrices(null);
    if (idKey) api.sectorPriceSeries(idKey.split(",")).then((p) => live && setPrices(p)).catch(() => undefined);
    return () => { live = false; };
  }, [idKey]);
  const months = d.rain_months ?? [];
  const rainOpt = useMemo(() => (): echarts.EChartsOption => ({
    grid: { left: 40, right: 8, top: 22, bottom: 22 }, legend: { top: 0, textStyle: { fontSize: 10 }, data: ["Rain this month", "Usual (1991-2020)"] },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? `${Math.round(v)} mm` : "–") },
    xAxis: { type: "category", data: months.map((m) => m.month.slice(2).replace("-", "/")), axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", axisLabel: { fontSize: 10 }, name: "mm", nameTextStyle: { fontSize: 10 } },
    series: [
      { name: "Rain this month", type: "bar", color: "#1c7ed6", data: months.map((m) => ({ value: m.rain_mm, itemStyle: { color: m.rain_mm != null && m.usual_mm != null && m.rain_mm < m.usual_mm * 0.6 ? "#c2410c" : "#1c7ed6" } })) },
      { name: "Usual (1991-2020)", type: "line", symbol: "none", color: "#52514e", lineStyle: { type: "dashed", color: "#52514e" }, data: months.map((m) => m.usual_mm) },
    ],
  }), [months]);
  const soilOpt = useMemo(() => (): echarts.EChartsOption => ({
    grid: { left: 40, right: 8, top: 22, bottom: 22 }, legend: { top: 0, textStyle: { fontSize: 10 }, data: ["Range since 2015", "This month"] },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? v.toFixed(2) : "–") },
    xAxis: { type: "category", data: months.map((m) => m.month.slice(2).replace("-", "/")), axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", axisLabel: { fontSize: 10 }, scale: true },
    series: [
      { name: "Driest", type: "line", stack: "s", symbol: "none", lineStyle: { opacity: 0 }, tooltip: { show: false }, data: months.map((m) => m.soil_low) },
      { name: "Range since 2015", type: "line", stack: "s", symbol: "none", color: "#ced4da", lineStyle: { opacity: 0 }, areaStyle: { color: "#ced4da", opacity: 0.7 },
        data: months.map((m) => (m.soil_low != null && m.soil_high != null ? m.soil_high - m.soil_low : null)) },
      { name: "This month", type: "line", symbolSize: 4, color: "#1c7ed6", lineStyle: { color: "#1c7ed6" }, itemStyle: { color: "#1c7ed6" }, data: months.map((m) => m.soil) },
    ],
  }), [months]);
  const c = d.climate;
  const warmOpt = useMemo(() => (): echarts.EChartsOption => ({
    grid: { left: 40, right: 8, top: 10, bottom: 22 },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? `${v > 0 ? "+" : ""}${v.toFixed(2)} °C` : "–") },
    xAxis: { type: "category", data: (c?.rows ?? []).map((r) => String(r.year)), axisLabel: { fontSize: 10 } },
    yAxis: { type: "value", axisLabel: { fontSize: 10, formatter: "{value} °C" } },
    series: [{ name: `Against ${c?.base[0]}-${c?.base[1]}`, type: "bar", barCategoryGap: "10%",
      data: (c?.rows ?? []).map((r) => ({ value: r.temp_diff, itemStyle: { color: r.temp_diff >= 0 ? "#c92a2a" : "#1971c2" } })) }],
  }), [c]);
  const priceOpt = (p: PriceSeries["series"][number]) => (): echarts.EChartsOption => {
    const pts = p.points.filter(([t]) => t >= `${new Date().getFullYear() - 10}`);
    return {
      grid: { left: 44, right: 8, top: forecastSeries(outlook, p.id).length ? 30 : 10, bottom: 22 },
      tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? `${v.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${p.unit}` : "–") },
      xAxis: { type: "time", axisLabel: { fontSize: 10 } }, yAxis: { type: "value", scale: true, axisLabel: { fontSize: 10 } },
      legend: forecastSeries(outlook, p.id).length ? { top: 0, textStyle: { fontSize: 10 }, type: "scroll" } : undefined,
      series: [{ name: p.name, type: "line", symbol: "none", color: "#5f3dc4", lineStyle: { width: 1.5, color: "#5f3dc4" }, data: pts }, ...forecastSeries(outlook, p.id)],
    };
  };
  // prices kept only as OECD-FAO projections (dairy, sheep meat, vegetable oils): drawn on their own
  const own = (d.sectors ?? []).flatMap((x) => (outlook?.crops[x.id] ?? []).filter((pid) => !pid.startsWith("price_") && outlook?.series[pid]?.oecd)
    .map((pid) => ({ pid, sector: x }))).filter((v, i, a) => a.findIndex((w) => w.pid === v.pid) === i).slice(0, 2);
  const ownOpt = (pid: string) => (): echarts.EChartsOption => {
    const f = outlook!.series[pid];
    const o = f.oecd!;
    const cut = o.base_year ?? 0;
    return {
      grid: { left: 52, right: 8, top: 30, bottom: 22 }, legend: { top: 0, textStyle: { fontSize: 10 } },
      tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? `${Math.round(v).toLocaleString()} ${f.unit ?? ""}` : "–") },
      xAxis: { type: "time", axisLabel: { fontSize: 10 } }, yAxis: { type: "value", scale: true, axisLabel: { fontSize: 10 } },
      series: [
        { name: "Past", type: "line", symbol: "none", color: "#5f3dc4", lineStyle: { width: 1.5, color: "#5f3dc4" }, data: o.points.filter(([y]) => y <= cut).map(([y, v]) => [midYear(y), v]) },
        ...forecastSeries(outlook, pid),
      ],
    };
  };
  if (!months.length && !c && !(d.sectors ?? []).length) return null;
  return (
    <div className="card">
      <h3>Alongside {d.name}: weather, climate and prices</h3>
      <p className="small muted">To read the greenness against: was it dry, is this region warming, and what is happening to the price of what it grows. All for one point in the region
        (weather) or the world (prices).</p>
      <div className="region-grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(340px, 1fr))" }}>
        {months.length > 0 && <div><h4>Rain by month</h4><EChart option={rainOpt} height={180} label={`Rain by month, ${d.name}`} />
          <p className="caption">Bars: rain in each of the last 12 months (orange when under 60% of usual). Dashed line: that month&apos;s 1991-2020 average.</p></div>}
        {months.some((m) => m.soil != null) && <div><h4>Topsoil moisture by month</h4><EChart option={soilOpt} height={180} label={`Topsoil moisture by month, ${d.name}`} />
          <p className="caption">Water in the top 7 cm of soil (m³ per m³). Grey band: driest to wettest for that month since 2015.</p></div>}
        {c && <div><h4>Warming since {c.rows[0]?.year}</h4><EChart option={warmOpt} height={180} label={`Yearly temperature against ${c.base[0]}-${c.base[1]}, ${d.name}`} />
          <p className="caption">Each year&apos;s mean temperature against the {c.base[0]}-{c.base[1]} average ({c.base_temp} °C).
            {c.last10_diff != null ? ` The last ten years ran ${c.last10_diff > 0 ? "+" : ""}${c.last10_diff} °C.` : ""}
            {c.per_decade != null ? ` Since 1980: ${c.per_decade > 0 ? "+" : ""}${c.per_decade} °C a decade.` : ""}
            {c.rain_change_pct != null ? ` Yearly rain in the last ten years: ${c.rain_change_pct > 0 ? "+" : ""}${c.rain_change_pct}% against ${c.base[0]}-${c.base[1]}.` : ""}</p></div>}
        {!c && <div><h4>Warming since 1950</h4><p className="small muted">Read on the next round (once per region, then once a year).</p></div>}
        {(prices?.series ?? []).map((p) => {
          const sct = (d.sectors ?? []).find((x) => x.prices.includes(p.id));
          const words = outlook?.words[p.id];
          return <div key={p.id}><h4>{p.name} price <span className="muted small">{p.unit}</span></h4><EChart option={priceOpt(p)} height={190} label={`${p.name} price`} />
            <p className="caption">World price, monthly, last ten years (World Bank Pink Sheet){words ? <>, then the forecasts: {words}</> : "."}
              {sct ? <> <Link href={sct.href}>{sct.name}: production, trade and prices</Link></> : null}</p></div>;
        })}
        {own.map(({ pid, sector }) => {
          const f = outlook!.series[pid];
          return <div key={pid}><h4>{f.name} world price <span className="muted small">{f.unit}</span></h4><EChart option={ownOpt(pid)} height={190} label={`${f.name} world price`} />
            <p className="caption">Yearly world price from the OECD-FAO Outlook, past and projected: {outlook!.words[pid]} <Link href={sector.href}>{sector.name}</Link></p></div>;
        })}
        {(d.sectors ?? []).filter((x) => !x.prices.length).length > 0 && <div><h4>Also grown here</h4><p className="small">{(d.sectors ?? []).filter((x) => !x.prices.length)
          .map((x, i) => <span key={x.id}>{i ? ", " : ""}<Link href={x.href}>{x.name}</Link></span>)} (no world price kept; the links open production and trade).</p></div>}
      </div>
      {outlook && (d.sectors ?? []).some((x) => outlook.crops[x.id]?.length) && <p className="small" style={{ marginTop: 6 }}>
        <b>Against the forecasts:</b> {d.verdict === "browner" ? `${d.name} looks browner than usual. ` : d.verdict === "greener" ? `${d.name} looks greener than usual. ` : ""}
        Price forecasts assume normal harvests across all the big growing regions, and one region rarely moves a world price on its own. See the crop rows in
        &quot;The world&apos;s farmland now&quot; above for whether the regions together point above or below the forecast.</p>}
      <p className="caption">Weather and climate: Open-Meteo historical weather (ERA5, Copernicus Climate Change Service). Prices: World Bank Commodity Price Data (Pink Sheet), where kept.
        Forecasts: World Bank Commodity Markets Outlook (orange dashes, yearly averages for this year and next); OECD-FAO Agricultural Outlook (teal dots, ten years ahead).
        {outlook?.oecd.error ? ` OECD-FAO not read: ${outlook.oecd.error}` : ""}</p>
    </div>);
}

// Lines of greenness against usual: monthly averages, and a line filled green above 0 and brown below.
const monthKeys = (line: { day: string }[]) => [...new Set(line.map((p) => p.day.slice(0, 7)))].sort().slice(-12);
const monthName = (k: string) => new Date(`${k}-15`).toLocaleDateString(undefined, { month: "short", year: "2-digit" });
function byMonth(line: { day: string; diff: number; n: number }[]) {
  const acc = new Map<string, { sum: number; k: number; n: number }>();
  for (const p of line) {
    const a = acc.get(p.day.slice(0, 7)) ?? { sum: 0, k: 0, n: 0 };
    a.sum += p.diff; a.k += 1; a.n = Math.max(a.n, p.n);
    acc.set(p.day.slice(0, 7), a);
  }
  return new Map([...acc].map(([m, a]) => [m, { diff: a.sum / a.k, n: a.n }]));
}
function signedLine(line: { day: string; diff: number }[], yMax?: number, compact = false): echarts.EChartsOption {
  return {
    grid: compact ? { left: 34, right: 6, top: 4, bottom: 18 } : { left: 46, right: 10, top: 10, bottom: 24 },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? `${v > 0 ? "+" : ""}${v.toFixed(2)}` : "–") },
    xAxis: { type: "time", axisLabel: { fontSize: compact ? 9 : 10, formatter: "{MMM}" }, splitNumber: compact ? 4 : undefined },
    yAxis: { type: "value", min: yMax ? -yMax : undefined, max: yMax, splitNumber: compact ? 2 : undefined,
      axisLabel: { fontSize: compact ? 9 : 10, formatter: (v: number) => (v > 0 ? `+${v}` : `${v}`) },
      name: compact ? undefined : "greener ↑  browner ↓", nameTextStyle: { fontSize: 10 } },
    series: [
      { name: "Greener", type: "line", showSymbol: false, connectNulls: true, color: VERDICT_COLOUR.greener, lineStyle: { width: 0 }, tooltip: { show: false },
        areaStyle: { color: VERDICT_COLOUR.greener, opacity: 0.3 }, data: line.map((p) => [p.day, Math.max(0, p.diff)]) },
      { name: "Browner", type: "line", showSymbol: false, connectNulls: true, color: VERDICT_COLOUR.browner, lineStyle: { width: 0 }, tooltip: { show: false },
        areaStyle: { color: VERDICT_COLOUR.browner, opacity: 0.3 }, data: line.map((p) => [p.day, Math.min(0, p.diff)]) },
      { name: "Against usual", type: "line", showSymbol: false, connectNulls: true, color: "#495057", lineStyle: { width: compact ? 1.2 : 1.8, color: "#495057" },
        markLine: { silent: true, symbol: "none", label: { show: false }, lineStyle: { color: "#868e96", type: "solid" as const, width: 1 }, data: [{ yAxis: 0 }] },
        data: line.map((p) => [p.day, p.diff]) },
    ],
  };
}
// One small chart per continent or crop, all on the same scale.
function SmallCharts({ rows }: { rows: { name: string; line: { day: string; diff: number; n: number }[] }[] }) {
  const most = Math.max(0.05, ...rows.flatMap((r) => r.line.map((p) => Math.abs(p.diff))));
  const yMax = Math.ceil(most * 20) / 20;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))", gap: "4px 14px" }}>
      {rows.map((r) => {
        const last = r.line[r.line.length - 1];
        return <div key={r.name}>
          <div className="small"><b>{r.name}</b> {last ? <span className="muted">now {last.diff > 0 ? "+" : ""}{last.diff.toFixed(2)}, {last.n} region{last.n === 1 ? "" : "s"}</span>
            : <span className="muted">no clear pictures yet</span>}</div>
          {r.line.length ? <EChart option={() => signedLine(r.line, yMax, true)} height={100} label={`${r.name}: greenness against usual`} /> : <div style={{ height: 100 }} />}
        </div>;
      })}
    </div>);
}

// The whole set of regions at once: a few plain sentences, the counts, the typical region's greenness
// against its usual over the last year (world, by continent or by crop), and tables by continent and crop.
function WorldSummary({ sm, onOpen, ahead = true }: { sm: RegionSummary; onOpen: (id: string) => void; ahead?: boolean }) {
  const withOutlook = ahead ? sm.by_crop.filter((cr) => cr.outlook && (cr.outlook.forecast || cr.outlook.lean !== "unknown")) : [];
  const hasUsda = ahead && sm.by_crop.some((cr) => cr.usda);
  const [by, setBy] = useState<"world" | "group" | "crop">("world");
  const [shape, setShape] = useState<"months" | "small">("months");
  const rows = useMemo(() => (by === "world" ? [{ name: "All regions", line: sm.line }]
    : by === "group" ? sm.by_group.map((g) => ({ name: g.group, line: g.line })) : sm.by_crop.map((c) => ({ name: c.name, line: c.line }))), [by, sm]);
  const option = useMemo(() => (): echarts.EChartsOption => signedLine(sm.line), [sm]);
  // By continent or crop: one row per group, one cell per month, brown when browner than usual and green when greener.
  const months = useMemo(() => monthKeys(sm.line), [sm]);
  const heatOption = useMemo(() => (): echarts.EChartsOption => {
    const data: { value: [number, number, number]; n: number; itemStyle?: { opacity: number } }[] = [];
    rows.forEach((r, yi) => {
      const m = byMonth(r.line);
      months.forEach((k, xi) => {
        const v = m.get(k);
        if (v) data.push({ value: [xi, yi, v.diff], n: v.n, itemStyle: v.n < 2 ? { opacity: 0.45 } : undefined });
      });
    });
    return {
      grid: { left: 150, right: 12, top: 6, bottom: 54 },
      tooltip: { formatter: (p) => {
        const d = (p as unknown as { data: { value: [number, number, number]; n: number } }).data;
        const [xi, yi, v] = d.value;
        const word = Math.abs(v) < 0.02 ? "about usual" : v < 0 ? `browner than usual (${v.toFixed(2)})` : `greener than usual (+${v.toFixed(2)})`;
        return `${rows[yi].name}, ${monthName(months[xi])}: ${word}<br/>typical of ${d.n} region${d.n === 1 ? "" : "s"} with clear pictures`;
      } },
      xAxis: { type: "category", data: months.map(monthName), splitArea: { show: false }, axisLabel: { fontSize: 10 } },
      yAxis: { type: "category", data: rows.map((r) => r.name), inverse: true, axisLabel: { fontSize: 11, width: 140, overflow: "truncate" } },
      visualMap: { type: "continuous", min: -0.12, max: 0.12, calculable: false, orient: "horizontal", left: "center", bottom: 0, itemHeight: 160, itemWidth: 10,
        text: ["greener", "browner"], textStyle: { fontSize: 10 }, inRange: { color: [VERDICT_COLOUR.browner, "#f4e3d7", "#f1f3f5", "#d3f0d9", VERDICT_COLOUR.greener] } },
      series: [{ type: "heatmap", data, label: { show: true, fontSize: 9, color: "#343a40",
        formatter: (p) => { const v = (p.value as number[])[2]; return Math.abs(v) < 0.02 ? "" : `${v > 0 ? "+" : ""}${v.toFixed(2).replace("0.", ".")}`; } },
        itemStyle: { borderColor: "#fff", borderWidth: 2 } }],
    };
  }, [rows, months]);
  const c = sm.counts;
  const tiles: [string, number, string][] = [["Browner than usual", c.browner, VERDICT_COLOUR.browner], ["Greener than usual", c.greener, VERDICT_COLOUR.greener],
    ["Usual for the date", c.usual, VERDICT_COLOUR.usual], ["Off season", c.off_season, VERDICT_COLOUR.off_season], ["Still being read", c.waiting, "#adb5bd"]];
  const cell = (n: number, colour: string) => <td className="num" style={{ color: n ? colour : undefined, fontWeight: n ? 600 : undefined }}>{n || "–"}</td>;
  return (
    <div className="card">
      <h3>The world&apos;s farmland now <span className="muted small">{sm.total} regions</span></h3>
      {sm.words.map((w, i) => <p key={i} className="small" style={{ margin: "2px 0" }}>{w}</p>)}
      <div className="chips-row" style={{ margin: "8px 0", gap: 8 }}>
        {tiles.map(([label, n, colour]) => (
          <div key={label} style={{ border: "1px solid var(--line, #e5e3dc)", borderRadius: 8, padding: "4px 10px", minWidth: 110 }}>
            <div style={{ fontSize: 22, fontWeight: 700, color: n ? colour : "#adb5bd" }}>{n}</div><div className="small muted">{label}</div></div>))}
      </div>
      <div className="chips-row small">
        <b>Over the last year</b>
        <div className="seg small" role="group" aria-label="Lines by">
          {([["world", "All regions"], ["group", "By continent"], ["crop", "By crop"]] as const).map(([v, l]) =>
            <button key={v} className={by === v ? "on" : ""} aria-pressed={by === v} onClick={() => setBy(v)}>{l}</button>)}
        </div>
      </div>
      {!sm.line.length ? <p className="small muted">The line appears once regions have clear pictures.</p>
        : by === "world" ? <EChart option={option} height={200} label="Typical region's greenness against its usual, over the last year" />
        : <>
          <div className="chips-row small" style={{ margin: "6px 0" }}>
            <div className="seg small" role="group" aria-label="Show as">
              {([["months", "Month by month"], ["small", "Small charts"]] as const).map(([v, l]) =>
                <button key={v} className={shape === v ? "on" : ""} aria-pressed={shape === v} onClick={() => setShape(v)}>{l}</button>)}
            </div>
          </div>
          {shape === "months"
            ? <EChart option={heatOption} height={70 + rows.length * 30} label={`Greener or browner than usual, month by month, ${by === "group" ? "by continent" : "by crop"}`} />
            : <SmallCharts rows={rows} />}
        </>}
      <p className="caption">{by === "world" || shape === "small"
        ? <>The typical (middle) region&apos;s greenness minus the middle of its own usual range for that date, every ten days: green above 0 (greener than usual), brown below
          (browner).{shape === "small" && by !== "world" ? " Every small chart has the same scale, so a bigger swing is a bigger swing." : ""}</>
        : <>Each cell: the typical region&apos;s greenness against its own usual for that month, in that continent or crop. Brown: browner than usual; green: greener; pale: about
          usual; blank: no clear pictures yet. Faded cells rest on a single region.</>}
        {" "}Each region counts once whatever its size, and a crop takes every region that grows it, so a region growing wheat and maize is in both.</p>
      <div>
        <div className="scroll"><table className="summary-table small">
          <thead><tr><th>Continent</th><th className="num">Regions</th><th className="num">Browner</th><th className="num">Greener</th><th className="num">Usual</th><th className="num">Off season</th><th className="num">Being read</th></tr></thead>
          <tbody>{sm.by_group.map((g) => (
            <tr key={g.group} title={[g.browner_names.length ? `Browner: ${g.browner_names.join(", ")}` : "", g.greener_names.length ? `Greener: ${g.greener_names.join(", ")}` : ""].filter(Boolean).join(" · ")}>
              <td>{g.group}</td><td className="num">{g.n}</td>{cell(g.browner, VERDICT_COLOUR.browner)}{cell(g.greener, VERDICT_COLOUR.greener)}
              {cell(g.usual, VERDICT_COLOUR.usual)}{cell(g.off_season, VERDICT_COLOUR.off_season)}{cell(g.waiting, "#868e96")}</tr>))}</tbody>
        </table></div>
        <div className="scroll" style={{ marginTop: 10 }}><table className="summary-table small">
          <thead><tr><th>Crop</th><th className="num">Regions</th><th className="num">Browner</th><th className="num">Greener</th><th className="num">Usual</th>{hasUsda && <th className="num" title="USDA's world production forecast for this marketing year against last year">USDA world crop</th>}
            {ahead && <th>Season against the price forecast</th>}<th>Browner or greener</th></tr></thead>
          <tbody>{sm.by_crop.map((cr) => (
            <tr key={cr.crop}>
              <td><Link href={`/sectors/${cr.crop}`}>{cr.name}</Link></td><td className="num">{cr.n}</td>{cell(cr.browner, VERDICT_COLOUR.browner)}{cell(cr.greener, VERDICT_COLOUR.greener)}
              {cell(cr.usual, VERDICT_COLOUR.usual)}
              {hasUsda && <td className="num" title={cr.usda ? `${cr.usda.commodity}, ${cr.usda.year}/${String(cr.usda.year + 1).slice(2)}: ${cr.usda.production?.toLocaleString()} ${cr.usda.unit}; ${cr.usda.vs_5yr_pct ?? "–"}% on the 5-year average` : undefined}
                style={{ color: (cr.usda?.vs_last_pct ?? 0) <= -3 ? VERDICT_COLOUR.browner : (cr.usda?.vs_last_pct ?? 0) >= 3 ? VERDICT_COLOUR.greener : undefined }}>
                {cr.usda?.vs_last_pct != null ? `${cr.usda.vs_last_pct > 0 ? "+" : ""}${cr.usda.vs_last_pct}% on last year` : "–"}</td>}
              {ahead && <td title={cr.outlook?.note}>{cr.outlook ? <span style={{ color: LEAN[cr.outlook.lean][1], fontWeight: cr.outlook.lean === "above" || cr.outlook.lean === "below" ? 600 : undefined }}>
                {LEAN[cr.outlook.lean][0]}</span> : "–"}</td>}
              <td>{cr.regions.filter((r) => r.verdict === "browner" || r.verdict === "greener").map((r, i) => <span key={r.id}>{i ? ", " : ""}
                <button className="link" style={{ color: VERDICT_COLOUR[r.verdict ?? ""] }} onClick={() => onOpen(r.id)}>{r.name}</button></span>)}</td></tr>))}</tbody>
        </table></div>
        {withOutlook.length > 0 && <div style={{ marginTop: 10 }}>
          <h4 style={{ margin: "4px 0" }}>Against long-term price forecasts</h4>
          {withOutlook.map((cr) => <p key={cr.crop} className="small" style={{ margin: "3px 0" }}>
            <b>{cr.name}</b> <span style={{ color: LEAN[cr.outlook!.lean][1] }}>({LEAN[cr.outlook!.lean][0].toLowerCase()})</span>: {cr.outlook!.forecast} {cr.outlook!.note}</p>)}
          <p className="caption">Forecasts: World Bank Commodity Markets Outlook (this year and next) and OECD-FAO Agricultural Outlook (ten years ahead). Both assume normal
            harvests. &quot;Points above&quot; means a third or more of a crop&apos;s regions (with clear pictures) look browner than usual, and more browner than greener;
            &quot;points below&quot; the same for greener. It says which way, never how much: each region counts once whatever its size, and prices also follow stocks,
            demand, energy, freight and the US dollar. Open a region for its price chart with the forecast lines.</p>
        </div>}
      </div>
    </div>);
}

// The plain-words key at the top of the tab: what is measured, how to read a chart, what the words mean, and the limits.
const KEY_SHUT = "wm.regions.key.shut"; // the key stays folded once folded
function WhatThisShows({ count }: { count: number }) {
  const [shut, setShut] = useState(false);
  useEffect(() => { try { setShut(localStorage.getItem(KEY_SHUT) === "1"); } catch { /* private window */ } }, []);
  return (
    <details className="card" open={!shut} style={{ marginBottom: 12 }}
      onToggle={(e) => { const s = !(e.currentTarget as HTMLDetailsElement).open; setShut(s); try { localStorage.setItem(KEY_SHUT, s ? "1" : "0"); } catch { /* ignore */ } }}>
      <summary><b>What this shows and how to read it</b></summary>
      <p><b>The question:</b> is the farmland in each region greener or browner than it normally is at this time of year? It is an early, rough
        sign of how pasture and crops are doing: weeks before harvest or milk figures come out, and in places with no up-to-date official figures.</p>
      <p><b>How it is worked out:</b> in each of the {count || "farming"} regions below, the app picks up to 20 fixed squares of farmland (200 m across,
        mostly crops or grassland in every yearly land map since 2017, away from houses and water; the number is in Settings &gt; Satellite). Each square&apos;s land
        is looked at again every month, and one that has been built on, planted in trees or flooded is swapped for a new one. Every clear Sentinel-2 satellite picture of those
        squares gives a greenness score from 0 (bare soil) to about 0.9 (thick, growing crops or grass). The same squares in the three years before
        give what is usual for each date. The squares are a sample, not a census of the whole region. Under a region you will also find rain by month, how much it has warmed since 1950, and the prices of what it grows.</p>
      <p><b>Reading a chart</b> (the last 12 months along the bottom, greenness up the side):</p>
      <ul className="small" style={{ marginTop: 0 }}>
        <li><Swatch colour="#ced4da" band /> Grey band: the usual range for that date (the middle half of the three years before).</li>
        <li><Swatch colour={VERDICT_COLOUR.usual} /> Line: this year, the typical sample square in each ten-day step. Inside the band is normal.</li>
        <li><Swatch colour={VERDICT_COLOUR.browner} /> Line below the band, coloured orange: browner than usual (drought, frost, flood, early harvest or poor growth).</li>
        <li><Swatch colour={VERDICT_COLOUR.greener} /> Line above the band, coloured green: greener than usual (a wet season, early growth or a late harvest).</li>
        <li>The line rising and falling through the year is the normal growing season; what matters is where it sits against the grey band.</li>
      </ul>
      <p><b>The words under each chart:</b></p>
      <ul className="small" style={{ marginTop: 0 }}>
        <li><b>Browner / Greener than usual</b>: at least half the squares are well off (0.15 or more) their own usual over the last 45 days.
          The chip says how sure: <i>high</i> needs two thirds of the squares and 12 or more clear pictures, <i>medium</i> half of them, else <i>low</i>.</li>
        <li><b>Usual for the date / a little below or above</b>: not enough squares are far enough off to call it.</li>
        <li><b>Off season</b>: fields are normally bare now (between harvest and the next crop, or winter), so nothing is judged.</li>
        <li><b>Not enough clear pictures yet</b>: clouds, or the region is still being read for the first time.</li>
      </ul>
      <p><b>North and south:</b> each region says which half of the world it is in, its season now and when its fields are usually greenest. December is summer
        in NZ, Australia, Brazil, Argentina and South Africa, and winter in North America, Europe and most of Asia; near the equator wet and dry seasons matter more than
        summer and winter. The 12-month charts run by calendar month, so a southern crop peaks round the new year and a northern one mid-year; Years laid over each other runs July to June in the south so a season stays in one piece. Every region is judged against its own
        usual for the date, so &quot;browner than usual&quot; means the same thing in both halves, and the summary lines can mix them fairly.</p>
      <p><b>Forecasts</b> (switch them off with Show forecasts): right of a chart, the usual range for the coming weeks (and, for an open region, a rough guess of where greenness is heading, drawn only where it has done better than the usual range in that region&apos;s own past);
        beside it, forecast rain for the next 16 days; for an open region, the weather outlook for the coming months and USDA&apos;s production forecast for the country.</p>
      <p><b>The rain check</b> (second line) asks whether the weather backs it up, from rain in the last 60 days against 1991-2020 and topsoil moisture
        against the same weeks since 2015, at one point in the region:</p>
      <ul className="small" style={{ marginTop: 0 }}>
        <li className="check-agrees"><b>Agrees</b>: browner with a dry spell, greener with a wet one, or usual with usual rain. The signal is probably real.</li>
        <li className="check-differs"><b>Differs</b>: for example browner although rain was normal. Worth a look: harvest, ploughing, disease, flooding or wrong sample squares.</li>
        <li className="check-unclear"><b>Unclear</b>: rain was a little below or above normal, so it neither backs it up nor goes against it.</li>
      </ul>
      <p className="small muted" style={{ marginBottom: 0 }}><b>Limits:</b> regions marked <i>watered</i> are mostly irrigated, so they can stay green in a drought and say
        more about water supply than rain. Seasons are reversed south of the equator. Rice paddies under water read as less green while flooded. This is a sign to
        look closer, not a harvest forecast. Click a region for its sample squares on the map, with links to their pictures.</p>
    </details>);
}

// Greenness ahead: the usual range for the coming weeks (lighter grey) and the rough guess (dashed), joined to the last reading.
function aheadSeries(ahead: AheadPoint[], line: { day: string; ndvi: number | null }[], withGuess: boolean): echarts.SeriesOption[] {
  const last = [...line].reverse().find((p) => p.ndvi != null);
  const guess = withGuess ? ahead.filter((a) => a.guess != null).map((a) => [a.day, a.guess]) : [];
  return [
    { name: "Usual ahead, lower", type: "line", stack: "ahead", showSymbol: false, lineStyle: { opacity: 0 }, tooltip: { show: false }, data: ahead.map((a) => [a.day, a.low]) },
    { name: "Usual range ahead", type: "line", stack: "ahead", showSymbol: false, lineStyle: { opacity: 0 }, areaStyle: { color: "#e9ecef", opacity: 0.9 },
      data: ahead.map((a) => [a.day, a.high - a.low]) },
    ...(guess.length ? [{ name: "Rough guess ahead", type: "line" as const, showSymbol: false, lineStyle: { type: "dashed" as const, width: 1.5, color: "#7048e8" },
      itemStyle: { color: "#7048e8" }, data: [...(last ? [[last.day, last.ndvi]] : []), ...guess] }] : []),
  ];
}

// The key figures beside a region's chart, each coloured by which way it points.
function KeyPct({ p, ahead = true }: { p?: RegionPct; ahead?: boolean }) {
  const sign = (v: number) => `${v > 0 ? "+" : ""}${v}%`;
  const rows: [string, string, string, string][] = [];
  if (p?.vs_usual != null) rows.push([sign(p.vs_usual), "greenness vs usual", p.vs_usual <= -10 ? VERDICT_COLOUR.browner : p.vs_usual >= 10 ? VERDICT_COLOUR.greener : "#343a40",
    "The typical sample field's greenness over the last 45 days against its own usual for those dates"]);
  if (p?.below != null) rows.push([`${p.below}%`, "fields well below", p.below >= 50 ? VERDICT_COLOUR.browner : "#343a40", "Share of sample fields 0.15 or more below their usual greenness"]);
  if (p?.above != null) rows.push([`${p.above}%`, "fields well above", p.above >= 50 ? VERDICT_COLOUR.greener : "#343a40", "Share of sample fields 0.15 or more above their usual greenness"]);
  if (p?.rain != null) rows.push([`${p.rain}%`, "rain, 60 days", p.rain < 60 ? VERDICT_COLOUR.browner : p.rain > 140 ? "#1c7ed6" : "#343a40", "Rain in the last 60 days against the 1991-2020 normal"]);
  if (ahead && p?.rain_next != null) rows.push([`${p.rain_next}%`, "rain, next 16 days", p.rain_next < 60 ? VERDICT_COLOUR.browner : p.rain_next > 140 ? "#1c7ed6" : "#343a40",
    "Forecast rain for the next 16 days (Open-Meteo) against the 1991-2020 normal for those days"]);
  if (!rows.length) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 78 }}>
      {rows.map(([v, l, c, t]) => <div key={l} title={t} style={{ lineHeight: 1.05 }}>
        <div style={{ fontWeight: 700, fontSize: 15, color: c }}>{v}</div><div className="muted" style={{ fontSize: 10 }}>{l}</div></div>)}
    </div>);
}

// North or south, the season there now, and when its fields are usually greenest.
const HEMI: Record<RegionSeason["hemisphere"], string> = { north: "Northern half", south: "Southern half", tropics: "Tropics" };
function SeasonLine({ s }: { s?: RegionSeason }) {
  if (!s) return null;
  return <p className="small" style={{ margin: "0 0 2px", color: "#5c5f66" }} title="Seasons are the other way round south of the equator: December is summer in NZ and winter in the US.">
    <span style={{ border: "1px solid #ced4da", borderRadius: 6, padding: "0 5px", fontSize: 11, marginRight: 4 }}>{HEMI[s.hemisphere]}</span>
    {s.now} now{s.greenest ? <>, usually greenest {s.greenest}</> : null}</p>;
}

// guess: draw the rough guess line too (only where it has been tested against this region's past and did better than the usual alone).
function RegionChart({ r, height = 130, ahead = false, guess = false }: { r: RegionSignal; height?: number; ahead?: boolean; guess?: boolean }) {
  const option = useMemo(() => (): echarts.EChartsOption => ({
    grid: { left: 30, right: 6, top: 6, bottom: 18 },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? v.toFixed(2) : "–") },
    xAxis: { type: "time", axisLabel: { fontSize: 10, formatter: "{MMM}" }, splitLine: { show: false } },
    yAxis: { type: "value", min: 0, max: 1, splitNumber: 2, axisLabel: { fontSize: 10 } },
    series: [
      { name: "Usual, lower", type: "line", stack: "band", showSymbol: false, lineStyle: { opacity: 0 }, tooltip: { show: false },
        data: r.line.map((p) => [p.day, p.low]) },
      { name: "Usual range", type: "line", stack: "band", showSymbol: false, lineStyle: { opacity: 0 }, areaStyle: { color: "#ced4da", opacity: 0.7 },
        data: r.line.map((p) => [p.day, p.low != null && p.high != null ? p.high - p.low : null]) },
      { name: "This season", type: "line", connectNulls: true, symbolSize: 3, lineStyle: { width: 2, color: VERDICT_COLOUR[r.verdict ?? "usual"] ?? "#52514e" },
        itemStyle: { color: VERDICT_COLOUR[r.verdict ?? "usual"] ?? "#52514e" }, data: r.line.map((p) => [p.day, p.ndvi]),
        markLine: ahead && r.ahead?.length ? { silent: true, symbol: "none", label: { show: false }, lineStyle: { color: "#adb5bd", type: "dotted" as const },
          data: [{ xAxis: new Date().toISOString().slice(0, 10) }] } : undefined },
      ...(ahead && r.ahead?.length ? aheadSeries(r.ahead, r.line, guess) : []),
    ],
  }), [r, ahead, guess]);
  return <EChart option={option} height={height} label={`Greenness this season against usual, ${r.name}`} />;
}

// Whether the rough guess line is shown, and why: it is tested against the region's own past first.
function GuessCaption({ g }: { g?: GuessCheck | null }) {
  if (!g || g.better_pct == null) {
    return <p className="caption">Only the usual range ahead is shown: a rough guess of where greenness is heading is drawn once it has been tested here (it needs about
      a year of readings{g ? `; ${g.cases} past cases so far` : ""}).</p>;
  }
  const how = `Tested on ${g.cases.toLocaleString()} past cases here, it was closer than the usual range alone ${g.better_pct}% of the time (typical miss ${g.miss_guess} against ${g.miss_usual} greenness).`;
  return g.show
    ? <p className="caption">The guess (dashed) starts from the usual range for each coming date and adds today&apos;s gap to usual, taken to halve each month. {how} It shows the
      direction to watch, not a crop model; the weather ahead below says whether rain is likely to help.</p>
    : <p className="caption">Only the usual range ahead is shown. A rough guess (today&apos;s gap to usual, halving each month) was tested here and did not beat the usual range
      alone: {how}</p>;
}

// Re-read pace and the weather allowance, in a few words.
function PaceWords({ p }: { p?: RegionPace }) {
  if (!p) return null;
  const bl = p.backlog;
  return <>
    {p.every_days != null && <>Sample fields are read again every {p.every_days} days{bl && bl.unread > 0 ? ` (stretched while ${bl.unread.toLocaleString()} of ${bl.fields.toLocaleString()} fields wait for their first reading)` : ""}. </>}
    <span title="Open-Meteo's free service allows 10,000 calls a day for the whole app; a long history request counts as many. Change the allowance in Settings.">
      Weather calls today {p.weather_used.toLocaleString()} of {p.weather_budget.toLocaleString()}{p.weather_stopped ? " (Open-Meteo said too many requests: the rest waits for tomorrow)" : ""}.</span>
  </>;
}

// This year laid over the past years, January to December.
const YEAR_COLOURS = ["#1c7ed6", "#e8590c", "#2b8a3e", "#ae3ec9"];
function LayeredChart({ years, height = 220, name, south = false }: { years: LayeredYear[]; height?: number; name: string; south?: boolean }) {
  const option = useMemo(() => (): echarts.EChartsOption => ({
    grid: { left: 34, right: 10, top: 28, bottom: 22 }, legend: { top: 0, textStyle: { fontSize: 10 } },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? v.toFixed(2) : "–") },
    xAxis: { type: "time", min: south ? "2001-07-01" : "2001-01-01", max: south ? "2002-06-30" : "2001-12-31", axisLabel: { fontSize: 10, formatter: "{MMM}" } },
    yAxis: { type: "value", min: 0, max: 1, splitNumber: 2, axisLabel: { fontSize: 10 } },
    series: years.map((y, i) => ({ name: y.label ?? String(y.year), type: "line" as const, connectNulls: true, showSymbol: i === 0, symbolSize: 3,
      color: YEAR_COLOURS[i % YEAR_COLOURS.length], lineStyle: { width: i === 0 ? 2.5 : 1.3, opacity: i === 0 ? 1 : 0.8, color: YEAR_COLOURS[i % YEAR_COLOURS.length] },
      data: y.points.map((p) => [p.x ?? `2001-${p.day}`, p.ndvi]) })),
  }), [years, south]);
  return <EChart option={option} height={height} label={`Greenness by season, ${south ? "July to June" : "January to December"}, ${name}`} />;
}

// What is ahead for one region: the weather for the next 16 days and months, and USDA's production forecasts.
function RegionForecasts({ w, usda, name, country }: { w?: WeatherAhead | null; usda?: UsdaForecast[]; name: string; country: string }) {
  const days = w?.next?.daily ?? [];
  const opt = useMemo(() => (): echarts.EChartsOption => ({
    grid: { left: 36, right: 36, top: 24, bottom: 22 }, legend: { top: 0, textStyle: { fontSize: 10 } },
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: days.map((d) => d.day.slice(5).replace("-", "/")), axisLabel: { fontSize: 10 } },
    yAxis: [{ type: "value", name: "mm", nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 } }, { type: "value", name: "°C", nameTextStyle: { fontSize: 10 }, axisLabel: { fontSize: 10 }, scale: true }],
    series: [{ name: "Rain", type: "bar", color: "#1c7ed6", data: days.map((d) => d.rain) },
      { name: "Temperature", type: "line", yAxisIndex: 1, color: "#e8590c", symbolSize: 3, data: days.map((d) => d.temp) }],
  }), [days]);
  const sign = (v: number | null | undefined, unit = "%") => (v == null ? "–" : `${v > 0 ? "+" : ""}${v}${unit}`);
  const fmt = (v: number | null) => (v == null ? "–" : v.toLocaleString(undefined, { maximumFractionDigits: v < 10 ? 2 : 0 }));
  const monthName = (k: string) => new Date(`${k}-15`).toLocaleDateString(undefined, { month: "short", year: "2-digit" });
  if (!w && !usda?.length) return <p className="small muted">No forecasts read for {name} yet: the weather outlook is read on the next round (daily), USDA&apos;s figures weekly.</p>;
  return (
    <div className="region-grid" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(360px, 1fr))" }}>
      {w && <div>
        <h4>Weather ahead</h4>
        {w.words && <p className="small">{w.words}</p>}
        {days.length > 0 && <EChart option={opt} height={170} label={`Weather forecast for the next 16 days, ${name}`} />}
        {w.months.length > 0 && <div className="scroll"><table className="summary-table small">
          <thead><tr><th>Month</th><th className="num">Rain</th><th className="num">Usual</th><th className="num">% of usual</th><th className="num">Temperature against normal</th></tr></thead>
          <tbody>{w.months.map((m) => <tr key={m.month}><td>{monthName(m.month)}</td><td className="num">{m.rain_mm ?? "–"} mm</td><td className="num">{m.usual_mm ?? "–"} mm</td>
            <td className="num" style={{ color: m.rain_pct != null && m.rain_pct < 80 ? VERDICT_COLOUR.browner : m.rain_pct != null && m.rain_pct > 125 ? "#1c7ed6" : undefined }}>{m.rain_pct != null ? `${m.rain_pct}%` : "–"}</td>
            <td className="num">{sign(m.temp_diff, " °C")}</td></tr>)}</tbody></table></div>}
        <p className="caption">Next 16 days: Open-Meteo&apos;s forecast. Months: ECMWF&apos;s seasonal forecast (SEAS5, average of its runs) through Open-Meteo, against
          {w.months.some((m) => m.own_normal) ? " the model's own normal for the month" : " the 1991-2020 normal at this point"}. Seasonal forecasts are a lean, not a promise: they are right
          more often than chance, not every time.{w.error ? ` Not read: ${w.error}.` : ""}</p>
      </div>}
      {usda && usda.length > 0 && <div>
        <h4>USDA production forecasts</h4>
        <div className="scroll"><table className="summary-table small">
          <thead><tr><th>Crop</th><th>Where</th><th className="num">Season</th><th className="num">Forecast</th><th className="num">On last year</th><th className="num">On 5-year average</th><th className="num">Yield</th></tr></thead>
          <tbody>{usda.map((u) => <tr key={u.commodity} title={u.history.map((h) => `${h.year}: ${fmt(h.production)}`).join(" · ")}>
            <td>{u.commodity}</td><td>{u.where === "EU" ? "European Union" : u.where === country ? "Whole country" : u.where}</td><td className="num">{u.year}/{String(u.year + 1).slice(2)}</td>
            <td className="num">{fmt(u.production)} <span className="muted">{u.unit}</span></td>
            <td className="num" style={{ color: (u.vs_last_pct ?? 0) <= -5 ? VERDICT_COLOUR.browner : (u.vs_last_pct ?? 0) >= 5 ? VERDICT_COLOUR.greener : undefined }}>{sign(u.vs_last_pct)}</td>
            <td className="num">{sign(u.vs_5yr_pct)}</td>
            <td className="num">{u.yield != null ? <>{fmt(u.yield)} <span className="muted">{u.yield_unit}</span>{u.yield_vs_last_pct != null ? ` (${sign(u.yield_vs_last_pct)})` : ""}</> : "–"}</td></tr>)}</tbody>
        </table></div>
        <p className="caption">USDA Foreign Agricultural Service, Production, Supply and Distribution (updated with each monthly WASDE report{usda[0]?.release ? `, latest ${usda[0].release}` : ""}).
          For the whole country (or the EU), not just this region. Season is USDA&apos;s marketing year. Hover a row for the years before.</p>
      </div>}
    </div>);
}

export default function RegionsTab({ view, focus }: { view?: string | null; focus?: string | null }) {
  const s = useSettings();
  const map = useRef<import("maplibre-gl").Map | null>(null);
  const [list, setList] = useState<Awaited<ReturnType<typeof regionList>> | null>(null);
  const [open, setOpen] = useState<string | null>(focus ?? null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [official, setOfficial] = useState<Awaited<ReturnType<typeof officialCheck>> | null>(null);
  const [rules, setRules] = useState<WatchRule[] | null>(null);
  const [levels, setLevels] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [outlook, setOutlook] = useState<PriceOutlook | null>(null);
  // Forecasts on or off (greenness ahead, weather ahead, USDA, price forecasts), remembered.
  const [showAhead, setShowAhead] = useState(true);
  useEffect(() => { try { setShowAhead(localStorage.getItem(AHEAD_KEY) !== "0"); } catch { /* private window */ } }, []);
  const pickAhead = (v: boolean) => { setShowAhead(v); try { localStorage.setItem(AHEAD_KEY, v ? "1" : "0"); } catch { /* not kept */ } };
  const [chartMode, setChartMode] = useState<"year" | "layered">("year");
  // When the list was last read, and whether the last try failed: a tab left open while the app restarted kept
  // showing the old round ("Working: ...") with the error, and stopped looking again.
  const [listAt, setListAt] = useState<Date | null>(null);
  const [listFailed, setListFailed] = useState(0);
  const load = () => regionList()
    .then((d) => { setList(d); setListAt(new Date()); setListFailed(0); setErr(null); })
    .catch((e) => { setErr(errText(e)); setListFailed((n) => n + 1); });
  useEffect(() => {
    load();
    officialCheck().then(setOfficial).catch(() => undefined);
    priceOutlook().then(setOutlook).catch(() => undefined);
    watchRules().then((d) => { setRules(d.rules); setLevels(d.levels); }).catch(() => undefined);
  }, []);
  useEffect(() => { // while a round is running, or after a failed look, look again now and then (the list is big: not too often)
    if (!list?.working && !listFailed) return;
    const t = setTimeout(load, listFailed ? Math.min(120000, 15000 * listFailed) : 30000);
    return () => clearTimeout(t);
  }, [list, listFailed]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (open) regionDetail(open).then(setDetail).catch((e) => setErr(errText(e))); else setDetail(null); }, [open]);
  useEffect(() => {
    const id = view === "checks" ? "watch-rules" : view === "official" ? "official-check" : null;
    if (id && list) setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }), 300);
  }, [view, list]);
  const [under, setUnder] = useState<string>(() => { try { return localStorage.getItem(UNDER_KEY) || "photo"; } catch { return "photo"; } });
  const pickUnder = (u: string) => { setUnder(u); try { localStorage.setItem(UNDER_KEY, u); } catch { /* not kept */ } };
  const raster = useMemo(() => under === "photo" ? { tiles: ESRI_NOW, attribution: ESRI_ATTRIBUTION, maxzoom: 19, over: true, opacity: 1 }
    : under === "s2" ? { tiles: tileUrl("satellite", { map_tiles: s.map_tiles, night_year: s.night_year }), attribution: ATTRIBUTION.satellite, maxzoom: 15, over: true, opacity: 1 }
      : null, [under, s.map_tiles, s.night_year]);
  const num = (name: string) => name.match(/(\d+)$/)?.[1] ?? "";
  // Each sample field: its 200 m square outlined (seen close in), a numbered dot (seen from afar), and the region's box.
  const areas = useMemo(() => {
    const box = detail?.box;
    const boxF = box ? [{ type: "Feature" as const, geometry: { type: "Polygon" as const, coordinates: [[[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]], [box[0], box[1]]]] },
      properties: { key: "box", color: "#ffffff", opacity: 0, line: "#ffffff", lw: 1.5, lo: 0.8, sort: 0, label: `<b>${detail?.name}</b><br/>Where the sample fields are picked from` } }] : [];
    return { key: `${detail?.id}|${(detail?.samples ?? []).map((f) => f.id).join(",")}`, data: { type: "FeatureCollection" as const,
      features: [...boxF, ...(detail?.samples ?? []).map((f) => ({ type: "Feature" as const, geometry: f.geometry, properties: { key: f.id, color: SAMPLE_LINE, opacity: 0.12,
        line: SAMPLE_LINE, lw: 2.5, lo: 1, sort: 1,
        label: `<b>${f.name}</b><br/>${f.kind === "crops" ? "Crops" : "Grassland"} in every yearly map${f.latest ? `<br/>Greenness ${f.latest.ndvi.toFixed(2)} on ${f.latest.day}` : ""}` } }))] } };
  }, [detail]);
  const marks = useMemo<MapMark[]>(() => (detail?.samples ?? []).map((f) => ({ key: f.id, lng: f.lon, lat: f.lat, color: "#2b8a3e", r: 7, text: num(f.name),
    label: `<b>${f.name}</b> (click to zoom in)` })), [detail]); // eslint-disable-line react-hooks/exhaustive-deps
  const fitRegion = (m: import("maplibre-gl").Map, d: Detail) => {
    const pts = d.samples;
    if (pts.length >= 2) {
      const lons = pts.map((f) => f.lon), lats = pts.map((f) => f.lat);
      m.fitBounds([[Math.min(...lons) - 0.05, Math.min(...lats) - 0.05], [Math.max(...lons) + 0.05, Math.max(...lats) + 0.05]], { padding: 40, duration: 0, maxZoom: 14 });
    } else if (pts.length === 1) m.jumpTo({ center: [pts[0].lon, pts[0].lat], zoom: 15 });
    else { const [w, so, e, n] = d.box; m.fitBounds([[w, so], [e, n]], { padding: 30, duration: 0 }); }
  };
  useEffect(() => { if (detail && map.current) fitRegion(map.current, detail); }, [detail]); // eslint-disable-line react-hooks/exhaustive-deps
  const run = () => { setBusy("Starting…"); runRegions().then((d) => { setBusy(d.started ? null : "A round is already running."); load(); }).catch((e) => setBusy(errText(e))); };
  const allRegions = list?.regions ?? [];
  const groups = list?.groups ?? GROUPS;
  const [fGroup, setFGroup] = useState(""), [fCountry, setFCountry] = useState(""), [fCrop, setFCrop] = useState(""), [fLook, setFLook] = useState(""), [fText, setFText] = useState("");
  const [fWatered, setFWatered] = useState("");
  const groupOf = (r: RegionSignal) => r.group ?? (r.country === "NZL" ? "New Zealand" : "Elsewhere");
  const lookOf = (r: RegionSignal) => r.verdict ?? "waiting";
  const cropChoices = useMemo(() => [...new Map(allRegions.flatMap((r) => r.crops ?? []).map((c) => [c.id, c.name])).entries()].sort((a, b) => a[1].localeCompare(b[1])), [allRegions]);
  const countryChoices = useMemo(() => [...new Map(allRegions.filter((r) => !fGroup || groupOf(r) === fGroup).map((r) => [r.country, r.country_name ?? r.country])).entries()]
    .sort((a, b) => a[1].localeCompare(b[1])), [allRegions, fGroup]); // eslint-disable-line react-hooks/exhaustive-deps
  const regions = allRegions.filter((r) => (!fGroup || groupOf(r) === fGroup) && (!fCountry || r.country === fCountry)
    && (!fCrop || (r.crops ?? []).some((c) => c.id === fCrop)) && (!fLook || lookOf(r) === fLook)
    && (!fWatered || (fWatered === "yes") === !!r.irrigated)
    && (!fText || `${r.name} ${r.grows ?? ""} ${r.country_name ?? ""}`.toLowerCase().includes(fText.toLowerCase())));
  const filtered = regions.length !== allRegions.length;
  const lookCount = (k: string) => allRegions.filter((r) => lookOf(r) === k).length;
  const inGroup = (g: string) => regions.filter((r) => groupOf(r) === g);
  const others = regions.filter((r) => !groups.includes(groupOf(r)));
  // Inside a continent: a heading per country with more than one region, the rest together after them.
  const byCountry = (rs: RegionSignal[]) => {
    const m = new Map<string, RegionSignal[]>();
    for (const r of rs) m.set(r.country, [...(m.get(r.country) ?? []), r]);
    const many = [...m.values()].filter((v) => v.length > 1).sort((a, b) => b.length - a.length || (a[0].country_name ?? "").localeCompare(b[0].country_name ?? ""));
    const single = [...m.values()].filter((v) => v.length === 1).flat();
    return { many, single };
  };
  const tally = (rs: RegionSignal[]) => {
    const b = rs.filter((r) => r.verdict === "browner").length, g = rs.filter((r) => r.verdict === "greener").length;
    return <span className="muted small" style={{ fontWeight: 400 }}> {rs.length} region{rs.length === 1 ? "" : "s"}
      {b ? <>, <span style={{ color: VERDICT_COLOUR.browner }}>{b} browner</span></> : null}{g ? <>, <span style={{ color: VERDICT_COLOUR.greener }}>{g} greener</span></> : null}</span>;
  };
  const judged = regions.filter((r) => r.verdict === "browner" || r.verdict === "greener" || r.verdict === "usual");
  const names = (v: string) => regions.filter((r) => r.verdict === v).map((r) => r.name);
  // What a region with no chart yet is waiting for, in plain words.
  const waiting = (r: RegionSignal): string => {
    const now = list?.working ?? "";
    if (r.note && !r.fields) return r.note;
    if (!r.fields) return now.includes(r.name) ? "Picking 12 sample fields here now…"
      : "Waiting for its first round: the app picks 12 sample fields here by itself (rounds run 10 minutes after the app starts, then every 6 hours, or press Run a round now). Nothing for you to do.";
    return now.includes(r.name) ? `${r.fields} sample fields picked; reading their satellite pictures now…`
      : `${r.fields} sample fields picked; their satellite pictures are read on the next rounds. The chart appears once a few clear pictures are in.`;
  };
  const tile = (r: RegionSignal) => (
    <div key={r.id} role="button" tabIndex={0} className={`region-tile${open === r.id ? " on" : ""}`} style={{ textAlign: "left", cursor: "pointer" }}
      onClick={() => setOpen(open === r.id ? null : r.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(open === r.id ? null : r.id); } }}>
      <h4>{r.name}</h4>
      {r.grows && <p className="small muted" style={{ margin: "0 0 2px" }}>{r.grows}{r.irrigated ? " · watered" : ""}{r.tree_crop ? " · tree crops: greenness a weak sign" : ""}</p>}
      <SeasonLine s={r.season} />
      {r.line.some((p) => p.ndvi != null) ? <>
        <div style={{ display: "flex", gap: 6, alignItems: "center" }}><div style={{ flex: 1, minWidth: 0 }}><RegionChart r={r} ahead={showAhead} /></div><KeyPct p={r.pct} ahead={showAhead} /></div>
        <p className="small" style={{ margin: "4px 0 0", color: VERDICT_COLOUR[r.verdict ?? ""] }}>
          {r.confidence && <span className={`chip-conf ${confClass(r.confidence)}`}>{CONF_LABEL[r.confidence]}</span>} <b>{r.label}</b></p>
      </> : <p className="small muted" style={{ minHeight: 100 }}>{waiting(r)}</p>}
      {r.check_words ? <p className={`small ${CHECK_CLASS[r.check ?? ""] ?? ""}`} style={{ margin: "2px 0 0" }}>{r.check_words}</p>
        : r.weather?.rain_pct != null && <p className="small muted" style={{ margin: "2px 0 0" }}>Rain in the last 60 days {r.weather.rain_pct}% of normal.</p>}
    </div>);
  return (
    <Guarded>
      <WhatThisShows count={allRegions.length} />
      {list?.summary && allRegions.length > 0 && <WorldSummary sm={list.summary} ahead={showAhead} onOpen={(id) => { setOpen(id); setTimeout(() => document.getElementById("region-detail")?.scrollIntoView({ behavior: "smooth" }), 200); }} />}
      {allRegions.length > 0 && <div className="card" style={{ position: "sticky", top: 58, zIndex: 5, padding: "8px 14px" }}>
        <div className="chips-row small" style={{ margin: 0, gap: 8, flexWrap: "wrap" }} role="group" aria-label="Filter the regions">
          <b>Show</b>
          <select value={fGroup} onChange={(e) => { setFGroup(e.target.value); setFCountry(""); }} aria-label="Continent">
            <option value="">Every continent</option>{groups.map((g) => <option key={g} value={g}>{g}</option>)}</select>
          <select value={fCountry} onChange={(e) => setFCountry(e.target.value)} aria-label="Country">
            <option value="">Every country</option>{countryChoices.map(([c, n]) => <option key={c} value={c}>{n}</option>)}</select>
          <select value={fCrop} onChange={(e) => setFCrop(e.target.value)} aria-label="Crop or farm product">
            <option value="">Every crop</option>{cropChoices.map(([c, n]) => <option key={c} value={c}>{n}</option>)}</select>
          <select value={fLook} onChange={(e) => setFLook(e.target.value)} aria-label="How it looks now">
            <option value="">However it looks</option>
            {([["browner", "Browner than usual"], ["greener", "Greener than usual"], ["usual", "Usual for the date"], ["off_season", "Off season"], ["waiting", "Still being read"]] as const)
              .map(([k, l]) => <option key={k} value={k}>{l} ({lookCount(k)})</option>)}</select>
          <select value={fWatered} onChange={(e) => setFWatered(e.target.value)} aria-label="Watered or rain-fed">
            <option value="">Watered or rain-fed</option><option value="yes">Mostly watered</option><option value="no">Mostly rain-fed</option></select>
          <input type="search" placeholder="Find a region…" value={fText} onChange={(e) => setFText(e.target.value)} style={{ width: 150 }} aria-label="Find a region" />
          <label className="small" title="Greenness ahead on the charts, the weather outlook, USDA's production forecasts and price forecasts">
            <input type="checkbox" checked={showAhead} onChange={(e) => pickAhead(e.target.checked)} /> Show forecasts</label>
          <span className="muted">{filtered ? `${regions.length} of ${allRegions.length} regions` : `${allRegions.length} regions`}</span>
          {filtered && <button className="link" onClick={() => { setFGroup(""); setFCountry(""); setFCrop(""); setFLook(""); setFWatered(""); setFText(""); }}>Show all</button>}
        </div>
        <p className="caption" style={{ margin: "4px 0 0" }}>The filters apply to the map and the region charts below; the world summary above always counts every region.</p>
      </div>}
      {allRegions.length > 0 && <RegionsMap regions={regions} fit={filtered} open={open} onOpen={(id) => { setOpen(id); setTimeout(() => document.getElementById("region-detail")?.scrollIntoView({ behavior: "smooth" }), 200); }} />}
      <div className="card">
        {s.watch_regions === false && <p className="small warn-text">Region signals are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        <div className="chips-row small">
          <button onClick={run} disabled={!!list?.working || s.watch_regions === false}>Run a round now</button>
          <span className="muted">{list?.working ? `Working: ${list.working}… ` : <>{list?.pace?.filling ? "While new sample fields wait for their first reading, rounds run every 20 minutes whenever nobody is using the app. " : null}<QuietRoundWords r={list?.pace?.round} /></>}<PaceWords p={list?.pace} /></span>
          {busy && <span className="muted">{busy}</span>}
        </div>
        {err && <p className="small error">{err}{listFailed && listAt ? ` The figures above are from ${listAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}; trying again shortly.` : ""}</p>}
        {filtered && !regions.length && <p className="small muted">No region matches these filters.</p>}
        {[...groups, ...(others.length ? ["Elsewhere"] : [])].map((g) => {
          const rs = g === "Elsewhere" ? others : inGroup(g);
          if (!rs.length) return null;
          const { many, single } = byCountry(rs);
          const split = many.length > 0 && (many.length > 1 || single.length > 0);
          return <div key={g}><h3>{g === "New Zealand" ? "New Zealand farming regions" : g}{tally(rs)}</h3>
            {!split ? <div className="region-grid" style={TILES}>{rs.map(tile)}</div> : <>
              {many.map((cs) => <div key={cs[0].country}><h4 style={{ margin: "8px 0 4px" }}>{cs[0].country_name ?? cs[0].country}{tally(cs)}</h4>
                <div className="region-grid" style={TILES}>{cs.map(tile)}</div></div>)}
              {single.length > 0 && <div><h4 style={{ margin: "8px 0 4px" }}>Other countries{tally(single)}</h4><div className="region-grid" style={TILES}>{single.map(tile)}</div></div>}
            </>}
          </div>;
        })}
        {s.watch_regions_world === false && <p className="small muted">The other big farming regions round the world are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        <p className="caption">Greenness (NDVI) from Sentinel-2; rain and soil moisture from Open-Meteo&apos;s historical weather (ERA5) at one point in the region. {list?.attribution ?? ""}.</p>
      </div>

      {detail && (
        <div className="card" id="region-detail">
          <h3>{detail.name} <span className="muted small">{detail.samples.length} sample fields, {detail.fields_read} with clear pictures lately</span></h3>
          {detail.grows && <p className="small muted">Mostly {detail.grows.charAt(0).toLowerCase() + detail.grows.slice(1)}.{detail.irrigated ? " Most fields are watered, so greenness here says more about water supply than rain." : ""}{detail.tree_crop ? " Mostly tree crops, which stay green through the harvest: greenness here is a weak sign of how the crop is doing." : ""}</p>}
          <p className="small"><b>{detail.label}</b>{detail.check_words ? <> <span className={CHECK_CLASS[detail.check ?? ""] ?? ""}>{detail.check_words}</span></> : null}</p>
          <SeasonLine s={detail.season} />
          {detail.line.some((p) => p.ndvi != null) && <>
            <div className="chips-row small" style={{ margin: "4px 0" }}>
              <div className="seg small" role="group" aria-label="Chart">
                {([["year", "Last 12 months"], ["layered", "Years laid over each other"]] as const).map(([v, l]) =>
                  <button key={v} className={chartMode === v ? "on" : ""} aria-pressed={chartMode === v} onClick={() => setChartMode(v)}>{l}</button>)}
              </div>
              {chartMode === "year" && showAhead && (detail.ahead?.length ?? 0) > 0 && <span className="muted">Right of the dotted line: the usual range ahead (light grey){detail.guess_check?.show ? " and a rough guess (dashed purple)" : ""}.</span>}
            </div>
            {chartMode === "layered" && (detail.years?.length ?? 0) > 0
              ? <><LayeredChart years={detail.years!} name={detail.name} south={detail.box[1] < 0} />
                <p className="caption">{detail.box[1] < 0
                  ? "Each season's greenness from July to June (south of the equator the growing season runs over the new year, so it is kept in one piece)"
                  : "Each year's greenness from January to December"} (the typical sample field every ten days), this season in bold: the same months side by side, so a
                  season can be set against the last one. The sample fields&apos; pictures go back about three years.</p></>
              : <RegionChart r={detail} height={220} ahead={showAhead} guess={!!detail.guess_check?.show} />}
            {chartMode === "year" && showAhead && (detail.ahead?.length ?? 0) > 0 && <GuessCaption g={detail.guess_check} />}
          </>}
          {detail.weather && <p className="small">Rain in the last 60 days to {detail.weather.to}: {detail.weather.rain_mm} mm against {detail.weather.normal_mm ?? "–"} mm usual
            ({detail.weather.rain_pct ?? "–"}%){detail.weather.soil_words ? `; ${detail.weather.soil_words}` : ""}.</p>}
          {detail.note && <p className="small muted">{detail.note}</p>}
          <div className="chips-row small" style={{ marginBottom: 4 }}>
            <div className="seg small" role="radiogroup" aria-label="Under the sample fields">
              {UNDER.map((u) => <button key={u.id} role="radio" aria-checked={under === u.id} className={under === u.id ? "on" : ""} onClick={() => pickUnder(u.id)}>{u.label}</button>)}
            </div>
            <span className="muted">Numbered dots: the sample fields. Click one, or a name in the table, to zoom in on its 200 m square (outlined in yellow).</span>
          </div>
          <div className="map-box" style={{ height: 420 }}><WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} areas={areas} marks={marks} hideScale ownView
            raster={raster} zoomTo={under === "photo" ? 18 : under === "s2" ? 14 : 0}
            onMark={(key) => { const f = detail.samples.find((x) => x.id === key); if (f) map.current?.flyTo({ center: [f.lon, f.lat], zoom: under === "s2" ? 14 : 16 }); }}
            onMap={(m) => { map.current = m; if (m) fitRegion(m, detail); }} /></div>
          {detail.swaps && detail.swaps.length > 0 && <p className="small muted">Swapped because the land changed: {detail.swaps.slice(0, 5).map((w) =>
            `${w.name} (${w.now === "built" ? "built on" : w.now === "trees" ? "now trees" : w.now === "water" ? "now water" : w.now ? `now ${w.now}` : "no longer farmland"}, ${w.day})`).join("; ")}.</p>}
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>Sample field</th><th>Land</th><th>Picked</th><th className="num" title="0 bare soil, about 0.9 thick growing crops or grass">Greenness</th><th className="num" title="The same square at the same date in the three years before">Usual then</th><th className="num">Clear pictures</th><th></th></tr></thead>
            <tbody>{detail.samples.map((f) => (
              <tr key={f.id}>
                <td><button className="link" onClick={() => map.current?.flyTo({ center: [f.lon, f.lat], zoom: under === "s2" ? 14 : 16 })}>{f.name}</button></td>
                <td>{f.kind === "crops" ? "Crops" : "Grassland"}</td><td>{f.picked}</td>
                <td className="num">{f.latest ? f.latest.ndvi.toFixed(2) : "–"}</td>
                <td className="num">{f.latest?.usual != null ? f.latest.usual.toFixed(2) : "–"}</td>
                <td className="num">{f.clear}</td>
                <td className="chips-row small" style={{ margin: 0 }}>
                  <Link href={`/spotting?tab=thennow&lon=${f.lon.toFixed(5)}&lat=${f.lat.toFixed(5)}&z=16`}>Pictures</Link>
                  <button className="link" title="Drop this sample field (a house, a river, not farmland): another is picked on the next round"
                    onClick={() => { if (confirm(`Swap ${f.name} for another place?`)) dropSample(detail.id, f.id).then(() => regionDetail(detail.id).then(setDetail)).catch((e) => setErr(errText(e))); }}>Swap</button>
                </td>
              </tr>))}</tbody>
          </table></div>
          <p className="caption">Picked from land that was at least 80% crops or grassland in every yearly 10 m land cover map since 2017, never built on, with little
            built-up land or water within about 150 m. Each field&apos;s land is looked at again every month against the newest yearly map; a field that has been built on,
            planted in trees or flooded is swapped for a new one, and its old readings are dropped. {detail.attribution}.</p>
        </div>)}

      {detail && showAhead && <div className="card">
        <h3>What is ahead for {detail.name}</h3>
        <RegionForecasts w={detail.weather_ahead} usda={detail.usda} name={detail.name} country={detail.country} />
      </div>}
      {detail && <Alongside d={detail} outlook={showAhead ? outlook : null} />}

      <div className="card" id="official-check">
        <h3>Built-up land against homes consented</h3>
        {official?.note && <p className="small muted">{official.note}</p>}
        <div className="scroll"><table className="summary-table small">
          <thead><tr><th>District</th><th>Area watched</th><th className="num">Built-up added</th><th className="num">Homes consented</th><th className="num">m² per home</th><th>Check</th></tr></thead>
          <tbody>{(official?.rows ?? []).map((r: OfficialRow) => (
            <tr key={r.district}>
              <td>{r.district}</td><td>{r.area}</td>
              <td className="num">{r.built_added_ha != null ? `${r.built_added_ha.toLocaleString()} ha (${r.built_from}-${r.built_to})` : <span className="muted">not worked out yet</span>}</td>
              <td className="num">{r.homes != null ? `${r.homes.toLocaleString()} (${r.homes_from}-${r.homes_to})` : "–"}</td>
              <td className="num">{r.m2_per_home != null ? r.m2_per_home.toLocaleString() : "–"}</td>
              <td className={CHECK_CLASS[r.check ?? ""] ?? "muted"}>{r.check ? r.words : "waiting for both figures"}</td>
            </tr>))}</tbody>
        </table></div>
        <p className="caption">Built-up land is from the yearly maps in a box around each district&apos;s main growth area; homes are new dwelling units consented in the whole
          district in the two years before the last map, so outlying towns add homes the box does not see. Usual is about 300 to 2,500 m² of new built-up land per home.
          {official?.release ? ` Consents from Stats NZ's ${official.release} release.` : " Consents not downloaded yet."} {official?.attribution ?? ""}.</p>
      </div>

      <div className="card" id="watch-rules">
        <h3>How loud each watch is</h3>
        <div className="scroll"><table className="summary-table small">
          <thead><tr><th>Watch</th><th className="num">Your checks</th><th className="num">Right at high</th><th className="num">Right at medium</th><th className="num">Right at low</th>
            <th>Lets through now</th><th>Set by hand</th></tr></thead>
          <tbody>{(rules ?? []).map((r) => (
            <tr key={r.watch}>
              <td>{r.label}</td><td className="num">{r.checks}</td>
              <td className="num">{r.right_high != null ? `${r.right_high}%` : "–"}</td>
              <td className="num">{r.right_medium != null ? `${r.right_medium}%` : "–"}</td>
              <td className="num">{r.right_low != null ? `${r.right_low}%` : "–"}</td>
              <td title={r.why}>{LEVEL_LABEL[r.lets] ?? r.lets}<div className="muted">{r.set === "auto" ? r.why : "set by hand"}</div></td>
              <td><select value={r.set} onChange={(e) => setWatchRule(r.watch, e.target.value).then((x) => setRules((rs) => (rs ?? []).map((y) => (y.watch === x.watch ? x : y))))}>
                {levels.map((l) => <option key={l} value={l}>{LEVEL_LABEL[l] ?? l}</option>)}</select></td>
            </tr>))}</tbody>
        </table></div>
        <p className="caption">Every ✓ Looks right and ✗ Wrong you give a find counts here. Fewer than 5 checks: medium and high come through. Right under half the time at
          medium: only high. Under half at high too: the watch goes quiet and the Briefing card says so. Right 80% or more at low: low comes through too.</p>
      </div>
    </Guarded>
  );
}
