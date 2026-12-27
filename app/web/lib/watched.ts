// Who watched here (Satellite > Look at a place): the satellites that passed over a place and the pictures they left.

import { get } from "@/lib/api";

export type Mark = "picture" | "on" | "could" | "passed";
export type WatchedPicture = {
  archive: "s2" | "landsat" | "s1"; id: string; at: string; platform: string; set: string; zoom: number; res: string;
  cloud_scene: number | null; cloud_here: string | null; pass_at: string | null;
};
export type WatchedPass = {
  n: number; id: number; name: string; at: string; mark: Mark; kind: string; carries: string; res_m: number;
  height_km: number; off_nadir: number; elevation: number; side_km: number; field_km: number; swath_km: number | null; sun: number;
  pictures: WatchedPicture[]; daily?: { day: string; tile: string | null; label: string };
};
export type Geo = { name: string; lon: number; elevation: number; pictures: number; every_min: number; layer: string | null; link: string; tile: string | null };
export type Watched = {
  lon: number; lat: number; when: "past" | "next"; days: number; from: string; to: string; made: string;
  satellites: number; searched: number; passes: WatchedPass[]; counts: Record<Mark, number>;
  marks: Record<Mark, { symbol: string; label: string }>; pictures: WatchedPicture[]; pictures_clear: number;
  geostationary: Geo[]; errors: string[]; attribution: string; note?: string;
};
export type Track = { id: number; name: string; at: string; heading: number; half_km: number; kind: string;
  track: [number, number, number][]; strip: [number, number][]; lon: number; lat: number };

export const whoWatched = (lon: number, lat: number, when: "past" | "next") =>
  get<Watched>("/watch/watched", { lon: lon.toFixed(4), lat: lat.toFixed(4), when });
export const passTrack = (p: WatchedPass, lon: number, lat: number) =>
  get<Track>("/watch/watched/track", { id: p.id, at: p.at, lon: lon.toFixed(4), lat: lat.toFixed(4) });
export const pictureUrl = (p: WatchedPicture, lon: number, lat: number, size = 320) =>
  `/api/v1/watch/watched/picture?set=${p.set}&t=${encodeURIComponent(p.id)}&lon=${lon.toFixed(4)}&lat=${lat.toFixed(4)}&zoom=${p.zoom}&size=${size}`;

// The whole scene as map tiles, for the full-size viewer (Landsat and radar stop at zoom 13, Sentinel-2 at 15).
export const sceneTiles = (p: WatchedPicture) =>
  `${typeof location !== "undefined" ? location.origin : ""}/api/v1/tiles/${p.set}/{z}/{x}/{y}?t=${encodeURIComponent(p.id)}`;
export const sceneMaxZoom = (p: WatchedPicture) => (p.set === "s2scene" ? 15 : 13);

// The box (west, south, east, north) a size x size picture cut at a zoom round a point covers (Web Mercator).
export function pictureBox(lon: number, lat: number, zoom: number, size: number): [number, number, number, number] {
  const n = 2 ** zoom;
  const fx = ((lon + 180) / 360) * n;
  const fy = ((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * n;
  const half = size / 2 / 256;
  const lonOf = (x: number) => (x / n) * 360 - 180;
  const latOf = (y: number) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / n))) * 180) / Math.PI;
  return [lonOf(fx - half), latOf(fy + half), lonOf(fx + half), latOf(fy - half)];
}

export const ARCHIVE_NAME: Record<WatchedPicture["archive"], string> = { s2: "Sentinel-2", landsat: "Landsat", s1: "Sentinel-1 radar" };
