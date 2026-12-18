// The map's "Lines from a country" layer: from one country (Settings map_ties_entity, New Zealand to start)
// lines to whoever it fights, is allied with, counts as a rival, buys from, sells to or keeps bases in,
// or rings for how far its missiles reach (Settings map_ties_kind). Worked out by the API's /ties.

import { useEffect, useState } from "react";
import type { MapLine } from "@/components/WorldMap";
import { geo, ring, type Ties } from "@/lib/geopol";

export const TIES_LETTER = "Œ"; // its letter in lib/workspace MAP_LAYERS

export const TIE_KINDS: [string, string][] = [
  ["fighting", "Fighting"], ["allies", "Allies"], ["rivals", "Rivals"], ["buys", "Buys from"],
  ["sells", "Sells to"], ["bases", "Bases abroad"], ["missiles", "Missile reach"],
];

const esc = (v: unknown) => String(v ?? "").replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);

export type TiesLayer = {
  ties: Ties;
  lines: MapLine[];
  areas: GeoJSON.Feature[];
  legend: { label: string; color: string; shape: "dot" | "ring" | "outline" }[];
  count: string;
};

export function useTies(on: boolean, entity: string, kind: string): TiesLayer | null {
  const [got, setGot] = useState<TiesLayer | null>(null);
  useEffect(() => {
    if (!on || !entity) { setGot(null); return; }
    let live = true;
    geo.ties(entity, kind).then((t) => {
      if (!live) return;
      const lines: MapLine[] = t.items.map((i) => ({
        from: t.entity, to: i.to, value: Math.max(1, i.value || 1), color: i.color, dash: i.dash,
        fromAt: i.from, toAt: i.to_at, width: t.kind === "buys" || t.kind === "sells" ? undefined : 2.2,
        text: `<b>${esc(t.name)} → ${esc(i.name)}</b>${i.place ? `, ${esc(i.place)}` : ""}<br/>${esc(i.label)}`,
      }));
      const areas: GeoJSON.Feature[] = t.rings.map((r, n) => ({
        type: "Feature", geometry: { type: "Polygon", coordinates: [ring(r.at, r.km)] },
        properties: { key: `ties:ring:${n}`, color: r.color, opacity: 0.07, line: r.color, lw: 1.6, lo: 0.9, sort: 1, label: esc(r.label) },
      }));
      const colours = new Map<string, string>();
      for (const i of t.items) if (i.color && !colours.has(i.color)) colours.set(i.color, i.dash ? `${t.title} (dashed: theirs here, or claimed)` : t.title);
      const legend: TiesLayer["legend"] = [...colours].slice(0, 4).map(([color, label]) => ({ label, color, shape: "dot" as const }));
      for (const r of t.rings.slice(0, 4)) legend.push({ label: r.label.replace(/<[^>]+>/g, ""), color: r.color, shape: "ring" });
      const count = t.items.length ? `${t.items.length} ${t.kind === "missiles" ? "within reach" : "lines"}` : t.rings.length ? `${t.rings.length} rings` : "none found";
      setGot({ ties: t, lines, areas, legend, count });
    }).catch(() => live && setGot(null));
    return () => { live = false; };
  }, [on, entity, kind]);
  return got;
}
