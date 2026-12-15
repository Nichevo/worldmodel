"use client";

// Satellite > Farming regions and checks: a dozen sample fields per farming region (NZ's eight and the
// world's big grain, oilseed, rice and pasture regions) rolled into one line against the usual range,
// each checked against rain and soil moisture; built-up land in NZ growth areas against homes
// consented; and how loud each watch is, from your checks. Opens with a plain "What this shows" key.

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import type * as echarts from "echarts";
import EChart from "@/components/EChart";
import WorldMap from "@/components/WorldMap";
import { useFarmChoices } from "@/components/FarmPick";
import { farmCaption, farmLegend, farmTiles, type FarmOptions } from "@/lib/farm";
import { useSettings } from "@/lib/settings";
import {
  CONF_LABEL, confClass, dropSample, LEVEL_LABEL, officialCheck, type OfficialRow, regionDetail, regionList, type RegionSignal, runRegions,
  setWatchRule, watchRules, type WatchRule,
} from "@/lib/watches";

type Detail = Awaited<ReturnType<typeof regionDetail>>;
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const VERDICT_COLOUR: Record<string, string> = { browner: "#c2410c", greener: "#2b8a3e", usual: "#52514e", off_season: "#868e96" };
const CHECK_CLASS: Record<string, string> = { agrees: "check-agrees", differs: "check-differs", unclear: "check-unclear" };
const GROUPS = ["New Zealand", "Australia", "Americas", "Europe and the Black Sea", "Asia", "Africa"];

function Swatch({ colour, band }: { colour: string; band?: boolean }) {
  return <span aria-hidden style={{ display: "inline-block", width: 18, height: band ? 10 : 3, background: colour, opacity: band ? 0.7 : 1,
    verticalAlign: "middle", marginRight: 4, borderRadius: 2 }} />;
}

// Where the regions are, drawn over the map's Crops and animals layer (MapSPAM crops, FAO GLW farm animals),
// each box outlined in its verdict colour; a click opens the region below.
type CropView = "crops" | "animals" | "grains" | "off";
const CROP_VIEWS: [CropView, string, string][] = [
  ["crops", "Main crop", "Each 10 km square coloured by the crop on most of its farmland"],
  ["grains", "Wheat, maize, rice, soybeans", "Where each of the four big grains and oilseeds is grown most"],
  ["animals", "Main farm animal", "Each square coloured by the farm animal with most livestock units"],
  ["off", "Plain map", "Region boxes only"],
];
function RegionsMap({ regions, open, onOpen }: { regions: RegionSignal[]; open: string | null; onOpen: (id: string) => void }) {
  const [view, setView] = useState<CropView>("crops");
  const choices = useFarmChoices(view !== "off");
  const opts: FarmOptions | null = view === "off" ? null : view === "grains" ? { mode: "pick", items: ["wheat", "maize", "rice", "soybeans"], shade: "share" }
    : { mode: view, items: [], shade: "share" };
  if (opts?.mode === "pick" && choices) opts.items = opts.items.filter((i) => choices.crops.some((c) => c.id === i)); // only crops the data has
  const raster = opts && choices?.loaded && (opts.mode !== "pick" || opts.items.length)
    ? { tiles: farmTiles(opts, choices.vintage), attribution: "Crops: MapSPAM 2020 (IFPRI); farm animals: FAO GLW 4", maxzoom: 10, over: true, opacity: 0.85 } : null;
  const key = farmLegend(opts ?? { mode: "crops", items: [], shade: "share" }, raster ? choices : null);
  const areas = useMemo(() => ({ key: `regions|${open}|${regions.map((r) => `${r.id}:${r.verdict}`).join(",")}`, data: { type: "FeatureCollection" as const,
    features: regions.map((r) => { const [w, so, e, n] = r.box; const c = VERDICT_COLOUR[r.verdict ?? ""] ?? "#52514e";
      return { type: "Feature" as const, geometry: { type: "Polygon" as const, coordinates: [[[w, so], [e, so], [e, n], [w, n], [w, so]]] },
        properties: { key: r.id, color: c, opacity: open === r.id ? 0.25 : 0.08, line: c, lw: open === r.id ? 3.5 : 2, lo: 0.95, sort: 2,
          label: `<b>${r.name}</b><br/>${r.grows ?? ""}<br/>${r.label ?? ""}` } }; }) } }), [regions, open]);
  return (
    <div className="card">
      <h3>Where the regions are, and what is farmed round them</h3>
      <div className="chips-row small">
        <div className="seg small" role="group" aria-label="Show under the regions">
          {CROP_VIEWS.map(([v, l, t]) => <button key={v} className={view === v ? "on" : ""} aria-pressed={view === v} title={t} onClick={() => setView(v)}>{l}</button>)}
        </div>
      </div>
      <div className="map-box" style={{ height: 380 }}>
        <WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} areas={areas} onArea={onOpen} raster={raster} hideScale
          legend={key.map((k) => ({ ...k, shape: "dot" as const }))} />
      </div>
      <p className="caption">Boxes: the part of each region the sample squares are picked from, outlined
        <span style={{ color: VERDICT_COLOUR.browner }}> orange when browner</span>, <span style={{ color: VERDICT_COLOUR.greener }}>green when greener</span>, grey
        otherwise. Click a box to open that region below. {raster && opts ? farmCaption(opts) : view !== "off" && choices && !choices.loaded
          ? "The crop and animal map is not loaded yet (Data > refresh, source farm_grid)." : ""}</p>
    </div>);
}

// The plain-words key at the top of the tab: what is measured, how to read a chart, what the words mean, and the limits.
const KEY_SHUT = "wm.regions.key.shut"; // the key stays folded once folded
function WhatThisShows({ count }: { count: number }) {
  const [shut, setShut] = useState(false);
  useEffect(() => { try { setShut(localStorage.getItem(KEY_SHUT) === "1"); } catch { /* private window */ } }, []);
  return (
    <details className="card" open={!shut} style={{ marginBottom: 12 }}
      onToggle={(e) => { const s = !(e.currentTarget as HTMLDetailsElement).open; setShut(s); try { localStorage.setItem(KEY_SHUT, s ? "1" : "0"); } catch { /* ignore */ } }}>
      <summary><b>What this shows and how to read it</b></summary>
      <p><b>The question:</b> is the farmland in each region greener or browner than it normally is at this time of year? It is an early, rough
        sign of how pasture and crops are doing: weeks before harvest or milk figures come out, and in places with no up-to-date official figures.</p>
      <p><b>How it is worked out:</b> in each of the {count || "farming"} regions below, the app picked 12 fixed squares of farmland (200 m across,
        crops or grassland in every yearly land map since 2017, away from houses and water). Every clear Sentinel-2 satellite picture of those
        squares gives a greenness score from 0 (bare soil) to about 0.9 (thick, growing crops or grass). The same squares in the three years before
        give what is usual for each date. Twelve squares are a sample, not a census of the whole region.</p>
      <p><b>Reading a chart</b> (the last 12 months along the bottom, greenness up the side):</p>
      <ul className="small" style={{ marginTop: 0 }}>
        <li><Swatch colour="#ced4da" band /> Grey band: the usual range for that date (the middle half of the three years before).</li>
        <li><Swatch colour={VERDICT_COLOUR.usual} /> Line: this year, the typical sample square in each ten-day step. Inside the band is normal.</li>
        <li><Swatch colour={VERDICT_COLOUR.browner} /> Line below the band, coloured orange: browner than usual (drought, frost, flood, early harvest or poor growth).</li>
        <li><Swatch colour={VERDICT_COLOUR.greener} /> Line above the band, coloured green: greener than usual (a wet season, early growth or a late harvest).</li>
        <li>The line rising and falling through the year is the normal growing season; what matters is where it sits against the grey band.</li>
      </ul>
      <p><b>The words under each chart:</b></p>
      <ul className="small" style={{ marginTop: 0 }}>
        <li><b>Browner / Greener than usual</b>: at least half the squares are well off (0.15 or more) their own usual over the last 45 days.
          The chip says how sure: <i>high</i> needs 8 or more squares and 12 or more clear pictures, <i>medium</i> 6 or more squares, else <i>low</i>.</li>
        <li><b>Usual for the date / a little below or above</b>: not enough squares are far enough off to call it.</li>
        <li><b>Off season</b>: fields are normally bare now (between harvest and the next crop, or winter), so nothing is judged.</li>
        <li><b>Not enough clear pictures yet</b>: clouds, or the region is still being read for the first time.</li>
      </ul>
      <p><b>The rain check</b> (second line) asks whether the weather backs it up, from rain in the last 60 days against 1991-2020 and topsoil moisture
        against the same weeks since 2015, at one point in the region:</p>
      <ul className="small" style={{ marginTop: 0 }}>
        <li className="check-agrees"><b>Agrees</b>: browner with a dry spell, greener with a wet one, or usual with usual rain. The signal is probably real.</li>
        <li className="check-differs"><b>Differs</b>: for example browner although rain was normal. Worth a look: harvest, ploughing, disease, flooding or wrong sample squares.</li>
        <li className="check-unclear"><b>Unclear</b>: rain was a little below or above normal, so it neither backs it up nor goes against it.</li>
      </ul>
      <p className="small muted" style={{ marginBottom: 0 }}><b>Limits:</b> regions marked <i>watered</i> are mostly irrigated, so they can stay green in a drought and say
        more about water supply than rain. Seasons are reversed south of the equator. Rice paddies under water read as less green while flooded. This is a sign to
        look closer, not a harvest forecast. Click a region for its sample squares on the map, with links to their pictures.</p>
    </details>);
}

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
  const groups = list?.groups ?? GROUPS;
  const inGroup = (g: string) => regions.filter((r) => (r.group ?? (r.country === "NZL" ? "New Zealand" : "Elsewhere")) === g);
  const others = regions.filter((r) => !groups.includes(r.group ?? (r.country === "NZL" ? "New Zealand" : "Elsewhere")));
  const judged = regions.filter((r) => r.verdict === "browner" || r.verdict === "greener" || r.verdict === "usual");
  const names = (v: string) => regions.filter((r) => r.verdict === v).map((r) => r.name);
  // What a region with no chart yet is waiting for, in plain words.
  const waiting = (r: RegionSignal): string => {
    const now = list?.working ?? "";
    if (r.note && !r.fields) return r.note;
    if (!r.fields) return now.includes(r.name) ? "Picking 12 sample fields here now…"
      : "Waiting for its first round: the app picks 12 sample fields here by itself (rounds run 10 minutes after the app starts, then every 6 hours, or press Run a round now). Nothing for you to do.";
    return now.includes(r.name) ? `${r.fields} sample fields picked; reading their satellite pictures now…`
      : `${r.fields} sample fields picked; their satellite pictures are read on the next rounds. The chart appears once a few clear pictures are in.`;
  };
  const tile = (r: RegionSignal) => (
    <div key={r.id} role="button" tabIndex={0} className={`region-tile${open === r.id ? " on" : ""}`} style={{ textAlign: "left", cursor: "pointer" }}
      onClick={() => setOpen(open === r.id ? null : r.id)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setOpen(open === r.id ? null : r.id); } }}>
      <h4>{r.name}</h4>
      {r.grows && <p className="small muted" style={{ margin: "0 0 2px" }}>{r.grows}{r.irrigated ? " · watered" : ""}</p>}
      {r.line.some((p) => p.ndvi != null) ? <>
        <RegionChart r={r} />
        <p className="small" style={{ margin: "4px 0 0", color: VERDICT_COLOUR[r.verdict ?? ""] }}>
          {r.confidence && <span className={`chip-conf ${confClass(r.confidence)}`}>{CONF_LABEL[r.confidence]}</span>} <b>{r.label}</b></p>
      </> : <p className="small muted" style={{ minHeight: 100 }}>{waiting(r)}</p>}
      {r.check_words ? <p className={`small ${CHECK_CLASS[r.check ?? ""] ?? ""}`} style={{ margin: "2px 0 0" }}>{r.check_words}</p>
        : r.weather?.rain_pct != null && <p className="small muted" style={{ margin: "2px 0 0" }}>Rain in the last 60 days {r.weather.rain_pct}% of normal.</p>}
    </div>);
  return (
    <>
      <WhatThisShows count={regions.length} />
      {regions.length > 0 && <RegionsMap regions={regions} open={open} onOpen={(id) => { setOpen(id); setTimeout(() => document.getElementById("region-detail")?.scrollIntoView({ behavior: "smooth" }), 200); }} />}
      <div className="card">
        {s.watch_regions === false && <p className="small warn-text">Region signals are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        <div className="chips-row small">
          <button onClick={run} disabled={!!list?.working || s.watch_regions === false}>Run a round now</button>
          <span className="muted">{list?.working ? `Working: ${list.working}…` : "Rounds run every six hours while the app is open; sample fields are read again weekly."}</span>
          {busy && <span className="muted">{busy}</span>}
        </div>
        {err && <p className="small error">{err}</p>}
        {regions.length > 0 && (
          <p className="small"><b>Now:</b> {judged.length} of {regions.length} regions have enough clear pictures to judge.
            {names("browner").length ? <> <span style={{ color: VERDICT_COLOUR.browner }}>Browner than usual: {names("browner").join(", ")}.</span></> : " None browner than usual."}
            {names("greener").length ? <> <span style={{ color: VERDICT_COLOUR.greener }}>Greener than usual: {names("greener").join(", ")}.</span></> : " None greener than usual."}
            {names("off_season").length ? ` Off season: ${names("off_season").length}.` : ""}</p>)}
        {[...groups, ...(others.length ? ["Elsewhere"] : [])].map((g) => {
          const rs = g === "Elsewhere" ? others : inGroup(g);
          return rs.length ? <div key={g}><h3>{g === "New Zealand" ? "New Zealand farming regions" : g}</h3><div className="region-grid">{rs.map(tile)}</div></div> : null;
        })}
        {s.watch_regions_world === false && <p className="small muted">The other big farming regions round the world are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        <p className="caption">Greenness (NDVI) from Sentinel-2; rain and soil moisture from Open-Meteo&apos;s historical weather (ERA5) at one point in the region. {list?.attribution ?? ""}.</p>
      </div>

      {detail && (
        <div className="card" id="region-detail">
          <h3>{detail.name} <span className="muted small">{detail.samples.length} sample fields, {detail.fields_read} with clear pictures lately</span></h3>
          {detail.grows && <p className="small muted">Mostly {detail.grows.charAt(0).toLowerCase() + detail.grows.slice(1)}.{detail.irrigated ? " Most fields are watered, so greenness here says more about water supply than rain." : ""}</p>}
          <p className="small"><b>{detail.label}</b>{detail.check_words ? <> <span className={CHECK_CLASS[detail.check ?? ""] ?? ""}>{detail.check_words}</span></> : null}</p>
          {detail.line.some((p) => p.ndvi != null) && <RegionChart r={detail} height={220} />}
          {detail.weather && <p className="small">Rain in the last 60 days to {detail.weather.to}: {detail.weather.rain_mm} mm against {detail.weather.normal_mm ?? "–"} mm usual
            ({detail.weather.rain_pct ?? "–"}%){detail.weather.soil_words ? `; ${detail.weather.soil_words}` : ""}.</p>}
          {detail.note && <p className="small muted">{detail.note}</p>}
          <div className="map-box" style={{ height: 320 }}><WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} areas={areas}
            onMap={(m) => { map.current = m; if (!m) return; m.once("load", () => { const [w, so, e, n] = detail.box; m.fitBounds([[w, so], [e, n]], { padding: 30, duration: 0 }); }); }} /></div>
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>Sample field</th><th>Land</th><th>Picked</th><th className="num" title="0 bare soil, about 0.9 thick growing crops or grass">Greenness</th><th className="num" title="The same square at the same date in the three years before">Usual then</th><th className="num">Clear pictures</th><th></th></tr></thead>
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
