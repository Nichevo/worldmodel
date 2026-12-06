"use client";

// The map page's "Crops and animals in view" table: the crops (MapSPAM 2020, hectares of land) and farm animals
// (FAO GLW 4 2020, head) in the area the map shows, each with its share of the crop land or livestock in view and
// the share of the world's total that is in view. Follows the map as it moves, like Land use in view.

import { useEffect, useMemo, useState } from "react";
import type { CameraBus } from "@/lib/camera";
import { csvText, fileName, saveText } from "@/lib/download";
import { farmView, type FarmView, type FarmViewRow } from "@/lib/farm";

type Show = "" | "c" | "a";
type Unit = "ha" | "km2" | "ac";
type Sort = "amount" | "lu" | "share" | "world" | "name";
const UNITS: Record<Unit, [number, string]> = { ha: [1, "ha"], km2: [0.01, "km²"], ac: [2.47105, "acres"] };
const KEY = "wm-farmview-unit";

function Seg<T extends string>({ value, set, items, label }: { value: T; set: (v: T) => void; items: [T, string, string?][]; label: string }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {items.map(([v, l, hint]) => <button key={v} className={value === v ? "on" : ""} aria-pressed={value === v} title={hint} onClick={() => set(v)}>{l}</button>)}
    </div>
  );
}

const big = (v: number) => (v >= 1e9 ? `${(v / 1e9).toFixed(v >= 1e10 ? 0 : 1)} bn` : v >= 1e6 ? `${(v / 1e6).toFixed(v >= 1e7 ? 0 : 1)} m`
  : v >= 100 ? Math.round(v).toLocaleString() : v >= 1 ? v.toFixed(1) : v > 0 ? "<1" : "0");
const pct = (v: number | null | undefined) => (v === null || v === undefined ? "–" : v >= 0.1 ? `${(v * 100).toFixed(0)}%`
  : v >= 0.001 ? `${(v * 100).toFixed(1)}%` : v > 0 ? "<0.1%" : "0%");

export function farmCsv(r: FarmView, unit: Unit = "ha"): string {
  const [f, u] = UNITS[unit];
  return csvText(["Kind", "Crop or animal", "Amount", "Unit", "Share of crop land or livestock in view (%)", "Livestock units", "Share of world total in view (%)"],
    [...r.crops.map((c) => ["crop", c.name, +(c.amount * f).toPrecision(3), u, c.share === null ? null : +(c.share * 100).toFixed(2), null,
      c.of_world === null ? null : +(c.of_world * 100).toFixed(3)]),
    ...r.animals.map((a) => ["animal", a.name, a.amount, "head", a.share === null ? null : +(a.share * 100).toFixed(2), a.livestock_units ?? null,
      a.of_world === null ? null : +(a.of_world * 100).toFixed(3)])]);
}

export default function FarmViewPanel({ tab, setTab, cameraBus }: { tab: string; setTab: (t: string) => void; cameraBus?: CameraBus }) {
  const [box, setBox] = useState(cameraBus?.lastView ?? "");
  useEffect(() => cameraBus?.onView(setBox), [cameraBus]);
  const [got, setGot] = useState<FarmView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unit, setUnitState] = useState<Unit>("ha");
  useEffect(() => { const u = localStorage.getItem(KEY) as Unit | null; if (u && u in UNITS) setUnitState(u); }, []);
  const setUnit = (u: Unit) => { setUnitState(u); try { localStorage.setItem(KEY, u); } catch { /* not kept */ } };
  const show = (["", "c", "a"].includes(tab) ? tab : "") as Show;

  useEffect(() => {
    if (!box) return;
    let live = true;
    const t = setTimeout(() => farmView(box).then((r) => { if (live) { setGot(r); setError(null); } })
      .catch((e) => live && setError(String(e?.message ?? e))), 400); // the map settles before asking
    return () => { live = false; clearTimeout(t); };
  }, [box]);

  if (!box) return <p className="muted small" style={{ padding: 8 }}>Move a map in this layout and the crops and farm animals in the area it shows are listed here.</p>;
  if (error) return <p className="small" role="alert" style={{ padding: 8 }}>{error}</p>;
  if (!got) return <p className="muted small" style={{ padding: 8 }}>Adding up the crops and animals in view…</p>;
  if (!got.loaded) return <p className="muted small" style={{ padding: 8 }}>{got.note ?? "The crop and livestock grids are not loaded yet: a refresh downloads them."}</p>;

  const [f, u] = UNITS[unit];
  return (
    <div className="farm-view-panel" style={{ padding: "4px 8px", overflow: "auto", height: "100%" }}>
      <div className="chips-row small" style={{ marginBottom: 6, gap: 8, flexWrap: "wrap", display: "flex", alignItems: "center" }}>
        <Seg label="Show" value={show} set={setTab} items={[["", "Both"], ["c", "Crops"], ["a", "Animals"]]} />
        {show !== "a" && got.has_crops && <Seg label="Crop units" value={unit} set={setUnit} items={(Object.keys(UNITS) as Unit[]).map((k) => [k, UNITS[k][1]])} />}
        <button className="link small" onClick={() => saveText(farmCsv(got, unit), `${fileName("crops-and-animals", "in-view")}.csv`)}>Download CSV</button>
      </div>
      <p className="small" style={{ margin: "2px 0 6px" }}>
        <b style={{ fontSize: "1.2em" }}>{big((got.squares_km2 ?? 0))} km²</b> in view
        {got.has_crops && <> · <b>{big((got.crop_land_ha ?? 0) * f)} {u}</b> of crops
          {got.crop_share_of_area ? <span className="muted"> ({pct(got.crop_share_of_area)} of the area)</span> : null}</>}
        {got.has_animals && <> · <b>{big(got.livestock_units ?? 0)}</b> livestock units</>}
      </p>
      {show !== "a" && (got.has_crops
        ? <Table title="Crops" rows={got.crops} unit={u} f={f} shareOf="Share of the crop land in view"
          empty="No crops grown in view (sea, ice, desert or towns only)." />
        : <p className="muted small">The crop grids are not loaded (MapSPAM 2020): save its physical area GeoTIFF zip into
          var\manual\farm_grid and run load.bat farm_grid. Animals are below.</p>)}
      {show !== "c" && (got.has_animals
        ? <Table title="Farm animals" rows={got.animals} unit="head" f={1} lu shareOf="Share of the livestock units in view (a cow counts as about 7 sheep or 70 chickens)"
          empty="No farm animals in view." />
        : <p className="muted small">The livestock grids are not loaded yet: a refresh downloads them.</p>)}
      <p className="muted small" style={{ marginTop: 8 }}>Crops: hectares of land each crop grows on (MapSPAM 2020, about 10 km squares).
        Animals: head (FAO Gridded Livestock of the World 4, 2020). Squares on the edge of the view count in full, so a small view is rough.</p>
    </div>
  );
}

function Table({ title, rows, unit, f, lu, shareOf, empty }: {
  title: string; rows: FarmViewRow[]; unit: string; f: number; lu?: boolean; shareOf: string; empty: string;
}) {
  const [sort, setSort] = useState<Sort>(lu ? "lu" : "amount");
  const [up, setUp] = useState(false);
  const [all, setAll] = useState(false);
  const sorted = useMemo(() => {
    const key = (r: FarmViewRow) => (sort === "amount" ? r.amount : sort === "lu" ? r.livestock_units ?? 0 : sort === "share" ? r.share ?? 0 : sort === "world" ? r.of_world ?? 0 : r.name);
    return [...rows].sort((a, b) => {
      const x = key(a), y = key(b);
      const c = typeof x === "string" ? x.localeCompare(y as string) : (x as number) - (y as number);
      return sort === "name" ? (up ? -c : c) : up ? c : -c;
    });
  }, [rows, sort, up]);
  if (!rows.length) return <><h4 className="small" style={{ margin: "8px 0 2px" }}>{title}</h4><p className="muted small">{empty}</p></>;
  const max = Math.max(...rows.map((r) => r.share ?? 0), 0.0001);
  const shown = all ? sorted : sorted.slice(0, 15);
  const th = (s: Sort, label: string, hint?: string, left = false) => (
    <th style={{ textAlign: left ? "left" : "right", cursor: "pointer", whiteSpace: "nowrap" }} title={hint ?? "Sort by this"}
      onClick={() => { if (sort === s) setUp(!up); else { setSort(s); setUp(false); } }}>{label}{sort === s ? (up ? " ▲" : " ▼") : ""}</th>
  );
  return (
    <div style={{ overflowX: "auto", marginTop: 6 }}>
      <h4 className="small" style={{ margin: "4px 0 2px" }}>{title} <span className="muted">({rows.length})</span></h4>
      <table className="small">
        <thead><tr>
          {th("name", lu ? "Animal" : "Crop", undefined, true)}{th("amount", unit === "head" ? "Head" : `Area (${unit})`)}
          {lu && th("lu", "Livestock units", "Head times FAO's weights: cattle and buffalo 0.7, pigs 0.2, sheep and goats 0.1, chickens 0.01")}
          {th("share", "Share", shareOf)}{th("world", "Of world", "The share of the world's total that is in view")}
        </tr></thead>
        <tbody>
          {shown.map((r) => (
            <tr key={r.id}>
              <td style={{ whiteSpace: "nowrap" }}><i style={{ width: 10, height: 10, borderRadius: 2, background: r.colour, display: "inline-block", marginRight: 6 }} />{r.name}</td>
              <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{big(r.amount * f)}</td>
              {lu && <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{big(r.livestock_units ?? 0)}</td>}
              <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                <i style={{ display: "inline-block", height: 8, borderRadius: 2, background: r.colour, width: Math.max(1.5, ((r.share ?? 0) / max) * 56), marginRight: 6 }} />
                {pct(r.share)}</td>
              <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{pct(r.of_world)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > 15 && <button className="link small" onClick={() => setAll(!all)}>{all ? "Show the top 15" : `Show all ${rows.length}`}</button>}
    </div>
  );
}
