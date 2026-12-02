// Saved ships: the time the map's Ships layer shows (null: now), the collector's status, and
// where a clicked ship or plane has come from and is going.
import { useEffect, useState, useSyncExternalStore } from "react";
import { get } from "@/lib/api";
import { readSettings } from "@/lib/settings";

let shipsAt: number | null = null; // seconds since 1970
const subs = new Set<() => void>();

export function setShipsAt(t: number | null) {
  if (t === shipsAt) return;
  shipsAt = t;
  subs.forEach((f) => f());
  // the map's window layers are asked again on this event (WorldMap follow())
  if (typeof window !== "undefined") window.dispatchEvent(new Event("wm-layer-window"));
}
export function useShipsAt(): number | null {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => shipsAt, () => null);
}
// Only ships too big for a canal ("panama_new" ...) or a port ("port:NZAKL"); "" for every ship.
let shipsTooBig = "";
export function setShipsTooBig(v: string) {
  if (v === shipsTooBig) return;
  shipsTooBig = v;
  subs.forEach((f) => f());
  if (typeof window !== "undefined") window.dispatchEvent(new Event("wm-layer-window"));
}
export function useShipsTooBig(): string {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => shipsTooBig, () => "");
}
export const shipsAtQuery = () => (shipsAt ? `&at=${Math.round(shipsAt)}` : "");
export const shipsTooBigQuery = () => (shipsTooBig ? `&too_big=${encodeURIComponent(shipsTooBig)}` : "");

export type Limit = { length: number | null; beam: number | null; draught: number | null; air?: number | null };
export type Fit = { ok: boolean | null; why: string[]; checked: number; limits: Limit; note: string; source: string };
export type ShipSize = {
  teu: { teu: number; estimated: boolean; source: string; container: boolean } | null;
  size: { length_m: number | null; width_m: number | null; draught_m: number | null };
  full_draught_m: number | null;
  canals: (Fit & { id: string; name: string })[];
  port: (Fit & { name: string | null }) | null;
};
export type Canal = { id: string; name: string; length: number | null; beam: number | null; draught: number; air: number | null; note: string; source: string };

export type ShipStatus = {
  collecting: boolean; area: string; connected: boolean; error: string | null; days: number; bytes: number;
  first: number | null; last: number | null; ships?: number; keep_days: number; in_memory: number;
  world_every_hours: number; world_note: string | null;
};
export function useShipStatus(on: boolean): ShipStatus | null {
  const [st, setSt] = useState<ShipStatus | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    const load = () => get<ShipStatus>("/live/ships/status").then((s) => live && setSt(s)).catch(() => {});
    load();
    const t = setInterval(load, 60_000);
    return () => { live = false; clearInterval(t); };
  }, [on]);
  return st;
}

export type PlaneStatus = { collecting: boolean; days: number; bytes: number; first: number | null; last: number | null; planes?: number; keep_days: number;
  world_every_minutes?: number; world_note?: string | null };
export function usePlaneStatus(on: boolean): PlaneStatus | null {
  const [st, setSt] = useState<PlaneStatus | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    const load = () => get<PlaneStatus>("/live/planes/status").then((s) => live && setSt(s)).catch(() => {});
    load();
    const t = setInterval(load, 60_000);
    return () => { live = false; clearInterval(t); };
  }, [on]);
  return st;
}

type Place = { name: string | null; lon: number; lat: number; iata?: string | null; icao?: string | null; city?: string | null; country?: string | null; locode?: string | null };
export type Journey = {
  track: (GeoJSON.FeatureCollection & { from?: number | null; points?: number }) | null;
  profile?: [number, number | null, number | null][] | null; profile_from?: "saved" | null; // a plane: [time, height m, speed km/h]
  // ships
  destination?: string | null; eta?: string | null; port?: Place | null; note?: string | null;
  port_by?: "typed" | "booking" | null; left_typed?: Place | null; booked?: { port: string | null; arrival: number | null } | null;
  track_source?: "saved" | "openwaters" | null; track_credit?: string | null; track_error?: string | null;
  came_from?: { name: string | null; country: string | null } | null; came_from_at?: number | null;
  sea_path?: { coords: number[][]; nm: number; passages: string[] } | null; // ships: the way by sea to the port
  // ships: the likely way across gaps in the saved track (estimated), through calls it probably made unheard
  guess?: { coords: number[][]; from: number; to: number; via: { name: string; arrived: number; chance: number }[] }[] | null;
  // planes
  route?: { codes: string; plausible: boolean; airports: Place[] } | null; from_airport?: Place | null;
  airline?: { code: string; name: string; country: string; iata: string } | null;
  kept_at?: number; // when the path was asked of OpenSky, if this answer was kept from then
  aircraft?: { registration?: string; type?: string; description?: string; operator?: string; year?: string; emergency?: string | null;
    squawk?: string; target_altitude_m?: number | null; military?: boolean } | null;
  now?: PlaneNow | null; // planes: what adsb.lol's receivers hear from it now
};

// What a plane reports now (adsb.lol), in metres and km/h with the aviation units beside them.
export type PlaneNow = {
  source?: string | null; on_ground?: boolean; altitude_ft?: number | null; altitude_m?: number | null;
  geo_altitude_ft?: number | null; geo_altitude_m?: number | null; climb_ft_min?: number | null; climb_ms?: number | null;
  ground_kt?: number | null; ground_kmh?: number | null; air_kt?: number | null; air_kmh?: number | null; indicated_kt?: number | null;
  mach?: number | null; track?: number | null; heading?: number | null; heading_magnetic?: boolean; roll?: number | null;
  target_altitude_ft?: number | null; target_altitude_m?: number | null; target_heading?: number | null; qnh?: number | null;
  autopilot?: string[] | null; wind_from?: number | null; wind_kt?: number | null; wind_kmh?: number | null;
  outside_c?: number | null; total_air_c?: number | null; squawk?: string | null; emergency?: string | null;
  signal_db?: number | null; messages?: number | null; seen_s?: number | null; position_seen_s?: number | null;
};

export type PlanePhoto = { thumb: string; page?: string | null; author?: string | null; licence?: string | null; source?: string | null };
export function planePhotos(icao24: string, reg?: string | null) {
  return get<{ photos: PlanePhoto[]; note?: string | null }>(`/live/planes/photos/${encodeURIComponent(icao24)}${reg ? `?reg=${encodeURIComponent(reg)}` : ""}`);
}

const f0 = (v: number) => Math.round(v).toLocaleString();
// Short lines for what a plane reports now (map pop-up), and the rows of the plane card.
export function nowText(n?: PlaneNow | null): string[] {
  if (!n) return [];
  const out: string[] = [];
  if (n.on_ground) out.push("On the ground");
  else if (n.altitude_m != null) out.push(`Height ${f0(n.altitude_m)} m (${f0(n.altitude_ft ?? 0)} ft)${n.climb_ms ? `, ${n.climb_ms > 0 ? "climbing" : "descending"} ${Math.abs(n.climb_ms)} m/s` : ", level"}${n.target_altitude_m != null && Math.abs(n.target_altitude_m - n.altitude_m) > 60 ? ` to ${f0(n.target_altitude_m)} m` : ""}`);
  const sp = [n.ground_kmh != null ? `${f0(n.ground_kmh)} km/h over the ground (${f0(n.ground_kt ?? 0)} kt)` : "", n.air_kmh != null ? `${f0(n.air_kmh)} km/h through the air` : "", n.mach ? `Mach ${n.mach.toFixed(2)}` : ""].filter(Boolean);
  if (sp.length) out.push(`Speed ${sp.join(", ")}`);
  if (n.wind_kmh != null) out.push(`Wind from ${f0(n.wind_from ?? 0)}° at ${f0(n.wind_kmh)} km/h${n.outside_c != null ? `, ${n.outside_c} °C outside` : ""}`);
  if (n.source) out.push(`Heard by ${n.source}${n.seen_s != null ? `, ${n.seen_s < 1 ? "just now" : `${Math.round(n.seen_s)} s ago`}` : ""} (adsb.lol)`);
  return out;
}
export function nowRows(n?: PlaneNow | null): [string, string][] {
  if (!n) return [];
  const v = (x: number | null | undefined, unit: string, d = 0) => (x == null ? "" : `${x.toLocaleString(undefined, { maximumFractionDigits: d })}${unit}`);
  return ([
    ["Height (pressure)", n.on_ground ? "on the ground" : n.altitude_m != null ? `${v(n.altitude_m, " m")} (${v(n.altitude_ft, " ft")})` : ""],
    ["Height (GPS)", n.geo_altitude_m != null ? `${v(n.geo_altitude_m, " m")} (${v(n.geo_altitude_ft, " ft")})` : ""],
    ["Climb rate", n.climb_ms != null ? `${v(n.climb_ms, " m/s", 1)} (${v(n.climb_ft_min, " ft/min")})` : ""],
    ["Ground speed", n.ground_kmh != null ? `${v(n.ground_kmh, " km/h")} (${v(n.ground_kt, " kt")})` : ""],
    ["Air speed (true)", n.air_kmh != null ? `${v(n.air_kmh, " km/h")} (${v(n.air_kt, " kt")})` : ""],
    ["Indicated air speed", v(n.indicated_kt, " kt")], ["Mach", n.mach != null ? n.mach.toFixed(3) : ""],
    ["Track over the ground", v(n.track, "°", 1)], ["Nose pointing", n.heading != null ? `${v(n.heading, "°", 1)}${n.heading_magnetic ? " magnetic" : ""}` : ""],
    ["Bank angle", v(n.roll, "°", 1)],
    ["Autopilot set to", [n.target_altitude_m != null ? `${v(n.target_altitude_m, " m")} (${v(n.target_altitude_ft, " ft")})` : "", n.target_heading != null ? `heading ${v(n.target_heading, "°")}` : "", n.autopilot?.length ? `modes ${n.autopilot.join(", ")}` : ""].filter(Boolean).join(", ")],
    ["Pressure setting (QNH)", v(n.qnh, " hPa", 1)],
    ["Wind", n.wind_kmh != null ? `from ${v(n.wind_from, "°")} at ${v(n.wind_kmh, " km/h")} (${v(n.wind_kt, " kt")})` : ""],
    ["Air outside", [n.outside_c != null ? `${n.outside_c} °C` : "", n.total_air_c != null ? `${n.total_air_c} °C with speed heating (TAT)` : ""].filter(Boolean).join(", ")],
    ["Heard by", n.source ?? ""], ["Signal", n.signal_db != null ? `${v(n.signal_db, " dB", 1)}, ${v(n.messages, " messages")}` : ""],
    ["Last message", n.seen_s != null ? `${v(n.seen_s, " s ago", 1)}${n.position_seen_s != null ? `, position ${v(n.position_seen_s, " s ago", 1)}` : ""}` : ""],
  ] as [string, string][]).filter(([, x]) => x);
}

// With `pastDays`, the path comes from Open Waters' history (up to a year) instead of what was saved here.
export function shipJourney(mmsi: string | number, pastDays?: number) {
  const q = pastDays ? `?past=true&hours=${pastDays * 24}` : "";
  return get<Journey>(`/live/ships/journey/${encodeURIComponent(String(mmsi))}${q}`);
}
export function planeJourney(icao24: string, callsign?: string | null, lng?: number, lat?: number) {
  const q = new URLSearchParams();
  if (callsign) q.set("callsign", callsign);
  if (lng !== undefined && lat !== undefined) { q.set("lon", lng.toFixed(3)); q.set("lat", lat.toFixed(3)); }
  return get<Journey>(`/live/planes/journey/${encodeURIComponent(icao24)}?${q.toString()}`);
}

// The shortest way round the globe between two points, as a curve of short steps whose longitudes
// carry on past ±180 instead of jumping back (MapLibre then draws it across the date line, not the
// long way round the world).
export function greatCircle(a: [number, number], b: [number, number], steps = 64): [number, number][] {
  const r = Math.PI / 180;
  const [l1, p1, l2, p2] = [a[0] * r, a[1] * r, b[0] * r, b[1] * r];
  const d = 2 * Math.asin(Math.sqrt(Math.sin((p2 - p1) / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin((l2 - l1) / 2) ** 2));
  if (!(d > 1e-6)) return [a, b];
  const out: [number, number][] = [];
  for (let i = 0; i <= steps; i++) {
    const f = i / steps;
    const A = Math.sin((1 - f) * d) / Math.sin(d), B = Math.sin(f * d) / Math.sin(d);
    const x = A * Math.cos(p1) * Math.cos(l1) + B * Math.cos(p2) * Math.cos(l2);
    const y = A * Math.cos(p1) * Math.sin(l1) + B * Math.cos(p2) * Math.sin(l2);
    const z = A * Math.sin(p1) + B * Math.sin(p2);
    let lon = Math.atan2(y, x) / r;
    const lat = Math.atan2(z, Math.sqrt(x * x + y * y)) / r;
    const prev = out.length ? out[out.length - 1][0] : a[0];
    while (lon - prev > 180) lon -= 360;
    while (lon - prev < -180) lon += 360;
    out.push([lon, lat]);
  }
  return out;
}

// Longitudes carried on past ±180 instead of jumping back, so a sea path across the Pacific draws the short way.
function unwrap(coords: number[][]): [number, number][] {
  const out: [number, number][] = [];
  for (const [lon0, lat] of coords) {
    let lon = lon0;
    const prev = out.length ? out[out.length - 1][0] : lon;
    while (lon - prev > 180) lon -= 360;
    while (lon - prev < -180) lon += 360;
    out.push([lon, lat]);
  }
  return out;
}

// The lines to draw for a journey: the path so far (solid) and the way on to where it says it is
// going (dashed): by sea through the shipping lanes for a ship when the API found one, else the
// shortest line over the globe. One collection with a "part" property.
export function journeyLines(j: Journey, at: { lng: number; lat: number }, plane: boolean): GeoJSON.FeatureCollection {
  const feats: GeoJSON.Feature[] = [];
  for (const f of j.track?.features ?? []) {
    const heights = (f.properties as { heights_m?: (number | null)[][] } | null)?.heights_m;
    const runs = f.geometry.type === "LineString" ? [f.geometry.coordinates] : f.geometry.type === "MultiLineString" ? f.geometry.coordinates : null;
    if (plane && heights && runs && readSettings().plane_path_by_height !== false) {
      // One short piece per step, each with its height, so the map colours the path by height.
      runs.forEach((run, r) => run.slice(1).forEach((pt, i) => feats.push({ type: "Feature", properties: { part: "path", height_m: heights[r]?.[i + 1] ?? heights[r]?.[i] ?? null },
        geometry: { type: "LineString", coordinates: [run[i], pt] } })));
    } else feats.push({ ...f, properties: { part: "path" } });
  }
  for (const g of plane ? [] : j.guess ?? []) {
    if (g.coords.length >= 2) feats.push({ type: "Feature", properties: { part: "guess" }, geometry: { type: "LineString", coordinates: unwrap(g.coords) } });
  }
  const to = plane ? j.route?.airports?.[j.route.airports.length - 1] : j.port;
  if (to && typeof to.lon === "number") {
    const sea = !plane && j.sea_path?.coords && j.sea_path.coords.length >= 2 ? unwrap(j.sea_path.coords) : null;
    feats.push({ type: "Feature", properties: { part: "ahead" }, geometry: { type: "LineString", coordinates: sea ?? greatCircle([at.lng, at.lat], [to.lon, to.lat]) } });
  }
  const from = plane ? (j.route?.airports?.[0] ?? j.from_airport) : null;
  if (from && typeof from.lon === "number") feats.push({ type: "Feature", properties: { part: "end" }, geometry: { type: "Point", coordinates: [from.lon, from.lat] } });
  if (to && typeof to.lon === "number") feats.push({ type: "Feature", properties: { part: "end" }, geometry: { type: "Point", coordinates: [to.lon, to.lat] } });
  return { type: "FeatureCollection", features: feats };
}

const PASSAGE: Record<string, string> = { suez: "the Suez Canal", panama: "the Panama Canal", malacca: "the Strait of Malacca",
  gibraltar: "Gibraltar", babalmandab: "Bab-el-Mandeb", bosporus: "the Bosporus", ormuz: "the Strait of Hormuz", sunda: "the Sunda Strait",
  northwest: "the Northwest Passage", chili: "southern Chile", south_africa: "the Cape of Good Hope", bering: "the Bering Strait" };
const place = (p?: Place | null) => (p ? [p.name, p.iata ? `(${p.iata})` : p.locode ? `(${p.locode})` : ""].filter(Boolean).join(" ") : "");
const ago = (t?: number | null) => {
  if (!t) return "";
  const h = (Date.now() / 1000 - t) / 3600;
  return h < 1 ? `${Math.max(1, Math.round(h * 60))} min ago` : h < 48 ? `${Math.round(h)} h ago` : `${Math.round(h / 24)} days ago`;
};

// The card's lines for a clicked ship or plane.
export function journeyText(j: Journey, plane: boolean): string[] {
  const out: string[] = [];
  if (plane) {
    const a = j.aircraft;
    if (j.airline) out.push(`Airline: ${j.airline.name}${j.airline.country ? ` (${j.airline.country})` : ""}`);
    if (a && (a.type || a.registration)) out.push([a.description || a.type, a.registration].filter(Boolean).join(", ") + (a.operator ? ` (${a.operator})` : ""));
    if (a?.emergency) out.push(`Emergency: ${a.emergency}`);
    const r = j.route?.airports ?? [];
    if (r.length >= 2) out.push(`Route: ${place(r[0])} to ${place(r[r.length - 1])}${r.length > 2 ? ` via ${r.slice(1, -1).map(place).join(", ")}` : ""}${j.route?.plausible === false ? " (may not be this flight)" : ""}`);
    else if (j.from_airport) out.push(`Took off near ${place(j.from_airport)}`);
    else out.push("Route not known (only airline flights are in the route list)");
    if (typeof a?.target_altitude_m === "number" && !j.now) out.push(`Climbing or descending to ${a.target_altitude_m.toLocaleString()} m`);
    if (j.track?.from) out.push(`Path drawn from ${ago(j.track.from)}${j.kept_at ? ` (asked of OpenSky ${ago(j.kept_at)}; asked again after 30 min)` : ""}`);
  } else {
    if (j.came_from) out.push(`Came from: ${[j.came_from.name, j.came_from.country].filter(Boolean).join(", ")} (stopped there ${ago(j.came_from_at)})`);
    if (j.left_typed) {
      // the crew has not changed the destination since leaving that port
      out.push(`Destination sent: ${j.destination} (that is ${place(j.left_typed)}, the port it has just left: not updated yet)`);
      if (j.port_by === "booking" && j.port) out.push(`Going to: ${place(j.port)} (its next booking in the port's own list${j.booked?.arrival ? `, due ${new Date(j.booked.arrival * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}` : ""})`);
    } else if (j.destination) out.push(`Going to: ${j.destination}${j.port ? ` (${place(j.port)})` : ""}${j.eta ? `, due ${j.eta}` : ""}`);
    else if (j.port_by === "booking" && j.port) out.push(`Going to: ${place(j.port)} (its next booking in the port's own list)`);
    if (j.sea_path?.nm) out.push(`By sea: ${j.sea_path.nm.toLocaleString()} nautical miles to go${j.sea_path.passages.length ? ` via ${j.sea_path.passages.map((p) => PASSAGE[p] ?? p).join(", ")}` : ""}`);
    else if (!j.destination && !j.port) out.push("No destination given");
    if (j.track?.points) out.push(j.track_source === "openwaters"
      ? `Path from ${ago(j.track.from)} (${j.track.points} positions), from ${j.track_credit ?? "Open Waters AIS"}`
      : `Path saved from ${ago(j.track.from)} (${j.track.points} positions)`);
    if (j.track_error) out.push(`Open Waters: ${j.track_error}`);
    const gs = j.guess ?? [];
    if (gs.length) {
      const via = gs.flatMap((g) => g.via).map((v) => `${v.name} (${Math.round(v.chance * 100)}%)`);
      out.push(`Dotted: the likely way across ${gs.length} gap${gs.length > 1 ? "s" : ""} where it wasn't heard (estimated)${via.length ? `, through ${via.join(", ")}, by its usual loop` : ""}`);
    }
  }
  if (j.note && !j.track?.points) out.push(j.note);
  return out;
}

export function shipSize(mmsi: string | number) {
  return get<ShipSize>(`/live/ships/size/${encodeURIComponent(String(mmsi))}`);
}

// Short lines for a ship's containers and where it is too big to go (map pop-up and ship card).
export function sizeText(s: ShipSize): string[] {
  const out: string[] = [];
  const t = s.teu;
  if (t) {
    const n = t.teu.toLocaleString();
    out.push(t.estimated
      ? `Containers: about ${n} TEU${t.container ? "" : " if it carries containers"} (estimated from its size)`
      : `Containers: ${n} TEU (${t.source})`);
  }
  const over = s.canals.filter((c) => c.ok === false).map((c) => c.name);
  const fit = s.canals.filter((c) => c.ok === true).map((c) => c.name);
  if (over.length) out.push(`Too big for: ${over.join(", ")}`);
  if (fit.length && !over.length) out.push("Fits every canal and strait checked");
  if (s.port?.ok === false) out.push(`Too big for ${s.port.name}: ${s.port.why.join("; ")}`);
  else if (s.port?.ok === true) out.push(`Fits ${s.port.name} (${s.port.note})`);
  return out;
}
