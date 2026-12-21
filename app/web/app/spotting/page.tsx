"use client";

import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import AskButton from "@/components/AskButton";
import CountryChoice from "@/components/CountryChoice";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark, RasterTiles } from "@/components/WorldMap";
import { SwipeOver, useMapSync } from "@/components/SwipeMaps";
import { PICTURE_OPACITY } from "@/components/LayersPanel";
import { logHistory } from "@/lib/history";
import { saveSettings, useSettings } from "@/lib/settings";
import {
  askHere, CHANGE_LEGEND, changeLayer, changeStatus, type ChangeStatus, createScan, deleteScan, estimateScan, type Found, foundPicture, markFound, scanAction,
  scanFound, type Scan, type ScanReq, scans as listScans, spotTerms, type SpotTerms, startSummary, type Summary, type SummaryJob,
  summaries, type SummaryReq, summaryKey, visionModels, type VisionModels, WATER_LEGEND, WATER_LOOKS, waterLookTiles, waterTiles, type WaterLook, type HitRate, scanTowns, type TownCount,
} from "@/lib/spotting";
import ThenNow from "@/components/ThenNow";
import SatelliteHome from "@/components/SatelliteHome";
import DarkShipsTab from "@/components/DarkShipsTab";
import EventsTab from "@/components/EventsTab";
import FieldWatchTab from "@/components/FieldWatchTab";
import MyZonesTab from "@/components/MyZonesTab";
import LidarTab from "@/components/LidarTab";
import ProjectsTab from "@/components/ProjectsTab";
import ShipyardsTab from "@/components/ShipyardsTab";
import RegionsTab from "@/components/RegionsTab";
import LandWatchTab from "@/components/LandWatchTab";
import MeetingsTab from "@/components/MeetingsTab";
import FlaresMinesTab from "@/components/FlaresMinesTab";
import NightLightsTab from "@/components/NightLightsTab";
import TimelapseView from "@/components/TimelapseView";
import { placeDates, type Survey } from "@/lib/thennow";

// Satellite (was Spotting): What changed? first, the watches' finds by the question you came with,
// then the tools: compare two dates, change maps, events and ships, your local AI, things you watch.

type Tab = "home" | "thennow" | "timelapse" | "change" | "water" | "ask" | "scans" | "darkships" | "events" | "land" | "fields" | "regions" | "meetings" | "lights" | "extract" | "zones" | "projects" | "shipyards" | "lidar";
const TABS: [Tab, string][] = [["home", "What changed?"], ["thennow", "Then and now"], ["timelapse", "Timelapse"], ["change", "Land cover changes"], ["water", "Water gained and lost"],
  ["ask", "Ask the picture"], ["scans", "Area scans"], ["darkships", "Dark ships"], ["events", "Disasters and events"], ["meetings", "Meetings and fishing"], ["land", "New buildings and bare ground"], ["zones", "My zones"], ["lidar", "Laser surveys (NZ)"], ["projects", "Projects being built"], ["shipyards", "Shipyards"], ["fields", "My fields"],
  ["regions", "Farming regions and checks"], ["lights", "Night lights"], ["extract", "Flares and mines"]];
const NZ_SCAN_PLACES: Record<string, number[]> = {
  "Christchurch": [172.50, -43.62, 172.78, -43.42], "Rolleston and Lincoln": [172.33, -43.66, 172.50, -43.57], "Hamilton": [175.20, -37.84, 175.36, -37.71],
  "Tauranga": [176.05, -37.76, 176.35, -37.60], "Wellington": [174.70, -41.35, 174.95, -41.10], "Queenstown": [168.60, -45.06, 168.78, -44.97],
  "Dunedin": [170.42, -45.92, 170.56, -45.84], "Auckland": [174.60, -37.05, 174.95, -36.75],
};
// The tabs in groups by what you want to do, so the page has one way in (What changed?) and a few tools.
const GROUPS: { id: string; label: string; tabs: Tab[]; hint: string }[] = [
  { id: "home", label: "What changed?", tabs: ["home"], hint: "The watches' finds near places you watch, in the news, or for a commodity" },
  { id: "dates", label: "Compare two dates", tabs: ["thennow", "timelapse"], hint: "Then and now pictures, and a film of every year since 1984" },
  { id: "maps", label: "Change maps", tabs: ["change", "water", "land"], hint: "Land, water and buildings that changed, worked out from the yearly maps" },
  { id: "news", label: "Events and ships", tabs: ["events", "darkships", "meetings"], hint: "Disasters with what is inside them, possible dark ships, ships meeting at sea and fishing" },
  { id: "ai", label: "Ask your local AI", tabs: ["ask", "scans"], hint: "Ask about one picture, or scan an area square by square" },
  { id: "watch", label: "Things I watch", tabs: ["zones", "lidar", "projects", "shipyards", "fields", "regions", "lights", "extract"], hint: "Your zones, New Zealand's laser surveys, projects being built and fields, the farming regions, night lights, gas flares and mines, and how loud each watch is" },
];
const groupOf = (t: Tab) => GROUPS.find((g) => g.tabs.includes(t)) ?? GROUPS[0];
const INTRO: Record<Tab, string> = {
  home: "Things that changed lately near the places you care about, seen in satellite pictures or in ship tracking. Each one is a possibility to check, not a fact: its card shows what to look at and asks one question you can answer by looking.",
  thennow: "Two pictures of the same place from different years, wiped with a slider, side by side or flicking between them. In New Zealand every LINZ aerial survey of the spot is offered, back to the 1930s in places; everywhere, Esri's archive of versions since 2014 (for looking only) and Sentinel-2 at 10 m each year since 2016. What changed? gives both pictures to your local AI.",
  timelapse: "One Landsat picture a year since 1984 for a box you choose, played as a film, with the water, green land and built-up or bare land measured from the same pictures each year. Made once on this PC and kept.",
  change: "Land whose cover changed between two years, read pixel by pixel from the land cover maps (Esri 10 m every year since 2017, or ESA 300 m since 1992). A change only counts if it already held the year before the last year, and specks of a pixel or two are dropped, because the yearly maps flicker. Map layer 8 shows the same.",
  water: "Water that appeared or disappeared between 1984-1999 and 2000-2021, from every Landsat picture (EC Joint Research Centre, Global Surface Water, 30 m). Blue is water gained, red is water lost, orange and yellow are lakes that became seasonal or all-year. Map layer 9 shows the same.",
  ask: "Right-click any place on any map in the app (or this one) and pick \"What is here?\". Your local AI gets the satellite picture, what the land cover map says is there, and the app's own places nearby, so it can name what it sees rather than guess.",
  scans: "Your local AI looks at an area square by square (about 4-5 km each) for the things you tick, or checks the map's own places (power plants, airports …) against the picture. Scans run in the background, one at a time, only when you start them, and can be paused. What they report is map layer 0, Spotted by AI; mark each find right or wrong and the hit rates show how far to trust it.",
  darkships: "Possible dark ships: boats seen on Sentinel-1 radar (Global Fishing Watch's detections) that no ship's position report explains, and ships whose reports stopped at sea for hours while ships around them were still heard. These are possibilities, not findings: a spot can be a small boat that never needs to report, an oil rig or a false echo, and a silence can be a gap in receiver cover. Each has a confidence and the reasons for it. Map layers Ë and Ì show the same.",
  events: "Disasters and other big events from Copernicus Emergency Management (with their mapped damage, flood and burnt areas) and GDACS, with satellite pictures from before and after: Sentinel-2, Sentinel-1 radar (sees through cloud), NASA's daily picture and night lights (power cuts show as lights going out). What is inside counts the people, ports, plants, crops and animals the app holds in the event's area and the commodities it bears on. UNOSAT and Maxar Open Data are linked where they cover the event. What changed? gives both pictures to your local AI. Map layers Í (events) and Î (possible oil slicks) show the same.",
  land: "Possible new buildings, buildings gone and new bare ground (mines, quarries, building sites) in an area of up to about 30 km across, worked out from Esri's yearly 10 m land cover maps since 2017, with built-up land each year. Each change says when it first held, how long it has held, its size and how sure to be; check it in the Then and now pictures and mark it. In New Zealand, buildings in LINZ's outlines are counted per district too. Map layers Ï, Ò (forest loss alerts), Ó (tree cover lost) and Ô (solar farms and wind turbines) go with it.",
  regions: "Twelve sample fields in each farming region (eight in New Zealand, four overseas) rolled into one line, greener or browner than usual for the date, each checked against rain and soil moisture; built-up land in New Zealand growth areas against homes consented; and how loud each watch is, set by your ✓ and ✗ checks. Where the satellite and the official figures differ, the Briefing's Worth a look card shows it.",
  meetings: "Ships meeting at sea and ships waiting about, from Global Fishing Watch's encounters and loitering events (worked out from ships' position reports, so ships that send none are missing; see Dark ships for those), round New Zealand, places you watch and the spots where oil and catch are most often moved ship to ship. Below, hours of fishing in a country's sea zone by the boats' flags, month by month. Read twice a day while the app runs; meetings near you reach What changed?.",
  lights: "Light at night from NASA's Black Marble (VIIRS, 500 m squares): New Zealand's main cities and your places each month against the same month a year before, with moonlight and snow removed, and the areas of recent disasters night by night, clear nights only. Lights follow people and work, so a place much brighter or darker is worth a look; a disaster's lights going out is a power cut or people gone. Needs a free NASA Earthdata token.",
  extract: "Gas flares and mines seen from space. Flaring by country and at every big flare comes from the World Bank's Global Gas Flaring Tracker (VIIRS, yearly); whether each big flare is burning now comes from NASA FIRMS hot spots, read once a day. Mine activity reads the bare ground in and around the biggest mines, New Zealand's and those in your places, from Esri's yearly 10 m land cover since 2017, and says which are growing or shrinking. Map layers Ø (gas flares) and Ù (mines) show the same.",
  shipyards: "The world's big shipyards (typed in by hand) and every OpenStreetMap shipyard of 50 ha or more (any size in New Zealand and Australia), each checked every month from the newest Sentinel-1 radar picture, which sees through cloud. Steel hulls on calm water shine bright, so the check counts the hulls afloat at the yard's quays and compares them with the check before: a new one is a possible launch (or a ship come in), one gone a possible delivery (or a ship gone out). Mark each Looks right or Wrong. New ships whose first signal came from inside a yard are listed too.",
  projects: "Big projects being built (power stations, mines, factories, motorways, bridges, tunnels, new suburbs, tall towers, stadiums and more) are taken a few at a time from the project lists (Global Energy Monitor, EIA-860M, the UK's REPD, Te Waihanga's pipeline, Wikidata and OpenStreetMap), New Zealand first and then the biggest, and each is checked every month from the clearest Sentinel-2 picture. The bare-or-built share and Esri's yearly land cover move it up the stage ladder (listed, ground broken, spreading, structures up, settling, lights on). The start picture is the sharpest from before work began; the end picture the sharpest after it looks finished. A finished project gets a review period and is then kept as history with no more checks.",
  zones: "Draw zones round places you care about (a box, a free shape, a circle, an outline the map shows, or a KML/GeoJSON file) and each is checked on its own timetable from the clearest new Sentinel-2 picture: green, water and bare-or-built shares against the last check and the same weeks of three past years, changed patches of 1 ha or more with how sure and why, and finds inside (fires, floods, quakes, new LINZ aerial surveys). Every check keeps its pictures and a report you can open or print.",
  lidar: "New Zealand's laser (LiDAR) surveys from LINZ, mostly paid for by councils: each is a 1 m map of the bare ground and of the top of everything on it. From them the app works out tree height and canopy, scrub, hedges, likely buildings and roofs, steepness, low ground near the sea and shaded ground that shows old earthworks; and between one survey and the next, trees cut and grown, possible slips, digging, fill and river gravel, and new buildings. Your zones in New Zealand get this on their own card; here is everything available, the main cities ready-made, and a button to watch any surveyed place.",
  fields: "Add fields (click the middle of one on the map) and the app reads how green each is in every clear Sentinel-2 picture, this year against the same weeks of the three years before, and flags fields that look bare, greener than usual, or suddenly cut or harvested. Read again every few days while the app runs. Map layer Ð shows your fields.",
};
const ha = (v: number) => (v >= 1e5 ? `${Math.round(v / 100).toLocaleString()} km²` : `${Math.round(v).toLocaleString()} ha`);
const mins = (n: number) => (n < 90 ? `${Math.max(1, Math.round(n))} min` : `${(n / 60).toFixed(n < 600 ? 1 : 0)} hours`);
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");

function useMapBox() {
  const map = useRef<maplibregl.Map | null>(null);
  const bbox = (): number[] | null => {
    const m = map.current;
    if (!m) return null;
    const b = m.getBounds();
    const w = Math.max(-180, b.getWest()), e = Math.min(180, b.getEast());
    return [w, Math.max(-85, b.getSouth()), e, Math.min(85, b.getNorth())].map((v) => Math.round(v * 1000) / 1000);
  };
  const fly = (lon: number, lat: number, zoom = 11) => map.current?.flyTo({ center: [lon, lat], zoom });
  return { map, bbox, fly };
}

// ----------------------------------------------------------------------------- area summaries (land and water)
function AreaSummary({ kind, req, bbox, fly, labels, onSpots, onResult }: {
  kind: "land" | "water"; req: Omit<SummaryReq, "entity" | "bbox" | "kind" | "detail">; bbox: () => number[] | null;
  fly: (lon: number, lat: number) => void; labels: Record<string, [string, string]>; onSpots: (m: MapMark[]) => void;
  onResult?: (s: Summary | null) => void; // the summary shown, for the map's key
}) {
  const [area, setArea] = useState<"country" | "view">("country");
  const [country, setCountry] = useState("NZL");
  const [detail, setDetail] = useState<"quick" | "fine">("quick");
  const [job, setJob] = useState<SummaryJob | null>(null);
  const [saved, setSaved] = useState<Record<string, Summary>>({});
  const [err, setErr] = useState<string | null>(null);
  const [lastKey, setLastKey] = useState<string | null>(null);
  const load = () => summaries().then((d) => { setJob(d.job); setSaved(d.saved); }).catch((e) => setErr(errText(e)));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (job?.state !== "running") return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [job?.state]);
  const full: SummaryReq = { kind, ...req, detail, entity: area === "country" ? country : null, bbox: area === "view" ? bbox() : null };
  const key = lastKey ?? summaryKey({ ...full, bbox: null, entity: country });
  const res = saved[key] ?? Object.values(saved).filter((s) => s.kind === kind && (kind === "water" || (s.src === req.src && s.from === req.from && s.to === req.to)))
    .sort((a, b) => b.worked_out.localeCompare(a.worked_out))[0];
  useEffect(() => {
    onSpots((res?.hot_spots ?? []).map((h, i) => ({ key: `hot:${i}`, lng: h.lon, lat: h.lat, color: labels[h.main]?.[1] ?? "#862e9c", hollow: true, r: 7,
      label: `<b>${labels[h.main]?.[0] ?? h.main}</b><br/>${ha(h.ha)} changed in this square`, text: i < 5 ? String(i + 1) : undefined })));
    onResult?.(res ?? null);
  }, [res?.worked_out]); // eslint-disable-line react-hooks/exhaustive-deps
  const start = async () => {
    setErr(null);
    if (area === "view" && !full.bbox) { setErr("The map isn't ready yet."); return; }
    try {
      const d = await startSummary(full);
      setJob(d.job);
      setLastKey(d.job.key ?? null);
    } catch (e) { setErr(errText(e)); }
  };
  const total = res ? Object.entries(res.ha).filter(([k]) => kind === "land" || ["2", "3", "5", "6", "7", "8"].includes(k)).reduce((a, [, v]) => a + v, 0) : 0;
  return (
    <div className="card">
      <h3>How much, where</h3>
      <div className="chips-row small">
        <button className={area === "country" ? "on" : ""} onClick={() => setArea("country")}>A country</button>
        <button className={area === "view" ? "on" : ""} onClick={() => setArea("view")}>The area in view</button>
        {area === "country" && <CountryChoice value={country} onChange={setCountry} />}
        <span className="muted"> · Detail</span>
        <button className={detail === "quick" ? "on" : ""} onClick={() => setDetail("quick")} title="About 150 map squares: a minute or two">Quick</button>
        <button className={detail === "fine" ? "on" : ""} onClick={() => setDetail("fine")} title="About 1,500 map squares: closer to the real pixels, 10-20 minutes">Fine</button>
        <button onClick={start} disabled={job?.state === "running"}>Work it out</button>
      </div>
      {job?.state === "running" && <p className="small">{job.step} <span className="progress"><span style={{ width: `${job.total ? (job.done ?? 0) / job.total * 100 : 3}%` }} /></span></p>}
      {job?.state === "error" && <p className="small error">{job.error}</p>}
      {err && <p className="small error">{err}</p>}
      {res ? (
        <>
          <p className="small muted">{res.name}{kind === "land" ? `, ${res.from} to ${res.to}` : ""}: read from {res.read.toLocaleString()} map squares at about {res.pixel_m.toLocaleString()} m a pixel
            {res.missing ? ` (${res.missing} could not be had)` : ""}, worked out {res.worked_out.slice(0, 10)}. Coarser than the map, so treat the totals as estimates.</p>
          <table className="summary-table small">
            <thead><tr><th>{kind === "land" ? "Kind of change" : "Water"}</th><th style={{ textAlign: "right" }}>Area</th></tr></thead>
            <tbody>{Object.entries(res.ha).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]).map(([k, v]) => (
              <tr key={k}><td><i className="lp-swatch" style={{ background: labels[k]?.[1], display: "inline-block", width: 10, height: 10, marginRight: 6 }} />{labels[k]?.[0] ?? k}</td>
                <td style={{ textAlign: "right" }}>{ha(v)}</td></tr>))}
              {kind === "land" && <tr><td><b>All changes</b></td><td style={{ textAlign: "right" }}><b>{ha(total)}</b></td></tr>}
            </tbody>
          </table>
          {res.hot_spots.length > 0 && <>
            <h4>Squares with the most change</h4>
            <ol className="small">{res.hot_spots.slice(0, 12).map((h, i) => (
              <li key={i}><button className="link" onClick={() => fly(h.lon, h.lat)}>{h.lat.toFixed(3)}, {h.lon.toFixed(3)}</button>: {ha(h.ha)}, mostly {labels[h.main]?.[0] ?? h.main}
                {" "}<button className="link small" onClick={() => void askHere(h.lon, h.lat, 13, `This square changed between ${kind === "land" ? `${res.from} and ${res.to}` : "the 1980s and 2021"}: mostly "${labels[h.main]?.[0] ?? h.main}". What can you see in the picture that fits that, and what might have caused it?`)}>Ask AI</button></li>))}</ol>
          </>}
        </>
      ) : <p className="small muted">Pick a country or the area in view and press Work it out. It runs in the background; you can leave the page.</p>}
    </div>
  );
}

// ----------------------------------------------------------------------------- two maps compared
// The land cover maps' own colours: Esri's (as drawn since late 2026) and ESA CCI's main groups.
const COVER_KEY: Record<string, [string, string][]> = {
  lc10: [["water", "#1a5bab"], ["trees", "#358221"], ["flooded plants", "#87d19e"], ["crops", "#ffdb5c"], ["built", "#ed022a"], ["bare", "#ede9e4"],
    ["snow and ice", "#f2faff"], ["rangeland", "#efcfa8"]],
  lcyears: [["crops", "#ffff64"], ["trees", "#00a000"], ["shrubs", "#966400"], ["grass", "#ffb432"], ["built", "#c31400"], ["bare", "#fff5d7"], ["water", "#0046c8"],
    ["snow and ice", "#ffffff"]],
};
type MapPick = { id: string; label: string; raster: RasterTiles };
type CompareMode = "one" | "swipe" | "side";
type MapBase = Omit<React.ComponentProps<typeof WorldMap>, "raster" | "onMap">;

// One map, or two of the same place (swipe with a handle, or side by side) moving together.
function CompareMaps({ picks, a, b, setA, setB, mode, setMode, base, onMain }: {
  picks: MapPick[]; a: string; b: string; setA: (id: string) => void; setB: (id: string) => void;
  mode: CompareMode; setMode: (m: CompareMode) => void; base: MapBase; onMain: (m: maplibregl.Map | null) => void;
}) {
  const [host, setHost] = useState<maplibregl.Map | null>(null);
  const [other, setOther] = useState<maplibregl.Map | null>(null);
  const [pos, setPos] = useState(50);
  const pa = picks.find((p) => p.id === a) ?? picks[0];
  const pb = picks.find((p) => p.id === b) ?? picks[1] ?? picks[0];
  useMapSync(mode !== "one" ? host : null, mode !== "one" ? other : null);
  // Switching between one map and side by side makes a new map: it starts where the last one was.
  const was = useRef<{ center: maplibregl.LngLatLike; zoom: number } | null>(null);
  useEffect(() => {
    if (!host) return;
    if (was.current) host.jumpTo(was.current);
    const keep = () => { try { was.current = { center: host.getCenter(), zoom: host.getZoom() }; } catch { /* the map is gone */ } };
    host.on("moveend", keep);
    return () => { keep(); host.off("moveend", keep); };
  }, [host]);
  const main = (m: maplibregl.Map | null) => { onMain(m); setHost(m); };
  const second = <WorldMap {...base} marks={[]} areas={null} legend={[]} raster={pb.raster} onMap={setOther} />;
  const choose = (v: string, set: (id: string) => void, label: string) => (
    <select value={v} onChange={(e) => set(e.target.value)} aria-label={label}>{picks.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}</select>);
  return (
    <>
      <div className="chips-row small" style={{ marginTop: 6 }}>
        <span className="seg" role="group" aria-label="One map or two">
          {([["one", "One map"], ["swipe", "Swipe"], ["side", "Side by side"]] as const).map(([v, t]) => (
            <button key={v} className={mode === v ? "on" : ""} aria-pressed={mode === v} onClick={() => setMode(v)}>{t}</button>))}
        </span>
        <label>{mode === "one" ? "Show" : "Left"} {choose(pa.id, setA, mode === "one" ? "Map shown" : "Left map")}</label>
        {mode !== "one" && <label>Right {choose(pb.id, setB, "Right map")}</label>}
        {mode !== "one" && pa.id === pb.id && <span className="warn-text">Pick two different maps to compare.</span>}
      </div>
      {mode === "side" ? (
        <div className="spot-side">
          <div className="map-box" style={{ position: "relative" }}><WorldMap {...base} raster={pa.raster} onMap={main} />
            <span className="swipe-tag" style={{ left: 8 }}>{pa.label}</span></div>
          <div className="map-box" style={{ position: "relative" }}>{second}<span className="swipe-tag" style={{ left: 8 }}>{pb.label}</span></div>
        </div>
      ) : (
        <div className="map-box"><WorldMap {...base} raster={pa.raster} onMap={main} /></div>
      )}
      {mode === "swipe" && <SwipeOver host={host} pos={pos} setPos={setPos} left={pa.label} right={pb.label}>{second}</SwipeOver>}
    </>
  );
}

function ChangeTab({ terms }: { terms: SpotTerms | null }) {
  const s = useSettings();
  const lc = changeLayer(s);
  const { map, bbox, fly } = useMapBox();
  const [kinds, setKinds] = useState<string[]>([]);
  const [spots, setSpots] = useState<MapMark[]>([]);
  const changes = terms?.changes ?? CHANGE_LEGEND.map(([label, colour], i) => ({ id: String(i), label, colour, hint: "" }));
  const range = lc.src === "lcyears" ? [1992, 2020] : [2017, 2025];
  const years = Array.from({ length: range[1] - range[0] + 1 }, (_, i) => range[0] + i);
  const fade = s.map_layer_opacity?.["8"] ?? PICTURE_OPACITY["8"];
  const raster = useMemo(() => ({ tiles: kinds.length ? `${lc.tiles}&kinds=${kinds.join(",")}` : lc.tiles, attribution: lc.attribution, maxzoom: lc.maxzoom, over: true, opacity: fade }),
    [lc.tiles, kinds, fade]); // eslint-disable-line react-hooks/exhaustive-deps
  const labels = Object.fromEntries(changes.map((c) => [c.id, [c.label, c.colour] as [string, string]]));
  // Swipe or side by side: the land change against the land cover maps it was worked out from.
  const [mode, setMode] = useState<CompareMode>("one");
  const [pa, setPa] = useState("change");
  const [pb, setPb] = useState("to");
  const cover = (y: number): RasterTiles => ({ tiles: `${typeof location !== "undefined" ? location.origin : ""}/api/v1/tiles/${lc.src}/{z}/{x}/{y}?t=${y}`,
    attribution: lc.attribution, maxzoom: lc.src === "lcyears" ? 9 : 14, over: true, opacity: fade });
  const picks: MapPick[] = [
    { id: "change", label: `Land change ${lc.from}-${lc.to}`, raster },
    { id: "from", label: `Land cover ${lc.from}`, raster: cover(lc.from) },
    { id: "to", label: `Land cover ${lc.to}`, raster: cover(lc.to) },
  ];
  const [status, setStatus] = useState<ChangeStatus | null>(null);
  const [showDone, setShowDone] = useState(true);
  useEffect(() => {
    let live = true;
    const read = () => changeStatus(lc.src, lc.from, lc.to).then((st) => { if (live) setStatus(st); }).catch(() => {});
    void read();
    const t = setInterval(() => { if (document.visibilityState === "visible") void read(); }, 5000);
    return () => { live = false; clearInterval(t); };
  }, [lc.src, lc.from, lc.to]);
  const doneAreas = useMemo(() => {
    if (!status || !showDone || !status.boxes.length) return null;
    return {
      key: `done-${status.src}-${status.from}-${status.to}-${status.squares}`,
      data: { type: "FeatureCollection" as const, features: status.boxes.map((b) => ({
        type: "Feature" as const,
        properties: { color: "#1c7ed6", opacity: 0.1, label: `Land change worked out here: ${b.squares.toLocaleString()} square${b.squares === 1 ? "" : "s"}, down to zoom ${b.closest}` },
        geometry: { type: "Polygon" as const, coordinates: [[[b.west, b.south], [b.east, b.south], [b.east, b.north], [b.west, b.north], [b.west, b.south]]] },
      })) },
    };
  }, [status, showDone]);
  return (
    <>
      <div className="card">
        <div className="chips-row small">
          <select value={lc.src} onChange={(e) => {
            const src = e.target.value as "lc10" | "lcyears";
            void saveSettings(src === "lcyears" ? { spot_change_source: src, spot_change_from: 1992, spot_change_to: 2020 } : { spot_change_source: src, spot_change_from: 2017, spot_change_to: 2025 });
          }} aria-label="Land cover maps">
            <option value="lc10">Esri 10 m (2017-2025)</option><option value="lcyears">ESA 300 m (1992-2020)</option>
          </select>
          From <select value={lc.from} onChange={(e) => void saveSettings({ spot_change_from: +e.target.value })} aria-label="First year">
            {years.slice(0, -1).map((y) => <option key={y}>{y}</option>)}</select>
          to <select value={lc.to} onChange={(e) => void saveSettings({ spot_change_to: +e.target.value })} aria-label="Last year">
            {years.filter((y) => y > lc.from).map((y) => <option key={y}>{y}</option>)}</select>
          <span className="muted"> · Show</span>
          {changes.map((c) => (
            <span key={c.id} className={`chip kind${kinds.length && !kinds.includes(c.id) ? " off" : ""}`} title={c.hint} role="button" tabIndex={0}
              onClick={() => setKinds((k) => (k.includes(c.id) ? k.filter((x) => x !== c.id) : [...k, c.id]))}>
              <i style={{ background: c.colour }} /> {c.label}</span>))}
          {kinds.length > 0 && <button className="link small" onClick={() => setKinds([])}>All</button>}
        </div>
        <PictureControls letter="8" />
        <CompareMaps picks={picks} a={pa} b={pb} setA={setPa} setB={setPb} mode={mode} setMode={setMode} onMain={(m) => { map.current = m; }}
          base={{ fill: true, values: [], unit: "", decimals: 0, diverging: false, onPick: () => {}, hideScale: true, marks: spots, areas: doneAreas,
            look: s.spot_background === "satellite" ? "satellite" : null,
            legend: changes.filter((c) => !kinds.length || kinds.includes(c.id)).map((c) => ({ label: c.label, color: c.colour, shape: "dot" as "dot" | "outline" }))
              .concat(doneAreas ? [{ label: "Worked out so far", color: "#1c7ed6", shape: "outline" as const }] : [])
              .concat(mode !== "one" && (pa !== "change" || pb !== "change") ? COVER_KEY[lc.src].map(([label, color]) => ({ label: `Land cover: ${label}`, color, shape: "dot" as const })) : []) }} />
        <ChangeDone status={status} show={showDone} onShow={setShowDone} fly={(lo, la, z) => fly(lo, la, z)}
          onYears={(f, t) => void saveSettings({ spot_change_from: f, spot_change_to: t })} />
        <p className="caption">Zoom in to see it in detail: the 10 m maps show single fields and streets from about zoom 12. Each place is worked out the first time it is looked at
          (three years of pictures), then kept, so the first look at a new area is slow. Right-click a patch and pick &quot;What is here?&quot; to ask your local AI about it.
          Esri&apos;s maps are made by a computer model too, so some changes are its mistakes, often at field edges or between grass and crops.</p>
      </div>
      <AreaSummary kind="land" req={{ src: lc.src, from: lc.from, to: lc.to }} bbox={bbox} fly={(lo, la) => fly(lo, la)} labels={labels} onSpots={setSpots} />
    </>
  );
}

// What has been worked out and kept, so it is clear which places show at once and which are still to do.
function ChangeDone({ status, show, onShow, onYears, fly }: {
  status: ChangeStatus | null; show: boolean; onShow: (v: boolean) => void; onYears: (from: number, to: number) => void;
  fly: (lon: number, lat: number, zoom: number) => void;
}) {
  if (!status) return <p className="small muted">Checking what has been worked out so far…</p>;
  const n = status.now;
  const zooms = Object.entries(status.zooms);
  return (
    <div className="small" style={{ margin: "6px 0" }}>
      <b>Worked out so far, {status.from} to {status.to}:</b>{" "}
      {status.squares ? <>
        {status.squares.toLocaleString()} map square{status.squares === 1 ? "" : "s"} in {status.boxes.length.toLocaleString()} area{status.boxes.length === 1 ? "" : "s"}
        {zooms.length > 0 && <span className="muted"> ({zooms.map(([z, c]) => `zoom ${z}: ${c.toLocaleString()}`).join(", ")})</span>}.{" "}
        <label><input type="checkbox" checked={show} onChange={(e) => onShow(e.target.checked)} /> Show them on the map (pale blue)</label>
        <br /><span className="muted">Go to the most worked out:</span>{" "}
        {[...status.boxes].sort((p, q) => q.squares - p.squares).slice(0, 8).map((b, i) => {
          const lon = (b.west + b.east) / 2, lat = (b.south + b.north) / 2;
          return <button key={i} className="link small" style={{ marginRight: 8 }} onClick={() => fly(lon, lat, Math.min(13, b.closest))}
            title={`${b.squares} squares, down to zoom ${b.closest}`}>{Math.abs(lat).toFixed(2)}°{lat < 0 ? "S" : "N"} {Math.abs(lon).toFixed(2)}°{lon < 0 ? "W" : "E"} ({b.squares})</button>;
        })}
      </> : "nothing yet for these years. Places are worked out as you look at them, and kept."}
      <br />
      {n.working > 0 ? <span>Working out {n.working} square{n.working === 1 ? "" : "s"} now (each needs three years of Esri pictures, a few seconds).</span>
        : <span className="muted">Nothing being worked out right now.</span>}
      {n.made > 0 && <span className="muted"> {n.made.toLocaleString()} worked out since the app started.</span>}
      {n.failed > 0 && <span className="warn-text"> {n.failed.toLocaleString()} could not be worked out{n.last_error ? ` (last: ${n.last_error})` : ""}; they stay blank and are tried again next time you look.</span>}
      {status.other_years.length > 0 && <>
        <br /><span className="muted">Other years kept:</span>{" "}
        {status.other_years.map((o) => (
          <button key={`${o.from}-${o.to}`} className="link small" style={{ marginRight: 8 }} onClick={() => onYears(o.from, o.to)}>
            {o.from} to {o.to} ({o.squares.toLocaleString()})</button>))}
      </>}
    </div>
  );
}

// What is under the change colours (the main map's look, or satellite) and how solid the colours are.
// The opacity is shared with the same layer on the main map (8 land change, 9 water).
function PictureControls({ letter }: { letter: "8" | "9" }) {
  const s = useSettings();
  const mine = s.map_layer_opacity?.[letter];
  const v = mine ?? PICTURE_OPACITY[letter];
  const put = (x: number | null) => {
    const { [letter]: _old, ...rest } = s.map_layer_opacity ?? {};
    void saveSettings({ map_layer_opacity: x === null ? rest : { ...rest, [letter]: x } }).catch(() => undefined);
  };
  const sat = s.spot_background === "satellite";
  return (
    <div className="chips-row small" style={{ marginTop: 6 }}>
      <span className="muted">Under it</span>
      <span className="seg" role="group" aria-label="Under the colours">
        <button className={!sat ? "on" : ""} aria-pressed={!sat} onClick={() => void saveSettings({ spot_background: "map" })}
          title="The same background as the main map (Layers > Map look)">As the map</button>
        <button className={sat ? "on" : ""} aria-pressed={sat} onClick={() => void saveSettings({ spot_background: "satellite" })}>Satellite</button>
      </span>
      <span className="muted"> · How solid</span>
      <input type="range" min={0} max={1} step={0.05} value={v} aria-label="How solid the change colours are" onChange={(e) => put(Number(e.target.value))} />
      <span className="muted">{Math.round(v * 100)}%</span>
      {mine !== undefined && <button className="link small" onClick={() => put(null)}>Reset</button>}
    </div>
  );
}

const WATER_GROUPS: [string, string][] = [["gained", "Gained"], ["lost", "Lost"], ["changed", "Changed"], ["same", "Stayed"], ["brief", "Came and went"]];

function WaterTab({ terms }: { terms: SpotTerms | null }) {
  const s = useSettings();
  const { map, bbox, fly } = useMapBox();
  const [spots, setSpots] = useState<MapMark[]>([]);
  const [res, setRes] = useState<Summary | null>(null);
  const [mode, setMode] = useState<CompareMode>("one");
  const [a, setA] = useState("transitions");
  const [b, setB] = useState("occurrence");
  const [off, setOff] = useState<number[]>([]); // JRC classes ticked off in the key
  const show = s.spot_water_show ?? "changes";
  const fade = s.map_layer_opacity?.["9"] ?? PICTURE_OPACITY["9"];
  const attribution = terms?.water_attribution ?? "EC JRC / Google, Global Surface Water";
  const classes = terms?.water ?? [];
  const looks: WaterLook[] = terms?.water_looks ?? WATER_LOOKS;
  const offKey = off.join(",");
  const picks: MapPick[] = useMemo(() => {
    const on = off.length ? classes.map((w) => w.code).filter((c) => !off.includes(c)) : undefined;
    return [
      { id: "transitions", label: "What changed", raster: { tiles: waterTiles(show, on?.length ? on : off.length ? [0] : undefined), attribution, maxzoom: 13, over: true, opacity: fade } },
      ...looks.map((l) => ({ id: l.id, label: l.label, raster: { tiles: waterLookTiles(l.id), attribution, maxzoom: 13, over: true, opacity: fade } })),
    ];
  }, [show, offKey, attribution, fade, terms]); // eslint-disable-line react-hooks/exhaustive-deps
  const labels = Object.fromEntries(classes.map((w) => [String(w.code), [w.label, w.draw] as [string, string]]));
  const shown = mode === "one" ? [a] : [...new Set([a, b])];
  return (
    <>
      <div className="card">
        <div className="chips-row small">
          <button className={show === "changes" ? "on" : ""} onClick={() => void saveSettings({ spot_water_show: "changes" })}>Only changes</button>
          <button className={show === "all" ? "on" : ""} onClick={() => void saveSettings({ spot_water_show: "all" })}>Also water that stayed</button>
          <span className="muted"> · Try</span>
          {[["Aral Sea", 59.6, 45.2, 7], ["Lake Poopó", -67.0, -18.8, 9], ["Three Gorges", 110.3, 30.8, 8], ["Lake Pukaki", 170.17, -44.0, 10]].map(([n, lo, la, z]) => (
            <button key={n as string} className="link small" onClick={() => map.current?.flyTo({ center: [lo as number, la as number], zoom: z as number })}>{n as string}</button>))}
        </div>
        <PictureControls letter="9" />
        <div className="spot-compare">
          <div>
            <CompareMaps picks={picks} a={a} b={b} setA={setA} setB={setB} mode={mode} setMode={setMode} onMain={(m) => { map.current = m; }}
              base={{ fill: true, values: [], unit: "", decimals: 0, diverging: false, onPick: () => {}, hideScale: true, legend: [], marks: spots,
                look: s.spot_background === "satellite" ? "satellite" : null }} />
          </div>
          <div className="spot-key small" aria-label="Key">
            {shown.map((id) => {
              const side = mode === "one" ? "" : id === a ? " (left)" : " (right)";
              if (id === "transitions") {
                return (
                  <div key={id}>
                    <h4>What changed, 1984-99 against 2000-21{side}</h4>
                    {(classes.length ? WATER_GROUPS : []).map(([g, name]) => {
                      const rows = classes.filter((w) => w.group === g && (show === "all" || g !== "same"));
                      if (!rows.length) return null;
                      return (
                        <div key={g}>
                          <div className="grp">{name}</div>
                          {rows.map((w) => (
                            <label key={w.code}>
                              <input type="checkbox" checked={!off.includes(w.code)}
                                onChange={(e) => setOff((o) => (e.target.checked ? o.filter((c) => c !== w.code) : [...o, w.code]))} />
                              <i style={{ background: w.draw }} />{w.label}
                              {res?.ha[String(w.code)] ? <span className="ha">{ha(res.ha[String(w.code)])}</span> : null}
                            </label>))}
                        </div>
                      );
                    })}
                    {!classes.length && WATER_LEGEND.map(([l, c]) => <div key={l}><i style={{ background: c }} /> {l}</div>)}
                    {off.length > 0 && <button className="link small" onClick={() => setOff([])}>Show all kinds again</button>}
                    {res && <p className="muted" style={{ margin: "4px 0" }}>Areas: {res.name}, from How much, where below.</p>}
                  </div>
                );
              }
              const l = looks.find((x) => x.id === id);
              if (!l) return null;
              return (
                <div key={id}>
                  <h4>{l.label}{side}</h4>
                  <div className="spot-ramp" style={{ background: `linear-gradient(90deg, ${l.ramp.join(", ")})` }} />
                  <div className="muted" style={{ display: "flex", justifyContent: "space-between", gap: 6 }}>{l.ends.map((e) => <span key={e}>{e}</span>)}</div>
                  <p className="muted" style={{ margin: "4px 0" }}>{l.hint}.</p>
                </div>
              );
            })}
          </div>
        </div>
        <p className="caption">{attribution}. &quot;Seasonal&quot; means under water for part of the year. Changes
          over a few months (floods) are not here; What changed compares the two halves of 1984-2021. Swipe puts two of these maps over each other:
          drag the white handle.</p>
      </div>
      <AreaSummary kind="water" req={{}} bbox={bbox} fly={(lo, la) => fly(lo, la)} labels={labels} onSpots={setSpots} onResult={setRes} />
    </>
  );
}

function ModelsLine({ models }: { models: VisionModels | null }) {
  if (!models) return <p className="small muted">Checking your models…</p>;
  if (models.error) return <p className="small error">{models.error}</p>;
  return <p className="small">Your models that can see pictures: {models.models.map((m) => m.name).join(", ")}. Asking uses <b>{models.ask}</b>, scans use <b>{models.scan}</b>
    {" "}(change them in <Link href="/settings#spotting">Settings &gt; Satellite</Link>).</p>;
}

function AskTab({ models }: { models: VisionModels | null }) {
  const [where, setWhere] = useState("-43.53, 172.64");
  const [zoom, setZoom] = useState(15);
  const go = () => {
    const m = where.match(/(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)/);
    if (m) void askHere(+m[2], +m[1], zoom);
  };
  return (
    <>
      <div className="card">
        <ModelsLine models={models} />
        <div className="chips-row small">
          <label>Latitude, longitude <input value={where} onChange={(e) => setWhere(e.target.value)} style={{ width: 170 }} aria-label="Latitude, longitude" /></label>
          <select value={zoom} onChange={(e) => setZoom(+e.target.value)} aria-label="How close">
            <option value={15}>Close (about 2 km across)</option><option value={13}>Medium (about 8 km)</option><option value={11}>Wide (about 30 km)</option></select>
          <button onClick={go}>What is here?</button>
        </div>
        <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} /></div>
        <p className="caption">Right-click anywhere on this map (or any map in the app) for &quot;What is here?&quot;. The picture is the 2020 cloud-free Sentinel-2 mosaic at 10 m a pixel:
          fields, towns, mines, ports, airports and dams show; cars, small boats and most single houses do not. A model&apos;s answer is a second opinion, not a measurement.
          Answers are kept on the <Link href="/ai">AI notes</Link> page.</p>
      </div>
    </>
  );
}

// ----------------------------------------------------------------------------- area scans
function ScansTab({ terms, models }: { terms: SpotTerms | null; models: VisionModels | null }) {
  const params = useSearchParams();
  const { map, bbox, fly } = useMapBox();
  const [list, setList] = useState<{ running: string | null; scans: Scan[]; hit_rates: HitRate[] } | null>(null);
  const [mode, setMode] = useState<"scan" | "check">("scan");
  const [pic, setPic] = useState<"satellite" | "aerial">("satellite");
  const [place, setPlace] = useState("Christchurch");
  const [surveys, setSurveys] = useState<Survey[]>([]);
  const [layer, setLayer] = useState("aerial");
  const [before, setBefore] = useState("");
  const [aTags, setATags] = useState<string[]>([]);
  const [towns, setTowns] = useState<TownCount[]>([]);
  const [area, setArea] = useState<"country" | "view">("country");
  const [country, setCountry] = useState("NZL");
  const [tags, setTags] = useState<string[]>([]);
  const [layers, setLayers] = useState<string[]>(["power_plants", "airports"]);
  const [model, setModel] = useState("");
  const [est, setEst] = useState<{ count: number; minutes: number; note: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(params.get("scan"));
  const [found, setFound] = useState<Found[]>([]);
  const [filter, setFilter] = useState<"all" | "unmarked" | "yes" | "no">("all");
  const focus = params.get("item");
  const load = () => listScans().then(setList).catch((e) => setErr(errText(e)));
  useEffect(() => { load(); }, []);
  useEffect(() => { if (terms && !tags.length) setTags(terms.tags.map((t) => t.id)); }, [terms]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (terms && !aTags.length) setATags((terms.aerial_tags ?? []).filter((t) => t.ticked).map((t) => t.id)); }, [terms]); // eslint-disable-line react-hooks/exhaustive-deps
  // the LINZ surveys of the place (its centre), for "Photos" and "Compare with"
  useEffect(() => {
    if (pic !== "aerial") return;
    const b = area === "view" ? bbox() : NZ_SCAN_PLACES[place];
    if (!b) return;
    placeDates((b[0] + b[2]) / 2, (b[1] + b[3]) / 2).then((d) => {
      const sharp = d.linz.filter((x) => x.kind !== "satellite" && (x.gsd ?? 9) <= 0.5);
      setSurveys(sharp);
      setBefore((cur) => (sharp.some((x) => x.layer === cur) ? cur : sharp.find((x) => (x.year_to ?? 0) <= new Date().getFullYear() - 4)?.layer ?? ""));
    }).catch(() => setSurveys([]));
  }, [pic, place, area]); // eslint-disable-line react-hooks/exhaustive-deps
  const busy = list?.scans.some((s) => s.state === "running" || s.state === "queued");
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [busy]);
  const openScan = list?.scans.find((s) => s.id === open) ?? null;
  useEffect(() => {
    if (!open || openScan?.picture !== "aerial") { setTowns([]); return; }
    scanTowns(open).then(setTowns).catch(() => setTowns([]));
  }, [open, openScan?.found, openScan?.picture]);
  useEffect(() => {
    if (!open) { setFound([]); return; }
    scanFound(open).then(setFound).catch(() => setFound([]));
  }, [open, openScan?.found]);
  useEffect(() => {
    const f = found.find((x) => x.id === focus);
    if (f) setTimeout(() => fly(f.lon, f.lat, 12), 500);
  }, [found.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const aerial = mode === "scan" && pic === "aerial";
  const titleOf = (l: string) => (l === "aerial" ? "LINZ's newest aerial photos" : surveys.find((x) => x.layer === l)?.title ?? l);
  const req = (): ScanReq => (aerial
    ? { mode, picture: "aerial", entity: null, bbox: area === "view" ? bbox() : NZ_SCAN_PLACES[place], tags: aTags, layer,
        before: aTags.includes("new_house") ? before || null : null, layer_title: titleOf(layer), before_title: before ? titleOf(before) : null, model: model || undefined,
        name: `Aerial scan of ${area === "view" ? "the area in view" : place}` }
    : { mode, entity: area === "country" ? country : null, bbox: area === "view" ? bbox() : null,
        tags: mode === "scan" ? tags : [], layers: mode === "check" ? layers : [], model: model || undefined });
  useEffect(() => { setEst(null); }, [mode, area, country, layers.join(), pic, place, aTags.join(), before]);
  const estimate = () => { setErr(null); estimateScan(req()).then(setEst).catch((e) => setErr(errText(e))); };
  const start = async () => {
    setErr(null);
    try { const s = await createScan(req()); setOpen(s.id); load(); } catch (e) { setErr(errText(e)); }
  };
  const act = (id: string, a: "pause" | "resume" | "stop") => scanAction(id, a).then(load).catch((e) => setErr(errText(e)));
  const drop = (id: string) => deleteScan(id).then(() => { if (open === id) setOpen(null); load(); }).catch((e) => setErr(errText(e)));
  const setMark = async (f: Found, v: "yes" | "no" | null) => {
    if (!open) return;
    const r = await markFound(open, f.id, v).catch(() => null);
    if (r) setFound((all) => all.map((x) => (x.id === f.id ? r : x)));
  };
  const tagOf = new Map([...(terms?.tags ?? []), ...(terms?.aerial_tags ?? [])].map((t) => [t.id, t]));
  const shown = found.filter((f) => filter === "all" || (filter === "unmarked" ? !f.mark : f.mark === filter))
    .sort((a, b) => (a.id === focus ? -1 : b.id === focus ? 1 : b.sure - a.sure));
  const marks: MapMark[] = found.map((f) => ({ key: f.id, lng: f.lon, lat: f.lat, r: 5, hollow: f.mark !== "yes",
    color: f.layer ? (f.verdict === "no" ? "#c92a2a" : f.verdict === "yes" ? "#2b8a3e" : "#868e96") : tagOf.get(f.tag ?? "")?.colour ?? "#862e9c",
    label: `<b>${f.name ?? tagOf.get(f.tag ?? "")?.label ?? f.tag}${f.count ? `: ${f.count}` : ""}</b><br/>${Math.round(f.sure * 100)}% sure${f.note ? `<br/>${f.note.replace(/[<>&]/g, "")}` : ""}` }));
  return (
    <>
      <div className="card">
        <h3>New scan</h3>
        <ModelsLine models={models} />
        <div className="chips-row small">
          <button className={mode === "scan" ? "on" : ""} onClick={() => setMode("scan")} title="Every square of the area, for the things you tick">Look for things</button>
          <button className={mode === "check" ? "on" : ""} onClick={() => setMode("check")} title="The map's own places in the area: does the picture show what the map says?">Check the map&apos;s places</button>
          {mode === "scan" && <>
            <span className="muted"> · on</span>
            <button className={pic === "satellite" ? "on" : ""} onClick={() => setPic("satellite")} title="Sentinel-2 at 10 m, anywhere: squares of about 4-5 km">Satellite (10 m, world)</button>
            <button className={pic === "aerial" ? "on" : ""} onClick={() => setPic("aerial")} title="LINZ aerial photos at about 0.45 m: squares of about 220 m, New Zealand only">Aerial photos (New Zealand)</button>
          </>}
          <span className="muted"> · in</span>
          <button className={area === "country" ? "on" : ""} onClick={() => setArea("country")}>{aerial ? "A place" : "A country"}</button>
          <button className={area === "view" ? "on" : ""} onClick={() => setArea("view")}>The area in view</button>
          {area === "country" && !aerial && <CountryChoice value={country} onChange={setCountry} />}
          {area === "country" && aerial && <select value={place} onChange={(e) => setPlace(e.target.value)} aria-label="Place">
            {Object.keys(NZ_SCAN_PLACES).map((p) => <option key={p}>{p}</option>)}</select>}
        </div>
        {aerial ? (
          <>
            <div className="chips-row small">{(terms?.aerial_tags ?? []).map((t) => (
              <span key={t.id} className={`chip kind${aTags.includes(t.id) ? "" : " off"}`} title={`Looks like ${t.looks}`} role="button" tabIndex={0}
                onClick={() => setATags((x) => (x.includes(t.id) ? x.filter((y) => y !== t.id) : [...x, t.id]))}><i style={{ background: t.colour }} /> {t.label}</span>))}
            </div>
            <div className="chips-row small">
              <label>Photos <select value={layer} onChange={(e) => setLayer(e.target.value)}>
                <option value="aerial">LINZ&apos;s newest photos here</option>
                {surveys.map((x) => <option key={x.layer} value={x.layer}>{x.title}</option>)}</select></label>
              {aTags.includes("new_house") && <label>Compare with (for new houses) <select value={before} onChange={(e) => setBefore(e.target.value)}>
                <option value="">Pick an older survey</option>
                {surveys.map((x) => <option key={x.layer} value={x.layer}>{x.title}</option>)}</select></label>}
            </div>
          </>
        ) : mode === "scan" ? (
          <div className="chips-row small">{(terms?.tags ?? []).map((t) => (
            <span key={t.id} className={`chip kind${tags.includes(t.id) ? "" : " off"}`} title={`Looks like ${t.looks}`} role="button" tabIndex={0}
              onClick={() => setTags((x) => (x.includes(t.id) ? x.filter((y) => y !== t.id) : [...x, t.id]))}><i style={{ background: t.colour }} /> {t.label}</span>))}
          </div>
        ) : (
          <div className="chips-row small">{Object.keys(terms?.checkable ?? {}).map((l) => (
            <span key={l} className={`chip kind${layers.includes(l) ? "" : " off"}`} title={terms?.checkable[l]} role="button" tabIndex={0}
              onClick={() => setLayers((x) => (x.includes(l) ? x.filter((y) => y !== l) : [...x, l]))}>{l.replace(/_/g, " ")}</span>))}
          </div>
        )}
        <div className="chips-row small">
          <select value={model} onChange={(e) => setModel(e.target.value)} aria-label="Model">
            <option value="">{models?.scan ? `${models.scan} (fastest)` : "Model"}</option>
            {(models?.models ?? []).filter((m) => m.name !== models?.scan).map((m) => <option key={m.name} value={m.name}>{m.name}</option>)}
          </select>
          <button onClick={estimate}>How long?</button>
          <button onClick={start} disabled={!models?.scan && !model}>Start</button>
          {est && <span>{est.count.toLocaleString()} {mode === "check" ? "places" : "squares"}, about {mins(est.minutes)} at {est.count ? "1-2 s each" : ""} (less where it&apos;s mostly sea)</span>}
        </div>
        {aerial && <p className="caption">Each square is about 220 m across at about 0.45 m a pixel, so roofs, pools and panels show. Christchurch is about 10,000 squares
          (a few hours with a 7B model; new houses take twice as long, as the model sees the older photo beside the newer one). Finds are counted per square and totalled
          by the nearest town. Needs the free LINZ key (Data status &gt; Keys you can add).</p>}
        {!aerial && <p className="caption">New Zealand is about 21,000 squares: a night with a small model. Bigger models are surer but two or three times slower. Only one scan runs at a time;
          others wait their turn. Scans stop when the app stops and wait, paused, for you to resume them. Nothing runs unless you start it.</p>}
        {err && <p className="small error">{err}</p>}
      </div>

      <div className="card">
        <h3>Scans</h3>
        {!list?.scans.length ? <p className="small muted">No scans yet.</p> : (
          <table className="summary-table small">
            <thead><tr><th>Scan</th><th>Model</th><th>Progress</th><th>Found</th><th /></tr></thead>
            <tbody>{list.scans.map((s) => (
              <tr key={s.id} className={open === s.id ? "on" : ""}>
                <td><button className="link" onClick={() => setOpen(s.id)}>{s.name}</button><br /><span className="muted">{s.created.slice(0, 16).replace("T", " ")} · {s.state}</span>
                  {s.error && <><br /><span className="error">{s.error}</span></>}{s.note && <><br /><span className="muted">{s.note}</span></>}</td>
                <td>{s.model}</td>
                <td style={{ minWidth: 140 }}>{s.done.toLocaleString()} of {s.total.toLocaleString()}{s.skipped ? ` (${s.skipped.toLocaleString()} sea)` : ""}
                  <span className="progress"><span style={{ width: `${s.total ? s.done / s.total * 100 : 0}%` }} /></span>
                  {s.state === "running" && s.done > s.skipped && s.seconds > 0 && <span className="muted">about {mins((s.total - s.done) * s.seconds / Math.max(1, s.done - s.skipped) / 60)} to go</span>}
                  {s.errors > 0 && <span className="muted"> · {s.errors} failed</span>}</td>
                <td>{s.found.toLocaleString()}</td>
                <td>{["queued", "running"].includes(s.state) && <button className="link small" onClick={() => act(s.id, "pause")}>Pause</button>}
                  {["paused", "error", "stopped"].includes(s.state) && s.done < s.total && <button className="link small" onClick={() => act(s.id, "resume")}>Resume</button>}
                  {" "}<button className="link small" onClick={() => drop(s.id)}>Delete</button></td>
              </tr>))}</tbody>
          </table>
        )}
        {!!list?.hit_rates.length && <>
          <h4>How often the model was right (your marks)</h4>
          <table className="summary-table small"><thead><tr><th>Thing</th><th>Reported</th><th>Right</th><th>Wrong</th><th>Right share</th></tr></thead>
            <tbody>{list.hit_rates.map((h) => <tr key={h.tag}><td>{h.label}</td><td>{h.found}</td><td>{h.yes}</td><td>{h.no}</td><td>{h.right_pct == null ? "–" : `${h.right_pct}%`}</td></tr>)}</tbody></table>
        </>}
      </div>

      {openScan && (
        <div className="card">
          <h3>{openScan.name}: what it found</h3>
          <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} marks={marks} onPick={() => {}} onMap={(m) => { map.current = m; }}
            onMark={(k) => { const f = found.find((x) => x.id === k); if (f) document.getElementById(`found-${f.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" }); }} /></div>
          <div className="chips-row small">{(["all", "unmarked", "yes", "no"] as const).map((f) => (
            <button key={f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>{f === "all" ? `All (${found.length})` : f === "unmarked" ? "Not marked" : f === "yes" ? "Marked right" : "Marked wrong"}</button>))}</div>
          {towns.length > 0 && (() => {
            const ids = openScan.tags;
            return (
              <table className="summary-table small" style={{ marginBottom: 10 }}>
                <thead><tr><th>Nearest town</th><th className="num">Squares with finds</th>{ids.map((t) => <th key={t} className="num">{tagOf.get(t)?.label ?? t}</th>)}</tr></thead>
                <tbody>{towns.map((r) => <tr key={r.town}><td>{r.town}</td><td className="num">{r.squares}</td>
                  {ids.map((t) => <td key={t} className="num">{(r.counts[t] ?? 0).toLocaleString()}</td>)}</tr>)}</tbody>
              </table>);
          })()}
          {towns.length > 0 && <p className="caption">Counted by your local AI from {openScan.layer_title ?? "LINZ's aerial photos"}{openScan.before_title ? `, new houses against ${openScan.before_title}` : ""}.
            Finds you mark wrong are left out. Check a few dozen squares with ✓ and ✗ before trusting the totals; the hit rates above show how often it was right.</p>}
          {!found.length && <p className="small muted">Nothing found yet.</p>}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))", gap: 10 }}>
            {shown.slice(0, 120).map((f) => (
              <div key={f.id} id={`found-${f.id}`} className="card" style={{ padding: 8, outline: f.id === focus ? "2px solid var(--accent)" : undefined }}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={foundPicture(openScan.id, f)} alt="" loading="lazy" style={{ width: "100%", aspectRatio: "1", objectFit: "cover", borderRadius: 4 }} />
                <div className="small"><b>{f.layer ? f.name : tagOf.get(f.tag ?? "")?.label ?? f.tag}{f.count ? `: ${f.count}` : ""}</b>
                  {f.layer ? <> · looks like it: <b>{f.verdict}</b></> : f.where ? <span className="muted"> · {f.where}</span> : null}
                  <span className="muted"> · {Math.round(f.sure * 100)}% sure</span></div>
                {f.note && <div className="small muted">{f.note}</div>}
                <div className="chips-row small" style={{ marginTop: 4 }}>
                  <button className={f.mark === "yes" ? "on" : ""} onClick={() => setMark(f, f.mark === "yes" ? null : "yes")} title="The model was right">✓ Right</button>
                  <button className={f.mark === "no" ? "on" : ""} onClick={() => setMark(f, f.mark === "no" ? null : "no")} title="The model was wrong">✗ Wrong</button>
                  <button className="link small" onClick={() => fly(f.lon, f.lat, 13)}>Map</button>
                  <button className="link small" onClick={() => void askHere(f.lon, f.lat, 15)}>Ask AI</button>
                </div>
              </div>))}
          </div>
          {shown.length > 120 && <p className="small muted">Showing the 120 it was surest of; mark some to narrow the list.</p>}
        </div>
      )}
    </>
  );
}

function SpottingView() {
  const router = useRouter();
  const params = useSearchParams();
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) || "home");
  const [tlStart, setTlStart] = useState<{ bbox: number[]; name: string } | null>(null);
  const at = params.get("lon") && params.get("lat") ? { lon: +params.get("lon")!, lat: +params.get("lat")!, zoom: +(params.get("z") ?? 15) } : undefined;
  const [terms, setTerms] = useState<SpotTerms | null>(null);
  const [models, setModels] = useState<VisionModels | null>(null);
  const urlTab = params.get("tab") as Tab | null;
  useEffect(() => { if (urlTab && TABS.some(([t]) => t === urlTab)) setTab(urlTab); }, [urlTab]);
  useEffect(() => { logHistory({ kind: "page", title: "Satellite", url: "/spotting", detail: "page" }); spotTerms().then(setTerms).catch(() => undefined); }, []);
  useEffect(() => { if ((tab === "ask" || tab === "scans" || tab === "thennow" || tab === "events") && !models) visionModels().then(setModels).catch((e) => setModels({ models: [], ask: null, scan: null, error: errText(e) })); }, [tab]); // eslint-disable-line react-hooks/exhaustive-deps
  const group = groupOf(tab);
  const go = (t: Tab) => { setTab(t); router.replace(`/spotting?tab=${t}`, { scroll: false }); };
  return (
    <div className="grid sector-page">
      <div className="title-row"><h1>Satellite</h1>
        <span className="muted small">What changed, seen from space and from ship tracking</span>
        <AskButton title={`Satellite: ${TABS.find((t) => t[0] === tab)?.[1]}`} parts={async () => [
          { key: "description", kind: "description", label: "What this tab shows", text: INTRO[tab] }]} /></div>
      <div className="seg sat-groups" role="tablist" aria-label="Satellite">{GROUPS.map((g) => (
        <button key={g.id} role="tab" aria-selected={group.id === g.id} className={group.id === g.id ? "on" : ""} title={g.hint} onClick={() => go(g.tabs[0])}>{g.label}</button>))}</div>
      {group.tabs.length > 1 && (
        <div className="seg" role="tablist" aria-label={group.label}>{group.tabs.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => go(t)}>{TABS.find((x) => x[0] === t)?.[1]}</button>))}</div>)}
      {tab === "home" ? <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{INTRO.home}</p> : (
        <details className="sat-how small" style={{ maxWidth: 860 }}><summary>How this is made</summary><p className="ink-2" style={{ margin: "4px 0 0" }}>{INTRO[tab]}</p></details>)}
      {tab === "home" && <SatelliteHome door={params.get("door")} pick={params.get("pick")} kind={params.get("kind")}
        onDoor={(d, p, k) => router.replace(`/spotting?tab=home&door=${d}${p ? `&pick=${encodeURIComponent(p)}` : ""}${k && k !== "all" ? `&kind=${k}` : ""}`, { scroll: false })} />}
      {tab === "thennow" && <ThenNow start={at} after={params.get("pick")}
        pair={params.get("before") && params.get("pick") ? [params.get("before")!, params.get("pick")!] : null} model={models?.ask} onTimelapse={(bbox, name) => { setTlStart({ bbox, name }); go("timelapse"); }} />}
      {tab === "timelapse" && <TimelapseView start={tlStart} />}
      {tab === "change" && <ChangeTab terms={terms} />}
      {tab === "water" && <WaterTab terms={terms} />}
      {tab === "ask" && <AskTab models={models} />}
      {tab === "scans" && <ScansTab terms={terms} models={models} />}
      {tab === "darkships" && <DarkShipsTab start={at ? { lon: at.lon, lat: at.lat } : undefined} />}
      {tab === "land" && <LandWatchTab start={at ? { lon: at.lon, lat: at.lat } : undefined} />}
      {tab === "zones" && <MyZonesTab focus={params.get("zone")} />}
      {tab === "lidar" && <LidarTab start={at ? { lon: at.lon, lat: at.lat } : undefined} />}
      {tab === "projects" && <ProjectsTab />}
      {tab === "shipyards" && <ShipyardsTab />}
      {tab === "fields" && <FieldWatchTab focus={params.get("field")} />}
      {tab === "regions" && <RegionsTab view={params.get("view")} focus={params.get("region")} />}
      {tab === "lights" && <NightLightsTab />}
      {tab === "extract" && <FlaresMinesTab start={at ? { lon: at.lon, lat: at.lat } : undefined} />}
      {tab === "meetings" && <MeetingsTab start={at ? { lon: at.lon, lat: at.lat } : undefined} />}
      {tab === "events" && <EventsTab model={models?.ask}
        start={at || params.get("event") || params.get("day") ? { lon: at?.lon, lat: at?.lat, day: params.get("day") ?? undefined, event: params.get("event") ?? undefined } : undefined} />}
    </div>
  );
}

export default function SpottingPage() {
  return <Suspense fallback={null}><SpottingView /></Suspense>;
}
