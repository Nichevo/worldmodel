"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import PickOne, { byCountry } from "@/components/PickOne";
import { KEY_COUNTRIES } from "@/lib/topics";
import { CW_LABEL } from "@/components/CrisisWatchCard";
import type { MapMark, MapNews, MapOutline, RasterTiles } from "@/components/WorldMap";
import { GROUP_COLOUR, stressColour, stressMapValue, stressWorld, type StressWorld } from "@/lib/stress";
import { ADV_COLOUR, ADV_LEVEL, advisoryWorld, levelOf, REGISTER_SHORT } from "@/lib/advisories";
import { api, get, type AdvisoryWorld, type CrisisWatchMonth, type Indicator, type MapEvents, type NewsdeskHighlights, type NewsdeskMap, type NewsdeskMapStory, type NewsdeskUpdates, type Settings } from "@/lib/api";
import { UPDATE_KINDS, updateColor } from "@/components/wars/WarUpdates";
import { CartoPick } from "@/components/CartogramLayer";
import { CARTO_LETTER } from "@/lib/cartogram";
import { FARM_LETTER } from "@/lib/farm";
import { WGRID_LETTER } from "@/lib/weatherGrid";
import WeatherGridPick from "@/components/WeatherSquare";
import { hoursAgo, ND_THEMES, NEWS_WINDOWS, NEWSDESK_LETTER, newsdeskMap, newsWindow, slotOf, storyTheme, themeColor, themeLabel, WATCH_SLOT } from "@/lib/newsdeskMap";
import { flagIndex } from "@/lib/flags";
import FarmPick from "@/components/FarmPick";
import City3dPick from "@/components/cities/City3dPick";
import { CITY3D_LETTER } from "@/lib/city3d";
import BlocPick from "@/components/BlocPick";
import { MAP_STYLES, panelStyle } from "@/lib/mapStyle";
import { SPIKES } from "@/lib/spikes";
import SpikePick, { flipSpike, SpikeSwitch } from "@/components/SpikePick";
import { zoneTiles } from "@/lib/climate";
import { cssVar } from "@/lib/colors";
import { countryCentres } from "@/lib/geo";
import { DETAIL_LAYERS, detailsHref, hexNumber, layerApi, layerSizes, type LayerItem, type SizeOf } from "@/lib/layerDetails";
import { CAMERA_KIND, CAMERA_SOURCE, cameraFilter, LAYER_STYLE, layerData, mapLayers, type MapLayerInfo, bigLayers, bigNow } from "@/lib/layers";
import { LAND_COVER, tileUrl } from "@/lib/maplook";
import { depthLineTiles } from "@/lib/depthLines";
import { GEBCO_ATTRIBUTION, SEA_FLOOR_LEGEND, SEA_FLOOR_STYLES, seaFloorTiles } from "@/lib/seafloor";
import { PLANE_GROUPS, SHIP_GROUPS } from "@/lib/mapIcons";
import { PLACE_LOOK } from "@/lib/placeIcons";
import { LAND_USE } from "@/lib/siteOutlines";
import { setShipsAt, setShipsTooBig, usePlaneStatus, useShipStatus, useShipsAt, useShipsTooBig, type Canal } from "@/lib/ships";
import { setFightingWindow } from "@/lib/osint";
import { CHANGE_LEGEND, changeLayer, spotLayer, waterTiles, WATER_LEGEND, type LayerPoint } from "@/lib/spotting";
import { setLayersPinned, useDensity, useLayersPinned } from "@/lib/density";
import { saveSettings, useSettings } from "@/lib/settings";
import { setSwipe, useSwipe } from "@/lib/swipe";
import { showCameraWall, useCameraWall } from "@/lib/cameraWall";
import { forecastFields, hasWaves, hasWeather, OPACITY as WX_OPACITY, useRadar, useWeatherStatus, useWeatherStep, weatherRasters, WX_LETTERS } from "@/lib/weather";
import { GROUP_LABEL, KIND_GROUP, kindColor, yl } from "@/lib/long";
import { TRADE_LETTER, useWarAt } from "@/lib/oldMaps";
import { useMapYear, useWorldIn, useYearEvents, yearMarks } from "@/lib/longYear";
import { OHM_LETTER, OHM_LINE } from "@/lib/ohm";
import { ALLIANCES_LETTER, useAlliances } from "@/lib/alliances";
import { TIES_LETTER, useTies } from "@/lib/ties";
import TiesPick from "@/components/TiesPick";
import { monthLabel, useMapMonth } from "@/lib/mapMonth";
import { setAside } from "@/lib/historyMode";
import { LIDAR_ATTRIBUTION, LIDAR_MINZOOM, type LidarLook, lidarTiles } from "@/lib/lidar";
import { YearEventTools } from "@/components/long/YearEvents";
import {
  LAYER_GROUPS, MAP_LAYERS, NO_INDICATOR, QUICK_SETS, WINDOWS, wholeYear, windowDates, type Action, type LayerDef, type Panel as PanelState,
} from "@/lib/workspace";
import { timeText, dayText } from "@/lib/format";

// ----------------------------------------------------------------------------- what the app's own layers draw
// Colours per kind of event, from the app's palette (names of CSS variables).
const GROUP_COLOR: Record<string, string> = {
  conflict: "--div-neg-3", hazard: "--series-2", politics: "--series-7", economy: "--series-6", outage: "--series-5", news: "--series-4", other: "--muted",
};
export const GROUP_NAME: Record<string, string> = {
  conflict: "Conflict, coups and unrest", hazard: "Disasters and hazards", politics: "Politics and elections", economy: "Economy",
  outage: "Internet outages (12 hours or more)", other: "Other",
};
// CrisisWatch outlines sit over the country colours (mostly blue), so they use colours that stand out
// from blue: red for worse, orange for an alert, green for better.
const CW_OUTLINE: Record<string, string> = {
  deteriorated: "--div-neg-3", risk_alert: "--series-2", improved: "--series-3", resolution_opportunity: "--series-6",
};
const esc = (v: unknown) => String(v ?? "").replace(/[&<>"]/g, (c) => `&#${c.charCodeAt(0)};`);
const color = (group: string) => cssVar(GROUP_COLOR[group] ?? "--muted") || "#888";

let cwLatest: Promise<CrisisWatchMonth> | null = null;
const eventsCache = new Map<string, Promise<MapEvents>>();

// Several markers in one country spread round its centre, so they don't sit on each other.
// The missile reach rings of "Lines from a country" put in with the other areas (alliances or the world in a year).
function withRings<A extends { key: string; data: GeoJSON.FeatureCollection; count: number }>(areas: A | null, rings: GeoJSON.Feature[]): A | null {
  if (!rings.length) return areas;
  const key = `${areas?.key ?? ""}|rings:${rings.map((r) => `${r.properties?.label}@${(r.geometry as GeoJSON.Polygon).coordinates[0]?.[0]}`).join(",")}`;
  return { ...(areas ?? {}), key, count: (areas?.count ?? 0) + rings.length,
    data: { type: "FeatureCollection", features: [...(areas?.data.features ?? []), ...rings] } } as A;
}

function spread(c: [number, number], i: number): [number, number] {
  if (i === 0) return c;
  const ring = Math.ceil(Math.sqrt(i));
  const a = i * 2.399963; // the golden angle
  return [c[0] + Math.cos(a) * 0.9 * ring, c[1] + Math.sin(a) * 0.7 * ring];
}

export type LayerCounts = Record<string, string>;

// Outlines, markers, filters, legend and counts for a map panel's layers in a time window.
export function useMapMarks(letters: string, win: string, year: number | null) {
  const on = (l: string) => letters.includes(l);
  const st = useSettings();
  const { map_hospital_beds: minBeds, map_hospitals_unsized: unsized, map_hospitals_all: allHospitals } = st;
  const { lists: hospLists, kinds: hospKinds } = hospitalPicks(st);
  const quakeMin = st.map_quake_min ?? 4.5;
  // Country names for the news badges' hover text (read once, when a news layer is on).
  const [flagNames, setFlagNames] = useState<Map<string, string> | null>(null);
  useEffect(() => {
    if (flagNames || !(on("n") || on(NEWSDESK_LETTER))) return;
    let live = true;
    flagIndex().then((m) => live && setFlagNames(new Map([...m].map(([id, f]) => [id, f.name])))).catch(() => undefined);
    return () => { live = false; };
  }, [on("n"), on(NEWSDESK_LETTER)]); // eslint-disable-line react-hooks/exhaustive-deps
  const [spotted, setSpotted] = useState<LayerPoint[] | null>(null);
  useEffect(() => {
    if (!on("0")) return;
    let live = true;
    spotLayer().then((p) => live && setSpotted(p)).catch(() => live && setSpotted([]));
    return () => { live = false; };
  }, [on("0"), st.spot_min_sure]); // eslint-disable-line react-hooks/exhaustive-deps
  const [start, end] = windowDates(win, year);
  // The fighting layer and the earthquakes (read for the area in view when big) are told the time window.
  useEffect(() => { if (on("3") || on("*") || on("q")) setFightingWindow(start, end); }, [start, end, on("3"), on("*"), on("q")]); // eslint-disable-line react-hooks/exhaustive-deps
  const [cw, setCw] = useState<CrisisWatchMonth | null>(null);
  const [stressW, setStressW] = useState<StressWorld | null>(null);
  useEffect(() => {
    if (!on("Å")) return;
    let live = true;
    stressWorld().then((w) => live && setStressW(w)).catch(() => live && setStressW(null));
    return () => { live = false; };
  }, [on("Å")]); // eslint-disable-line react-hooks/exhaustive-deps
  const [adv, setAdv] = useState<AdvisoryWorld | null>(null);
  useEffect(() => {
    if (!on("Á")) return;
    let live = true;
    const read = () => advisoryWorld().then((w) => live && setAdv(w)).catch(() => live && setAdv(null));
    read();
    const t = setInterval(read, 60_000);
    return () => { live = false; clearInterval(t); };
  }, [on("Á")]); // eslint-disable-line react-hooks/exhaustive-deps
  // Newsdesk's news share against harm share by country (Under-covered layer): read when it is on, again every 10 minutes.
  const [uc, setUc] = useState<NewsdeskHighlights | null>(null);
  useEffect(() => {
    if (!on("ć") || st.newsdesk_on === false || st.newsdesk_highlights === false) { setUc(null); return; }
    let live = true;
    const read = () => api.newsdeskHighlights().then((d) => live && setUc(d)).catch(() => live && setUc(null));
    read();
    const t = setInterval(read, 600_000);
    return () => { live = false; clearInterval(t); };
  }, [on("ć"), st.newsdesk_on, st.newsdesk_highlights]); // eslint-disable-line react-hooks/exhaustive-deps
  const [ev, setEv] = useState<MapEvents | null>(null);
  const [nd, setNd] = useState<NewsdeskMap | null>(null);
  const [ndFailed, setNdFailed] = useState<string | null>(null);
  const [wu, setWu] = useState<NewsdeskUpdates | null>(null);
  const [centres, setCentres] = useState<Record<string, [number, number]> | null>(null);
  const [counts, setCounts] = useState<LayerCounts>({});
  const pastYear = useMapYear();
  const wx = useWeatherStatus(hasWeather(letters), hasWaves(letters)).status;
  const wxStep = useWeatherStep();
  const rad = useRadar(on("@")).radar;
  const warOn = !!useWarAt(); // a war being played colours the states by side, so it needs Cliopatria
  const world = useWorldIn(on("y") && (warOn || st.history_border_source !== "ohm"), pastYear); // "OpenHistoricalMap only": no Cliopatria colours
  const { month } = useMapMonth();
  const allies = useAlliances(on(ALLIANCES_LETTER), (st.map_blocs || "nato").split(",").filter(Boolean),
    month, st.map_layer_opacity?.[ALLIANCES_LETTER] ?? PICTURE_OPACITY[ALLIANCES_LETTER]);
  const ties = useTies(on(TIES_LETTER), st.map_ties_entity || "NZL", st.map_ties_kind || "allies");
  const past = useYearEvents(on("y"), pastYear);
  const pastLabels = useSettings().history_map_labels ?? 10;
  useEffect(() => {
    if (!on("w")) return;
    cwLatest ??= api.crisiswatch().catch((e) => { cwLatest = null; throw e; });
    cwLatest.then(setCw).catch(() => setCw(null));
  }, [on("w")]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!on("e") && !on("n")) return;
    let live = true;
    const key = `${start}~${end}`;
    if (!eventsCache.has(key)) {
      const p = api.mapEvents(start, end);
      p.catch(() => eventsCache.delete(key));
      eventsCache.set(key, p);
    }
    eventsCache.get(key)!.then((d) => live && setEv(d)).catch(() => live && setEv(null));
    countryCentres().then((c) => live && setCentres(c)).catch(() => {});
    return () => { live = false; };
  }, [start, end, on("e"), on("n")]); // eslint-disable-line react-hooks/exhaustive-deps
  // Newsdesk stories: read when the layer is on, again every 5 minutes.
  useEffect(() => {
    if (!on(NEWSDESK_LETTER)) return;
    let live = true;
    const read = (force = false) => newsdeskMap(force).then((d) => { if (live) { setNd(d); setNdFailed(null); } })
      .catch((e) => live && setNdFailed(String(e?.message || e)));
    read();
    countryCentres().then((c) => live && setCentres(c)).catch(() => {});
    const t = setInterval(() => read(true), 300_000);
    return () => { live = false; clearInterval(t); };
  }, [on(NEWSDESK_LETTER)]); // eslint-disable-line react-hooks/exhaustive-deps
  // Newsdesk's war updates (unchecked Telegram posts, last 24 hours) on the Fighting layer: read when it is on, again
  // every 5 minutes; nothing when Newsdesk is off, not installed or the setting is off.
  useEffect(() => {
    if (!on("3") || st.newsdesk_war_updates === false) { setWu(null); return; }
    let live = true;
    const read = () => api.newsdeskUpdates({ placed: true, limit: 300 }).then((d) => live && setWu(d.ok && !d.off ? d : null)).catch(() => live && setWu(null));
    read();
    countryCentres().then((c) => live && setCentres(c)).catch(() => {});
    const t = setInterval(read, 300_000);
    return () => { live = false; clearInterval(t); };
  }, [on("3"), st.newsdesk_war_updates]); // eslint-disable-line react-hooks/exhaustive-deps
  // Counts in the window for earthquakes and storms, from their layers.
  useEffect(() => {
    let live = true;
    const want = MAP_LAYERS.filter((m) => m.timed && !m.made && !LAYER_STYLE[m.id]?.fetch && on(m.letter));
    type Counted = { n: number; all: number; newest: string };
    // Big layers (earthquakes) are counted by the server: counting here downloaded every quake, 30 MB, on each visit.
    const count = (id: string): Promise<[string, Counted | GeoJSON.FeatureCollection]> => bigLayers().then((bigs) => bigs.has(id)
      ? get<Counted>(`/layers/${encodeURIComponent(id)}/count`, { start, end, min: id === "earthquakes" ? quakeMin : 0 })
        .then((c): [string, Counted | GeoJSON.FeatureCollection] => [id, c])
      : layerData(id).then((fc): [string, Counted | GeoJSON.FeatureCollection] => [id, fc]));
    Promise.all(want.map((m) => count(m.id).catch(() => null))).then((got) => {
      if (!live) return;
      const out: LayerCounts = {};
      for (const g of got) {
        if (!g) continue;
        const [id, fcOrCount] = g;
        if (!("features" in fcOrCount)) {
          const { n, all, newest } = fcOrCount;
          out[id] = id === "earthquakes"
            ? `${n} of magnitude ${quakeMin}+ in window${all > n ? `; ${all} smaller hidden (pick a smaller magnitude below)` : ""}${newest && newest < end ? `; newest stored ${dayText(newest)}` : ""}`
            : `${n} in window`;
          continue;
        }
        const fc = fcOrCount as GeoJSON.FeatureCollection;
        const n = fc.features.filter((f) => inWindow(id, f.properties ?? {}, start, end, quakeMin)).length;
        // Earthquakes: say the smallest magnitude shown, and how many smaller ones it hides, so "0" is never a puzzle.
        const all = id === "earthquakes" ? fc.features.filter((f) => inWindow(id, f.properties ?? {}, start, end, 0)).length : n;
        const newest = id === "earthquakes" ? fc.features.reduce((m, f) => { const d = String(f.properties?.date ?? ""); return d > m ? d : m; }, "") : "";
        out[id] = id === "earthquakes"
          ? `${n} of magnitude ${quakeMin}+ in window${all > n ? `; ${all} smaller hidden (pick a smaller magnitude below)` : ""}${newest && newest < end ? `; newest stored ${newest}` : ""}`
          : `${n} in window`;
      }
      setCounts(out);
    });
    return () => { live = false; };
  }, [letters, start, end, quakeMin]); // eslint-disable-line react-hooks/exhaustive-deps

  return useMemo(() => {
    const outlines: MapOutline[] = on("w") && cw?.month
      ? cw.rows.filter((r) => r.subkind !== "unchanged").map((r) => ({
          entity: r.entity_id, color: cssVar(CW_OUTLINE[r.subkind] ?? "--muted"),
          label: `CrisisWatch ${dayText(cw.month)}: <b>${esc(CW_LABEL[r.subkind] ?? r.subkind)}</b>${r.place ? ` (${esc(r.place)})` : ""}` }))
      : [];
    if (on("Å") && stressW) {
      const taken = new Set(outlines.map((o) => o.entity));
      const by = st.stress_map_by || "score";
      for (const r of stressW.countries) {
        const mv = stressMapValue(r, by, stressW);
        if (!mv || mv.value < 2 || taken.has(r.entity_id)) continue;
        const bar = stressW.groups.map((g) => `<span style="display:inline-block;height:8px;width:${(r.groups[g.id] ?? 0) * 12}px;background:${GROUP_COLOUR[g.id] ?? "#999"}"></span>`).join("");
        const top = Object.entries(r.parts).filter(([, c]) => (c.points ?? 0) > 0).sort((a, b) => (b[1].points ?? 0) - (a[1].points ?? 0)).slice(0, 3)
          .map(([id, c]) => `${esc(stressW.parts.find((p) => p.id === id)?.name ?? id)}: ${esc(c.shown)}`).join("<br/>");
        outlines.push({ entity: r.entity_id, color: stressColour(mv.value),
          label: `${by === "score" ? "" : `${esc(mv.label)}: <b>${mv.value.toFixed(1)}</b> of 10<br/>`}Stress now: <b>${r.score.toFixed(1)}</b> of 10 (#${r.rank}), ${r.week_change > 0 ? "+" : ""}${r.week_change.toFixed(1)} on a week before<br/>${bar}<br/>${top}${r.together ? `<br/><b>${r.jumping.length} parts jumping together</b>: ${esc(r.jumping.join(", "))}` : ""}<br/><a href="/stress?pick=${r.entity_id}">Where the score comes from</a>` });
      }
    }
    const advBy = st.advisories_map_by ?? "nz";
    if (on("Á") && adv) {
      const taken = new Set(outlines.map((o) => o.entity));
      for (const [entity, row] of Object.entries(adv.countries)) {
        const lv = levelOf(row, advBy);
        if (!lv || lv.level < 2 || taken.has(entity)) continue;
        outlines.push({ entity, color: ADV_COLOUR[lv.level],
          label: `Travel advice (${esc(REGISTER_SHORT[advBy] ?? advBy)}): <b>${esc(ADV_LEVEL[lv.level])}</b>${lv.words ? ` (${esc(lv.words)})` : ""}${lv.parts ? "; higher levels in some areas" : ""}` });
      }
    }
    if (on("ć") && uc?.ok) {
      const taken = new Set(outlines.map((o) => o.entity));
      for (const r of uc.under_covered) {
        if (r.ratio >= 1 || taken.has(r.country)) continue;
        outlines.push({ entity: r.country, color: underColour(r.ratio),
          label: `Under-covered in the news: <b>${r.ratio.toFixed(2)}</b> (news share ÷ harm share)<br/>${r.harm ?? "?"}% of the harm (conflict deaths, displaced), ${r.news ?? "?"}% of the news, last 90 days (Newsdesk)` });
      }
    }
    const marks: MapMark[] = [];
    const used = new Map<string, number>();
    const span = Math.max(1, (Date.parse(end) - Date.parse(start)) / 86_400_000);
    const fade = (d: string) => 0.4 + 0.6 * Math.max(0, Math.min(1, 1 - (Date.parse(end) - Date.parse(d)) / 86_400_000 / span));
    const at = (entity: string): [number, number] | null => {
      const c = centres?.[entity];
      if (!c) return null;
      const i = used.get(entity) ?? 0;
      used.set(entity, i + 1);
      return spread(c, i);
    };
    if (ev && on("e")) {
      for (const e of ev.events) {
        const p = at(e.entity_id);
        if (!p) continue;
        const r = e.deaths ? Math.min(11, 4 + Math.log10(e.deaths + 1) * 1.6) : 5;
        marks.push({ key: `e:${e.event_id}:${e.entity_id}`, lng: p[0], lat: p[1], color: color(e.group), r, opacity: fade(e.start_date),
          href: e.url ?? `/events?entity=${e.entity_id}&year=${e.start_date.slice(0, 4)}`,
          label: `<b>${esc(e.title)}</b><br/>${esc(e.entity_name ?? e.entity_id)} · ${esc(e.start_date)}${e.place ? `<br/>${esc(e.place)}` : ""}`
            + (e.deaths ? `<br/>${Math.round(e.deaths).toLocaleString()} deaths` : "") });
      }
    }
    // News: one "News from" period for Newsdesk stories, News watch and war updates (setting map_news_window).
    // Stories on a town are dots (grouped by the map when they touch); stories known only by country are one
    // badge per country with their number, so they no longer heap up in rings round the country's middle.
    const nw = newsWindow(st.map_news_window);
    const cutDay = new Date(Date.now() - nw.hours * 3_600_000).toISOString().slice(0, 10);
    const news: MapNews = { colors: [...ND_THEMES.map((t) => themeColor(t.id)), color("news")], dots: [], badges: [] };
    const badges = new Map<string, { slots: number[]; keys: string[]; nd: number; watch: number; age: number }>();
    const toBadge = (country: string, slot: number, key: string, age: number | null) => {
      const b = badges.get(country) ?? { slots: news.colors.map(() => 0), keys: [], nd: 0, watch: 0, age: Infinity };
      b.slots[slot] += 1;
      b.keys.push(key);
      if (slot === WATCH_SLOT) b.watch += 1; else b.nd += 1;
      b.age = Math.min(b.age, age ?? nw.hours);
      badges.set(country, b);
    };
    const newsFade = (age: number | null) => age == null ? 0.85 : Math.max(0.45, 1 - age / (nw.hours * 1.5));
    const watchIn = on("n") && ev ? ev.watch.filter((h) => h.date >= cutDay) : [];
    for (const h of watchIn) {
      const age = hoursAgo(`${h.date}T${h.time && /^\d\d:\d\d/.test(h.time) ? h.time.slice(0, 5) : "12:00"}:00Z`);
      if (!h.place) { if (centres?.[h.entity_id]) toBadge(h.entity_id, WATCH_SLOT, h.key, age); continue; }
      news.dots.push({ key: h.key, lng: h.place.lon, lat: h.place.lat, slot: WATCH_SLOT, hollow: !h.confirmed, r: 5.5, opacity: newsFade(age),
        label: `<b>${esc(h.headline)}</b><br/>${esc(h.date)} · "${esc(h.word)}" · ${esc(h.outlets.join(", "))}`
          + `<br/>${h.confirmed ? `Confirmed: ${esc(h.confirmed_by ?? "a dataset has it")}` : "Reported in the news, not yet confirmed by a dataset"}`
          + `<br/>Placed at ${esc(h.place.name)}`
          + "<br/><span class=\"muted\">Click for the story, its picture and more news from there</span>" });
    }
    const ndOn = on(NEWSDESK_LETTER) && !!nd?.ok;
    const ndHidden = (st.map_newsdesk_hidden ?? "").split(",").filter(Boolean);
    const ndMin = st.map_newsdesk_min ?? 0;
    const ndThemes = new Set<string>();
    let ndShown = 0, ndOnTown = 0, ndOlder = 0;
    const ndKept: NewsdeskMapStory[] = [];
    if (ndOn) {
      for (const s of nd!.stories) {
        const age = hoursAgo(s.last_seen);
        if (age != null && age > nw.hours) { ndOlder += 1; continue; }
        if ((s.score ?? 0) < ndMin) continue;
        const theme = storyTheme(s, ndHidden);
        if (!theme) continue;
        const where = s.at;
        const placed = where?.lat != null && where?.lon != null;
        if (!placed && !(where?.country && centres?.[where.country])) continue;
        ndShown += 1;
        ndKept.push(s);
        ndThemes.add(theme);
        if (!placed) { toBadge(where!.country!, slotOf(theme), `nd:${s.id}`, age); continue; }
        ndOnTown += 1;
        const what = s.events?.[0]?.what;
        news.dots.push({ key: `nd:${s.id}`, lng: where!.lon!, lat: where!.lat!, slot: slotOf(theme),
          r: 4 + Math.min(100, Math.max(0, s.score ?? 0)) / 100 * 8, opacity: newsFade(age),
          label: `<b>${esc(s.title)}</b>${what ? `<br/>${esc(what)}` : ""}`
            + `<br/>${s.outlets ?? 0} outlets · ${s.languages ?? 0} languages · score ${Math.round(s.score ?? 0)}${age != null ? ` · last ${age < 1 ? "under an hour" : `${Math.round(age)} h`} ago` : ""}`
            + `<br/>At ${esc(where?.name)}${where?.said && where.said !== where.name ? ` ("${esc(where.said)}")` : ""}`
            + "<br/><span class=\"muted\">Click for what happened, who carries it and more from there</span>" });
      }
    }
    const slotName = (i: number) => i === WATCH_SLOT ? "News watch" : ND_THEMES[i]?.label ?? "";
    for (const [country, b] of badges) {
      const c = centres![country];
      const cname = flagNames?.get(country) ?? country;
      const parts = [b.nd ? `${b.nd} Newsdesk ${b.nd === 1 ? "story" : "stories"}` : "", b.watch ? `${b.watch} News watch ${b.watch === 1 ? "report" : "reports"}` : ""].filter(Boolean);
      news.badges.push({ key: country, lng: c[0], lat: c[1], slots: b.slots, opacity: newsFade(b.age), keys: b.keys,
        title: `${cname}: no town named`,
        label: `<b>${esc(cname)}</b>: ${parts.join(" and ")} that name no town, last ${nw.label}<br/>`
          + b.slots.map((k, i) => [k, i]).filter(([k]) => k).sort((x, y) => y[0] - x[0]).slice(0, 4)
            .map(([k, i]) => `<i style="display:inline-block;width:8px;height:8px;border-radius:4px;background:${news.colors[i]}"></i> ${esc(slotName(i))} ${k}`).join("<br/>")
          + "<br/><span class=\"muted\">Click to list them</span>" });
    }
    const ndData: NewsdeskMap | null = ndOn ? { ...nd!, stories: ndKept,
      countries: Object.fromEntries(Object.entries(nd!.countries).map(([c, ids]) => [c, ids.filter((i) => ndKept.some((x) => String(x.id) === String(i)))])) } : null;
    const wuKinds = new Set<string>();
    let wuShown = 0, wuOnCity = 0;
    if (on("3") && wu) {
      const n: Record<string, number> = {};  // posts already drawn at a spot: the next ones are nudged round it
      for (const u of wu.updates) {
        if ((hoursAgo(u.at) ?? 0) > nw.hours) continue;
        const w = u.where;
        const p: [number, number] | null = w?.lat != null && w?.lon != null ? [w.lon, w.lat] : w?.country ? at(w.country) : null;
        if (!p) continue;
        const spot = `${p[0].toFixed(2)},${p[1].toFixed(2)}`;
        const i = n[spot] = (n[spot] ?? -1) + 1;
        const ang = i * 2.4, rr = i ? 0.25 * Math.sqrt(i) : 0;
        wuShown += 1;
        if (w?.how !== "country") wuOnCity += 1;
        wuKinds.add(u.kind);
        const age = hoursAgo(u.at);
        marks.push({ key: `wu:${u.id}`, lng: p[0] + rr * Math.cos(ang), lat: p[1] + rr * Math.sin(ang), color: updateColor(u.kind), hollow: w?.how === "country", r: 4,
          opacity: age == null ? 0.8 : Math.max(0.4, 1 - age / 30), href: u.url ?? undefined,
          label: `<b>${esc(u.text ?? "")}</b>${u.original ? `<br/><span class="muted">${esc(u.original)}</span>` : ""}`
            + `<br/>${esc(u.channel ?? "Telegram")} · ${esc(u.kind)}${age != null ? ` · ${age < 1 ? "under an hour" : `${Math.round(age)} h`} ago` : ""}`
            + `<br/>${w?.how === "country" ? "No big city named: at the country's middle" : `At ${esc(w?.name)}`}`
            + "<br/><span class=\"muted\">Unchecked Telegram post via Newsdesk, not counted as an event. Click to open the post</span>" });
      }
    }
    const filters: Record<string, unknown[] | null> = {
      earthquakes: ["all", [">=", ["to-string", ["get", "date"]], start], ["<=", ["to-string", ["get", "date"]], `${end}~`],
        [">=", ["coalesce", ["get", "mag"], 0], quakeMin]],
      storm_tracks: ["all", [">=", ["get", "year"], +start.slice(0, 4)], ["<=", ["get", "year"], +end.slice(0, 4)]],
      // Every hospital from every list, or (Settings > Places) those above a size and, if asked, those with no bed count.
      // Only the lists and likely kinds ticked in the Layers panel (dots from before the lists were split pass the list test).
      hospitals: ["all",
        ...(allHospitals === false ? [["any", [">=", ["coalesce", ["get", "beds"], -1], minBeds ?? 200], unsized ? ["!", ["has", "beds"]] : false]] : []),
        ...(hospLists.length < HOSPITAL_LISTS.length
          ? [["any", ["!", ["has", "found"]], ...hospLists.map((k) => ["in", HOSPITAL_LIST_NAME[k], ["get", "found"]])]] : []),
        ...(hospKinds.length < 3 ? [["in", ["coalesce", ["get", "tier"], "hospital"], ["literal", hospKinds]]] : [])],
      // Ship kinds and plane types switched off with the chips in the Layers panel.
      live_ships: hiddenFilter(st.map_ships_hidden),
      live_planes: hiddenFilter(st.map_planes_hidden),
      live_cameras: cameraFilter(st.map_cameras_hidden),
    };
    const legend: { label: string; color: string; shape: "dot" | "ring" | "outline" }[] = [];
    if (on("w") && outlines.length) {
      legend.push({ label: `CrisisWatch ${dayText(cw?.month)}: worse`, color: cssVar(CW_OUTLINE.deteriorated), shape: "outline" },
        { label: "alert", color: cssVar(CW_OUTLINE.risk_alert), shape: "outline" }, { label: "better", color: cssVar(CW_OUTLINE.improved), shape: "outline" });
    }
    if (on("Å") && stressW) {
      const by = st.stress_map_by || "score";
      const what = by === "score" ? "Stress now" : (stressW.groups.find((g) => g.id === by)?.name ?? stressW.parts.find((p) => p.id === by)?.name ?? "Stress now");
      legend.push({ label: `${what} 7+`, color: stressColour(7), shape: "outline" }, { label: "4 to 7", color: stressColour(4), shape: "outline" },
        { label: "2 to 4", color: stressColour(2), shape: "outline" });
    }
    if (on("Á") && adv) {
      legend.push(...[2, 3, 4].map((l) => ({ label: `${l === 2 ? `Travel advice (${REGISTER_SHORT[advBy] ?? advBy}): ` : ""}${ADV_LEVEL[l].toLowerCase()}`, color: ADV_COLOUR[l], shape: "outline" as const })));
    }
    if (on("ć") && uc?.ok) {
      legend.push({ label: "Under-covered in the news: under 0.2", color: underColour(0.1), shape: "outline" },
        { label: "0.2 to 0.5", color: underColour(0.3), shape: "outline" }, { label: "0.5 to 1", color: underColour(0.7), shape: "outline" });
    }
    if (on("e")) {
      const groups = [...new Set((ev?.events ?? []).map((e) => e.group))];
      for (const g of groups) legend.push({ label: GROUP_NAME[g] ?? g, color: color(g), shape: "dot" });
    }
    if (on("n") && watchIn.length) legend.push({ label: "News watch: reported in the news (hollow until confirmed)", color: color("news"), shape: "ring" });
    if (ndOn) {
      for (const t of ND_THEMES) if (ndThemes.has(t.id)) legend.push({ label: `Newsdesk: ${themeLabel(t.id).toLowerCase()}`, color: themeColor(t.id), shape: "dot" });
    }
    if (news.badges.length) {
      legend.push({ label: `News with no town named: one numbered badge per country (dashed edge), last ${nw.label}`, color: cssVar("--ink") || "#222", shape: "ring" });
    }
    if (wuShown) {
      for (const k of UPDATE_KINDS) if (wuKinds.has(k.id)) legend.push({ label: `War update (unchecked): ${k.label.toLowerCase()}`, color: k.color, shape: "dot" });
      if (wuShown > wuOnCity) legend.push({ label: "War update with no big city named (country's middle)", color: cssVar("--muted") || "#888", shape: "ring" });
    }
    const all: LayerCounts = { ...counts };
    if (stressW) all.stress_now = `${stressW.countries.filter((r) => r.score >= 7).length} at 7 or more, ${stressW.countries.filter((r) => r.together).length} jumping together`;
    if (adv) {
      const n = [2, 3, 4].map((l) => Object.values(adv.countries).filter((r) => levelOf(r, advBy)?.level === l).length);
      all.advisories = adv.updating && !Object.keys(adv.countries).length ? "reading the registers…" : `${n[2]} do not travel, ${n[1]} reconsider, ${n[0]} caution`;
    }
    if (on("ć")) {
      all.under_covered = st.newsdesk_on === false || st.newsdesk_highlights === false ? "off in Settings > Briefing"
        : !uc ? "reading Newsdesk…" : !uc.ok ? (uc.error ?? "Newsdesk has no summary yet")
        : !uc.under_covered.length ? "no figures yet (Newsdesk reads them from worldmodel)"
        : `${uc.under_covered.filter((r) => r.ratio < 0.5).length} under half their share, of ${uc.under_covered.length} with figures`;
    }
    if (cw?.month) all.crisiswatch = `${cw.rows.filter((r) => r.subkind !== "unchanged").length} changed, ${dayText(cw.month)}`;
    if (ev) { all.events = `${ev.events.length} in window`; all.news = `${watchIn.length} in the last ${nw.label}${ev.watch.length > watchIn.length ? ` (${ev.watch.length - watchIn.length} older in the map's window)` : ""}`; }
    if (on(NEWSDESK_LETTER)) {
      all.newsdesk = ndFailed ? `could not be read (${ndFailed})` : !nd ? "reading Newsdesk…" : !nd.ok ? (nd.error ?? "Newsdesk has no summary yet")
        : `${ndShown} stories in the last ${nw.label}, ${ndOnTown} on a town${ndOlder ? `; ${ndOlder} older` : ""}`
          + `${nd.stories.length - ndOlder > ndShown ? `; ${nd.stories.length - ndOlder - ndShown} hidden by the score or themes below` : ""}`;
    }
    if (world) {
      all.history_world = `${world.count} states, ${past.events.length} events within ${past.window} years of ${yl(pastYear)}`;
      legend.push({ label: `States and empires in ${yl(pastYear)} (one colour per empire)`, color: cssVar("--series-4"), shape: "dot" });
      marks.push(...yearMarks(past.events, pastYear, past.window, pastLabels));
      for (const g of [...new Set(past.events.map((e) => KIND_GROUP[e.kind]))].filter(Boolean)) {
        legend.push({ label: GROUP_LABEL[g], color: kindColor(Object.keys(KIND_GROUP).find((k) => KIND_GROUP[k] === g)!), shape: "dot" });
      }
    }
    if (on("y") && st.history_map_peoples !== false && pastYear <= 1900) legend.push({ label: "Peoples and cultures, names in italics (approximate)", color: "#a08a6a", shape: "dot" });
    if (on(TRADE_LETTER)) {
      all.trade_routes = on("y") ? `those in use in ${yl(pastYear)}` : "all, with their dates";
      legend.push({ label: "Trade route over land", color: "#9a4b12", shape: "outline" }, { label: "Trade route by river", color: "#5b3fa8", shape: "outline" },
        { label: "Trade route by sea (dashed)", color: "#0b6f78", shape: "outline" });
      if (st.history_map_voyages !== false) legend.push({ label: "Voyage (dotted)", color: "#8a1c5a", shape: "outline" });
    }
    if (ties) {
      legend.push(...ties.legend);
      all.ties = ties.count;
    }
    if (allies) {
      legend.push(...allies.legend);
      all.alliances = allies.count;
    }
    if (on("ß")) all.sea_ice = `${monthLabel(month)} (month bar under the map)`;
    if (on("Ý")) all.borders_then = `${monthLabel(month)}${month > "2019-12" ? " (the 2019 borders)" : ""}`;
    const ohmShown = st.history_ohm !== false && (on(OHM_LETTER) || (on("y") && st.history_border_source !== "cliopatria"));
    if (on(OHM_LETTER)) all.ohm_borders = on("y") ? `${yl(pastYear)} (the Then year)` : monthLabel(month);
    if (ohmShown || on(OHM_LETTER)) legend.push({ label: `OpenHistoricalMap borders of ${on("y") ? yl(pastYear) : monthLabel(month)}; click a name for its dates`, color: OHM_LINE, shape: "outline" });
    // Picture layers over the country colours: climate zones (this app's tiles) and smoke (NASA).
    const rasters: RasterTiles[] = [];
    if (on("k")) {
      rasters.push({ letter: "k", tiles: zoneTiles("1991-2020", "historical", true), attribution: "Climate zones: Beck et al. 2023", maxzoom: 6, over: true, opacity: 0.75 });
      legend.push(...ZONE_GROUPS.map(([label, c]) => ({ label, color: c, shape: "dot" as const })));
    }
    if (on("x")) {
      const day = new Date(Date.now() - 2 * 86_400_000).toISOString().slice(0, 10);
      rasters.push({ letter: "x", tiles: `https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/MODIS_Combined_Value_Added_AOD/default/${day}/GoogleMapsCompatible_Level6/{z}/{y}/{x}.png`,
        attribution: "Smoke and dust: NASA GIBS", maxzoom: 6, over: true, opacity: 0.7 });
    }
    if (on("Q")) {
      const day = new Date(Date.now() - 2 * 86_400_000).toISOString().slice(0, 10);
      rasters.push({ letter: "Q", tiles: `https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/GHRSST_L4_MUR_Sea_Surface_Temperature_Anomalies/default/${day}/GoogleMapsCompatible_Level7/{z}/{y}/{x}.png`,
        attribution: "Sea temperature against usual: NASA GIBS, GHRSST MUR", maxzoom: 7, over: true, opacity: 0.7 });
      legend.push({ label: "Sea warmer than usual (red) or cooler (blue)", color: "#e8590c", shape: "dot" });
    }
    if (on("X")) {
      rasters.push({ letter: "X", tiles: "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/GEDI_ISS_L3_Canopy_Height_Mean_RH100_201904-202104/default/default/GoogleMapsCompatible_Level7/{z}/{y}/{x}.png",
        attribution: "Tree height: NASA GEDI (GIBS)", maxzoom: 7, over: true, opacity: 0.8 });
      legend.push({ label: "Tree height (darker green: taller, up to 40 m+)", color: "#1b5e20", shape: "dot" });
    }
    // New Zealand's laser surveys (LINZ): tiles cut by the API from the height files, zoom 12 and closer.
    for (const [letter, look, key] of [["Ā", "trees", "Tree height from the laser surveys (pale under 2 m to dark green over 30 m)"], ["ā", "relief", "Shaded bare ground from the laser surveys"],
      ["Ă", "trees_change", "Trees cut (red) and grown (blue) since the survey before"], ["ă", "ground_change", "Ground that fell (red) or rose (blue) 0.5 m or more since the survey before"]] as [string, LidarLook, string][]) {
      if (!on(letter) || st.lidar_on === false) continue;
      const when = on("y") ? String(pastYear) : st.lidar_map_year ?? "newest";
      rasters.push({ letter, tiles: lidarTiles(look, when), attribution: LIDAR_ATTRIBUTION, maxzoom: 18, minzoom: LIDAR_MINZOOM, over: true, opacity: PICTURE_OPACITY[letter] });
      legend.push({ label: `${key}${when === "newest" ? "" : `, survey nearest ${when}`}; zoom in to see it`, color: look === "trees" ? "#469646" : look === "relief" ? "#9e9e9e" : look === "trees_change" ? "#cd2828" : "#1971c2", shape: "dot" });
    }
    if (on("<")) {
      rasters.push({ letter: "<", tiles: `${typeof location !== "undefined" ? location.origin : ""}/api/v1/congestion/traffic-tiles/{z}/{x}/{y}.png`, attribution: "Live traffic: TomTom",
        maxzoom: 18, over: true, opacity: 0.9 });
      legend.push({ label: "Traffic now: green flowing, orange slow, red queuing (TomTom)", color: "#e03131", shape: "dot" });
    }
    // Global Forest Watch: plant loss alerts (last 90 days) and tree cover lost each year.
    if (on("Ò") && st.watch_forest_alerts !== false) {
      const since = new Date(Date.now() - 90 * 86_400_000).toISOString().slice(0, 10);
      rasters.push({ letter: "Ò", tiles: `https://tiles.globalforestwatch.org/gfw_integrated_dist_alerts/latest/dynamic/{z}/{x}/{y}.png?start_date=${since}&render_type=true_color`,
        attribution: "Plant loss alerts: Global Forest Watch (UMD GLAD DIST and WUR RADD)", maxzoom: 12, over: true, opacity: 0.9 });
      legend.push({ label: "Trees or plants lost in the last 90 days (Global Forest Watch alerts; darker: surer)", color: "#dc6699", shape: "dot" });
    }
    if (on("Ó") && st.watch_forest_alerts !== false) {
      rasters.push({ letter: "Ó", tiles: "https://tiles.globalforestwatch.org/umd_tree_cover_loss/latest/dynamic/{z}/{x}/{y}.png?start_year=2001&render_type=true_color",
        attribution: "Tree cover loss: Hansen/UMD/Google/USGS/NASA, Global Forest Watch", maxzoom: 12, over: true, opacity: 0.85 });
      legend.push({ label: "Tree cover lost since 2001 (trees over 30% cover; includes forestry harvest)", color: "#e45796", shape: "dot" });
    }
    // The sea floor: GEBCO's world depth grid as a shaded picture under the country colours (so only the sea shows),
    // and depth lines worked out here from the relief background's height tiles, over it.
    if (on("À")) {
      rasters.push({ letter: "À", tiles: seaFloorTiles(st.sea_floor_style ?? "colour"), attribution: GEBCO_ATTRIBUTION, maxzoom: 10, opacity: 0.95 });
      legend.push(...SEA_FLOOR_LEGEND.map(([label, c]) => ({ label, color: c, shape: "dot" as const })));
    }
    if (on("Õ")) {
      rasters.push({ letter: "Õ", tiles: depthLineTiles(tileUrl("relief", st)), attribution: "Depth lines: worked out from AWS Terrain Tiles (ETOPO1, GEBCO)",
        over: true, opacity: 0.8, contours: true });
      legend.push({ label: "Depth line (metres below the sea)", color: "#4a4a4a", shape: "outline" });
    }
    // Worked out here: land change and water from the pictures, and what local AI scans spotted.
    if (on("8")) {
      const lc = changeLayer(st);
      rasters.push({ letter: "8", tiles: lc.tiles, attribution: lc.attribution, maxzoom: lc.maxzoom, over: true, opacity: 0.9 });
      legend.push(...CHANGE_LEGEND.map(([label, c]) => ({ label: `${label} (${lc.from}-${lc.to})`, color: c, shape: "dot" as const })).slice(0, 1),
        ...CHANGE_LEGEND.slice(1).map(([label, c]) => ({ label, color: c, shape: "dot" as const })));
    }
    if (on("9")) {
      rasters.push({ letter: "9", tiles: waterTiles(st.spot_water_show ?? "changes"), attribution: "Water: EC JRC / Google, Global Surface Water 1984-2021",
        maxzoom: 13, over: true, opacity: 0.9 });
      legend.push(...WATER_LEGEND.map(([label, c]) => ({ label, color: c, shape: "dot" as const })));
    }
    if (on("0") && spotted) {
      for (const p of spotted) {
        marks.push({ key: `ai:${p.scan}:${p.id}`, lng: p.lon, lat: p.lat, color: p.kind === "check" ? "#c92a2a" : tagColour(p.tag),
          hollow: p.kind === "check" || (p.mark !== "yes" && p.sure < 0.8), r: 5,
          href: `/spotting?tab=scans&scan=${encodeURIComponent(p.scan)}&item=${encodeURIComponent(p.id)}`,
          label: `<b>${esc(p.kind === "check" ? p.name : p.label)}</b>${p.kind === "check" ? `<br/>${esc(p.label)}` : ""}`
            + `<br/>Model ${Math.round(p.sure * 100)}% sure${p.mark === "yes" ? ", you marked it right" : ""}${p.note ? `<br/>${esc(p.note)}` : ""}`
            + "<br/><span class=\"muted\">Click to see the picture and mark it right or wrong</span>" });
      }
      all.ai_spotted = `${spotted.length} shown`;
      if (spotted.length) legend.push({ label: "Spotted by AI (hollow: less sure, red ring: map place looks wrong)", color: "#862e9c", shape: "ring" });
    }
    // Weather on top: forecast fields for the hour on the weather bar, satellite clouds, rain radar.
    rasters.push(...weatherRasters(letters, wx, wxStep, rad));
    if (wx?.run && (forecastFields(letters).length || letters.includes("^"))) all.wx_temp = all.wx_rain = all.wx_cloud = all.wx_wind = all.wx_pressure = all.wx_windlines = wx.steps.length < wx.all_steps.length
      ? `${wx.steps.length} of ${wx.all_steps.length} forecast hours in` : `next ${wx.days} days, ${wx.model_name}`;
    if (wx?.waves.run && hasWaves(letters)) all.wx_waves = all.wx_swell = wx.waves.steps.length < wx.waves.all_steps.length
      ? `${wx.waves.steps.length} of ${wx.waves.all_steps.length} wave steps in` : `next ${wx.days} days, every 6 hours`;
    // How solid each picture layer is: your own choice from the Layers panel, else the layer's usual.
    const fades = st.map_layer_opacity ?? {};
    const shown = rasters.map((r) => (r.letter && fades[r.letter] !== undefined ? { ...r, opacity: fades[r.letter] } : r));
    return { outlines, marks, filters, legend, counts: all, start, end, cwMonth: cw?.month ?? null, areas: withRings(allies?.areas ?? world, ties?.areas ?? []), lines: ties?.lines ?? null, rasters: shown,
      watch: watchIn, historyYear: on("y") ? pastYear : null, newsdesk: ndData, news: news.dots.length || news.badges.length ? news : null,
      newsLabel: `last ${nw.label}` };
  }, [allies, ties, month, cw, adv, stressW, st.advisories_map_by, st.stress_map_by, ev, centres, counts, letters, start, end, minBeds, unsized, world, pastYear, past, pastLabels, spotted, st.spot_change_source, st.spot_change_from, st.spot_change_to, st.spot_water_show, st.sea_floor_style, st.lidar_on, st.lidar_map_year, st.map_tiles, st.map_layer_opacity, wx, wxStep, rad, st.map_hospital_sources, st.map_hospital_kinds, st.map_ships_hidden, st.map_planes_hidden, st.map_cameras_hidden, quakeMin, nd, ndFailed, st.map_newsdesk_min, st.map_newsdesk_hidden, st.map_news_window, flagNames, wu, uc, st.history_ohm, st.history_border_source]); // eslint-disable-line react-hooks/exhaustive-deps
}

const TAG_COLOUR: Record<string, string> = {
  open_pit_mine: "#862e9c", solar_farm: "#f59f00", airport: "#1971c2", port: "#0b7285", dam: "#1c7ed6", greenhouses: "#868e96",
  clearfell: "#e8590c", new_housing: "#c92a2a", industrial: "#495057", pivot_irrigation: "#2b8a3e", burn_scar: "#343a40", oil_gas: "#5c3d2e",
};
const tagColour = (t: string) => TAG_COLOUR[t] ?? "#862e9c";

function inWindow(id: string, p: Record<string, unknown>, start: string, end: string, quakeMin = 0): boolean {
  if (id === "earthquakes") { const d = String(p.date ?? ""); return d >= start && d <= `${end}~` && Number(p.mag ?? 0) >= quakeMin; }
  if (id === "storm_tracks") { const y = Number(p.year); return y >= +start.slice(0, 4) && y <= +end.slice(0, 4); }
  return true;
}

// ----------------------------------------------------------------------------- the panel
const BASE_MAPS: { id: "plain" | "online" | "local"; label: string; gives: string }[] = [
  { id: "plain", label: "Countries only", gives: "No roads, towns or labels under the colours; fastest." },
  { id: "online", label: "Street detail (online)", gives: "Needs the internet; OpenFreeMap tiles." },
  { id: "local", label: "Street detail (this PC)", gives: "Only as far as the map files you made (Settings > Map)." },
];
const LOOKS: { id: "plain" | "relief" | "satellite" | "sharp" | "night" | "landcover"; label: string; gives: string }[] = [
  { id: "plain", label: "Plain", gives: "Just the country colours." },
  { id: "relief", label: "Shaded relief", gives: "Mountains, valleys and sea depths, shaded as if lit from the north-west." },
  { id: "satellite", label: "Satellite (10 m, 2020)", gives: "A cloud-free picture of the whole Earth (Sentinel-2, 2020)." },
  { id: "sharp", label: "Satellite (sharp)", gives: "LINZ aerial photos in New Zealand (down to 7.5 cm; needs your free LINZ key) and Esri World Imagery elsewhere (about 0.5 m, for looking only)." },
  { id: "night", label: "Night lights", gives: "Lights seen from space at night: where people, money and power are." },
  { id: "landcover", label: "Land cover", gives: "What covers the ground at 10 m: trees, grass, crops, built-up land, water (ESA WorldCover)." },
];
// Read from the internet while on (marked "live" in the list).
const LIVE = new Set(["wx_temp", "wx_rain", "wx_cloud", "wx_wind", "wx_pressure", "wx_windlines", "wx_waves", "wx_swell", "air_now", "forecast_skill", "wx_radar", "wx_satellite", "fires_now", "fires_week", "storms_active", "heat_now", "coral_alerts", "smoke", "marine_heat", "live_planes", "live_ships", "live_military", "live_cameras", "your_notes", "live_trains", "road_traffic", "weather_warnings", "advisories", "under_covered", "gps_jamming", "street_photos", "wildlife", "radio", "satellites", "radar_ships", "went_dark", "oil_slicks", "disaster_events", "building_changes", "watched_fields"]);
const ZONE_GROUPS: [string, string][] = [["Tropical", "#1e6eeb"], ["Dry", "#f0a01e"], ["Temperate", "#5abe46"], ["Cold", "#965ac8"], ["Polar", "#aaaaaa"]];
const MADE_SWATCH: Record<string, () => string> = {
  climate_zones: () => "#5abe46", smoke: () => "#b4783c", marine_heat: () => "#e8590c", tree_height: () => "#1b5e20", lidar_trees: () => "#469646", lidar_relief: () => "#9e9e9e", lidar_tree_change: () => "#cd2828", lidar_ground_change: () => "#1971c2",
  newsdesk: () => cssVar("--div-neg-3"), crisiswatch: () => cssVar("--div-neg-3"), advisories: () => "#c92a2a", under_covered: () => "#b42318", stress_now: () => "#f76707", events: () => cssVar("--series-7"), news: () => cssVar("--series-4"),
  history_world: () => cssVar("--series-4"), electricity_mix: () => "#2c4f9e", cartogram: () => "#b5891b",
  land_change: () => "#c92a2a", water_change: () => "#1c7ed6", ai_spotted: () => "#862e9c", sea_floor: () => "#1f5f9e", depth_lines: () => "#4a4a4a",
  wx_temp: () => "#f08246", wx_rain: () => "#2878e6", wx_cloud: () => "#b4bcc6", wx_wind: () => "#3c8cc8",
  wx_pressure: () => "#283040", wx_radar: () => "#1fa34a", wx_satellite: () => "#d0d8e0",
  map_landuse: () => "#f2c14e", map_schools: () => "#ae3ec9", map_fun: () => "#f76707", map_rail: () => "#1971c2", ties: () => "#1c7ed6", sector_routes: () => cssVar("--accent") || cssVar("--series-1"), road_traffic: () => "#e03131", wx_windlines: () => "#1c263a", wx_waves: () => "#3278d2", wx_swell: () => "#6e50c8",
};

// A layer's colour, as its dot and swatch show it.
// The picture layers (tiles drawn over the map) and how solid each is unless you change it. Keep in step
// with the rasters.push calls in useMapMarks and weatherRasters in lib/weather.
export const PICTURE_OPACITY: Record<string, number> = {
  [ALLIANCES_LETTER]: 0.55, // the Alliances and blocs fill
  k: 0.75, x: 0.7, Q: 0.7, X: 0.8, "Ā": 0.85, "ā": 0.9, "Ă": 0.9, "ă": 0.9, "<": 0.9, "Ò": 0.9, "Ó": 0.85, "8": 0.9, "9": 0.9, ":": 0.9, "@": 0.85, "À": 0.95, "Õ": 0.8,
  ...Object.fromEntries(Object.entries(WX_LETTERS).filter(([, f]) => f in WX_OPACITY).map(([l, f]) => [l, WX_OPACITY[f as keyof typeof WX_OPACITY]])),
};

// A slider per picture layer that is on: how solid it is over the map, 0 (gone) to 100%.
function PictureFades({ layers, panel }: { layers: LayerDef[]; panel: string }) {
  const s = useSettings();
  const swipe = useSwipe(panel);
  const fades = s.map_layer_opacity ?? {};
  const pics = layers.filter((m) => m.letter in PICTURE_OPACITY);
  if (!pics.length) return null;
  const put = (letter: string, v: number | null) => {
    const { [letter]: _old, ...rest } = fades;
    void saveSettings({ map_layer_opacity: v === null ? rest : { ...rest, [letter]: v } }).catch(() => undefined);
  };
  return (
    <div className="lp-section lp-fades">
      <div className="lp-label">How solid the pictures are</div>
      {pics.map((m) => {
        const mine = fades[m.letter];
        const v = mine ?? PICTURE_OPACITY[m.letter];
        return (
          <div key={m.letter} className="row small lp-fade">
            <span className="lp-fade-name" title={m.label}><i className="lp-swatch" style={{ background: layerSwatch(m) }} />{m.label}</span>
            <input type="range" min={0} max={1} step={0.05} value={v} aria-label={`How solid ${m.label} is`}
              onChange={(e) => put(m.letter, Number(e.target.value))} />
            <span className="muted lp-fade-pct">{Math.round(v * 100)}%</span>
            <button className="link small" onClick={() => put(m.letter, null)} title={`Back to the usual ${Math.round(PICTURE_OPACITY[m.letter] * 100)}%`}
              style={{ visibility: mine === undefined ? "hidden" : undefined }} tabIndex={mine === undefined ? -1 : undefined}>Reset</button>
          </div>
        );
      })}
      <p className="caption">Lower to see the map or satellite picture underneath. Kept for next time.</p>
      {pics.length >= 2 && (() => {
        const on = !!swipe && pics.some((m) => m.letter === swipe.left) && pics.some((m) => m.letter === swipe.right);
        const left = on ? swipe!.left : pics[0].letter, right = on ? swipe!.right : pics[1].letter;
        const pick = (v: string, side: "left" | "right") => setSwipe(panel, side === "left" ? { left: v, right: v === right ? left : right } : { left: v === left ? right : left, right: v });
        const choose = (v: string, side: "left" | "right") => (
          <select value={v} onChange={(e) => pick(e.target.value, side)} aria-label={side === "left" ? "Left of the handle" : "Right of the handle"}>
            {pics.map((m) => <option key={m.letter} value={m.letter}>{m.label}</option>)}</select>);
        return (
          <div className="small lp-swipe">
            <label><input type="checkbox" checked={on} onChange={(e) => setSwipe(panel, e.target.checked ? { left, right } : null)} /> Swipe two of these</label>
            {on && <div className="row small" style={{ gap: 4, flexWrap: "wrap", marginTop: 4 }}>Left {choose(left, "left")} Right {choose(right, "right")}</div>}
            {on && <p className="caption">Drag the white handle on the map. The right side shows only its picture over the map look; country colours and other layers stay on the left.</p>}
          </div>
        );
      })()}
    </div>
  );
}

export function layerSwatch(m: LayerDef): string {
  return (m.made || MADE_SWATCH[m.id] ? MADE_SWATCH[m.id]?.() : LAYER_STYLE[m.id]?.swatch()) ?? cssVar("--muted");
}

// The compact map's closed Layers panel: a thin strip down the map's right edge with a dot per layer on.
export function LayersRail({ letters, onOpen }: { letters: string; onOpen: () => void }) {
  const on = MAP_LAYERS.filter((m) => letters.includes(m.letter));
  // The colours come from the page's styles, so the strip is drawn once in the browser.
  const [ready, setReady] = useState(false);
  useEffect(() => setReady(true), []);
  if (!on.length || !ready) return null;
  return (
    <button className="lp-rail" onClick={onOpen} title={`Layers on: ${on.map((m) => m.label).join(", ")}. Click to open the Layers panel.`}
      aria-label={`Open the Layers panel (${on.length} on)`}>
      <span className="lp-rail-label">Layers {on.length}</span>
      {on.slice(0, 12).map((m) => <i key={m.letter} className="lp-swatch" style={{ background: layerSwatch(m) }} />)}
    </button>
  );
}

// In the compact look, a layer's own settings (replay, kinds shown, lists) fold out and start closed.
function Fold({ title, children, open = false }: { title: string; children: React.ReactNode; open?: boolean }) {
  const compact = useDensity() === "compact";
  if (!compact) return <>{children}</>;
  return (
    <details className="lp-fold" open={open || undefined}>
      <summary>{title}</summary>
      {children}
    </details>
  );
}

export default function LayersPanel({ panel, dispatch, win, onWin, counts, year, onClose, selection = [], names = new Map(), find = "", indicators = [] }: {
  panel: PanelState; dispatch: (a: Action) => void; win: string; onWin: (w: string) => void; counts: LayerCounts;
  indicators?: Indicator[]; // for the cartogram's Size by
  year: number | null; onClose: () => void; selection?: string[]; names?: Map<string, string>;
  find?: string; // opened from the map key at one layer: its name in the Find box
}) {
  const s = useSettings();
  const [have, setHave] = useState<Map<string, MapLayerInfo> | null>(null);
  const [q, setQ] = useState(find);
  useEffect(() => { if (find) setQ(find); }, [find]);
  const [shut, setShut] = useState<Set<string>>(new Set()); // groups with a layer on that were closed
  const [opened, setOpened] = useState<Set<string>>(new Set()); // groups with nothing on that were opened
  const [waitingOpen, setWaitingOpen] = useState<Set<string>>(new Set());
  const [view, setView] = useState<"layers" | "look">("layers");
  const [playing, setPlaying] = useState(false);
  const [from, to] = windowDates(win || s.map_window, year);
  useEffect(() => { mapLayers().then((l) => setHave(new Map(l.map((x) => [x.layer_id, x])))).catch(() => setHave(new Map())); }, []);
  const set = (letters: string) => dispatch({ type: "panel", id: panel.id, patch: { layers: letters } });
  const setSp = (sp: string) => dispatch({ type: "panel", id: panel.id, patch: { sp } });
  const toggle = (letter: string, on: boolean) => set(MAP_LAYERS.map((m) => m.letter).filter((l) => (l === letter ? on : panel.layers.includes(l))).join(""));
  // Play: a window of the chosen length moved through the last twelve months, a step every second and a half.
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);
  const play = () => {
    if (playing) { if (timer.current) clearInterval(timer.current); setPlaying(false); return; }
    const len = Math.max(7, Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000));
    let t = Date.now() - 365 * 86_400_000;
    const iso = (ms: number) => new Date(ms).toISOString().slice(0, 10);
    setPlaying(true);
    const step = () => {
      const end = Math.min(Date.now(), t + len * 86_400_000);
      onWin(`${iso(t)}~${iso(end)}`);
      if (end >= Date.now()) { if (timer.current) clearInterval(timer.current); setPlaying(false); }
      t += Math.max(7, Math.round(len / 2)) * 86_400_000;
    };
    step();
    timer.current = setInterval(step, 1500);
  };
  const status = (m: LayerDef) => layerStatus(m, s, have);
  const look = (panel.bg || s.map_look) as typeof s.map_look; // the picture under this map (its own, else Settings)
  const words = q.trim().toLowerCase();
  const match = (m: LayerDef) => !words || `${m.label} ${m.hint ?? ""} ${have?.get(m.id)?.description ?? ""}`.toLowerCase().includes(words);
  const onNow = MAP_LAYERS.filter((m) => panel.layers.includes(m.letter));
  const saved = Object.entries(s.map_layer_sets ?? {});
  const saveSet = () => {
    const name = window.prompt("Name this set of layers", "")?.trim();
    if (!name) return;
    saveSettings({ map_layer_sets: { ...(s.map_layer_sets ?? {}), [name]: panel.layers } }).catch(() => undefined);
  };
  const dropSet = (name: string) => {
    const { [name]: _gone, ...rest } = s.map_layer_sets ?? {};
    saveSettings({ map_layer_sets: rest }).catch(() => undefined);
  };
  const swatch = layerSwatch;
  const compact = useDensity() === "compact";
  const pinned = useLayersPinned();
  const custom = /~/.test(win);
  const timedOn = onNow.some((m) => m.timed);
  const groupsShown = LAYER_GROUPS.map((g) => {
    const rows = MAP_LAYERS.filter((m) => m.group === g.id && match(m));
    const ready = rows.filter((m) => status(m).ok || panel.layers.includes(m.letter));
    const waiting = rows.filter((m) => !ready.includes(m));
    return { g, rows, ready, waiting, n: rows.filter((m) => panel.layers.includes(m.letter)).length };
  }).filter((x) => x.rows.length);
  const row = (m: LayerDef) => {
    const st = status(m);
    const checked = panel.layers.includes(m.letter);
    const tip = [m.hint ?? have?.get(m.id)?.description ?? "", st.ok ? st.source : st.why].filter(Boolean).join("\n");
    // A ticked layer's own choices (hexagons, spikes, sea floor look) sit on a line of their own under its name,
    // so they never squeeze the name and its "n in window" count.
    const tools = checked && (m.id === "sea_floor" || (LAYER_STYLE[m.id]?.dot && !LAYER_STYLE[m.id]?.fill) || !!SPIKES[m.id]);
    return (
      <div key={m.letter} className={`lp-row${st.ok ? "" : " off"}`} title={tip}>
        <input type="checkbox" checked={checked} disabled={!st.ok && !checked} onChange={(e) => toggle(m.letter, e.target.checked)}
          aria-label={m.label} id={`lp-${panel.id}-${m.letter}`} />
        <i className="lp-swatch" style={{ background: swatch(m) }} />
        <label htmlFor={`lp-${panel.id}-${m.letter}`} className="lp-name">
          {m.label}
          {m.timed && <span className="lp-tag" title="Follows the time window">timed</span>}
          {m.age && <span className="lp-tag" title="How old its satellite pictures are">{m.age}</span>}
          {LIVE.has(m.id) && <span className="lp-tag" title="Read from the internet while it is on">live</span>}
          {(LAYER_STYLE[m.id]?.fetch === "window" || bigNow.has(m.id)) && !["night", "arctic_routes", "sea_ice", "borders_then"].includes(m.id) && <span className="lp-tag" title="Big: read for the area in view as you move">big</span>}
          {!st.ok && <small className="muted">{st.why}</small>}
          {checked && counts[m.id] ? <small className="muted">{counts[m.id]}</small> : null}
        </label>
        <span className="lp-row-end">
          {DETAIL_LAYERS.has(m.id) && <Link className="small lp-details" href={detailsHref(m.id)} title={`${m.label}: counts by country, sizes and every item`}>Details</Link>}
        </span>
        {tools && <span className="lp-row-tools">
          {checked && ["lidar_trees", "lidar_relief", "lidar_tree_change", "lidar_ground_change"].includes(m.id) && (
            <select className="small" value={s.lidar_map_year ?? "newest"} aria-label="Laser survey year" title="Which survey: the newest at each place, or the one nearest a year (the Then year bar wins while it is on)"
              onChange={(e) => saveSettings({ lidar_map_year: e.target.value }).catch(() => undefined)}>
              <option value="newest">Newest survey</option>
              {Array.from({ length: 2027 - 2005 + 1 }, (_, k) => String(2027 - k)).map((y) => <option key={y} value={y}>Nearest {y}</option>)}
            </select>
          )}
          {checked && m.id === "sea_floor" && (
            <select className="small" value={s.sea_floor_style ?? "colour"} aria-label="Sea floor look" title="Colours by depth, or grey shading that shows the shapes most plainly"
              onChange={(e) => saveSettings({ sea_floor_style: e.target.value as "colour" | "grey" }).catch(() => undefined)}>
              {SEA_FLOOR_STYLES.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
            </select>
          )}
          {checked && LAYER_STYLE[m.id]?.dot && !LAYER_STYLE[m.id]?.fill && <HexPick id={m.id} label={m.label} mine={panel.hx.includes(m.letter)}
            onMine={(on) => dispatch({ type: "panel", id: panel.id, patch: { hx: on ? `${panel.hx}${m.letter}` : panel.hx.replace(m.letter, "") } })} />}
          {checked && LAYER_STYLE[m.id]?.dot && !LAYER_STYLE[m.id]?.fill && <HexNumberPick id={m.id} label={m.label} />}
          {checked && SPIKES[m.id] && <SpikeSwitch on={panel.sp.includes(m.letter)} label={m.label} onChange={(v) => setSp(flipSpike(panel.sp, m.letter, v))} />}
        </span>}
      </div>
    );
  };
  return (
    <aside className="layers-panel" aria-label="Layers">
      <div className="lp-head">
        <h2>Layers</h2>
        <Link className="small" href="/layers" title="Every layer counted by country, with sizes">All in detail</Link>
        <span className="spacer" />
        {compact && (
          <button className={`small lp-pin${pinned ? " on" : ""}`} aria-pressed={pinned} onClick={() => setLayersPinned(!pinned)}
            title={pinned ? "Pinned: the map moves over to make room, and the panel stays open. Click to let it open over the map and close when you click the map."
              : "Pin: keep this panel open beside the map (the map moves over) instead of over it, closing when you click the map"}>
            {pinned ? "Pinned" : "Pin"}
          </button>
        )}
        <button className="small" onClick={onClose} aria-label="Close the layers panel">Close</button>
      </div>
      <div className="seg lp-tabs" role="tablist">
        <button role="tab" aria-selected={view === "layers"} className={view === "layers" ? "on" : ""} onClick={() => setView("layers")}>Layers</button>
        <button role="tab" aria-selected={view === "look"} className={view === "look" ? "on" : ""} onClick={() => setView("look")}>Map look</button>
      </div>

      {view === "look" ? (
        <>
          <div className="lp-section">
        <div className="lp-label">Base map <span className="muted">pick one</span></div>
        <div className="lp-base" role="radiogroup" aria-label="Base map">
          {BASE_MAPS.map((b) => (
            <label key={b.id} className={`lp-set${s.base_map === b.id ? " on" : ""}`} title={b.gives}>
              <input type="radio" name={`base-${panel.id}`} checked={s.base_map === b.id} onChange={() => saveSettings({ base_map: b.id }).catch(() => undefined)} />
              {b.label}
            </label>
          ))}
        </div>
        <p className="caption">{BASE_MAPS.find((b) => b.id === s.base_map)?.gives}</p>
      </div>

          <div className="lp-section">
        <div className="lp-label">Shape</div>
        <div className="lp-look-opts">
          <label className="small"><input type="checkbox" checked={s.plain_map_borders} onChange={(e) => saveSettings({ plain_map_borders: e.target.checked }).catch(() => undefined)} /> Country borders with &quot;None (plain map)&quot;</label>
          <label className="small"><input type="checkbox" checked={s.map_globe} onChange={(e) => saveSettings({ map_globe: e.target.checked }).catch(() => undefined)} /> Globe (drag to spin; the globe button on the map does the same)</label>
          {s.map_globe && (<>
            <label className="small"><input type="checkbox" checked={s.globe_space} onChange={(e) => saveSettings({ globe_space: e.target.checked }).catch(() => undefined)} /> Space look (dark sky, blue glow and land)</label>
            <label className="small"><input type="checkbox" checked={s.globe_grid} onChange={(e) => saveSettings({ globe_grid: e.target.checked }).catch(() => undefined)} /> Grid lines</label>
          </>)}
          <label className="small" title="Off: no Tour bar on the main map, so no flying round today's stories or the wars. Also in Settings > Maps."><input type="checkbox" checked={s.map_tour !== false} onChange={(e) => saveSettings({ map_tour: e.target.checked }).catch(() => undefined)} /> Tour bar (today&apos;s stories, wars) on the main map</label>
        </div>
      </div>

          <div className="lp-section">
        <div className="lp-label">Style <span className="muted">this map only</span></div>
        <div className="lp-base lp-look" role="radiogroup" aria-label="Map style">
          {MAP_STYLES.map((b) => {
            const shown = panelStyle(panel.ms, s.map_style_default);
            return (
              <label key={b.id || "light"} className={`lp-set${shown === b.id ? " on" : ""}`} title={b.gives}>
                <input type="radio" name={`style-${panel.id}`} checked={shown === b.id}
                  onChange={() => dispatch({ type: "panel", id: panel.id, patch: { ms: b.id || "light" } })} />
                {b.label}
              </label>
            );
          })}
        </div>
        <p className="caption">{MAP_STYLES.find((b) => b.id === panelStyle(panel.ms, s.map_style_default))?.gives} A picture background below keeps its own sea and land.</p>
      </div>

          <div className="lp-section">
        <div className="lp-label">Background <span className="muted">this map only</span></div>
        <div className="lp-base lp-look" role="radiogroup" aria-label="Background">
          {LOOKS.map((b) => (
            <label key={b.id} className={`lp-set${look === b.id ? " on" : ""}`} title={b.gives}>
              <input type="radio" name={`look-${panel.id}`} checked={look === b.id}
                onChange={() => dispatch({ type: "panel", id: panel.id, patch: { bg: b.id === s.map_look ? "" : b.id } })} />
              {b.label}
            </label>
          ))}
        </div>
        <p className="caption">{LOOKS.find((b) => b.id === look)?.gives}{" "}
          {panel.bg && panel.bg !== s.map_look ? (<>
            New maps open on {LOOKS.find((b) => b.id === s.map_look)?.label ?? "Plain"}.{" "}
            <button type="button" className="link" onClick={() => saveSettings({ map_look: look }).then(() => dispatch({ type: "panel", id: panel.id, patch: { bg: "" } })).catch(() => undefined)}>
              Open new maps on this</button>{" · "}
            <button type="button" className="link" onClick={() => dispatch({ type: "panel", id: panel.id, patch: { bg: "" } })}>Back to the usual</button>
          </>) : <>The usual for new maps (Settings &gt; Maps).</>}
        </p>
        {look === "relief" && (
          <div className="lp-look-opts">
            <label className="small">Style{" "}
              <select value={s.relief_style} onChange={(e) => saveSettings({ relief_style: e.target.value as typeof s.relief_style }).catch(() => undefined)}>
                <option value="classic">Height colours</option><option value="grey">Grey</option><option value="satellite">Over satellite</option>
              </select>
            </label>
            <label className="small">Shading{" "}
              <input type="range" min={0} max={1} step={0.05} value={s.relief_shading}
                onChange={(e) => saveSettings({ relief_shading: Number(e.target.value) }).catch(() => undefined)} />
            </label>
          </div>
        )}
        {look === "night" && (
          <div className="lp-look-opts">
            <label className="small">Lights of{" "}
              <select value={s.night_year} onChange={(e) => saveSettings({ night_year: e.target.value as typeof s.night_year }).catch(() => undefined)}>
                <option value="2016">2016 (yearly picture)</option><option value="2012">2012 (yearly picture)</option><option value="latest">Last night (clouds and moonlight show)</option>
              </select>
            </label>
          </div>
        )}
        {look === "landcover" && (
          <div className="lp-look-opts">
            <label className="small">Year{" "}
              <select value={s.land_cover_year} onChange={(e) => saveSettings({ land_cover_year: e.target.value as typeof s.land_cover_year }).catch(() => undefined)}>
                <option value="2021">2021</option><option value="2020">2020</option>
              </select>
            </label>
            <div className="legend small">{LAND_COVER.map(([n, c]) => <span key={n} className="legend-item"><i style={{ background: c }} />{n}</span>)}</div>
          </div>
        )}
        {look !== "plain" && (
          <div className="lp-look-opts">
            <label className="small">Country colours{" "}
              <input type="range" min={0} max={1} step={0.05} value={s.map_colours_over}
                onChange={(e) => saveSettings({ map_colours_over: Number(e.target.value) }).catch(() => undefined)} />
            </label>
            <label className="small"><input type="checkbox" checked={s.map_3d} onChange={(e) => saveSettings({ map_3d: e.target.checked }).catch(() => undefined)} /> 3D (tilt with right-drag)</label>
          </div>
        )}
        <p className="caption"><Link href="/settings#maps">Saved copies</Link> make these quick and work offline; <Link href="/shapes">Map shapes</Link> has true size and the equal-area map (the cartogram is also a layer: Countries sized by a figure); <Link href="/regions">Regions inside a country</Link> maps US states and counties and New Zealand's regions.</p>
      </div>

        </>
      ) : (
        <>
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a layer (hospitals, quakes, cables…)"
            aria-label="Find a layer" className="lp-find" />

          <div className="lp-section">
            <div className="lp-label">On now ({onNow.length}){onNow.length > 1 && <button className="link small" style={{ marginLeft: 8 }} onClick={() => set("")}>All off</button>}</div>
            {onNow.length === 0 ? <p className="caption">None: tick a layer below or pick a quick set.</p> : (
              <div className="chips-row">
                {onNow.map((m) => (
                  <span key={m.letter} className="chip lp-chip">
                    <i className="lp-swatch" style={{ background: swatch(m) }} />{m.label}
                    <button aria-label={`Turn off ${m.label}`} onClick={() => toggle(m.letter, false)}>×</button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <PictureFades layers={onNow} panel={panel.id} />

          {timedOn && (
            <Fold title={`Time window: ${from} to ${to}`}>
            <div className="lp-section lp-window">
        <div className="lp-label">Time window for timed layers <span className="muted">{from} to {to}</span></div>
        <div className="seg" role="group" aria-label="Time window">
          {WINDOWS.map((w) => (
            <button key={w.id} className={(win || s.map_window) === w.id ? "on" : ""} aria-pressed={(win || s.map_window) === w.id}
              onClick={() => onWin(w.id === s.map_window ? "" : w.id)}
              title={w.id === "year" ? (year ? `${year}, the year the country colours show` : "Last year (the map shows no country colours, so no colour year)") : undefined}>
              {w.id === "year" && !year ? "Last year" : w.label}</button>
          ))}
        </div>
        {wholeYear(from, to) !== null && (() => {
          const y = wholeYear(from, to)!;
          const now = new Date().getUTCFullYear();
          const goTo = (n: number) => onWin(`${n}-01-01~${n}-12-31`);
          return (
            <div className="row small lp-dates" role="group" aria-label="Year">
              <button className="small" onClick={() => goTo(y - 1)} aria-label="The year before">‹ {y - 1}</button>
              <b>{y}</b>
              <button className="small" onClick={() => goTo(y + 1)} disabled={y >= now} aria-label="The year after">{y + 1} ›</button>
            </div>
          );
        })()}
        <div className="row small lp-dates">
          <label>From <input type="date" value={from} max={to} onChange={(e) => e.target.value && onWin(`${e.target.value}~${to}`)} /></label>
          <label>to <input type="date" value={to} min={from} onChange={(e) => e.target.value && onWin(`${from}~${e.target.value}`)} /></label>
          <button className="small" onClick={play} title="Move this window through the last twelve months">{playing ? "❚❚ Stop" : "▶ Play"}</button>
          {custom && !playing && <button className="link small" onClick={() => onWin("")}>Back to {WINDOWS.find((w) => w.id === s.map_window)?.label}</button>}
        </div>
        <p className="caption">One window for events, news, earthquakes and storms on every map on this page. Older items in the window are fainter.</p>
      </div>
            </Fold>
          )}
          {panel.layers.includes(FARM_LETTER) && (
            <Fold title="Crops and animals: what to show" open={find.startsWith("Crops") || !panel.fa}>
              <FarmPick token={panel.fa} onChange={(fa) => dispatch({ type: "panel", id: panel.id, patch: { fa } })} />
            </Fold>
          )}
          {panel.layers.includes(WGRID_LETTER) && (
            <Fold title="Weather by month: what the squares show" open={find.startsWith("Weather by month")}>
              <WeatherGridPick />
            </Fold>
          )}
          {panel.layers.includes(TIES_LETTER) && (
            <Fold title="Lines from a country: which country, and what" open={find.startsWith("Lines from")}>
              <TiesPick />
            </Fold>
          )}
          {panel.layers.includes(ALLIANCES_LETTER) && (
            <Fold title="Alliances and blocs: which groups" open={find.startsWith("Alliances")}>
              <BlocPick />
            </Fold>
          )}
          {panel.layers.includes(CARTO_LETTER) && (
            <Fold title="Cartogram: size by, shape and colours" open={find.startsWith("Cartogram")}>
              <CartoPick token={panel.cg} indicators={indicators} onChange={(cg) => dispatch({ type: "panel", id: panel.id, patch: { cg } })} />
            </Fold>
          )}
          {(onNow.some((m) => SPIKES[m.id]) || panel.sp || panel.indicator) && (
            <Fold title="Spikes instead of dots" open={find.startsWith("Spikes") || !!panel.sp}>
              <SpikePick sp={panel.sp} on={onNow} hasFigure={!!panel.indicator && panel.indicator !== NO_INDICATOR} onChange={setSp} />
            </Fold>
          )}
          {panel.layers.includes("y") && <Fold title="History mode (Then): past layers" open><ThenLayers letters={panel.layers} hx={panel.hx}
            onHx={(hx) => dispatch({ type: "panel", id: panel.id, patch: { hx } })} /></Fold>}
          {(panel.layers.includes("S") || panel.layers.includes("F")) && (
            <Fold title={`${panel.layers.includes("S") && panel.layers.includes("F") ? "Ships and planes" : panel.layers.includes("S") ? "Ships" : "Planes"} now: replay and kinds shown`}>
              <ShipsTime ships={panel.layers.includes("S")} planes={panel.layers.includes("F")} />
            </Fold>
          )}
          {panel.layers.includes("F") && <Fold title="Planes now, by type"><Kinds title="Planes now, by type" groups={PLANE_GROUPS} href="/live?tab=planes" /></Fold>}
          {onNow.some((m) => PLACE_LOOK[m.id]) && <Fold title="Places: symbols, real size and outlines"><PlaceLookToggles names={onNow.filter((m) => PLACE_LOOK[m.id]).map((m) => m.label)} /></Fold>}
          {panel.layers.includes("+") && (
            <Fold title="Land use: kinds shown">
            <div className="lp-section">
              <div className="lp-label">Land use: kinds shown</div>
              <KindChips setting="map_landuse_hidden" groups={LAND_USE.map((u) => ({ id: u.id, label: u.label, color: u.color, title: u.kinds.join(", ").replace(/_/g, " ") }))} />
              <p className="caption">From the map detail: only what OpenStreetMap has mapped, clearer as you zoom in.</p>
            </div>
            </Fold>)}
          {panel.layers.includes("h") && <Fold title="Hospitals: lists and kinds shown"><HospitalPick /></Fold>}
          {panel.layers.includes(CITY3D_LETTER) && <Fold title="Cities you can open in 3D: colour and size"><City3dPick /></Fold>}
          {panel.layers.includes("q") && <Fold title="Earthquakes: size and lists"><QuakePick selection={selection} names={names} from={from} to={to} /></Fold>}
          {panel.layers.includes("-") && <Fold title="Cameras: kinds shown"><CameraKinds /></Fold>}
          {(panel.layers.includes(NEWSDESK_LETTER) || panel.layers.includes("n") || panel.layers.includes("3")) && <Fold title="News: how far back"><NewsWindowPick /></Fold>}
          {panel.layers.includes(NEWSDESK_LETTER) && <Fold title="Newsdesk stories: score and themes"><NewsdeskPick /></Fold>}

          <Fold title="Quick sets">
          <div className="lp-section">
            <div className="lp-label">Quick sets</div>
            <div className="chips-row lp-quick">
              {QUICK_SETS.map((qs) => (
                <button key={qs.name} className={`chip${panel.layers === qs.letters ? " on" : ""}`} onClick={() => set(qs.letters)} title={qs.hint}
                  aria-pressed={panel.layers === qs.letters}>{qs.name}</button>
              ))}
              {saved.map(([name, letters]) => (
                <span key={name} className={`chip mine${panel.layers === letters ? " on" : ""}`}
                  title={MAP_LAYERS.filter((m) => letters.includes(m.letter)).map((m) => m.label).join(", ")}>
                  <button className="link" onClick={() => set(letters)}>{name}</button>
                  <button aria-label={`Delete the set ${name}`} onClick={() => dropSet(name)}>×</button>
                </span>
              ))}
              <button className="chip" onClick={saveSet} disabled={!panel.layers} title="Keep the layers on now as a set of your own">+ Save</button>
            </div>
          </div>
          </Fold>

          {groupsShown.map(({ g, rows, ready, waiting, n }) => {
            const open = !!words || n > 0 ? !shut.has(g.id) || !!words : opened.has(g.id);
            const flip = () => {
              if (n > 0 || words) setShut((cur) => { const x = new Set(cur); if (x.has(g.id)) x.delete(g.id); else x.add(g.id); return x; });
              else setOpened((cur) => { const x = new Set(cur); if (x.has(g.id)) x.delete(g.id); else x.add(g.id); return x; });
            };
            const showWaiting = waitingOpen.has(g.id) || !!words;
            return (
              <div key={g.id} className="lp-group">
                <button className="lp-group-head" aria-expanded={open} onClick={flip}>
                  <span>{g.label} {open ? "▾" : "▸"}</span><span className="muted small">{n} of {rows.length} on</span>
                </button>
                {open && ready.map(row)}
                {open && waiting.length > 0 && (showWaiting ? waiting.map(row) : (
                  <button className="link small lp-waiting" onClick={() => setWaitingOpen((cur) => new Set(cur).add(g.id))}>
                    {waiting.length} not loaded yet ▸</button>
                ))}
              </div>
            );
          })}
          {words && !groupsShown.length && <p className="caption">No layer matches &quot;{q}&quot;.</p>}

          <p className="caption">
            Hover a layer for where it comes from. The opening map turns on {MAP_LAYERS.filter((m) => s.map_open_layers.includes(m.letter)).map((m) => m.label).join(", ") || "no layers"}:
            {" "}<Link href="/settings#briefing">change in Settings</Link>.
          </p>
        </>
      )}
    </aside>
  );
}

// The lists the Hospitals layer is merged from, as each dot's "found" names them.
// Settings keep the keys (worldmodel_contract.health SOURCES); dots name the lists.
export const HOSPITAL_LISTS = ["wikidata", "osm", "overture", "national"];
const HOSPITAL_LIST_NAME: Record<string, string> = { wikidata: "Wikidata", osm: "OpenStreetMap", overture: "Overture", national: "Official lists" };
const HOSPITAL_KINDS: [string, string, string][] = [
  ["hospital", "Likely hospitals", "Beds of 50 or more, a hospital word in the name, or listed by Wikidata, an official list or with an emergency department"],
  ["unsure", "Not sure", "Called a hospital by OpenStreetMap or Overture with nothing else to go on (often no name)"],
  ["clinic", "Likely clinics", "Fewer than 20 beds, or a clinic, health post, dental, dialysis or office word in the name (诊所, 卫生院, puskesmas...)"],
];

// The lists and likely kinds ticked, from Settings (anything unknown left out).
function hospitalPicks(s: { map_hospital_sources?: string; map_hospital_kinds?: string }) {
  const pick = (v: string | undefined, fallback: string, known: string[]) => (v ?? fallback).split(",").filter((x) => known.includes(x));
  return { lists: pick(s.map_hospital_sources, HOSPITAL_LISTS.join(","), HOSPITAL_LISTS),
           kinds: pick(s.map_hospital_kinds, "hospital", HOSPITAL_KINDS.map((k) => k[0])) };
}

// Hospitals: which lists and which likely kinds the layer shows, on every map (saved in Settings).
function HospitalPick() {
  const { lists, kinds } = hospitalPicks(useSettings());
  const flip = (have: string[], x: string, all: string[]) => all.filter((a) => (a === x ? !have.includes(a) : have.includes(a))).join(",");
  return (
    <div className="lp-section">
      <div className="lp-label">Hospitals: lists shown</div>
      <div className="chips-row">
        {HOSPITAL_LISTS.map((l) => (
          <label key={l} className="small" style={{ marginRight: 10 }}>
            <input type="checkbox" checked={lists.includes(l)} onChange={() => saveSettings({ map_hospital_sources: flip(lists, l, HOSPITAL_LISTS) })} /> {HOSPITAL_LIST_NAME[l]}
          </label>))}
      </div>
      <div className="lp-label">Kinds shown</div>
      <div className="chips-row">
        {HOSPITAL_KINDS.map(([k, label, why]) => (
          <label key={k} className="small" style={{ marginRight: 10 }} title={why}>
            <input type="checkbox" checked={kinds.includes(k)}
              onChange={() => saveSettings({ map_hospital_kinds: flip(kinds, k, HOSPITAL_KINDS.map((x) => x[0])) })} /> {label}
          </label>))}
      </div>
      <p className="caption">A hospital two lists share shows if either is ticked. Solid dots are likely hospitals, pale ones unsure,
        rings likely clinics (only likely hospitals are ticked at first); hover a kind for how it is told. <Link href="/layers/hospitals?tab=sizes">Details</Link> has counts by list.</p>
    </div>
  );
}

// How far back the news layers reach (Newsdesk stories, News watch, war updates), on every map (saved in Settings).
function NewsWindowPick() {
  const cur = newsWindow(useSettings().map_news_window).id;
  return (
    <div className="lp-section">
      <div className="lp-label">News from the last</div>
      <div className="seg" role="group" aria-label="How far back the news layers reach">
        {NEWS_WINDOWS.map((w) => <button key={w.id} className={cur === w.id ? "on" : ""} aria-pressed={cur === w.id}
          onClick={() => saveSettings({ map_news_window: w.id }).catch(() => undefined)}>{w.label}</button>)}
      </div>
      <p className="caption">For Newsdesk stories, News watch and war updates together; other timed layers keep the map's own period.
        Newsdesk keeps about four or five days of stories and war updates only the last 24 hours, so the longer choices add
        nothing more for them. News watch can reach no further back than the map's own period.</p>
    </div>
  );
}

// Newsdesk stories: the lowest Newsdesk score shown and the themes shown, on every map (saved in Settings).
const ND_MINS = [0, 20, 40, 60];
function NewsdeskPick() {
  const min = useSettings().map_newsdesk_min ?? 0;
  return (
    <div className="lp-section">
      <div className="lp-label">Newsdesk stories: lowest score shown</div>
      <div className="seg" role="group" aria-label="Lowest Newsdesk score shown">
        {ND_MINS.map((m) => <button key={m} className={min === m ? "on" : ""} aria-pressed={min === m}
          onClick={() => saveSettings({ map_newsdesk_min: m }).catch(() => undefined)}>{m === 0 ? "All" : `${m}+`}</button>)}
      </div>
      <p className="caption">Newsdesk's 0-100 score: how many outlets, countries, languages and sides carry a story, how fast it grows and how long it lasts.</p>
      <div className="lp-label">Themes shown</div>
      <KindChips setting="map_newsdesk_hidden" groups={ND_THEMES.map((t) => ({ id: t.id, label: t.label, color: themeColor(t.id) }))} />
      <p className="caption">A story with several themes takes the colour of its first theme shown, and hides only when all its themes are hidden.</p>
    </div>
  );
}

// Earthquakes: the smallest magnitude shown on every map (saved in Settings), and for each selected
// country its quakes in the time window, biggest or newest first, with the full list on the layer's page.
const QUAKE_MINS = [3, 4.5, 5, 6, 7];
function QuakePick({ selection, names, from, to }: { selection: string[]; names: Map<string, string>; from: string; to: string }) {
  const min = useSettings().map_quake_min ?? 4.5;
  const [sort, setSort] = useState<"size" | "date">("size");
  const [who, setWho] = useState("");
  const country = selection.includes(who) ? who : selection[0] ?? "";
  const [got, setGot] = useState<{ rows: LayerItem[]; total: number } | null>(null);
  useEffect(() => {
    if (!country) { setGot(null); return; }
    let live = true;
    setGot(null);
    layerApi.items("earthquakes", { country, sort, limit: 15, min_size: min, date_from: from, date_to: to })
      .then((r) => live && setGot(r)).catch(() => live && setGot({ rows: [], total: 0 }));
    return () => { live = false; };
  }, [country, sort, min, from, to]);
  const name = names.get(country) ?? country;
  const full = `/layers/earthquakes?tab=items&country=${encodeURIComponent(country)}&sort=${sort}&min=${min}&from=${from}&to=${to}`;
  return (
    <div className="lp-section">
      <div className="lp-label">Earthquakes: smallest shown</div>
      <div className="seg" role="group" aria-label="Smallest magnitude shown">
        {QUAKE_MINS.map((m) => <button key={m} className={min === m ? "on" : ""} aria-pressed={min === m}
          onClick={() => saveSettings({ map_quake_min: m }).catch(() => undefined)}>{m}+</button>)}
      </div>
      <p className="caption">Below 6 only since 2016; below 4.5 only around New Zealand (GeoNet).</p>
      {!country ? <p className="caption">Pick a country (shift-click it on the map or use the box above) to list its earthquakes.</p> : (
        <>
          <div className="lp-label" style={{ display: "flex", gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
            {selection.length > 1
              ? <select value={country} onChange={(e) => setWho(e.target.value)} aria-label="Country">
                  {selection.map((c) => <option key={c} value={c}>{names.get(c) ?? c}</option>)}</select>
              : <span>{name}</span>}
            <span className="muted">{got ? `${got.total.toLocaleString()} of ${min}+ in the window` : "…"}</span>
          </div>
          <div className="seg" role="group" aria-label="Order">
            <button className={sort === "size" ? "on" : ""} aria-pressed={sort === "size"} onClick={() => setSort("size")}>Biggest first</button>
            <button className={sort === "date" ? "on" : ""} aria-pressed={sort === "date"} onClick={() => setSort("date")}>Newest first</button>
          </div>
          {got && got.rows.length > 0 && (
            <table className="small lp-quakes"><tbody>{got.rows.map((r) => (
              <tr key={r.item_id}>
                <td style={{ textAlign: "right" }}><b>{r.size?.toFixed(1)}</b></td>
                <td style={{ whiteSpace: "nowrap" }}>{String(r.fields.date ?? "")}</td>
                <td>{r.url ? <a href={r.url} target="_blank" rel="noreferrer">{placeOf(r.name)}</a> : placeOf(r.name)}</td>
              </tr>))}</tbody></table>
          )}
          {got && got.total === 0 && <p className="caption">None of {min}+ in {name} from {from} to {to}.</p>}
          <Link className="small" href={full}>Full list for {name}{got && got.total > got.rows.length ? ` (all ${got.total.toLocaleString()})` : ""}</Link>
        </>
      )}
    </div>
  );
}
const placeOf = (title: string) => title.replace(/^M\s*[\d.]+\s*-\s*/, "");

function hiddenFilter(hidden?: string): unknown[] | null {
  const off = (hidden ?? "").split(",").filter(Boolean);
  return off.length ? ["!", ["in", ["coalesce", ["get", "group"], "unknown"], ["literal", off]]] : null;
}

// Coloured chips for a layer's kinds; clicking one hides or shows that kind on the map (kept in settings).
// One setting can hold several rows of chips (the Cameras layer's kinds and owners): each row
// changes only its own ids.
type ChipSetting = "map_ships_hidden" | "map_planes_hidden" | "map_cameras_hidden" | "map_landuse_hidden" | "map_newsdesk_hidden";
function KindChips({ groups, setting, caption = true }: { groups: { id: string; label: string; color?: string; title?: string }[]; setting: ChipSetting; caption?: boolean }) {
  const all = (useSettings()[setting] ?? "").split(",").filter(Boolean);
  const mine = new Set(groups.map((g) => g.id));
  const hidden = all.filter((x) => mine.has(x));
  const save = (v: string[]) => saveSettings({ [setting]: [...all.filter((x) => !mine.has(x)), ...v].join(",") });
  const only = (id: string) => save(groups.map((g) => g.id).filter((x) => x !== id));
  return (
    <>
      <div className="chips-row">
        {groups.map((g) => {
          const off = hidden.includes(g.id);
          return (
            <button key={g.id} className="chip small" aria-pressed={!off} style={{ opacity: off ? 0.45 : 1, textDecoration: off ? "line-through" : undefined }}
              title={`${g.title ? `${g.title}. ` : ""}${off ? "Hidden: click to show. Shift-click to show only this one." : "Click to hide. Shift-click to show only this one."}`}
              onClick={(e) => e.shiftKey ? only(g.id) : save(off ? hidden.filter((x) => x !== g.id) : [...hidden, g.id])}>
              {g.color && <i style={{ background: g.color, display: "inline-block", width: 8, height: 8, borderRadius: 4, marginRight: 4 }} />}{g.label}
            </button>);
        })}
      </div>
      {caption && <p className="caption">Click a kind to hide or show it; shift-click to show only that kind.
        {hidden.length ? <> {hidden.length} hidden. <button className="link small" onClick={() => save([])}>Show all</button></> : null}</p>}
    </>
  );
}

// The Cameras layer: switch kinds of camera, and whose cameras, on and off; the camera wall.
function CameraKinds() {
  const s = useSettings();
  const hidden = (s.map_cameras_hidden ?? "").split(",").filter(Boolean);
  const wall = useCameraWall();
  return (
    <div className="lp-section">
      <div className="lp-label">Cameras</div>
      <div className="caption" style={{ margin: "2px 0" }}>Kind</div>
      <KindChips setting="map_cameras_hidden" caption={false}
        groups={[...Object.entries(CAMERA_KIND).map(([id, k]) => ({ id, label: k.label, color: k.color })),
          { id: "offline", label: "Offline", title: "Cameras their owner marks offline (hollow dots)" }]} />
      <div className="caption" style={{ margin: "4px 0 2px" }}>Whose</div>
      <KindChips setting="map_cameras_hidden" caption={false}
        groups={CAMERA_SOURCE.map((x) => ({ id: x.id, label: x.label, title: x.name }))} />
      <p className="caption">Click to hide or show; shift-click to show only that one.
        {hidden.length ? <> {hidden.length} hidden. <button className="link small" onClick={() => saveSettings({ map_cameras_hidden: "" })}>Show all</button></> : null}
        {" "}Click a camera for its picture; <b>Add to wall</b> on its card (or ctrl-click the dot) puts it on the camera wall, to watch several at once
        {wall.length ? <> ({wall.length} on the wall. <button className="link small" onClick={() => showCameraWall(true)}>Show the wall</button>)</> : null}.</p>
    </div>
  );
}

// Symbols in place dots, and places at their real size close in (also in Settings > Map page).
function PlaceLookToggles({ names }: { names: string[] }) {
  const s = useSettings();
  const real = s.map_real_size === true;
  return (
    <div className="lp-section">
      <div className="lp-label">{names.join(", ")}: how they look</div>
      <div className="row small" style={{ gap: 12, flexWrap: "wrap" }}>
        <label title="An anchor, plane, cross, cap, star or bolt in each dot once zoomed in a little; the dot is made big enough to hold it">
          <input type="checkbox" checked={s.map_place_icons !== false} onChange={(e) => saveSettings({ map_place_icons: e.target.checked }).catch(() => undefined)} /> Symbols</label>
        <label title="Zoomed in to about a city, ports, airports, hospitals and universities grow to about their real size over the site">
          <input type="checkbox" checked={real} onChange={(e) => saveSettings({ map_real_size: e.target.checked }).catch(() => undefined)} /> Real size close in</label>
        <label title="Zoomed in, each site's grounds as the map draws them, tinted in the layer's colour (ports: industrial land next to the port; power plants: their grounds from OpenStreetMap, coloured by kind of plant); needs map detail, not Countries only (power plant grounds work without it)">
          <input type="checkbox" checked={s.map_site_outlines !== false} onChange={(e) => saveSettings({ map_site_outlines: e.target.checked }).catch(() => undefined)} /> Site outlines</label>
      </div>
      <p className="caption">Dots stay sized by how busy each place is.
        {real ? " Close in, sizes are estimates (airports from their longest runway, hospitals from beds, ports from ship calls or harbour size, universities from students) and a big site covers the street names under it; military bases and power plants keep their dot." : ""}</p>
    </div>
  );
}

// Flags beside planes and logos beside airliners once zoomed in (also in Settings > Transport).
function PlaneBadgeToggles() {
  const s = useSettings();
  return (
    <div className="row small" style={{ gap: 12 }}>
      <label title="Each plane's flag (the country that issued its transponder address) beside it when zoomed in">
        <input type="checkbox" checked={s.planes_badges !== false} onChange={(e) => saveSettings({ planes_badges: e.target.checked }).catch(() => undefined)} /> Flags</label>
      <label title="The airline's logo beside airliners when zoomed in, and in the Planes table and card">
        <input type="checkbox" checked={s.planes_logos !== false} onChange={(e) => saveSettings({ planes_logos: e.target.checked }).catch(() => undefined)} /> Airline logos</label>
      <span className="caption">shown when zoomed in</span>
    </div>
  );
}

function Kinds({ title, groups, href }: { title: string; groups: { id: string; label: string; color: string }[]; href: string }) {
  return (
    <div className="lp-section">
      <div className="lp-label">{title} <Link className="small" href={href}>Table</Link></div>
      <KindChips groups={groups} setting="map_planes_hidden" />
      <PlaneBadgeToggles />
      <p className="caption">Shapes point where each is heading. Click one for where it came from and where it is going.</p>
    </div>
  );
}

// The Ships and Planes layers' time: now, or any time since they were first saved (Settings > Transport).
function ShipsTime({ ships, planes }: { ships: boolean; planes: boolean }) {
  const st = useShipStatus(ships);
  const pst = usePlaneStatus(planes);
  const at = useShipsAt();
  const [playing, setPlaying] = useState(false);
  const firsts = [ships ? st?.first : null, planes ? pst?.first : null].filter((x): x is number => typeof x === "number");
  const lasts = [ships ? st?.last : null, planes ? pst?.last : null].filter((x): x is number => typeof x === "number");
  const first = firsts.length ? Math.min(...firsts) : null;
  const last = lasts.length ? Math.max(...lasts) : Math.round(Date.now() / 1000);
  useEffect(() => () => setShipsAt(null), []); // back to now when the layer is turned off
  useEffect(() => {
    if (!playing || !first) return;
    let cur = at ?? first;
    const t = setInterval(() => {
      cur = cur + 3600;
      if (cur >= last) { setPlaying(false); setShipsAt(null); return; }
      setShipsAt(cur);
    }, 1500);
    return () => clearInterval(t);
  }, [playing]); // eslint-disable-line react-hooks/exhaustive-deps
  const fmt = (t: number) => timeText(t * 1000, { year: false });
  const size = st ? (st.bytes > 1e9 ? `${(st.bytes / 1e9).toFixed(1)} GB` : `${Math.max(0.1, st.bytes / 1e6).toFixed(1)} MB`) : "";
  return (
    <div className="lp-section">
      <div className="lp-label">{ships && planes ? "Ships and planes" : ships ? "Ships" : "Planes"} {at ? <>at <b>{fmt(at)}</b></> : <b>now</b>}
        {ships && <> <Link className="small" href="/live?tab=ships">Ships table</Link></>}{planes && <> <Link className="small" href="/live?tab=planes">Planes table</Link></>}</div>
      {first && first < last - 1800 ? (
        <>
          <input type="range" min={first} max={last} step={600} value={at ?? last} style={{ width: "100%" }} aria-label="Time the ships show"
            onChange={(e) => { const v = +e.target.value; setShipsAt(v >= last - 600 ? null : v); }} />
          <div className="row small lp-dates">
            <span className="muted">{fmt(first)}</span><span className="spacer" />
            <button className="small" onClick={() => setPlaying(!playing)} title="An hour at a time">{playing ? "❚❚ Stop" : "▶ Play"}</button>
            {at && <button className="link small" onClick={() => { setPlaying(false); setShipsAt(null); }}>Now</button>}
          </div>
        </>
      ) : <p className="caption">The time slider appears once {ships ? "ships" : "planes"} have been saved for a while.</p>}
      {planes && pst && (
        <p className="caption">{pst.collecting
          ? <>Saving planes as the map gets them: {(pst.planes ?? 0).toLocaleString()} planes, {pst.days} day{pst.days === 1 ? "" : "s"},{" "}
            {pst.bytes > 1e9 ? `${(pst.bytes / 1e9).toFixed(1)} GB` : `${Math.max(0.1, pst.bytes / 1e6).toFixed(1)} MB`} (kept {pst.keep_days} days).
            {pst.world_every_minutes ? ` The whole world is asked every ${pst.world_every_minutes} minutes.` : ""}{pst.world_note ? ` ${pst.world_note}` : ""}</>
          : <>Planes are not being saved; turn on Save planes in <Link href="/settings#transport">Settings</Link>.</>}</p>
      )}
      {ships && <KindChips groups={SHIP_GROUPS} setting="map_ships_hidden" />}
      {ships && <TooBigPicker />}
      {ships && <p className="caption">
        {st?.collecting
          ? <>Saving ships for {st.area}{st.world_every_hours ? `, and the whole world for 10 minutes every ${st.world_every_hours} hours` : ""}:
            {" "}{(st.ships ?? 0).toLocaleString()} ships, {st.days} day{st.days === 1 ? "" : "s"}, {size} (kept {st.keep_days} days).{st.world_note ? ` ${st.world_note}` : ""}</>
          : <>Ships are not being saved: only the area in view, while the layer is on. Turn on Collect ships in <Link href="/settings#transport">Settings</Link>.</>}
        {st?.error ? <> <b>{st.error}</b></> : null}
        {" "}Red-ringed ships are on a sanctions list. Click a ship for where it has been and where it is going.
      </p>}
    </div>
  );
}

type PortLimit = { code: string; name: string; country: string | null; length: number | null; beam: number | null; draught: number | null; note: string };

// Map > Ships: show only ships too big for a canal, strait or port (by length, beam and draught now).
function TooBigPicker() {
  const v = useShipsTooBig();
  const [canals, setCanals] = useState<Canal[]>([]);
  const [ports, setPorts] = useState<PortLimit[] | null>(null); // asked for when "a port" is picked
  const [wantPort, setWantPort] = useState(v.startsWith("port:"));
  useEffect(() => {
    let live = true;
    get<{ canals: Canal[] }>("/live/ships/limits").then((x) => live && setCanals(x.canals)).catch(() => {});
    return () => { live = false; setShipsTooBig(""); };
  }, []);
  useEffect(() => { if (wantPort && !ports) get<{ ports: PortLimit[] }>("/live/ships/limits/ports").then((x) => setPorts(x.ports)).catch(() => setPorts([])); }, [wantPort, ports]);
  const size = (x: { length: number | null; beam: number | null; draught: number | null }, sep = ", ") =>
    [x.length ? `${x.length} m long` : "", x.beam ? `${x.beam} m wide` : "", x.draught ? `${x.draught} m draught` : ""].filter(Boolean).join(sep);
  const sections = useMemo(() => byCountry(ports ?? [], (p) => p.country, (p) => ({ id: `port:${p.code}`, name: p.name, also: p.code, note: size(p, " · ") }), KEY_COUNTRIES.map((k) => k.name)), [ports]);
  const chosen = ports?.find((p) => `port:${p.code}` === v);
  const pick = wantPort ? "port" : v;
  return (
    <div className="row small" style={{ flexWrap: "wrap", gap: 6, margin: "4px 0" }}>
      <label>Too big for{" "}
        <select value={pick} onChange={(e) => { setWantPort(e.target.value === "port"); setShipsTooBig(e.target.value === "port" ? "" : e.target.value); }}
          aria-label="Show only ships too big for">
          <option value="">(every ship)</option>
          {canals.map((c) => <option key={c.id} value={c.id} title={`${size(c)}. ${c.note}`}>{c.name}</option>)}
          <option value="port">a port…</option>
        </select>
      </label>
      {pick === "port" && (
        <PickOne sections={sections} fold value={v} onChange={setShipsTooBig} label="" placeholder="Port, country or code" width={170} loading={!ports} />
      )}
      {chosen && <span className="muted">{chosen.name}: {size(chosen)} ({chosen.note}).</span>}
      {v && <span className="muted">Ships over a limit by length, beam or draught now. Ships that have not sent their size are left out.</span>}
    </div>
  );
}

// History mode's own choices: castles standing then, today's layers kept or put aside, and which
// events show (the year itself is on the bar under the map).
// The castles come with Then without being ticked in the list above, so their hexagon choice is here too.
function ThenLayers({ letters, hx, onHx }: { letters: string; hx: string; onHx: (hx: string) => void }) {
  const st = useSettings();
  const places = MAP_LAYERS.find((m) => m.id === "historic_places");
  const placesOn = st.history_map_places !== false;
  const aside = MAP_LAYERS.filter((m) => setAside(letters).includes(m.letter));
  return (
    <div className="lp-section">
      <div className="lp-label">History mode, {yl(useMapYear())}</div>
      <label className="small"><input type="checkbox" checked={st.history_map_places !== false}
        onChange={(e) => saveSettings({ history_map_places: e.target.checked }).catch(() => {})} /> Castles, forts, palaces and pā standing then</label>
      {placesOn && places && (
        <div className="lp-sub">
          <label className="small" title="Most of the New Zealand Heritage List and many others have no known building year, so the map cannot tell whether they stood then. Off: they are left out of past years (they still show on today's map)">
            <input type="checkbox" checked={!!st.history_map_undated}
              onChange={(e) => saveSettings({ history_map_undated: e.target.checked }).catch(() => {})} /> Also places with no known year (faint)</label>
          <span className="small"> <HexPick id={places.id} label={places.label} mine={hx.includes(places.letter)}
            onMine={(on) => onHx(on ? `${hx}${places.letter}` : hx.replace(places.letter, ""))} /></span>
        </div>
      )}
      <label className="small" title="Cliopatria colours each state (3400 BC to 2024, by year); OpenHistoricalMap draws border lines and names dated to the day (strong from about 1700, patchy before; online tiles)">
        Borders <select value={st.history_border_source ?? "both"}
          onChange={(e) => saveSettings({ history_border_source: e.target.value as "both" | "cliopatria" | "ohm" }).catch(() => {})}>
          <option value="both">Both: Cliopatria colours + OpenHistoricalMap lines</option>
          <option value="cliopatria">Cliopatria only</option>
          <option value="ohm">OpenHistoricalMap only</option>
        </select></label>
      {(st.history_border_source ?? "both") !== "cliopatria" && (
        <div className="lp-sub">
          <label className="small" title="Provinces, states and counties of that time inside countries, as thin grey lines">
            Inner borders <select value={st.history_ohm_inner ?? "zoom"}
              onChange={(e) => saveSettings({ history_ohm_inner: e.target.value as "zoom" | "always" | "off" }).catch(() => {})}>
              <option value="zoom">From zoom 4</option><option value="always">Always</option><option value="off">Off</option>
            </select></label>
          {st.history_ohm === false && <span className="small muted"> OpenHistoricalMap borders are off in Settings &gt; Long history.</span>}
        </div>
      )}
      <label className="small"><input type="checkbox" checked={!!st.history_map_weapons}
        onChange={(e) => saveSettings({ history_map_weapons: e.target.checked }).catch(() => {})} /> Colour states by the weapons they had</label>
      <label className="small" title="Soft-edged areas with names in italics, up to 1900, from volunteers' maps: approximate, never a border"><input type="checkbox" checked={st.history_map_peoples !== false}
        onChange={(e) => saveSettings({ history_map_peoples: e.target.checked }).catch(() => {})} /> Peoples and cultures where no state is recorded</label>
      <label className="small"><input type="checkbox" checked={st.history_map_voyages !== false}
        onChange={(e) => saveSettings({ history_map_voyages: e.target.checked }).catch(() => {})} /> Great voyages with the Old trade routes layer</label>
      <label className="small"><input type="checkbox" checked={st.history_here !== false}
        onChange={(e) => saveSettings({ history_here: e.target.checked }).catch(() => {})} /> History here card</label>
      <YearEventTools />
      <div className="lp-label">Today&apos;s layers</div>
      {aside.length ? <p className="caption">{st.history_keep_today ? "Shown over the past" : "Put aside while in Then, back with Now"}: {aside.map((m) => m.label).join(", ")}.</p>
        : <p className="caption">None on. World Heritage sites, Most visited places, rivers and the lie of the land stay on in Then.</p>}
      <label className="small"><input type="checkbox" checked={!!st.history_keep_today}
        onChange={(e) => saveSettings({ history_keep_today: e.target.checked }).catch(() => {})} /> Keep today&apos;s layers on in Then</label>
      <p className="caption">The year, steps, Play and events either side are on the bar under the map. Grey land had no state recorded that year;
        empires&apos; cards are on <Link href="/long?tab=empires">Long history</Link>.</p>
    </div>
  );
}

// What one layer's hexagons show: how many dots, or the layer's figure added up (people in the major cities,
// MW of the power plants), the biggest (magnitude) or the average, as its Details page adds it up.
// Only for layers that have a figure; the default is the figure, except where many dots have none.
const HEX_HOW = { sum: "total", max: "biggest", mean: "average" } as const;
function HexNumberPick({ id, label }: { id: string; label: string }) {
  const s = useSettings();
  const [sizes, setSizes] = useState<Record<string, SizeOf>>({});
  useEffect(() => { layerSizes().then(setSizes).catch(() => undefined); }, []);
  const size = sizes[id];
  if (!size || (s.map_hex_layers?.[id] ?? s.map_hexagons ?? "auto") === "off") return null;
  const now = hexNumber(id, size, s.map_hex_number);
  const set = (v: "count" | "size") => saveSettings({ map_hex_number: { ...(s.map_hex_number ?? {}), [id]: v } }).catch(() => undefined);
  return (
    <select className="small lp-hex" value={now} onChange={(e) => set(e.target.value as "count" | "size")} aria-label={`${label}: number in each hexagon`}
      title="The number in each hexagon, and how dark it is: how many dots, or their figure">
      <option value="size">{`# ${HEX_HOW[size.total]} ${size.label.toLowerCase()}`}</option>
      <option value="count"># how many</option>
    </select>
  );
}

// One layer's hexagons: follow Settings > Map (the default), or always / never for this layer.
const HEX_NAMES = { auto: "when crowded", on: "always", off: "never" } as const;
// mine: this map always counts it in hexagons (saved with the map and its layouts, not in Settings).
function HexPick({ id, label, mine, onMine }: { id: string; label: string; mine: boolean; onMine: (on: boolean) => void }) {
  const s = useSettings();
  const all = s.map_hexagons ?? "auto";
  const own = s.map_hex_layers?.[id];
  const set = (v: string) => {
    if (v === "map") { onMine(true); return; }
    if (mine) onMine(false);
    const by = { ...(s.map_hex_layers ?? {}) };
    if (v === "") delete by[id]; else by[id] = v as "auto" | "on" | "off";
    saveSettings({ map_hex_layers: by }).catch(() => undefined);
  };
  return (
    <select className="small lp-hex" value={mine ? "map" : own ?? ""} onChange={(e) => set(e.target.value)} aria-label={`${label}: hexagons`}
      title={`Count ${label} into hexagons, shaded by how many each holds, instead of drawing every dot. "When crowded" means over ${(s.map_hex_from ?? 2000).toLocaleString()} in view (Settings > Map)`}>
      <option value="" title={`As set in Settings > Map: ${HEX_NAMES[all]}`}>⬡ usual</option>
      <option value="auto">⬡ when crowded</option>
      <option value="on">⬡ always</option>
      <option value="off">⬡ never</option>
      <option value="map" title="Always on this map only; other maps follow the choices above">⬡ always, this map</option>
    </select>
  );
}

// Whether a layer can show now, why not, and where it comes from (the Layers panel, and the Layouts menu's "needs" tags).
// have: the warehouse's layers (null while they load).
export function layerStatus(m: LayerDef, s: Settings, have: Map<string, MapLayerInfo> | null): { ok: boolean; why: string; source: string } {
  if (m.made && m.id.startsWith("wx_")) {
    if (!s.weather_maps) return { ok: false, why: "Switched off in Settings > Climate", source: "" };
    if ((m.id === "wx_waves" || m.id === "wx_swell") && !s.weather_waves) return { ok: false, why: "Waves are switched off in Settings > Climate", source: "" };
    return { ok: true, why: "", source: m.id === "wx_radar" ? "RainViewer, read from the internet every 5 minutes"
      : m.id === "wx_satellite" ? "NASA GIBS (Himawari, GOES), read from the internet every 10 minutes"
      : m.id === "wx_waves" || m.id === "wx_swell" ? "NOAA GFS-Wave, downloaded to this PC every 6 hours while a wave layer is on"
      : s.weather_model === "ecmwf" ? "ECMWF IFS open data, downloaded to this PC twice a day while a forecast layer is on"
      : "NOAA GFS, downloaded to this PC every 6 hours while a forecast layer is on" };
  }
  if (m.made) {
    if (m.id === "crisiswatch") return { ok: true, why: "", source: "Crisis Group, the latest month stored" };
    if (m.id === "stress_now") return { ok: true, why: "", source: "Worked out here from UCDP, ACLED, IODA, travel advice, news and CrisisWatch (Stress now page)" };
    if (m.id === "advisories") return s.advisories_on === false ? { ok: false, why: "Switched off in Settings > World", source: "" }
      : { ok: true, why: "", source: "SafeTravel, Smartraveller, FCDO (GOV.UK) and the US State Department, read at most once a day" };
    if (m.id === "under_covered") return s.newsdesk_on === false || s.newsdesk_highlights === false ? { ok: false, why: "Switched off in Settings > Briefing", source: "" }
      : { ok: true, why: "", source: "Newsdesk, the separate news app: its articles against worldmodel's conflict deaths and displacement figures" };
    if (m.id === "events") return { ok: true, why: "", source: "Events from every source, placed on their country" };
    if (m.id === "history_world") return { ok: true, why: "", source: "Seshat Cliopatria borders; events and rulers from Wikidata and NOAA (a refresh loads them)" };
    if (m.id === "ohm_borders") return { ok: true, why: "", source: "OpenHistoricalMap's own map tiles, read online as you look (CC0); nothing to download" };
    if (m.id === "trade_routes") return { ok: true, why: "", source: "Typed in from the pages each card links to, lines simplified; Roman roads from Itiner-e (a refresh loads them, CC BY 4.0)" };
    if (m.id === "climate_zones") return { ok: true, why: "", source: "Beck et al. 2023 (a refresh loads them)" };
    if (m.id === "electricity_mix") return { ok: true, why: "", source: "Our World in Data energy, each place's latest year" };
    if (m.id === "ties") return { ok: true, why: "", source: "Worked out from the app's own lists: current wars and their backers, group memberships, bases abroad and missile ranges (typed in from public sources), plus BACI trade and OpenSanctions counts" };
    if (m.id === "alliances") return { ok: true, why: "", source: "Who belonged when: the app's membership list (typed in from the groups' own pages); shapes from Borders of the time when loaded, else today's countries" };
    if (m.id === "cartogram") return { ok: true, why: "", source: "Worked out here from the figure picked below it (people by default)" };
    if (m.id === "smoke") return { ok: true, why: "", source: "NASA GIBS, read from the internet" };
    if (m.id === "marine_heat") return { ok: true, why: "", source: "NASA GIBS (GHRSST MUR), read from the internet" };
    if (m.id === "tree_height") return { ok: true, why: "", source: "NASA GIBS (GEDI), read from the internet" };
    if (m.id.startsWith("lidar_")) return s.lidar_on === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
      : { ok: true, why: "", source: m.id === "lidar_coverage" ? "LINZ's list of laser surveys and their outlines, read monthly (no key)" : "Cut here from LINZ's laser height files as you look, zoom 12 and closer; kept once cut (no key)" };
    if (m.id === "land_change") return { ok: true, why: "", source: "Worked out here from the land cover maps (Esri or ESA), read from the internet; kept once worked out" };
    if (m.id === "water_change") return { ok: true, why: "", source: "EC JRC Global Surface Water, read from the internet" };
    if (m.id === "sea_floor") return { ok: true, why: "", source: "GEBCO's map service (the latest GEBCO grid), read from the internet, no key" };
    if (m.id === "depth_lines") return { ok: true, why: "", source: "Worked out here from the relief background's height tiles (AWS Terrain Tiles; saved copies first)" };
    if (m.id === "forest_alerts" || m.id === "tree_loss") return s.watch_forest_alerts === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
      : { ok: true, why: "", source: "Global Forest Watch map tiles, read from the internet (no key)" };
    if (m.id === "road_traffic") return !s.road_traffic_live ? { ok: false, why: "Switched off in Settings > Transport", source: "" }
      : { ok: true, why: "", source: "TomTom traffic flow, read from the internet while on, not saved (needs TOMTOM_API_KEY)" };
    if (m.id === "sector_routes") return { ok: true, why: "", source: "CEPII BACI trade by partner, for the sector the map shows (pick one under Sectors in the drop-down)" };
    if (m.id === "ai_spotted") return { ok: true, why: "", source: "Your area scans with a local model (Satellite page)" };
    return { ok: true, why: "", source: "Your watch words in the news (Settings > Briefing)" };
  }
  if (m.id === "power_links") return { ok: true, why: "", source: "Eurostat electricity trade by partner, the latest year (a refresh loads it)" };
  if (m.id === "city_stress") return { ok: true, why: "", source: "Our score from Numbeo, TomTom and WHO figures (Cities > City stress)" };
  if (m.id === "air_now") return s.weather_maps && s.weather_air ? { ok: true, why: "", source: "Open-Meteo air quality (CAMS), every 3 hours" }
    : { ok: false, why: "Switched off in Settings > Climate", source: "" };
  if (m.id === "forecast_skill") return s.weather_maps && s.weather_skill ? { ok: true, why: "", source: "Our scoring of 8 Open-Meteo models against airport reports (METAR), every 6 hours" }
    : { ok: false, why: "Switched off in Settings > Climate", source: "" };
  if (m.id === "gps_jamming") return s.gps_jamming === false ? { ok: false, why: "Switched off in Settings > Transport", source: "" }
    : { ok: true, why: "", source: "adsb.lol volunteer receivers, counted every half hour while the app runs (gpsjam.org's method)" };
  if (m.id === "street_photos") return s.street_photos === false ? { ok: false, why: "Switched off in Settings > Map", source: "" }
    : { ok: true, why: "", source: "Panoramax (and Mapillary with MAPILLARY_TOKEN), the small area in view, not saved" };
  if (m.id === "wildlife") return s.wildlife_live === false ? { ok: false, why: "Switched off in Settings > Climate", source: "" }
    : { ok: true, why: "", source: "iNaturalist, the area in view, kept ten minutes" };
  if (m.id === "satellites") return s.satellites_on === false ? { ok: false, why: "Switched off in Settings > Map", source: "" }
    : { ok: true, why: "", source: "CelesTrak orbits read twice a day; positions worked out here every 10 seconds" };
  if (m.id === "radar_ships") return s.watch_dark_ships === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
    : { ok: true, why: "", source: "Global Fishing Watch (free GFW_API_TOKEN), asked once per area every 6 hours; checked against the ships this app saved" };
  if (m.id === "went_dark") return s.watch_dark_ships === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
    : { ok: true, why: "", source: "Worked out here from the ships this app saved (aisstream and Open Waters)" };
  if (m.id === "oil_slicks") return s.watch_slicks === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
    : { ok: true, why: "", source: "SkyTruth Cerulean, asked once per area every 6 hours (it can be slow)" };
  if (m.id === "building_changes") return s.watch_buildings === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
    : { ok: true, why: "", source: "Worked out here from Esri's yearly land cover maps, for the areas you looked at on Satellite > New buildings and bare ground" };
  if (m.id === "shipyards") return s.shipyards_watch === false ? { ok: true, why: "", source: "The yards are shown, but the radar checks are switched off in Settings > AI and satellite > Shipyards" }
    : { ok: true, why: "", source: "Typed-in big yards and OpenStreetMap shipyards, checked monthly from Sentinel-1 radar" };
  if (m.id === "projects_building") return s.projects_on === false ? { ok: false, why: "Switched off in Settings > AI and satellite > Projects being built", source: "" }
    : { ok: true, why: "", source: "The projects watched on Satellite > Things I watch > Projects being built" };
  if (m.id === "my_zones") return s.zones_on === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
    : { ok: true, why: "", source: "Your zones on Satellite > Things I watch, checked on their own timetables" };
  if (m.id === "maxar_pictures") return s.maxar_on === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
    : { ok: true, why: "", source: "The app's copy of Maxar's, Vantor's and Planet's lists, read once a day" };
  if (m.id === "big_events") return { ok: true, why: "", source: "Events > Big events (USGS, GeoNet, GDACS), kept on this PC" + (s.bigevents_on === false ? "; new ones no longer open on their own (Settings > Big events)" : "") };
  if (m.id === "watched_fields") return s.watch_fields === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
    : { ok: true, why: "", source: "Your fields on Satellite > My fields, read from Sentinel-2 every few days" };
  if (m.id === "disaster_events") return s.watch_disasters === false ? { ok: false, why: "Switched off in Settings > Satellite", source: "" }
    : { ok: true, why: "", source: "GDACS and Copernicus EMS, read hourly while on" };
  if (m.id === "radio") return s.radio_on === false ? { ok: false, why: "Switched off in Settings > Map", source: "" }
    : { ok: true, why: "", source: "Radio Browser station list, read once a week; nothing plays until you press Play" };
  if (m.id === "weather_warnings") return s.weather_warnings === false ? { ok: false, why: "Switched off in Settings > Climate", source: "" }
    : { ok: true, why: "", source: "MetService (New Zealand) and the WMO Severe Weather Information Centre, every 15 minutes while on" };
  if (m.id === "your_notes") return { ok: true, why: "", source: "Your own notes (notes.json in your user folder)" };
  if (m.id === "storms_active") return { ok: true, why: "", source: "NOAA IBTrACS, read when turned on (at most hourly)" };
  if (["fires_now", "fires_week", "heat_now", "coral_alerts"].includes(m.id)) return s.hazards_live
    ? { ok: true, why: "", source: m.id === "heat_now" ? "Open-Meteo forecasts, every 6 hours" : m.id === "coral_alerts" ? "NOAA Coral Reef Watch, daily" : "NASA FIRMS, every 3 hours" }
    : { ok: false, why: "Switched off in Settings > Climate", source: "" };
  if (m.id === "live_planes") return s.live_planes ? { ok: true, why: "", source: "OpenSky Network, the area in view, once a minute" }
    : { ok: false, why: "Switched off in Settings > Transport", source: "" };
  if (m.id === "live_military") return s.live_military_planes ? { ok: true, why: "", source: "adsb.lol volunteer receivers, the area in view, once a minute" }
    : { ok: false, why: "Switched off in Settings > Transport", source: "" };
  if (m.id === "live_cameras") return s.live_cameras ? { ok: true, why: "", source: "Road agencies' public cameras (lists kept six hours), Auckland clubs' and beaches' own webcams, and Windy webcams with a free key, the area in view" }
    : { ok: false, why: "Switched off in Settings > Transport", source: "" };
  if (m.id === "conflict_events") return { ok: true, why: "", source: "UCDP and ACLED, the area in view (a refresh loads them; ACLED needs a free account)" };
  if (m.id === "front_line") return { ok: true, why: "", source: "DeepStateMap via GitHub (a refresh loads it)" };
  if (m.id === "live_ships") return s.live_ships ? { ok: true, why: "", source: "Open Waters AIS, the area in view (aisstream.io closed on 31 Dec 2026)" }
    : { ok: false, why: "Switched off in Settings > Transport", source: "" };
  if (m.id === "live_trains") return s.trains_live ? { ok: true, why: "", source: "Auckland Transport, Metlink and Transport for NSW live feeds, every 30 seconds (each needs its free key)" }
    : { ok: false, why: "Switched off in Settings > Transport", source: "" };
  if (m.id === "count_sites") return s.road_counts_fetch ? { ok: true, why: "", source: "NZTA, National Highways WebTRIS and Transport for NSW counts, read once a week" }
    : { ok: false, why: "Switched off in Settings > Transport", source: "" };
  if (m.id === "airport_busy") return s.airport_hours_fetch ? { ok: true, why: "", source: "Flights counted daily from OpenSky; limits from airports' published rules" }
    : { ok: false, why: "Switched off in Settings > Transport", source: "" };
  if (m.id === "map_landuse" || m.id === "map_schools" || m.id === "map_fun" || m.id === "map_rail") return s.base_map !== "plain" ? { ok: true, why: "", source: "The map detail (OpenStreetMap, via OpenFreeMap or your local map files)" }
    : { ok: false, why: "Needs map detail: pick online or local map files in Settings > Map (Countries only has none)", source: "" };
  if (m.id === "night") return { ok: true, why: "", source: "Worked out here from the time and the Sun's position, every minute" };
  if (m.id === "undersea_features") return s.undersea_names_fetch === false ? { ok: false, why: "Switched off in Settings > Transport, tourism and networks", source: "" }
    : { ok: true, why: "", source: "GEBCO gazetteer of undersea feature names (a refresh loads it, about 2 MB)" };
  if (m.id === "borders_then") return s.borders_then_fetch === false ? { ok: false, why: "Switched off in Settings > Transport, tourism and networks", source: "" }
    : { ok: true, why: "", source: "CShapes 2.0 (ETH Zurich, GIGA; CC BY-NC-SA), about 26 MB once a year (a refresh loads it)" };
  if (m.id === "land_cessions") return s.first_peoples_fetch === false ? { ok: false, why: "Switched off in Settings > Long history", source: "" }
    : { ok: true, why: "", source: "US Forest Service map of tribal lands ceded to the United States (Royce, 1899; public domain); follows the year in Then mode (a refresh loads it)" };
  if (m.id === "native_territories" || m.id === "native_languages" || m.id === "native_treaties") return s.native_land_fetch === false ? { ok: false, why: "Switched off in Settings > Long history", source: "" }
    : { ok: true, why: "", source: "Native Land Digital (needs a free NATIVE_LAND_API_KEY, pasted in Settings > Keys; not legal boundaries; a refresh loads it)" };
  if (m.id === "native_lands") return s.first_peoples_fetch === false ? { ok: false, why: "Switched off in Settings > Long history", source: "" }
    : { ok: true, why: "", source: "US Census TIGER 2020 reservations and trust lands (income and poverty with a CENSUS_API_KEY) and Canada's reserves (Natural Resources Canada)" };
  if (m.id === "sea_ice") return s.sea_ice_map_fetch === false ? { ok: false, why: "Switched off in Settings > Transport, tourism and networks", source: "" }
    : { ok: true, why: "", source: "NSIDC Sea Ice Index monthly outlines (a refresh loads them: about 2,300 small files the first time, then two a month)" };
  if (m.id.startsWith("ne_")) return s.natural_earth_fetch === false ? { ok: false, why: "Switched off in Settings > Transport, tourism and networks (Natural Earth extras)", source: "" }
    : { ok: true, why: "", source: "Natural Earth, about 1:10 million (a refresh loads it, about 85 MB once a year)" };
  if (m.id === "arctic_routes") return { ok: true, why: "", source: "Typed into the app from the routes' official descriptions (no download)" };
  if (m.id === "timezones") return { ok: true, why: "", source: "timezone-boundary-builder outlines (a refresh loads them); offsets and local times from your browser's time zone rules" };
  if (m.id === "historic_places") return { ok: true, why: "", source: "Wikidata places (castles, forts, palaces, pā, the NZ Heritage List, China's protected sites) for the area in view; photos from Wikimedia Commons when clicked (a refresh loads them)" };
  if (m.id === "historic_outlines") return { ok: true, why: "", source: "OpenStreetMap outlines from about a town's zoom (a refresh reads them, NZ first)" };
  if (LAYER_STYLE[m.id]?.fetch === "window") return { ok: true, why: "", source: "Read for the area in view (a refresh loads them)" };
  const info = have?.get(m.id);
  if (!have) return { ok: true, why: "", source: "" };
  if (!info) return { ok: false, why: "Not loaded yet: a refresh fetches it", source: "" };
  return { ok: true, why: "", source: `${info.source_name ?? info.source_id} · ${info.feature_count.toLocaleString()}` };
}

// Under-covered in the news: red below 0.2 of its share of harm, orange below 0.5, yellow below 1.
function underColour(ratio: number): string {
  return ratio < 0.2 ? "#c92a2a" : ratio < 0.5 ? "#f76707" : "#f2b705";
}
