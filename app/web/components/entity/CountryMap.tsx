"use client";

// "On the map" on a country's Overview: its shape with the earthquakes of the last 30 days and its biggest cities. Drawn
// once as a plain picture, so it is there at once; "Open on the map" has everything else.
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { api, get, type CityRow } from "@/lib/api";
import { dayText, localDay } from "@/lib/format";
import { countryShapes, countryShapesFine } from "@/lib/geo";
import { useSettings } from "@/lib/settings";

type Ring = number[][];
type View = { west: number; east: number; south: number; north: number; zoom: number; w: number; h: number; x: (lon: number) => number; y: (lat: number) => number; land: string; others: string };
type Quake = { lon: number; lat: number; mag: number; date: string; name: string };

const W = 420; // the picture's own width; it scales to the card
const near = (lon: number, to: number) => { let x = lon; while (x - to > 180) x -= 360; while (to - x > 180) x += 360; return x; };
const polygons = (g: GeoJSON.Geometry | null): Ring[] => (g?.type === "Polygon" ? [g.coordinates[0]] : g?.type === "MultiPolygon" ? g.coordinates.map((p) => p[0]) : []);
const box = (r: Ring) => r.reduce((b, [x, y]) => [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)], [Infinity, Infinity, -Infinity, -Infinity]);
const area = (r: Ring) => Math.abs(r.reduce((a, p, i) => { const q = r[(i + 1) % r.length]; return a + p[0] * q[1] - q[0] * p[1]; }, 0) / 2) * Math.cos(((r[0]?.[1] ?? 0) * Math.PI) / 180);

// The country's main land fills the picture: its largest piece and those near it, so France is not drawn with French Guiana.
function viewOf(fc: GeoJSON.FeatureCollection, id: string): View | null {
  const of = (f: GeoJSON.Feature) => (f.properties as { iso3?: string } | null)?.iso3;
  const mine = fc.features.filter((f) => of(f) === id).flatMap((f) => polygons(f.geometry)).sort((a, b) => area(b) - area(a));
  if (!mine.length) return null;
  const at = (box(mine[0])[0] + box(mine[0])[2]) / 2, most = area(mine[0]);
  const moved = (r: Ring): Ring => r.map(([x, y]) => [near(x, at), y]);
  let b = box(moved(mine[0]));
  for (const r of mine.slice(1).map(moved)) {
    const c = box(r), size = Math.hypot(b[2] - b[0], b[3] - b[1]);
    const gap = Math.hypot(Math.max(0, c[0] - b[2], b[0] - c[2]), Math.max(0, c[1] - b[3], b[1] - c[3]));
    if (gap <= size * (area(r) > most * 0.01 ? 0.5 : 0.08)) b = [Math.min(b[0], c[0]), Math.min(b[1], c[1]), Math.max(b[2], c[2]), Math.max(b[3], c[3])];
  }
  const cos = Math.max(0.2, Math.cos((((b[1] + b[3]) / 2) * Math.PI) / 180));
  const wide = Math.max((b[2] - b[0]) * cos, 0.05), high = Math.max(b[3] - b[1], 0.05);
  const h = Math.round(W * Math.min(1.12, Math.max(0.6, high / wide)));
  const k = Math.min((W - 44) / wide, (h - 44) / high), midX = (b[0] + b[2]) / 2, midY = (b[1] + b[3]) / 2;
  const x = (lon: number) => W / 2 + (near(lon, midX) - midX) * cos * k, y = (lat: number) => h / 2 - (lat - midY) * k;
  const path = (r: Ring) => `M${r.map((p) => `${x(p[0]).toFixed(1)} ${y(p[1]).toFixed(1)}`).join("L")}Z`;
  const spanX = W / 2 / (cos * k), spanY = h / 2 / k;
  const inView = (r: Ring) => { const c = box(r.map(([lon, lat]) => [near(lon, midX), lat])); return c[2] > midX - spanX && c[0] < midX + spanX && c[3] > midY - spanY && c[1] < midY + spanY && c[2] - c[0] < 180; };
  return { west: midX - spanX, east: midX + spanX, south: Math.max(-90, midY - spanY), north: Math.min(90, midY + spanY), w: W, h, x, y,
    zoom: Math.max(1, Math.log2((k * 360) / 512) + 0.6),
    land: mine.filter(inView).map(path).join(""), others: fc.features.filter((f) => of(f) !== id).flatMap((f) => polygons(f.geometry)).filter(inView).map(path).join("") };
}

// The biggest cities' names, each where it covers neither another name nor the edge.
function named(cities: CityRow[], v: View) {
  const taken = cities.map((c) => [v.x(c.lon) - 4, v.y(c.lat) - 4, v.x(c.lon) + 4, v.y(c.lat) + 4]); // the dots themselves
  return cities.map((c) => {
    const cx = v.x(c.lon), cy = v.y(c.lat), long = c.name.length * 7.4;
    const spots: [number, number, "start" | "end"][] = [[cx + 7, cy + 5, "start"], [cx - 7, cy + 5, "end"], [cx + 5, cy - 6, "start"], [cx + 5, cy + 17, "start"], [cx - 5, cy - 6, "end"]];
    const free = spots.find(([tx, ty, side]) => {
      const b = [side === "start" ? tx : tx - long, ty - 12, side === "start" ? tx + long : tx, ty + 3];
      if (b[0] < 3 || b[2] > v.w - 3 || b[1] < 2 || b[3] > v.h - 2 || taken.some((t) => b[0] < t[2] && b[2] > t[0] && b[1] < t[3] && b[3] > t[1])) return false;
      taken.push(b);
      return true;
    });
    return { c, cx, cy, at: free };
  }).filter((l) => l.cx > 0 && l.cx < v.w && l.cy > 0 && l.cy < v.h);
}

export default function CountryMap({ entity, name }: { entity: string; name: string }) {
  const s = useSettings();
  const [v, setV] = useState<View | null | undefined>(undefined);
  const [quakes, setQuakes] = useState<Quake[] | null>(null); // null: not known (no earthquakes loaded yet)
  const [cities, setCities] = useState<CityRow[]>([]);
  const [on, setOn] = useState({ quakes: true, cities: true });
  const least = entity === "NZL" ? 3.5 : Math.max(4.5, s.map_quake_min); // GeoNet adds small ones round New Zealand
  useEffect(() => {
    let live = true;
    // A small country's outline is only a few straight lines in the world map's shapes: draw the finer ones.
    countryShapes().then(async (fc) => {
      const v1 = viewOf(fc, entity);
      if (!live) return;
      if (v1 && v1.land.length > 1500) { setV(v1); return; }
      const v2 = await countryShapesFine().then((f) => viewOf(f, entity)).catch(() => null);
      if (live) setV(v2 ?? v1);
    }).catch(() => live && setV(null));
    api.cities({ country: entity, limit: 8 }).then((r) => live && setCities(r.rows)).catch(() => undefined);
    return () => { live = false; };
  }, [entity]);
  useEffect(() => {
    if (!v) return;
    let live = true;
    setQuakes(null);
    const from = new Date(Date.now() - 30 * 864e5);
    const wrap = (lon: number) => ((((lon + 180) % 360) + 360) % 360) - 180;
    const west = wrap(v.west); // the call wants the east edge beyond the west one, past 180 where the picture crosses it
    get<GeoJSON.FeatureCollection>("/layers/earthquakes/window", { west: west.toFixed(3), east: (west + Math.min(359, v.east - v.west)).toFixed(3), south: v.south.toFixed(3), north: v.north.toFixed(3), start: localDay(from), cap: 1000 })
      .then((fc) => live && setQuakes(fc.features.map((f) => {
        const p = f.properties as { mag?: number; date?: string; name?: string }, [lon, lat] = (f.geometry as GeoJSON.Point).coordinates;
        return { lon, lat, mag: Number(p.mag), date: String(p.date ?? ""), name: String(p.name ?? "") };
      }).filter((q) => q.mag >= least).sort((a, b) => b.mag - a.mag))).catch(() => undefined);
    return () => { live = false; };
  }, [v, least]);
  const labels = useMemo(() => (v ? named([...cities].sort((a, b) => (b.population ?? 0) - (a.population ?? 0)), v) : []), [cities, v]);
  if (v === null) return null; // no shape for this place
  const shown = quakes ?? [], big = shown[0];
  const said = !quakes ? null : quakes.length ? `${quakes.length} quake${quakes.length === 1 ? "" : "s"} of ${least} and over here in the last 30 days, the largest M${big.mag.toFixed(1)}${big.name ? `, ${big.name.replace(/^M ?[\d.]+ - /, "").replace(/,? *New Zealand$/, "")}` : ""}`
    : `No quakes of ${least} and over here in the last 30 days`;
  return (
    <section className="card ov-card" id="overview-map" aria-label="On the map">
      <div className="ov-head">
        <h2>On the map</h2>
        {([["quakes", "Quakes"], ["cities", "Cities"]] as const).filter(([k]) => (k === "cities" ? cities.length : shown.length) > 0).map(([k, t]) => (
          <button key={k} className={`small${on[k] ? " on" : ""}`} aria-pressed={on[k]} onClick={() => setOn({ ...on, [k]: !on[k] })}>{t}</button>))}
        {v && <Link href={`/?at=${near((v.west + v.east) / 2, 0).toFixed(2)},${((v.south + v.north) / 2).toFixed(2)},${v.zoom.toFixed(1)}&show=earthquakes`}>Open on the map</Link>}
      </div>
      {v ? (
        <svg className="ov-map" viewBox={`0 0 ${v.w} ${v.h}`} role="img" aria-label={`${name}${cities.length ? " with its main cities" : ""}${shown.length ? " and the last 30 days of earthquakes" : ""}`}>
          <path d={v.others} className="ov-land other" />
          <path d={v.land} className="ov-land" />
          {on.quakes && [...shown].reverse().map((q, i) => (
            <circle key={i} cx={v.x(q.lon)} cy={v.y(q.lat)} r={Math.min(22, 3 + (q.mag - least) * 5)} className="ov-quake"><title>{`Magnitude ${q.mag}, ${dayText(q.date.slice(0, 10), { year: "auto" })}${q.name ? `, ${q.name}` : ""}`}</title></circle>))}
          {on.cities && labels.map(({ c, cx, cy, at }) => (
            <g key={c.city_id}><circle cx={cx} cy={cy} r={3} className="ov-city"><title>{c.name}</title></circle>{at && <text x={at[0]} y={at[1]} textAnchor={at[2]}>{c.name}</text>}</g>))}
        </svg>
      ) : <div className="ov-map empty" />}
      {v && said && <div className="ov-note">{said}</div>}
    </section>
  );
}
