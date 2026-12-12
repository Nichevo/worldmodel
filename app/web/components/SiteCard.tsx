"use client";

// The fuller map card of a big mine or oil and gas field (/map/site/{layer}): a picture (Wikimedia
// Commons where Wikidata names one, else a satellite square of the spot), output over the years with
// any official outlook dashed, its share of the country's and the world's output, the years from
// discovery to output against the usual, the outline's size, and the port, gas flares and fighting
// or unrest near it.
import type * as echarts from "echarts";
import { useCallback, useEffect, useState } from "react";
import EChart from "@/components/EChart";
import { getWithin, SlowError } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { compact } from "@/lib/format";
import { boe, fieldKindColour } from "@/lib/fields";
import { ESRI_NOW } from "@/lib/maplook";
import { metalColour, tonnes } from "@/lib/mines";

export const SITE_LAYERS = new Set(["big_mines", "big_fields"]);
const SITE_WAIT_MS = 45_000; // a card that has had no answer by then says the server is busy

type Site = {
  layer: string; found: boolean; name?: string; country?: string; country_name?: string; kind?: "mine" | "field";
  image?: { src: string; big?: string; href?: string; caption?: string } | null; lat: number; lon: number;
  series: [number, number][]; outlook: [number, number][]; status?: string | null; owners?: string | null; operator?: string | null;
  note?: string | null; unit?: string; year?: number | null; output?: number | null; metal?: string | null; metal_name?: string;
  field_kind?: string | null; boe_kbd?: number | null; reserves_mboe?: number | null; reserves_year?: number | null; years_left?: number | null;
  forecast?: boolean; grade?: string | null; timeline: [string, number][];
  share?: { world?: number; country?: number; oil_country?: number; oil_world?: number; gas_country?: number; gas_world?: number; oil_year?: number; gas_year?: number };
  lead?: { years: number; typical: number | null; setting_name?: string | null } | null;
  outline?: { shapes: number; ha: number | null; km: number } | null;
  rank?: { n: number; of: string; at: number | null };
  nearby?: { port?: { name: string; km: number }; flares?: { count: number; bcm: number; km: number }; unrest?: { count: number; km: number; days: number } };
};

/** The satellite tile (Esri World Imagery) holding a point, at zoom z. */
function satTile(lat: number, lon: number, z = 14): string {
  const n = 2 ** z;
  const x = Math.floor(((lon + 180) / 360) * n);
  const r = (lat * Math.PI) / 180;
  const y = Math.floor(((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2) * n);
  return ESRI_NOW.replace("{z}", String(z)).replace("{x}", String(x)).replace("{y}", String(y));
}

const pct = (v?: number) => (typeof v === "number" ? `${v >= 10 ? Math.round(v) : v >= 1 ? v.toFixed(1) : v.toFixed(2)}%` : null);

export default function SiteCard({ layer, at, name }: { layer: string; at: { lng: number; lat: number }; name?: string }) {
  const [s, setS] = useState<Site | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [photoFailed, setPhotoFailed] = useState(false);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    let live = true;
    setS(null);
    setErr(null);
    setPhotoFailed(false);
    getWithin<Site>(`/map/site/${layer}`, { lat: at.lat.toFixed(5), lon: at.lng.toFixed(5), name }, SITE_WAIT_MS)
      .then((d) => { if (live) setS(d); })
      .catch((e) => {
        if (live) setErr(e instanceof SlowError ? `The server is busy: ${e.message}.` : "Could not ask the server for more about it.");
      });
    return () => { live = false; };
  }, [layer, at.lat, at.lng, name, tries]);

  const option = useCallback((): echarts.EChartsOption => {
    if (!s) return {};
    const ink = cssVar("--ink-2"), grid = cssVar("--border");
    const colour = s.kind === "mine" ? metalColour(s.metal) : fieldKindColour(s.field_kind);
    const years = [...new Set([...s.series.map((p) => p[0]), ...s.outlook.map((p) => p[0])])].sort((a, b) => a - b);
    const had = new Map(s.series.map((p) => [p[0], p[1]]));
    const ahead = new Map(s.outlook.map((p) => [p[0], p[1]]));
    const fmt = (v: number) => (s.kind === "mine" ? compact(v) : `${compact(v)}`);
    const series: echarts.SeriesOption[] = [];
    if (s.series.length) series.push({ type: "bar", name: s.kind === "mine" ? "Output" : "Output (thousand boe/d)", data: years.map((y) => had.get(y) ?? null),
      color: colour, barMaxWidth: 12 });
    if (s.outlook.length) series.push({ type: "line", name: "Expected (official outlook)", data: years.map((y) => ahead.get(y) ?? null), showSymbol: false,
      lineStyle: { type: "dashed", width: 1.6 }, color: colour });
    return {
      animation: false, grid: { left: 40, right: 8, top: s.outlook.length && s.series.length ? 22 : 8, bottom: 22 },
      legend: s.outlook.length && s.series.length ? { top: 0, textStyle: { color: ink, fontSize: 10 }, itemHeight: 6 } : undefined,
      tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? (s.kind === "mine" ? tonnes(v, s.unit) : boe(v)) : "–") },
      xAxis: { type: "category", data: years.map(String), axisLabel: { color: ink, fontSize: 10 }, axisLine: { lineStyle: { color: grid } } },
      yAxis: { type: "value", axisLabel: { color: ink, fontSize: 10, formatter: fmt }, splitLine: { lineStyle: { color: grid, opacity: 0.5 } } },
      series,
    };
  }, [s]);

  if (err) return (
    <p className="small muted" style={{ margin: "4px 0" }}>{err}{" "}
      <button className="small" onClick={() => setTries((n) => n + 1)}>Try again</button></p>);
  if (!s) return <p className="small muted" style={{ margin: "4px 0" }}>Loading more about it…</p>;
  if (!s.found) return null;
  const sh = s.share ?? {};
  const cn = s.country_name ?? "its country";
  const shares = s.kind === "mine"
    ? [pct(sh.country) && `${pct(sh.country)} of ${cn}'s ${s.metal_name?.toLowerCase()} mine output`, pct(sh.world) && `${pct(sh.world)} of the world's`].filter(Boolean)
    : [pct(sh.oil_country) && `${pct(sh.oil_country)} of ${cn}'s oil`, pct(sh.gas_country) && `${pct(sh.gas_country)} of ${cn}'s gas`,
      pct(sh.oil_world) && `${pct(sh.oil_world)} of the world's oil`, pct(sh.gas_world) && `${pct(sh.gas_world)} of the world's gas`].filter(Boolean);
  const sat: { src: string; big?: string; href?: string; caption?: string } = { src: satTile(s.lat, s.lon), caption: "Satellite view of the spot (Esri World Imagery); no photo named in Wikidata" };
  const img = (!photoFailed && s.image) || sat;
  const nb = s.nearby ?? {};
  return (
    <div className="site-card" style={{ marginTop: 6 }}>
      <figure className="map-photo" style={{ margin: "0 0 6px" }}>
        <a href={img.href ?? img.big ?? img.src} target="_blank" rel="noreferrer">
          <img src={img.src} alt={s.name ?? "The site"} loading="lazy" referrerPolicy="no-referrer" onError={() => { if (img !== sat) setPhotoFailed(true); }}
            style={{ width: "100%", maxHeight: 170, objectFit: "cover", borderRadius: 4 }} /></a>
        {img.caption && <figcaption className="small muted">{img.caption}</figcaption>}
      </figure>
      {shares.length > 0 && <p className="small" style={{ margin: "2px 0" }}><b>Share:</b> {shares.join(", ")}
        {s.year ? <span className="muted"> ({s.year}{s.forecast ? ", expected" : ""})</span> : null}</p>}
      {(s.series.length > 1 || s.outlook.length > 1) && (
        <EChart option={option} height={150} label={`${s.name}: output each year${s.outlook.length ? " and the official outlook" : ""}`} />)}
      {s.timeline.length > 0 && (
        <div className="site-timeline small" style={{ display: "flex", gap: 4, alignItems: "center", flexWrap: "wrap", margin: "4px 0" }}>
          {s.timeline.map(([w, y], i) => (
            <span key={w}>{i > 0 && <span className="muted">{` → ${y - s.timeline[i - 1][1]} yrs → `}</span>}<b>{w}</b> {y}</span>))}
        </div>)}
      {s.lead && s.lead.typical !== null && (
        <p className="small muted" style={{ margin: "2px 0" }}>{s.lead.years} years from discovery to first output; the middle {s.lead.setting_name ?? ""} field on the map took {s.lead.typical}.</p>)}
      {s.grade && <p className="small" style={{ margin: "2px 0" }}><b>Ore grade:</b> {s.grade}</p>}
      {s.outline?.ha ? <p className="small" style={{ margin: "2px 0" }}><b>Outline:</b> {Math.round(s.outline.ha).toLocaleString()} ha
        {s.kind === "mine" ? " of pits, heaps and plant (satellite, about 2019)" : ""}</p> : null}
      {(nb.port || nb.flares || nb.unrest) && (
        <p className="small" style={{ margin: "2px 0" }}><b>Near it:</b>{" "}
          {[nb.port && `port of ${nb.port.name} ${nb.port.km} km away`,
            nb.flares && `${nb.flares.count} gas flare${nb.flares.count === 1 ? "" : "s"} within ${nb.flares.km} km (${Math.round(nb.flares.bcm * 1000)} million m³ a year)`,
            nb.unrest && `${nb.unrest.count} events of fighting or unrest within ${nb.unrest.km} km in the last year`].filter(Boolean).join("; ")}</p>)}
    </div>
  );
}
