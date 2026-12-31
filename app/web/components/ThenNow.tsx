"use client";

// Then and now: two dated pictures of the same place, wiped with a slider, side by side or
// flicking between them, and "What changed?" asking the local AI with both pictures.

import * as maplibregl from "maplibre-gl";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { get } from "@/lib/api";
import { quietMapErrors } from "@/lib/basemap";
import { useSettings } from "@/lib/settings";
import PictureStrip from "@/components/PictureStrip";
import { changeStatus, type ChangeStatus, changeTiles } from "@/lib/spotting";
import { askWhatChanged, type Dates, defaultPair, pairDownload, placeDates, type Source, sources, waybackVersions,
  type WaybackVersion, latestPictures, esriTaken, esriTakenMany, type LatestS2, type EsriTaken, naipPictures, type NaipPic } from "@/lib/thennow";
import { startMap } from "@/lib/startmap";

type Mode = "slider" | "side" | "flicker";
type Size = "normal" | "tall";
type FoundPlace = { name: string; detail: string; lon: number; lat: number; zoom: number; from: "typed" | "cities" | "osm" };
const SIZE_KEY = "thennow_size";
const PLACES: [string, number, number, number][] = [
  ["Rolleston", 172.38, -43.595, 15], ["Christchurch red zone", 172.70, -43.51, 15], ["Auckland, Hobsonville", 174.66, -36.79, 15],
  ["Tauranga port", 176.18, -37.65, 14], ["Queenstown, Frankton", 168.73, -45.02, 15], ["Dubai Marina", 55.14, 25.08, 14],
];

function rasterStyle(s: Source | undefined): maplibregl.StyleSpecification {
  return {
    version: 8, sources: s ? { pic: { type: "raster", tiles: [s.tiles], tileSize: 256, maxzoom: s.maxzoom, minzoom: s.minzoom ?? 0, attribution: s.attribution } } : {},
    layers: [{ id: "bg", type: "background", paint: { "background-color": "#20262c" } }, ...(s ? [{ id: "pic", type: "raster" as const, source: "pic" }] : [])],
  };
}

// An outline layer drawn over both pictures (Copernicus EMS's flood and damage maps).
export type Overlay = { id: string; tiles: string; source_layer: string; draw: "fill" | "line" | "point"; colour: string; label: string };
// Damage grades in EMS's building and road layers, worst first.
const DAMAGE: unknown[] = ["match", ["coalesce", ["get", "damage_gra"], ["get", "dmg_grade"], ["get", "grading"], ""],
  "Destroyed", "#7f0000", "Damaged", "#e03131", "Possibly damaged", "#f08c00", "No visible damage", "#2f9e44"];

export default function ThenNow({ start, onTimelapse, model, extra, pair: wanted, overlays, onAsk, places = true, after: wantAfter }: {
  start?: { lon: number; lat: number; zoom: number }; onTimelapse: (bbox: number[], name: string) => void; model?: string | null;
  extra?: Source[]; // more pictures, shown first (an event's before and after)
  pair?: [string, string] | null; // the pair to start on, when on offer
  overlays?: Overlay[];
  onAsk?: (lon: number, lat: number, zoom: number, a: Source, b: Source) => void; // What changed? for the extra pictures
  places?: boolean; // the "Go to" places row
  after?: string | null; // a picture to start on as After, when on offer here (e.g. a Maxar picture from a zone's report)
}) {
  const s = useSettings();
  const wrap = useRef<HTMLDivElement>(null);
  const elA = useRef<HTMLDivElement>(null);
  const elB = useRef<HTMLDivElement>(null);
  const maps = useRef<{ a: maplibregl.Map | null; b: maplibregl.Map | null }>({ a: null, b: null });
  const [centre, setCentre] = useState(start ?? { lon: 172.38, lat: -43.595, zoom: 15 });
  const [dates, setDates] = useState<Dates | null>(null);
  const [wayback, setWayback] = useState<WaybackVersion[]>([]);
  const [wbNote, setWbNote] = useState<string | null>(null);
  const [latest, setLatest] = useState<LatestS2[]>([]);
  const [latestNote, setLatestNote] = useState<string | null>(null);
  const [esriNow, setEsriNow] = useState<EsriTaken | null>(null);
  const [taken, setTaken] = useState<Record<string, EsriTaken>>({}); // when each Esri version on show was really taken
  const [naip, setNaip] = useState<NaipPic[]>([]);
  const [naipNote, setNaipNote] = useState<string | null>(null);
  const userPicked = useRef(false);
  const [showStrip, setShowStrip] = useState(true);
  useEffect(() => { try { setShowStrip(localStorage.getItem("thennow-strip") !== "off"); } catch { /* private mode */ } }, []);
  const flipStrip = () => setShowStrip((v) => { try { localStorage.setItem("thennow-strip", v ? "off" : "on"); } catch { /* private mode */ } return !v; });
  const [pick, setPick] = useState<[string, string] | null>(null);
  const [mode, setMode] = useState<Mode>("slider");
  const [pos, setPos] = useState(50);
  const [flickOn, setFlickOn] = useState(true);
  const [change, setChange] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<Size>("normal");
  const [full, setFull] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<FoundPlace[] | null>(null);
  const [findNote, setFindNote] = useState<string | null>(null);
  const [finding, setFinding] = useState(false);
  const list = useMemo(() => [...(extra ?? []), ...sources(dates, wayback, latest, esriNow, taken, naip)], [dates, wayback, extra, latest, esriNow, taken, naip]);
  const a = list.find((x) => x.id === pick?.[0]);
  const b = list.find((x) => x.id === pick?.[1]);

  // two maps, one over the other, moving together
  useEffect(() => {
    if (!elA.current || !elB.current) return;
    const opts = { center: [centre.lon, centre.lat] as [number, number], zoom: centre.zoom, maxZoom: 20, dragRotate: false, pitchWithRotate: false, attributionControl: false as const };
    const ma = startMap({ container: elA.current, style: rasterStyle(undefined), ...opts });
    const mb = startMap({ container: elB.current, style: rasterStyle(undefined), ...opts });
    if (!ma || !mb) return;
    quietMapErrors(ma);
    quietMapErrors(mb);
    mb.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    mb.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");
    let syncing = false;
    const follow = (from: maplibregl.Map, to: maplibregl.Map) => () => {
      if (syncing) return;
      syncing = true;
      to.jumpTo({ center: from.getCenter(), zoom: from.getZoom() });
      syncing = false;
    };
    ma.on("move", follow(ma, mb));
    mb.on("move", follow(mb, ma));
    let t: ReturnType<typeof setTimeout> | undefined;
    const moved = () => {
      clearTimeout(t);
      t = setTimeout(() => { const c = mb.getCenter(); setCentre({ lon: c.lng, lat: c.lat, zoom: mb.getZoom() }); }, 700);
    };
    mb.on("moveend", moved);
    ma.on("moveend", moved);
    maps.current = { a: ma, b: mb };
    return () => { clearTimeout(t); ma.remove(); mb.remove(); maps.current = { a: null, b: null }; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // what pictures there are here: asked again only when the map has really moved somewhere else (more than about
  // half a tile at this zoom), so a small zoom in or out does not re-ask everything and make the time line jump.
  // Old answers stay on show until the new ones come in, and an answer for a place already left is dropped.
  const lastAsk = useRef<{ lon: number; lat: number; zoom: number } | null>(null);
  const lastTaken = useRef<string>("");
  const askNo = useRef(0);
  const waybackNow = useRef<WaybackVersion[]>([]);
  useEffect(() => {
    const prev = lastAsk.current;
    const far = !prev || (() => {
      const dLon = Math.abs(((centre.lon - prev.lon + 540) % 360) - 180) * Math.cos((centre.lat * Math.PI) / 180);
      return Math.hypot(dLon, centre.lat - prev.lat) > 180 / 2 ** Math.min(prev.zoom, centre.zoom)
        || (prev.zoom >= 11) !== (centre.zoom >= 11);
    })();
    const zl = Math.max(13, Math.round(centre.zoom));
    // Esri's "taken" dates depend on the zoom level shown, so they are asked again when the whole zoom level changes
    const askTaken = (n: number, versions: WaybackVersion[]) => {
      lastTaken.current = `${n}:${zl}`;
      esriTaken(centre.lon, centre.lat, zl).then((r) => { if (n === askNo.current) setEsriNow(r); }).catch(() => undefined);
      if (versions.length) esriTakenMany(centre.lon, centre.lat, zl, versions.map((v) => v.release))
        .then((r) => { if (n === askNo.current) setTaken(r.taken); }).catch(() => undefined);
    };
    if (!far) {
      if (lastTaken.current !== `${askNo.current}:${zl}`) askTaken(askNo.current, waybackNow.current);
      return;
    }
    lastAsk.current = { ...centre };
    const n = ++askNo.current;
    const mine = () => n === askNo.current;
    placeDates(centre.lon, centre.lat).then((d) => { if (mine()) { setDates(d); setErr(null); } }).catch((e) => { if (mine()) setErr(String(e.message || e)); });
    if (!latest.length) setLatestNote("Looking for the newest Sentinel-2 pictures…");
    latestPictures(centre.lon, centre.lat).then((r) => { if (!mine()) return; setLatest(r.pictures); setLatestNote(r.error ?? (r.pictures.length ? null : "No Sentinel-2 picture in the last four months.")); })
      .catch(() => { if (mine()) setLatestNote("The newest Sentinel-2 pictures could not be found."); });
    // NAIP (lower 48 of the USA only): asked separately as Planetary Computer's search takes a moment
    const usa = centre.lon > -125 && centre.lon < -66.9 && centre.lat > 24.4 && centre.lat < 49.4;
    setNaipNote(null);
    if (usa && s.aerials_on !== false) naipPictures(centre.lon, centre.lat).then((r) => { if (mine()) { setNaip(r.pictures); setNaipNote(r.error); } }).catch(() => { if (mine()) setNaipNote("NAIP's pictures could not be listed."); });
    else setNaip([]);
    askTaken(n, []); // the Esri versions here are timed once their list comes in (below)
    if (centre.zoom >= 11) {
      if (!waybackNow.current.length) setWbNote("Looking up Esri's older versions…");
      waybackVersions(centre.lon, centre.lat).then((w) => {
        if (!mine()) return;
        waybackNow.current = w.versions;
        setWayback(w.versions); setWbNote(w.error);
        if (w.versions.length) esriTakenMany(centre.lon, centre.lat, zl, w.versions.map((v) => v.release)).then((r) => { if (mine()) setTaken(r.taken); }).catch(() => undefined);
        else setTaken({});
      }).catch(() => { if (mine()) setWbNote("Esri's older versions could not be read."); });
    } else { waybackNow.current = []; setWayback([]); setTaken({}); setWbNote("Zoom in to list Esri's older versions here."); }
  }, [centre]); // eslint-disable-line react-hooks/exhaustive-deps

  // keep the picked pair while it is still on offer here, else pick again
  useEffect(() => {
    if (!dates) return;
    const ids = new Set(list.map((x) => x.id));
    // the newest Sentinel-2 picture with little cloud is the true "now": shown in place of Esri's, unless you chose
    const fresh = latest.find((p) => p.cloud <= 20);
    if (fresh && !userPicked.current && !wanted && pick?.[1] === "esri:now") { setPick([pick[0], `s2:${fresh.id}`]); return; }
    if (wantAfter && !userPicked.current && ids.has(wantAfter) && pick?.[1] !== wantAfter) {
      // asked for a picture as After: the Before is the newest other picture taken before it (else the usual one)
      const aft = list.find((x) => x.id === wantAfter)!;
      const earlier = list.filter((x) => x.id !== wantAfter && x.kind !== "eox" && (x.date ?? `${x.year}`) < (aft.date ?? `${aft.year}`))
        .sort((x, y) => (y.date ?? `${y.year}`).localeCompare(x.date ?? `${x.year}`));
      const sameKind = earlier.find((x) => x.kind === aft.kind);
      setPick([(sameKind ?? earlier[0])?.id ?? defaultPair(list, dates)[0], wantAfter]);
      return;
    }
    if (!pick || !ids.has(pick[0]) || !ids.has(pick[1])) setPick(wanted && ids.has(wanted[0]) && ids.has(wanted[1]) ? wanted : defaultPair(list, dates));
  }, [dates, list]); // eslint-disable-line react-hooks/exhaustive-deps

    const takenText = (src: Source | undefined) => {
    if (!src || (src.kind !== "esri" && src.kind !== "wayback")) return null;
    const t = src.kind === "esri" ? esriNow : taken[String(src.release)];
    if (!t) return null;
    const what = src.kind === "esri" ? "Esri's current picture here" : `Esri's version of ${src.id.slice(8)}`;
    return t.taken ? `${what} was taken ${t.taken}${t.source ? ` (${t.source}${t.metres ? `, ${t.metres} m` : ""})` : ""}.` : `${what}: Esri gives no date for this spot.`;
  };

  // the pictures on each map, and the land change layer over both if asked
  useEffect(() => {
    const { a: ma, b: mb } = maps.current;
    if (!ma || !mb) return;
    const put = (m: maplibregl.Map, src: Source | undefined) => {
      const set = () => {
        if (m.getLayer("change")) m.removeLayer("change");
        if (m.getSource("change")) m.removeSource("change");
        for (const l of m.getStyle().layers ?? []) if (l.id.startsWith("ov-")) m.removeLayer(l.id);
        for (const id of Object.keys(m.getStyle().sources ?? {})) if (id.startsWith("ov-")) m.removeSource(id);
        if (m.getLayer("pic")) m.removeLayer("pic");
        if (m.getSource("pic")) m.removeSource("pic");
        if (src) {
          m.addSource("pic", { type: "raster", tiles: [src.tiles], tileSize: 256, maxzoom: src.maxzoom, minzoom: src.minzoom ?? 0, attribution: src.attribution });
          m.addLayer({ id: "pic", type: "raster", source: "pic" });
        }
        if (change && a && b) {
          const y0 = Math.max(2017, Math.min(2024, Math.min(a.year, b.year))), y1 = Math.max(y0 + 1, Math.min(2025, Math.max(a.year, b.year)));
          m.addSource("change", { type: "raster", tiles: [changeTiles("lc10", y0, y1)], tileSize: 256, maxzoom: 14 });
          m.addLayer({ id: "change", type: "raster", source: "change", paint: { "raster-opacity": 0.75 } });
        }
        for (const o of overlays ?? []) {
          const sid = `ov-${o.id}`;
          m.addSource(sid, { type: "vector", tiles: [o.tiles], minzoom: 0, maxzoom: 16 });
          const by = (o.label.includes("damage") ? [...DAMAGE, o.colour] : o.colour) as unknown as string; // coloured by damage grade where the layer has one
          if (o.draw === "fill") {
            m.addLayer({ id: `${sid}-f`, type: "fill", source: sid, "source-layer": o.source_layer, paint: { "fill-color": by, "fill-opacity": 0.4, "fill-outline-color": o.colour } });
          } else if (o.draw === "line") {
            m.addLayer({ id: `${sid}-l`, type: "line", source: sid, "source-layer": o.source_layer, paint: { "line-color": by, "line-width": 2.5 } });
          } else {
            m.addLayer({ id: `${sid}-p`, type: "circle", source: sid, "source-layer": o.source_layer,
              paint: { "circle-color": by, "circle-radius": ["interpolate", ["linear"], ["zoom"], 10, 2, 16, 6], "circle-stroke-color": "#fff", "circle-stroke-width": 0.8 } });
          }
        }
      };
      if (m.isStyleLoaded()) set(); else m.once("load", set);
    };
    put(ma, a);
    put(mb, b);
  }, [a?.id, b?.id, change, overlays]); // eslint-disable-line react-hooks/exhaustive-deps

  // while the land change layer is on: how many squares are being worked out now, and any that failed
  const changeYears = a && b ? (() => { const y0 = Math.max(2017, Math.min(2024, Math.min(a.year, b.year))); return [y0, Math.max(y0 + 1, Math.min(2025, Math.max(a.year, b.year)))]; })() : null;
  const [cs, setCs] = useState<ChangeStatus | null>(null);
  useEffect(() => {
    if (!change || !changeYears) { setCs(null); return; }
    let live = true;
    const read = () => changeStatus("lc10", changeYears[0], changeYears[1]).then((st) => { if (live) setCs(st); }).catch(() => {});
    void read();
    const t = setInterval(read, 4000);
    return () => { live = false; clearInterval(t); };
  }, [change, changeYears?.[0], changeYears?.[1]]); // eslint-disable-line react-hooks/exhaustive-deps
  // side by side, a bigger box or full screen need the maps resized
  useEffect(() => { setTimeout(() => { maps.current.a?.resize(); maps.current.b?.resize(); }, 50); }, [mode, size, full]);
  useEffect(() => {
    try { if (localStorage.getItem(SIZE_KEY) === "tall") setSize("tall"); } catch { /* no storage */ }
    const on = () => setFull(document.fullscreenElement === card.current && !!card.current);
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);
  const pickSize = (v: Size) => {
    setSize(v);
    try { localStorage.setItem(SIZE_KEY, v); } catch { /* no storage */ }
    if (v === "tall") setTimeout(() => wrap.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 80); // the pictures fill the window
  };
  const toggleFull = () => {
    if (document.fullscreenElement) void document.exitFullscreen();
    else void card.current?.requestFullscreen?.().catch(() => pickSize("tall"));
  };
  const go = (p: FoundPlace) => { setFound(null); fly(p.lon, p.lat, p.zoom); };
  const find = async () => {
    const text = q.trim();
    if (!text) return;
    setFinding(true);
    setFindNote(null);
    try {
      const r = await get<{ places: FoundPlace[]; note: string | null }>("/thennow/find", { q: text, lon: centre.lon.toFixed(2), lat: centre.lat.toFixed(2) });
      setFindNote(r.note ?? (r.places.length ? null : `Nothing found for "${text}".`));
      if (r.places.length === 1) { go(r.places[0]); return; }
      setFound(r.places);
    } catch (e) { setFindNote(String((e as Error).message || e)); } finally { setFinding(false); }
  };
  useEffect(() => {
    if (mode !== "flicker") return;
    const t = setInterval(() => setFlickOn((v) => !v), 900);
    return () => clearInterval(t);
  }, [mode]);

  const drag = (e: React.PointerEvent) => {
    const box = wrap.current?.getBoundingClientRect();
    if (!box) return;
    const move = (ev: PointerEvent) => setPos(Math.max(0, Math.min(100, ((ev.clientX - box.left) / box.width) * 100)));
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    e.preventDefault();
  };
  const fly = (lon: number, lat: number, zoom: number) => maps.current.b?.flyTo({ center: [lon, lat], zoom });
  const viewBox = (): number[] | null => {
    const m = maps.current.b;
    if (!m) return null;
    const bb = m.getBounds();
    return [bb.getWest(), bb.getSouth(), bb.getEast(), bb.getNorth()].map((v) => Math.round(v * 1000) / 1000);
  };
  const linzCount = dates?.linz.length ?? 0;
  const side = mode === "side";
  const aStyle: React.CSSProperties = side ? { position: "absolute", left: 0, top: 0, width: "calc(50% - 2px)", height: "100%" }
    : { position: "absolute", inset: 0, zIndex: 2, clipPath: mode === "slider" ? `inset(0 ${100 - pos}% 0 0)` : undefined,
      visibility: mode === "flicker" && !flickOn ? "hidden" : "visible" };
  const bStyle: React.CSSProperties = side ? { position: "absolute", right: 0, top: 0, width: "calc(50% - 2px)", height: "100%" } : { position: "absolute", inset: 0 };
  const choice = (i: 0 | 1) => (
    <select value={pick?.[i] ?? ""} onChange={(e) => { userPicked.current = true; const v = e.target.value; setPick((p) => (i === 0 ? [v, p?.[1] ?? ""] : [p?.[0] ?? "", v])); }}
      aria-label={i === 0 ? "Before" : "After"} style={{ maxWidth: 300 }}>
      {!!extra?.length && <optgroup label="Round the event">{list.filter((x) => x.kind === "event").map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</optgroup>}
      {list.some((x) => x.kind === "maxar") && <optgroup label="Maxar/Vantor and Planet (released for disasters) and ICEYE radar">{list.filter((x) => x.kind === "maxar").map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</optgroup>}
      {linzCount > 0 && <optgroup label="LINZ aerial photos (New Zealand)">{list.filter((x) => x.kind === "linz").map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</optgroup>}
      {list.some((x) => x.kind === "aerial") && <optgroup label="National aerial photos">{list.filter((x) => x.kind === "aerial").map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</optgroup>}
      {list.some((x) => x.kind === "s2") && <optgroup label="Newest Sentinel-2 pictures, 10 m">{list.filter((x) => x.kind === "s2").map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</optgroup>}
      <optgroup label="Esri World Imagery (looking only)">{list.filter((x) => x.kind === "esri" || x.kind === "wayback").map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</optgroup>
      <optgroup label="Sentinel-2 cloudless by year, 10 m">{list.filter((x) => x.kind === "eox").map((x) => <option key={x.id} value={x.id}>{x.label}</option>)}</optgroup>
    </select>
  );
  return (
    <div className="card thennow-wide" ref={card} style={full ? { overflow: "auto", background: "var(--surface, #fff)", padding: 12, margin: 0, borderRadius: 0 } : undefined}>
      <div className="chips-row small" style={{ position: "relative", flexWrap: "wrap", gap: "4px 6px", margin: "0 0 4px" }}>
        <form onSubmit={(e) => { e.preventDefault(); void find(); }} style={{ display: "inline-flex", gap: 3 }}>
          <input type="search" value={q} onChange={(e) => { setQ(e.target.value); if (!e.target.value) { setFound(null); setFindNote(null); } }}
            onKeyDown={(e) => { if (e.key === "Escape") setFound(null); }}
            placeholder="Find a place or lat, lon" aria-label="Find a place" style={{ width: 170 }} />
          <button type="submit" disabled={finding || !q.trim()}>{finding ? "…" : "Go"}</button>
        </form>
        {places && <select value="" aria-label="Go to a place" style={{ maxWidth: 110 }}
          onChange={(e) => { const p = PLACES.find(([n]) => n === e.target.value); if (p) fly(p[1], p[2], p[3]); }}>
          <option value="">Go to…</option>{PLACES.map(([n]) => <option key={n} value={n}>{n}</option>)}</select>}
        <span className="seg" role="group" aria-label="How to compare">
          {([["slider", "Slider"], ["side", "Side by side"], ["flicker", "Flicker"]] as const).map(([v, t]) => (
            <button key={v} className={mode === v ? "on" : ""} aria-pressed={mode === v} onClick={() => setMode(v)}>{t}</button>))}
        </span>
        <label>Before {choice(0)}</label>
        <label>After {choice(1)}</label>
        <span style={{ marginLeft: "auto", display: "inline-flex", gap: 4 }}>
          <button className={showStrip ? "on" : ""} aria-pressed={showStrip} onClick={() => flipStrip()} title="Show or hide the time line of every picture">Time line</button>
          <span className="seg" role="group" aria-label="Picture size">
            <button className={size === "normal" && !full ? "on" : ""} aria-pressed={size === "normal" && !full} onClick={() => { if (full) void document.exitFullscreen(); pickSize("normal"); }}>Normal</button>
            <button className={size === "tall" && !full ? "on" : ""} aria-pressed={size === "tall" && !full} onClick={() => { if (full) void document.exitFullscreen(); pickSize("tall"); }}
              title="Pictures as tall as the window">Large</button>
            <button className={full ? "on" : ""} aria-pressed={full} onClick={toggleFull} title="Fill the whole screen (Esc to come back)">Full screen</button>
          </span>
        </span>
        {findNote && <span className="small warn-text">{findNote}</span>}
        {found && found.length > 0 && (
          <ul role="listbox" aria-label="Places found" style={{ position: "absolute", top: "100%", left: 0, zIndex: 20, listStyle: "none", margin: 0, padding: 4,
            background: "var(--surface, #fff)", border: "1px solid var(--line, #ccc)", borderRadius: 6, boxShadow: "0 4px 14px rgba(0,0,0,.18)", minWidth: 340, maxHeight: 320, overflow: "auto" }}>
            {found.map((p, i) => (
              <li key={i}><button className="link" style={{ display: "block", width: "100%", textAlign: "left", padding: "4px 6px" }} onClick={() => go(p)}>
                <b>{p.name}</b> <span className="muted small">{p.detail}{p.from === "osm" ? " · OpenStreetMap" : ""}</span></button></li>))}
            <li><button className="link small muted" style={{ padding: "4px 6px" }} onClick={() => setFound(null)}>Close</button></li>
          </ul>)}
      </div>
      <details className="small muted" style={{ margin: "0 0 2px" }}>
        <summary style={{ cursor: "pointer" }}>{dates ? `${list.length} pictures here` : "Finding the pictures of this place…"}
          {latest.length ? ` · newest Sentinel-2 ${latest[0].day}` : ""}{esriNow?.taken ? ` · Esri's current picture taken ${esriNow.taken}` : ""}
          {[takenText(a), takenText(b)].some(Boolean) ? " · more" : ""}</summary>
        {dates ? <>{linzCount ? `${linzCount} LINZ surveys (${[...new Set(dates.linz.map((x) => x.year_to))].filter(Boolean).slice(-1)[0]} to ${dates.linz[0].year_to})` : dates.nz ? "No LINZ surveys listed here" : "Outside New Zealand, so no LINZ photos"}
          {wayback.length ? `, ${wayback.length} Esri versions where this spot changed` : ""}, {dates.eox.length} Sentinel-2 years
          {list.some((x) => x.kind === "aerial") ? `, ${list.filter((x) => x.kind === "aerial").length} national aerial photos (${[...new Set((dates.aerials ?? []).map((a) => a.country))].concat(naip.length ? ["USA (NAIP)"] : []).join(", ")})` : ""}
          {dates.maxar?.length ? `, ${dates.maxar.length} Maxar, Planet or ICEYE pictures` : ""}.
          {(dates.aerials ?? []).filter((a) => a.note).slice(0, 1).map((a) => ` ${a.country}: ${a.note}.`)}
          {dates.maxar_list?.state === "running" && " Reading Maxar's list of pictures for the first time (a minute or two)…"}
          {dates.maxar_list?.error && ` ${dates.maxar_list.error}`}</> : null}
        {naipNote && <> {naipNote}</>}
        {wbNote && <> {wbNote}</>}
        {latest.length ? "" : latestNote ? ` ${latestNote}` : ""}
        {[takenText(a), takenText(b)].filter(Boolean).map((t) => ` ${t}`).join("")}
      </details>
      {dates?.linz_list.state === "running" && <p className="small muted" style={{ margin: 0 }}>Reading LINZ&apos;s list of surveys for the first time (about half a minute)…</p>}
      {dates?.linz_list.error && <p className="small warn-text" style={{ margin: 0 }}>{dates.linz_list.error}</p>}
      {dates?.nz && !dates.linz_key && (
        <p className="small warn-text">LINZ&apos;s aerial photos need a free key: add LINZ_BASEMAPS_API_KEY under <Link href="/data">Data status</Link> &gt; Keys you can add. Until then the LINZ pictures stay blank.</p>)}
      {err && <p className="small warn-text">{err}</p>}
      {showStrip && <PictureStrip list={list} pick={pick} onPick={(i, id) => { userPicked.current = true; setPick((p) => (i === 0 ? [id, p?.[1] ?? ""] : [p?.[0] ?? "", id])); }} />}
      <div ref={wrap} style={{ position: "relative", height: full ? "calc(100vh - 120px)" : size === "tall" ? "calc(100vh - 90px)" : 560, minHeight: 360,
        borderRadius: 6, overflow: "hidden", background: "#20262c" }}>
        <div ref={elA} style={aStyle} />
        <div ref={elB} style={bStyle} />
        {mode === "slider" && (
          <div onPointerDown={drag} role="slider" aria-label="Before and after" aria-valuenow={Math.round(pos)} aria-valuemin={0} aria-valuemax={100} tabIndex={0}
            onKeyDown={(e) => { if (e.key === "ArrowLeft") setPos((p) => Math.max(0, p - 5)); if (e.key === "ArrowRight") setPos((p) => Math.min(100, p + 5)); }}
            style={{ position: "absolute", top: 0, bottom: 0, left: `calc(${pos}% - 14px)`, width: 28, zIndex: 3, cursor: "ew-resize", display: "flex", justifyContent: "center" }}>
            <div style={{ width: 3, background: "#fff", boxShadow: "0 0 4px rgba(0,0,0,.6)" }} />
            <div style={{ position: "absolute", top: "50%", width: 28, height: 28, marginTop: -14, borderRadius: 14, background: "#fff", boxShadow: "0 0 4px rgba(0,0,0,.5)",
              display: "flex", alignItems: "center", justifyContent: "center", fontSize: 13 }}>⇔</div>
          </div>)}
        <span style={{ position: "absolute", left: 8, top: 8, zIndex: 4, background: "rgba(0,0,0,.6)", color: "#fff", padding: "2px 6px", borderRadius: 4, fontSize: 12 }}>
          Before: {a?.label.split(" · ")[0] ?? "…"}</span>
        <span style={{ position: "absolute", right: side ? 8 : 48, top: 8, zIndex: 4, background: "rgba(0,0,0,.6)", color: "#fff", padding: "2px 6px", borderRadius: 4, fontSize: 12 }}>
          After: {b?.label.split(" · ")[0] ?? "…"}</span>
        {[a, b].some((x) => x?.minzoom && centre.zoom < x.minzoom) && (
          <span style={{ position: "absolute", left: "50%", top: 40, transform: "translateX(-50%)", zIndex: 4, background: "rgba(0,0,0,.65)", color: "#fff", padding: "3px 8px", borderRadius: 4, fontSize: 12 }}>
            Zoom in to see this picture (it covers only a few km)</span>)}
      </div>
      <div className="chips-row small" style={{ marginTop: 8 }}>
        <button disabled={!a || !b || s.ai_enabled === false || (a.kind === "event") !== (b.kind === "event")}
          title={a && b && (a.kind === "event") !== (b.kind === "event") ? "Pick two pictures from the same group (both round the event, or both from the archive) to ask about them" : undefined}
          onClick={() => {
            if (!a || !b) return;
            const z = Math.min(19, Math.round(centre.zoom) + 1);
            if (a.kind === "event" && onAsk) onAsk(centre.lon, centre.lat, z, a, b);
            else void askWhatChanged(centre.lon, centre.lat, z, a, b, model);
          }}>
          What changed? Ask AI</button>
        <label><input type="checkbox" checked={change} onChange={(e) => setChange(e.target.checked)} /> Land change layer on top</label>
        {change && cs && <span className="small muted">
          {changeYears?.[0]} to {changeYears?.[1]}: {cs.now.working > 0 ? `working out ${cs.now.working} square${cs.now.working === 1 ? "" : "s"}…` : "nothing being worked out"}
          {" "}· {cs.squares.toLocaleString()} kept
          {cs.now.failed > 0 && <span className="warn-text"> · {cs.now.failed} could not be had{cs.now.last_error ? ` (${cs.now.last_error})` : ""}</span>}
          {" "}(<Link href="/spotting?tab=change">where</Link>)</span>}
        <button className="link small" onClick={() => { const bb = viewBox(); if (bb) onTimelapse(bb, `Near ${centre.lat.toFixed(2)}, ${centre.lon.toFixed(2)}`); }}>Timelapse here</button>
        {a && b && a.kind !== "event" && b.kind !== "event" && <a className="small" href={pairDownload(centre.lon, centre.lat, Math.min(19, Math.round(centre.zoom) + 1), a, b)}>Save both pictures</a>}
      </div>
      {!full && <p className="caption">Type a place in the search box and press Enter: the app&apos;s own list of cities is searched first, then OpenStreetMap
        (only the words you type are sent), which knows suburbs, small towns and streets; or type a latitude and longitude. Large makes the pictures as tall as the window;
        Full screen fills the screen with them (Esc to come back). Drag the map to move both pictures; drag the white handle to wipe between them. LINZ&apos;s photos go back to the 1930s in places
        (black and white before the 1980s) and down to 5-7.5 cm in cities. Elsewhere the national aerial photos of the Netherlands, France, Switzerland,
        Austria, Spain and the USA (NAIP every two or three years) are listed where they cover the place, and Maxar&apos;s very sharp pictures
        released for big disasters (Maxar Open Data, now called Vantor, checked daily for new releases) wherever they have some, Planet&apos;s disaster pictures (about 50 cm to 4 m), and ICEYE&apos;s open
        radar pictures (grey; radar sees through cloud and at night). Esri&apos;s pictures are shown straight from Esri for looking only: What changed? and
        Save both pictures use the nearest LINZ survey (New Zealand) or Sentinel-2 year instead, and say so. Dates are the year of the survey or version;
        an Esri version can hold a picture taken earlier. The land change layer is Esri&apos;s 10 m land cover change between the two years (2017 to 2025 only).</p>}
    </div>
  );
}
