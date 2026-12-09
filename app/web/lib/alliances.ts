// The map's Alliances and blocs layer: the members of the groups picked (Settings map_blocs, NATO to start)
// in the map's month, as areas over the country colours. The first group is filled in its colour (members
// that were suspended hatched, a stronger tier more solid), the others outlined in theirs. Shapes are the
// borders of that month (CShapes, when loaded), else today's countries.

import { useEffect, useState } from "react";
import { api, type MapBlocs } from "@/lib/api";
import { countryShapes } from "@/lib/geo";

export const ALLIANCES_LETTER = "Ü"; // its letter in lib/workspace MAP_LAYERS

const esc = (v: unknown) => String(v ?? "").replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
const bordersCache = new Map<string, Promise<GeoJSON.FeatureCollection & { loaded?: boolean }>>();
function borders(month: string) {
  if (!bordersCache.has(month)) {
    if (bordersCache.size > 24) bordersCache.clear();
    const p = api.mapBorders(month);
    p.catch(() => bordersCache.delete(month));
    bordersCache.set(month, p);
  }
  return bordersCache.get(month)!;
}

export type AllianceLayer = {
  areas: { key: string; data: GeoJSON.FeatureCollection; count: number };
  legend: { label: string; color: string; shape: "dot" | "ring" | "outline" }[];
  count: string;
  blocs: MapBlocs;
};

export function useAlliances(on: boolean, groups: string[], month: string, fill = 0.55): AllianceLayer | null {
  const [got, setGot] = useState<AllianceLayer | null>(null);
  const key = groups.join(",");
  useEffect(() => {
    if (!on || !groups.length) { setGot(null); return; }
    let live = true;
    const t = setTimeout(() => {
      Promise.all([api.mapBlocs(groups, month), borders(month).catch(() => null), countryShapes()]).then(([b, then, today]) => {
        if (!live) return;
        // A shape per entity: that month's borders when loaded, else today's country.
        const shapes = new Map<string, GeoJSON.Geometry>();
        for (const f of today.features) { const iso = f.properties?.iso3; if (iso && f.geometry) shapes.set(String(iso), f.geometry); }
        const usedThen = !!then && then.loaded !== false && then.features.length > 0;
        if (usedThen) for (const f of then!.features) { const e = f.properties?.entity; if (e && f.geometry && f.properties?.kind !== "label") shapes.set(String(e), f.geometry); }
        // Every group a country is in this month, for its hover text.
        const of = new Map<string, string[]>();
        for (const g of b.blocs) for (const mb of g.members) {
          const word = mb.status === "suspended" ? ` (suspended${mb.note ? `: ${esc(mb.note)}` : ""})` : mb.status === "stronger" ? ` (${esc(g.stronger_label || "full member")})` : "";
          of.set(mb.id, [...(of.get(mb.id) ?? []), `<span style="color:${g.colour}">■</span> ${esc(g.name)}${word}`]);
        }
        const features: GeoJSON.Feature[] = [];
        let missing = 0;
        b.blocs.forEach((g, i) => {
          for (const mb of g.members) {
            const geom = shapes.get(mb.id);
            if (!geom) { missing += 1; continue; }
            const label = `<b>${esc(mb.name)}</b>, ${b.month}<br/>${(of.get(mb.id) ?? []).join("<br/>")}`;
            features.push({ type: "Feature", geometry: geom, properties: i === 0
              ? { key: `bloc:${g.id}:${mb.id}`, color: g.colour, opacity: mb.status === "stronger" ? Math.min(1, fill + 0.2) : fill,
                hatch: mb.status === "suspended", line: g.colour, lw: 0.8, lo: 0.9, sort: 2, label }
              : { key: `bloc:${g.id}:${mb.id}`, color: g.colour, opacity: 0, line: g.colour, lw: 2.4 - Math.min(1, (i - 1) * 0.4), lo: 0.95, sort: 3, label } });
          }
        });
        const legend: AllianceLayer["legend"] = b.blocs.map((g, i) => ({ label: `${g.name}${g.exists ? "" : " (not yet / no longer)"}: ${g.members.length} members${i === 0 ? "" : ", outlined"}`,
          color: g.colour, shape: (i === 0 ? "dot" : "outline") as "dot" | "outline" }));
        if (b.blocs[0]?.members.some((m) => m.status === "suspended")) legend.push({ label: "hatched: suspended or not taking part", color: b.blocs[0].colour, shape: "ring" });
        const count = `${b.blocs.map((g) => `${g.name} ${g.members.length}`).join(", ")} in ${b.month}${usedThen ? "" : " (today's outlines)"}${missing ? `; ${missing} without a shape` : ""}`;
        setGot({ areas: { key: `blocs:${key}:${b.month}:${usedThen ? 1 : 0}:${fill}`, data: { type: "FeatureCollection", features }, count: features.length }, legend, count, blocs: b });
      }).catch(() => live && setGot(null));
    }, 120); // the month bar playing moves it often
    return () => { live = false; clearTimeout(t); };
  }, [on, key, month, fill]); // eslint-disable-line react-hooks/exhaustive-deps
  return on ? got : null;
}
