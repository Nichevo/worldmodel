"use client";

// The map page's "Crops and animals in view" table: the crops (MapSPAM 2020, hectares of land) and farm animals
// (FAO GLW 4 2020, head) in the area the map shows, each with its share of the crop land or livestock in view and
// the share of the world's total that is in view. Follows the map as it moves, like Land use in view.
// Over time: the same view year by year from FAOSTAT's country figures, each country counted for the part of its
// crop or animal that the grids put in view, with the grids' own figure as a dot in their year.

import { useEffect, useMemo, useRef, useState } from "react";
import EChart from "@/components/EChart";
import type { CameraBus } from "@/lib/camera";
import { cssVar } from "@/lib/colors";
import { csvText, fileName, saveText } from "@/lib/download";
import { farmOverTime, farmView, type FarmTime, type FarmTimeRow, type FarmView, type FarmViewRow } from "@/lib/farm";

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
  const [tm, setTm] = useState<FarmTime | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unit, setUnitState] = useState<Unit>("ha");
  useEffect(() => { const u = localStorage.getItem(KEY) as Unit | null; if (u && u in UNITS) setUnitState(u); }, []);
  const setUnit = (u: Unit) => { setUnitState(u); try { localStorage.setItem(KEY, u); } catch { /* not kept */ } };
  const time = tab.startsWith("t");
  const show = (["", "c", "a"].includes(tab.replace("t", "")) ? tab.replace("t", "") : "") as Show;
  const setShow = (v: Show) => setTab(`${time ? "t" : ""}${v}`);

  useEffect(() => {
    if (!box) return;
    let live = true;
    const t = setTimeout(() => (time ? farmOverTime(box).then((r) => { if (live) { setTm(r); setError(null); } })
      : farmView(box).then((r) => { if (live) { setGot(r); setError(null); } }))
      .catch((e) => live && setError(String(e?.message ?? e))), 400); // the map settles before asking
    return () => { live = false; clearTimeout(t); };
  }, [box, time]);

  const head = (
    <div className="chips-row small" style={{ marginBottom: 6, gap: 8, flexWrap: "wrap", display: "flex", alignItems: "center" }}>
      <Seg label="Now or over time" value={time ? "t" : "n"} set={(v) => setTab(`${v === "t" ? "t" : ""}${show}`)}
        items={[["n", "Now"], ["t", "Over time", "Year by year from each country's FAOSTAT figures, for the part of each country in view"]]} />
      <Seg label="Show" value={show} set={setShow} items={[["", "Both"], ["c", "Crops"], ["a", "Animals"]]} />
      {show !== "a" && <Seg label="Crop units" value={unit} set={setUnit} items={(Object.keys(UNITS) as Unit[]).map((k) => [k, UNITS[k][1]])} />}
      {!time && got?.loaded && <button className="link small" onClick={() => saveText(farmCsv(got, unit), `${fileName("crops-and-animals", "in-view")}.csv`)}>Download CSV</button>}
      {time && tm?.loaded && tm.years.length > 0 && <button className="link small" onClick={() => saveText(timeCsv(tm, unit), `${fileName("crops-and-animals", "over-time")}.csv`)}>Download CSV</button>}
    </div>
  );
  const pad = { padding: "4px 8px", overflow: "auto", height: "100%" } as const;
  if (!box) return <div style={pad}>{head}<p className="muted small">Move a map in this layout and the crops and farm animals in the area it shows are listed here.</p></div>;
  if (error) return <div style={pad}>{head}<p className="small" role="alert">{error}</p></div>;
  if (time) return <div className="farm-view-panel" style={pad}>{head}<OverTime tm={tm} show={show} unit={unit} /></div>;
  if (!got) return <div style={pad}>{head}<p className="muted small">Adding up the crops and animals in view…</p></div>;
  if (!got.loaded) return <div style={pad}>{head}<p className="muted small">{got.note ?? "The crop and livestock grids are not loaded yet: a refresh downloads them."}</p></div>;

  const [f, u] = UNITS[unit];
  return (
    <div className="farm-view-panel" style={pad}>
      {head}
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

function timeCsv(t: FarmTime, unit: Unit): string {
  const [f, u] = UNITS[unit];
  const rows = [...t.crops.map((r) => ["crop", r.name, u, ...r.values.map((v) => (v === null ? null : +(v * f).toPrecision(4)))]),
    ...t.animals.map((r) => ["animal", r.name, "head", ...r.values])];
  return csvText(["Kind", "Crop or animal", "Unit", ...t.years.map(String)], rows);
}

// ----------------------------------------------------------------------------- Over time
type As = "abs" | "pct";
const TOP = 8;

function OverTime({ tm, show, unit }: { tm: FarmTime | null; show: Show; unit: Unit }) {
  if (!tm) return <p className="muted small">Adding up each country's figures for the view…</p>;
  if (!tm.loaded) return <p className="muted small">{tm.note ?? "The crop and livestock grids are not loaded yet: a refresh downloads them."}</p>;
  if (!tm.years.length) return <p className="muted small">No yearly figures for this view: FAOSTAT's crop and livestock figures come with a refresh
    (Data status, faostat), and the view needs some farmland.</p>;
  const shown = tm.countries ?? [];
  return (
    <>
      <p className="small" style={{ margin: "2px 0" }}><b style={{ fontSize: "1.2em" }}>{tm.years[0]} to {tm.years[tm.years.length - 1]}</b>
        <span className="muted"> · from {shown.length === 1 ? shown[0].name : `${shown.length} countries`}
          {shown.length > 1 && `: ${shown.slice(0, 5).map((c) => `${c.name} ${pct(c.share)}`).join(", ")}${shown.length > 5 ? "…" : ""}`}</span></p>
      {show !== "a" && (tm.crops.length ? <Lines title="Crops (hectares harvested)" rows={tm.crops} years={tm.years} unit={unit} gridYears={tm.grid_years ?? (tm.grid_year ? [tm.grid_year] : [])} />
        : <p className="muted small">No crop figures for the countries in view{tm.has_crops ? "" : " (the crop grids, which place each country's crops, are not loaded yet)"}.</p>)}
      {show !== "c" && (tm.animals.length ? <Lines title="Farm animals (head)" rows={tm.animals} years={tm.years} gridYears={tm.grid_years ?? (tm.grid_year ? [tm.grid_year] : [])} />
        : <p className="muted small">No livestock figures for the countries in view.</p>)}
      <p className="caption">{tm.note} Diamonds: the grids&apos; own figures for {(tm.grid_years ?? [tm.grid_year ?? 2020]).join(", ")}, for the same countries&apos; parts in view
        (crops: land they grow on, not area harvested). Older grids come from MapSPAM 2000, 2005 and 2010 and GLW 3 (2010) and GLW 4 (2015) files saved into var\manual\farm_grid.</p>
    </>
  );
}

function Lines({ title, rows, years, unit, gridYears }: { title: string; rows: FarmTimeRow[]; years: number[]; unit?: Unit; gridYears: number[] }) {
  const [as, setAs] = useState<As>("abs");
  const [hi, setHi] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const [f, u] = unit ? UNITS[unit] : [1, "head"];
  const top = rows.slice(0, TOP);
  const firstOf = (r: FarmTimeRow) => r.values.find((v) => v !== null && v > 0) ?? null;
  const val = (r: FarmTimeRow, v: number | null) => (v === null ? null : as === "abs" ? v * f : firstOf(r) ? (v / firstOf(r)! - 1) * 100 : null);
  // The grids' years on the yearly axis (a grid year with no yearly figure is left off the chart, kept in the table).
  const onAxis = gridYears.filter((y) => years.includes(y));
  const chart = useRef(() => ({}));
  chart.current = () => ({
    animation: false,
    grid: { left: 64, right: 130, top: 12, bottom: 28 },
    tooltip: { trigger: "axis", valueFormatter: (v: number) => (v === null || v === undefined ? "–" : as === "abs" ? `${big(v)} ${u}` : `${v.toFixed(1)}%`) },
    xAxis: { type: "category", data: years.map(String), axisLabel: { color: cssVar("--muted") } },
    yAxis: { type: "value", axisLabel: { color: cssVar("--muted"), formatter: (v: number) => (as === "abs" ? big(v) : `${v}%`) },
      splitLine: { lineStyle: { color: cssVar("--border") } } },
    series: [
      ...top.map((r) => ({
        name: r.name, type: "line", data: r.values.map((v) => { const x = val(r, v); return x === null ? null : +x.toFixed(3); }), showSymbol: false,
        lineStyle: { color: r.colour, width: hi === r.id ? 3.5 : 2, opacity: hi && hi !== r.id ? 0.2 : 1 }, itemStyle: { color: r.colour },
        endLabel: { show: true, formatter: r.name.length > 18 ? `${r.name.slice(0, 17)}…` : r.name, color: cssVar("--ink"), fontSize: 11 },
        labelLayout: { moveOverlap: "shiftY" },
      })),
      ...(as === "abs" && onAxis.length ? top.filter((r) => r.grid && onAxis.some((y) => r.grid![String(y)])).map((r) => ({
        name: `${r.name} (grids)`, type: "scatter", symbol: "diamond", symbolSize: 9, z: 5,
        itemStyle: { color: r.colour, borderColor: cssVar("--surface"), borderWidth: 1, opacity: hi && hi !== r.id ? 0.2 : 1 },
        data: years.map((y) => (onAxis.includes(y) && r.grid![String(y)] ? +(r.grid![String(y)] * f).toFixed(1) : null)),
      })) : []),
    ],
  });
  const list = all ? rows : rows.slice(0, 15);
  return (
    <div style={{ marginTop: 8 }}>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
        <h4 className="small" style={{ margin: 0 }}>{title}</h4>
        <Seg label="Show as" value={as} set={setAs} items={[["abs", u], ["pct", "% change", "Change since the first year with a figure"]]} />
      </div>
      <EChart option={() => chart.current() as never} height={230} label={`${title} over time`} />
      <div style={{ overflowX: "auto" }}>
        <table className="small">
          <thead><tr><th style={{ textAlign: "left" }}>{unit ? "Crop" : "Animal"}</th><th style={{ textAlign: "right" }}>{years[0]}</th>
            <th style={{ textAlign: "right" }}>{years[years.length - 1]}</th><th style={{ textAlign: "right" }}>Change</th><th>Trend</th>
            {gridYears.map((y) => <th key={y} style={{ textAlign: "right" }} title="The grids' own figure for the view (crops: land, not area harvested)">Grid {y}</th>)}</tr></thead>
          <tbody>{list.map((r) => {
            const a = firstOf(r), b = r.latest, p = a ? (b / a - 1) * 100 : null;
            const vs = r.values.filter((v): v is number => v !== null);
            const mx = Math.max(...vs, 1), mn = Math.min(...vs, 0);
            const pts = r.values.map((v, i) => (v === null ? null : `${(i / Math.max(1, r.values.length - 1) * 60).toFixed(1)},${(14 - (v - mn) / ((mx - mn) || 1) * 12).toFixed(1)}`)).filter(Boolean).join(" ");
            const col = p === null || Math.abs(p) < 0.5 ? undefined : p > 0 ? "var(--good, #2b8a3e)" : "var(--bad, #c92a2a)";
            return (
              <tr key={r.id} onClick={() => setHi(hi === r.id ? null : r.id)} style={{ cursor: "pointer", background: hi === r.id ? "var(--surface-2)" : undefined }}
                title="Click to pick out this line on the chart">
                <td style={{ whiteSpace: "nowrap" }}><i style={{ width: 10, height: 10, borderRadius: 2, background: r.colour, display: "inline-block", marginRight: 6 }} />{r.name}</td>
                <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{r.values[0] === null ? "–" : big(r.values[0] * f)}</td>
                <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{big(b * f)}</td>
                <td style={{ textAlign: "right", color: col }}>{p === null ? "new" : `${p > 0 ? "+" : ""}${p.toFixed(0)}%`}</td>
                <td><svg width="60" height="16" aria-hidden><polyline fill="none" stroke={r.colour} strokeWidth="1.6" points={pts} /></svg></td>
                {gridYears.map((y) => <td key={y} style={{ textAlign: "right", whiteSpace: "nowrap" }} className="muted">{r.grid?.[String(y)] ? big(r.grid[String(y)] * f) : "–"}</td>)}
              </tr>
            );
          })}</tbody>
        </table>
        {rows.length > 15 && <button className="link small" onClick={() => setAll(!all)}>{all ? "Show the top 15" : `Show all ${rows.length}`}</button>}
      </div>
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
