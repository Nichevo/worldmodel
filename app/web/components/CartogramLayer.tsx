"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import IndicatorSelect from "@/components/IndicatorSelect";
import type { MapCartogram, Scale } from "@/components/WorldMap";
import { api, type Indicator, type MapRange } from "@/lib/api";
import {
  CARTO_DEFAULT, cartoOptions, cartoScale, cartoShapes, cartoToken, fillBounds, fillLevel, fixedScale,
  type CartoColour, type CartoOptions, type CartoShape, type CartoUnder,
} from "@/lib/cartogram";
import { cssVar } from "@/lib/colors";
import { compact, formatValue } from "@/lib/format";
import { countryCentres, countryShapes } from "@/lib/geo";
import { continentColor, continentVar } from "@/lib/look";
import { NO_INDICATOR } from "@/lib/workspace";

// The cartogram layer on the main map (lib/cartogram): its circles for MapView, a few lines for
// the map's key, and its options in the Layers panel.

const rangeCache = new Map<string, Promise<MapRange>>();
function useRangeOf(indicator: string | null): MapRange | null {
  const [range, setRange] = useState<MapRange | null>(null);
  useEffect(() => {
    if (!indicator) { setRange(null); return; }
    let live = true;
    if (!rangeCache.has(indicator)) {
      const p = api.mapRange(indicator);
      p.catch(() => rangeCache.delete(indicator));
      rangeCache.set(indicator, p);
    }
    rangeCache.get(indicator)!.then((r) => live && setRange(r)).catch(() => live && setRange({ indicator, years: [], last_estimate_year: null, rows: {} }));
    return () => { live = false; };
  }, [indicator]);
  return range;
}

// The world's own figure (entity "world") for each year, for the key's headline.
const worldCache = new Map<string, Promise<Map<number, number>>>();
function useWorldOf(indicator: string | null): Map<number, number> | null {
  const [w, setW] = useState<Map<number, number> | null>(null);
  useEffect(() => {
    if (!indicator) { setW(null); return; }
    let live = true;
    if (!worldCache.has(indicator)) {
      const p = api.series(indicator, ["world"]).then((rs) => new Map(rs.filter((r) => r.entity_id === "world" && r.value !== null)
        .map((r) => [+r.period.slice(0, 4), r.value] as [number, number])));
      p.catch(() => worldCache.delete(indicator));
      worldCache.set(indicator, p);
    }
    worldCache.get(indicator)!.then((x) => live && setW(x)).catch(() => live && setW(new Map()));
    return () => { live = false; };
  }, [indicator]);
  return w;
}

// Each country's figure at the year, or its latest in the ten years before.
function pickAt(range: MapRange | null, keep: (id: string) => boolean, want: number | null) {
  const out: { id: string; value: number; year: number }[] = [];
  if (!range || want === null) return out;
  const upTo = range.years.reduce((b, y, i) => (y <= want ? i : b), -1);
  for (const [id, vs] of Object.entries(range.rows)) {
    if (!keep(id)) continue;
    for (let i = upTo; i >= 0 && range.years[i] >= want - 10; i--) {
      const v = vs[i];
      if (v !== null && v !== undefined) { out.push({ id, value: v, year: range.years[i] }); break; }
    }
  }
  return out;
}

let placesCache: Promise<{ centres: Record<string, [number, number]>; names: Record<string, string>; continents: Record<string, string> }> | null = null;
function usePlaces() {
  const [p, setP] = useState<Awaited<NonNullable<typeof placesCache>> | null>(null);
  useEffect(() => {
    if (!placesCache) {
      placesCache = Promise.all([
        countryCentres(),
        countryShapes(),
        api.memberships({ type: "continent" }).catch(() => [] as { member_id: string; group_name: string }[]),
      ]).then(([centres, shapes, ms]) => ({
        centres,
        names: Object.fromEntries(shapes.features.map((f) => {
          const pr = f.properties as { iso3?: string; name?: string } | null;
          return [pr?.iso3 ?? "", pr?.name ?? pr?.iso3 ?? ""];
        })),
        continents: Object.fromEntries(ms.map((m) => [m.member_id, m.group_name])),
      }));
      placesCache.catch(() => { placesCache = null; });
    }
    let live = true;
    placesCache.then((x) => live && setP(x)).catch(() => undefined);
    return () => { live = false; };
  }, []);
  return p;
}

const esc = (v: unknown) => String(v ?? "").replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
// A figure that adds up across countries (people, money, tonnes), so circle areas compare totals.
export const sums = (ind: Indicator | undefined) => !!ind && (ind.agg_method === "sum" || ind.unit === "people");
const bandOf = (scale: Scale, v: number) => scale.breaks.filter((b) => v >= b).length;

export type CartoFillInfo = { name: string; lo: string; hi: string; world: string | null; worldLevel: number | null; missing: number };
export type CartoKeyInfo = {
  name: string; year: number | null; shape: CartoShape; biggest: { name: string; value: string } | null; total: string | null; shown: number;
  colour: CartoColour; continents: string[]; note: string | null; projected: boolean; world: string | null; fill: CartoFillInfo | null;
};

// The circles for one map panel: the figure at the map's year (or each country's latest figure in
// the ten years before it), on one scale for every year unless asked otherwise.
export function useCartogram(on: boolean, token: string, year: number | null, indicators: Indicator[],
  mapValues: { entity_id: string; value: number }[], mapScale: Scale | null): { layer: MapCartogram | null; info: CartoKeyInfo | null } {
  const o = cartoOptions(token);
  const range = useRangeOf(on ? o.indicator : null);
  const places = usePlaces();
  const fillRange = useRangeOf(on && o.fill ? o.fill : null);
  const worldSize = useWorldOf(on && o.fill ? o.indicator : null);
  const worldFill = useWorldOf(on && o.fill ? o.fill : null);
  const ind = indicators.find((i) => i.indicator_id === o.indicator);
  const fillInd = o.fill ? indicators.find((i) => i.indicator_id === o.fill) : undefined;
  const want = year ?? range?.last_estimate_year ?? range?.years[range.years.length - 1] ?? null;
  const picked = useMemo(() => !places ? [] : pickAt(range, (id) => !!places.centres[id], want).filter((p) => p.value > 0), [range, places, want]);
  const fills = useMemo(() => new Map(pickAt(fillRange, () => true, want).map((p) => [p.id, p])), [fillRange, want]);
  const bounds = useMemo(() => !fillRange || !places ? null
    : fillBounds(Object.entries(fillRange.rows).filter(([id]) => places.centres[id]).flatMap(([, vs]) => vs.filter((v): v is number => v !== null && v !== undefined))),
  [fillRange, places]);
  const scale = useMemo(() => {
    if (!range || !places) return null;
    return o.fixed ? fixedScale(range.rows, range.years.length, (id) => !!places.centres[id]) ?? cartoScale(picked.map((p) => p.value))
      : cartoScale(picked.map((p) => p.value));
  }, [range, places, picked, o.fixed]); // eslint-disable-line react-hooks/exhaustive-deps
  const mapKey = o.colour === "m" ? `${mapValues.length}:${mapScale?.breaks.join(",")}:${mapScale?.colors.join(",")}` : "";
  const layer = useMemo(() => {
    if (!on || !places || !scale || !picked.length) return null;
    const byMap = new Map(mapValues.map((v) => [v.entity_id, v.value]));
    const one = cssVar("--series-1") || "#2c4f9e";
    const none = cssVar("--muted") || "#999";
    const fmt = (v: number) => formatValue(v, ind?.unit ?? "", ind?.decimals ?? 1);
    const fmtFill = (v: number) => formatValue(v, fillInd?.unit ?? "", fillInd?.decimals ?? 1);
    const items = picked.map((p) => {
      const name = places.names[p.id] || p.id;
      const mv = byMap.get(p.id);
      const color = o.colour === "o" ? one
        : o.colour === "m" ? (mv !== undefined && mapScale?.colors.length ? mapScale.colors[bandOf(mapScale, mv)] : none)
        : continentColor(places.continents[p.id]) || none;
      const late = want !== null && p.year < want ? ` <span style="opacity:.7">(latest, ${p.year})</span>` : ` <span style="opacity:.7">${p.year}</span>`;
      const f = o.fill ? fills.get(p.id) : undefined;
      const fillLine = !o.fill ? "" : f
        ? `<br/>${esc(fillInd?.name ?? o.fill)}: ${esc(fmtFill(f.value))}${f.year !== want ? ` <span style="opacity:.7">(latest, ${f.year})</span>` : ""}`
        : `<br/><span style="opacity:.7">${esc(fillInd?.name ?? o.fill)}: no figure</span>`;
      const how = o.fill ? "Area in proportion to the figure, the darker part to the second" : "Area in proportion to the figure";
      return { id: p.id, name, value: p.value, year: p.year, color,
        short: f ? `${compact(p.value)} · ${compact(f.value)}` : compact(p.value),
        level: f && bounds ? fillLevel(f.value, bounds) : null,
        label: `<b>${esc(name)}</b><br/>${esc(ind?.name ?? o.indicator)}: ${esc(fmt(p.value))}${late}${fillLine}<br/><span style="opacity:.7">${how}. Click for the country</span>` };
    });
    const { shapes, labels, fills: fillShapes } = cartoShapes(items, places.centres, scale, o.shape);
    return { key: `${o.indicator}|${want}|${o.shape}|${o.colour}|${o.fixed}|${scale.k}|${mapKey}|${o.fill}|${fills.size}`, shapes, labels,
      fills: o.fill ? fillShapes : null, under: o.under } as MapCartogram;
  }, [on, places, scale, picked, o.shape, o.colour, o.under, mapKey, ind?.name, o.fill, fills, bounds, fillInd?.name]); // eslint-disable-line react-hooks/exhaustive-deps
  const info = useMemo<CartoKeyInfo | null>(() => {
    if (!on) return null;
    const top = [...picked].sort((a, b) => b.value - a.value)[0];
    const fmt = (v: number) => formatValue(v, ind?.unit ?? "", ind?.decimals ?? 1);
    const total = picked.reduce((t, p) => t + p.value, 0);
    const fmtFill = (v: number) => formatValue(v, fillInd?.unit ?? "", fillInd?.decimals ?? 1);
    const wf = want !== null ? worldFill?.get(want) : undefined;
    const ws = want !== null ? worldSize?.get(want) : undefined;
    const fill: CartoFillInfo | null = o.fill && bounds ? {
      name: fillInd?.name ?? o.fill, lo: fmtFill(bounds[0]), hi: fmtFill(bounds[1]),
      world: wf !== undefined ? fmtFill(wf) : null, worldLevel: wf !== undefined ? fillLevel(wf, bounds) : null,
      missing: picked.filter((p) => !fills.has(p.id)).length,
    } : null;
    return {
      projected: want !== null && range?.last_estimate_year != null && want > range.last_estimate_year,
      world: ws !== undefined ? fmt(ws) : null, fill,
      name: ind?.name ?? o.indicator, year: want, shape: o.shape, shown: picked.length, colour: o.colour,
      biggest: top ? { name: places?.names[top.id] || top.id, value: fmt(top.value) } : null,
      total: sums(ind) && picked.length ? fmt(total) : null,
      continents: o.colour === "k" && places ? [...new Set(picked.map((p) => places.continents[p.id]).filter(Boolean))].sort() : [],
      note: range && !range.years.length ? "No figures for this yet." : range && places && !picked.length ? `No country has a figure in the ten years to ${want}.` : null,
    };
  }, [on, picked, ind, o.indicator, o.colour, o.shape, want, places, range, o.fill, fillInd, bounds, fills, worldFill, worldSize]);
  return { layer, info };
}

// The cartogram's lines in the map's key: what sizes the circles, the biggest, and the colours.
// A small glass: a circle filled to a level, as on the map.
function Glass({ level, size = 34 }: { level: number; size?: number }) {
  const r = size / 2 - 1.5, y = size / 2 + r - 2 * r * level;
  const half = Math.sqrt(Math.max(0, r * r - (y - size / 2) ** 2));
  return (
    <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true" style={{ flex: "none" }}>
      <circle cx={size / 2} cy={size / 2} r={r} fill="var(--series-1)" fillOpacity={0.25} stroke="var(--series-1)" strokeWidth={1.2} />
      {level > 0.005 && <path d={`M ${size / 2 - half} ${y} A ${r} ${r} 0 ${level > 0.5 ? 1 : 0} 0 ${size / 2 + half} ${y} Z`} fill="var(--series-1)" fillOpacity={0.8} />}
      <line x1={size / 2 - half} x2={size / 2 + half} y1={y} y2={y} stroke="var(--ink)" strokeWidth={1} />
    </svg>
  );
}

export function CartoKey({ info, onChange }: { info: CartoKeyInfo; onChange?: () => void }) {
  const f = info.fill;
  return (
    <div className="key-carto small">
      {f && info.year !== null && (info.world || f.world) && (
        <div className="key-carto-world" style={{ display: "flex", alignItems: "center", gap: 8, margin: "2px 0 4px" }}>
          <div style={{ textAlign: "right", lineHeight: 1.15 }}>
            <div style={{ fontSize: "1.35em", fontWeight: 600 }}>{info.year}{info.projected && <span className="muted" style={{ fontSize: ".6em", fontWeight: 400 }}> projected</span>}</div>
            {info.world && <div>World {info.world}</div>}
          </div>
          {f.worldLevel !== null && <Glass level={f.worldLevel} />}
          {f.world && <div style={{ lineHeight: 1.15 }}><b>{f.world}</b><div className="muted">{f.name.toLowerCase()}</div></div>}
        </div>
      )}
      <div>
        <span className="key-carto-dot" aria-hidden="true" style={info.shape === "s" ? { borderRadius: 2 } : undefined} /> {info.shape === "s" ? "Squares" : "Circles"} sized by <b>{info.name}</b>{info.year !== null ? `, ${info.year}` : ""}
        {onChange && <> <button className="link small" onClick={onChange} title="Pick the figure, shape and colours in Layers">Change…</button></>}
      </div>
      {info.note ? <div className="muted">{info.note}</div> : (
        <div className="muted">
          {info.biggest ? <>Biggest {info.biggest.name} {info.biggest.value}</> : null}
          {info.total ? <> · {info.shown} countries {info.total} in all</> : <> · {info.shown} countries</>}
          {info.colour === "m" ? " · coloured as the map" : null}
        </div>
      )}
      {f && (
        <div className="muted">
          Darker part: <b>{f.name}</b>, empty at {f.lo}, full at {f.hi}{f.missing ? ` · ${f.missing} with no figure left empty` : ""}
        </div>
      )}
      {info.continents.length > 0 && (
        <div className="chips-row" style={{ gap: 8, flexWrap: "wrap" }}>
          {info.continents.map((g) => <span key={g}><span className="swatch round" style={{ background: `var(${continentVar(g)})` }} /> {g}</span>)}
        </div>
      )}
    </div>
  );
}

// The cartogram's options in the Layers panel (kept in the panel's link, so each map can have its own).
export function CartoPick({ token, onChange, indicators }: { token: string; onChange: (token: string) => void; indicators: Indicator[] }) {
  const o = cartoOptions(token);
  const put = (patch: Partial<CartoOptions>) => onChange(cartoToken({ ...o, ...patch }));
  const ind = indicators.find((i) => i.indicator_id === o.indicator);
  const seg = <T extends string>(label: string, value: T, opts: [T, string, string?][], set: (v: T) => void) => (
    <div className="lp-carto-row">
      <span className="small muted">{label}</span>
      <div className="seg small" role="group" aria-label={label}>
        {opts.map(([v, l, t]) => <button key={v} className={value === v ? "on" : ""} aria-pressed={value === v} title={t} onClick={() => set(v)}>{l}</button>)}
      </div>
    </div>
  );
  return (
    <div className="lp-section lp-carto">
      <label className="small">Size by <IndicatorSelect indicators={indicators.filter((i) => i.available)} value={o.indicator} onChange={(id) => put({ indicator: id })} /></label>
      <label className="small" title="A second figure shown inside each circle, as a darker part filled up to its level, like water in a glass (the same scale in every year)">
        Fill by <IndicatorSelect indicators={indicators.filter((i) => i.available)} value={o.fill || NO_INDICATOR} none="None"
          onChange={(id) => put({ fill: id === NO_INDICATOR ? "" : id })} />
      </label>
      {!o.fill && indicators.some((i) => i.indicator_id === "median_age" && i.available) && (
        <button className="link small" onClick={() => put({ fill: "median_age" })}>Fill by median age</button>
      )}
      {ind && !sums(ind) && (
        <p className="caption">This figure doesn&apos;t add up across countries ({ind.unit}), so the circles compare countries but aren&apos;t totals. Figures that add up (people, GDP in dollars, tonnes) suit a cartogram best.</p>
      )}
      {seg<CartoShape>("Shape", o.shape, [["c", "Circles"], ["s", "Squares"]], (v) => put({ shape: v }))}
      {seg<CartoColour>("Colour", o.colour, [["k", "Continent"], ["m", "Map's colours", "The colour each country has on the map (its indicator), so size shows one figure and colour another"], ["o", "One colour"]], (v) => put({ colour: v }))}
      {seg<CartoUnder>("Countries under", o.under, [["c", "In colour"], ["f", "Faded"], ["p", "Plain"]], (v) => put({ under: v }))}
      <label className="small" title="Same for every year: circles grow as the figure grows when you move the year. Off: the circles are scaled to fit each year on its own.">
        <input type="checkbox" checked={o.fixed} onChange={(e) => put({ fixed: e.target.checked })} /> Same scale every year
      </label>
      <p className="caption">
        Follows the map&apos;s year (each country&apos;s latest figure in the ten years before it; the latest year on a plain map). Click a circle for its country.
        {" "}<Link href="/shapes?tab=cartogram">Map shapes</Link> plays it through the years.
        {token && <> <button className="link small" onClick={() => onChange("")}>Back to {CARTO_DEFAULT.indicator === "pop_total" ? "people" : "the default"}</button></>}
      </p>
    </div>
  );
}
