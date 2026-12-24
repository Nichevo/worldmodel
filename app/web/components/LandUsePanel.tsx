"use client";

// The map page's "Land use in view" panel: the land in the area the map shows by kind of use (the 15 kinds of
// the map's Land use layer), with area, share, how many areas, the biggest, what satellites see there and the
// region and country to compare; and an Over time tab with how the land changed (NZ Land Cover Database,
// satellite maps, OpenStreetMap drawing history). Follows the map as it moves.

import { useEffect, useMemo, useRef, useState } from "react";
import type { CameraBus } from "@/lib/camera";
import { csvText, fileName, saveText } from "@/lib/download";
import {
  fmtArea, fmtPct, landUseApi, TIME_SOURCES, UNITS,
  type CompareResult, type ReadyStatus, type KindRow, type TimeResult, type TotalsResult, type Unit, type ViewResult, type Working,
} from "@/lib/landuse";
import { saveSettings, useSettings } from "@/lib/settings";
import EChart from "@/components/EChart";
import { cssVar } from "@/lib/colors";
import { dayText } from "@/lib/format";

type Base = "land" | "mapped";
type Overlap = "once" | "full";
type Sort = "area" | "count" | "avg" | "vs" | "label";
type Opts = { unit: Unit; base: Base; ov: Overlap; vs: "region" | "country"; where: "view" | "selected"; tv: "abs" | "pct" | "share" };
const DEFAULTS: Opts = { unit: "km2", base: "land", ov: "once", vs: "region", where: "view", tv: "abs" };
const KEY = "wm-landuse-opts";

function useOpts(): [Opts, (p: Partial<Opts>) => void] {
  const [o, setO] = useState<Opts>(DEFAULTS);
  useEffect(() => {
    try { setO({ ...DEFAULTS, ...JSON.parse(localStorage.getItem(KEY) || "{}") }); } catch { /* defaults */ }
  }, []);
  return [o, (p) => setO((cur) => {
    const next = { ...cur, ...p };
    try { localStorage.setItem(KEY, JSON.stringify(next)); } catch { /* not kept */ }
    return next;
  })];
}

// Asks again every 1.5 s while the API is still working the answer out.
function usePolled<T extends { state: string }>(ask: (() => Promise<T>) | null, deps: unknown[]): { got: T | null; error: string | null } {
  const [got, setGot] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!ask) { setGot(null); return; }
    let live = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const go = () => ask().then((r) => {
      if (!live) return;
      setGot(r);
      setError(null);
      if (r.state === "working" || (r as { more?: boolean }).more) timer = setTimeout(go, 1500);
    }).catch((e) => live && setError(String(e?.message ?? e)));
    timer = setTimeout(go, 500); // the map settles before asking
    return () => { live = false; if (timer) clearTimeout(timer); };
  }, deps); // eslint-disable-line react-hooks/exhaustive-deps
  return { got, error };
}

function Seg<T extends string>({ value, set, items, label }: { value: T; set: (v: T) => void; items: [T, string, string?][]; label: string }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {items.map(([v, l, hint]) => <button key={v} className={value === v ? "on" : ""} aria-pressed={value === v} title={hint} onClick={() => set(v)}>{l}</button>)}
    </div>
  );
}

function ReadyNote() {
  const [st, setSt] = useState<ReadyStatus | null>(null);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const go = () => landUseApi.ready().then((r) => {
      if (!live) return;
      setSt(r);
      if (r.state === "working") timer = setTimeout(go, 15000);
    }).catch(() => undefined);
    go();
    return () => { live = false; if (timer) clearTimeout(timer); };
  }, []);
  if (!st) return null;
  if (st.state === "working") {
    return <p className="caption" role="status">Working out the ready-made New Zealand land use in the background
      {st.of ? `: ${(st.done ?? 0).toLocaleString()} of ${st.of.toLocaleString()} ${st.step ?? "map pieces read"}` : "…"}. New Zealand views answer at once when it is done.</p>;
  }
  if (st.state === "failed") return <p className="caption warn-text">The ready-made New Zealand land use could not be worked out: {st.error}. It is tried again in a few hours.</p>;
  return null;
}

function Progress({ w, what }: { w: Working; what: string }) {
  if (w.state === "working") {
    const step = w.step ?? "map pieces read";
    return <p className="muted small" role="status">Working out {what}: {w.of ? `${w.done} of ${w.of} ${step}` : `${step}…`}</p>;
  }
  if (w.state === "none") return <p className="muted small">{w.note}</p>;
  return <p className="small" role="alert">{w.error}</p>;
}

export default function LandUsePanel({ tab, setTab, cameraBus, group, selection, names }: {
  tab: string; setTab: (t: string) => void; cameraBus?: CameraBus; group: string; selection: string[]; names: Map<string, string>;
}) {
  const [o, set] = useOpts();
  const [box, setBox] = useState(cameraBus?.lastView ?? "");
  useEffect(() => cameraBus?.onView(setBox), [cameraBus]);
  const time = tab.startsWith("t-");
  const src = time ? tab.slice(2) : "lcdb";
  const entity = o.where === "selected" ? selection[0] ?? "" : "";
  const middle = useMemo(() => {
    const b = box.split(",").map(Number);
    return b.length === 4 && b.every(Number.isFinite) ? [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2] : null;
  }, [box]);

  const view = usePolled<ViewResult | Working>(!time && o.where === "view" && box ? () => landUseApi.view(box) : null, [time, o.where, box]);
  const cmp = usePolled<CompareResult>(!time && o.where === "view" && middle ? () => landUseApi.compare(middle[0], middle[1]) : null,
    [time, o.where, middle?.[0].toFixed(1), middle?.[1].toFixed(1)]);
  const tot = usePolled<TotalsResult>(!time && entity ? () => landUseApi.totals(entity) : null, [time, entity]);
  const tm = usePolled<TimeResult>(time && box ? () => landUseApi.time(box, src) : null, [time, src, box]);

  const goTo = (lon: number, lat: number, zoom = 13) => cameraBus?.publish(`landuse-${group}`, group, { center: [lon, lat], zoom });

  return (
    <div className="landuse-panel" style={{ padding: "4px 8px", overflow: "auto", height: "100%" }}>
      <div className="chips-row small" style={{ marginBottom: 6, gap: 8, flexWrap: "wrap", display: "flex", alignItems: "center" }}>
        <Seg label="Now or over time" value={time ? "time" : "now"} set={(v) => setTab(v === "time" ? `t-${src}` : "")}
          items={[["now", "Now"], ["time", "Over time", "How the land in view changed over the years"]]} />
        {!time && <Seg label="Where" value={o.where} set={(v) => set({ where: v })} items={[
          ["view", "Area in view", "The area the map shows (the map you moved last); follows the map as you pan and zoom"],
          ["selected", "Selected place", "The first selected country or region, from its whole map detail (worked out once a month)"]]} />}
        <Seg label="Units" value={o.unit} set={(v) => set({ unit: v })} items={(Object.keys(UNITS) as Unit[]).map((u) => [u, UNITS[u][1]])} />
      </div>
      {time ? <OverTime got={tm.got} error={tm.error} src={src} setSrc={(s) => setTab(`t-${s}`)} o={o} set={set} goTo={goTo} />
        : o.where === "selected"
          ? (!entity ? <p className="muted small">Select a country or a region on the map first.</p>
            : <SelectedTotals got={tot.got} error={tot.error} name={names.get(entity) ?? entity} o={o} set={set} />)
          : <Now got={view.got} error={view.error} cmp={cmp.got} o={o} set={set} goTo={goTo} />}
    </div>
  );
}

// ----------------------------------------------------------------------------- Now
function Now({ got, error, cmp, o, set, goTo }: {
  got: ViewResult | Working | null; error: string | null; cmp: CompareResult | null; o: Opts; set: (p: Partial<Opts>) => void;
  goTo: (lon: number, lat: number) => void;
}) {
  const settings = useSettings();
  const [sort, setSort] = useState<Sort>("area");
  const [up, setUp] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  if (error) return <p className="small" role="alert">Could not work out the land use: {error}</p>;
  if (!got) return <p className="muted small">Move the map to the area you want; the table follows it.</p>;
  if (got.state !== "done") return <Progress w={got} what="the land use in view" />;
  const r = got;
  const area = (k: KindRow) => (o.ov === "once" ? k.once_km2 : k.km2);
  const mapped = o.ov === "once" ? r.mapped_km2 : r.kinds.reduce((a, k) => a + k.km2, 0);
  const base = o.base === "land" ? r.land_km2 : mapped;
  const share = (k: KindRow) => (base > 0 ? (area(k) / base) * 100 : 0);
  const cmpShares = cmp?.state === "done" ? (o.vs === "region" ? cmp.region_totals : cmp.country) : null;
  const cmpName = o.vs === "region" ? cmp?.region?.name ?? "region" : cmp?.country_name ?? "country";
  const vs = (k: KindRow) => {
    if (!cmpShares) return null;
    const theirs = (o.ov === "once" ? cmpShares.share : cmpShares.share_full)[k.id];
    return theirs === undefined || !r.land_km2 ? null : (area(k) / r.land_km2) * 100 - theirs;
  };
  const key: Record<Sort, (k: KindRow) => number | string> = {
    area, count: (k) => k.count, avg: (k) => (k.count ? area(k) / k.count : 0), vs: (k) => vs(k) ?? -1e9, label: (k) => k.label,
  };
  const rows = [...r.kinds].sort((a, b) => {
    const x = key[sort](a), y = key[sort](b);
    const d = typeof x === "string" ? x.localeCompare(y as string) : (x as number) - (y as number);
    return (up ? d : -d) * (sort === "label" ? -1 : 1);
  });
  const max = Math.max(...r.kinds.map(share), 0.0001);
  const none = Math.max(r.land_km2 - r.mapped_km2, 0);
  const hidden = (settings.map_landuse_hidden ?? "").split(",").filter(Boolean);
  const only = (id: string) => saveSettings({ map_landuse_hidden: r.kinds.map((k) => k.id).filter((x) => x !== id).join(",") }).catch(() => undefined);
  const th = (s: Sort, label: string, title?: string, left = false) => (
    <th style={{ textAlign: left ? "left" : "right", cursor: "pointer", whiteSpace: "nowrap" }} title={title ?? "Sort by this"}
      onClick={() => { if (sort === s) setUp(!up); else { setSort(s); setUp(false); } }}>
      {label}{sort === s ? (up ? " ▲" : " ▼") : ""}</th>
  );
  const csv = () => saveText(csvText(
    ["Kind", "Area (km²)", "Area counted once (km²)", "Share of land (%)", "Areas", "Biggest", "Biggest (km²)"],
    r.kinds.map((k) => [k.label, k.km2, k.once_km2, r.land_km2 ? +(k.once_km2 / r.land_km2 * 100).toFixed(3) : null, k.count,
      k.biggest[0]?.name ?? null, k.biggest[0]?.km2 ?? null])), `${fileName("land-use", "in-view")}.csv`);

  return (
    <>
      <p className="small" style={{ margin: "2px 0 4px" }}>
        <b style={{ fontSize: "1.25em" }}>{fmtArea(r.land_km2, o.unit)}</b> of land in view
        <span className="muted"> · {fmtArea(r.area_km2, o.unit)} with the sea and lakes · read {r.pieces} map pieces at zoom {r.zoom}
          {r.missing ? `, ${r.missing} could not be read` : ""}</span>
      </p>
      <div style={{ display: "flex", height: 16, borderRadius: 4, overflow: "hidden", margin: "4px 0",
        background: "repeating-linear-gradient(45deg, var(--surface-2, #eee) 0 5px, var(--border, #ccc) 5px 7px)" }}
        title="The striped part is land with no land use drawn on the map">
        {[...r.kinds].sort((a, b) => b.once_km2 - a.once_km2).map((k) => (
          <i key={k.id} title={`${k.label} ${fmtPct(r.land_km2 ? k.once_km2 / r.land_km2 * 100 : 0)}`}
            style={{ width: `${r.land_km2 ? Math.min(100, k.once_km2 / r.land_km2 * 100) : 0}%`, background: k.colour, display: "block" }} />
        ))}
      </div>
      <p className="muted small" style={{ margin: "0 0 6px" }}>Land use is drawn on {fmtPct(r.land_km2 ? r.mapped_km2 / r.land_km2 * 100 : 0)} of the land;
        the striped rest has none drawn (often farmland in New Zealand). What the satellites see is below.</p>
      <div className="chips-row small" style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
        <Seg label="Share of" value={o.base} set={(v) => set({ base: v })} items={[["land", "% of land"], ["mapped", "% of mapped"]]} />
        <Seg label="Overlaps" value={o.ov} set={(v) => set({ ov: v })} items={[
          ["once", "Overlaps once", "Where kinds overlap (a forest inside a reserve) the place counts once, under the more exact kind"],
          ["full", "Each kind in full", "Every kind counts all its land, so overlapping kinds add to more than the mapped land"]]} />
        <Seg label="Compare with" value={o.vs} set={(v) => set({ vs: v })} items={[
          ["region", `vs ${cmp?.region?.name ?? "region"}`], ["country", `vs ${cmp?.country_name ?? "country"}`]]} />
        <button className="link small" onClick={csv}>Download CSV</button>
      </div>
      <div style={{ overflowX: "auto" }}>
        <table className="small">
          <thead><tr>
            {th("label", "Kind", undefined, true)}{th("area", "Area")}{th("area", "Share")}{th("count", "Areas", "Separate areas (touching ones join up)")}
            {th("avg", "Avg size")}{th("vs", `vs ${cmpName}`, `This area's share of land against ${cmpName}'s, in percentage points`)}
          </tr></thead>
          <tbody>
            {rows.map((k) => {
              const d = vs(k);
              const isOpen = open === k.id;
              return [
                <tr key={k.id} onClick={() => setOpen(isOpen ? null : k.id)} style={{ cursor: "pointer", background: isOpen ? "var(--surface-2)" : undefined }}
                  title="Click for the biggest areas, the map tags and what satellites see">
                  <td style={{ whiteSpace: "nowrap", opacity: hidden.includes(k.id) ? 0.55 : 1 }}>
                    <i style={{ width: 10, height: 10, borderRadius: 2, background: k.colour, display: "inline-block", marginRight: 6 }} />{k.label}</td>
                  <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{fmtArea(area(k), o.unit)}</td>
                  <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                    <i style={{ display: "inline-block", height: 8, borderRadius: 2, background: k.colour, width: Math.max(1.5, (share(k) / max) * 56), marginRight: 6 }} />
                    {fmtPct(share(k))}</td>
                  <td style={{ textAlign: "right" }}>{k.count.toLocaleString()}</td>
                  <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{k.count ? fmtArea(area(k) / k.count, o.unit) : "–"}</td>
                  <td style={{ textAlign: "right", whiteSpace: "nowrap", color: d === null || Math.abs(d) < 0.05 ? undefined : d > 0 ? "var(--good, #2b8a3e)" : "var(--bad, #c92a2a)" }}>
                    {d === null ? <span className="muted">{cmp?.state === "working" ? "…" : "–"}</span> : Math.abs(d) < 0.05 ? "same" : `${d > 0 ? "+" : ""}${d.toFixed(Math.abs(d) < 1 ? 2 : 1)} pts`}</td>
                </tr>,
                isOpen && <tr key={`${k.id}-open`}><td colSpan={6} style={{ whiteSpace: "normal", background: "var(--surface-2)" }}>
                  <KindDetail k={k} r={r} o={o} goTo={goTo} only={() => only(k.id)} cmp={cmpShares} cmpName={cmpName} />
                </td></tr>,
              ];
            })}
            <tr><td className="muted" style={{ fontStyle: "italic" }}>No land use drawn</td>
              <td className="muted" style={{ textAlign: "right" }}>{o.ov === "once" ? fmtArea(none, o.unit) : "–"}</td>
              <td className="muted" style={{ textAlign: "right" }}>{o.ov === "once" && o.base === "land" && r.land_km2 ? fmtPct(none / r.land_km2 * 100) : "–"}</td>
              <td /><td /><td /></tr>
          </tbody>
        </table>
      </div>
      {cmp && cmp.state !== "done" && cmp.state !== "none" && <Progress w={cmp} what={`the totals for ${cmp.country_name ?? "the country"} to compare with (once a month)`} />}
      {hidden.length > 0 && <button className="link small" onClick={() => saveSettings({ map_landuse_hidden: "" }).catch(() => undefined)}>Show every kind on the map again</button>}
      {r.satellite ? <SatelliteBar sat={r.satellite} o={o} />
        : r.more ? <p className="muted small" role="status">Reading what the satellites see here{r.step ? ` (${r.step})` : ""}…</p>
        : <p className="muted small">The satellite land cover could not be read here.</p>}
      {r.ready
        ? <p className="caption">{r.attribution}. Read from the ready-made New Zealand land use worked out {dayText(r.ready.built)}, on
          squares about {r.ready.square_m} m across; zoom in close for figures read live from the map&apos;s shapes.</p>
        : <p className="caption">{r.attribution}. Small areas the map leaves out at this zoom are not counted; zoom in for finer figures.
          Worked out {dayText(r.worked_out)} and kept for a month.</p>}
      <ReadyNote />
    </>
  );
}

function KindDetail({ k, r, o, goTo, only, cmp, cmpName }: {
  k: KindRow; r: ViewResult; o: Opts; goTo: (lon: number, lat: number) => void; only: () => void;
  cmp: { share: Record<string, number> } | null; cmpName: string;
}) {
  const made = Object.entries(k.made_of);
  const madeTot = made.reduce((a, [, v]) => a + v, 0) || 1;
  const inside = r.satellite?.inside?.[k.id];
  const inTot = inside ? Object.values(inside).reduce((a, v) => a + v, 0) || 1 : 1;
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 10, padding: "4px 2px" }}>
      <div><b className="small">Biggest areas</b>
        {k.biggest.length ? <ol style={{ margin: "2px 0", paddingLeft: 18 }}>{k.biggest.map((b, i) => (
          <li key={i}><button className="link" onClick={(e) => { e.stopPropagation(); goTo(b.lon, b.lat); }} title="Move the linked maps there">
            {b.name ?? `Unnamed (${b.lat.toFixed(2)}, ${b.lon.toFixed(2)})`}</button> <span className="muted">{fmtArea(b.km2, o.unit)}</span></li>
        ))}</ol> : <p className="muted">None in view.</p>}</div>
      <div><b className="small">Made of (map tags)</b><div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 2 }}>
        {made.map(([c, v]) => <span key={c} className="chip">{c.replace(/_/g, " ")} {fmtPct(v / madeTot * 100)}</span>)}</div></div>
      <div><b className="small">Satellites see inside ({r.satellite?.year})</b>
        {inside ? <>
          <div style={{ display: "flex", height: 10, borderRadius: 3, overflow: "hidden", margin: "4px 0" }}>
            {Object.entries(inside).map(([c, v]) => <i key={c} style={{ width: `${v / inTot * 100}%`, background: r.satellite!.labels[c]?.[1], display: "block" }} />)}</div>
          <span className="muted">{Object.entries(inside).sort((a, b) => b[1] - a[1]).slice(0, 4).map(([c, v]) => `${r.satellite!.labels[c]?.[0] ?? c} ${Math.round(v / inTot * 100)}%`).join(" · ")}</span>
        </> : <p className="muted">Too small to read from the satellite maps here.</p>}</div>
      <div><b className="small">Here and around</b><br />
        {r.land_km2 ? fmtPct(k.once_km2 / r.land_km2 * 100) : "–"} of the land here
        {cmp?.share[k.id] !== undefined ? <>, {fmtPct(cmp.share[k.id])} in {cmpName}</> : null}
        <br /><button className="link small" onClick={(e) => { e.stopPropagation(); only(); }} title="Hide every other land use kind on the map (Layers > Land use)">Only this kind on the map</button>
      </div>
    </div>
  );
}

function SatelliteBar({ sat, o }: { sat: NonNullable<ViewResult["satellite"]>; o: Opts }) {
  const parts = Object.entries(sat.whole).filter(([c]) => c !== "water").sort((a, b) => b[1] - a[1]);
  const tot = parts.reduce((a, [, v]) => a + v, 0) || 1;
  return (
    <div style={{ marginTop: 10, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
      <b className="small">What satellites see on the land here ({sat.year})</b>
      <div style={{ display: "flex", height: 14, borderRadius: 4, overflow: "hidden", margin: "4px 0" }}>
        {parts.map(([c, v]) => <i key={c} title={`${sat.labels[c]?.[0]} ${fmtArea(v, o.unit)}`} style={{ width: `${v / tot * 100}%`, background: sat.labels[c]?.[1], display: "block" }} />)}
      </div>
      <div className="small" style={{ display: "flex", flexWrap: "wrap", gap: "2px 12px" }}>
        {parts.map(([c, v]) => <span key={c}><i style={{ width: 9, height: 9, borderRadius: 2, background: sat.labels[c]?.[1], display: "inline-block", marginRight: 4 }} />
          {sat.labels[c]?.[0]} {fmtPct(v / tot * 100)}</span>)}
      </div>
      <p className="caption">{sat.attribution} Change over the years is under Over time.</p>
    </div>
  );
}

function SelectedTotals({ got, error, name, o, set }: { got: TotalsResult | null; error: string | null; name: string; o: Opts; set: (p: Partial<Opts>) => void }) {
  if (error) return <p className="small" role="alert">Could not read the totals: {error}</p>;
  if (!got) return <p className="muted small">Loading…</p>;
  if (got.state !== "done") return <Progress w={got} what={`${name}'s land use (its whole map detail, once a month)`} />;
  const shares = o.ov === "once" ? got.share : got.share_full;
  const kinds = Object.keys(shares);
  return (
    <>
      <p className="small"><b style={{ fontSize: "1.25em" }}>{fmtArea(got.land_km2, o.unit)}</b> of land in {name}
        <span className="muted"> · land use drawn on {fmtPct(got.land_km2 ? got.mapped_km2 / got.land_km2 * 100 : 0)}</span></p>
      <Seg label="Overlaps" value={o.ov} set={(v) => set({ ov: v })} items={[["once", "Overlaps once"], ["full", "Each kind in full"]]} />
      <table className="small" style={{ marginTop: 6 }}>
        <thead><tr><th style={{ textAlign: "left" }}>Kind</th><th style={{ textAlign: "right" }}>Area</th><th style={{ textAlign: "right" }}>Share of land</th></tr></thead>
        <tbody>{kinds.sort((a, b) => shares[b] - shares[a]).map((k) => (
          <tr key={k}><td>{LABELS[k] ?? k}</td><td style={{ textAlign: "right" }}>{fmtArea(shares[k] / 100 * got.land_km2, o.unit)}</td>
            <td style={{ textAlign: "right" }}>{fmtPct(shares[k])}</td></tr>
        ))}</tbody>
      </table>
      <p className="caption">Read from the whole country&apos;s map detail at a wider zoom than the map view uses, so small areas are missed; worked out once a month.</p>
    </>
  );
}

const LABELS: Record<string, string> = {
  health: "Hospitals", schools: "Schools and universities", cemetery: "Cemeteries", military: "Military", transport: "Airports and railway land",
  sport: "Sport and play", shops: "Shops and offices", industry: "Industry and ports", homes: "Homes", wet: "Wetland", bare: "Sand, rock and ice",
  forest: "Forest", farms: "Farms", grass: "Grass and scrub", parks: "Parks and reserves",
};

// ----------------------------------------------------------------------------- Over time
function OverTime({ got, error, src, setSrc, o, set, goTo }: {
  got: TimeResult | null; error: string | null; src: string; setSrc: (s: string) => void; o: Opts; set: (p: Partial<Opts>) => void;
  goTo: (lon: number, lat: number) => void;
}) {
  const [hi, setHi] = useState<string | null>(null);
  const done = got?.state === "done" ? got : null;
  const years = done?.years ?? [];
  const rows = done?.rows ?? [];
  const land = rows.reduce((a, r) => a + (r.values[r.values.length - 1] ?? 0), 0) || 1;
  const val = (v: number[], i: number) => (o.tv === "abs" ? v[i] * UNITS[o.unit][0] : o.tv === "pct" ? (v[0] ? (v[i] / v[0] - 1) * 100 : 0) : (v[i] / land) * 100);
  const chart = useRef(() => ({}));
  chart.current = () => ({
    animation: false,
    grid: { left: 56, right: 140, top: 12, bottom: 28 },
    tooltip: { trigger: "axis", valueFormatter: (v: number) => (o.tv === "abs" ? `${Math.round(v).toLocaleString()} ${UNITS[o.unit][1]}` : `${v.toFixed(1)}%`) },
    xAxis: { type: "category", data: years.map(String), axisLabel: { color: cssVar("--muted") } },
    yAxis: { type: "value", axisLabel: { color: cssVar("--muted"), formatter: (v: number) => (o.tv === "abs" ? v.toLocaleString() : `${v}%`) },
      splitLine: { lineStyle: { color: cssVar("--border") } } },
    series: rows.map((r) => ({
      name: r.label, type: "line", data: r.values.map((_, i) => +val(r.values, i).toFixed(3)), symbolSize: 4,
      lineStyle: { color: r.colour, width: hi === r.id ? 3.5 : 2, opacity: hi && hi !== r.id ? 0.2 : 1 }, itemStyle: { color: r.colour },
      endLabel: { show: true, formatter: r.label.length > 20 ? `${r.label.slice(0, 19)}…` : r.label, color: cssVar("--ink"), fontSize: 11 },
      labelLayout: { moveOverlap: "shiftY" },
    })),
  });
  return (
    <>
      <div className="chips-row small" style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 6 }}>
        <Seg label="Source" value={src} set={setSrc} items={TIME_SOURCES.map(([id, l, h]) => [id, l, h])} />
        <Seg label="Show as" value={o.tv} set={(v) => set({ tv: v })} items={[["abs", UNITS[o.unit][1]], ["pct", "% change"], ["share", "% of land"]]} />
      </div>
      {error ? <p className="small" role="alert">Could not read the change: {error}</p>
        : !got ? <p className="muted small">Loading…</p>
        : got.state !== "done" ? <Progress w={got} what="the change over time" />
        : !years.length || !rows.length ? <p className="muted small">{done?.note ?? "Nothing held for this area."}</p>
        : (
          <>
            <p className="small" style={{ margin: "2px 0" }}><b style={{ fontSize: "1.2em" }}>{years[0]} to {years[years.length - 1]}</b>
              <span className="muted"> · {years.length} {src === "lcdb" ? "surveys" : "years"} · the area the map shows</span></p>
            <EChart option={() => chart.current() as never} height={240} label="Area of each kind over time" />
            <div style={{ overflowX: "auto" }}>
              <table className="small">
                <thead><tr><th style={{ textAlign: "left" }}>Kind</th><th style={{ textAlign: "right" }}>{years[0]}</th>
                  <th style={{ textAlign: "right" }}>{years[years.length - 1]}</th><th style={{ textAlign: "right" }}>Change</th>
                  <th style={{ textAlign: "right" }}>Change %</th><th>Trend</th></tr></thead>
                <tbody>{rows.map((r) => {
                  const a = r.values[0], b = r.values[r.values.length - 1], d = b - a, p = a ? (d / a) * 100 : 0;
                  const mx = Math.max(...r.values), mn = Math.min(...r.values);
                  const pts = r.values.map((v, i) => `${(i / Math.max(1, r.values.length - 1) * 60).toFixed(1)},${(14 - (v - mn) / ((mx - mn) || 1) * 12).toFixed(1)}`).join(" ");
                  const col = Math.abs(p) < 0.5 ? undefined : d > 0 ? "var(--good, #2b8a3e)" : "var(--bad, #c92a2a)";
                  return (
                    <tr key={r.id} onClick={() => setHi(hi === r.id ? null : r.id)} style={{ cursor: "pointer", background: hi === r.id ? "var(--surface-2)" : undefined }}
                      title="Click to pick out this line on the chart">
                      <td style={{ whiteSpace: "nowrap" }}><i style={{ width: 10, height: 10, borderRadius: 2, background: r.colour, display: "inline-block", marginRight: 6 }} />{r.label}</td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{fmtArea(a, o.unit)}</td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{fmtArea(b, o.unit)}</td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap", color: col }}>{d > 0 ? "+" : d < 0 ? "−" : ""}{fmtArea(Math.abs(d), o.unit)}</td>
                      <td style={{ textAlign: "right", color: col }}>{a ? `${d > 0 ? "+" : ""}${p.toFixed(1)}%` : "new"}</td>
                      <td><svg width="60" height="16" aria-hidden><polyline fill="none" stroke={r.colour} strokeWidth="1.6" points={pts} /></svg></td>
                    </tr>
                  );
                })}</tbody>
              </table>
            </div>
            {done?.swaps && done.swaps.length > 0 && (
              <div style={{ marginTop: 10, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
                <b className="small">Biggest swaps, {years[0]} to {years[years.length - 1]}</b>
                <span className="muted small"> what turned into what in view; click one to move the map to the middle of it</span>
                <table className="small"><tbody>{done.swaps.map((s, i) => (
                  <tr key={i}><td><button className="link" onClick={() => goTo(s.lon, s.lat)}>{done.labels?.[s.from] ?? s.from} → {done.labels?.[s.to] ?? s.to}</button></td>
                    <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>{fmtArea(s.km2, o.unit)}</td></tr>
                ))}</tbody></table>
              </div>
            )}
            {src === "lc10" && <p className="small"><a href="/spotting?tab=change">Satellite › Land cover changes</a> colours where it changed on a map.</p>}
          </>
        )}
      {got?.about && <p className="caption">{got.about}</p>}
    </>
  );
}
