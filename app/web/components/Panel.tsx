"use client";

import FindDataLink from "@/components/FindDataLink";
import Link from "next/link";
import type { ECharts, EChartsOption } from "echarts";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import CountryBands from "@/components/CountryBands";
import EChart from "@/components/EChart";
import { Guarded } from "@/components/Grid";
import ShareCircle from "@/components/ShareCircle";
import Flag from "@/components/Flag";
import Help from "@/components/Help";
import IndicatorSelect from "@/components/IndicatorSelect";
import SectorBar from "@/components/SectorBar";
import MultiTable, { cellText, useTableModel, type SureFilter } from "@/components/MultiTable";
import { sureOf, useSureKinds, useSureMarks } from "@/lib/sure";
import LayersPanel, { LayersRail, layerSwatch, useMapMarks } from "@/components/LayersPanel";
import { SwipeOver, useMapSync } from "@/components/SwipeMaps";
import { useSwipe } from "@/lib/swipe";
import { DETAIL_LAYERS, detailsHref } from "@/lib/layerDetails";
import WeatherOverlay from "@/components/WeatherOverlay";
import NewsPanel from "@/components/NewsPanel";
import NewsdeskPanel from "@/components/NewsdeskPanel";
import { NEWSDESK_LETTER } from "@/lib/newsdeskMap";
import MapTour from "@/components/MapTour";
import { hasWeather } from "@/lib/weather";
import type * as maplibregl from "maplibre-gl";
import WorldMap, { makeScale, type Overlay, type Scale, type Spark } from "@/components/WorldMap";
import { CartoKey, useCartogram } from "@/components/CartogramLayer";
import { CARTO_LETTER } from "@/lib/cartogram";
import { FARM_LETTER, farmLegend, farmOptions, farmTiles } from "@/lib/farm";
import { FarmCard, useFarmChoices } from "@/components/FarmPick";
import { WeatherSquareCard, useWgChoices } from "@/components/WeatherSquare";
import { WGRID_LETTER, wgLegend, wgMeasure, wgShow, wgTiles } from "@/lib/weatherGrid";
import { COUNTRY_SPIKE_LETTER, SPIKES } from "@/lib/spikes";
import { api, type Entity, type Indicator, type MapRange, type SectorMapRoutes, type Pyramid as PyramidData, type Ranking, type SeriesRow, type Settings } from "@/lib/api";
import type { CameraBus } from "@/lib/camera";
import { eventMarks, linkBands, useChartEvents, withEventTooltip } from "@/lib/events";
import { flagUrl, useFlagCodes } from "@/lib/flags";
import { mapLayers } from "@/lib/layers";
import MixOverlay, { type MixShade } from "@/components/MixOverlay";
import { useGovernments, withParties } from "@/lib/parties";
import { useDensity, useLayersPinned } from "@/lib/density";
import { saveSettings, useSettings } from "@/lib/settings";
import { continentColor, continentVar, entityColors, shortValue } from "@/lib/look";
import HistoryBar from "@/components/history/HistoryBar";
import Peoples from "@/components/history/Peoples";
import TradeRoutes from "@/components/history/TradeRoutes";
import WarPlayer, { WarBar, WarPicker, warPopup } from "@/components/history/WarPlayer";
import { playWar, TRADE_LETTER, useWarAt, useWarLands, useWars, warAreas, warOfMark } from "@/lib/oldMaps";
import OhmBorders from "@/components/history/OhmBorders";
import { OHM_LETTER, ohmDate, useOhmCoverage } from "@/lib/ohm";
import HistoryHere from "@/components/history/HistoryHere";
import { THEN_LETTER, isThen, setAside, thenLetters, useBattleMarks, useEventYears, useHistoryHere, useViewBox, useWeaponAreas } from "@/lib/historyMode";
import { useMapYear } from "@/lib/longYear";
import { yl } from "@/lib/long";
import { ROUTES_LETTER, escHtml, hasRoutes, isSector, parseSector } from "@/lib/sectorMap";
import { money } from "@/lib/sectors";
import { EXACT_FLAG, FILL_BACK, MAX_COLS, SHADE_FLAG, SORT_TOKEN, colSpecs, parseSort, sortToken, colToken, useTableColumns, type ColSpec, type TableColumn } from "@/lib/tablecols";
import { isStarred, passes, useStars } from "@/lib/quality";
import { forecastCaption, useForecastsFor, withForecast } from "@/lib/forecast";
import { linesOption, sureBands, outlierFence, pyramidCompareOption, scatterChangeOption, scatterExtent, scatterOption, type ChangePoint, type Extent, type ScatterPoint } from "@/lib/charts";
import { KEY_COUNTRIES, changeText, directionKey } from "@/lib/scatter";
import ScatterLens, { type LensItem } from "@/components/ScatterLens";
import { DIVERGING, cssVar, seriesColor, seriesVar } from "@/lib/colors";
import { credits, csvText, fileName, saveText, saveUrl, sourcesOf, tablePng, titledPng, type Exporter } from "@/lib/download";
import { SOURCE_SHORT, compact, formatValue, shortUnit } from "@/lib/format";
import {
  CHANGE_COL, FORECAST_CHOICES, HISTORY_CHOICES, LINKS, MAP_LAYERS, MAX_SELECTION, NO_INDICATOR, chartSpan, parseRange, pyramidOptions, pyramidString, rangeString,
  rankOptions, rankString, rankTable, rankYears, type RankOptions,
  scatterOptions, scatterString, toQuery, DEFAULT as DEFAULT_WORKSPACE, type Action, type Group, type Panel as PanelState, type View,
  type LiveTab,
} from "@/lib/workspace";
import { LivePanel } from "@/components/LiveTables";
import { PlacesTable } from "@/components/PlacesTable";
import LandUsePanel from "@/components/LandUsePanel";
import FarmViewPanel from "@/components/FarmViewPanel";
import { csvTable, keep, openAsk, useRegisterChart, type AskPart } from "@/lib/ai";
import { px } from "@/lib/period";
import MonthBar from "@/components/MonthBar";
import { canRecord, startRecording, type Recording } from "@/lib/record";
import { toast } from "@/lib/ai";
import { panelStyle } from "@/lib/mapStyle";
import { hasMonthLayer, monthLetters, setMapMonth, useMapMonth } from "@/lib/mapMonth";

export type Value = { entity_id: string; value: number; status: string };

// Where a click happened: on a map (a place) or anywhere else (the screen).
export type At = { lng: number; lat: number } | { clientX: number; clientY: number };
export type ClickMode = "popup" | "select";
// A popup to draw in this panel: on a map at its place, elsewhere at x/y in the
// panel (or stacked in the corner when pinned without a place).
// shift: how many other cards for the same country come before it (they step aside).
export type PanelPopup = { key: string; entity: string; pinned: boolean; at: At | null; shift?: number; node: React.ReactNode };
// What a click on a country asks for: shift says select, double says the other action.
export type Activate = (entity: string, how: { shift: boolean; double: boolean }, at: At | null) => void;

type Props = {
  panel: PanelState;
  indicators: Indicator[];
  names: Map<string, string>;
  selection: string[];
  dispatch: (a: Action) => void;
  canDuplicate: boolean;
  canClose: boolean;
  maximised: boolean;
  style?: React.CSSProperties;
  hovered: string | null; // hovered in a linked panel
  onHover: (entity: string | null) => void;
  scale?: Scale; // shared colour scale, when linked maps show the same indicator
  onValues: (id: string, values: Value[] | null) => void;
  cameraBus: CameraBus;
  clickMode: ClickMode;
  onActivate: Activate;
  popups: PanelPopup[];
  sparkline: boolean;
  win: string; // the page's time window for timed map layers ("" = the Settings default)
  onWin: (win: string) => void;
};

const VIEW_LABEL: Record<View, string> = { map: "Map", chart: "Chart", table: "Table", pyramid: "Pyramid", scatter: "Scatter", ranks: "Ranks", bands: "Bands", shares: "Shares", live: "Ships and planes", places: "Places in view", landuse: "Land use in view", farm: "Crops and animals in view" };
// Shorter names for the compact toolbars, so the tabs keep to one line.
const VIEW_SHORT: Partial<Record<View, string>> = { live: "Ships & planes", places: "Places", landuse: "Land use", farm: "Crops & animals" };
// The View list in narrow compact panels: charts and maps, then the live tables.
const VIEW_GROUPS: { label: string; views: View[] }[] = [
  { label: "Maps and charts", views: ["map", "chart", "table", "pyramid", "scatter", "ranks", "bands", "shares"] },
  { label: "Live tables", views: ["live", "places", "landuse", "farm"] },
];
// Below this width a compact panel's toolbar folds its view tabs into a list and its buttons into ⋯
// (wider when the toolbar also holds a year slider).
const NARROW_PANEL = 1000;
const NARROW_WITH_YEAR = 1386, SNUG = 1720;
const VIEW_HINT: Partial<Record<View, string>> = {
  bands: "Every country as a tile, stacked in columns by value band",
  live: "Ships and planes now: the ships and planes tables, their counts and port schedules, beside the map",
  farm: "The crops (hectares) and farm animals (head) in the area the map shows, with each one's share of the crop land or livestock in view and of the world's total",
  landuse: "The land in the area the map shows by kind of use (homes, farms, forest, parks...): area, share, how many areas, the biggest, what satellites see, against the region and country, and how it changed over the years",
  places: "A table of the power plants (or ports, airports, hospitals...) in the area the map shows or in the selected countries: size, kind, owner and more",
  shares: "Each country's share of the world total, as a circle cut into continents (figures that add up only)",
};

// The panel's year, held inside the indicator's range; unset means the last estimate.
export function effectiveYear(panel: PanelState, ind: Indicator | undefined): number | null {
  if (!ind || ind.first_year === null || ind.last_year === null) return null;
  if (panel.year === null) return ind.main_year ?? ind.last_estimate_year ?? ind.last_year;
  return Math.min(ind.last_year, Math.max(ind.first_year, panel.year));
}

export default function Panel({
  panel, indicators, names, selection, dispatch, canDuplicate, canClose, maximised, style,
  hovered, onHover, scale, onValues, cameraBus, clickMode, onActivate, popups, sparkline, win, onWin,
}: Props) {
  const [layersOpen, setLayersOpen] = useState(false);
  const [layersFind, setLayersFind] = useState(""); // the Layers panel opened at one layer from the key
  const [hiddenLayers, setHiddenLayers] = useState(""); // layer letters hidden for now from the key
  const settings = useSettings();
  const density = useDensity();
  const compact = density === "compact";
  const pinned = useLayersPinned();
  const section = useRef<HTMLElement>(null);
  const downAt = useRef<[number, number] | null>(null);
  const width = useWidth(section);
  const effWin = win || settings.map_window;
  // A pyramid has no indicator of its own; its years follow total population.
  const found = indicators.find((i) => i.indicator_id === panel.indicator);
  // Switching a sector figure (Exports / Imports / Net, another stage or Show as) asks the API to
  // describe the new id; until it answers, stand in with the last sector figure under the new id,
  // so the map keeps running (live layers, camera) and only its colours and routes change.
  const lastSector = useRef<Indicator | null>(null);
  if (found?.sector) lastSector.current = found;
  const chosen = found ?? (isSector(panel.indicator) && lastSector.current
    ? { ...lastSector.current, indicator_id: panel.indicator, sector: { ...lastSector.current.sector!, ...(parseSector(panel.indicator) ?? {}) } } as Indicator
    : undefined);
  const indicator = panel.view === "pyramid" ? (indicators.find((i) => i.indicator_id === "pop_total") ?? chosen) : chosen;
  const year = effectiveYear(panel, indicator);
  // "None" on a map: no colours, only the layers (the background indicator cleared).
  const plain = panel.view === "map" && panel.indicator === NO_INDICATOR;
  // Ships and planes, and Places in view: tables of their own, with no indicator or year.
  const tableOnly = panel.view === "live" || panel.view === "places" || panel.view === "landuse" || panel.view === "farm";
  // One line up to here: the buttons used least go into the ⋯ menu, the slider and the figure's box give way.
  const snug = compact && width >= NARROW_WITH_YEAR && width < SNUG && year !== null && !tableOnly && !plain && !(panel.view === "map" && isThen(panel.layers));
  const narrow = compact && width > 0 && width < (year !== null && !tableOnly && !plain ? NARROW_WITH_YEAR : NARROW_PANEL);
  // Option: the map's toolbar floats over its top edge and shrinks to a label when the pointer leaves.
  const floatHead = compact && settings.map_toolbar_float && panel.view === "map" && !layersOpen;
  // The key as a card on the map (Compact and Focus, unless Settings keeps it under the map); K folds or opens it.
  const keyCard = density !== "full" && settings.map_key !== "below" && panel.view === "map";
  const keyOpen = panel.kf === "1" ? false : panel.kf === "0" ? true : density === "focus" ? false : !settings.map_key_folded;
  const pointerIn = useRef(false);
  const keyToggle = useRef(() => {});
  keyToggle.current = () => set({ kf: keyOpen ? "1" : "0" });
  useEffect(() => {
    if (!keyCard) return;
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (!pointerIn.current || e.ctrlKey || e.metaKey || e.altKey || (t && (t.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(t.tagName)))) return;
      if (e.key === "k" || e.key === "K") { e.preventDefault(); keyToggle.current(); }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [keyCard]);
  useEffect(() => { // a layer turned off in Layers is no longer hidden from the key
    setHiddenLayers((h) => [...h].filter((l) => panel.layers.includes(l)).join(""));
  }, [panel.layers]);
  const set = (patch: Extract<Action, { type: "panel" }>["patch"]) => dispatch({ type: "panel", id: panel.id, patch });
  // History mode (Then): a map with the World in year layer on.
  const thenMap = panel.view === "map" && isThen(panel.layers);
  const playing = usePlay(year, indicator?.first_year ?? null, indicator?.last_year ?? null, (y) => set({ year: y }));
  // ⏺ Record: plays from the first year and saves the panel as a video when the last year is reached (or on Stop).
  const rec = useRef<Recording | null>(null);
  const [recording, setRecording] = useState(false);
  const [recOk, setRecOk] = useState(false); // known only in the browser
  useEffect(() => setRecOk(canRecord()), []);
  const yearNow = useRef(year);
  yearNow.current = year;
  const stopRec = async () => {
    const r = rec.current;
    rec.current = null;
    setRecording(false);
    if (r) { await r.stop(); toast("Video saved to your downloads"); }
  };
  useEffect(() => {
    if (recording && !playing.on) { const t = setTimeout(stopRec, 700); return () => clearTimeout(t); }
  }, [playing.on, recording]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => rec.current?.cancel(), []);
  const record = () => {
    if (recording) { if (playing.on) playing.toggle(); else stopRec(); return; }
    if (!body.current || !indicator || indicator.first_year === null) return;
    try {
      const src = [...new Set(indicator.sources.map((x) => x.source_name ?? x.source_id))].slice(0, 3).join(", ");
      rec.current = startRecording(body.current, { title: indicator.name, sub: () => String(yearNow.current ?? ""), credit: src ? `Source: ${src}` : undefined },
        `${indicator.name} ${indicator.first_year}-${indicator.last_year}`.replace(/[^\w\- ]+/g, "").slice(0, 80));
      setRecording(true);
      set({ year: indicator.first_year });
      setTimeout(() => { if (rec.current && !playing.on) playing.toggle(); }, 600);
    } catch (e) { toast(`Could not record: ${String((e as Error).message ?? e)}`); }
  };
  // A copy of this panel beside it, 20 years earlier (or at the first year), with its own year slider.
  const compareYears = () => {
    if (!indicator || year === null || indicator.first_year === null || indicator.last_year === null) return;
    let other = year - indicator.first_year >= 20 ? year - 20 : indicator.first_year;
    if (other === year) other = indicator.last_year;
    dispatch({ type: "duplicate", id: panel.id, patch: { year: other, links: { ...panel.links, year: false } } });
  };
  const isProjection = indicator && year !== null && indicator.last_estimate_year !== null && year > indicator.last_estimate_year;
  const exporter = useRef<Exporter>({});
  const body = useRef<HTMLDivElement>(null);
  const activate: Activate = (entity, how, at) => onActivate(entity, how, at);
  const clicks = { mode: clickMode, activate };
  // Popups not on a map: the open one where it was clicked, pinned ones stacked in the corner.
  const loose = panel.view === "map" ? [] : popups;
  const place = (p: PanelPopup, i: number): React.CSSProperties => {
    const r = body.current?.getBoundingClientRect();
    if (p.at && "clientX" in p.at && r && !p.pinned) {
      const left = Math.min(Math.max(4, p.at.clientX - r.left + 8), Math.max(4, r.width - 300));
      const top = Math.min(Math.max(4, p.at.clientY - r.top + 8), Math.max(4, r.height - 260));
      // A short panel: the card scrolls inside it, so its buttons can always be reached.
      return { left, top, maxHeight: `max(140px, calc(100% - ${top + 4}px))` };
    }
    // At least 140px tall, so with many pins in a short panel no card shrinks to nothing (it may then run past the panel's foot).
    return { right: 6 + i * 14, top: 6 + i * 26, maxHeight: `max(140px, calc(100% - ${12 + i * 26}px))` };
  };

  return (
    <section ref={section} className={`panel${narrow ? " narrow" : ""}${snug ? " snug" : ""}${floatHead ? " float-head" : ""}`} style={style}
      onMouseEnter={() => { pointerIn.current = true; }} onMouseLeave={() => { pointerIn.current = false; }}
      aria-label={`${indicator?.name ?? "Panel"} ${VIEW_LABEL[panel.view].toLowerCase()}`}>
      <header className="panel-head">
        {narrow ? (
          <select className="view-pick" value={panel.view} onChange={(e) => set({ view: e.target.value as View })} aria-label="View"
            title={VIEW_HINT[panel.view] ?? "What this panel shows"}>
            {VIEW_GROUPS.map((g) => (
              <optgroup key={g.label} label={g.label}>
                {g.views.map((v) => <option key={v} value={v} title={VIEW_HINT[v]}>{VIEW_LABEL[v]}</option>)}
              </optgroup>
            ))}
          </select>
        ) : (
          <div className="seg" role="group" aria-label="View">
            {(Object.keys(VIEW_LABEL) as View[]).map((v) => (
              <button key={v} className={v === panel.view ? "on" : ""} aria-pressed={v === panel.view} onClick={() => set({ view: v })}
                title={VIEW_HINT[v] ?? (compact && VIEW_SHORT[v] ? VIEW_LABEL[v] : undefined)}>
                {compact ? VIEW_SHORT[v] ?? VIEW_LABEL[v] : VIEW_LABEL[v]}
              </button>
            ))}
          </div>
        )}
        {panel.view === "map" && (
          <div className="seg then-seg" role="group" aria-label="Now or then"
            title="Then: the map in a past year, with states and empires, castles, weapons and what happened, and the History here card">
            <button className={!thenMap ? "on" : ""} aria-pressed={!thenMap} onClick={() => thenMap && set({ layers: panel.layers.replace(THEN_LETTER, "") })}>Now</button>
            <button className={thenMap ? "on" : ""} aria-pressed={thenMap} onClick={() => !thenMap && set({ layers: panel.layers + THEN_LETTER })}>Then</button>
          </div>
        )}
        {thenMap && <ThenTools trade={panel.layers.includes(TRADE_LETTER)}
          onTrade={(on) => set({ layers: on ? panel.layers + TRADE_LETTER : panel.layers.replace(TRADE_LETTER, "") })} />}
        {panel.view !== "pyramid" && !tableOnly && !thenMap && (
          <IndicatorSelect indicators={indicators} value={panel.indicator}
            // A sector picked on a map brings its trade routes along the first time (the Routes tick box turns them off).
            onChange={(id) => set(panel.view === "map" && hasRoutes(id) && !isSector(panel.indicator) && !panel.layers.includes(ROUTES_LETTER)
              ? { indicator: id, layers: panel.layers + ROUTES_LETTER } : { indicator: id })}
            none={panel.view === "map" ? "None (plain map)" : undefined} />
        )}
        {indicator && panel.view !== "pyramid" && !tableOnly && !thenMap && <Help indicator={indicator} />}
        {indicator && year !== null && !tableOnly && !thenMap && (
          <label className="year">
            <button className="play" aria-label={playing.on ? "Pause" : "Play through the years"} title={playing.on ? "Pause" : "Play"}
              onClick={(e) => { e.preventDefault(); playing.toggle(); }}>{playing.on ? "❚❚" : "▶"}</button>
            {indicator.first_year !== null && indicator.last_year !== null && indicator.last_year > indicator.first_year && !snug ? (
              <button className="play" aria-label="Compare two years side by side" title="Compare two years: opens a copy of this panel beside it, set to an earlier year, with its own year slider"
                onClick={(e) => { e.preventDefault(); compareYears(); }}>⇆</button>
            ) : null}
            {recOk && panel.view !== "table" && (!snug || recording) ? (
              <button className="play" aria-label={recording ? "Stop recording and save the video" : "Record a video playing through the years"}
                title={recording ? "Stop and save the video" : "Record a video: plays through every year and saves it (MP4 or WebM)"}
                style={recording ? { color: "var(--bad)" } : undefined}
                onClick={(e) => { e.preventDefault(); record(); }}>{recording ? "■" : "⏺"}</button>
            ) : null}
            <input
              type="range"
              min={indicator.first_year!}
              max={indicator.last_year!}
              value={year}
              onChange={(e) => set({ year: +e.target.value })}
              aria-label="Year"
            />
            <b>{year}</b>
            <button className="today" title="Jump to this year" disabled={year === todayIn(indicator)}
              onClick={(e) => { e.preventDefault(); set({ year: todayIn(indicator) }); }}>Today</button>
            {isProjection && <span className="chip" title="The source's projection, not an estimate">proj.</span>}
          </label>
        )}
        <span className="spacer" />
        {panel.view === "map" && (
          <button className={`small layers-btn${layersOpen ? " on" : ""}`} aria-pressed={layersOpen} onClick={() => setLayersOpen(!layersOpen)}
            title="Layers over the map: CrisisWatch, events, news, hazards, places, and the time window">
            Layers{panel.layers ? <span className="muted"> {panel.layers.length}</span> : null}
          </button>
        )}
        {compact ? (
          <>
            <LinksMenu panel={panel} dispatch={dispatch} short={narrow} />
            {!narrow && !snug && (
              <div className="panel-actions">
                <button title={maximised ? "Restore layout" : "Maximise panel"} aria-label={maximised ? "Restore layout" : "Maximise panel"}
                  onClick={() => dispatch({ type: "maximise", id: maximised ? null : panel.id })}>{maximised ? "⤡" : "⤢"}</button>
              </div>
            )}
            <MoreMenu>
              {!tableOnly && <DownloadMenu exporter={exporter} panel={panel} indicator={panel.view === "pyramid" ? undefined : indicator} year={year} selection={selection} names={names} inline />}
              {snug && indicator && <>
                <div className="menu-head">Years</div>
                {indicator.last_year !== null && indicator.first_year !== null && indicator.last_year > indicator.first_year && (
                  <button className="link" title="Opens a copy of this panel beside it, set to an earlier year" onClick={compareYears}>⇆ Compare two years</button>)}
                {recOk && panel.view !== "table" && <button className="link" title="Plays through every year and saves it (MP4 or WebM)" onClick={record}>⏺ Record a video</button>}
              </>}
              <div className="menu-head">Panel</div>
              <button className="link" disabled={!canDuplicate} onClick={() => dispatch({ type: "duplicate", id: panel.id })}>⧉ Duplicate</button>
              {(narrow || snug) && (
                <button className="link" onClick={() => dispatch({ type: "maximise", id: maximised ? null : panel.id })}>
                  {maximised ? "⤡ Restore layout" : "⤢ Maximise"}</button>
              )}
              <button className="link" disabled={!canClose} onClick={() => dispatch({ type: "close", id: panel.id })}>× Close panel</button>
            </MoreMenu>
          </>
        ) : (
          <>
            {!tableOnly && <DownloadMenu exporter={exporter} panel={panel} indicator={panel.view === "pyramid" ? undefined : indicator} year={year} selection={selection} names={names} />}
            <LinksMenu panel={panel} dispatch={dispatch} />
            <div className="panel-actions">
              <button title="Duplicate panel" aria-label="Duplicate panel" disabled={!canDuplicate}
                onClick={() => dispatch({ type: "duplicate", id: panel.id })}>⧉</button>
              <button title={maximised ? "Restore layout" : "Maximise panel"} aria-label={maximised ? "Restore layout" : "Maximise panel"}
                onClick={() => dispatch({ type: "maximise", id: maximised ? null : panel.id })}>{maximised ? "⤡" : "⤢"}</button>
              <button title="Close panel" aria-label="Close panel" disabled={!canClose}
                onClick={() => dispatch({ type: "close", id: panel.id })}>×</button>
            </div>
          </>
        )}
      </header>
      {isSector(panel.indicator) && !tableOnly && panel.view !== "pyramid" && (
        <SectorBar id={panel.indicator} onChange={(id) => set({ indicator: id })} map={panel.view === "map"}
          layers={panel.layers} onLayers={(l) => set({ layers: l })} />
      )}
      {/* Shown only with the controls hidden (F): what the panel shows and for whom. */}
      <div className="panel-caption">
        <b>{panel.view === "pyramid" ? "Population by age and sex" : plain ? "Map" : indicator?.name ?? panel.indicator}</b>
        {panel.view === "scatter" && indicator ? <> (across) and <b>{scatterY(scatterOptions(panel.xy).y, indicator, indicators.filter((i) => i.available)).name}</b> (up)</> : null}
        {year !== null && panel.view !== "chart" && panel.view !== "ranks" ? <> · {year}</> : null}
        {indicator?.unit && panel.view !== "pyramid" ? <span className="muted"> · {indicator.unit}</span> : null}
        {selection.length > 0 && <> · {selection.map((id, i) => (
          <span key={id} className="cap-entity"><i className="swatch" style={{ background: seriesVar(i) }} />{names.get(id) ?? id}</span>
        ))}</>}
      </div>
      <div className={`panel-body${compact && layersOpen && pinned && panel.view === "map" ? " lp-pinned" : ""}`} ref={body}
        {...(compact && layersOpen && !pinned && panel.view === "map" ? closeOnMapClick(() => setLayersOpen(false), downAt) : {})}>
        {panel.view === "live" && <LivePanel tab={(panel.lv || "ships") as LiveTab} setTab={(t) => set({ lv: t })} cameraBus={cameraBus} />}
        {panel.view === "landuse" && <LandUsePanel tab={panel.lv} setTab={(t) => set({ lv: t })} cameraBus={cameraBus} group={panel.group}
          selection={selection} names={names} />}
        {panel.view === "farm" && <FarmViewPanel tab={panel.lv} setTab={(t) => set({ lv: t })} cameraBus={cameraBus} />}
        {panel.view === "places" && <PlacesTable layer={panel.lv} setLayer={(id) => set({ lv: id })} cameraBus={cameraBus} group={panel.group}
          selection={selection} names={names} />}
        {!indicator && !plain && !tableOnly && <p className="muted">{panel.indicator === NO_INDICATOR ? "Choose an indicator above." : "Loading…"}</p>}
        {((indicator && year !== null) || plain) && panel.view === "map" && (
          <MapView panel={panel} indicator={plain ? null : indicator!} year={plain ? null : year} selection={selection} indicators={indicators}
            hovered={hovered} onHover={onHover} scale={scale} onValues={onValues} cameraBus={cameraBus}
            clicks={clicks} popups={popups} sparkline={sparkline} exporter={exporter} win={effWin}
            onNow={() => set({ layers: panel.layers.replace(THEN_LETTER, "") })}
            keyOpts={keyCard ? {
              open: keyOpen, onOpen: (o) => set({ kf: o ? "0" : "1" }), hidden: hiddenLayers,
              onLayer: (k, act) => {
                if (act === "toggle") setHiddenLayers((h) => (h.includes(k) ? h.replace(k, "") : h + k));
                else if (act === "only") setHiddenLayers([...panel.layers].filter((l) => l !== k).join(""));
                else if (act === "all") setHiddenLayers("");
                else { setLayersFind(MAP_LAYERS.find((m) => m.letter === k)?.label ?? ""); setLayersOpen(true); }
              },
              unitHelp: indicator ? <Help indicator={indicator} /> : null,
              onSelect: (isos) => dispatch({ type: "select", selection: isos.slice(0, MAX_SELECTION) }),
              onCounts: (layer) => dispatch({ type: "duplicate", id: panel.id,
                patch: layer === "places" ? { view: "places" } : { view: "live", lv: layer === "live_ships" ? "ships" : "planes" } }),
            } : null}
            layersPanel={layersOpen ? (counts) => (
              <LayersPanel panel={panel} dispatch={dispatch} win={win} onWin={onWin} counts={counts} year={year} indicators={indicators}
                onClose={() => { setLayersOpen(false); setLayersFind(""); }} selection={selection} names={names} find={layersFind} />
            ) : null} />
        )}
        {compact && panel.view === "map" && !layersOpen && panel.layers && <LayersRail letters={panel.layers} onOpen={() => setLayersOpen(true)} />}
        {indicator && panel.view === "table" && year !== null && (
          <TableView panel={panel} indicator={indicator} indicators={indicators} year={year} names={names} selection={selection} dispatch={dispatch}
            hovered={hovered} onHover={onHover} clicks={clicks} exporter={exporter} />
        )}
        {indicator && panel.view === "chart" && (
          <ChartView panel={panel} indicator={indicator} indicators={indicators} year={year} names={names} selection={selection}
            dispatch={dispatch} hovered={hovered} onHover={onHover} clicks={clicks} exporter={exporter} />
        )}
        {indicator && panel.view === "scatter" && year !== null && (
          <ScatterView panel={panel} indicator={indicator} indicators={indicators} year={year} names={names} selection={selection}
            dispatch={dispatch} hovered={hovered} onHover={onHover} clicks={clicks} exporter={exporter} playing={playing.on} />
        )}
        {indicator && panel.view === "ranks" && (
          <RanksView panel={panel} indicator={indicator} names={names} selection={selection} dispatch={dispatch}
            hovered={hovered} onHover={onHover} clicks={clicks} exporter={exporter} />
        )}
        {indicator && (panel.view === "bands" || panel.view === "shares") && year !== null && (
          <PictureView view={panel.view} indicator={indicator} year={year} selection={selection} clicks={clicks} exporter={exporter} />
        )}
        {indicator && panel.view === "pyramid" && year !== null && (
          <PyramidView panel={panel} year={year} names={names} selection={selection} dispatch={dispatch} exporter={exporter} />
        )}
        {loose.map((p, i) => (
          <div key={p.key} className="panel-popup" style={place(p, i)}>{p.node}</div>
        ))}
      </div>
    </section>
  );
}

// Value bands or share of the world: every country's figure in the panel's year.
function PictureView({ view, indicator, year, selection, clicks, exporter }: {
  view: "bands" | "shares"; indicator: Indicator; year: number; selection: string[]; clicks: Clicks; exporter: React.RefObject<Exporter>;
}) {
  const [ranking, setRanking] = useState<Ranking | null>(null);
  const [error, setError] = useState<string | null>(null);
  const handlers = useClickHandlers(clicks);
  useEffect(() => {
    let live = true;
    setError(null);
    api.ranking(indicator.indicator_id, year).then((r) => live && setRanking(r)).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [indicator.indicator_id, year]);
  if (error) return <p className="error">{error}</p>;
  const pick = (id: string, e: React.MouseEvent) => handlers.click(id, e);
  return view === "bands"
    ? <CountryBands indicator={indicator} ranking={ranking} onPick={pick} selection={selection} exporter={exporter} fill />
    : <ShareCircle indicator={indicator} ranking={ranking} onPick={pick} exporter={exporter} fill />;
}

// This calendar year, held inside the indicator's range.
function todayIn(ind: Indicator): number {
  return Math.min(ind.last_year!, Math.max(ind.first_year!, new Date().getFullYear()));
}

// Steps the year forward once every PLAY_STEP ms until the indicator's last year.
const PLAY_STEP = 400;
function usePlay(year: number | null, first: number | null, last: number | null, step: (y: number) => void) {
  const [on, setOn] = useState(false);
  const cur = useRef({ year, last, step });
  cur.current = { year, last, step };
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => {
      const { year: y, last: l, step: s } = cur.current;
      if (y === null || l === null || y >= l) setOn(false);
      else s(y + 1);
    }, PLAY_STEP);
    return () => clearInterval(t);
  }, [on]);
  const toggle = () => {
    // Playing from the end starts again from the indicator's first year.
    if (!on && first !== null && year !== null && last !== null && year >= last) step(first);
    setOn(!on);
  };
  return { on, toggle };
}

type Clicks = { mode: ClickMode; activate: Activate };

// Mouse handlers for a country in a table row or chart. In select mode a single
// click waits a moment, so a double click (which opens the popup) can be told apart.
function useClickHandlers(clicks: Clicks) {
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  return {
    click: (entity: string, e: { shiftKey: boolean; clientX: number; clientY: number }) => {
      const at = { clientX: e.clientX, clientY: e.clientY };
      if (clicks.mode === "popup" || e.shiftKey) return clicks.activate(entity, { shift: e.shiftKey, double: false }, at);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => clicks.activate(entity, { shift: false, double: false }, at), 250);
    },
    double: (entity: string, e: { clientX: number; clientY: number }) => {
      if (clicks.mode !== "select") return;
      clearTimeout(timer.current);
      clicks.activate(entity, { shift: false, double: true }, { clientX: e.clientX, clientY: e.clientY });
    },
  };
}

// The panel's width, kept up to date as the layout or the window changes.
function useWidth(el: React.RefObject<HTMLElement | null>): number {
  const [w, setW] = useState(0);
  useEffect(() => {
    if (!el.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el.current);
    return () => ro.disconnect();
  }, [el]);
  return w;
}

// The compact toolbar's ⋯ menu: download, duplicate, maximise and close.
function MoreMenu({ children }: { children: React.ReactNode }) {
  const box = useRef<HTMLDetailsElement>(null);
  useOutsideClose(box);
  return (
    <details className="links more" ref={box}>
      <summary title="Download, duplicate, maximise or close this panel" aria-label="More for this panel">⋯</summary>
      <div className="links-menu" onClick={(e) => { if ((e.target as HTMLElement).closest("button.link") && box.current) box.current.open = false; }}>{children}</div>
    </details>
  );
}

// A click on the map (not a drag) closes the unpinned Layers panel; clicks inside the panel do not.
function closeOnMapClick(close: () => void, at: React.RefObject<[number, number] | null>) {
  return {
    onPointerDown: (e: React.PointerEvent) => {
      const t = e.target as HTMLElement;
      at.current = t.closest(".layers-panel") || !t.closest(".map-wrap canvas") ? null : [e.clientX, e.clientY];
    },
    onPointerUp: (e: React.PointerEvent) => {
      const a = at.current;
      if (a && Math.hypot(e.clientX - a[0], e.clientY - a[1]) < 5) close();
      at.current = null;
    },
  };
}

function useOutsideClose(box: React.RefObject<HTMLDetailsElement | null>) {
  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current?.open && !box.current.contains(e.target as Node)) box.current.open = false;
    };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, [box]);
}

// CSV of the panel's data and a PNG picture, from whatever the view registered.
function DownloadMenu({ exporter, panel, indicator, year, selection, names, inline = false }: {
  exporter: React.RefObject<Exporter>; panel: PanelState; indicator?: Indicator; year: number | null; selection: string[]; names: Map<string, string>;
  inline?: boolean; // its items only, inside the compact toolbar's ⋯ menu
}) {
  const box = useRef<HTMLDetailsElement>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const settings = useSettings();
  useOutsideClose(box);
  const close = () => {
    if (box.current) box.current.open = false;
    const more = inlineBox.current?.closest("details");
    if (more) more.open = false;
  };
  const inlineBox = useRef<HTMLDivElement>(null);
  const shown = selection.map((id) => names.get(id) ?? id);
  const title = `${indicator?.name ?? "Population pyramid"} (${VIEW_LABEL[panel.view].toLowerCase()}${year ? `, ${year}` : ""})`
    + (shown.length ? `: ${shown.slice(0, 6).join(", ")}${shown.length > 6 ? ` and ${shown.length - 6} more` : ""}` : "");
  const askParts = (): AskPart[] => {
    let csv = "";
    try { csv = exporter.current.csv?.() ?? ""; } catch { /* nothing drawn yet */ }
    const parts: AskPart[] = [
      { key: "data", kind: "data", label: `The panel's figures${indicator ? ` (${indicator.unit})` : ""}`,
        text: `${indicator ? `${indicator.name}, unit: ${indicator.unit}.\n` : ""}${csv.slice(0, 60_000)}` },
    ];
    if (indicator?.description) parts.push({ key: "description", kind: "description", label: `What "${indicator.name}" measures`, text: indicator.description });
    return parts;
  };
  const picture = async () => (await exporter.current.png?.()) ?? null;
  useRegisterChart(() => ({ title, parts: askParts, picture }));
  const ask = () => {
    openAsk({ title, parts: askParts(), indicator: indicator?.indicator_id, entity: selection.length === 1 ? selection[0] : undefined, picture });
    close();
  };
  const keepIt = async () => {
    let pic: string | undefined;
    try { pic = (await exporter.current.png?.()) ?? undefined; } catch { /* kept without a picture */ }
    const csv = exporter.current.csv?.();
    const query = toQuery({ ...DEFAULT_WORKSPACE, layout: "1", panels: [{ ...panel, id: "p0" }], selection, maximised: null, pins: [], board: [] });
    await keep({ kind: "chart", title, indicator: indicator?.indicator_id ?? null, entities: selection, query,
      table: csv ? { ...csvTable(csv), unit: indicator?.unit ?? null } : null, picture: pic });
    close();
  };
  const csv = () => {
    const text = exporter.current.csv?.();
    if (text) saveText(text, `${exporter.current.name ?? "worldmodel"}.csv`);
    close();
  };
  const png = async () => {
    try {
      const url = await exporter.current.png?.();
      if (url) saveUrl(url, `${exporter.current.name ?? "worldmodel"}.png`);
      setMsg(null);
      close();
    } catch (e) {
      setMsg(String((e as Error).message || e));
    }
  };
  const items = (
    <>
      <button className="link" onClick={csv}>{inline ? "⤓ " : ""}Data (CSV)</button>
      <button className="link" onClick={png}>{inline ? "⤓ " : ""}Picture (PNG)</button>
      <button className="link" onClick={keepIt} title="Keep this panel on the Highlights page: it reopens with these settings">Keep in Highlights</button>
      {settings.ai_enabled && <button className="link" onClick={ask} title="Ask the local AI about what this panel shows">Ask AI about this</button>}
      {msg && <p className="caption error">{msg}</p>}
    </>
  );
  if (inline) return <div ref={inlineBox} className="menu-group"><div className="menu-head">Download</div>{items}</div>;
  return (
    <details className="links download" ref={box}>
      <summary title="Download this panel's data or a picture" aria-label="Download">⤓</summary>
      <div className="links-menu">{items}</div>
    </details>
  );
}

// A picture of an ECharts chart: its SVG drawn onto a canvas under a title.
async function chartPng(chart: ECharts | null, title: string, note: string, footer: Promise<string[]>): Promise<string> {
  if (!chart || chart.isDisposed()) throw new Error("Nothing drawn yet");
  const lines = await footer;
  return titledPng(chart.getDataURL({ type: "svg", excludeComponents: ["dataZoom"] }), chart.getWidth(), chart.getHeight(), title, note, lines);
}

function LinksMenu({ panel, dispatch, short = false }: { panel: PanelState; dispatch: (a: Action) => void; short?: boolean }) {
  const box = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current?.open && !box.current.contains(e.target as Node)) box.current.open = false;
    };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);
  const n = LINKS.filter((l) => panel.links[l.key]).length;
  return (
    <details className="links" ref={box}>
      <summary title={`How this panel links to the others: group ${panel.group}, ${n} of ${LINKS.length} links on`} className={`group-${panel.group}`}>
        {short ? <b>{panel.group}</b> : <>Links <b>{panel.group}</b><span className="muted"> {n}/{LINKS.length}</span></>}
      </summary>
      <div className="links-menu">
        <div className="row">
          Group
          <div className="seg" role="group" aria-label="Link group">
            {(["A", "B"] as Group[]).map((g) => (
              <button key={g} className={g === panel.group ? "on" : ""} aria-pressed={g === panel.group}
                onClick={() => dispatch({ type: "panel", id: panel.id, patch: { group: g } })}>{g}</button>
            ))}
          </div>
        </div>
        {LINKS.map((l) => (
          <label key={l.key} title={l.hint}>
            <input type="checkbox" checked={panel.links[l.key]}
              onChange={(e) => dispatch({ type: "link", id: panel.id, key: l.key, on: e.target.checked })} />
            {l.label}
          </label>
        ))}
        <label title="Show the group's year plus this many years, e.g. -20 for a generation earlier">
          Year offset
          <input type="number" value={panel.offset} min={-200} max={200} step={1} disabled={!panel.links.year}
            onChange={(e) => dispatch({ type: "panel", id: panel.id, patch: { offset: Math.trunc(+e.target.value) || 0 } })} />
        </label>
        <p className="caption">Selection is shared by every panel that links it; the rest link within the group.</p>
      </div>
    </details>
  );
}

function useMapValues(indicator: string | null, year: number | null) {
  const [values, setValues] = useState<Value[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!indicator || year === null) { setValues([]); setError(null); return; }
    let live = true;
    mapValues(indicator, year)
      .then((v) => { if (live) { setValues(v); setError(null); } })
      .catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [indicator, year]);
  return { values, error };
}

function sourceLine(indicator: Indicator) {
  const s = indicator.sources[0]?.source_id;
  return s ? (SOURCE_SHORT[s] ?? s) : "";
}

// The map page's key card, as the panel runs it: open or folded, layers hidden for now, and what its clicks do.
type KeyOpts = {
  open: boolean; onOpen: (open: boolean) => void; hidden: string;
  onLayer: (key: string, act: "toggle" | "only" | "all" | "settings") => void;
  unitHelp: React.ReactNode; onSelect: (isos: string[]) => void; onCounts: (layer: string) => void;
};

function MapView({ panel, indicator: indicatorNow, year, selection, indicators, hovered, onHover, scale, onValues, cameraBus, clicks, popups, sparkline, exporter, win, layersPanel, keyOpts = null, onNow = () => {} }: {
  panel: PanelState; indicator: Indicator | null; year: number | null; selection: string[]; indicators: Indicator[];
  hovered: string | null; onHover: (e: string | null) => void; scale?: Scale;
  onValues: (id: string, v: Value[] | null) => void; cameraBus: CameraBus;
  clicks: Clicks; popups: PanelPopup[]; sparkline: boolean; exporter: React.RefObject<Exporter>;
  win: string; layersPanel: ((counts: Record<string, string>) => React.ReactNode) | null;
  keyOpts?: KeyOpts | null; // the key as a card on the map (left out: rows under the map)
  onNow?: () => void; // leave history mode (Then)
}) {
  // Layers hidden for now from the key are left off the map (they stay on in the panel and its link).
  const hidden = keyOpts?.hidden ?? "";
  const panelSettings = useSettings();
  // History mode (Then): today's figure and today-only layers are put aside (back with Now).
  const thenOn = isThen(panel.layers);
  const indicator = thenOn ? null : indicatorNow;
  const asked = hidden ? [...panel.layers].filter((l) => !hidden.includes(l)).join("") : panel.layers;
  const letters = thenOn ? thenLetters(asked, !!panelSettings.history_keep_today) : asked;
  const marks = useMapMarks(letters, win, year);
  const pastYear = useMapYear();
  const mapStyle = panelStyle(panel.ms, panelSettings.map_style_default);
  const hexOn = useMemo(() => MAP_LAYERS.filter((m) => panel.hx.includes(m.letter)).map((m) => m.id), [panel.hx]);
  const monthOn = hasMonthLayer(letters);
  const thenBorders = letters.includes("Ý") || letters.includes(OHM_LETTER); // Borders of the time: today's outlines hidden meanwhile
  // In history mode the month follows the Then year (CShapes runs 1886-2019; sea ice from 1978).
  useEffect(() => {
    if (thenOn && monthOn && pastYear >= 1886) setMapMonth(`${Math.min(pastYear, new Date().getFullYear() - 1)}-07`);
  }, [thenOn, monthOn, pastYear]);
  const plainBorders = panelSettings.plain_map_borders;
  const historicOn = panelSettings.history_map_places !== false; // World in year brings castles and historic places
  const timed = MAP_LAYERS.some((m) => m.timed && letters.includes(m.letter));
  const { values, error } = useMapValues(indicator?.indicator_id ?? null, year);
  // A sector's trade routes (the "?" layer): the biggest ones, or only those of the country whose popup is open
  // (else the one selected country).
  const routesOn = letters.includes(ROUTES_LETTER) && hasRoutes(indicator?.indicator_id);
  const focusOn = popups.find((p) => !p.pinned)?.entity ?? (selection.length === 1 ? selection[0] : null);
  const routes = useSectorRoutes(routesOn ? indicator!.indicator_id : null, year, focusOn);
  // Countries whose figure this year sources disagree about, hatched (Settings > Look of charts).
  const sureSettings = useSettings();
  const hatchOn = !!indicator && sureSettings.sure_map_hatch !== false && (sureSettings.sure_marks ?? "disagree") !== "off";
  const sureKinds = useSureKinds();
  const hatchMarks = useSureMarks(hatchOn && indicator ? [indicator.indicator_id] : []);
  const hatched = useMemo(() => {
    if (!hatchOn || !indicator || year === null) return [];
    const mk = hatchMarks.get(indicator.indicator_id) ?? null;
    return values.filter((v) => sureOf(sureKinds, mk, indicator.indicator_id, v.entity_id, year).mark === "disputed").map((v) => v.entity_id);
  }, [hatchOn, indicator, year, values, hatchMarks, sureKinds]);
  useEffect(() => { onValues(panel.id, values); }, [panel.id, values, onValues]);
  useEffect(() => () => onValues(panel.id, null), [panel.id, onValues]);
  const range = useRange(sparkline && indicator ? indicator.indicator_id : null);
  const spark: Spark | null = useMemo(() => (range && year !== null ? { years: range.years, rows: range.rows, upTo: year } : null), [range, year]);
  const overlays: Overlay[] = popups.flatMap((p) => (p.at && "lng" in p.at ? [{ key: p.key, lng: p.at.lng, lat: p.at.lat, shift: p.shift, node: p.node }] : []));
  const map = useRef<maplibregl.Map | null>(null);
  const [mapObj, setMapObj] = useState<maplibregl.Map | null>(null);
  const onMap = useCallback((m: maplibregl.Map | null) => { map.current = m; setMapObj(m); }, []);
  // A past war played step by step (the War picker): its two sides' colours in place of the states', the rest of history mode aside.
  const wars = useWars(thenOn);
  const warAt = useWarAt();
  const war = thenOn && warAt ? wars?.find((w) => w.id === warAt.id) ?? null : null;
  const warStep = war ? Math.min(warAt!.step, war.steps.length - 1) : 0;
  const warLands = useWarLands(war);
  useEffect(() => { if (war && war.steps[warStep].year !== pastYear) playWar(null); }, [war, warStep, pastYear]); // the year was moved elsewhere
  const coloured = useWeaponAreas(marks.areas, thenOn && !war && !!panelSettings.history_map_weapons, pastYear);
  const thenAreas = useMemo(() => (war ? warAreas(marks.areas, war, warStep, warLands) : coloured), [war, warStep, warLands, marks.areas, coloured]);
  const battles = useBattleMarks(thenOn && !war, pastYear, panelSettings.history_map_window ?? 25);
  const viewBox = useViewBox(mapObj, thenOn);
  const { here, error: hereError, loading: hereLoading } = useHistoryHere(viewBox, pastYear, thenOn && !war, "");
  const eventYears = useEventYears(viewBox, thenOn);
  const mixOn = letters.includes("M");
  // The cartogram layer: circles sized by its own figure; "Map's colours" colours them as the countries are.
  const diverging = !!indicator && DIVERGING.has(indicator.indicator_id);
  const ownScale = useMemo(() => scale ?? (values.length ? makeScale(values.map((v) => v.value), diverging) : null), [scale, values, diverging]);
  const carto = useCartogram(letters.includes(CARTO_LETTER), panel.cg, year, indicators, indicator ? values : [], indicator ? ownScale : null);
  const cartoKey = carto.info ? <CartoKey info={carto.info} onChange={keyOpts ? () => keyOpts.onLayer(CARTO_LETTER, "settings") : undefined} /> : null;
  const wxOn = hasWeather(letters);
  const [wxPoint, setWxPoint] = useState<[number, number] | null>(null);
  useEffect(() => { if (!wxOn) setWxPoint(null); }, [wxOn]);
  // Crops and animals: tiles drawn by the API for the panel's choices; a click opens the square's card.
  const farmOn = letters.includes(FARM_LETTER);
  const farmChoicesNow = useFarmChoices(farmOn);
  const farmOpts = useMemo(() => farmOptions(panel.fa), [panel.fa]);
  const [farmPoint, setFarmPoint] = useState<[number, number] | null>(null);
  useEffect(() => { if (!farmOn) setFarmPoint(null); }, [farmOn]);
  const farmFade = panelSettings.map_layer_opacity?.[FARM_LETTER];
  // Weather by month: tiles for the measure picked in Layers and the map's month; a click opens the square's card.
  const wgOn = letters.includes(WGRID_LETTER);
  const wgChoicesNow = useWgChoices(wgOn);
  const { month: mapMonthShown } = useMapMonth();
  // OpenHistoricalMap's border lines: in Then (unless Settings says Cliopatria only), or ticked as a layer
  // (Borders of the time, OpenHistoricalMap) on today's map, where they follow the month bar.
  const ohmSource = panelSettings.history_border_source ?? "both";
  const ohmOn = letters.includes(OHM_LETTER) || (thenOn && !war && panelSettings.history_ohm !== false && ohmSource !== "cliopatria");
  const ohmAt = thenOn || panelSettings.history_ohm_date === "july" ? ohmDate(thenOn ? pastYear : +mapMonthShown.slice(0, 4)) : ohmDate(0, mapMonthShown);
  const ohmCoverage = useOhmCoverage(thenOn && ohmOn);
  const wgM = wgMeasure(panelSettings.weather_grid_measure);
  const wgS = wgShow(panelSettings.weather_grid_show);
  const wgInfo = wgChoicesNow?.measures.find((x) => x.id === wgM);
  const [wgPoint, setWgPoint] = useState<[number, number] | null>(null);
  useEffect(() => { if (!wgOn) setWgPoint(null); }, [wgOn]);
  const wgFade = panelSettings.map_layer_opacity?.[WGRID_LETTER];
  const rasters = useMemo(() => [
    ...(farmOn && farmChoicesNow?.loaded
      ? [{ letter: FARM_LETTER, tiles: farmTiles(farmOpts, farmChoicesNow.vintage), attribution: "Crops: MapSPAM 2020 (IFPRI); farm animals: FAO GLW 4",
        maxzoom: 10, over: true, opacity: farmFade ?? 1 }] : []),
    ...(wgOn && wgInfo?.loaded
      ? [{ letter: WGRID_LETTER, tiles: wgTiles(wgM, mapMonthShown, wgS, wgChoicesNow?.vintage), attribution: "Weather by month: ERA5 (Copernicus C3S)",
        maxzoom: 7, over: true, opacity: wgFade ?? 1 }] : []),
    ...marks.rasters,
  ], [farmOn, farmChoicesNow, farmOpts, farmFade, wgOn, wgInfo, wgM, mapMonthShown, wgS, wgChoicesNow, wgFade, marks.rasters]);
  // Swipe two picture layers (Layers > How solid the pictures are): the right one on a second map over this one.
  const swipe = useSwipe(panel.id);
  const swipeOn = !!swipe && swipe.left !== swipe.right && rasters.some((r) => r.letter === swipe.left) && rasters.some((r) => r.letter === swipe.right);
  const [swipePos, setSwipePos] = useState(50);
  const [swipeMap, setSwipeMap] = useState<maplibregl.Map | null>(null);
  useMapSync(swipeOn ? mapObj : null, swipeOn ? swipeMap : null);
  const mainRasters = useMemo(() => (swipeOn ? rasters.filter((r) => r.letter !== swipe!.right) : rasters), [swipeOn, swipe, rasters]);
  const swipeRasters = useMemo(() => (swipeOn ? rasters.filter((r) => r.letter === swipe!.right) : []), [swipeOn, swipe, rasters]);
  const layerName = (l: string) => MAP_LAYERS.find((m) => m.letter === l)?.label ?? l;
  const legend = useMemo(() => [
    ...marks.legend,
    ...(farmOn ? farmLegend(farmOpts, farmChoicesNow).map((l) => ({ ...l, shape: "dot" as const })) : []),
    ...(wgOn ? wgLegend(wgInfo, wgS).map((l) => ({ ...l, shape: "dot" as const })) : []),
  ], [farmOn, farmOpts, farmChoicesNow, wgOn, wgInfo, wgS, marks.legend]);
  // A news mark opens the news panel (other marks open their link as before).
  const [newsKey, setNewsKey] = useState<string | null>(null);
  const newsHit = newsKey ? marks.watch.find((h) => h.key === newsKey) ?? null : null;
  const [ndId, setNdId] = useState<number | null>(null);
  const [ndGroup, setNdGroup] = useState<{ ids: number[]; title: string } | null>(null); // a news group or badge clicked
  const [shade, setShade] = useState<MixShade>(null);
  useEffect(() => { if (!mixOn) setShade(null); }, [mixOn]);
  const shaded = mixOn && !!shade;
  const title = indicator ? `${indicator.name}, ${year}` : "Map";
  exporter.current = {
    name: indicator ? fileName(indicator.indicator_id, year ?? 0) : "map",
    csv: () => csvText(["entity_id", "indicator_id", "year", "value", "status"],
      values.map((v) => [v.entity_id, indicator?.indicator_id ?? "", year, v.value, v.status])),
    png: async () => {
      const shown: string[] = MAP_LAYERS.filter((m) => !m.made && letters.includes(m.letter)).map((m) => m.id);
      const overlaySources = shown.length ? (await mapLayers().catch(() => [])).filter((l) => shown.includes(l.layer_id)).map((l) => l.source_id) : [];
      const footer = await credits([...(indicator ? sourcesOf(indicator) : []), ...overlaySources], ["Borders: Natural Earth (public domain)."]);
      return new Promise((ok, fail) => {
        const m = map.current;
        if (!m) return fail(new Error("The map is not ready yet"));
        // The canvas is only readable during a render, so ask for one and copy it then.
        m.once("render", () => {
          const c = m.getCanvas();
          titledPng(c.toDataURL("image/png"), c.clientWidth, c.clientHeight, title, indicator ? `${values.length} countries with data.` : "", footer).then(ok, fail);
        });
        m.triggerRepaint();
      });
    },
  };
  const caption = (hint: string) => (
    <>
      {thenOn ? <>Then, {yl(pastYear)}: {ohmSource === "ohm" ? "" : <>states and empires from Seshat&apos;s Cliopatria{panelSettings.history_map_weapons ? " coloured by the weapons they had" : ""}, </>}{ohmOn ? "border lines and names from OpenHistoricalMap (dated to the day; thin before about 1700), " : ""} events within {panelSettings.history_map_window ?? 25} years, castles and forts standing then, rings for battles that changed weapons.
        {!panelSettings.history_keep_today && setAside(asked) ? ` Put aside until Now: ${MAP_LAYERS.filter((m) => setAside(asked).includes(m.letter)).map((m) => m.label).join(", ")}.` : ""} </> : null}
      {shaded ? `${shade.label}, each country's latest year (Our World in Data energy). ` : null}{!shaded && indicator && isSector(indicator.indicator_id) ? <SectorCaption indicator={indicator} values={values} routes={routes} /> : null}{shaded || thenOn ? "" : indicator ? `${sourceLine(indicator)}. ${values.length} countries with data.` : "No background indicator: only the layers."}{indicator && scale ? " Colour scale shared with linked maps." : ""}{!shaded && hatched.length ? ` Hatched: ${hatched.length} where sources disagree.` : ""}
      {timed ? ` Events and timed layers: ${marks.start} to ${marks.end}.` : ""} {hint}
    </>
  );
  const hint = wxOn ? "Click anywhere for that place's forecast; shift-click a country to select it."
    : clicks.mode === "popup" ? "Click a country for its popup; shift-click to select it." : "Click a country to select it; double-click for its popup.";
  return (
    <Guarded>
      {error && <p className="error">{error}</p>}
      <WorldMap
        fill
        values={shaded ? shade.values : values}
        unit={shaded ? "%" : indicator?.unit ?? ""}
        decimals={shaded ? 1 : indicator?.decimals ?? 0}
        diverging={!shaded && !!indicator && DIVERGING.has(indicator.indicator_id)}
        hideScale={shaded || !indicator}
        borders={(shaded || !!indicator || plainBorders) && !thenBorders && !war}
        mapStyle={mapStyle}
        look={panel.bg ? (panel.bg as Settings["map_look"]) : null}
        hexOn={hexOn}
        selected={selection}
        onPick={(iso, e) => clicks.activate(iso, { shift: e.shift, double: e.double }, { lng: e.lngLat[0], lat: e.lngLat[1] })}
        doubleClick={clicks.mode === "select"}
        scale={shaded ? shade.scale : scale}
        hovered={hovered}
        onHover={onHover}
        camera={{ bus: cameraBus, id: panel.id, group: panel.group, linked: panel.links.camera }}
        overlays={overlays}
        spark={spark}
        onMap={onMap}
        hatched={shaded ? [] : hatched}
        layers={withHistoric(MAP_LAYERS.filter((m) => !m.made && letters.includes(m.letter)).map((m) => m.id),
          letters.includes("y") && historicOn && !war)}
        layerFilter={marks.filters}
        historyYear={marks.historyYear}
        outlines={marks.outlines}
        marks={letters.includes("e") || letters.includes("n") || letters.includes("y") || letters.includes(NEWSDESK_LETTER) || letters.includes("3") ? (war ? [] : thenOn ? [...marks.marks, ...battles] : marks.marks) : []}
        lines={routes || marks.lines ? [...(routes?.routes.map((r) => ({ from: r.from, to: r.to, value: r.value,
          text: `${escHtml(r.from_name)} → ${escHtml(r.to_name)}: <b>${money(r.value)}</b>${routes.year !== year ? ` (${routes.year})` : ""}` })) ?? []),
          ...(marks.lines ?? [])] : undefined}
        legend={war ? [] : legend}
        areas={thenOn ? thenAreas : marks.areas}
        raster={mainRasters}
        onPoint={wxOn ? setWxPoint : wgOn ? setWgPoint : farmOn ? setFarmPoint : null}
        onMark={(k) => {
          if (k.startsWith("nd:") && marks.newsdesk) { setNewsKey(null); setNdGroup(null); setNdId(+k.slice(3)); return; }
          // A battle of one of the wars that can be played: its card offers that, beside its article.
          const mk = thenOn ? [...marks.marks, ...battles].find((x) => x.key === k) : null;
          const hit = mk ? warOfMark(wars, mk, pastYear, panelSettings.history_map_window ?? 25) : null;
          if (mk && hit && mapObj) { warPopup(mapObj, mk, hit); return "only"; }
          if (!marks.watch.some((h) => h.key === k)) return false;
          setNdId(null);
          setNewsKey(k);
        }}
        news={marks.news}
        onNews={(keys, title) => {
          const ids = keys.filter((k) => k.startsWith("nd:")).map((k) => +k.slice(3));
          if (ids.length && marks.newsdesk) { setNewsKey(null); setNdGroup({ ids, title }); setNdId(ids[0]); return; }
          const w = keys.find((k) => marks.watch.some((h) => h.key === k));
          if (w) { setNdId(null); setNewsKey(w); }
        }}
        cartogram={carto.layer}
        spikes={panel.sp ? { layers: MAP_LAYERS.filter((m) => panel.sp.includes(m.letter) && letters.includes(m.letter) && !!SPIKES[m.id]).map((m) => m.id),
          country: panel.sp.includes(COUNTRY_SPIKE_LETTER) && !!indicator && !shaded } : null}
        mapKey={keyOpts && !war ? {
          open: keyOpts.open, onOpen: keyOpts.onOpen,
          title: shaded ? shade.label : indicator ? `${indicator.name}, ${year}` : "Layers",
          layers: MAP_LAYERS.filter((m) => panel.layers.includes(m.letter)).map((m) => ({
            key: m.letter, id: m.id, label: m.label, color: layerSwatch(m), hidden: hidden.includes(m.letter),
            details: DETAIL_LAYERS.has(m.id) ? detailsHref(m.id) : null })),
          onLayer: keyOpts.onLayer, info: caption(hint), unitHelp: indicator && !shaded ? keyOpts.unitHelp : null,
          onSelect: keyOpts.onSelect, onCounts: keyOpts.onCounts, extra: cartoKey,
        } : null}
      />
      {swipeOn && (
        <SwipeOver host={mapObj} pos={swipePos} setPos={setSwipePos} left={`${layerName(swipe!.left)} and the rest`} right={layerName(swipe!.right)}>
          <WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} hideScale legend={[]} raster={swipeRasters} onMap={setSwipeMap} />
        </SwipeOver>)}
      {war && <WarPlayer map={mapObj} war={war} step={warStep} land={warLands?.[warStep] ?? null} />}
      <Peoples map={mapObj} on={thenOn && !war && pastYear <= 1900 && panelSettings.history_map_peoples !== false} year={pastYear} />
      <TradeRoutes map={mapObj} on={letters.includes(TRADE_LETTER) && !war} year={thenOn ? pastYear : null} voyages={panelSettings.history_map_voyages !== false} />
      {thenOn && !war && <HistoryHere here={here} loading={hereLoading} error={hereError} year={pastYear} map={mapObj} />}
      {monthOn && !thenOn && <MonthBar style={mapStyle} iceOnly={[...letters].every((l) => !monthLetters().includes(l) || l === "ß")}
        from={[...letters].every((l) => !monthLetters().includes(l) || l === WGRID_LETTER || l === "ß") && wgOn
          ? `${wgInfo?.first ?? 1991}-01` : null} />}
      {war && <WarBar war={war} step={warStep} />}
      {thenOn && !war && <HistoryBar year={pastYear} eras={here?.eras ?? WORLD_ERAS} eventYears={eventYears}
        onNow={onNow} coverage={ohmCoverage} />}
      <OhmBorders map={mapObj} on={ohmOn} date={ohmAt} inner={panelSettings.history_ohm_inner ?? "zoom"} dark={!!mapStyle}
        fadeOther={thenOn && ohmSource === "both"} />
      {newsHit && <NewsPanel hit={newsHit} start={marks.start} end={marks.end} onClose={() => setNewsKey(null)} />}
      {ndId != null && marks.newsdesk && <NewsdeskPanel data={marks.newsdesk} id={ndId} group={ndGroup} period={marks.newsLabel}
        onClose={() => { setNdId(null); setNdGroup(null); }} />}
      {mixOn && <MixOverlay map={mapObj} onShade={setShade} />}
      {!thenOn && panelSettings.map_tour !== false && <MapTour map={mapObj} />}
      {wxOn && <WeatherOverlay map={mapObj} letters={letters} point={wxPoint} onClosePoint={() => setWxPoint(null)} />}
      {wgOn && !wxOn && wgPoint && <WeatherSquareCard point={wgPoint} onClose={() => setWgPoint(null)} />}
      {farmOn && !wxOn && !wgOn && farmPoint && <FarmCard point={farmPoint} onClose={() => setFarmPoint(null)} />}
      {layersPanel?.(marks.counts)}
      {!keyOpts && cartoKey}
      {!keyOpts && <p className="caption">{caption(hint)}</p>}
    </Guarded>
  );
}

// The biggest trade routes behind a sector map figure, for the routes layer.
function useSectorRoutes(indicator: string | null, year: number | null, entity: string | null): SectorMapRoutes | null {
  const [got, setGot] = useState<SectorMapRoutes | null>(null);
  useEffect(() => {
    if (!indicator) { setGot(null); return; }
    let live = true;
    api.sectorRoutes(indicator, year, entity).then((r) => live && setGot(r)).catch(() => live && setGot(null));
    return () => { live = false; };
  }, [indicator, year, entity]);
  return indicator ? got : null;
}

// What the key says about a sector figure: the top three, the routes drawn, and the sector's page.
function SectorCaption({ indicator, values, routes }: { indicator: Indicator; values: Value[]; routes: SectorMapRoutes | null }) {
  const top = [...values].filter((v) => v.value !== null).sort((a, b) => b.value - a.value).slice(0, 3);
  const sector = indicator.sector?.sector;
  return (
    <>
      {top.length ? <>Top: {top.map((v) => `${v.entity_id} ${formatValue(v.value, indicator.unit, indicator.decimals)}`).join(" · ")}. </> : null}
      {routes ? (routes.routes.length
        ? `Lines: the ${routes.routes.length} biggest routes${routes.entity ? ` to and from ${routes.entity}` : ""}${routes.year ? `, ${routes.year}` : ""}, wider for more. `
        : "No routes stored for this one. ") : null}
      {sector ? <><Link href={`/sectors/${sector}`}>Open the sector page</Link>. </> : null}
    </>
  );
}

// Every country's values over all years, for the hover sparkline; once per indicator.
const rangeCache = new Map<string, Promise<MapRange>>();
function useRange(indicator: string | null): MapRange | null {
  const [range, setRange] = useState<MapRange | null>(null);
  useEffect(() => {
    if (!indicator) { setRange(null); return; }
    let live = true;
    if (!rangeCache.has(indicator)) {
      const p = api.mapRange(indicator);
      p.catch(() => rangeCache.delete(indicator));
      rangeCache.set(indicator, p);
    }
    rangeCache.get(indicator)!.then((r) => live && setRange(r)).catch(() => {});
    return () => { live = false; };
  }, [indicator]);
  return range;
}

// Several indicators for one year, handed over together once all have arrived, so
// a chart built from them never draws one indicator's new year against another's
// old one. The values stay on the previous year until then.
function useYearValues(indicators: string[], year: number) {
  const [state, setState] = useState<{ values: Value[][]; error: string | null }>({ values: indicators.map(() => []), error: null });
  const key = indicators.join("|");
  useEffect(() => {
    let live = true;
    Promise.all(indicators.map((i) => mapValues(i, year)))
      .then((v) => live && setState({ values: v, error: null }))
      .catch((e) => live && setState((s) => ({ ...s, error: String(e.message || e) })));
    return () => { live = false; };
  }, [key, year]); // eslint-disable-line react-hooks/exhaustive-deps
  return state;
}

// Values for one indicator and year, shared by every panel that asks (a page load's worth).
const mapCache = new Map<string, Promise<Value[]>>();
function mapValues(indicator: string, year: number): Promise<Value[]> {
  const key = `${indicator}|${year}`;
  if (!mapCache.has(key)) {
    const p = api.map(indicator, year);
    p.catch(() => mapCache.delete(key));
    mapCache.set(key, p);
  }
  return mapCache.get(key)!;
}

// A table of countries against several indicators: the panel's indicator first, optionally its
// change over ten years, then any columns added with "Add column" (each at the panel's year or a
// year of its own). Drawn by MultiTable, which other pages can use too.
function TableView({ panel, indicator, indicators, year, names, selection, dispatch, hovered, onHover, clicks, exporter }: {
  panel: PanelState; indicator: Indicator; indicators: Indicator[]; year: number; names: Map<string, string>;
  selection: string[]; dispatch: (a: Action) => void; hovered: string | null; onHover: (e: string | null) => void;
  clicks: Clicks; exporter: React.RefObject<Exporter>;
}) {
  const handlers = useClickHandlers(clicks);
  const known = (id: string) => indicators.some((i) => i.indicator_id === id);
  const extras = colSpecs(panel.cols).filter((c) => known(c.indicator) && !(c.indicator === panel.indicator && c.year === null));
  const change = panel.cols.includes(CHANGE_COL);
  const fill = !panel.cols.includes(EXACT_FLAG);
  const shade = panel.cols.includes(SHADE_FLAG);
  const specs: ColSpec[] = [
    { indicator: panel.indicator, year: null },
    ...(change ? [{ indicator: panel.indicator, year: null, change: 10 }] : []),
    ...extras,
  ];
  const { columns, error } = useTableColumns(specs, year, indicators, fill);
  const [pin, setPin] = useState(true);
  const [only, setOnly] = useState(false);
  const [sureFilter, setSureFilter] = useState<SureFilter>("all");
  const sureSetting = useSettings().sure_marks ?? "disagree";
  const sureKinds = useSureKinds();
  const sureMarks = useSureMarks(columns.map((c) => c.indicator ?? ""));
  // The sort is kept in the panel's cols (so in the link), as a column position.
  const sorted = parseSort(panel.cols);
  const sortKey = sorted.col === "name" ? "name" : (columns[sorted.col] ?? columns[0])?.key ?? "";
  const model = useTableModel(columns, names, {
    first: pin ? selection : [], only: only && selection.length ? selection : undefined,
    sort: { by: sortKey, desc: sorted.desc },
    onSort: (s) => {
      const i = columns.findIndex((c) => c.key === s.by);
      setSort(s.by === "name" ? "name" : Math.max(0, i), s.desc);
    },
  });

  // The panel's cols: its flags, then the added columns in order.
  const flags = (on: Record<string, boolean>) => [CHANGE_COL, EXACT_FLAG, SHADE_FLAG].filter((f) => (f in on ? on[f] : panel.cols.includes(f)));
  const sortNow = panel.cols.filter((c) => SORT_TOKEN.test(c)).slice(0, 1);
  const setCols = (cols: ColSpec[], on: Record<string, boolean> = {}, sort: string[] = sortNow) =>
    dispatch({ type: "panel", id: panel.id, patch: { cols: [...flags(on), ...sort, ...[...new Set(cols.map(colToken))].slice(0, MAX_COLS)] } });
  // Sorting by the first column, highest first, is the default and is left out of the link.
  const setSort = (col: number | "name", desc: boolean) => setCols(extras, {}, col === 0 && desc ? [] : [sortToken(col, desc)]);
  const setFlag = (f: string, v: boolean) => setCols(extras, { [f]: v });
  const first = 1 + (change ? 1 : 0); // columns before the added ones
  const headTools = (c: TableColumn, i: number) => {
    if (i < first) return null;
    const k = i - first;
    const spec = extras[k];
    // The sort follows its column when columns move, and goes back to the first when its column goes.
    const at = sorted.col;
    const move = (d: number) => {
      const next = [...extras];
      [next[k], next[k + d]] = [next[k + d], next[k]];
      setCols(next, {}, at === i ? [sortToken(i + d, sorted.desc)] : at === i + d ? [sortToken(i, sorted.desc)] : sortNow);
    };
    return (
      <ColumnMenu label={c.label} year={spec.year} panelYear={year} indicator={indicators.find((x) => x.indicator_id === spec.indicator)}
        canLeft={k > 0} canRight={k < extras.length - 1} onLeft={() => move(-1)} onRight={() => move(1)}
        onYear={(y) => setCols(extras.map((e, j) => (j === k ? { ...e, year: y } : e)))}
        onRemove={() => setCols(extras.filter((_, j) => j !== k), {},
          at === i ? [] : typeof at === "number" && at > i ? [sortToken(at - 1, sorted.desc)] : sortNow)} />
    );
  };

  const title = columns.length > 1 ? `${columns.length} indicators, ${year}` : `${indicator.name}, ${year}`;
  exporter.current = {
    name: fileName(columns.length > 1 ? `${indicator.indicator_id}-and-${columns.length - 1}-more` : indicator.indicator_id, "table", year),
    csv: () => csvText(["rank", "entity_id", "name", ...columns.flatMap((c) => [`${c.label} (${c.year})`, `${c.label} status`, `${c.label} year`])],
      model.rows.map((id) => [model.ranks.get(id), id, names.get(id) ?? id,
        ...columns.flatMap((c) => { const v = c.values.get(id); return [v?.value, v?.status, v ? (v.year ?? c.year) : undefined]; })])),
    png: async () => tablePng(title, ["Rank", "Country", ...columns.map((c) => c.year !== year ? `${c.label} (${c.year})` : c.label)],
      model.rows.map((id) => [String(model.ranks.get(id) ?? "–"), names.get(id) ?? id, ...columns.map((c) => cellText(c, c.values.get(id)))]),
      40, await credits([...new Set(specs.flatMap((sp) => sourcesOf(indicators.find((x) => x.indicator_id === sp.indicator))))])),
  };
  const compact = useDensity() === "compact";
  const filled = columns.some((c) => [...c.values.values()].some((v) => v.year));
  const projected = columns.some((c) => [...c.values.values()].some((v) => v.status === "P"));
  const full = extras.length >= MAX_COLS;

  return (
    <>
      {error && <p className="error">{error}</p>}
      {compact ? (
        <div className="table-tools">
        {full ? <span className="small muted">{MAX_COLS} added columns at most</span> : (
          <IndicatorSelect indicators={indicators.filter((i) => i.available)} value="" label="Add a column" placeholder="+ Add column"
            className="add-col" onChange={(id) => id && id !== NO_INDICATOR && setCols([...extras, { indicator: id, year: null }])} />
        )}
        <label className="small">Sort by
          <select value={model.sort.by} onChange={(e) => model.setSort({ by: e.target.value, desc: e.target.value !== "name" })}>
            <option value="name">Country name</option>
            {columns.map((c) => <option key={c.key} value={c.key}>{c.label}{c.year !== year ? ` (${c.year})` : ""}</option>)}
          </select>
          <button className="small" title={model.sort.desc ? "Highest first: click for lowest first" : "Lowest first: click for highest first"}
            onClick={() => model.setSort({ ...model.sort, desc: !model.sort.desc })}>
            {model.sort.by === "name" ? (model.sort.desc ? "Z–A" : "A–Z") : model.sort.desc ? "Highest first ↓" : "Lowest first ↑"}
          </button>
        </label>
          <TableOptions>
        <label className="small" title="A column with the change in the panel's indicator over the ten years to the panel's year">
          <input type="checkbox" checked={change} onChange={(e) => setFlag(CHANGE_COL, e.target.checked)} /> Change over 10 years</label>
        <label className="small" title={`A country with no figure for the year shows its latest figure from up to ${FILL_BACK} years before, with that year beside it`}>
          <input type="checkbox" checked={fill} onChange={(e) => setFlag(EXACT_FLAG, !e.target.checked)} /> Fill gaps from earlier years</label>
        <label className="small" title="Tint each cell by where it stands in its column: darker is higher">
          <input type="checkbox" checked={shade} onChange={(e) => setFlag(SHADE_FLAG, e.target.checked)} /> Shade</label>
        {sureSetting !== "off" && (
          <label className="small" title="How sure each figure is: whether its sources agree (Settings > Look of charts)">How sure
            <select value={sureFilter} onChange={(e) => setSureFilter(e.target.value as SureFilter)}>
              <option value="all">All figures</option>
              <option value="hide">Grey out disputed</option>
              <option value="disputed">Only rows with a disputed figure</option>
              <option value="solid">Only rows where sources agree</option>
            </select>
          </label>
        )}
        <label className="small"><input type="checkbox" checked={pin} onChange={(e) => setPin(e.target.checked)} /> Selected first</label>
        <label className={`small${selection.length ? "" : " muted"}`} title={selection.length ? "Show only the selected countries" : "Select countries first"}>
          <input type="checkbox" checked={only && selection.length > 0} disabled={!selection.length} onChange={(e) => setOnly(e.target.checked)} /> Only selected</label>
        {extras.length > 0 && <button className="small" onClick={() => setCols([])}>Remove added columns</button>}
          </TableOptions>
        </div>
      ) : (
        <div className="table-tools">
        {full ? <span className="small muted">{MAX_COLS} added columns at most</span> : (
          <IndicatorSelect indicators={indicators.filter((i) => i.available)} value="" label="Add a column" placeholder="+ Add column"
            className="add-col" onChange={(id) => id && id !== NO_INDICATOR && setCols([...extras, { indicator: id, year: null }])} />
        )}
        <label className="small" title="A column with the change in the panel's indicator over the ten years to the panel's year">
          <input type="checkbox" checked={change} onChange={(e) => setFlag(CHANGE_COL, e.target.checked)} /> Change over 10 years</label>
        <label className="small" title={`A country with no figure for the year shows its latest figure from up to ${FILL_BACK} years before, with that year beside it`}>
          <input type="checkbox" checked={fill} onChange={(e) => setFlag(EXACT_FLAG, !e.target.checked)} /> Fill gaps from earlier years</label>
        <label className="small" title="Tint each cell by where it stands in its column: darker is higher">
          <input type="checkbox" checked={shade} onChange={(e) => setFlag(SHADE_FLAG, e.target.checked)} /> Shade</label>
        <label className="small">Sort by
          <select value={model.sort.by} onChange={(e) => model.setSort({ by: e.target.value, desc: e.target.value !== "name" })}>
            <option value="name">Country name</option>
            {columns.map((c) => <option key={c.key} value={c.key}>{c.label}{c.year !== year ? ` (${c.year})` : ""}</option>)}
          </select>
          <button className="small" title={model.sort.desc ? "Highest first: click for lowest first" : "Lowest first: click for highest first"}
            onClick={() => model.setSort({ ...model.sort, desc: !model.sort.desc })}>
            {model.sort.by === "name" ? (model.sort.desc ? "Z–A" : "A–Z") : model.sort.desc ? "Highest first ↓" : "Lowest first ↑"}
          </button>
        </label>
        {sureSetting !== "off" && (
          <label className="small" title="How sure each figure is: whether its sources agree (Settings > Look of charts)">How sure
            <select value={sureFilter} onChange={(e) => setSureFilter(e.target.value as SureFilter)}>
              <option value="all">All figures</option>
              <option value="hide">Grey out disputed</option>
              <option value="disputed">Only rows with a disputed figure</option>
              <option value="solid">Only rows where sources agree</option>
            </select>
          </label>
        )}
        <label className="small"><input type="checkbox" checked={pin} onChange={(e) => setPin(e.target.checked)} /> Selected first</label>
        <label className={`small${selection.length ? "" : " muted"}`} title={selection.length ? "Show only the selected countries" : "Select countries first"}>
          <input type="checkbox" checked={only && selection.length > 0} disabled={!selection.length} onChange={(e) => setOnly(e.target.checked)} /> Only selected</label>
        {extras.length > 0 && <button className="small" onClick={() => setCols([])}>Remove added columns</button>}
        </div>
      )}
      <div className="table-scroll">
        <MultiTable model={model} names={names} selection={selection} hovered={hovered} onHover={onHover} shade={shade}
          onRowClick={(id, e) => handlers.click(id, e)} onRowDouble={(id, e) => handlers.double(id, e)} headTools={headTools}
          sure={{ kinds: sureKinds, marks: sureMarks, setting: sureSetting, filter: sureFilter }} />
      </div>
      <p className="caption">
        {[...new Set(specs.map((sp) => { const i = indicators.find((x) => x.indicator_id === sp.indicator); return i ? sourceLine(i) : ""; }).filter(Boolean))].join(", ")}.
        {" "}{model.rows.length} countries. Ranked by {model.sortCol?.label ?? "name"}. {clicks.mode === "popup" ? "Click a row for its popup, shift-click to select it" : "Click a row to select it, double-click for its popup"}; click a heading to sort, ⋯ to move or remove a column.
        {projected ? " * projection." : ""}{filled ? " A small year beside a figure: the country's latest figure, from that year." : ""}
      </p>
    </>
  );
}

// The table's tickboxes folded into one menu in the compact toolbars (sort and Add column stay out).
function TableOptions({ children }: { children: React.ReactNode }) {
  const box = useRef<HTMLDetailsElement>(null);
  useOutsideClose(box);
  return (
    <details className="links table-opts" ref={box}>
      <summary title="Change over 10 years, fill gaps, shade, selected first, only selected">Options</summary>
      <div className="links-menu">{children}</div>
    </details>
  );
}

// The ⋯ menu under an added column's heading: its year, moving it, removing it.
function ColumnMenu({ label, year, panelYear, indicator, canLeft, canRight, onLeft, onRight, onYear, onRemove }: {
  label: string; year: number | null; panelYear: number; indicator: Indicator | undefined;
  canLeft: boolean; canRight: boolean; onLeft: () => void; onRight: () => void; onYear: (y: number | null) => void; onRemove: () => void;
}) {
  const box = useRef<HTMLDetailsElement>(null);
  useOutsideClose(box);
  const lo = indicator?.first_year ?? 1800, hi = indicator?.last_year ?? 2100;
  return (
    <details className="links col-menu" ref={box} onClick={(e) => e.stopPropagation()}>
      <summary aria-label={`Options for ${label}`} title="Year, move or remove this column">⋯</summary>
      <div className="links-menu">
        <label><input type="radio" checked={year === null} onChange={() => onYear(null)} /> The panel&apos;s year ({panelYear})</label>
        <label><input type="radio" checked={year !== null} onChange={() => onYear(Math.min(hi, Math.max(lo, panelYear)))} /> Its own year
          {year !== null && (
            <input type="number" min={lo} max={hi} value={year} aria-label="Year"
              onChange={(e) => { const y = +e.target.value; if (y >= lo && y <= hi) onYear(y); }} />
          )}
        </label>
        <div className="row">
          <button className="small" disabled={!canLeft} onClick={onLeft}>◂ Move left</button>
          <button className="small" disabled={!canRight} onClick={onRight}>Move right ▸</button>
        </div>
        <button className="small" onClick={onRemove}>Remove column</button>
      </div>
    </details>
  );
}

// Extra indicators drawn as lines on a chart: up to MAX_LINES, in at most two units.
const MAX_LINES = 4;
function lineExtras(panel: PanelState, indicator: Indicator, indicators: Indicator[]): Indicator[] {
  const units = new Set([indicator.unit]);
  const out: Indicator[] = [];
  for (const c of panel.cols) {
    const i = indicators.find((x) => x.indicator_id === c);
    if (!i?.available || i.indicator_id === indicator.indicator_id || out.length >= MAX_LINES - 1) continue;
    if (!units.has(i.unit) && units.size >= 2) continue;
    units.add(i.unit);
    out.push(i);
  }
  return out;
}

// Pick extra indicators: table columns, or extra lines on a chart (`lines`), which
// allow only indicators that fit the chart's two axes.
function ColumnsMenu({ panel, indicators, dispatch, lines = false, units = [] }: {
  panel: PanelState; indicators: Indicator[]; dispatch: (a: Action) => void; lines?: boolean; units?: string[];
}) {
  const box = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current?.open && !box.current.contains(e.target as Node)) box.current.open = false;
    };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);
  const toggle = (id: string, on: boolean) =>
    dispatch({ type: "panel", id: panel.id, patch: { cols: on ? [...panel.cols.filter((c) => c !== id), id] : panel.cols.filter((c) => c !== id) } });
  const { quality_show: show } = useSettings();
  const local = useStars();
  // The Show filter of the drop-downs applies here too; starred ones and ones already on always show.
  const offered = indicators.filter((i) => passes(i, show, isStarred(i, local)) || panel.cols.includes(i.indicator_id));
  const domains = [...new Set(offered.map((i) => i.domain))];
  const main = indicators.find((i) => i.indicator_id === panel.indicator);
  const shownIds = new Set(lines && main ? lineExtras(panel, main, indicators).map((i) => i.indicator_id) : []);
  const lineCount = shownIds.size;
  return (
    <details className="links cols" ref={box}>
      <summary>{lines ? "Lines" : "Columns"} <span className="muted">+{lines ? lineCount : panel.cols.length}</span></summary>
      <div className="links-menu">
        {lines ? <p className="caption">Add indicators to this chart. Up to {MAX_LINES} lines per country, in at most two units.</p> : (
          <label>
            <input type="checkbox" checked={panel.cols.includes(CHANGE_COL)} onChange={(e) => toggle(CHANGE_COL, e.target.checked)} />
            Change over 10 years
          </label>
        )}
        {domains.map((d) => (
          <Fragment key={d}>
            <div className="menu-head">{d[0].toUpperCase() + d.slice(1)}</div>
            {offered.filter((i) => i.domain === d && i.indicator_id !== panel.indicator && (i.available || panel.cols.includes(i.indicator_id))).map((i) => {
              const on = lines ? shownIds.has(i.indicator_id) : panel.cols.includes(i.indicator_id);
              const blocked = lines && !on && (lineCount >= MAX_LINES - 1 || (units.length >= 2 && !units.includes(i.unit)));
              return (
                <label key={i.indicator_id} className={blocked ? "muted" : undefined}
                  title={blocked ? (lineCount >= MAX_LINES - 1 ? `At most ${MAX_LINES} lines` : `The chart already uses two units: ${units.join(", ")}`) : i.unit}>
                  <input type="checkbox" checked={on} disabled={blocked} onChange={(e) => toggle(i.indicator_id, e.target.checked)} />
                  {i.name}
                </label>
              );
            })}
          </Fragment>
        ))}
      </div>
    </details>
  );
}

function ChartView({ panel, indicator, indicators, year, names, selection, dispatch, hovered, onHover, clicks, exporter }: {
  panel: PanelState; indicator: Indicator; indicators: Indicator[]; year: number | null; names: Map<string, string>;
  selection: string[]; dispatch: (a: Action) => void; hovered: string | null; onHover: (e: string | null) => void;
  clicks: Clicks; exporter: React.RefObject<Exporter>;
}) {
  // With nothing selected, show the world so the panel is never empty.
  const ids = selection.length ? selection : ["world"];
  const key = ids.join(",");
  // The panel's indicator plus any extra lines picked in the Lines menu (shared with the table's columns).
  const shown = useMemo(() => [indicator, ...lineExtras(panel, indicator, indicators)], [panel, indicator, indicators]);
  const showKey = shown.map((i) => i.indicator_id).join(",");
  const [rows, setRows] = useState<SeriesRow[][] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setRows(null);
    Promise.all(showKey.split(",").map((ind) => api.series(ind, key.split(","))))
      .then((r) => { if (live) { setRows(r); setError(null); } })
      .catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [showKey, key]);
  const entities = useMemo(() => key.split(",").map((id) => ({ id, name: names.get(id) ?? id })), [key, names]);
  const chartEvents = useChartEvents(useMemo(() => key.split(",").filter(Boolean), [key]));

  // Years shown: quick choices around today, or a span dragged on the slider under the chart.
  const opts = scatterOptions(panel.xy);
  const range = parseRange(panel.range);
  const [from, to] = chartSpan(panel.range);
  const setRange = (r: string) => dispatch({ type: "panel", id: panel.id, patch: { range: r } });
  const setTrim = (trim: boolean) => dispatch({ type: "panel", id: panel.id, patch: { xy: scatterString({ ...opts, trim }) } });
  const setParty = (party: boolean) => dispatch({ type: "panel", id: panel.id, patch: { xy: scatterString({ ...opts, party }) } });
  const setForecast = (forecast: boolean) => dispatch({ type: "panel", id: panel.id, patch: { xy: scatterString({ ...opts, forecast }) } });
  const settings = useSettings();
  const oneCountry = entities.length === 1 && shown.length === 1;
  const terms = useGovernments(oneCountry ? entities[0].id : null, opts.party, settings.party_office);
  // A statistical forecast for every line: each indicator shown, for each country.
  const forecastSets = useForecastsFor(useMemo(() => showKey.split(","), [showKey]), entities.map((e) => e.id), opts.forecast);
  const forecasts = forecastSets?.get(indicator.indicator_id) ?? null;
  const extent = useMemo(() => {
    const ys = (rows ?? []).flat().map((r) => px(r.period));
    for (const set of forecastSets?.values() ?? []) for (const f of set.byEntity.values()) if (f.points.length) ys.push(f.points[f.points.length - 1].year);
    return ys.length ? [Math.min(...ys), Math.max(...ys)] as const : null;
  }, [rows, forecastSets]);
  const span = extent ? [Math.max(extent[0], Math.min(extent[1], from ?? extent[0])), Math.min(extent[1], Math.max(extent[0], to ?? extent[1]))] as const : null;

  // The range between sources behind each line (one indicator, up to three countries).
  const bandOn = settings.sure_band !== false && settings.sure_marks !== "off" && shown.length === 1 && entities.length <= 3;
  const [bands, setBands] = useState<{ id: string; years: [number, number, number, string][] }[]>([]);
  useEffect(() => {
    if (!bandOn) { setBands([]); return; }
    let live = true;
    Promise.all(key.split(",").map((id) => api.sureRange(indicator.indicator_id, id).then((r) => ({ id, years: r.years })).catch(() => ({ id, years: [] }))))
      .then((b) => { if (live) setBands(b); });
    return () => { live = false; };
  }, [bandOn, key, indicator.indicator_id]);
  const inView = useMemo(() => (extent ? chartEvents.filter((e) => +e.start_date.slice(0, 4) <= extent[1] + 1
    && +(e.end_date ?? e.start_date).slice(0, 4) >= extent[0]) : []), [chartEvents, extent]);
  const option = useCallback(() => {
    const layers = shown.map((i, n) => ({ id: i.indicator_id, name: i.name, unit: i.unit, decimals: i.decimals, rows: rows?.[n] ?? [] }));
    const o = linesOption(layers, entities);
    const series: object[] = (o.series as object[]).map((x) => ({ ...x, triggerLineEvent: true }));
    if (bands.length) series.push(...sureBands(bands, entityColors(entities.map((e) => e.id))));
    // A thin rule at the panel's year, so a linked or playing year shows here too.
    if (year !== null) series.push({
      type: "line" as const, id: "year-marker", data: [], silent: true,
      markLine: { symbol: "none", silent: true, animation: false, label: { show: false },
        lineStyle: { color: cssVar("--muted"), type: "solid" as const, width: 1 }, data: [{ xAxis: year }] },
    });
    // Events for the countries shown (up to three; Settings: Events on charts), inside the years with data.
    const shownNames = new Map(entities.map((e) => [e.id, e.name]));
    if (inView.length) series.push(eventMarks(inView, shownNames));
    let yAxis = o.yAxis;
    // Ignore outliers: fit the left axis to most of the values in view; spikes run off the edge.
    if (opts.trim && span) {
      const left = layers.filter((l) => l.unit === layers[0].unit).flatMap((l) => l.rows)
        .filter((r) => px(r.period) >= span[0] && px(r.period) <= span[1]).map((r) => r.value);
      const fence = outlierFence(left, false);
      if (fence) {
        const pad = (fence[1] - fence[0]) * 0.05;
        const first = Array.isArray(yAxis) ? yAxis[0] : yAxis;
        const trimmed = { ...(first as object), min: fence[0] - pad, max: fence[1] + pad, scale: true,
          name: `${(first as { name?: string }).name ?? ""} (outliers cut off)` };
        yAxis = (Array.isArray(yAxis) ? [trimmed, ...yAxis.slice(1)] : trimmed) as typeof yAxis;
      }
    }
    const partied = oneCountry && terms.length ? withParties({ ...o, series } as typeof o, terms, span ? [span[0], span[1]] : null) : { ...o, series };
    let coloured = partied;
    if (forecastSets && shown.length === 1) {
      coloured = withForecast(partied, forecasts, entities, settings.forecast_ranges, rows?.[0]?.[0]?.source_id);
    } else if (forecastSets) {
      // Several indicators: each line has its own colour (entity-major, as linesOption draws them) and axis.
      const units = [...new Set(shown.map((i) => i.unit))].slice(0, 2);
      shown.forEach((ind, li) => {
        const set = forecastSets.get(ind.indicator_id);
        if (!set) return;
        coloured = withForecast(coloured, set, entities, settings.forecast_ranges, rows?.[li]?.[0]?.source_id, {
          tag: ind.indicator_id, name: ind.name, yAxisIndex: Math.max(0, units.indexOf(ind.unit)),
          colors: entities.map((_, ei) => seriesColor(ei * shown.length + li)),
        });
      });
    }
    return withEventTooltip({
      ...coloured, yAxis,
      grid: { ...(coloured.grid as object), bottom: 40 },
      dataZoom: span ? [{
        type: "slider" as const, xAxisIndex: 0, filterMode: "filter" as const, realtime: false, height: 18, bottom: 6,
        startValue: span[0], endValue: span[1], labelFormatter: (v: number) => String(Math.round(v)), brushSelect: false,
        borderColor: cssVar("--border"), textStyle: { color: cssVar("--muted") },
      }] : undefined,
    } as typeof o, inView, shownNames);
  }, [rows, entities, shown, year, opts.trim, span?.[0], span?.[1], inView, extent, terms, oneCountry, forecasts, forecastSets, settings.forecast_ranges, bands]);
  const hasRows = rows?.some((r) => r.length > 0);
  const units = [...new Set(shown.map((i) => i.unit))];

  // Hover in either direction: a linked hover emphasises that line; hovering a line tells the others.
  const chart = useRef<ECharts | null>(null);
  const hoverRef = useRef(onHover);
  hoverRef.current = onHover;
  const handlers = useClickHandlers(clicks);
  const clickRef = useRef(handlers);
  clickRef.current = handlers;
  const rangeRef = useRef(setRange);
  rangeRef.current = setRange;
  const onReady = useCallback((c: ECharts) => {
    chart.current = c;
    linkBands(c, (u) => { window.location.href = u; });
    const entityOf = (p: { seriesName?: string }) => (p.seriesName && p.seriesName !== "year-marker" ? String(p.seriesName).split("|")[0] : null);
    c.on("mouseover", (p) => { const e = entityOf(p); if (e) hoverRef.current(e); });
    c.on("mouseout", () => hoverRef.current(null));
    c.on("click", (p) => { const e = entityOf(p); const ev = (p.event as { event?: MouseEvent } | undefined)?.event; if (e && ev) clickRef.current.click(e, ev); });
    c.on("dblclick", (p) => { const e = entityOf(p); const ev = (p.event as { event?: MouseEvent } | undefined)?.event; if (e && ev) clickRef.current.double(e, ev); });
    // Dragging the slider sets a span of years, kept with the panel.
    c.on("datazoom", () => {
      const dz = (c.getOption().dataZoom as { startValue?: number; endValue?: number }[] | undefined)?.[0];
      if (dz?.startValue !== undefined && dz.endValue !== undefined) rangeRef.current(`${Math.round(dz.startValue)}-${Math.round(dz.endValue)}`);
    });
  }, []);
  useEffect(() => {
    const c = chart.current;
    if (!c || !hovered || !key.split(",").includes(hovered)) return;
    const seriesId = showKey.split(",").flatMap((ind) => [`${hovered}|${ind}:E`, `${hovered}|${ind}:P`]);
    c.dispatchAction({ type: "highlight", seriesId });
    return () => { if (!c.isDisposed()) c.dispatchAction({ type: "downplay", seriesId }); };
  }, [hovered, key, rows, showKey]);

  const title = `${shown.map((i) => i.name).join(", ")}${span ? `, ${span[0]}–${span[1]}` : ""}`;
  exporter.current = {
    name: fileName(showKey.replace(/,/g, "-"), span?.[0], span?.[1]),
    csv: () => csvText(["entity_id", "name", "indicator_id", "year", "value", "status", "source_id", "vintage"],
      (rows ?? []).flat().filter((r) => !span || (px(r.period) >= span[0] && px(r.period) <= span[1]))
        .map((r) => [r.entity_id, names.get(r.entity_id) ?? r.entity_id, r.indicator_id, r.period, r.value, r.status, r.source_id, r.vintage])),
    png: () => chartPng(chart.current, title, `${entities.map((e) => e.name).join(", ")}.`,
      credits([...shown.flatMap((i, n) => sourcesOf(i, rows?.[n])), ...inView.map((e) => e.source_id)])),
  };
  const histOn = range.custom ? "" : range.history;
  const foreOn = range.custom ? "" : range.forecast;
  return (
    <>
      {error && <p className="error">{error}</p>}
      <div className="table-tools">
        <ColumnsMenu panel={panel} indicators={indicators} dispatch={dispatch} lines units={units} />
        <div className="range-picker small" role="group" aria-label="Years shown">
          <span className="muted">Back</span>
          <div className="seg">
            {HISTORY_CHOICES.map((h) => (
              <button key={h} className={histOn === h ? "on" : ""} aria-pressed={histOn === h}
                title={h === "a" ? "All history" : `${h} years back from today`}
                onClick={() => setRange(rangeString({ history: h, forecast: range.custom ? "a" : range.forecast }))}>{h === "a" ? "All" : h}</button>
            ))}
          </div>
          <span className="muted">Ahead</span>
          <div className="seg">
            {FORECAST_CHOICES.map((f) => (
              <button key={f} className={foreOn === f ? "on" : ""} aria-pressed={foreOn === f}
                title={f === "a" ? "All projections" : f === "0" ? "No projections" : `${f} years ahead of today`}
                onClick={() => setRange(rangeString({ history: range.custom ? "a" : range.history, forecast: f }))}>{f === "a" ? "All" : f === "0" ? "None" : f}</button>
            ))}
          </div>
          {range.custom && (
            <span className="chip" title="Set by dragging the slider under the chart">
              {range.custom[0]}–{range.custom[1]}
              <button aria-label="Show all years" onClick={() => setRange("")}>×</button>
            </span>
          )}
        </div>
        <label className="small" title="Fit the axis to most of the values; spikes run off the edge">
          <input type="checkbox" checked={opts.trim} onChange={(e) => setTrim(e.target.checked)} /> Ignore outliers
        </label>
        <label className="small" title={oneCountry ? `Colour the line by the party of the head of ${settings.party_office} (Wikidata); change whose in Settings`
          : "For one country and one indicator"}>
          <input type="checkbox" checked={opts.party && oneCountry} disabled={!oneCountry} onChange={(e) => setParty(e.target.checked)} /> Governing party
        </label>
        {opts.party && oneCountry && !terms.length && <span className="small muted">No leaders stored for {entities[0].name}.</span>}
        <label className="small" title="Extend each line with a statistical forecast and its ranges (Settings: Forecasts)">
          <input type="checkbox" checked={opts.forecast} onChange={(e) => setForecast(e.target.checked)} /> Forecast
        </label>
        {units.length > 1 && <span className="small muted">Right axis: {units[1]}</span>}
      </div>
      {rows && !hasRows && <p className="muted">No data for this indicator yet. <FindDataLink topic={indicator.name} country={entities.length === 1 ? entities[0].id : null} /></p>}
      {rows && hasRows && <div className="chart-fill"><EChart option={option} height="100%" label={`${indicator.name} chart`} onReady={onReady} /></div>}
      <p className="caption">
        {sourceLine(indicator)}. {selection.length ? "Selected countries." : "World shown; select countries on a map or table to compare."}
        {rows?.some((r) => r.some((x) => x.status === "P")) ? " Dashed lines are projections." : ""} Drag the ends of the slider for any span of years.
        {opts.forecast && forecastSets && shown.length === 1 ? ` ${forecastCaption(forecasts, entities, settings.forecast_ranges)}` : ""}
        {opts.forecast && forecastSets && shown.length > 1
          ? ` Forecast (dotted): ${shown.map((i) => forecastCaption(forecastSets.get(i.indicator_id) ?? null, entities, settings.forecast_ranges, i.name)).filter(Boolean).join(" ")}`
            + (settings.forecast_ranges === "none" ? "" : " The band is the range it fell inside 80% of the time.") : ""}
        {opts.forecast && !forecastSets ? " Working out the forecast…" : ""}
      </p>
    </>
  );
}

// One dot per country: the panel's indicator across, a second one up, and
// optionally a third as bubble size. Dots can be coloured by region or group
// and labelled. Click a dot to select the country.
// A value for the lens: short, with its unit when that is a short word ("78.9 years", "$12k", "4.1%").
function lensValue(v: number, ind: Indicator): string {
  const t = shortValue(v, ind.unit, ind.decimals);
  const u = ind.unit;
  const plain = /^[a-z]+$/i.test(u) && u.length <= 10 && !["number", "index", "count", "ratio", "score", "persons", "people"].includes(u);
  return plain && !t.includes(u) ? `${t} ${u}` : t;
}

// The scatter's up axis: the one chosen, or life expectancy (fertility when across is life expectancy).
function scatterY(y: string, across: Indicator, usable: Indicator[]): Indicator {
  return usable.find((i) => i.indicator_id === y && i.indicator_id !== across.indicator_id)
    ?? usable.find((i) => i.indicator_id === (across.indicator_id === "life_expectancy" ? "tfr" : "life_expectancy"))
    ?? usable.find((i) => i.indicator_id !== across.indicator_id) ?? across;
}

function ScatterView({ panel, indicator, indicators, year, names, selection, dispatch, hovered, onHover, clicks, exporter, playing }: {
  panel: PanelState; indicator: Indicator; indicators: Indicator[]; year: number; names: Map<string, string>;
  selection: string[]; dispatch: (a: Action) => void; hovered: string | null; onHover: (e: string | null) => void;
  clicks: Clicks; exporter: React.RefObject<Exporter>; playing: boolean;
}) {
  const opts = scatterOptions(panel.xy);
  const usable = indicators.filter((i) => i.available);
  const yInd = scatterY(opts.y, indicator, usable);
  const sizeInd = usable.find((i) => i.indicator_id === opts.size) ?? null;
  const setOpts = (o: Partial<typeof opts>) =>
    dispatch({ type: "panel", id: panel.id, patch: { xy: scatterString({ ...opts, y: yInd.indicator_id, ...o }) } });
  const settings = useSettings();
  const lensOn = opts.lens ?? settings.scatter_lens !== false;
  // The change view runs from `from` to the panel's year (20 years back unless picked).
  const change = opts.change;
  const fromYear = Math.min(year - 1, opts.from ?? year - 20);

  // Across, up, and bubble size (or population when only ranking the "major" countries to label).
  const ids = [indicator.indicator_id, yInd.indicator_id, sizeInd?.indicator_id ?? "pop_total"];
  const { values: [xs = [], ys = [], sizes = []], error } = useYearValues(ids, year);
  const { values: [xs0 = [], ys0 = []], error: error0 } = useYearValues(change ? ids.slice(0, 2) : [], fromYear);
  // While playing, fetch the next year ahead so each step has its data waiting.
  useEffect(() => {
    if (!playing) return;
    for (const id of ids) mapValues(id, year + 1).catch(() => {});
  }, [playing, year, ids.join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
  // Colour: "" = by continent (the default), "sel" = selected countries only, else regions or a group's members.
  const colourKey = opts.colour === "" ? "continent" : opts.colour === "sel" ? "" : opts.colour;
  const groups = useGroups(colourKey);
  const colorOf = useCallback((g: number) => (colourKey === "continent" && groups ? continentColor(groups.names[g]) : seriesColor(g)),
    [colourKey, groups]);
  const swatch = (g: number) => (colourKey === "continent" && groups ? `var(${continentVar(groups.names[g])})` : seriesVar(g));
  // A group picked out by clicking its name on the chart (or its chip): others fade.
  const [focus, setFocus] = useState<number | null>(null);
  useEffect(() => setFocus(null), [colourKey]);
  const points = useMemo(() => {
    const yBy = new Map(ys.map((v) => [v.entity_id, v]));
    const sBy = new Map(sizes.map((v) => [v.entity_id, v]));
    const out: ScatterPoint[] = [];
    for (const v of xs) {
      const w = yBy.get(v.entity_id);
      if (!w || (opts.logX && v.value <= 0) || (opts.logY && w.value <= 0)) continue;
      const z = sizeInd ? sBy.get(v.entity_id) : undefined;
      if (sizeInd && !z && !change) continue;
      out.push({ id: v.entity_id, name: names.get(v.entity_id) ?? v.entity_id, x: v.value, y: w.value, size: z?.value,
        proj: v.status === "P" || w.status === "P", group: groups?.of.get(v.entity_id) });
    }
    return out;
  }, [xs, ys, sizes, sizeInd, opts.logX, opts.logY, names, groups, change]);
  // The change view: countries with both figures in both years.
  const moves = useMemo((): ChangePoint[] => {
    if (!change) return [];
    const x0 = new Map(xs0.map((v) => [v.entity_id, v.value]));
    const y0 = new Map(ys0.map((v) => [v.entity_id, v.value]));
    return points.flatMap((p) => {
      const a = x0.get(p.id), b = y0.get(p.id);
      if (a === undefined || b === undefined || (opts.logX && a <= 0) || (opts.logY && b <= 0)) return [];
      return [{ id: p.id, name: p.name, x0: a, y0: b, x: p.x, y: p.y, proj: p.proj, group: p.group }];
    });
  }, [change, points, xs0, ys0, opts.logX, opts.logY]);
  // Names: the key countries (and selected ones), the 12 biggest by bubble size (or population), or all.
  const labelled = useMemo(() => {
    if (opts.labels === "all") return new Set(points.map((p) => p.id));
    if (opts.labels === "selected") return new Set<string>();
    if (opts.labels === "key") return new Set(KEY_COUNTRIES);
    const shown = new Set(points.map((p) => p.id));
    return new Set([...sizes].filter((v) => shown.has(v.entity_id)).sort((a, b) => b.value - a.value)
      .slice(0, 12).map((v) => v.entity_id));
  }, [opts.labels, points, sizes]);

  // While playing, the axes only ever widen, so dots move against still axes
  // instead of everything shifting each year as the range changes.
  const held = useRef<{ x: Extent; y: Extent } | null>(null);
  const hold = useMemo(() => {
    if (!playing) return (held.current = null);
    const now = scatterExtent(points, opts.logX, opts.logY, opts.trim);
    if (!now) return held.current;
    const prev = held.current;
    const grow = (a: Extent, b: Extent): Extent => [Math.min(a[0], b[0]), Math.max(a[1], b[1])];
    return (held.current = prev ? { x: grow(prev.x, now.x), y: grow(prev.y, now.y) } : now);
  }, [playing, points, opts.logX, opts.logY, opts.trim]);

  const xAxis = { name: indicator.name, unit: indicator.unit, decimals: indicator.decimals, log: opts.logX };
  const yAxis = { name: yInd.name, unit: yInd.unit, decimals: yInd.decimals, log: opts.logY };
  const groupNames = groups && groups.names.length <= 8 ? groups.names : undefined;
  const option = useCallback(() => (change
    ? scatterChangeOption(moves, xAxis, yAxis, fromYear, year, selection,
      { dir: opts.dir, labelled, grouped: !!groups, colorOf, groupNames, focus, shape: opts.shape })
    : scatterOption([...points], xAxis, yAxis,
      sizeInd ? { name: sizeInd.name, unit: sizeInd.unit, decimals: sizeInd.decimals, log: false } : null,
      selection, { grouped: !!groups, labelled, trim: opts.trim, hold, step: playing ? PLAY_STEP : 0, colorOf, groupNames, focus, shape: opts.shape })),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [change, moves, fromYear, year, opts.dir, opts.shape, points, indicator, yInd, sizeInd, opts.logX, opts.logY, opts.trim, selection, groups, colorOf,
    labelled, hold, playing, focus]);

  const hoverRef = useRef(onHover);
  hoverRef.current = onHover;
  const handlers = useClickHandlers(clicks);
  const clickRef = useRef(handlers);
  clickRef.current = handlers;
  const focusRef = useRef(setFocus);
  focusRef.current = setFocus;
  const chart = useRef<ECharts | null>(null);
  const [drawn, setDrawn] = useState<ECharts | null>(null);
  const onReady = useCallback((c: ECharts) => {
    chart.current = c;
    setDrawn(c);
    const isRegion = (n: unknown) => String(n ?? "").startsWith("region:");
    c.on("mouseover", (p) => { if (p.name && p.seriesId !== "linked" && !isRegion(p.name)) hoverRef.current(String(p.name)); });
    c.on("mouseout", () => hoverRef.current(null));
    const ev = (p: { event?: unknown }) => (p.event as { event?: MouseEvent } | undefined)?.event;
    c.on("click", (p) => {
      // A region's name on the chart: pick it out, or let go on a second click.
      if (isRegion(p.name)) { const g = +String(p.name).slice(7); focusRef.current((f) => (f === g ? null : g)); return; }
      const e = ev(p);
      if (p.name && e) clickRef.current.click(String(p.name), e);
    });
    c.on("dblclick", (p) => { const e = ev(p); if (p.name && e && !isRegion(p.name)) clickRef.current.double(String(p.name), e); });
  }, []);
  // A country hovered in another panel lights up here too, with its name: drawn
  // as a separate one-dot series so label crowding never hides it.
  useEffect(() => {
    const c = chart.current;
    if (!c || !hovered) return;
    type Dot = { name: string; value: number[]; symbolSize?: number; symbol?: string; symbolRotate?: number };
    const opt = c.getOption() as { series?: { id?: string; data?: Dot[] }[] };
    const dot = opt.series?.find((x) => x.id === "dots")?.data?.find((d) => d.name === hovered);
    if (!dot) return;
    c.dispatchAction({ type: "highlight", seriesId: "dots", name: hovered });
    // Only the dot's place and shape: its own label and colour settings would hide the name.
    c.setOption({ series: [{
      id: "linked", type: "scatter", silent: true, z: 10, animation: false,
      data: [{ name: dot.name, value: dot.value, symbol: dot.symbol, symbolRotate: dot.symbolRotate, symbolSize: dot.symbolSize,
        itemStyle: { color: "transparent", borderColor: cssVar("--ink"), borderWidth: 2 },
        label: { show: true, formatter: names.get(hovered) ?? hovered, position: "right", color: cssVar("--ink"), fontWeight: "bold",
          fontSize: 12, backgroundColor: cssVar("--surface"), padding: [1, 4], borderRadius: 3 } }],
    }] });
    return () => {
      if (c.isDisposed()) return;
      c.dispatchAction({ type: "downplay", seriesId: "dots", name: hovered });
      c.setOption({ series: [{ id: "linked", data: [] }] });
    };
  }, [hovered, points, moves, names]);

  // The lens: each country at its drawn place (outliers held to the edge), with its values.
  const lensItems = useMemo((): LensItem[] => {
    if (change) return moves.map((m) => ({ id: m.id, name: m.name, x: m.x, y: m.y,
      text: `↑ ${changeText(m.y0, m.y)}  → ${changeText(m.x0, m.x)}` }));
    const fx = opts.trim ? outlierFence(points.map((p) => p.x), opts.logX) : null;
    const fy = opts.trim ? outlierFence(points.map((p) => p.y), opts.logY) : null;
    const clamp = (v: number, f: [number, number] | null) => (f ? Math.min(f[1], Math.max(f[0], v)) : v);
    return points.map((p) => ({ id: p.id, name: p.name, x: clamp(p.x, fx), y: clamp(p.y, fy),
      text: `↑ ${lensValue(p.y, yInd)}  → ${lensValue(p.x, indicator)}` }));
  }, [change, moves, points, opts.trim, opts.logX, opts.logY, yInd, indicator]);
  const [find, setFind] = useState("");
  const findId = useMemo(() => {
    const t = find.trim().toLowerCase();
    if (!t) return null;
    const hit = lensItems.find((i) => i.name.toLowerCase() === t) ?? lensItems.find((i) => i.name.toLowerCase().startsWith(t));
    return hit?.id ?? null;
  }, [find, lensItems]);

  exporter.current = change ? {
    name: fileName(indicator.indicator_id, yInd.indicator_id, `${fromYear}-${year}`),
    csv: () => csvText(["entity_id", "name", `${indicator.indicator_id}_${fromYear}`, `${indicator.indicator_id}_${year}`,
      `${yInd.indicator_id}_${fromYear}`, `${yInd.indicator_id}_${year}`],
    moves.map((m) => [m.id, m.name, m.x0, m.x, m.y0, m.y])),
    png: () => chartPng(chart.current, `${yInd.name} against ${indicator.name}, ${fromYear} to ${year}`,
      `${moves.length} countries. Each needle runs from ${fromYear} to ${year}.`,
      credits([indicator, yInd].flatMap((i) => sourcesOf(i)))),
  } : {
    name: fileName(indicator.indicator_id, yInd.indicator_id, sizeInd?.indicator_id, year),
    csv: () => csvText(["entity_id", "name", indicator.indicator_id, yInd.indicator_id, ...(sizeInd ? [sizeInd.indicator_id] : []), "year", "projection"],
      points.map((p) => [p.id, p.name, p.x, p.y, ...(sizeInd ? [p.size] : []), year, p.proj ? "yes" : ""])),
    png: () => chartPng(chart.current, `${yInd.name} against ${indicator.name}, ${year}`,
      `${points.length} countries.${sizeInd ? ` Bubble area: ${sizeInd.name.toLowerCase()}.` : ""}`,
      credits([indicator, yInd, sizeInd].flatMap((i) => sourcesOf(i)))),
  };

  const groupList = useGroupList();
  const domains = [...new Set(usable.map((i) => i.domain))];
  const choices = (skip: string) => domains.map((d) => (
    <optgroup key={d} label={d[0].toUpperCase() + d.slice(1)}>
      {usable.filter((i) => i.domain === d && i.indicator_id !== skip).map((i) => (
        <option key={i.indicator_id} value={i.indicator_id}>{i.name}</option>
      ))}
    </optgroup>
  ));
  const shownCount = change ? moves.length : points.length;
  const listId = `scatter-find-${panel.id}`;
  return (
    <>
      <div className="table-tools">
        <span className="small muted">Across: {indicator.name}</span>
        <label className="small">
          Up
          <IndicatorSelect indicators={usable} value={yInd.indicator_id} skip={indicator.indicator_id} label="Up" onChange={(id) => setOpts({ y: id })} />
        </label>
        <label className="small" title="One year, or each country's move between two years drawn as a needle">
          Show
          <select value={change ? "c" : ""} onChange={(e) => setOpts({ change: e.target.value === "c" })}>
            <option value="">{year}</option>
            <option value="c">change since another year</option>
          </select>
        </label>
        {change && (
          <>
            <label className="small">
              From
              <YearInput value={fromYear} min={1800} max={year - 1} onSet={(v) => setOpts({ from: v })} />
            </label>
            <label className="small" title="Which way each needle points is shown by its colour">
              Colour by
              <select value={opts.dir} onChange={(e) => setOpts({ dir: e.target.value as typeof opts.dir })}>
                <option value="y">up figure higher or lower</option>
                <option value="x">across figure higher or lower</option>
                <option value="b">both (four colours)</option>
              </select>
            </label>
          </>
        )}
        {!change && (
          <label className="small">
            Bubble size
            <select value={sizeInd?.indicator_id ?? ""} onChange={(e) => setOpts({ size: e.target.value })}>
              <option value="">none (dots)</option>
              {choices("")}
            </select>
          </label>
        )}
        <label className="small">
          {change ? "Regions" : "Colour"}
          <select value={opts.colour} onChange={(e) => setOpts({ colour: e.target.value })}>
            <option value="">continent</option>
            <option value="sel">selected countries</option>
            <option value="subregion">UN subregion</option>
            <optgroup label="Members of">
              {groupList.map((g) => <option key={g.entity_id} value={g.entity_id}>{g.short_name}</option>)}
            </optgroup>
          </select>
        </label>
        <label className="small" title="A soft shape behind the dots: round all of them, round each colour group, or none">
          Shape behind
          <select value={opts.shape} onChange={(e) => setOpts({ shape: e.target.value as typeof opts.shape })}>
            <option value="one">one round all</option>
            <option value="each">one per group</option>
            <option value="none">none</option>
          </select>
        </label>
        <label className="small">
          Names
          <select value={opts.labels} onChange={(e) => setOpts({ labels: e.target.value as typeof opts.labels })}>
            <option value="key">key countries and selected</option>
            <option value="selected">selected only</option>
            <option value="major">{sizeInd && !change ? "12 biggest bubbles" : "12 most populous"}</option>
            <option value="all">all (where room)</option>
          </select>
        </label>
        <label className="small"><input type="checkbox" checked={opts.logX} onChange={(e) => setOpts({ logX: e.target.checked })} /> Log across</label>
        <label className="small"><input type="checkbox" checked={opts.logY} onChange={(e) => setOpts({ logY: e.target.checked })} /> Log up</label>
        {!change && (
          <label className="small" title="Fit the axes to most countries; the few far outside are drawn as triangles on the edge">
            <input type="checkbox" checked={opts.trim} onChange={(e) => setOpts({ trim: e.target.checked })} /> Ignore outliers
          </label>
        )}
        <label className="small" title="A circle you drag over crowded dots: the nearest countries are listed beside it with their values. Wheel or + and - resize it">
          <input type="checkbox" checked={lensOn} onChange={(e) => setOpts({ lens: e.target.checked })} /> Lens
        </label>
        {lensOn && (
          <label className="small">
            Find
            <input type="search" list={listId} value={find} placeholder="a country" size={12}
              onChange={(e) => setFind(e.target.value)} aria-label="Move the lens to a country" />
            <datalist id={listId}>{lensItems.map((i) => <option key={i.id} value={i.name} />)}</datalist>
          </label>
        )}
      </div>
      {groups && groups.names.length > 0 && !groupNames && (
        <div className="scatter-legend small">
          {groups.names.map((n, i) => (
            <span key={n} className="chip"><span className="swatch" style={{ background: swatch(i) }} />{n}</span>
          ))}
          {groups.names.length > 8 && <span className="muted">Colours repeat after eight.</span>}
        </div>
      )}
      {change && moves.length > 0 && (
        <div className="scatter-legend small">
          {directionKey(opts.dir, indicator.name, yInd.name, fromYear).map((k) => (
            <span key={k.label} className="chip"><span className="needle" style={{ background: k.color }} />{k.label}</span>
          ))}
        </div>
      )}
      {(error || error0) && <p className="error">{error || error0}</p>}
      {!error && !change && points.length === 0 && <p className="muted">No countries have both values for {year}.</p>}
      {!error && !error0 && change && moves.length === 0 && <p className="muted">No countries have both values in both {fromYear} and {year}.</p>}
      {shownCount > 0 && (
        <div className="chart-fill scatter-wrap">
          <EChart option={option} height="100%" update="merge" label={change ? `${yInd.name} against ${indicator.name}, ${fromYear} to ${year}` : `${yInd.name} against ${indicator.name}, ${year}`} onReady={onReady} />
          {lensOn && <ScatterLens chart={drawn} items={lensItems} findId={findId} version={`${change}|${year}|${fromYear}|${lensItems.length}|${opts.logX}|${opts.logY}|${opts.trim}`} />}
        </div>
      )}
      <p className="caption">
        {change
          ? <>{moves.length} countries, each a needle from where it was in {fromYear} (thin end) to {year} (dot).</>
          : <>{points.length} countries in {year}.{sizeInd ? ` Bubble area shows ${sizeInd.name.toLowerCase()}.` : ""}</>}
        {points.some((p) => p.proj) ? " Faded dots are projections." : ""}{groupNames ? " Click a region's name to pick it out." : ""}{" "}
        {clicks.mode === "popup" ? "Click a dot for its popup, shift-click to select" : "Click a dot to select, double-click for its popup"}{change ? "." : "; press ▶ to play through the years."}
      </p>
    </>
  );
}

// Which group each country is in, for colouring: every continent or subregion,
// or one bloc's members. Fetched once per choice.
type Groups = { names: string[]; of: Map<string, number> };
const groupsCache = new Map<string, Promise<Groups>>();
function useGroups(colour: string): Groups | null {
  const [groups, setGroups] = useState<Groups | null>(null);
  useEffect(() => {
    if (!colour) { setGroups(null); return; }
    let live = true;
    if (!groupsCache.has(colour)) {
      const byType = colour === "continent" || colour === "subregion";
      const p = api.memberships(byType ? { type: colour } : { group: colour }).then((rows) => {
        const names: string[] = [];
        const of = new Map<string, number>();
        for (const r of rows) {
          if (!names.includes(r.group_name)) names.push(r.group_name);
          if (!of.has(r.member_id)) of.set(r.member_id, names.indexOf(r.group_name));
        }
        return { names, of };
      });
      p.catch(() => groupsCache.delete(colour));
      groupsCache.set(colour, p);
    }
    groupsCache.get(colour)!.then((g) => live && setGroups(g)).catch(() => live && setGroups(null));
    return () => { live = false; };
  }, [colour]);
  return colour ? groups : null;
}

let groupListCache: Promise<Entity[]> | null = null;
function useGroupList(): Entity[] {
  const [list, setList] = useState<Entity[]>([]);
  useEffect(() => {
    groupListCache ??= api.entities("bloc,group,alliance,income_group,my_group");
    let live = true;
    groupListCache.then((l) => live && setList(l)).catch(() => { groupListCache = null; });
    return () => { live = false; };
  }, []);
  return list;
}

// A year box that only applies a whole year: on Enter, on leaving the box, or with the
// arrows. Empty gives null (for "to": the latest year).
function YearInput({ value, min, max, placeholder, onSet }: {
  value: number | null; min: number; max: number; placeholder?: string; onSet: (v: number | null) => void;
}) {
  const [text, setText] = useState(value === null ? "" : String(value));
  useEffect(() => { setText(value === null ? "" : String(value)); }, [value]);
  const commit = (t: string) => {
    if (t.trim() === "") return onSet(null);
    const v = Math.round(+t);
    if (Number.isFinite(v) && v >= 1800 && v <= 2200) onSet(Math.min(max, Math.max(min, v)));
    else setText(value === null ? "" : String(value));
  };
  return (
    <input type="number" min={min} max={max} value={text} placeholder={placeholder} style={{ width: 72 }}
      onChange={(e) => { setText(e.target.value); if ((e.nativeEvent as InputEvent).inputType === undefined) commit(e.target.value); }}
      onBlur={(e) => commit(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") commit((e.target as HTMLInputElement).value); }} />
  );
}

// A bump chart: how countries' ranks on the panel's indicator change over the
// years. Rank the selected countries, a group's members or every country (the
// selected ones in colour), among themselves or among the whole world; names sit
// at both ends, and hovering a point gives its value and rank.
function RanksView({ panel, indicator, names, selection, dispatch, hovered, onHover, clicks, exporter }: {
  panel: PanelState; indicator: Indicator; names: Map<string, string>; selection: string[]; dispatch: (a: Action) => void;
  hovered: string | null; onHover: (e: string | null) => void; clicks: Clicks; exporter: React.RefObject<Exporter>;
}) {
  const opts = rankOptions(panel.rk);
  const settings = useSettings();
  const setOpts = (patch: Partial<RankOptions>) => dispatch({ type: "panel", id: panel.id, patch: { rk: rankString({ ...opts, ...patch }) } });
  const groupList = useGroupList();
  const first = indicator.first_year ?? 1950, last = indicator.last_year ?? new Date().getFullYear();
  const years = useMemo(() => rankYears(opts, first, last, panel.range), [panel.rk, panel.range, first, last]); // eslint-disable-line react-hooks/exhaustive-deps
  const yearKey = years.join(",");
  const who = opts.who;
  const world = who === "all" || opts.world;
  const top = opts.top ?? settings.ranks_top_n;

  // Every country's values for the span (for world ranks), the group's members, and
  // the selected entities' own series (they may be regions or blocs).
  const [range, setRange] = useState<MapRange | null>(null);
  const [members, setMembers] = useState<string[] | null>(null);
  const [own, setOwn] = useState<SeriesRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!years.length) { setRange(null); return; }
    let live = true;
    api.mapRange(indicator.indicator_id, years[0], years[years.length - 1])
      .then((r) => live && setRange(r)).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [indicator.indicator_id, yearKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (who === "selected" || who === "all") { setMembers(null); return; }
    let live = true;
    api.memberships({ group: who }).then((rows) => live && setMembers([...new Set(rows.map((r) => r.member_id))]))
      .catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [who]);
  const selKey = selection.join(",");
  useEffect(() => {
    if (!selKey || !years.length) { setOwn([]); return; }
    let live = true;
    api.series(indicator.indicator_id, selKey.split(","), years[0], years[years.length - 1])
      .then((r) => live && setOwn(r)).catch(() => live && setOwn([]));
    return () => { live = false; };
  }, [indicator.indicator_id, selKey, yearKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const model = useMemo(() => {
    if (!range || own === null || (who !== "selected" && who !== "all" && !members)) return null;
    const at = years.map((y) => range.years.indexOf(y));
    const values = new Map<string, (number | null)[]>();
    for (const [id, vals] of Object.entries(range.rows)) values.set(id, at.map((i) => (i < 0 ? null : vals[i] ?? null)));
    const mine = new Map<string, (number | null)[]>();
    for (const r of own) {
      const i = years.indexOf(+r.period.slice(0, 4));
      if (i < 0) continue;
      const v = mine.get(r.entity_id) ?? Array(years.length).fill(null);
      if (v[i] === null || r.status === "E") v[i] = r.value;
      mine.set(r.entity_id, v);
    }
    for (const [id, v] of mine) if (!values.has(id)) values.set(id, v);
    const countries = Object.keys(range.rows);
    const ranked = who === "selected" ? selection : who === "all" ? countries : members!.filter((m) => values.has(m));
    const pool = world ? [...new Set([...countries, ...(who === "selected" ? [] : ranked)])] : ranked;
    const { ranks, counted } = rankTable(values, pool, opts.lowFirst, years.length);
    const best = (id: string) => Math.min(...(ranks.get(id) ?? []).map((r) => r ?? Infinity));
    let lines = ranked.filter((id) => ranks.has(id) && (ranks.get(id) ?? []).some((r) => r !== null));
    // With a top N, the chart shows ranks 1 to N; a line leaves the chart when it drops below.
    // Selected countries that never make the top N are listed under the chart instead.
    const cut = who !== "selected" && top > 0 ? top : null;
    const below: { id: string; from: number; to: number }[] = [];
    if (cut) {
      for (const id of lines.filter((x) => selection.includes(x) && best(x) > cut)) {
        const rs = ranks.get(id)!.filter((r): r is number => r !== null);
        below.push({ id, from: Math.min(...rs), to: Math.max(...rs) });
      }
      lines = lines.filter((id) => best(id) <= cut);
    }
    lines.sort((a, b) => best(a) - best(b));
    const shown = new Map(lines.map((id) => [id, ranks.get(id)!.map((r) => (r !== null && cut && r > cut ? null : r))]));
    const missing = who === "selected" ? selection.filter((id) => !lines.includes(id)) : [];
    return { values, ranks, shown, counted, lines, missing, below, cut };
  }, [range, own, members, years, who, world, opts.lowFirst, top, selKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const nameOf = (id: string) => names.get(id) ?? id;
  const flagCodes = useFlagCodes(settings.flags_on);
  const flagOf = (id: string) => flagCodes.get(id);
  const option = useCallback(() => {
    if (!model) return {} as EChartsOption;
    const grey = cssVar("--muted");
    const series = model.lines.map((id, n) => {
      const sel = selection.indexOf(id);
      const color = sel >= 0 ? seriesColor(sel) : who === "all" ? grey : seriesColor(n);
      const r = model.shown.get(id)!;
      // Names at the two ends of the chart only; lines that join or leave in between are named on hover.
      const firstAt = r[0] !== null ? 0 : -1;
      const lastAt = r[r.length - 1] !== null ? r.length - 1 : -1;
      return {
        type: "line" as const, id, name: id, smooth: 0.25, connectNulls: false, symbol: "circle", symbolSize: 7,
        color, lineStyle: { width: sel >= 0 || who !== "all" ? 2.5 : 1.25, opacity: sel >= 0 || who !== "all" ? 1 : 0.6 },
        emphasis: { focus: "series" as const, lineStyle: { width: 3.5 } }, z: sel >= 0 ? 3 : 2,
        data: r.map((rank, i) => {
          const raw = model.values.get(id)?.[i] ?? null;
          const val = raw === null ? "" : compact(raw);
          const end = i === firstAt || i === lastAt;
          // Names (and values, when shown) at the two ends; with values on, every other point carries its value above it.
          return {
            value: rank, raw,
            ...(end ? { label: { show: true, position: i === firstAt && i !== lastAt ? "left" : "right",
              formatter: i === lastAt
                ? `${flagOf(id) ? "{f|} " : ""}${rank} ${nameOf(id)}${opts.values && val ? `  ${val}` : ""}`
                : `${opts.values && val ? `${val}  ` : ""}${nameOf(id)} ${rank}${flagOf(id) ? " {f|}" : ""}`,
              rich: flagOf(id) ? { f: { width: 14, height: 10, backgroundColor: { image: flagUrl(flagOf(id)!) } } } : undefined,
              color: cssVar("--ink-2"), fontSize: 11 } }
              : opts.values && val ? { label: { show: true, position: "top", formatter: val, color: cssVar("--muted"), fontSize: 10 } } : {}),
          };
        }),
      };
    });
    const maxRank = model.cut ?? Math.max(1, ...model.lines.flatMap((id) => model.shown.get(id)!.filter((x): x is number => x !== null)));
    return {
      backgroundColor: "transparent",
      textStyle: { fontFamily: "system-ui, -apple-system, 'Segoe UI', sans-serif", color: cssVar("--ink-2") },
      grid: { left: opts.values ? 180 : 140, right: opts.values ? 180 : 140, top: 28, bottom: 24 },
      xAxis: { type: "category" as const, data: years.map(String), boundaryGap: false, axisLabel: { color: cssVar("--muted") },
        axisLine: { lineStyle: { color: cssVar("--axis") } } },
      yAxis: { type: "value" as const, inverse: true, min: 1, max: maxRank, minInterval: 1, name: "Rank", nameLocation: "start" as const,
        axisLabel: { color: cssVar("--muted") }, splitLine: { lineStyle: { color: cssVar("--border") } } },
      tooltip: { trigger: "item" as const, backgroundColor: cssVar("--surface"), borderColor: cssVar("--border"), textStyle: { color: cssVar("--ink") },
        formatter: (params: unknown) => {
          const p = params as { seriesName: string; dataIndex: number; data: { value: number | null; raw: number | null } };
          const n = model.counted[p.dataIndex];
          return `<b>${nameOf(p.seriesName)}</b> · ${years[p.dataIndex]}<br/>Rank <b>${p.data.value}</b> of ${n}`
            + (p.data.raw !== null ? `<br/>${formatValue(p.data.raw, indicator.unit, indicator.decimals)}` : "");
        } },
      series,
    } as EChartsOption;
  }, [model, years, selKey, who, names, indicator, opts.values, flagCodes]); // eslint-disable-line react-hooks/exhaustive-deps

  const chart = useRef<ECharts | null>(null);
  const hoverRef = useRef(onHover);
  hoverRef.current = onHover;
  const handlers = useClickHandlers(clicks);
  const clickRef = useRef(handlers);
  clickRef.current = handlers;
  const onReady = useCallback((c: ECharts) => {
    chart.current = c;
    c.on("mouseover", (p) => { if (p.seriesName) hoverRef.current(String(p.seriesName)); });
    c.on("mouseout", () => hoverRef.current(null));
    c.on("click", (p) => { const ev = (p.event as { event?: MouseEvent } | undefined)?.event; if (p.seriesName && ev) clickRef.current.click(String(p.seriesName), ev); });
    c.on("dblclick", (p) => { const ev = (p.event as { event?: MouseEvent } | undefined)?.event; if (p.seriesName && ev) clickRef.current.double(String(p.seriesName), ev); });
  }, []);
  useEffect(() => {
    const c = chart.current;
    if (!c || !hovered || !model?.lines.includes(hovered)) return;
    c.dispatchAction({ type: "highlight", seriesId: hovered });
    return () => { if (!c.isDisposed()) c.dispatchAction({ type: "downplay", seriesId: hovered }); };
  }, [hovered, model]);

  const groupName = groupList.find((g) => g.entity_id === who)?.short_name ?? who;
  const whoText = who === "selected" ? "selected countries" : who === "all" ? "all countries" : groupName;
  const title = `${indicator.name}: ranks of ${whoText}${world && who !== "all" ? " in the world" : ""}`;
  exporter.current = {
    name: fileName("ranks", indicator.indicator_id, years[0], years[years.length - 1]),
    csv: () => csvText(["entity_id", "name", "year", "value", "rank", "ranked_out_of"],
      (model?.lines ?? []).flatMap((id) => years.map((y, i) => [id, nameOf(id), y, model!.values.get(id)?.[i] ?? "", model!.ranks.get(id)?.[i] ?? "", model!.counted[i]]))),
    png: () => chartPng(chart.current, title, `${opts.lowFirst ? "Lowest" : "Highest"} first. ${years.length ? `${years[0]}–${years[years.length - 1]}` : ""}.`,
      credits(sourcesOf(indicator, own ?? []))),
  };

  const ym = opts.years;
  const r = parseRange(panel.range);
  const setPanelRange = (x: string) => dispatch({ type: "panel", id: panel.id, patch: { range: x } });
  return (
    <>
      {error && <p className="error">{error}</p>}
      <div className="table-tools ranks-tools small">
        <label>Years{" "}
          <select value={ym.mode} aria-label="Which years"
            onChange={(e) => setOpts({ years: e.target.value === "range" ? { mode: "range" } : e.target.value === "list"
              ? { mode: "list", years: years.length ? years.slice(0, 6) : [last] } : { mode: "step", start: 1980, step: 10 } })}>
            <option value="step">Every few years</option>
            <option value="list">Years I pick</option>
            <option value="range">Every year in a span</option>
          </select>
        </label>
        {ym.mode === "step" && (
          <>
            <label>from <YearInput value={ym.start} min={first} max={last} onSet={(v) => v !== null && setOpts({ years: { ...ym, start: v } })} /></label>
            <label>every <input type="number" min={1} max={50} value={ym.step} style={{ width: 52 }}
              onChange={(e) => +e.target.value >= 1 && setOpts({ years: { ...ym, step: +e.target.value } })} /> years</label>
            <label title="Leave empty for the latest year">to <YearInput value={ym.end ?? null} min={first} max={last} placeholder={String(last)}
              onSet={(v) => setOpts({ years: v === null ? { mode: "step", start: ym.start, step: ym.step } : { ...ym, end: v } })} /></label>
          </>
        )}
        {ym.mode === "list" && <YearPicks years={ym.years} first={first} last={last} set={(ys) => setOpts({ years: { mode: "list", years: ys } })} />}
        {ym.mode === "range" && (
          <div className="seg" role="group" aria-label="Years back">
            {HISTORY_CHOICES.map((h) => (
              <button key={h} className={!r.custom && r.history === h ? "on" : ""} aria-pressed={!r.custom && r.history === h}
                onClick={() => setPanelRange(rangeString({ history: h, forecast: r.custom ? "0" : r.forecast }))}>{h === "a" ? "All" : `${h} y`}</button>
            ))}
          </div>
        )}
        {ym.mode === "range" && (
          <>
            <label>from <YearInput value={r.custom?.[0] ?? years[0] ?? null} min={first} max={last}
              onSet={(v) => v !== null && setPanelRange(`${v}-${r.custom?.[1] ?? years[years.length - 1] ?? last}`)} /></label>
            <label>to <YearInput value={r.custom?.[1] ?? years[years.length - 1] ?? null} min={first} max={last}
              onSet={(v) => v !== null && setPanelRange(`${r.custom?.[0] ?? years[0] ?? first}-${v}`)} /></label>
          </>
        )}
        <label>Rank{" "}
          <select value={who === "selected" || who === "all" ? who : `g:${who}`} aria-label="Who is ranked"
            onChange={(e) => setOpts({ who: e.target.value.startsWith("g:") ? e.target.value.slice(2) : e.target.value })}>
            <option value="selected">Selected countries</option>
            <option value="all">All countries</option>
            <optgroup label="A group">
              {groupList.map((g) => <option key={g.entity_id} value={`g:${g.entity_id}`}>{g.short_name}</option>)}
            </optgroup>
          </select>
        </label>
        <div className="seg" role="group" aria-label="Rank among">
          <button className={!world ? "on" : ""} aria-pressed={!world} disabled={who === "all"} onClick={() => setOpts({ world: false })}
            title="Rank only among the countries ranked">Among them</button>
          <button className={world ? "on" : ""} aria-pressed={world} onClick={() => setOpts({ world: true })}
            title="Rank among every country with a figure that year">In the world</button>
        </div>
        <div className="seg" role="group" aria-label="Order">
          <button className={!opts.lowFirst ? "on" : ""} aria-pressed={!opts.lowFirst} onClick={() => setOpts({ lowFirst: false })}>Highest first</button>
          <button className={opts.lowFirst ? "on" : ""} aria-pressed={opts.lowFirst} onClick={() => setOpts({ lowFirst: true })}>Lowest first</button>
        </div>
        <label title="Write each country's value beside its points, as well as its rank">
          <input type="checkbox" checked={opts.values} onChange={(e) => setOpts({ values: e.target.checked })} /> Values{indicator.unit ? ` (${shortUnit(indicator.unit)})` : ""}
        </label>
        {who !== "selected" && (
          <label title="0 shows every country; the default is in Settings">Top{" "}
            <input type="number" min={0} max={300} value={top} style={{ width: 56 }}
              onChange={(e) => +e.target.value >= 0 && setOpts({ top: +e.target.value })} />
          </label>
        )}
      </div>
      {!years.length && <p className="muted">No years with figures in this choice.</p>}
      {who === "selected" && !selection.length && <p className="muted">Select countries on a map or table, or rank all countries or a group.</p>}
      {model && model.lines.length > 0 && (
        <div className="chart-fill"><EChart option={option} height="100%" label={`${indicator.name} ranks`} onReady={onReady} /></div>
      )}
      {model && model.lines.length === 0 && (who !== "selected" || selection.length > 0) && <p className="muted">No figures to rank for these years.</p>}
      <p className="caption">
        {sourceLine(indicator)}. Rank 1 is the {opts.lowFirst ? "lowest" : "highest"} value.
        {world && model ? ` World ranks count the countries with a figure each year (${Math.min(...model.counted)}–${Math.max(...model.counted)}).` : ""}
        {model?.missing.length ? ` No figures for ${model.missing.map(nameOf).join(", ")}${world ? " (world ranks are among countries)" : ""}.` : ""}
        {model?.below.length ? ` Below the top ${model.cut}: ${model.below.map((b) => `${nameOf(b.id)} (${b.from === b.to ? b.from : `${b.from}–${b.to}`})`).join(", ")}.` : ""}
        {" "}Hover a point for its value and rank; click a line for its popup.
      </p>
    </>
  );
}

// Years ticked one by one, as a box of years separated by commas or spaces.
function YearPicks({ years, first, last, set }: { years: number[]; first: number; last: number; set: (ys: number[]) => void }) {
  const [text, setText] = useState(years.join(", "));
  useEffect(() => setText(years.join(", ")), [years.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const commit = () => {
    const ys = [...new Set((text.match(/\d{4}/g) ?? []).map(Number).filter((y) => y >= first && y <= last))].sort((a, b) => a - b).slice(0, 25);
    if (ys.length) set(ys); else setText(years.join(", "));
  };
  return (
    <input type="text" value={text} aria-label="Years to rank" title="Years separated by commas, up to 25" style={{ width: 180 }}
      onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => e.key === "Enter" && commit()} />
  );
}

// One population pyramid, optionally with a second drawn over it as an outline:
// the second selected country in the same year, or the same country in another year.
function PyramidView({ panel, year, names, selection, dispatch, exporter }: {
  panel: PanelState; year: number; names: Map<string, string>; selection: string[]; dispatch: (a: Action) => void;
  exporter: React.RefObject<Exporter>;
}) {
  const opts = pyramidOptions(panel.pyr);
  const setOpts = (o: Partial<typeof opts>) =>
    dispatch({ type: "panel", id: panel.id, patch: { pyr: pyramidString({ ...opts, ...o }) } });
  const base = selection[0] ?? "world";
  const other = opts.compare === "auto" ? (selection[1] ? { entity: selection[1], year } : null)
    : opts.compare === "none" ? null : { entity: base, year: opts.compare };

  const [a, setA] = useState<PyramidData | null>(null);
  const [b, setB] = useState<PyramidData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.pyramid(base, year).then((d) => live && setA(d)).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [base, year]);
  const otherKey = other ? `${other.entity}|${other.year}` : "";
  useEffect(() => {
    let live = true;
    if (!otherKey) { setB(null); return; }
    const [e, y] = otherKey.split("|");
    api.pyramid(e, +y).then((d) => live && setB(d)).catch(() => live && setB(null));
    return () => { live = false; };
  }, [otherKey]);

  const label = (d: PyramidData) => `${names.get(d.entity) ?? d.entity} ${d.year}`;
  const option = useCallback(() => pyramidCompareOption(
    { label: a ? label(a) : "", groups: a?.groups ?? [] },
    b && b.groups.length ? { label: label(b), groups: b.groups } : null,
    opts.absolute,
  ), [a, b, opts.absolute, names]);
  const years = a?.years_available ?? [];
  const chart = useRef<ECharts | null>(null);
  const onReady = useCallback((c: ECharts) => { chart.current = c; }, []);
  exporter.current = {
    name: fileName("pyramid", a?.entity, a?.year, b?.entity !== a?.entity ? b?.entity : "", b?.year),
    csv: () => csvText(["entity_id", "year", "age", "male", "female"],
      [a, b].flatMap((d) => (d ? d.groups.map((g) => [d.entity, d.year, g.age, g.male, g.female]) : []))),
    png: () => chartPng(chart.current, `Population by age: ${a ? label(a) : ""}${b && b.groups.length ? ` and ${label(b)}` : ""}`,
      `${opts.absolute ? "People" : "Share of each population"}.`, credits(["un_wpp"])),
  };

  return (
    <>
      <div className="table-tools">
        <label className="small">
          Compare with
          <select value={opts.compare === "auto" ? "auto" : opts.compare === "none" ? "none" : "year"}
            onChange={(e) => setOpts({ compare: e.target.value === "auto" ? "auto" : e.target.value === "none" ? "none"
              : (years.find((y) => y <= year - 40) ?? years[0] ?? 1950) })}>
            <option value="auto">second selected country</option>
            <option value="year">another year</option>
            <option value="none">nothing</option>
          </select>
        </label>
        {typeof opts.compare === "number" && (
          <select className="small" value={opts.compare} aria-label="Comparison year" onChange={(e) => setOpts({ compare: +e.target.value })}>
            {years.map((y) => <option key={y} value={y}>{y}</option>)}
          </select>
        )}
        <div className="seg" role="group" aria-label="Scale">
          <button className={!opts.absolute ? "on" : ""} aria-pressed={!opts.absolute} onClick={() => setOpts({ absolute: false })}>% of population</button>
          <button className={opts.absolute ? "on" : ""} aria-pressed={opts.absolute} onClick={() => setOpts({ absolute: true })}>People</button>
        </div>
      </div>
      {error && <p className="error">{error}</p>}
      {a && !a.groups.length && <p className="muted">No age breakdown for {names.get(base) ?? base}.</p>}
      {a && a.groups.length > 0 && (
        <div className="chart-fill"><EChart option={option} height="100%" label={`Population pyramid of ${label(a)}`} onReady={onReady} /></div>
      )}
      <p className="caption">
        UN WPP. {selection.length ? "" : "World shown; select a country to see its pyramid. "}
        {a && a.year !== year ? `Age data is every few years; showing ${a.year}. ` : ""}
        {opts.compare === "auto" && selection.length < 2 ? "Select a second country to overlay it. " : ""}
        {b && b.groups.length ? "The outline is the comparison." : ""}
      </p>
    </>
  );
}

// The World-in-year layer brings the castles and historic places standing that year (Settings > Long history).
function withHistoric(ids: string[], on: boolean): string[] {
  return on && !ids.includes("historic_places") ? [...ids, "historic_places"] : ids;
}

// Eras for the year bar until History here answers (contract eras.yaml has them by region).
const WORLD_ERAS = [
  { from: -3400, to: -1200, name: "Bronze Age" }, { from: -1200, to: 500, name: "Iron Age and the classical empires" },
  { from: 500, to: 1450, name: "Middle ages" }, { from: 1450, to: 1800, name: "Age of sail and gunpowder empires" },
  { from: 1800, to: 1914, name: "Industry and the colonial empires" }, { from: 1914, to: 1945, name: "World wars" },
  { from: 1945, to: 2025, name: "Cold War and after" },
];

// The toolbar in history mode: the year shown (its bar is under the map) and how states are coloured.
function ThenTools({ trade, onTrade }: { trade: boolean; onTrade: (on: boolean) => void }) {
  const y = useMapYear();
  const wars = useWars(true);
  const warAt = useWarAt();
  const st = useSettings();
  return (
    <>
      <span className="then-chip" title="The year shown: change it on the bar under the map">Then {yl(y)}</span>
      <label className="small">Colour states by <select value={st.history_map_weapons ? "weapons" : "empire"}
        onChange={(e) => saveSettings({ history_map_weapons: e.target.value === "weapons" }).catch(() => {})}>
        <option value="empire">Empire or state</option><option value="weapons">Weapons then</option>
      </select></label>
      <WarPicker wars={wars} at={warAt?.id ?? null} />
      <label className="small then-tick" title="Trade routes in use that year, with the great voyages as dotted lines"><input type="checkbox" checked={trade} onChange={(e) => onTrade(e.target.checked)} /> Trade routes</label>
      <label className="small then-tick" title="Peoples and cultures where no state is recorded, up to 1900 (approximate)"><input type="checkbox" checked={st.history_map_peoples !== false}
        onChange={(e) => saveSettings({ history_map_peoples: e.target.checked }).catch(() => {})} /> Peoples</label>
    </>
  );
}
