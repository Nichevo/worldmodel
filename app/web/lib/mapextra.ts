// Part 6 map tools: flows between countries, what is inside a drawn area, and how far by air.
import { get, send } from "@/lib/api";
import type { Area } from "@/lib/query";

export type FlowItem = { entity_id: string; name: string; value: number; share: number | null; at: [number, number] | null };
export type Flows = {
  kind: string; entity: string; name: string; direction: "in" | "out"; year: number | null; years: number[]; title: string;
  unit: string; source: string; total: number; partners: number; at: [number, number] | null; items: FlowItem[];
};
export type FlowKind = { id: string; name: string; in: string; out: string; unit: string; source: string };
export type FlowCardRow = { kind: string; name: string; unit: string;
  in?: { year: number | null; total: number; top: { entity_id: string; name: string; value: number }[] };
  out?: { year: number | null; total: number; top: { entity_id: string; name: string; value: number }[] } };

export type Inside = {
  km2: number; box: [number, number, number, number]; outline: [number, number][] | null; people: number | null;
  countries: { entity_id: string; name: string; people: number }[];
  places: { layer_id: string; one: string; many: string; count: number; size: number | null; size_label: string | null;
    size_unit: string | null; items: { id: string; name: string | null; size: number | null; category: string | null }[] }[];
  farming: { crop_land_ha?: number | null; crops: { id: string; name: string; amount: number; unit: string; of_world: number | null }[];
    animals: { id: string; name: string; amount: number; unit: string; of_world: number | null }[] } | null;
  notes: string[];
};

export type AirPort = { icao: string; iata: string | null; name: string | null; city: string | null; country: string | null; lon: number; lat: number };
export type AirFar = {
  from: AirPort | null; days: string[]; change_h: number; cruise_kmh: number; leg_extra_h: number; note?: string; reached?: number; routes?: number;
  airports: (AirPort & { hours: number; changes: number; path: string[]; km: number; bearing: number })[];
  countries: { country: string; country_name: string; hours: number; airport: string; name: string | null; changes: number }[];
};

export const mapx = {
  kinds: () => get<{ kinds: FlowKind[] }>("/flows/kinds"),
  flows: (p: { kind: string; entity: string; direction: string; year?: number; top?: number }) => get<Flows>("/flows", p),
  card: (entity: string) => get<{ entity: string; kinds: FlowCardRow[] }>(`/flows/card/${encodeURIComponent(entity)}`),
  inside: (a: Area) => send<Inside>("POST", "/area/inside", areaBody(a)),
  far: (start: string, days = 7, change_h?: number) => get<AirFar>("/air/far", { start, days, change_h }),
};

// The body /area/inside wants for one of the Query page's areas.
export function areaBody(a: Area): object {
  if (a.kind === "circle") return { lon: a.lon, lat: a.lat, km: a.km };
  if (a.kind === "box") {
    const e = a.e < a.w ? a.e + 360 : a.e;
    return { polygon: [[a.w, a.s], [e, a.s], [e, a.n], [a.w, a.n]] };
  }
  return { polygon: a.points };
}

// A flow arc: a curve from a to b, bowed to one side, with longitudes kept continuous so it can cross 180°.
export function arc(a: [number, number], b: [number, number], n = 40): [number, number][] {
  let [x2] = b;
  const [x1, y1] = a, y2 = b[1];
  while (x2 - x1 > 180) x2 -= 360;
  while (x1 - x2 > 180) x2 += 360;
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2, dx = x2 - x1, dy = y2 - y1;
  const bend = 0.2;
  let cx = mx - dy * bend, cy = my + dx * bend;
  if (Math.abs(cy) > 85) { cx = mx + dy * bend; cy = my - dx * bend; }
  const out: [number, number][] = [];
  for (let i = 0; i <= n; i++) {
    const t = i / n, u = 1 - t;
    out.push([u * u * x1 + 2 * u * t * cx + t * t * x2, Math.max(-85, Math.min(85, u * u * y1 + 2 * u * t * cy + t * t * y2))]);
  }
  return out;
}

export function big(v: number, unit = ""): string {
  const a = Math.abs(v);
  const s = a >= 1e9 ? `${(v / 1e9).toFixed(1)} bn` : a >= 1e6 ? `${(v / 1e6).toFixed(a >= 1e7 ? 1 : 2)} m` : a >= 1e4 ? `${Math.round(v / 1000).toLocaleString()}k`
    : v.toLocaleString(undefined, { maximumFractionDigits: a < 10 ? 1 : 0 });
  return unit ? `${s} ${unit}` : s;
}
