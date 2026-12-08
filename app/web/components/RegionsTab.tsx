"use client";

// Satellite > Farming regions and checks: a dozen sample fields per farming region rolled into one line
// against the usual range, each checked against rain and soil moisture; built-up land in NZ growth
// areas against homes consented; and how loud each watch is, from your checks.

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import type * as echarts from "echarts";
import EChart from "@/components/EChart";
import WorldMap from "@/components/WorldMap";
import { useSettings } from "@/lib/settings";
import {
  CONF_LABEL, confClass, dropSample, LEVEL_LABEL, officialCheck, type OfficialRow, regionDetail, regionList, type RegionSignal, runRegions,
  setWatchRule, watchRules, type WatchRule,
} from "@/lib/watches";

type Detail = Awaited<ReturnType<typeof regionDetail>>;
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const VERDICT_COLOUR: Record<string, string> = { browner: "#c2410c", greener: "#2b8a3e", usual: "#52514e", off_season: "#868e96" };
const CHECK_CLASS: Record<string, string> = { agrees: "check-agrees", differs: "check-differs", unclear: "check-unclear" };

function RegionChart({ r, height = 130 }: { r: RegionSignal; height?: number }) {
  const option = useMemo(() => (): echarts.EChartsOption => ({
    grid: { left: 30, right: 6, top: 6, bottom: 18 },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? v.toFixed(2) : "–") },
    xAxis: { type: "time", axisLabel: { fontSize: 10, formatter: "{MMM}" }, splitLine: { show: false } },
    yAxis: { type: "value", min: 0, max: 1, splitNumber: 2, axisLabel: { fontSize: 10 } },
    series: [
      { name: "Usual, lower", type: "line", stack: "band", showSymbol: false, lineStyle: { opacity: 0 }, tooltip: { show: false },
        data: r.line.map((p) => [p.day, p.low]) },
      { name: "Usual range", type: "line", stack: "band", showSymbol: false, lineStyle: { opacity: 0 }, areaStyle: { color: "#ced4da", opacity: 0.7 },
        data: r.line.map((p) => [p.day, p.low != null && p.high != null ? p.high - p.low : null]) },
      { name: "This season", type: "line", connectNulls: true, symbolSize: 3, lineStyle: { width: 2, color: VERDICT_COLOUR[r.verdict ?? "usual"] ?? "#52514e" },
        itemStyle: { color: VERDICT_COLOUR[r.verdict ?? "usual"] ?? "#52514e" }, data: r.line.map((p) => [p.day, p.ndvi]) },
    ],
  }), [r]);
  return <EChart option={option} height={height} label={`Greenness this season against usual, ${r.name}`} />;
}

export default function RegionsTab({ view, focus }: { view?: string | null; focus?: string | null }) {
  const s = useSettings();
  const map = useRef<import("maplibre-gl").Map | null>(null);
  const [list, setList] = useState<Awaited<ReturnType<typeof regionList>> | null>(null);
  const [open, setOpen] = useState<string | null>(focus ?? null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [official, setOfficial] = useState<Awaited<ReturnType<typeof officialCheck>> | null>(null);
  const [rules, setRules] = useState<WatchRule[] | null>(null);
  const [levels, setLevels] = useState<string[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const load = () => regionList().then(setList).catch((e) => setErr(errText(e)));
  useEffect(() => {
    load();
    officialCheck().then(setOfficial).catch(() => undefined);
    watchRules().then((d) => { setRules(d.rules); setLevels(d.levels); }).catch(() => undefined);
  }, []);
  useEffect(() => { // while a round is running, look again now and then
    if (!list?.working) return;
    const t = setTimeout(load, 8000);
    return () => clearTimeout(t);
  }, [list]);
  useEffect(() => { if (open) regionDetail(open).then(setDetail).catch((e) => setErr(errText(e))); else setDetail(null); }, [open]);
  useEffect(() => {
    const id = view === "checks" ? "watch-rules" : view === "official" ? "official-check" : null;
    if (id && list) setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }), 300);
  }, [view, list]);
  const areas = useMemo(() => ({ key: (detail?.samples ?? []).map((f) => f.id).join(","), data: { type: "FeatureCollection" as const,
    features: (detail?.samples ?? []).map((f) => ({ type: "Feature" as const, geometry: f.geometry, properties: { key: f.id, color: "#2b8a3e", opacity: 0.6, sort: 1,
      label: `<b>${f.name}</b><br/>${f.kind === "crops" ? "Crops" : "Grassland"} in every yearly map${f.latest ? `<br/>Greenness ${f.latest.ndvi.toFixed(2)} on ${f.latest.day}` : ""}` } })) } }), [detail]);
  useEffect(() => {
    if (detail && map.current) { const [w, so, e, n] = detail.box; map.current.fitBounds([[w, so], [e, n]], { padding: 30, duration: 0 }); }
  }, [detail]);
  const run = () => { setBusy("Starting…"); runRegions().then((d) => { setBusy(d.started ? null : "A round is already running."); load(); }).catch((e) => setBusy(errText(e))); };
  const regions = list?.regions ?? [];
  const nz = regions.filter((r) => r.country === "NZL");
  const abroad = regions.filter((r) => r.country !== "NZL");
  const tile = (r: RegionSignal) => (
    <button key={r.id} className={`region-tile${open === r.id ? " on" : ""}`} style={{ textAlign: "left", cursor: "pointer" }} onClick={() => setOpen(open === r.id ? null : r.id)}>
      <h4>{r.name}</h4>
      {r.line.some((p) => p.ndvi != null) ? <RegionChart r={r} /> : <p className="small muted" style={{ height: 100 }}>{r.fields ? `${r.fields} sample fields picked; reading pictures…` : "Sample fields not picked yet."}</p>}
      <p className="small" style={{ margin: "4px 0 0", color: VERDICT_COLOUR[r.verdict ?? ""] }}>
        {r.confidence && <span className={`chip-conf ${confClass(r.confidence)}`}>{CONF_LABEL[r.confidence]}</span>} <b>{r.label}</b></p>
      {r.check_words ? <p className={`small ${CHECK_CLASS[r.check ?? ""] ?? ""}`} style={{ margin: "2px 0 0" }}>{r.check_words}</p>
        : r.weather?.rain_pct != null && <p className="small muted" style={{ margin: "2px 0 0" }}>Rain in the last 60 days {r.weather.rain_pct}% of normal.</p>}
    </button>);
  return (
    <>
      <div className="card">
        {s.watch_regions === false && <p className="small warn-text">Region signals are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        <div className="chips-row small">
          <button onClick={run} disabled={!!list?.working || s.watch_regions === false}>Run a round now</button>
          <span className="muted">{list?.working ? `Working: ${list.working}…` : "Rounds run every six hours while the app is open; sample fields are read again weekly."}</span>
          {busy && <span className="muted">{busy}</span>}
        </div>
        {err && <p className="small error">{err}</p>}
        <h3>New Zealand farming regions</h3>
        <div className="region-grid">{nz.map(tile)}</div>
        <h3>Overseas</h3>
        <div className="region-grid">{abroad.map(tile)}</div>
        <p className="caption">Grey band: the middle half of the sample fields&apos; greenness in the three years before, at the same date. Line: this season, the middle
          of the sample fields in every clear picture (one per ten days). A region is called browner or greener when at least half its sample fields are 0.15 or more off
          their own usual for the last 45 days. Rain and soil moisture from Open-Meteo&apos;s historical weather (ERA5) at one point in the region. {list?.attribution ?? ""}.</p>
      </div>

      {detail && (
        <div className="card">
          <h3>{detail.name} <span className="muted small">{detail.samples.length} sample fields, {detail.fields_read} with clear pictures lately</span></h3>
          {detail.line.some((p) => p.ndvi != null) && <RegionChart r={detail} height={220} />}
          {detail.weather && <p className="small">Rain in the last 60 days to {detail.weather.to}: {detail.weather.rain_mm} mm against {detail.weather.normal_mm ?? "–"} mm usual
            ({detail.weather.rain_pct ?? "–"}%){detail.weather.soil_words ? `; ${detail.weather.soil_words}` : ""}.</p>}
          {detail.note && <p className="small muted">{detail.note}</p>}
          <div className="map-box" style={{ height: 320 }}><WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} areas={areas}
            onMap={(m) => { map.current = m; if (!m) return; m.once("load", () => { const [w, so, e, n] = detail.box; m.fitBounds([[w, so], [e, n]], { padding: 30, duration: 0 }); }); }} /></div>
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>Sample field</th><th>Land</th><th>Picked</th><th className="num">Greenness</th><th className="num">Usual then</th><th className="num">Clear pictures</th><th></th></tr></thead>
            <tbody>{detail.samples.map((f) => (
              <tr key={f.id}>
                <td><button className="link" onClick={() => map.current?.flyTo({ center: [f.lon, f.lat], zoom: 14 })}>{f.name}</button></td>
                <td>{f.kind === "crops" ? "Crops" : "Grassland"}</td><td>{f.picked}</td>
                <td className="num">{f.latest ? f.latest.ndvi.toFixed(2) : "–"}</td>
                <td className="num">{f.latest?.usual != null ? f.latest.usual.toFixed(2) : "–"}</td>
                <td className="num">{f.clear}</td>
                <td className="chips-row small" style={{ margin: 0 }}>
                  <Link href={`/spotting?tab=thennow&lon=${f.lon.toFixed(5)}&lat=${f.lat.toFixed(5)}&z=16`}>Pictures</Link>
                  <button className="link" title="Drop this sample field (a house, a river, not farmland): another is picked on the next round"
                    onClick={() => { if (confirm(`Swap ${f.name} for another place?`)) dropSample(detail.id, f.id).then(() => regionDetail(detail.id).then(setDetail)).catch((e) => setErr(errText(e))); }}>Swap</button>
                </td>
              </tr>))}</tbody>
          </table></div>
          <p className="caption">Picked from land that was crops or grassland in every yearly 10 m land cover map since 2017, with nothing built-up or wet within about 150 m. {detail.attribution}.</p>
        </div>)}

      <div className="card" id="official-check">
        <h3>Built-up land against homes consented</h3>
        {official?.note && <p className="small muted">{official.note}</p>}
        <div className="scroll"><table className="summary-table small">
          <thead><tr><th>District</th><th>Area watched</th><th className="num">Built-up added</th><th className="num">Homes consented</th><th className="num">m² per home</th><th>Check</th></tr></thead>
          <tbody>{(official?.rows ?? []).map((r: OfficialRow) => (
            <tr key={r.district}>
              <td>{r.district}</td><td>{r.area}</td>
              <td className="num">{r.built_added_ha != null ? `${r.built_added_ha.toLocaleString()} ha (${r.built_from}-${r.built_to})` : <span className="muted">not worked out yet</span>}</td>
              <td className="num">{r.homes != null ? `${r.homes.toLocaleString()} (${r.homes_from}-${r.homes_to})` : "–"}</td>
              <td className="num">{r.m2_per_home != null ? r.m2_per_home.toLocaleString() : "–"}</td>
              <td className={CHECK_CLASS[r.check ?? ""] ?? "muted"}>{r.check ? r.words : "waiting for both figures"}</td>
            </tr>))}</tbody>
        </table></div>
        <p className="caption">Built-up land is from the yearly maps in a box around each district&apos;s main growth area; homes are new dwelling units consented in the whole
          district in the two years before the last map, so outlying towns add homes the box does not see. Usual is about 300 to 2,500 m² of new built-up land per home.
          {official?.release ? ` Consents from Stats NZ's ${official.release} release.` : " Consents not downloaded yet."} {official?.attribution ?? ""}.</p>
      </div>

      <div className="card" id="watch-rules">
        <h3>How loud each watch is</h3>
        <div className="scroll"><table className="summary-table small">
          <thead><tr><th>Watch</th><th className="num">Your checks</th><th className="num">Right at high</th><th className="num">Right at medium</th><th className="num">Right at low</th>
            <th>Lets through now</th><th>Set by hand</th></tr></thead>
          <tbody>{(rules ?? []).map((r) => (
            <tr key={r.watch}>
              <td>{r.label}</td><td className="num">{r.checks}</td>
              <td className="num">{r.right_high != null ? `${r.right_high}%` : "–"}</td>
              <td className="num">{r.right_medium != null ? `${r.right_medium}%` : "–"}</td>
              <td className="num">{r.right_low != null ? `${r.right_low}%` : "–"}</td>
              <td title={r.why}>{LEVEL_LABEL[r.lets] ?? r.lets}<div className="muted">{r.set === "auto" ? r.why : "set by hand"}</div></td>
              <td><select value={r.set} onChange={(e) => setWatchRule(r.watch, e.target.value).then((x) => setRules((rs) => (rs ?? []).map((y) => (y.watch === x.watch ? x : y))))}>
                {levels.map((l) => <option key={l} value={l}>{LEVEL_LABEL[l] ?? l}</option>)}</select></td>
            </tr>))}</tbody>
        </table></div>
        <p className="caption">Every ✓ Looks right and ✗ Wrong you give a find counts here. Fewer than 5 checks: medium and high come through. Right under half the time at
          medium: only high. Under half at high too: the watch goes quiet and the Briefing card says so. Right 80% or more at low: low comes through too.</p>
      </div>
    </>
  );
}
