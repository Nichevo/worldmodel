// Then and now (Satellite page): which pictures of a place there are, the before and after slider's
// tile addresses, What changed? (Ask AI with both pictures), and Landsat timelapses since 1984.

import { get, send } from "@/lib/api";
import { openAsk, toast, type AskPart } from "@/lib/ai";
import { aerialTiles, ESRI_NOW } from "@/lib/maplook";

export type Survey = { layer: string; title: string; year_from: number | null; year_to: number | null; gsd: number | null;
  kind: "urban" | "rural" | "historical" | "satellite" | "other"; region: string };
// A national aerial photo layer covering the place (Netherlands, France, Switzerland, Austria, Spain, USA).
export type AerialRow = { id: string; country: string; who: string; label: string; year: number; now: boolean; metres: number | null; maxzoom: number;
  attribution: string; licence: string; note: string; page: string };
// A sharp picture covering the place: Maxar Open Data or Vantor (Maxar's new name), or Planet's, released for a big disaster,
// or an ICEYE open radar picture (store "iceye", radar: sees through cloud and at night, grey).
export type MaxarPic = { id: string; src: string; event: string; event_title: string; when: string; time: string; sat: string; box: number[];
  squares: number; new: boolean; first_seen: string | null; attribution: string; maxzoom: number;
  store?: "maxar" | "vantor" | "planet" | "iceye"; who?: string; radar?: boolean; metres?: number };
export type NaipPic = { id: string; item: string; day: string; year: number; metres: number | null };
export type Dates = { lon: number; lat: number; nz: boolean; linz: Survey[]; linz_list: { state: string; error: string | null; built?: string | null };
  linz_key: boolean; eox: string[]; places: Record<string, number[]>; aerials?: AerialRow[]; maxar?: MaxarPic[];
  maxar_list?: { state: string; error?: string | null; checked?: string | null; events?: number } };
export type WaybackVersion = { release: number; date: string };
export type LatestS2 = { id: string; day: string; cloud: number };
export type EsriTaken = { taken: string | null; source: string | null; metres: number | null; version: string | null; error: string | null };

// One picture the slider can show.
export type Source = { id: string; kind: "linz" | "eox" | "esri" | "wayback" | "event" | "s2" | "aerial" | "maxar"; label: string; year: number; ai: boolean;
  tiles: string; maxzoom: number; attribution: string; release?: number; date?: string; metres?: number | null; minzoom?: number };

const origin = () => (typeof location !== "undefined" ? location.origin : "");
const WAYBACK = "https://wayback.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/WMTS/1.0.0/default028mm/MapServer/tile/{release}/{z}/{y}/{x}";
const ESRI_NOTE = "Esri World Imagery (for looking only)";

export const placeDates = (lon: number, lat: number) => get<Dates>("/thennow/dates", { lon: lon.toFixed(5), lat: lat.toFixed(5) });
export const latestPictures = (lon: number, lat: number) =>
  get<{ pictures: LatestS2[]; error: string | null }>("/thennow/latest", { lon: lon.toFixed(4), lat: lat.toFixed(4) });
export const esriTaken = (lon: number, lat: number, zoom: number, release?: number) =>
  get<EsriTaken>("/thennow/esri-taken", { lon: lon.toFixed(5), lat: lat.toFixed(5), zoom: Math.round(zoom), release });
export const esriTakenMany = (lon: number, lat: number, zoom: number, releases: number[]) =>
  get<{ taken: Record<string, EsriTaken>; error: string | null }>("/thennow/esri-taken-many", { lon: lon.toFixed(5), lat: lat.toFixed(5), zoom: Math.round(zoom), releases: releases.join(",") });
export const naipPictures = (lon: number, lat: number) =>
  get<{ pictures: NaipPic[]; error: string | null }>("/thennow/naip", { lon: lon.toFixed(4), lat: lat.toFixed(4) });
export const waybackVersions = (lon: number, lat: number) =>
  get<{ versions: WaybackVersion[]; error: string | null }>("/thennow/wayback", { lon: lon.toFixed(5), lat: lat.toFixed(5) });

const years = (s: Survey) => (s.year_from && s.year_to && s.year_to !== s.year_from ? `${s.year_from}-${s.year_to}` : `${s.year_to ?? s.year_from ?? "?"}`);
const detail = (m: number | null) => (m == null ? "" : m >= 1 ? `${m} m` : `${Math.round(m * 100)} cm`);

// Maxar's satellites: WorldView-3 and Legion take about 30 cm, the others about 50 cm.
export const maxarMetres = (sat: string) => (/WorldView-3|Legion/.test(sat) ? 0.3 : 0.5);

export function sources(d: Dates | null, wayback: WaybackVersion[], latest: LatestS2[] = [], esri: EsriTaken | null = null,
  taken: Record<string, EsriTaken> = {}, naip: NaipPic[] = []): Source[] {
  const out: Source[] = [];
  for (const m of d?.maxar ?? []) {
    const metres = m.metres ?? maxarMetres(m.sat);
    const label = m.radar ? `${m.when} · ICEYE radar (${m.sat.replace("ICEYE ", "")}), ${detail(metres)}`
      : `${m.when} · ${m.who ?? "Maxar"} ${m.sat}, ${detail(metres)} (${m.event_title})`;
    out.push({ id: m.id, kind: "maxar", label: `${label}${m.new ? " · new" : ""}`,
      year: +m.when.slice(0, 4), date: m.when, ai: !m.radar, metres, minzoom: 11, maxzoom: m.maxzoom ?? 20,
      tiles: `${origin()}/api/v1/tiles/maxar/{z}/{x}/{y}?t=${encodeURIComponent(m.src)}`,
      attribution: m.radar ? m.attribution : `${m.attribution ?? "Maxar Open Data Program (CC BY-NC 4.0)"}, ${m.event_title}` });
  }
  for (const a of d?.aerials ?? []) {
    out.push({ id: a.id, kind: "aerial", label: `${a.now ? "Now" : a.label.split(",")[0]} · ${a.country} aerial ${a.now ? a.label.replace(/^now,?\s*/, "") : detail(a.metres)} (${a.who})`,
      year: a.year, ai: true, metres: a.metres, maxzoom: a.maxzoom, attribution: a.attribution,
      tiles: `${origin()}/api/v1/tiles/airphoto/{z}/{x}/{y}?t=${encodeURIComponent(a.id.slice(4))}` });
  }
  for (const n of naip) {
    out.push({ id: n.id, kind: "aerial", label: `${n.day} · NAIP aerial ${detail(n.metres ?? 0.6)} (USDA)`, year: n.year, date: n.day, ai: true, metres: n.metres ?? 0.6,
      maxzoom: 18, attribution: "NAIP aerial photos: USDA (public domain), via Microsoft Planetary Computer",
      tiles: `${origin()}/api/v1/tiles/naip/{z}/{x}/{y}?t=${encodeURIComponent(n.item)}` });
  }
  for (const p of latest) {
    out.push({ id: `s2:${p.id}`, kind: "s2", label: `${p.day} · Sentinel-2 10 m (${p.cloud < 1 ? "clear" : `${Math.round(p.cloud)}% of the scene cloudy`})`, year: +p.day.slice(0, 4), ai: true,
      tiles: `${origin()}/api/v1/tiles/s2scene/{z}/{x}/{y}?t=${p.id}`, maxzoom: 15, date: p.day, metres: 10, attribution: `Sentinel-2 ${p.day} (Copernicus Sentinel data, Microsoft Planetary Computer)` });
  }
  for (const s of d?.linz ?? []) {
    out.push({ id: `linz:${s.layer}`, kind: "linz", label: `${years(s)} · LINZ ${s.kind === "satellite" ? "satellite" : s.kind === "historical" ? "historical photo" : "aerial"} ${detail(s.gsd)} (${s.title.replace(/\s*\(.*\)$/, "")})`,
      year: s.year_to ?? s.year_from ?? 0, ai: true, tiles: aerialTiles(s.layer), maxzoom: 21, metres: s.gsd, attribution: "Aerial photos: Toitū Te Whenua LINZ (CC BY 4.0)" });
  }
  out.push({ id: "esri:now", kind: "esri", label: esri?.taken ? `${esri.taken} · Esri's current picture, taken then (looking only)` : `Esri's current picture (date being looked up; often years old) · ${ESRI_NOTE}`, year: esri?.taken ? +esri.taken.slice(0, 4) : new Date().getFullYear(), date: esri?.taken ?? undefined, metres: esri?.metres, ai: false, tiles: ESRI_NOW, maxzoom: 19,
    attribution: "Esri World Imagery (Maxar, Earthstar Geographics and others)" });
  for (const w of wayback) {
    // placed at the date its picture was taken where Esri says (a version is often published years later)
    const t = taken[String(w.release)];
    const when = t?.taken ?? w.date;
    out.push({ id: `wayback:${w.date}`, kind: "wayback", label: t?.taken ? `${t.taken} · Esri version of ${w.date}${t.metres ? `, ${t.metres < 1 ? `${Math.round(t.metres * 100)} cm` : `${t.metres} m`}` : ""} (looking only)` : `Esri version published ${w.date} (looking only)`,
      year: +when.slice(0, 4), ai: false, metres: t?.metres,
      tiles: WAYBACK.replace("{release}", String(w.release)), maxzoom: 19, attribution: `Esri World Imagery Wayback, ${w.date}`, release: w.release, date: when });
  }
  for (const y of d?.eox ?? []) {
    out.push({ metres: 10, id: `eox:${y}`, kind: "eox", label: `${y} · Sentinel-2 10 m (EOX)`, year: +y, ai: true, tiles: `${origin()}/api/v1/tiles/satyears/{z}/{x}/{y}?t=${y}`,
      maxzoom: 15, attribution: `Sentinel-2 cloudless ${y} by EOX (Copernicus Sentinel data)` });
  }
  return out;
}

// The first pair to show: the oldest and newest sharp LINZ photos in New Zealand, else EOX 2016 and Esri now.
export function defaultPair(list: Source[], d: Dates | null): [string, string] {
  const sharp = (d?.linz ?? []).filter((s) => (s.gsd ?? 9) <= 0.5 && s.kind !== "satellite");
  if (sharp.length >= 2) {
    const modern = sharp.filter((s) => (s.year_to ?? 0) >= 1990);
    const before = (modern.length >= 2 ? modern : sharp).at(-1)!;
    return [`linz:${before.layer}`, `linz:${sharp[0].layer}`];
  }
  // elsewhere a country's own aerial photos: its oldest dated year (2000 on, else the oldest) against its newest
  const air = list.filter((s) => s.kind === "aerial").sort((a, b) => a.year - b.year);
  if (air.length >= 2) {
    const newest = air.at(-1)!;
    const old = air.filter((s) => s.year < newest.year);
    const before = old.find((s) => s.year >= 2000) ?? old[0];
    if (before) return [before.id, newest.id];
  }
  return [list.find((s) => s.id === "eox:2016") ? "eox:2016" : list.at(-1)?.id ?? "eox:2016", "esri:now"];
}

// "What changed?": both pictures side by side (Esri's swapped for LINZ or EOX by the server), where it
// is and the map's places nearby, to the Ask AI box.
export async function askWhatChanged(lon: number, lat: number, zoom: number, a: Source, b: Source, model?: string | null) {
  toast("Getting both pictures…");
  type Pair = { picture: string; km: number; notes: string[]; before: { label: string }; after: { label: string };
    country: { name: string } | null; nearby: { layer_id: string; name: string; category: string | null; km: number }[] };
  let p: Pair;
  const src = (s: Source) => s.id;
  try {
    p = await get<Pair>("/thennow/pair", { lon: lon.toFixed(5), lat: lat.toFixed(5), zoom: Math.round(zoom), a: src(a), b: src(b) });
  } catch (e) {
    toast(`No pictures: ${String((e as Error).message || e).replace(/^\d+: /, "")}`);
    return;
  }
  const where = `${Math.abs(lat).toFixed(4)}°${lat < 0 ? "S" : "N"} ${Math.abs(lon).toFixed(4)}°${lon < 0 ? "W" : "E"}${p.country ? `, ${p.country.name}` : ""}`;
  const parts: AskPart[] = [
    { key: "where", kind: "page", label: "The two pictures", text: `Two pictures of the same place side by side, about ${p.km} km across each, north up, centred at ${where}. `
      + `LEFT (before): ${p.before.label}. RIGHT (after): ${p.after.label}.${p.notes.length ? ` ${p.notes.join(". ")}.` : ""}` },
  ];
  if (p.nearby.length) {
    parts.push({ key: "nearby", kind: "data", label: "Places on the app's map within the picture",
      text: p.nearby.map((n) => `${n.name} (${n.layer_id.replace(/_/g, " ")}${n.category ? `, ${n.category}` : ""}), ${n.km} km from the centre`).join("\n") });
  }
  openAsk({
    title: `What changed? ${where}`,
    parts,
    question: "What changed between the left (before) and right (after) pictures? Describe new or removed buildings, roads, "
      + "subdivisions, farms, forest, water and coast, roughly how much of the picture each covers, and how sure you are. "
      + "Say if the pictures differ only in season, light or detail.",
    picture: async () => p.picture,
    pictureTitle: "the two pictures",
    model: model ?? undefined,
    search: false,
  });
}

export const pairDownload = (lon: number, lat: number, zoom: number, a: Source, b: Source) => {
  const src = (s: Source) => (s.kind === "wayback" ? `wayback:${s.date}` : s.id);
  return `/api/v1/thennow/pair.jpg?lon=${lon.toFixed(5)}&lat=${lat.toFixed(5)}&zoom=${Math.round(zoom)}&a=${encodeURIComponent(src(a))}&b=${encodeURIComponent(src(b))}`;
};

// ----------------------------------------------------------------------------- timelapses
export type TimelapseYear = { year: number; scene?: string; date?: string; cloud?: number; platform?: string;
  water?: number; green?: number; built?: number; seen?: number; missing?: string };
export type Timelapse = { id: string; name: string; bbox: number[]; km: number[]; zoom: number; summers: boolean; created: string; source?: "landsat" | "s2";
  state: "queued" | "running" | "done" | "error" | "stopped"; years: TimelapseYear[]; done: number; total: number; error?: string; attribution: string };
export const timelapses = () => get<{ running: string | null; timelapses: Timelapse[] }>("/thennow/timelapse");
export const makeTimelapse = (bbox: number[], name: string, summers: boolean, source: "landsat" | "s2" = "landsat") =>
  send<Timelapse>("POST", "/thennow/timelapse", { bbox, name, summers, source });

// A timelapse's frames played into a WebM video in the browser (MediaRecorder on a canvas), each year
// for `ms` milliseconds with the year written in a corner. Resolves to the video, or null where the browser cannot record.
export async function timelapseVideo(id: string, frames: { year: number }[], name: string, ms = 700): Promise<Blob | null> {
  if (typeof MediaRecorder === "undefined" || !frames.length) return null;
  const imgs = await Promise.all(frames.map((f) => new Promise<HTMLImageElement | null>((ok) => {
    const im = new Image();
    im.onload = () => ok(im);
    im.onerror = () => ok(null);
    im.src = frameUrl(id, f.year);
  })));
  const first = imgs.find((x) => x);
  if (!first) return null;
  const w = first.naturalWidth - (first.naturalWidth % 2), h = first.naturalHeight - (first.naturalHeight % 2);
  const canvas = document.createElement("canvas");
  canvas.width = w; canvas.height = h;
  const c = canvas.getContext("2d")!;
  const type = ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm"].find((t) => MediaRecorder.isTypeSupported(t));
  if (!type) return null;
  const rec = new MediaRecorder(canvas.captureStream(30), { mimeType: type, videoBitsPerSecond: 6_000_000 });
  const parts: Blob[] = [];
  rec.ondataavailable = (e) => { if (e.data.size) parts.push(e.data); };
  const done = new Promise<void>((ok) => { rec.onstop = () => ok(); });
  const draw = (i: number) => {
    const im = imgs[i];
    c.fillStyle = "#111"; c.fillRect(0, 0, w, h);
    if (im) c.drawImage(im, 0, 0, w, h);
    const size = Math.max(16, Math.round(h / 14));
    c.font = `600 ${size}px system-ui, sans-serif`;
    c.fillStyle = "rgba(0,0,0,0.55)"; c.fillRect(8, 8, c.measureText(String(frames[i].year)).width + 16, size + 12);
    c.fillStyle = "#fff"; c.fillText(String(frames[i].year), 16, 8 + size + 2);
    c.font = `${Math.round(size * 0.45)}px system-ui, sans-serif`;
    c.fillStyle = "rgba(255,255,255,0.85)"; c.fillText(name, 10, h - 10);
  };
  draw(0);
  rec.start();
  for (let i = 0; i < frames.length; i++) {
    draw(i);
    await new Promise((ok) => setTimeout(ok, ms));
  }
  rec.stop();
  await done;
  return new Blob(parts, { type: "video/webm" });
}
export const deleteTimelapse = (id: string) => send<{ ok: boolean }>("DELETE", `/thennow/timelapse/${id}`);
export const frameUrl = (id: string, year: number) => `/api/v1/thennow/timelapse/${id}/${year}.jpg`;

// Places to try, with their boxes (west, south, east, north).
export const TIMELAPSE_PLACES: [string, number[]][] = [
  ["Lake Pukaki and Tekapo", [170.05, -44.20, 170.60, -43.80]], ["Rolleston", [172.33, -43.66, 172.50, -43.57]],
  ["Auckland's edge (Pukekohe to Drury)", [174.85, -37.25, 175.05, -37.08]], ["Franz Josef Glacier", [170.10, -43.52, 170.30, -43.40]],
  ["Dubai", [55.05, 24.95, 55.45, 25.30]], ["Las Vegas", [-115.35, 35.95, -114.95, 36.35]], ["Aral Sea (north)", [60.4, 45.8, 61.8, 46.8]],
];

// The tile address of a picture named as Then and now names it (linz:, air:, maxar:, wayback:<date> with its release,
// s2:, esri:now), for a small still view of a place (a project's start and end pictures). Null when it cannot be drawn.
export function tilesFor(src: string, release?: number): string | null {
  const [kind, ...rest] = src.split(":");
  const r = rest.join(":");
  if (kind === "linz") return aerialTiles(r);
  if (kind === "air") return `${origin()}/api/v1/tiles/airphoto/{z}/{x}/{y}?t=${encodeURIComponent(r)}`;
  if (kind === "maxar") return `${origin()}/api/v1/tiles/maxar/{z}/{x}/{y}?t=${encodeURIComponent(r)}`;
  if (kind === "s2") return `${origin()}/api/v1/tiles/s2scene/{z}/{x}/{y}?t=${r}`;
  if (kind === "wayback" && release) return WAYBACK.replace("{release}", String(release));
  if (kind === "esri") return ESRI_NOW;
  return null;
}
