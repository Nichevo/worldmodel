// Current wars, ties from a country and groups of countries (api conflicts.py, ties.py, groups.py).
import { get } from "@/lib/api";

export type Heading = {
  word: "escalating" | "about the same" | "calming" | null; score?: number; before?: string; to?: string; source?: "acled" | "ucdp"; why?: string;
  now?: { events: number; deaths: number }; prior?: { events: number; deaths: number };
  crisiswatch?: { entity_id: string; rating: string; word: string; month: string }[];
};
export type WarDeaths = {
  ucdp?: { deaths: number; events: number; low: number; high: number; civilians: number; first: string | null; last: string | null; last12: number };
  acled?: { deaths: number; events: number; first: string | null; last: string | null; last12: number };
};
export type WarSummary = {
  id: string; name: string; kind: string; kind_label: string; region: string | null; began: string; days: number; countries: string[];
  country_names: string[]; note: string | null; area: { west: number; south: number; east: number; north: number } | null;
  sides: { name: string; entity: string | null; backers: number }[]; tracker: string | null; deaths: WarDeaths; heading: Heading;
};
export type Backer = { who: string; name: string; entity: string | null; how: string[]; alleged: boolean; note: string | null };
export type WarProfile = Omit<WarSummary, "sides"> & {
  sides: { name: string; entity: string | null; backers: Backer[] }[];
  others: { who: string; name: string; role: string | null }[]; links: { title: string; url: string }[];
  months: { month: string; ucdp: number | null; acled: number | null; ucdp_events: number; acled_events: number }[];
  places: { place: string; entity_id: string; events: number; deaths: number }[];
  dots: { lat: number; lon: number; deaths: number; events: number; place: string | null }[];
  displaced: { entity_id: string; name: string; idps?: { value: number; year: number }; refugees_from?: { value: number; year: number } }[];
  checked_until: string | null;
};

export type TieKind = { id: string; name: string; about: string; source: string; unit?: string };
export type TieItem = { to: string; name: string; value: number; label: string; color?: string; dash?: boolean; place?: string; war?: string;
  from: [number, number]; to_at: [number, number] };
export type Ties = { entity: string; name: string; kind: string; title: string; source: string; unit: string | null; year: number | null;
  at: [number, number] | null; items: TieItem[]; rings: { at: [number, number]; km: number; label: string; color: string; sea: boolean }[]; notes: string[] };

export type GroupShares = { people?: { share: number; value: number; year: number }; economy?: { share: number; value: number; year: number } };
export type GroupRow = { id: string; name: string; short_name: string; type: string; kind: string | null; kind_label: string | null; members: number;
  roles: Record<string, number>; founded: number | null; shares: GroupShares };
export type GroupCardData = { id: string; name: string; short_name: string; description: string | null; kind: string | null; kind_label: string | null;
  founded: number | null; hq: string | null; defence: string | null; decides: string | null; leads: string | null; site: string | null;
  members: { entity_id: string; name: string }[]; roles: { entity_id: string; name: string; role: string; since: string | null; note: string | null; source: string | null }[];
  shares: GroupShares; checked_until: string | null };

export const geo = {
  wars: () => get<{ conflicts: WarSummary[]; checked_until: string | null; kinds: Record<string, string> }>("/conflicts"),
  war: (id: string) => get<WarProfile>(`/conflicts/${encodeURIComponent(id)}`),
  warsOf: (entity: string) => get<{ entity: string; wars: { id: string; name: string; role: string }[] }>(`/conflicts/of/${encodeURIComponent(entity)}`),
  ties: (entity: string, kind: string) => get<Ties>("/ties", { entity, kind }),
  tieKinds: () => get<{ kinds: TieKind[] }>("/ties/kinds"),
  groups: () => get<{ groups: GroupRow[]; kinds: Record<string, string>; checked_until: string | null }>("/groups"),
  group: (id: string) => get<GroupCardData>(`/groups/${encodeURIComponent(id)}`),
};

export const HEADING_COLOR: Record<string, string> = { escalating: "#c92a2a", "about the same": "#868e96", calming: "#2b8a3e" };
export const SIDE_COLORS = ["#c92a2a", "#1c7ed6", "#e8590c"];

// A circle of `km` round a point, as a polygon (for missile reach rings), split where it crosses the date line.
export function ring(at: [number, number], km: number, steps = 128): [number, number][] {
  const [lon0, lat0] = at.map((d) => (d * Math.PI) / 180);
  const d = Math.min(km, 19_900) / 6371;
  const out: [number, number][] = [];
  let prev: number | null = null;
  for (let i = 0; i <= steps; i += 1) {
    const b = (2 * Math.PI * i) / steps;
    const lat = Math.asin(Math.sin(lat0) * Math.cos(d) + Math.cos(lat0) * Math.sin(d) * Math.cos(b));
    let lon = lon0 + Math.atan2(Math.sin(b) * Math.sin(d) * Math.cos(lat0), Math.cos(d) - Math.sin(lat0) * Math.sin(lat));
    let deg = (lon * 180) / Math.PI;
    // keep the ring continuous (no jump across the date line) so MapLibre draws it whole on a wrapping map
    if (prev !== null) { while (deg - prev > 180) deg -= 360; while (prev - deg > 180) deg += 360; }
    prev = deg;
    lon = deg;
    out.push([lon, (lat * 180) / Math.PI]);
  }
  return out;
}

export const big = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M` : n >= 1e4 ? `${Math.round(n / 1e3)}K` : n.toLocaleString());
export const money = (n: number) => (n >= 1e12 ? `$${(n / 1e12).toFixed(1)}T` : n >= 1e9 ? `$${(n / 1e9).toFixed(1)}B` : n >= 1e6 ? `$${Math.round(n / 1e6)}M` : `$${Math.round(n).toLocaleString()}`);
