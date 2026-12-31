// The main map's history mode (Then): on while a map panel has the World in year layer ("y").
// Today's background figure and today-only layers are put aside (they come back with Now);
// past and lasting layers stay. Here too: the map's view as a box, the History here answer for
// that view and year, the years events happened in view (for the year bar), weapons colouring
// and the turning-point battles as marks.

import { useEffect, useMemo, useState } from "react";
import type * as maplibregl from "maplibre-gl";
import type { MapMark } from "@/components/WorldMap";
import { api, type LongHere } from "@/lib/api";
import { yl } from "@/lib/long";
import { useSettings } from "@/lib/settings";
import { LEVEL_COLORS, SESHAT_WORDS, useWeaponLevels, useWeapons } from "@/lib/weapons";

export const THEN_LETTER = "y";
// Layers that belong with the past or last through it: the past itself, castles and their
// outlines, World Heritage and most-visited places, and the lie of the land.
// ýþÿµ¶: first peoples' land handed over, territories, languages, treaties and peoples (D-PLACE)
export const PAST_LETTERS = "yÇçHVpfvRBkÜÝßýþÿµ¶ĆŦ"; // also alliances, borders of the time and sea ice, which follow the Then year

export const isThen = (letters: string) => letters.includes(THEN_LETTER);

// The letters drawn in history mode: today-only layers left out unless Settings keeps them.
export function thenLetters(letters: string, keepToday: boolean): string {
  return keepToday ? letters : [...letters].filter((l) => PAST_LETTERS.includes(l)).join("");
}

export const setAside = (letters: string) => [...letters].filter((l) => !PAST_LETTERS.includes(l)).join("");

// The map's view as west, south, east, north, once it stops moving (east may pass 180).
export function useViewBox(map: maplibregl.Map | null, on: boolean): number[] | null {
  const [box, setBox] = useState<number[] | null>(null);
  useEffect(() => {
    if (!map || !on) { setBox(null); return; }
    const read = () => {
      const b = map.getBounds();
      let w = b.getWest(), e = b.getEast();
      if (e - w >= 360) { w = -180; e = 180; } else { const sh = Math.floor((w + 180) / 360) * 360; w -= sh; e -= sh; }
      const r = (v: number) => Math.round(v * 10) / 10;
      setBox((old) => {
        const next = [r(w), r(Math.max(-85, b.getSouth())), r(e), r(Math.min(85, b.getNorth()))];
        return old && old.every((v, i) => v === next[i]) ? old : next;
      });
    };
    read();
    map.on("moveend", read);
    return () => { map.off("moveend", read); };
  }, [map, on]);
  return box;
}

// History here for the view and year, asked a moment after either stops changing (Play moves
// the year often); the last answer stays on show while the next one comes.
const hereCache = new Map<string, Promise<LongHere>>();
export function useHistoryHere(box: number[] | null, year: number, on: boolean, kinds: string) {
  const s = useSettings();
  const win = s.history_map_window ?? 25;
  const [here, setHere] = useState<LongHere | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!on || !box) return;
    let live = true;
    setLoading(true);
    setError(null);
    const t = setTimeout(() => {
      const key = `${box.join(",")}|${year}|${win}|${kinds}`;
      if (!hereCache.has(key)) {
        if (hereCache.size > 60) hereCache.clear();
        const p = api.longHere(box, year, win, kinds);
        p.catch(() => hereCache.delete(key));
        hereCache.set(key, p);
      }
      hereCache.get(key)!.then((h) => { if (live) { setHere(h); setError(null); setLoading(false); } })
        .catch((e) => { if (live) { setError(String(e instanceof Error ? e.message : e)); setLoading(false); } });
    }, 350);
    return () => { live = false; clearTimeout(t); };
  }, [on, box?.join(","), year, win, kinds]); // eslint-disable-line react-hooks/exhaustive-deps
  return { here, error, loading };
}

// The years of the best-known events in view (all of history), for the strip on the year bar.
const yearsCache = new Map<string, Promise<number[]>>();
export function useEventYears(box: number[] | null, on: boolean): number[] {
  const [years, setYears] = useState<number[]>([]);
  useEffect(() => {
    if (!on || !box) return;
    let live = true;
    const t = setTimeout(() => {
      const crosses = box[2] > 180;
      const key = crosses ? "world" : box.join(",");
      if (!yearsCache.has(key)) {
        if (yearsCache.size > 30) yearsCache.clear();
        const p = api.longEvents({ bbox: crosses ? undefined : box.join(","), limit: 3000 }).then((ev) => ev.map((e) => e.year));
        p.catch(() => yearsCache.delete(key));
        yearsCache.set(key, p);
      }
      yearsCache.get(key)!.then((y) => live && setYears(y)).catch(() => live && setYears([]));
    }, 500);
    return () => { live = false; clearTimeout(t); };
  }, [on, box?.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  return years;
}

type Areas = { key: string; data: GeoJSON.FeatureCollection; count: number } | null;

// "Weapons then": each state coloured by the weapons it had (paler when estimated), else as given.
export function useWeaponAreas(areas: Areas, on: boolean, year: number): Areas {
  const lv = useWeaponLevels(on, year);
  const { w: wcat } = useWeapons();
  return useMemo(() => {
    if (!areas || !on || !lv) return areas;
    const names = new Map((wcat?.levels ?? []).map((l) => [l.id, l.name]));
    return { ...areas, key: `${areas.key}:w${lv.year}`, data: { ...areas.data, features: areas.data.features.map((f): GeoJSON.Feature => {
      const s = lv.levels[String(f.properties?.key)];
      if (!s) return { ...f, properties: { ...f.properties, color: "#bbbbbb", opacity: 0.2 } };
      const how = s.s === "nuclear" ? "nuclear power" : s.e ? "estimated from its region's dates" : "Seshat";
      const techs = s.t?.length ? `<br/><span style="opacity:.7">Had: ${s.t.map((t) => SESHAT_WORDS[t] ?? t).join(", ")}</span>` : "";
      const base = String(f.properties?.label ?? "").split("<br/>")[0];
      return { ...f, properties: { ...f.properties, color: LEVEL_COLORS[s.l] ?? "#999", opacity: s.e ? 0.35 : 0.8,
        label: `${base}<br/><b>${names.get(s.l) ?? `Level ${s.l}`}</b> (${how})${techs}` } };
    }) } };
  }, [areas, on, lv, wcat]);
}

const esc = (t: string) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// Battles where a weapon made the difference (Weapons), as rings near the year.
export function useBattleMarks(on: boolean, year: number, win: number): MapMark[] {
  const { w } = useWeapons();
  return useMemo(() => {
    if (!on || !w) return [];
    const names = new Map(w.weapons.map((x) => [x.id, x.name]));
    const reach = Math.max(win, 100);
    return w.battles.filter((b) => Math.abs(b.year - year) <= reach).map((b) => ({
      key: `battle:${b.id}`, lng: b.lon, lat: b.lat, color: LEVEL_COLORS[4], hollow: true, r: 8,
      opacity: Math.max(0.35, 1 - (0.65 * Math.abs(b.year - year)) / reach),
      label: `<b>${esc(b.name)}</b>, ${yl(b.year)}<br/>A battle where ${esc(b.weapons.map((x) => names.get(x) ?? x).join(", ").toLowerCase())} made the difference`
        + `<br/>${esc(b.what)}<br/><i>Click for Wikipedia</i>`,
      href: b.wiki ? `https://en.wikipedia.org/wiki/${b.wiki}` : undefined,
    }));
  }, [on, w, year, win]);
}
