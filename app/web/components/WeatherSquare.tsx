"use client";

// The map's Weather by month layer: the Layers panel's choices (what to show, how to colour it) and the card
// for a clicked half-degree square: a round chart of the twelve months of the year picked, with the 1991-2020
// normal drawn round it, the year's total, the months furthest from normal, bars instead of the circle, and
// every year's total since the first held.

import { useEffect, useMemo, useState } from "react";

import CardAsk from "@/components/CardAsk";
import { openAsk } from "@/lib/ai";
import { setMapMonth, useMapMonth } from "@/lib/mapMonth";
import { saveSettings, useSettings } from "@/lib/settings";
import {
  MONTHS, WG_MEASURES, placeName, wgChoices, wgMeasure, wgShow, wgSquare, wgTotal, wgValue,
  type WgChoices, type WgMeasure, type WgShow, type WgSquare,
} from "@/lib/weatherGrid";

export function useWgChoices(on: boolean): WgChoices | null {
  const [got, setGot] = useState<WgChoices | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    wgChoices().then((c) => live && setGot(c)).catch(() => live && setGot(null));
    return () => { live = false; };
  }, [on]);
  return on ? got : null;
}

export default function WeatherGridPick() {
  const s = useSettings();
  const c = useWgChoices(true);
  const measure = wgMeasure(s.weather_grid_measure);
  const show = wgShow(s.weather_grid_show);
  const m = c?.measures.find((x) => x.id === measure);
  return (
    <div className="small">
      <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginBottom: 6 }} role="group" aria-label="What the squares show">
        {WG_MEASURES.map((id) => {
          const x = c?.measures.find((y) => y.id === id);
          return (
            <button key={id} className={`small${id === measure ? " on" : ""}`} aria-pressed={id === measure}
              title={x ? `${x.about}${x.loaded ? `, ${x.first} to ${x.last}` : " (not loaded yet)"}` : undefined}
              onClick={() => saveSettings({ weather_grid_measure: id })}>
              {x?.name ?? id}{x && !x.loaded ? " (not yet)" : ""}
            </button>);
        })}
      </div>
      <label>Colour by{" "}
        <select className="small" value={show} onChange={(e) => saveSettings({ weather_grid_show: e.target.value as WgShow })}>
          <option value="normal">{measure === "drought" ? "the index (already against usual)" : "against the month's 1991-2020 normal"}</option>
          <option value="value">the month's own figure</option>
        </select>
      </label>
      {m && show === "normal" && m.loaded && !m.normals && measure !== "drought" && (
        <p className="small error">The normal needs 20 of the years 1991-2020; until a few more refreshes collect them, colour by the month's own figure.</p>)}
      {c?.note && <p className="small muted">{c.note}</p>}
      <p className="caption">{m?.about ?? ""}. Half-degree squares (about 55 km), the month on the month bar under the map. Click a square
        for its year round the clock against the normal. {c?.source ?? "ERA5 monthly means (Copernicus)"}.</p>
    </div>
  );
}

// ---------------------------------------------------------------------------------------------- the card
const BLUE = "#2166ac";

function Round({ year, normal, unit, at, onMonth }: { year: (number | null)[]; normal: (number | null)[] | null; unit: string;
  at: number | null; onMonth: (i: number) => void }) {
  const size = 300, cx = size / 2, cy = size / 2, R0 = 26, R1 = 108;
  const vals = [...year, ...(normal ?? [])].filter((v): v is number => v !== null);
  const signed = unit === "°C" || unit === "index";
  const lo = signed ? Math.min(0, ...vals) : 0;
  const hi = Math.max(lo + 1, ...vals);
  const r = (v: number) => (signed ? R0 + ((v - lo) / (hi - lo)) * (R1 - R0) : R0 + Math.sqrt(Math.max(0, v) / hi) * (R1 - R0));
  const ang = (i: number) => ((-90 + i * 30 + 15) * Math.PI) / 180;
  const pt = (i: number, v: number) => [cx + r(v) * Math.cos(ang(i)), cy + r(v) * Math.sin(ang(i))];
  const poly = (arr: (number | null)[]) => arr.map((v, i) => (v === null ? null : pt(i, v).map((z) => z.toFixed(1)).join(","))).filter(Boolean).join(" ");
  const rings = signed ? [lo, (lo + hi) / 2, hi].map((v) => Math.round(v * 10) / 10)
    : [hi / 16, hi / 4, hi].map((v) => (v >= 10 ? Math.round(v / 10) * 10 : Math.round(v)));
  return (
    <svg viewBox={`0 0 ${size} ${size}`} style={{ width: "100%", maxWidth: 330, display: "block", margin: "0 auto" }} role="img"
      aria-label="Months round the circle, this year against the normal">
      {rings.map((g) => (
        <g key={g}>
          <circle cx={cx} cy={cy} r={r(g)} fill="none" stroke="var(--line, #ccd)" strokeDasharray="3 3" />
          <text x={cx} y={cy + r(g) - 2} fontSize={8} textAnchor="middle" fill="var(--muted, #678)">{wgValue(g, unit)}</text>
        </g>))}
      <circle cx={cx} cy={cy} r={R1 + 6} fill="none" stroke="var(--muted, #678)" strokeDasharray="2 4" />
      {MONTHS.map((m, i) => {
        const a = ang(i) - Math.PI / 12;
        const lx = cx + (R1 + 22) * Math.cos(ang(i)), ly = cy + (R1 + 22) * Math.sin(ang(i));
        return (
          <g key={m}>
            <line x1={cx + R0 * Math.cos(a)} y1={cy + R0 * Math.sin(a)} x2={cx + (R1 + 6) * Math.cos(a)} y2={cy + (R1 + 6) * Math.sin(a)} stroke="var(--line, #dde)" />
            <text x={lx} y={ly + 4} textAnchor="middle" fontSize={11} fontWeight={i === at ? 700 : 500} fill={i === at ? "#e8590c" : "currentColor"}
              style={{ cursor: "pointer" }} onClick={() => onMonth(i)}><title>Show {m} on the map</title>{m}</text>
          </g>);
      })}
      {normal && <polygon points={poly(normal)} fill="none" stroke="currentColor" strokeWidth={1.3} opacity={0.75} />}
      <polygon points={poly(year)} fill={BLUE} fillOpacity={0.16} stroke={BLUE} strokeWidth={2.2} />
      {year.map((v, i) => {
        if (v === null) return null;
        const [x, y] = pt(i, v);
        const [ox, oy] = [cx + (r(v) + 11) * Math.cos(ang(i)), cy + (r(v) + 11) * Math.sin(ang(i))];
        return (
          <g key={i} style={{ cursor: "pointer" }} onClick={() => onMonth(i)}>
            <circle cx={x} cy={y} r={i === at ? 4 : 2.5} fill={i === at ? "#e8590c" : BLUE} />
            <text x={ox} y={oy + 3} textAnchor="middle" fontSize={9} fontWeight={600} fill="currentColor"
              stroke="var(--surface, #fff)" strokeWidth={2.5} paintOrder="stroke">{unit === "°C" ? v.toFixed(1) : unit === "index" ? v.toFixed(1) : Math.round(v)}</text>
            <title>{MONTHS[i]}: {wgValue(v, unit)}{normal?.[i] != null ? `, normal ${wgValue(normal[i], unit)}` : ""}</title>
          </g>);
      })}
    </svg>
  );
}

function Bars({ year, normal, unit }: { year: (number | null)[]; normal: (number | null)[] | null; unit: string }) {
  const vals = [...year, ...(normal ?? [])].filter((v): v is number => v !== null);
  const lo = Math.min(0, ...vals), hi = Math.max(1e-9, ...vals);
  const w = (v: number) => `${Math.max(0, ((v - lo) / (hi - lo)) * 100)}%`;
  return (
    <div className="small" style={{ display: "grid", gridTemplateColumns: "2.6em 1fr 4.2em", gap: "2px 6px", alignItems: "center" }}>
      {MONTHS.map((m, i) => (
        <div key={m} style={{ display: "contents" }}>
          <span>{m}</span>
          <span style={{ position: "relative", height: 12 }}>
            {year[i] !== null && <i style={{ position: "absolute", left: 0, top: 2, height: 8, width: w(year[i]!), background: BLUE, borderRadius: 2 }} />}
            {normal?.[i] != null && <i style={{ position: "absolute", left: w(normal[i]!), top: 0, height: 12, width: 2, background: "currentColor" }} title="1991-2020 normal" />}
          </span>
          <span style={{ textAlign: "right" }}>{wgValue(year[i], unit)}</span>
        </div>))}
    </div>
  );
}

function Totals({ sq, year, onYear }: { sq: WgSquare; year: string; onYear: (y: string) => void }) {
  const pts = Object.entries(sq.years).map(([y, v]) => [+y, wgTotal(v, sq.kind)] as const).filter((p): p is readonly [number, number] => p[1] !== null);
  if (pts.length < 3) return null;
  const W = 300, H = 60, x0 = pts[0][0], x1 = pts[pts.length - 1][0];
  const lo = Math.min(...pts.map((p) => p[1])), hi = Math.max(...pts.map((p) => p[1]));
  const X = (y: number) => 4 + ((y - x0) / Math.max(1, x1 - x0)) * (W - 8), Y = (v: number) => H - 6 - ((v - lo) / Math.max(1e-9, hi - lo)) * (H - 14);
  const nt = sq.normal && sq.normal.every((v) => v !== null) ? wgTotal(sq.normal, sq.kind) : null;
  return (
    <div>
      <div className="small muted" style={{ marginTop: 6 }}>{sq.kind === "amount" ? "Each year's total" : "Each year's average"}, {x0} to {x1} (click a year)</div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", display: "block" }}>
        {nt !== null && nt >= lo && nt <= hi && <line x1={0} x2={W} y1={Y(nt)} y2={Y(nt)} stroke="currentColor" strokeDasharray="3 3" opacity={0.5} />}
        <polyline points={pts.map(([y, v]) => `${X(y)},${Y(v)}`).join(" ")} fill="none" stroke={BLUE} strokeWidth={1.5} />
        {pts.map(([y, v]) => (
          <circle key={y} cx={X(y)} cy={Y(v)} r={String(y) === year ? 3.5 : 2} fill={String(y) === year ? "#e8590c" : BLUE} style={{ cursor: "pointer" }}
            onClick={() => onYear(String(y))}><title>{y}: {wgValue(v, sq.unit)}</title></circle>))}
      </svg>
    </div>
  );
}

export function WeatherSquareCard({ point, onClose }: { point: [number, number]; onClose: () => void }) {
  const s = useSettings();
  const { month } = useMapMonth();
  const [measure, setMeasure] = useState<WgMeasure>(wgMeasure(s.weather_grid_measure));
  useEffect(() => { setMeasure(wgMeasure(s.weather_grid_measure)); }, [s.weather_grid_measure]);
  const [got, setGot] = useState<WgSquare | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [bars, setBars] = useState(false);
  const [year, setYear] = useState(month.slice(0, 4));
  useEffect(() => { setYear(month.slice(0, 4)); }, [month]);
  useEffect(() => {
    let live = true;
    setGot(null); setError(null);
    wgSquare(point[1], point[0], measure).then((g) => live && setGot(g)).catch((e) => live && setError(String(e?.message ?? e)));
    return () => { live = false; };
  }, [point, measure]);
  const years = useMemo(() => Object.keys(got?.years ?? {}).sort(), [got]);
  const shownYear = got && !got.years[year] && years.length ? years[years.length - 1] : year;
  const vals = got?.years[shownYear] ?? Array(12).fill(null);
  const at = shownYear === month.slice(0, 4) ? +month.slice(5, 7) - 1 : null;
  const total = got ? wgTotal(vals, got.kind) : null;
  const normalTotal = got?.normal && got.normal.every((v) => v !== null) ? wgTotal(got.normal, got.kind) : null;
  const diffs = got?.normal ? vals.map((v: number | null, i: number) => (v !== null && got.normal![i] !== null ? v - got.normal![i]! : null)) : [];
  const ranked = diffs.map((d: number | null, i: number) => ({ d, i })).filter((x: { d: number | null }) => x.d !== null) as { d: number; i: number }[];
  const most = ranked.length ? ranked.reduce((a, b) => (b.d > a.d ? b : a)) : null;
  const least = ranked.length ? ranked.reduce((a, b) => (b.d < a.d ? b : a)) : null;
  const pct = total !== null && normalTotal ? Math.round((total / normalTotal) * 100) : null;
  const where = got ? placeName(got.lat, got.lon) : "";
  const ask = () => got && openAsk({
    title: `${got.name} by month at ${where}`, parts: [{
      key: "wg", kind: "data", label: `${got.name} (${got.unit}) by month at the half-degree square ${where}, every year held, and the 1991-2020 normal`,
      text: ["Year," + MONTHS.join(","), ...(got.normal ? [`1991-2020 normal,${got.normal.map((v) => v ?? "").join(",")}`] : []),
        ...years.map((y) => `${y},${got.years[y].map((v) => v ?? "").join(",")}`)].join("\n"),
    }],
  });
  const recent = years.slice(-4);
  return (
    <div className="wx-card" onMouseDown={(e) => e.stopPropagation()} onWheel={(e) => e.stopPropagation()}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 8 }}>
        <b>{got ? `${got.name} at ${where}` : "This square"}</b>
        <span style={{ display: "flex", gap: 6, alignItems: "center" }}>
          {got?.years && years.length > 0 && <CardAsk onAsk={ask} />}
          <button className="link small" onClick={onClose} aria-label="Close">Close</button>
        </span>
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 4, margin: "4px 0" }}>
        <select className="small" value={measure} onChange={(e) => setMeasure(e.target.value as WgMeasure)} aria-label="Measure">
          {WG_MEASURES.map((id) => <option key={id} value={id}>{{ rain: "Rain", temp: "Temperature", snow: "Snow", sun: "Sunshine", soil: "Soil moisture", wind: "Wind", humid: "Humidity", drought: "Drought index" }[id]}</option>)}
        </select>
        {recent.map((y) => <button key={y} className={`small${y === shownYear ? " on" : ""}`} aria-pressed={y === shownYear} onClick={() => setYear(y)}>{y}</button>)}
        {years.length > 4 && (
          <select className="small" value={shownYear} onChange={(e) => setYear(e.target.value)} aria-label="Year">
            {[...years].reverse().map((y) => <option key={y} value={y}>{y}</option>)}
          </select>)}
        <button className="small" onClick={() => setBars(!bars)}>{bars ? "Show as circle" : "Show as bars"}</button>
      </div>
      {error && <p className="error small">This square did not load: {error}</p>}
      {!got && !error && <p className="small muted">Reading…</p>}
      {got && !years.length && <p className="small">{got.note ?? "Nothing held for this square yet."}</p>}
      {got && years.length > 0 && (
        <>
          {pct !== null && got.kind === "amount" && <p className="small" style={{ margin: "2px 0" }}><b>{shownYear} was {pct}% of normal</b></p>}
          {bars ? <Bars year={vals} normal={got.normal} unit={got.unit} />
            : <Round year={vals} normal={got.normal} unit={got.unit} at={at} onMonth={(i) => setMapMonth(`${shownYear}-${String(i + 1).padStart(2, "0")}`)} />}
          <div className="small" style={{ display: "flex", flexWrap: "wrap", gap: "4px 14px", marginTop: 4 }}>
            <span><i style={{ display: "inline-block", width: 14, height: 3, background: BLUE, verticalAlign: "middle", marginRight: 4 }} />
              {shownYear}: <b>{total !== null ? wgValue(total, got.unit) : "part year"}</b>{got.kind === "amount" ? "" : " average"}</span>
            {got.normal && <span><i style={{ display: "inline-block", width: 14, height: 3, background: "currentColor", verticalAlign: "middle", marginRight: 4 }} />
              1991-2020: <b>{normalTotal !== null ? wgValue(normalTotal, got.unit) : "–"}</b></span>}
            {most && most.d > 0 && <span>Most above normal: <b>{MONTHS[most.i]} {got.unit === "°C" ? "+" + most.d.toFixed(1) : "+" + Math.round(most.d)}</b></span>}
            {least && least.d < 0 && <span>Most below: <b>{MONTHS[least.i]} {got.unit === "°C" ? least.d.toFixed(1) : Math.round(least.d)}</b></span>}
          </div>
          <Totals sq={got} year={shownYear} onYear={setYear} />
          <p className="caption">The square about {got.km} km by {got.km_across} km round {where}. {got.about}. Click a month to show it on the map.
            {" "}{got.source ?? ""}{got.from === "open-meteo" ? " Read once from Open-Meteo and kept; the map squares come once a refresh has the Copernicus grids." : ""}</p>
        </>
      )}
    </div>
  );
}
