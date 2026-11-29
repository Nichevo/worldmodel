// Weapons through time: the catalogue (weapons.yaml through /long/weapons), each state's level
// in a year (/long/weapons/levels) and the colours of the levels.

import { useEffect, useState } from "react";
import { get } from "@/lib/api";

export type WeaponLevel = { id: number; name: string; note: string };
export type Weapon = {
  id: string; name: string; lane: string; level: number; year: number; approx: boolean; common: number | null;
  place: string; lat: number; lon: number; what: string; wiki: string; seshat: string | null;
  spread: Record<string, number>; seshat_have: number | null; seshat_coded: number | null; seshat_first: Record<string, number>;
};
export type WeaponBattle = { id: string; name: string; year: number; lat: number; lon: number; weapons: string[]; wiki: string; what: string };
export type AotearoaEvent = { year: number; title: string; lat: number; lon: number; wiki: string; what: string };
export type WeaponsOverview = {
  levels: WeaponLevel[]; lanes: { id: string; name: string }[]; regions: { id: string; name: string }[];
  region_levels: Record<string, Record<string, number>>;
  nuclear: { wikidata: string; name: string; from: number; to: number | null; note?: string }[];
  weapons: Weapon[]; battles: WeaponBattle[];
  aotearoa: { intro: string; links: { label: string; href: string }[]; events: AotearoaEvent[] };
  seshat: { states: number; vintage: string | null };
};
// Per polity key: level, 1 when estimated, where from (seshat, region, nuclear), Seshat technologies and id.
export type StateLevel = { l: number; e: 0 | 1; s: "seshat" | "region" | "nuclear"; t?: string[]; id?: string };
export type WeaponLevels = { year: number; levels: Record<string, StateLevel>; counts: Record<string, number>; coded: number; total: number; seshat_url: string };
export type WeaponForts = { centuries: { century: number; castle: number; fort: number; star: number }[]; undated: number; total: number };

export const weaponsApi = {
  overview: () => get<WeaponsOverview>("/long/weapons"),
  levels: (year: number) => get<WeaponLevels>("/long/weapons/levels", { year }),
  forts: () => get<WeaponForts>("/long/weapons/forts"),
};

// Level colours: earth and metal for the old levels, then strong hues for the gun and machine
// ages, amber for nuclear (readable on the light and dark maps).
export const LEVEL_COLORS: Record<number, string> = {
  1: "#9a9584", 2: "#b8732e", 3: "#5f7186", 4: "#d0533a", 5: "#8b4aa8", 6: "#2f8a5c", 7: "#2f6fbf", 8: "#e0a800",
};

// Seshat's variable names in plain words.
export const SESHAT_WORDS: Record<string, string> = {
  coppers: "copper", bronzes: "bronze", irons: "iron", steels: "steel", "composite-bows": "composite bows", crossbows: "crossbows",
  chainmails: "mail", "plate-armors": "plate armour", horses: "horses", elephants: "war elephants",
  "tension-siege-engines": "catapults", "sling-siege-engines": "trebuchets", "handheld-firearms": "hand guns",
  "gunpowder-siege-artilleries": "gunpowder artillery", "specialized-military-vessels": "warships", "modern-fortifications": "gun-age forts",
};

let overview: Promise<WeaponsOverview> | null = null;

export function useWeapons(): { w: WeaponsOverview | null; error: string | null } {
  const [w, setW] = useState<WeaponsOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    overview ??= weaponsApi.overview();
    overview.then((x) => live && setW(x)).catch((e) => { overview = null; if (live) setError(String(e)); });
    return () => { live = false; };
  }, []);
  return { w, error };
}

const levelCache = new Map<number, Promise<WeaponLevels>>();

// Each state's level in a year (fetched a moment after the year stops changing), or null when off.
export function useWeaponLevels(on: boolean, year: number): WeaponLevels | null {
  const [got, setGot] = useState<WeaponLevels | null>(null);
  useEffect(() => {
    if (!on) { setGot(null); return; }
    let live = true;
    const t = setTimeout(() => {
      if (!levelCache.has(year)) {
        if (levelCache.size > 200) levelCache.clear();
        const p = weaponsApi.levels(year);
        p.catch(() => levelCache.delete(year));
        levelCache.set(year, p);
      }
      levelCache.get(year)!.then((x) => live && setGot(x)).catch(() => live && setGot(null));
    }, 120);
    return () => { live = false; clearTimeout(t); };
  }, [on, year]);
  return got;
}

// Years on the timeline: a stretched scale so the last five centuries get half the width.
export function timeX(y: number, left: number, width: number): number {
  const f = y < 0 ? 0.26 * (y + 3500) / 3500 : y < 1500 ? 0.26 + 0.24 * y / 1500 : 0.5 + 0.5 * (y - 1500) / 525;
  return left + Math.max(0, Math.min(1, f)) * width;
}
