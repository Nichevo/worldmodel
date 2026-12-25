"use client";

import { useEffect, useMemo, useState } from "react";
import PickOne, { type Choice, type ChoiceSection } from "@/components/PickOne";
import { api, type Entity } from "@/lib/api";
import { useSettings } from "@/lib/settings";
import { KEY_COUNTRIES } from "@/lib/topics";

// One country: your key countries first, then those picked lately, then every country A to Z; typing finds one by any part
// of its name or by its code. optional: a first row for no country (its text is the placeholder). among: only these
// countries (those a page has figures for), with a note each if given. first: other choices to put on top.
// groups: blocs, continents and income groups in place of the countries, or after them.
let cache: Promise<Entity[]> | null = null;
const everything = () => (cache ??= api.entities().catch(() => { cache = null; return []; }));

const LATELY = "worldmodel-countries-lately", KEEP = 5;
const lately = (): string[] => {
  try { const l = JSON.parse(localStorage.getItem(LATELY) ?? "[]"); return Array.isArray(l) ? l.filter((x) => typeof x === "string") : []; } catch { return []; }
};

const GROUPS: [string, string[]][] = [["Your groups", ["my_group"]], ["World and continents", ["world", "continent"]], ["Regions", ["subregion", "intermediate_region"]],
  ["Blocs and alliances", ["bloc", "alliance", "group"]], ["Income groups", ["income_group"]]];

export default function CountryChoice({ value, onChange, label = "Country", placeholder, optional = false, among, first, groups, width }: {
  value: string; onChange: (id: string) => void; label?: string; placeholder?: string; optional?: boolean;
  among?: (string | Choice)[]; first?: Choice[]; groups?: "only" | "too"; width?: number;
}) {
  const s = useSettings();
  const [all, setAll] = useState<Entity[] | null>(null);
  const [recent, setRecent] = useState<string[]>([]);
  useEffect(() => { everything().then(setAll); setRecent(lately()); }, []);
  const key = s.discover_key_countries;
  const sections = useMemo((): ChoiceSection[] => {
    const known = new Map((all ?? []).map((e) => [e.entity_id, e]));
    const choice = (e: Entity): Choice => ({ id: e.entity_id, name: e.short_name || e.name, also: `${e.name} ${e.iso2 ?? ""} ${e.iso3 ?? ""}` });
    const az = (a: Choice, b: Choice) => a.name.localeCompare(b.name);
    const top = first?.length ? [{ title: "", items: first }] : [];
    const blocs = groups ? GROUPS.map(([title, types]) => ({ title, items: (all ?? []).filter((e) => types.includes(e.type)).map(choice).sort(az) })) : [];
    if (groups === "only") return [...top, ...blocs];
    const list = (among ? among.map((x): Choice => {
      const c = typeof x === "string" ? { id: x, name: "" } : x;
      const e = known.get(c.id);
      return { ...(e ? choice(e) : c), ...(c.name ? { name: c.name } : e ? {} : { name: c.id }), note: c.note };
    }) : (all ?? []).filter((e) => e.type === "country").map(choice)).sort(az);
    if (list.length <= 12) return [...top, { title: "", items: list }, ...blocs];
    const by = new Map(list.map((c) => [c.id, c]));
    const keys = (key || "").split(",").map((x) => x.trim().toUpperCase()).filter((x) => by.has(x));
    const mine = keys.length ? keys : KEY_COUNTRIES.map((k) => k.id).filter((x) => by.has(x));
    const pickOf = (ids: string[]) => ids.map((x) => by.get(x)!);
    return [...top, { title: "Key countries", items: pickOf(mine) }, { title: "Picked lately", items: pickOf(recent.filter((x) => by.has(x) && !mine.includes(x))) },
      { title: "A to Z", items: list }, ...blocs];
  }, [all, among, first, groups, key, recent]);
  const pick = (id: string) => {
    if (id && groups !== "only" && !first?.some((c) => c.id === id)) {
      const next = [id, ...lately().filter((x) => x !== id)].slice(0, KEEP);
      try { localStorage.setItem(LATELY, JSON.stringify(next)); } catch { /* not kept */ }
      setRecent(next);
    }
    onChange(id);
  };
  return <PickOne sections={sections} value={value} onChange={pick} label={label} placeholder={placeholder} any={optional ? placeholder ?? "Any country" : undefined}
    width={width} loading={!all} />;
}
