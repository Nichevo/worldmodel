// Peoples and cultures, old trade routes and war campaigns on the history maps: their data and the
// war being played.

import { useEffect, useState, useSyncExternalStore } from "react";
import { get, send } from "@/lib/api";
import { setMapYear } from "@/lib/longYear";

export const TRADE_LETTER = "Ŧ";

export type PastPeople = { key: string; name: string; kind: "people" | "culture" | "broad"; map: number; faint: boolean; raw?: string; at: [number, number]; size: number };
export type TradeRoute = { id: string; name: string; from: number; to: number; kind: "land" | "river" | "sea"; layer: string | null; goods: string; text: string;
  links: { label: string; url: string }[]; paths: [number, number][][]; stops: [string, number, number][] };
export type WarSide = { name: string; who: string; states: { name: string; years: [number, number][] }[] };
export type WarStep = { year: number; when: string; title: string; text: string; figures: string; wiki: string | null;
  moves: { side: "a" | "b"; line: [number, number][] }[]; battles: { name: string; lon: number; lat: number; won: "a" | "b" | null }[]; front: [number, number][] | null; out?: string[] };
export type War = { id: string; name: string; from: number; to: number; wiki: string; box: [number, number, number, number]; end: string;
  towns: [string, number, number][]; a: WarSide; b: WarSide; steps: WarStep[]; split: string[] | null; ground: number[] | null; north: "a" | "b" | null };
export type WarLand = { a: GeoJSON.Geometry; b: GeoJSON.Geometry } | null;

// Asked once and kept; a failed ask is tried again next time.
function once<T>(make: () => Promise<T>) {
  let p: Promise<T> | null = null;
  return () => { p ??= make(); p.catch(() => { p = null; }); return p; };
}
function useOnce<T>(on: boolean, ask: () => Promise<T>): T | null {
  const [got, setGot] = useState<T | null>(null);
  useEffect(() => {
    if (!on) return;
    let live = true;
    ask().then((v) => live && setGot(v)).catch(() => {});
    return () => { live = false; };
  }, [on, ask]);
  return got;
}
const askWars = once(() => get<War[]>("/long/campaigns"));
const askRoutes = once(() => get<{ routes: TradeRoute[]; loaded: { roman_roads: boolean } }>("/long/trade-routes"));
export const useWars = (on: boolean) => useOnce(on, askWars);
export const useTradeRoutes = (on: boolean) => useOnce(on, askRoutes);

const landAsks = new Map<string, () => Promise<WarLand[]>>();
export function useWarLands(war: War | null): WarLand[] | null {
  const [got, setGot] = useState<{ id: string; lands: WarLand[] } | null>(null);
  const id = war && (war.split || war.ground) ? war.id : null;
  useEffect(() => {
    if (!id) return;
    let live = true;
    if (!landAsks.has(id)) landAsks.set(id, once(() => get<WarLand[]>(`/long/campaigns/${encodeURIComponent(id)}/lands`)));
    landAsks.get(id)!().then((lands) => live && setGot({ id, lands })).catch(() => {});
    return () => { live = false; };
  }, [id]);
  return id && got?.id === id ? got.lands : null;
}

// The peoples to draw in a year with their shapes (each shape fetched once).
const shapes = new Map<string, GeoJSON.Geometry>();
const years = new Map<number, Promise<PastPeople[]>>();
async function peoplesIn(y: number): Promise<PastPeople[]> {
  const { peoples } = await get<{ peoples: PastPeople[] }>("/long/peoples", { year: y });
  const missing = peoples.map((p) => p.key).filter((k) => !shapes.has(k));
  for (let i = 0; i < missing.length; i += 600) {
    for (const [k, g] of Object.entries(await send<Record<string, GeoJSON.Geometry>>("POST", "/long/peoples/shapes", { keys: missing.slice(i, i + 600) }))) shapes.set(k, g);
  }
  return peoples.filter((p) => shapes.has(p.key));
}
export const peopleShape = (key: string) => shapes.get(key)!;
export function usePeoples(on: boolean, y: number): PastPeople[] | null {
  const [got, setGot] = useState<PastPeople[] | null>(null);
  useEffect(() => {
    if (!on) { setGot(null); return; }
    let live = true;
    // A moment after the year stops changing, as the states do (lib/longYear).
    const t = setTimeout(() => {
      if (!years.has(y)) {
        if (years.size > 60) years.clear();
        const p = peoplesIn(y);
        p.catch(() => years.delete(y));
        years.set(y, p);
      }
      years.get(y)!.then((p) => live && setGot(p)).catch(() => live && setGot(null));
    }, years.has(y) ? 0 : 200);
    return () => { live = false; clearTimeout(t); };
  }, [on, y]);
  return on ? got : null;
}

// The war being played: which one, and the step shown. The Then year follows it.
export type WarAt = { id: string; step: number };
let playing: WarAt | null = null;
const subs = new Set<() => void>();
export function playWar(war: War | null, step = 0) {
  if (war) {
    playing = { id: war.id, step: Math.max(0, Math.min(war.steps.length - 1, step)) };
    setMapYear(war.steps[playing.step].year);
  } else playing = null;
  subs.forEach((f) => f());
}
export const useWarAt = () => useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => playing, () => null);

export const WAR_A = "#c0392b", WAR_B = "#1f4fa8";

const fights = (side: WarSide, year: number, names: unknown[]) =>
  side.states.some((s) => names.includes(s.name) && (!s.years.length || s.years.some(([f, t]) => year >= f && year <= t)));

type Areas = { key: string; data: GeoJSON.FeatureCollection; count: number } | null;
// The states alive that year in the two sides' colours, everyone else grey. A war told by its front line
// has its own land, each side of the line, in place of the states fighting over it.
export function warAreas(areas: Areas, war: War, step: number, lands: WarLand[] | null): Areas {
  if (!areas) return null;
  // Land shaded by the front line because no borders are recorded: WarPlayer draws it, over a plain map.
  if (war.ground) return { ...areas, key: `war:${war.id}`, count: 0, data: { type: "FeatureCollection", features: [] } };
  const st = war.steps[step];
  const land = lands?.[step] ?? null;
  const hidden = land ? war.split ?? [] : [];
  const paint = (side: "a" | "b" | null) => (side ? { color: side === "a" ? WAR_A : WAR_B, opacity: 0.55, line: side === "a" ? WAR_A : WAR_B, lw: 1, lo: 0.8 }
    : { color: "#8a8578", opacity: 0.22, lo: 0.35 });
  // A member state is on its own side where one is named; else on the side of the empire it belongs to.
  const sideOf = (p: GeoJSON.GeoJsonProperties): "a" | "b" | null => {
    for (const n of [p?.name, p?.whole]) {
      if (st.out?.includes(n)) return null; // not in the war yet at this step
      if (fights(war.a, st.year, [n])) return "a";
      if (fights(war.b, st.year, [n])) return "b";
    }
    return null;
  };
  const features = areas.data.features.filter((f) => !hidden.includes(String(f.properties?.name))).map((f): GeoJSON.Feature => {
    const side = sideOf(f.properties);
    const base = String(f.properties?.label ?? "").split("<br/>")[0];
    return { ...f, properties: { ...f.properties, ...paint(side), label: `${base}<br/>${side ? `On the side of ${war[side].name}` : "Not coloured as a side in this war"}` } };
  });
  if (land) for (const side of ["a", "b"] as const) {
    features.push({ type: "Feature", geometry: land[side], properties: { key: `war:${side}`, ...paint(side),
      label: `<b>${war[side].name}</b><br/>Land held, roughly: ${st.when}` } });
  }
  return { ...areas, key: `${areas.key}:war:${war.id}:${step}:${land ? 1 : 0}`, data: { type: "FeatureCollection", features } };
}

// The war (and its step) a battle dot on the history map belongs to: the same name, close by, near the year.
export function warOfMark(wars: War[] | null, mark: { lng: number; lat: number; label: string }, year: number, win: number): { war: War; step: number } | null {
  const title = (/<b>(.*?)<\/b>/.exec(mark.label)?.[1] ?? "").toLowerCase();
  if (!title) return null;
  for (const war of wars ?? []) {
    for (let i = 0; i < war.steps.length; i++) {
      const s = war.steps[i];
      if (Math.abs(s.year - year) > win + 1) continue;
      if (s.battles.some((b) => title.includes(b.name.toLowerCase()) && Math.abs(b.lat - mark.lat) < 2 && Math.abs(b.lon - mark.lng) < 3)) return { war, step: i };
    }
  }
  return null;
}
