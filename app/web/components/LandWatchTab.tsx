"use client";

// Satellite > New buildings and bare ground: possible new buildings, buildings gone and new bare ground (mines,
// quarries, building sites) in an area, from Esri's yearly 10 m land cover maps, with built-up land
// each year, your marks, and in New Zealand the buildings in LINZ's outlines per district.

import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import { Guarded } from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark } from "@/components/WorldMap";
import { useSettings } from "@/lib/settings";
import { askHere } from "@/lib/spotting";
import {
  CONF_LABEL, type Confidence, confClass, type LandLook, landLook, type LandPatch, linzBuildings, type Mark, setWatchMark, watchMarks, type WatchRate,
} from "@/lib/watches";
import { dayText } from "@/lib/format";

type Linz = Awaited<ReturnType<typeof linzBuildings>>;
const PLACES: [string, number, number][] = [
  ["Rolleston", 172.38, -43.59], ["Hamilton north", 175.27, -37.73], ["Papamoa", 176.31, -37.72], ["Frankton, Queenstown", 168.74, -45.02],
  ["Drury", 174.95, -37.11], ["Pilbara mines", 118.6, -22.65], ["Melbourne west", 144.72, -37.78], ["Nairobi east", 36.95, -1.28],
];
const KIND_LABEL: Record<string, string> = { built: "New built-up", gone: "Built-up gone", bare: "New bare ground" };
const boxAround = (lon: number, lat: number, km = 7): number[] => {
  const dy = km / 111.3, dx = dy / Math.max(0.2, Math.cos((lat * Math.PI) / 180));
  return [lon - dx, lat - dy, lon + dx, lat + dy].map((v) => Math.round(v * 1000) / 1000);
};
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const rank: Record<Confidence, number> = { low: 0, medium: 1, high: 2 };

function MarkButtons({ p, marks, onMark }: { p: LandPatch; marks: Record<string, Mark>; onMark: () => void }) {
  const m = marks[`${p.kind}|${p.id}`]?.mark;
  const put = (v: "yes" | "no") => setWatchMark(p.kind, p.id, m === v ? null : v, { confidence: p.confidence, lon: p.lon, lat: p.lat, label: `${p.label} ${p.year}` })
    .then(onMark).catch(() => undefined);
  return (
    <span className="chips-row small" style={{ margin: 0 }}>
      <button className={m === "yes" ? "on" : ""} onClick={() => put("yes")} title="You checked the pictures: it did change this way">✓ Looks right</button>
      <button className={m === "no" ? "on" : ""} onClick={() => put("no")} title="You checked the pictures: it did not (the maps flickered, or it was something else)">✗ Wrong</button>
    </span>
  );
}

export default function LandWatchTab({ start }: { start?: { lon: number; lat: number } }) {
  const s = useSettings();
  const map = useRef<maplibregl.Map | null>(null);
  const [bbox, setBbox] = useState<number[]>(() => (start ? boxAround(start.lon, start.lat) : boxAround(PLACES[0][1], PLACES[0][2])));
  const [got, setGot] = useState<LandLook | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [kind, setKind] = useState<string>("all");
  const [minConf, setMinConf] = useState<Confidence>("low");
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [rates, setRates] = useState<WatchRate[]>([]);
  const [linz, setLinz] = useState<Linz | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const loadMarks = () => watchMarks().then((d) => { setMarks(d.marks); setRates(d.hit_rates); }).catch(() => undefined);
  const look = (b: number[]) => {
    if (timer.current) clearTimeout(timer.current);
    setBbox(b);
    setErr(null);
    const ask = () => landLook(b).then((d) => {
      setGot(d);
      if (d.state === "working") timer.current = setTimeout(ask, 3000);
    }).catch((e) => setErr(errText(e)));
    ask();
  };
  useEffect(() => {
    look(bbox);
    loadMarks();
    linzBuildings().then(setLinz).catch(() => undefined);
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const m = map.current;
    if (m) m.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 20, duration: 600 });
  }, [bbox]);
  const viewBox = (): number[] | null => {
    const m = map.current;
    if (!m) return null;
    const b = m.getBounds();
    return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((v) => Math.round(v * 1000) / 1000);
  };
  const patches = useMemo(() => (got?.patches ?? []).filter((p) => (kind === "all" || p.kind === kind) && rank[p.confidence] >= rank[minConf]), [got, kind, minConf]);
  const marksOn: MapMark[] = useMemo(() => patches.map((p) => ({ key: p.id, lng: p.lon, lat: p.lat, color: p.colour, r: Math.min(14, 3 + Math.sqrt(p.ha) * 2.5),
    opacity: p.confidence === "high" ? 0.95 : p.confidence === "medium" ? 0.75 : 0.5,
    label: `<b>${p.label}</b> (${p.confidence})<br/>${p.ha} ha, since ${p.year}${p.was ? `, was ${p.was}` : ""}`,
    href: `/spotting?tab=thennow&lon=${p.lon.toFixed(5)}&lat=${p.lat.toFixed(5)}&z=16` })), [patches]);
  const years = got?.years ?? [];
  const maxAdd = Math.max(1, ...years.map((y) => Math.abs(y.added_ha ?? 0)));
  const linzStart = () => linzBuildings(true).then(setLinz).catch((e) => setErr(errText(e)));
  useEffect(() => {
    if (linz?.state !== "working") return;
    const t = setTimeout(() => linzBuildings().then(setLinz).catch(() => undefined), 8000);
    return () => clearTimeout(t);
  }, [linz]);
  const rate = (k: string) => rates.filter((r) => r.kind === k);
  return (
    <Guarded>
      <div className="card">
        <div className="chips-row small">
          <span className="muted">Look at</span>
          {PLACES.map(([n, lon, lat]) => <button key={n} className="link small" style={{ marginRight: 8 }} onClick={() => look(boxAround(lon, lat))}>{n}</button>)}
        </div>
        <div className="chips-row small">
          <button onClick={() => { const b = viewBox(); if (b) look(b); }} disabled={got?.state === "working"}>Look at the area in view</button>
          <label>Show <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="all">every kind</option><option value="built">new built-up</option><option value="gone">built-up gone</option><option value="bare">new bare ground</option></select></label>
          <label>At least <select value={minConf} onChange={(e) => setMinConf(e.target.value as Confidence)}>
            <option value="low">low</option><option value="medium">medium</option><option value="high">high</option></select> confidence</label>
        </div>
        {s.watch_buildings === false && <p className="small warn-text">Building and land watches are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        {err && <p className="small error">{err}</p>}
        {got?.state === "working" && <p className="small">Reading the yearly maps: {got.done ?? 0} of {got.of ?? "?"} squares (the first look at a place reads nine years of pictures; later looks are quick)…</p>}
        {(got?.state === "failed" || got?.state === "too_big" || got?.state === "off") && <p className="small error">{got.error}</p>}
        {got?.state === "done" && !!got.missing && <p className="small muted">{got.missing} of {got.squares} squares had a year missing and were left out.</p>}
        <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} marks={marksOn} onPick={() => {}}
          onMap={(m) => { map.current = m; if (!m) return; m.once("load", () => m.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 20, duration: 0 })); }} /></div>
        <p className="caption">Blue: land that became built-up and stayed so; orange: built-up land no longer built-up; purple: new bare ground (mines, quarries, building sites, slips).
          Bigger dots are bigger patches, fainter ones less sure. Click a dot for Then and now pictures. Map layer Ï shows the areas you have looked at. {got?.attribution ?? ""}</p>
      </div>

      {got?.state === "done" && years.length > 0 && (
        <div className="card">
          <h3>Built-up land each year in this area</h3>
          <table className="summary-table small"><thead><tr><th>Year</th><th className="num">Built-up</th><th className="num">Change on the year before</th><th style={{ width: "45%" }}></th></tr></thead>
            <tbody>{years.map((y) => (
              <tr key={y.year}><td>{y.year}</td><td className="num">{y.built_ha.toLocaleString()} ha</td>
                <td className="num">{y.added_ha == null ? "–" : `${y.added_ha > 0 ? "+" : ""}${y.added_ha.toLocaleString()} ha`}</td>
                <td>{y.added_ha != null && <div style={{ height: 10, width: `${(Math.abs(y.added_ha) / maxAdd) * 100}%`, background: y.added_ha >= 0 ? "#1c7ed6" : "#e8590c", borderRadius: 2 }} />}</td></tr>))}</tbody></table>
          <p className="caption">Each year&apos;s map is made separately, so a year can jump up or down a little without anything being built or knocked down; the trend over several years means more than one year.</p>
        </div>)}

      <div className="card">
        <h3>Possible changes ({patches.length.toLocaleString()})</h3>
        {!patches.length ? <p className="small muted">{got?.state === "working" ? "Working…" : got?.state === "done" ? "None at this confidence here." : ""}</p> : (
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>What</th><th className="num">Size</th><th>Since</th><th>Was</th><th>How sure</th><th>Why</th><th>Look</th><th>Your check</th></tr></thead>
            <tbody>{patches.slice(0, 300).map((p) => (
              <tr key={p.id}>
                <td><span style={{ color: p.colour }}>●</span> {KIND_LABEL[p.kind]}</td>
                <td className="num">{p.ha} ha</td>
                <td>{p.year}<br /><span className="muted">{p.years_held} years held</span></td>
                <td>{p.was ?? "–"}</td>
                <td><span className={`chip-conf ${confClass(p.confidence)}`}>{CONF_LABEL[p.confidence]}</span></td>
                <td style={{ maxWidth: 300 }}>{p.reasons}</td>
                <td><button className="link" onClick={() => map.current?.flyTo({ center: [p.lon, p.lat], zoom: 15 })}>Map</button>{" · "}
                  <Link href={`/spotting?tab=thennow&lon=${p.lon.toFixed(5)}&lat=${p.lat.toFixed(5)}&z=16`}>Then and now</Link>{" · "}
                  <button className="link" onClick={() => askHere(p.lon, p.lat, 16, p.kind === "bare" ? "Is this a mine, quarry, building site, slip or something else? Is the bare ground new?"
                    : p.kind === "gone" ? "Were buildings here cleared or knocked down? What is here now?" : "What has been built here: houses, factories, warehouses, roads? Does it look new?")}>Ask AI</button></td>
                <td><MarkButtons p={p} marks={marks} onMark={loadMarks} /></td>
              </tr>))}</tbody>
          </table></div>)}
        {patches.length > 300 && <p className="small muted">Showing the 300 surest; pick a higher confidence or a smaller area.</p>}
      </div>

      <div className="card">
        <h3>New Zealand: buildings in LINZ&apos;s outlines by district</h3>
        {s.watch_linz_outlines === false ? <p className="small muted">Switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p> : <>
          <p className="small muted" style={{ marginTop: 0 }}>LINZ draws every building&apos;s outline from aerial photos and updates them as new photos come in. Counting them each month here builds up each
            district&apos;s growth; &quot;added or changed in the last year&quot; includes outlines redrawn from newer photos, not only new buildings.</p>
          <div className="chips-row small">
            <button onClick={linzStart} disabled={linz?.state === "working"}>{linz?.state === "working" ? "Counting (about 3 minutes)…" : "Count now"}</button>
            {linz?.checked && <span className="muted">Last counted {dayText(linz.checked)}</span>}
          </div>
          {linz?.error && <p className="small warn-text">{linz.error}</p>}
          {linz && !linz.has_key && !linz.error && <p className="small warn-text">Needs a free LINZ Data Service key (data.linz.govt.nz, My account &gt; API keys): add it as LINZ_DATA_API_KEY
            under <Link href="/data">Data status</Link> &gt; Keys you can add.</p>}
          {!!linz?.rows.length && (
            <div className="scroll" style={{ maxHeight: 420 }}><table className="summary-table small">
              <thead><tr><th>District</th><th className="num">Buildings</th><th className="num">Added or changed, last 12 months</th><th className="num">On a year before</th></tr></thead>
              <tbody>{linz.rows.map((r) => (
                <tr key={r.district}><td>{r.district}</td><td className="num">{r.total?.toLocaleString() ?? "–"}</td><td className="num">{r.changed_12m?.toLocaleString() ?? "–"}</td>
                  <td className="num">{r.growth == null ? <span className="muted">counted a year from now</span> : `${r.growth > 0 ? "+" : ""}${r.growth.toLocaleString()}`}</td></tr>))}</tbody>
            </table></div>)}
          {linz?.attribution && <p className="caption">{linz.attribution}.</p>}
        </>}
      </div>

      <div className="card">
        <h3>How to read this</h3>
        <ul className="small">
          <li>Every row is a <b>possible</b> change, worked out here from Esri&apos;s yearly land cover maps (10 m pixels). They see estates, blocks and big sheds, not single houses.</li>
          <li>A change counts only if it holds in the last two yearly maps at least and wasn&apos;t there in 2017; specks of a pixel or two are dropped, and patches under 0.5 ha are left out.</li>
          <li>Confidence goes up the more years a change has held and the bigger it is. The yearly maps still flicker (bare paddocks, tidal flats, shadows), so check the pictures:
            Then and now slides between years, and Ask AI looks at the newest picture.</li>
          <li>Single new houses and rooftop solar are better found with an aerial scan (Area scans, New Zealand).</li>
        </ul>
        {!!(rate("built").length + rate("gone").length + rate("bare").length) && <>
          <h4>How often your checks agreed</h4>
          <table className="summary-table small"><thead><tr><th>Watch</th><th>Confidence</th><th className="num">Looks right</th><th className="num">Wrong</th><th className="num">Right share</th></tr></thead>
            <tbody>{[...rate("built"), ...rate("gone"), ...rate("bare")].map((r) => (
              <tr key={`${r.kind}${r.confidence}`}><td>{KIND_LABEL[r.kind]}</td><td>{r.confidence ?? "–"}</td><td className="num">{r.yes}</td>
                <td className="num">{r.no}</td><td className="num">{r.right_pct == null ? "–" : `${r.right_pct}%`}</td></tr>))}</tbody></table>
        </>}
      </div>
    </Guarded>
  );
}
