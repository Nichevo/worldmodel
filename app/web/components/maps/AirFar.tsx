"use client";

// Transport › How far by air: hours from one airport to everywhere reached, on the routes actually flown in the
// last days (OpenSky's list of every flight). A map coloured by hours, a "time map" where distance from the middle
// is hours rather than kilometres, and the quickest way to each country.

import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource } from "maplibre-gl";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import Grid from "@/components/Grid";
import { addDetail, ONLINE_FONTS, quietMapErrors } from "@/lib/basemap";
import { cssVar } from "@/lib/colors";
import { countryShapes } from "@/lib/geo";
import { mapx, type AirFar } from "@/lib/mapextra";
import { useSettings } from "@/lib/settings";
import { startMap } from "@/lib/startmap";

export const BANDS: { upto: number; label: string; color: string }[] = [
  { upto: 5, label: "Under 5 h", color: "#1b7f3b" },
  { upto: 10, label: "5 to 10 h", color: "#7cb342" },
  { upto: 14, label: "10 to 14 h", color: "#f2b705" },
  { upto: 20, label: "14 to 20 h", color: "#e8590c" },
  { upto: Infinity, label: "20 h or more", color: "#a51d2d" },
];
export const bandOf = (h: number) => BANDS.find((b) => h < b.upto) ?? BANDS[BANDS.length - 1];
export const hrs = (h: number) => `${Math.floor(h)} h ${String(Math.round((h % 1) * 60)).padStart(2, "0")}`;

function FarMap({ data, height = 460 }: { data: AirFar | null; height?: number }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const ready = useRef(false);
  const settings = useSettings();
  const paint = useRef<() => void>(() => {});
  paint.current = () => {
    const m = map.current;
    if (!m || !ready.current) return;
    const feats: GeoJSON.Feature[] = (data?.airports ?? []).map((a) => ({ type: "Feature",
      properties: { color: bandOf(a.hours).color, text: `${a.city ?? a.name ?? a.icao} (${a.iata ?? a.icao}): ${hrs(a.hours)}, ${a.changes === 0 ? "direct" : `${a.changes} change${a.changes > 1 ? "s" : ""}`}` },
      geometry: { type: "Point", coordinates: [a.lon, a.lat] } }));
    if (data?.from) feats.push({ type: "Feature", properties: { color: cssVar("--ink"), home: true, text: `${data.from.city ?? data.from.name}: start` },
      geometry: { type: "Point", coordinates: [data.from.lon, data.from.lat] } });
    (m.getSource("ap") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features: feats });
  };
  useEffect(() => {
    if (!el.current) return;
    const m = startMap({
      container: el.current,
      style: { version: 8, glyphs: ONLINE_FONTS, sources: {}, layers: [{ id: "bg", type: "background", paint: { "background-color": cssVar("--surface") } }] },
      center: [170, -5], zoom: 0.9, minZoom: 0.3, maxZoom: 8, dragRotate: false, pitchWithRotate: false,
      attributionControl: { compact: true, customAttribution: "Borders: Natural Earth; flights: OpenSky Network" },
    });
    if (!m) return;
    quietMapErrors(m);
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.current = m;
    m.on("load", async () => {
      const shapes = await countryShapes().catch(() => null);
      if (map.current !== m) return;
      if (shapes) {
        m.addSource("countries", { type: "geojson", data: shapes });
        m.addLayer({ id: "fill", type: "fill", source: "countries", paint: { "fill-color": cssVar("--no-data") } });
        m.addLayer({ id: "line", type: "line", source: "countries", paint: { "line-color": cssVar("--surface"), "line-width": 0.45 } });
      }
      m.addSource("ap", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "ap", type: "circle", source: "ap", paint: {
        "circle-radius": ["case", ["boolean", ["get", "home"], false], 7, 3.5], "circle-color": ["get", "color"],
        "circle-stroke-color": cssVar("--surface"), "circle-stroke-width": 0.8 } });
      const pop = new maplibregl.Popup({ closeButton: false, closeOnClick: false });
      m.on("mousemove", "ap", (e) => { const f = e.features?.[0]; if (f) pop.setLngLat(e.lngLat).setText(String(f.properties?.text ?? "")).addTo(m); });
      m.on("mouseleave", "ap", () => pop.remove());
      ready.current = true;
      paint.current();
      if (shapes) addDetail(m, settings.base_map ?? "online").catch(() => {});
    });
    return () => { ready.current = false; m.remove(); map.current = null; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    paint.current();
    if (data?.from && map.current) map.current.jumpTo({ center: [data.from.lon, 0] });
  }, [data]);
  return <div ref={el} style={{ height, width: "100%", borderRadius: 8, overflow: "hidden", border: "1px solid var(--border)" }}
    role="img" aria-label="Airports coloured by hours away" />;
}

// The time map: the start in the middle, each airport in its compass direction, as far out as the hours it takes.
export function TimeMap({ data, size = 460 }: { data: AirFar; size?: number }) {
  const c = size / 2, pad = 34;
  const most = Math.max(10, ...data.airports.map((a) => a.hours));
  const top = Math.ceil(most / 5) * 5;
  const r = (h: number) => ((c - pad) * h) / top;
  const rings = Array.from({ length: Math.floor(top / 5) }, (_, i) => (i + 1) * 5);
  const big = [...data.airports].filter((a) => a.iata).sort((a, b) => a.hours - b.hours);
  const labelled = new Set(big.filter((_, i) => i % Math.max(1, Math.ceil(big.length / 24)) === 0).map((a) => a.icao));
  return (
    <svg viewBox={`0 0 ${size} ${size}`} width="100%" style={{ maxWidth: size }} role="img" aria-label="Time map: distance from the middle is hours">
      {rings.map((h) => (
        <g key={h}>
          <circle cx={c} cy={c} r={r(h)} fill="none" stroke="var(--border)" />
          <text x={c + 3} y={c - r(h) - 2} fontSize={10} fill="var(--ink-2)">{h} h</text>
        </g>
      ))}
      {["N", "E", "S", "W"].map((d, i) => {
        const a = (i * Math.PI) / 2;
        return <text key={d} x={c + Math.sin(a) * (c - 12)} y={c - Math.cos(a) * (c - 12) + 4} fontSize={11} textAnchor="middle" fill="var(--ink-2)">{d}</text>;
      })}
      {data.airports.map((a) => {
        const t = (a.bearing * Math.PI) / 180, x = c + Math.sin(t) * r(a.hours), y = c - Math.cos(t) * r(a.hours);
        return (
          <g key={a.icao}>
            <circle cx={x} cy={y} r={3} fill={bandOf(a.hours).color}><title>{`${a.city ?? a.name ?? a.icao}: ${hrs(a.hours)}`}</title></circle>
            {labelled.has(a.icao) ? <text x={x + 4} y={y + 3} fontSize={9.5} fill="var(--ink)">{a.city ?? a.iata}</text> : null}
          </g>
        );
      })}
      <circle cx={c} cy={c} r={5} fill="var(--ink)" />
    </svg>
  );
}

export default function AirFarView() {
  const settings = useSettings();
  const [start, setStart] = useState("NZAA");
  const [typed, setTyped] = useState("AKL");
  const [days, setDays] = useState(7);
  const [d, setD] = useState<AirFar | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  useEffect(() => {
    setErr(null);
    mapx.far(start, days, settings.air_change_hours).then(setD).catch((e) => setErr(String(e?.message ?? e)));
  }, [start, days, settings.air_change_hours]);
  const countries = useMemo(() => (d?.countries ?? []).filter((c) => !filter || c.country_name.toLowerCase().includes(filter.toLowerCase())), [d, filter]);
  const byIcao = useMemo(() => new Map((d?.airports ?? []).map((a) => [a.icao, a])), [d]);
  const name = (icao: string) => { const a = byIcao.get(icao) ?? (d?.from?.icao === icao ? d.from : null); return a ? (a.city ?? a.name ?? icao) : icao; };
  return (
    <Grid>
      <div className="card">
        <div className="chips-row small" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <form onSubmit={(e) => { e.preventDefault(); if (typed.trim()) setStart(typed.trim().toUpperCase()); }} style={{ display: "flex", gap: 6, alignItems: "center" }}>
            <label htmlFor="far-from">From airport</label>
            <input id="far-from" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="AKL or NZAA" size={8} />
            <button type="submit">Show</button>
          </form>
          <label>Routes flown in the last{" "}
            <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {[3, 7, 14, 30].map((n) => <option key={n} value={n}>{n} days</option>)}
            </select>
          </label>
          <span className="muted">{settings.air_change_hours} h added per change of plane (<Link href="/settings#routes">Settings</Link>)</span>
        </div>
        {err ? <p className="error">{err}</p> : null}
        {d?.note ? <p className="muted">{d.note}</p> : null}
        {d && !d.note ? (
          <p className="small muted" style={{ margin: "6px 0" }}>
            From {d.from?.city ?? d.from?.name} ({d.from?.iata ?? d.from?.icao}): {d.reached?.toLocaleString()} airports reached on {d.routes?.toLocaleString()} routes flown
            {d.days.length ? ` (${d.days[0]} to ${d.days[d.days.length - 1]})` : ""}. Flying time at {d.cruise_kmh} km/h plus {d.leg_extra_h} h per flight for take-off and landing.
          </p>
        ) : null}
        <div className="chips-row small" style={{ gap: 10 }}>
          {BANDS.map((b) => <span key={b.label}><span style={{ display: "inline-block", width: 10, height: 10, borderRadius: 5, background: b.color, marginRight: 4 }} />{b.label}</span>)}
        </div>
      </div>
      <div className="card"><h3 style={{ marginTop: 0 }}>Where you can get to, and how long it takes</h3><FarMap data={d} /></div>
      {d && d.airports.length ? (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Time map</h3>
          <p className="small muted" style={{ marginTop: 0 }}>Each airport sits in its compass direction from the start, as far out as the hours it takes, so places that are near but badly connected drift outwards.</p>
          <TimeMap data={d} />
        </div>
      ) : null}
      {d && d.countries?.length ? (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Quickest to each country</h3>
          <input placeholder="Filter countries" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ marginBottom: 6 }} />
          <table className="table small">
            <thead><tr><th>Country</th><th>Hours</th><th>Changes</th><th>Airport</th><th>Way</th></tr></thead>
            <tbody>
              {countries.map((c) => {
                const a = byIcao.get(c.airport);
                return (
                  <tr key={c.country}>
                    <td>{c.country_name}</td>
                    <td><span style={{ color: bandOf(c.hours).color, fontWeight: 600 }}>{hrs(c.hours)}</span></td>
                    <td>{c.changes === 0 ? "Direct" : c.changes}</td>
                    <td>{c.name ?? c.airport}</td>
                    <td className="muted">{a ? a.path.map(name).join(" › ") : ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </Grid>
  );
}
