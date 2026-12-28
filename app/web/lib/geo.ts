// Country shapes, fetched once and shared by every map on the page. The app ships Natural Earth's
// outlines (public/geo); with Settings > Map detail "Borders as seen by" set to a country, the API's
// copy of that country's view is used instead once a refresh has loaded it. Small islands Natural
// Earth leaves out of the country outlines (Natural Earth extras) are added to their nearest country,
// so they take its colour and its clicks.

import { get } from "@/lib/api";

type FC = GeoJSON.FeatureCollection;
let shapes: Promise<FC> | null = null;
let fine: Promise<FC> | null = null;
let reach: Promise<FC | null> | null = null;
let extras: Promise<{ view: string; islands: boolean }> | null = null;

function staticShapes(file: string): Promise<FC> {
  return fetch(file).then((r) => {
    if (!r.ok) throw new Error(`country shapes: ${r.status}`);
    return r.json();
  });
}

// What the settings ask for (read once per page).
function wanted(): Promise<{ view: string; islands: boolean }> {
  extras ??= get<{ settings: { map_worldview?: string; natural_earth_fetch?: boolean } }>("/settings")
    .then((r) => ({ view: r.settings.natural_earth_fetch === false ? "default" : r.settings.map_worldview || "default",
      islands: r.settings.natural_earth_fetch !== false }))
    .catch(() => ({ view: "default", islands: false }));
  return extras;
}

async function viewShapes(detail: "coarse" | "fine", view: string): Promise<FC | null> {
  if (view === "default") return null;
  try {
    const fc = await get<FC & { view?: string | null }>("/map/country-shapes", { detail });
    return fc.view === view && fc.features.length ? fc : null;
  } catch {
    return null;
  }
}

let islands: Promise<GeoJSON.Feature[]> | null = null;
function smallIslands(): Promise<GeoJSON.Feature[]> {
  islands ??= get<FC>("/geo/ne_islands", { zoom: 6 }).then((fc) => fc.features ?? []).catch(() => []);
  return islands;
}

// The shapes with each small island added to its country's MultiPolygon (islands with no country nearby are left out).
export function withIslands(fc: FC, extra: GeoJSON.Feature[]): FC {
  if (!extra.length) return fc;
  const by = new Map<string, number[][][][]>();
  for (const f of extra) {
    const iso = (f.properties as { iso3?: string | null } | null)?.iso3;
    const g = f.geometry;
    if (!iso || !g) continue;
    const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
    by.set(iso, [...(by.get(iso) ?? []), ...(polys as number[][][][])]);
  }
  return {
    ...fc,
    features: fc.features.map((f) => {
      const iso = (f.properties as { iso3?: string } | null)?.iso3;
      const add = iso ? by.get(iso) : undefined;
      const g = f.geometry;
      if (!add || !g || (g.type !== "Polygon" && g.type !== "MultiPolygon")) return f;
      const mine = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
      return { ...f, geometry: { type: "MultiPolygon", coordinates: [...mine, ...add] } as GeoJSON.MultiPolygon };
    }),
  };
}

async function build(detail: "coarse" | "fine"): Promise<FC> {
  const want = await wanted();
  const base = (await viewShapes(detail, want.view)) ?? await staticShapes(detail === "fine" ? "/geo/countries_fine.json" : "/geo/countries.json");
  return want.islands ? withIslands(base, await smallIslands()) : base;
}

export function countryShapes(): Promise<FC> {
  if (!shapes) {
    shapes = build("coarse");
    shapes.catch(() => { shapes = null; });
  }
  return shapes;
}

// Finer outlines (Natural Earth 1:10m, about 5 MB) for a zoomed-in world map; fetched the
// first time one is needed, then shared by every map on the page.
export function countryShapesFine(): Promise<FC> {
  if (!fine) {
    fine = build("fine");
    fine.catch(() => { fine = null; });
  }
  return fine;
}

// The finer outlines with every coast pushed about 10 km out to sea (land borders unchanged,
// scripts/bootstrap/reach_geojson.py). With map detail on, its water is drawn over the colours
// and cuts each country at the real coast, so the colours fill right up to the shore instead
// of stopping short of it along Natural Earth's coarser coastline. null when "Borders as seen
// by" picks a country's own view (only the default view has a reaching copy).
export function countryShapesReach(): Promise<FC | null> {
  if (!reach) {
    reach = wanted().then(async (want) => {
      if (want.view !== "default") return null;
      const base = await staticShapes("/geo/countries_reach.json");
      return want.islands ? withIslands(base, await smallIslands()) : base;
    });
    reach.catch(() => { reach = null; });
  }
  return reach;
}

// After Borders as seen by changes: maps opened from now on read the shapes again.
export function resetCountryShapes(): void {
  shapes = fine = extras = null;
  reach = null;
  centres = null;
}

// A point inside each country to draw trade routes from: the centre of its largest
// polygon (area-weighted), so France's lines start in France rather than between it
// and French Guiana. Worked out once per page.
let centres: Promise<Record<string, [number, number]>> | null = null;

function ringCentre(ring: number[][]): { area: number; c: [number, number] } {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const f = ring[j][0] * ring[i][1] - ring[i][0] * ring[j][1];
    a += f; cx += (ring[j][0] + ring[i][0]) * f; cy += (ring[j][1] + ring[i][1]) * f;
  }
  if (!a) return { area: 0, c: [ring[0][0], ring[0][1]] };
  return { area: Math.abs(a / 2), c: [cx / (3 * a), cy / (3 * a)] };
}

export function countryCentres(): Promise<Record<string, [number, number]>> {
  if (!centres) {
    centres = countryShapes().then((fc) => {
      const out: Record<string, [number, number]> = {};
      const areas: Record<string, { area: number; c: [number, number] }> = {};
      for (const f of fc.features) {
        const iso = (f.properties as { iso3?: string } | null)?.iso3;
        const g = f.geometry;
        if (!iso || !g) continue;
        const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
        // Some territories share their country's code (Ashmore and Cartier Islands are AUS), so keep
        // the biggest polygon across all of a code's shapes, not the last shape's.
        let best: { area: number; c: [number, number] } | null = areas[iso] ?? null;
        for (const p of polys) {
          const r = ringCentre(p[0] as number[][]);
          if (!best || r.area > best.area) best = r;
        }
        if (best) { out[iso] = best.c; areas[iso] = best; }
      }
      return out;
    });
    centres.catch(() => { centres = null; });
  }
  return centres;
}

// A gently curved line between two points (a quadratic curve bowed to one side), so
// two-way routes between the same countries do not sit on top of each other.
export function arc(a: [number, number], b: [number, number], steps = 24): [number, number][] {
  let [x1, y1] = a;
  const [x2, y2] = b;
  if (Math.abs(x2 - x1) > 180) x1 += x2 > x1 ? 360 : -360; // the short way round
  const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
  const dx = x2 - x1, dy = y2 - y1;
  const cx = mx - dy * 0.2, cy = my + dx * 0.2;
  const out: [number, number][] = [];
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    out.push([(1 - t) * (1 - t) * x1 + 2 * (1 - t) * t * cx + t * t * x2, (1 - t) * (1 - t) * y1 + 2 * (1 - t) * t * cy + t * t * y2]);
  }
  return out;
}
