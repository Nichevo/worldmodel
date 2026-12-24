"use client";

import type { Map as MapLibre } from "maplibre-gl";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import Beside from "@/components/Beside";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import { GoodsLink } from "@/components/GoodsByPort";
import Grid from "@/components/Grid";
import { useKeys } from "@/components/PageLook";
import WorldMap from "@/components/WorldMapLazy";
import { openAsk } from "@/lib/ai";
import { api, type PortLink, type PressureCountry, type PressureDetail, type PressureImpact, type PressurePlace } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { compact, countText, dayText, plainText } from "@/lib/format";
import { useEntityNames } from "@/lib/flags";
import { setLayerWindow } from "@/lib/osint";
import { backIn, hitText, MIN_SHIPS, pct, pressureColor, tone } from "@/lib/pressure";
import { useRows } from "@/lib/rows";

// Transport > Port pressure: every port and strait against its own normal, on a map with the list beside it; the picked
// one week by week, what hit it, what goes through it and the ports it is tied to. All worked out from IMF PortWatch's
// ship counts; nothing here measures queues directly. What events did to ports everywhere is in PortHits.tsx.

const ask = (title: string, label: string, text: string) => openAsk({ title, parts: [{ key: title, kind: "data", label, text }] });
const keyOf = (p: { kind: string; id: string }) => `${p.kind}:${p.id}`;
const against = (v: number | null) => (v == null ? "too new to judge" : Math.abs(v) < 0.5 ? "as normal" : `${Math.abs(v).toFixed(0)}% ${v < 0 ? "below" : "above"} normal`);

type Show = "below" | "above" | "mine" | "straits" | "busiest";
const SHOW: [Show, string][] = [["below", "Furthest below"], ["above", "Furthest above"], ["mine", "Your countries"], ["straits", "Straits and canals"], ["busiest", "Busiest"]];

// The list beside the map: every port and strait over the map's weeks, by what you want to see first.
function usePlaceList(places: PressurePlace[] | null, picked: string, onPick: (key: string) => void) {
  const mine = useKeys();
  const name = useEntityNames();
  const [show, setShow] = useState<Show>("below");
  const [find, setFind] = useState("");
  const words = plainText(find);
  const list = useMemo(() => {
    const all = places ?? [];
    if (words) return all.filter((p) => plainText(`${p.name} ${p.entity_id ? name(p.entity_id) : "strait"}`).includes(words));
    const judged = all.filter((p) => (p.weekly ?? 0) >= MIN_SHIPS && p.vs_normal != null);
    switch (show) {
      case "below": return judged.filter((p) => p.vs_normal! < 0).sort((a, b) => a.vs_normal! - b.vs_normal!);
      case "above": return judged.filter((p) => p.vs_normal! > 0).sort((a, b) => b.vs_normal! - a.vs_normal!);
      case "mine": return all.filter((p) => p.entity_id && mine.split(",").includes(p.entity_id));
      case "straits": return all.filter((p) => p.kind === "chokepoint");
      default: return all;
    }
  }, [places, show, words, mine, name]);
  const { rows, more } = useRows(list, { what: "places", again: `${show}|${words}` });
  const box = useRef<HTMLTableElement>(null);
  useEffect(() => { // picked on the map or by a link: bring its line into view, without moving the page
    const row = box.current?.querySelector<HTMLElement>("tr.on"), scroll = box.current?.closest<HTMLElement>(".beside-scroll");
    if (row && scroll && (row.offsetTop < scroll.scrollTop + 30 || row.offsetTop + row.offsetHeight > scroll.scrollTop + scroll.clientHeight)) scroll.scrollTop = row.offsetTop - scroll.clientHeight / 2;
  }, [picked, rows.length]);
  return {
    head: (
      <>
        <div className="card-head"><h3>Ports and straits</h3>
          <CardAsk onAsk={() => ask("Ports and straits against normal", "Place, country, ships a week, against normal",
            list.slice(0, 80).map((p) => `${p.name}\t${p.entity_id ? name(p.entity_id) : "strait or canal"}\t${p.weekly ?? ""}\t${pct(p.vs_normal)}`).join("\n"))} /></div>
        <input type="search" placeholder="Find a port, strait or country" value={find} onChange={(e) => setFind(e.target.value)} aria-label="Find a port, strait or country" />
        <div className="chips-row small">{SHOW.map(([id, label]) => (
          <button key={id} className={`chip${show === id && !words ? " on" : ""}`} aria-pressed={show === id && !words} onClick={() => { setShow(id); setFind(""); }}>{label}</button>))}</div>
      </>),
    list: !places ? <p className="muted">Loading…</p> : (
      <>
        <table className="small click-rows fits" ref={box}>
          <thead><tr><th>Place</th><th className="num">Ships a week</th><th className="num">Against normal</th></tr></thead>
          <tbody>{rows.map((p) => {
            const key = keyOf(p);
            return (
              <tr key={key} className={key === picked ? "on" : ""} onClick={() => onPick(key)}>
                <td><button className="link" aria-pressed={key === picked}>{p.name}</button>{p.entity_id ? <span className="muted"> {name(p.entity_id)}</span> : null}</td>
                <td className="num">{p.weekly == null ? "" : p.weekly < 10 ? +p.weekly.toFixed(1) : countText(p.weekly)}</td>
                <td className={`num ${tone(p.vs_normal)}`}>{pct(p.vs_normal)}</td></tr>);
          })}</tbody></table>
        {!rows.length ? <p className="small muted">{words ? "No port or strait by that name." : "None right now."}</p> : null}
        {more}
        {!words && (show === "below" || show === "above") ? <p className="caption">Places with {MIN_SHIPS} or more ships a week. In smaller ones a ship more or less is a big change.</p> : null}
      </>),
  };
}

// The weeks shown on the map and in the list: any run of weeks since 2019, on a slider.
function WeekPicker({ span, weeks, onWeeks, at, onAt }: { span: { first: string; last: string }; weeks: number; onWeeks: (n: number) => void; at: number | null; onAt: (n: number | null) => void }) {
  const total = Math.round((Date.parse(span.last) - Date.parse(span.first)) / (7 * 864e5));
  return (
    <div className="chips-row small week-pick">
      <span className="seg" role="group" aria-label="Weeks compared">{[1, 4, 13, 26].map((w) => (
        <button key={w} className={weeks === w ? "on" : ""} aria-pressed={weeks === w} onClick={() => onWeeks(w)}>{w === 1 ? "1 week" : w}</button>))}</span>
      <span className="nowrap">to {dayText(weekEnd(span.first, at ?? total))}</span>
      <input type="range" min={0} max={total} value={at ?? total} onChange={(e) => onAt(+e.target.value >= total ? null : +e.target.value)} aria-label="Week the map and list show" />
      {at != null ? <button className="link" onClick={() => onAt(null)}>Latest</button> : null}
    </div>
  );
}
const weekEnd = (first: string, at: number) => new Date(Date.parse(first) + (at * 7 + 6) * 864e5).toISOString().slice(0, 10);

// One place's figures; with a hit picked, how the ports it is tied to fared at the time as well.
function usePlace(key: string, hit: string | null) {
  const [d, setD] = useState<PressureDetail | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    if (!key) return;
    let live = true;
    setError(false);
    api.pressure(key.slice(0, key.indexOf(":")), key.slice(key.indexOf(":") + 1), hit ?? undefined).then((x) => live && setD(x)).catch(() => live && setError(true));
    return () => { live = false; };
  }, [key, hit]);
  return { d: d && keyOf(d) === key ? d : null, error };
}

// place: "port:<id>" or "chokepoint:<id>" from the address, so a link or Back opens that one.
export function PressureView({ place, onPlace }: { place?: string; onPlace: (key: string) => void }) {
  const [span, setSpan] = useState<{ first: string | null; last: string | null } | null>(null);
  const [weeks, setWeeks] = useState(4);
  const [at, setAt] = useState<number | null>(null);
  const [places, setPlaces] = useState<PressurePlace[] | null>(null);
  const home = useKeys().split(",")[0] || "NZL";
  const map = useRef<MapLibre | null>(null);
  const first = places?.find((p) => p.kind === "port" && p.entity_id === home) ?? places?.[0];
  const key = place || (first ? keyOf(first) : "");
  const end = span?.first && at != null ? weekEnd(span.first, at) : undefined;
  useEffect(() => { api.pressureSpan().then(setSpan).catch(() => setSpan(null)); }, []);
  useEffect(() => { // the slider moves the map's layer and the list together, once it rests
    let live = true;
    const t = setTimeout(() => {
      const to = end ?? (span?.last ? weekEnd(span.last, 0) : null);
      if (to) setLayerWindow(new Date(Date.parse(to) - weeks * 7 * 864e5).toISOString().slice(0, 10), to);
      api.pressurePlaces({ end, weeks }).then((ps) => live && setPlaces(ps)).catch(() => live && setPlaces((ps) => ps ?? []));
    }, places ? 300 : 0);
    return () => { live = false; clearTimeout(t); };
  }, [end, weeks, span?.last]); // eslint-disable-line react-hooks/exhaustive-deps
  const here = places?.find((p) => keyOf(p) === key);
  const show = (k: string) => {
    onPlace(k);
    const p = places?.find((x) => keyOf(x) === k);
    if (p?.lon != null && p.lat != null) map.current?.easeTo({ center: [p.lon, p.lat], zoom: Math.max(map.current.getZoom(), p.kind === "port" ? 4 : 3) });
  };
  const [picked, setPicked] = useState({ key: "", hit: null as string | null });
  const hit = picked.key === key ? picked.hit : null;
  const setHit = (id: string | null) => setPicked({ key, hit: id });
  const { d, error } = usePlace(key, hit);
  const list = usePlaceList(places, key, show);
  // Straits as rings in the layer's colours, and a wider ring round the picked place
  const marks = useMemo(() => [
    ...(places ?? []).filter((p) => p.kind === "chokepoint" && p.lon != null).map((p) => ({ key: keyOf(p), lng: p.lon!, lat: p.lat!, color: pressureColor(p.vs_normal), r: 7,
      label: `<b>${p.name}</b><br/>${countText(p.weekly)} ships a week, ${against(p.vs_normal)}` })),
    ...(here?.lon != null ? [{ key, lng: here.lon, lat: here.lat!, color: cssVar("--ink"), hollow: true, r: 13, label: `<b>${here.name}</b>` }] : []),
  ], [places, here, key]);
  if (places && !places.length) return (
    <div className="card"><h3>Port pressure</h3><p>Nothing stored yet. Run <code>.\update.bat</code> then <code>.\refresh.bat</code>: the first
      refresh reads about 3 million daily port figures from IMF PortWatch (a few minutes), and the build works out each port&apos;s normal and the impacts of events.</p></div>);
  return (
    <>
    <Beside name="Ports and straits" head={list.head} list={list.list}>
      <div className="card">
        {span?.first && span.last ? <WeekPicker span={{ first: span.first, last: span.last }} weeks={weeks} onWeeks={setWeeks} at={at} onAt={setAt} /> : null}
        <div className="map-box beside-map"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} hideScale layers={["port_pressure"]} marks={marks} onPick={() => {}}
          onMark={(k) => { show(k); return true; }} onMap={(m) => { map.current = m; }}
          onFeature={(layer, p) => { if (layer !== "port_pressure" || typeof p.id !== "string") return false; onPlace(`port:${p.id}`); return true; }} /></div>
      </div>
      {d ? <PlaceWeeks d={d} now={here} hit={hit} onHit={setHit} /> : error ? <p className="error">Could not load the weeks of {here?.name ?? "this place"}.</p>
        : <div className="card beside-wait"><p className="muted">Loading…</p></div>}
    </Beside>
    {d ? <PlaceMore d={d} hit={hit} onHit={setHit} onPlace={show} /> : null}
    </>
  );
}

// Weeks with a strike, a storm or rough weather at the port, as bands (claret: strike or lockout,
// teal: storm, gales, swell or heavy rain). Next to each other, weeks of the same cause join up.
function causeBands(d: PressureDetail) {
  const out: [string, string, string][] = [];
  for (const w of d.cause_weeks ?? []) {
    if (!["strike", "storm", "weather"].includes(w.cause)) continue;
    const end = new Date(Date.parse(w.week) + 7 * 864e5).toISOString().slice(0, 10);
    const last = out.at(-1);
    if (last && last[2] === w.cause && last[1] === w.week) last[1] = end;
    else out.push([w.week, end, w.cause]);
  }
  const name: Record<string, string> = { strike: "Strike or lockout", storm: "Storm, quake or flood", weather: "Gales, big swell or heavy rain" };
  return out.map(([a, b, c]) => [{ name: `${name[c]} (week of ${dayText(a)})`, xAxis: a,
    itemStyle: { color: cssVar(c === "strike" ? "--series-8" : "--series-3"), opacity: c === "strike" ? 0.3 : 0.16 } }, { xAxis: b }]);
}

const eventName = (i: PressureImpact) => `${i.hazard_name}: ${i.title}`;

function PressureChart({ d, picked, onPick, showEvents, showCauses }: { d: PressureDetail; picked: string | null; onPick: (id: string) => void; showEvents: boolean; showCauses: boolean }) {
  const unit = d.kind === "port" ? "ship calls a week" : "ships a week";
  const option = useMemo(() => () => {
    const lo = d.weeks.map((w) => [w.week, w.normal == null ? null : w.normal * 0.9]);
    const band = d.weeks.map((w) => [w.week, w.normal == null ? null : w.normal * 0.2]);
    const below = d.weeks.filter((w) => w.normal != null && w.value < w.normal * 0.9).map((w) => [w.week, w.value]);
    const events = showEvents ? d.impacts.filter((i) => i.clear || i.impact_id === picked).map((i) => {
      const s = i.start_date;
      const e = i.end_date && i.end_date > s ? i.end_date : new Date(new Date(s).getTime() + 6 * 864e5).toISOString().slice(0, 10);
      return [{ name: eventName(i), xAxis: s, itemStyle: { color: i.impact_id === picked ? cssVar("--div-neg-2") : cssVar("--series-4"), opacity: i.impact_id === picked ? 0.45 : 0.22 } }, { xAxis: e }];
    }) : [];
    // Opens on the last two and a half years, or from half a year before an older hit that is picked
    const last = d.weeks.at(-1)?.week ?? "", hit = d.impacts.find((i) => i.impact_id === picked);
    const from = Math.min(Date.parse(last) - 130 * 7 * 864e5, hit ? Date.parse(hit.start_date) - 26 * 7 * 864e5 : Infinity);
    return {
      tooltip: { trigger: "axis" },
      legend: { textStyle: { color: cssVar("--ink-2") }, data: ["Ships", "Normal ±10%", "Below normal", ...(d.expect ? ["What usually happens next"] : [])] },
      grid: { left: 52, right: 16, top: 36, bottom: 64 },
      xAxis: { type: "time", axisLabel: { color: cssVar("--ink-2") } },
      yAxis: { type: "value", name: unit, axisLabel: { color: cssVar("--ink-2") }, splitLine: { lineStyle: { color: cssVar("--border") } } },
      dataZoom: [{ type: "slider", bottom: 8, height: 18, startValue: from, endValue: Date.parse(last) }, { type: "inside", zoomOnMouseWheel: "shift", startValue: from, endValue: Date.parse(last) }],
      series: [
        { type: "line", name: "lo", stack: "band", data: lo, showSymbol: false, lineStyle: { opacity: 0 }, tooltip: { show: false }, silent: true },
        { type: "line", name: "Normal ±10%", stack: "band", data: band, showSymbol: false, lineStyle: { opacity: 0 },
          areaStyle: { color: cssVar("--ink-2"), opacity: 0.16 }, itemStyle: { color: cssVar("--ink-2") }, tooltip: { show: false } },
        { type: "line", name: "Ships", data: d.weeks.map((w) => [w.week, w.value]), showSymbol: false, lineStyle: { width: 1.8, color: cssVar("--series-1") },
          itemStyle: { color: cssVar("--series-1") }, markArea: { silent: false, data: events, label: { show: false } } },
        { type: "scatter", name: "Below normal", data: below, symbolSize: 5, itemStyle: { color: cssVar("--div-neg-3") },
          markArea: { silent: true, data: showCauses ? causeBands(d) : [], label: { show: false } } },
        ...(d.expect ? [{ type: "line", name: "What usually happens next", data: d.expect.weeks.map((w) => [w.week, w.value]), showSymbol: false,
          lineStyle: { type: "dashed", width: 1.6, color: cssVar("--series-2") }, itemStyle: { color: cssVar("--series-2") } }] : []),
      ],
    } as never;
  }, [d, picked, showEvents, showCauses, unit]);
  return <EChart key={d.id} height={280} label={`${d.name}: ${unit} against normal`} option={option}
    onReady={(c) => c.on("click", (p: { componentType?: string; name?: string }) => {
      if (p.componentType !== "markArea") return;
      const hit = d.impacts.find((i) => eventName(i) === p.name);
      if (hit) onPick(hit.impact_id);
    })} />;
}

// The picked place week by week, under the map.
function PlaceWeeks({ d, now, hit, onHit }: { d: PressureDetail; now?: PressurePlace; hit: string | null; onHit: (id: string | null) => void }) {
  const [showEvents, setShowEvents] = useState(true);
  const [showCauses, setShowCauses] = useState(true);
  const name = useEntityNames();
  const causes = d.cause_weeks?.some((w) => ["strike", "storm", "weather"].includes(w.cause));
  return (
    <div className="card">
      <div className="card-head">
        <h3>{d.name}{d.kind === "port" && d.entity_id ? <Link className="muted" href={`/entity/${d.entity_id}`}>, {name(d.entity_id)}</Link> : null}</h3>
        <CardAsk onAsk={() => ask(`${d.name} against normal`, "Week, ships, normal", d.weeks.map((w) => `${dayText(w.week)}\t${w.value}\t${w.normal ?? ""}`).join("\n")
          + "\nEvents:\n" + d.impacts.map((i) => `${dayText(i.start_date)} ${i.title}: ${hitText(i)}`).join("\n"))} /></div>
      <div className="chips-row small">
        {now ? <span><b>{countText(now.weekly)}</b> ships a week, <span className={tone(now.vs_normal)}>{against(now.vs_normal)}</span></span> : null}
        <label><input type="checkbox" checked={showEvents} onChange={(e) => setShowEvents(e.target.checked)} /> Hits</label>
        {causes ? <label><input type="checkbox" checked={showCauses} onChange={(e) => setShowCauses(e.target.checked)} /> Strike and weather weeks</label> : null}</div>
      {d.weeks.length ? <PressureChart d={d} picked={hit} onPick={onHit} showEvents={showEvents} showCauses={showCauses} /> : <p className="small muted">No weekly figures for {d.name}.</p>}
      <p className="caption">Normal: the same weeks of up to three years before, scaled by how busy it was in the eight weeks before.
        {causes && showCauses ? " Shaded: claret for a strike or lockout, teal for a storm, gales, big waves or heavy rain." : ""}
        {d.expect ? ` Dashed: what usually followed ${d.expect.n} other ${d.expect.name.toLowerCase()}.` : ""}</p>
    </div>
  );
}

function PlaceMore({ d, hit, onHit, onPlace }: { d: PressureDetail; hit: string | null; onHit: (id: string | null) => void; onPlace: (key: string) => void }) {
  const clear = useMemo(() => [...d.impacts].reverse().filter((i) => i.clear), [d]);
  const faint = useMemo(() => [...d.impacts].reverse().filter((i) => !i.clear), [d]);
  const [all, setAll] = useState(false);
  const { rows, more } = useRows(all ? [...clear, ...faint] : clear, { step: 12, what: "events", again: `${keyOf(d)}|${all}` });
  return (
    <Grid className="three">
      <div className="card">
        <div className="card-head"><h3>What hit {d.name}</h3>
          <CardAsk onAsk={() => ask(`Events at ${d.name}`, "Event, what happened to the ships", d.impacts.map((i) => `${dayText(i.start_date)} ${i.title}\t${hitText(i)}`).join("\n"))} /></div>
        {rows.length ? (
          <table className="small click-rows fits"><thead><tr><th>Event</th><th className="num">Worst week</th><th className="num">Back in</th></tr></thead>
            <tbody>{rows.map((i) => {
              const on = i.impact_id === hit;
              return (
                <tr key={i.impact_id} className={on ? "on" : ""} onClick={() => onHit(on ? null : i.impact_id)}>
                  <td><button className="link" aria-expanded={on}>{i.title}</button> <span className="muted">{dayText(i.start_date)}</span>
                    {on ? <div>{hitText(i)}{!i.clear ? " Within the usual ups and downs here." : ""}{i.also.length ? ` At the same time: ${i.also.map((a) => a.title).join(", ")}.` : ""}</div> : null}</td>
                  <td className={`num ${i.clear ? tone(i.worst_pct) : "muted"}`}>{pct(i.worst_pct)}</td><td className="num">{i.worst_pct > -5 ? "" : backIn(i)}</td></tr>);
            })}</tbody></table>
        ) : <p className="small muted">No event since 2019 made a clear dent in the ships here.</p>}
        {more}
        {faint.length ? <button className="link small" onClick={() => setAll(!all)}>{all ? "Only clear hits" : `And ${faint.length} without a clear dent`}</button> : null}
        <p className="caption">Storms, quakes and floods PortWatch tracked near the port, strikes there, and other events that name it. The fall came at the same time; that is not proof of the cause.</p>
      </div>
      {d.kind === "port" ? (
        <div className="card">
          <div className="card-head"><h3>What goes through it</h3>
            <CardAsk onAsk={() => ask(`Ships at ${d.name}`, "Ship type, share of calls in the last year", d.mix.map((m) => `${m.name}\t${m.share}%`).join("\n"))} /></div>
          {d.fact ? <p className="small">{d.fact}{d.top ? `. Main trade: ${d.top.toLowerCase()}` : ""}.</p> : null}
          {d.mix.length ? <div className="lbars">{[...d.mix].sort((a, b) => b.share - a.share).map((m) => (
            <div key={m.type} className="lbar"><span className="lbar-name">{m.name}</span>
              <span className="lbar-track"><span style={{ width: `${Math.max(1, m.share)}%` }} /></span><span className="mono">{m.share < 1 ? "<1" : m.share.toFixed(0)}%</span><span /></div>))}</div>
            : <p className="small muted">No ship types stored.</p>}
          {d.year_calls ? <p className="small">Last 12 months: {countText(d.year_calls)} ship calls,
            {" "}{compact(d.year_import_t ?? 0)} tonnes in and {compact(d.year_export_t ?? 0)} tonnes out (estimated).</p> : null}
          <GoodsLink portId={d.id} name={d.name} />
          <p className="caption">Share of ship calls in the last year by type of ship.</p>
        </div>
      ) : null}
      {d.links.length ? <Links d={d} event={d.impacts.find((i) => i.impact_id === hit)?.title} onPlace={onPlace} /> : null}
    </Grid>
  );
}

// The ports this one is tied to: where its ships go next, and where they came from.
function Links({ d, event, onPlace }: { d: PressureDetail; event?: string; onPlace: (key: string) => void }) {
  const [out, setOut] = useState(true);
  const name = useEntityNames();
  const rows = d.links.filter((l) => l.direction === (out ? "out" : "in"));
  const then = (l: PortLink) => d.knock_on?.find((x) => x.port_id === l.port_id && x.direction === l.direction)?.vs_normal;
  return (
    <div className="card">
      <div className="card-head"><h3>Ports it is tied to</h3>
        <CardAsk onAsk={() => ask(`${d.name} connections`, "Direction, port, sailing days, tonnes of ship capacity a day", d.links.map((l) => `${l.direction}\t${l.name}\t${l.days ?? ""}\t${l.capacity_t ?? ""}`).join("\n"))} /></div>
      <span className="seg small" role="group" aria-label="Direction">
        <button className={out ? "on" : ""} aria-pressed={out} onClick={() => setOut(true)}>Ships sail on to</button>
        <button className={!out ? "on" : ""} aria-pressed={!out} onClick={() => setOut(false)}>Ships come from</button></span>
      <table className="small fits"><thead><tr><th>Port</th><th className="num">Days at sea</th><th className="num">Tonnes a day</th>{d.knock_on?.length ? <th className="num">At the time</th> : null}</tr></thead>
        <tbody>{rows.map((l) => (
          <tr key={l.port_id}><td><button className="link" onClick={() => onPlace(`port:${l.port_id}`)}>{l.name}</button>{l.entity_id && l.entity_id !== d.entity_id ? <span className="muted"> {name(l.entity_id)}</span> : null}</td>
            <td className="num">{l.days == null ? "" : Math.round(l.days)}</td><td className="num">{l.capacity_t == null ? "" : compact(l.capacity_t)}</td>
            {d.knock_on?.length ? <td className={`num ${tone(then(l))}`}>{pct(then(l))}</td> : null}</tr>))}</tbody></table>
      <p className="caption">By the capacity of the ships that sail between them.{d.knock_on?.length ? ` At the time: ships there against normal during ${event ?? "the picked event"} and two weeks after; a rise can mean ships went there instead.` : ""}</p>
    </div>
  );
}

// For a country card: its busiest ports over the last 26 weeks against normal.
export function PortPressureStrip({ entity, name }: { entity: string; name: string }) {
  const [d, setD] = useState<PressureCountry | null>(null);
  useEffect(() => { api.pressureCountry(entity).then(setD).catch(() => setD(null)); }, [entity]);
  if (!d?.ports.length) return null;
  const W = 120, H = 34;
  return (
    <div>
      <b className="small">Ports against normal, last 26 weeks</b>
      <div className="port-grid">
        {d.ports.map((p) => {
          const r = p.weeks.map((w) => w.ratio ?? 1);
          const top = Math.max(1.4, ...r), bot = Math.min(0.6, ...r);
          const y = (v: number) => H - ((v - bot) / (top - bot)) * H;
          const path = r.map((v, i) => `${i ? "L" : "M"}${(i / Math.max(r.length - 1, 1)) * W},${y(v)}`).join("");
          return (
            <Link key={p.id} href={`/transport?tab=pressure&place=port:${encodeURIComponent(p.id)}`} className="port-tile">
              <b className="small">{p.name}</b>
              <svg width="100%" height={H} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-label={`${p.name} against normal`}>
                <rect x={0} y={y(1.1)} width={W} height={y(0.9) - y(1.1)} fill="var(--ink-2)" opacity={0.15} />
                <path d={path} fill="none" stroke="var(--ink)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" /></svg>
              <span className={`small mono ${tone(p.vs_normal)}`}>{p.vs_normal == null ? "" : `${pct(p.vs_normal)} last 4 weeks`}</span>
            </Link>);
        })}
      </div>
      {d.impacts.length ? <p className="small">Biggest hit: {d.impacts[0].title} ({dayText(d.impacts[0].start_date.slice(0, 7))}) at {d.impacts[0].place_name},
        {" "}{pct(d.impacts[0].worst_pct)} at worst; back in: {backIn(d.impacts[0])}.</p> : null}
      <p className="caption">Ship calls each week as a share of normal for {name}&apos;s busiest ports (grey band: within 10%). Click one for its Port pressure chart.</p>
    </div>
  );
}
