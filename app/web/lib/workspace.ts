import { CARTO_RE } from "@/lib/cartogram";
import { FARM_RE } from "@/lib/farm";
import { SPIKES, spikeLettersOk } from "@/lib/spikes";
// The map page's workspace: a layout of up to six panels, each a map, chart,
// table, pyramid or scatter of one indicator, plus the countries selected across all of them.
// Panels in the same link group (A or B) can share their map position, hover,
// year, indicator and colour scale; selection is shared by every panel that
// links it. The whole state round-trips through the URL so any view can be
// bookmarked. Countries can also be pinned as popups (up to eight, on their
// panel) and sent to the side panel's pinboard; both are saved with the layout.

export type View = "map" | "chart" | "table" | "pyramid" | "scatter" | "ranks" | "bands" | "shares" | "live" | "places" | "landuse" | "farm";
// What a "live" panel shows (the Ships and planes page's tabs).
export const LIVE_TABS = ["ships", "planes", "ship-counts", "plane-counts", "schedules", "ports", "services"] as const;
export type LiveTab = (typeof LIVE_TABS)[number];
export type Layout = "1" | "2h" | "2v" | "3" | "3h" | "4" | "5" | "6";
export type Group = "A" | "B";
// The indicator id for "None" on a map: no colours, only the layers.
export const NO_INDICATOR = "none";
// The pictures a map can have under its colours (Layers > Look > Background; Settings > Maps sets the usual one).
export const MAP_BACKGROUNDS: { id: "plain" | "relief" | "satellite" | "sharp" | "night" | "landcover"; label: string }[] = [
  { id: "plain", label: "Plain" }, { id: "relief", label: "Relief" }, { id: "satellite", label: "Satellite" },
  { id: "sharp", label: "Sharp aerial" }, { id: "night", label: "Night lights" }, { id: "landcover", label: "Land cover" },
];

export type LinkKey = "camera" | "hover" | "select" | "year" | "indicator" | "scale" | "range";
export type Links = Record<LinkKey, boolean>;

export type Panel = {
  id: string;
  view: View;
  indicator: string;
  year: number | null;
  links: Links;
  group: Group;
  offset: number; // years added to the group's year when year is linked
  selection: string[]; // used only while selection is unlinked
  cols: string[]; // extra table columns (see lib/tablecols: ids, id-year, CHANGE_COL, flags); a chart's extra lines
  pyr: string; // pyramid options: "" overlays the second selected country, "-" none, "1975" that year; "a" suffix = absolute
  xy: string; // scatter options: "y,size,flags,colour,from" (the panel's indicator is x; see scatterOptions); flags "o" (trim outliers), "g" (governing party) and "s" (statistical forecast) also apply to charts
  range: string; // chart years: "" all, "h10f5" ten years back and five ahead of today, "1990-2030" a dragged span (see chartRange)
  layers: string; // map overlays, one letter each (see MAP_LAYERS): "pv" plate boundaries and volcanoes
  rk: string; // ranks options: "years,who,among+order,top" (see rankOptions)
  lv: string; // live panel: which table (LIVE_TABS), "" = ships; places panel: which map layer, "" = power plants; land use panel: "" now, "t-<source>" over time
  kf: string; // a map's key: "1" folded to its chip, "" open (or as Settings > Map key starts it)
  sp: string; // map layers drawn as spikes, by letter ("/" for the map's country figure); "" = none (lib/spikes)
  fa: string; // the map's Crops and animals layer: "<mode>:<item>+<item>:<shade>" (see lib/farm), "" = coffee, cattle and maize
  cg: string; // the map's cartogram layer: "indicator,shape,colour,under,fixed" (see lib/cartogram), "" = population, circles, by continent
  ms: string; // the map's style (lib/mapStyle): "" as Settings > Maps opens maps, "light", "deep" (Deep Water) or "signal"
  bg: string; // the picture under this map's colours (MAP_BACKGROUNDS): "" as Settings > Maps, else plain, relief, satellite, sharp, night or landcover
  hx: string; // layers this map always counts in hexagons, by letter, whatever Settings > Map says ("" = as Settings)
};

// A popup pinned open: on a map it sits at lng/lat and moves with the map; elsewhere in its panel's corner.
// `indicator` is the dataset it was pinned showing, so one country can have a pin per dataset
// (pins saved before this have none and follow the panel's indicator).
export type Pin = { entity: string; panel: string; lng?: number; lat?: number; indicator?: string };
export const samePin = (a: Pin, b: { entity: string; panel: string; indicator?: string }) =>
  a.entity === b.entity && a.panel === b.panel && (a.indicator ?? "") === (b.indicator ?? "");
// A card on the side panel's pinboard: one country and indicator.
export type BoardItem = { entity: string; indicator: string };

export type Workspace = {
  layout: Layout;
  panels: Panel[];
  selection: string[];
  maximised: string | null;
  split: [number, number]; // column and row divider positions, as fractions
  pins: Pin[];
  board: BoardItem[];
  side: boolean; // pinboard shown (when the side panel is on in Settings)
  win: string; // time window for timed map layers ("" = the Settings default; see windowDates)
};

export const LAYOUTS: { id: Layout; label: string; panels: number }[] = [
  { id: "1", label: "One", panels: 1 },
  { id: "2h", label: "Two side by side", panels: 2 },
  { id: "2v", label: "Two stacked", panels: 2 },
  { id: "3", label: "One large, two small", panels: 3 },
  { id: "3h", label: "Three side by side", panels: 3 },
  { id: "4", label: "Two by two", panels: 4 },
  { id: "5", label: "One large, four small", panels: 5 },
  { id: "6", label: "Three by two", panels: 6 },
];

// Letters are the URL form; the order is the order shown in the links menu.
export const LINKS: { key: LinkKey; letter: string; label: string; hint: string }[] = [
  { key: "camera", letter: "c", label: "Map position", hint: "Pan and zoom together" },
  { key: "hover", letter: "h", label: "Hover", hint: "Highlight the hovered country everywhere" },
  { key: "select", letter: "s", label: "Selection", hint: "Share the selected countries" },
  { key: "year", letter: "y", label: "Year", hint: "One year slider for the group" },
  { key: "indicator", letter: "i", label: "Indicator", hint: "Change the indicator together" },
  { key: "scale", letter: "k", label: "Colour scale", hint: "Same colours for the same values when the indicator matches" },
  { key: "range", letter: "r", label: "Chart years", hint: "Charts in the group show the same span of years" },
];

// The table column for the change in the panel's indicator over ten years.
export const CHANGE_COL = "chg10";

export const DEFAULT_LINKS: Links = { camera: true, hover: true, select: true, year: false, indicator: false, scale: true, range: false };

const VIEWS: View[] = ["map", "chart", "table", "pyramid", "scatter", "ranks", "bands", "shares", "live", "places", "landuse", "farm"];
export const MAX_PANELS = 6;
export const MAX_SELECTION = 8; // one categorical colour each
export const MAX_PINS = 8;
export const MAX_BOARD = 12;

const count = (layout: Layout) => LAYOUTS.find((l) => l.id === layout)!.panels;
const layoutFor = (n: number, current: Layout): Layout =>
  count(current) === n ? current : n <= 1 ? "1" : n === 2 ? (current === "2v" ? "2v" : "2h")
    : n === 3 ? (current === "3h" ? "3h" : "3") : n === 4 ? "4" : n === 5 ? "5" : "6";

let nextId = 0;
const newId = () => `p${Date.now().toString(36)}${(nextId++).toString(36)}`;

export const panel = (id: string, p: Partial<Panel> = {}): Panel => ({
  id, view: "map", indicator: "tfr", year: null, links: { ...DEFAULT_LINKS }, group: "A", offset: 0, selection: [], cols: [], pyr: "", xy: "", range: "", layers: "", rk: "", lv: "", kf: "", cg: "", sp: "", fa: "", ms: "", bg: "", hx: "", ...p,
});

export const DEFAULT: Workspace = {
  layout: "1",
  panels: [panel("p0", { indicator: NO_INDICATOR })], // opens as a plain map; pick an indicator or layers from there
  selection: [],
  maximised: null,
  split: [0.5, 0.5],
  pins: [],
  board: [],
  side: false,
  win: "",
};

export type Action =
  | { type: "layout"; layout: Layout }
  | { type: "panel"; id: string; patch: Partial<Pick<Panel, "view" | "indicator" | "year" | "group" | "offset" | "cols" | "pyr" | "xy" | "range" | "layers" | "rk" | "lv" | "kf" | "cg" | "sp" | "fa" | "ms" | "bg" | "hx">> }
  | { type: "load"; ws: Workspace }
  | { type: "link"; id: string; key: LinkKey; on: boolean }
  | { type: "duplicate"; id: string; patch?: Partial<Pick<Panel, "view" | "indicator" | "lv" | "year" | "links">> } // a copy, changed by patch
  | { type: "close"; id: string }
  | { type: "maximise"; id: string | null }
  | { type: "split"; split: [number, number] }
  | { type: "toggleSelect"; entity: string; panel?: string }
  | { type: "select"; selection: string[] }
  | { type: "pin"; pin: Pin }
  | { type: "unpin"; entity: string; panel: string; indicator?: string }
  | { type: "board"; item: BoardItem; on: boolean }
  | { type: "clearBoard" }
  | { type: "side"; on: boolean }
  | { type: "win"; win: string };

// Other panels in the same group that link this setting.
const peers = (ws: Workspace, p: Panel, key: LinkKey) =>
  ws.panels.filter((q) => q.id !== p.id && q.group === p.group && q.links[key] && p.links[key]);

type Shared = "year" | "indicator" | "range";

// Copy a panel's year, indicator and chart years to its linked peers.
function propagate(ws: Workspace, id: string, keys: Shared[]): Workspace {
  const src = ws.panels.find((p) => p.id === id);
  if (!src) return ws;
  const year = new Set(keys.includes("year") ? peers(ws, src, "year").map((p) => p.id) : []);
  const ind = new Set(keys.includes("indicator") ? peers(ws, src, "indicator").map((p) => p.id) : []);
  const range = new Set(keys.includes("range") ? peers(ws, src, "range").map((p) => p.id) : []);
  if (!year.size && !ind.size && !range.size) return ws;
  return {
    ...ws,
    panels: ws.panels.map((p) => ({
      ...p,
      ...(year.has(p.id) && src.year !== null ? { year: src.year - src.offset + p.offset } : {}),
      ...(ind.has(p.id) ? { indicator: src.indicator } : {}),
      ...(range.has(p.id) ? { range: src.range } : {}),
    })),
  };
}

// Take a linked setting from the group when a panel joins it.
function adopt(ws: Workspace, id: string, keys: Shared[]): Workspace {
  const p = ws.panels.find((q) => q.id === id);
  if (!p) return ws;
  let patch: Partial<Panel> = {};
  for (const key of keys) {
    const from = peers(ws, p, key)[0];
    if (!from) continue;
    if (key === "year" && from.year !== null) patch = { ...patch, year: from.year - from.offset + p.offset };
    if (key === "indicator") patch = { ...patch, indicator: from.indicator };
    if (key === "range") patch = { ...patch, range: from.range };
  }
  return { ...ws, panels: ws.panels.map((q) => (q.id === id ? { ...q, ...patch } : q)) };
}

export function reducer(ws: Workspace, a: Action): Workspace {
  switch (a.type) {
    case "layout": {
      const n = count(a.layout);
      const panels = ws.panels.slice(0, n);
      while (panels.length < n) panels.push({ ...panels[panels.length - 1], id: newId() });
      return { ...ws, layout: a.layout, panels, maximised: null };
    }
    case "panel": {
      const next = { ...ws, panels: ws.panels.map((p) => (p.id === a.id ? { ...p, ...a.patch } : p)) };
      if (a.patch.group !== undefined) return adopt(next, a.id, ["year", "indicator", "range"]);
      if (a.patch.offset !== undefined) return adopt(next, a.id, ["year"]);
      const keys: Shared[] = [];
      if (a.patch.year !== undefined) keys.push("year");
      if (a.patch.indicator !== undefined) keys.push("indicator");
      if (a.patch.range !== undefined) keys.push("range");
      return propagate(next, a.id, keys);
    }
    case "link": {
      const next = {
        ...ws,
        panels: ws.panels.map((p) => {
          if (p.id !== a.id) return p;
          // A panel leaving the shared selection keeps a copy to start from.
          const selection = a.key === "select" && !a.on ? [...ws.selection] : p.selection;
          return { ...p, links: { ...p.links, [a.key]: a.on }, selection };
        }),
      };
      return a.on && (a.key === "year" || a.key === "indicator" || a.key === "range") ? adopt(next, a.id, [a.key]) : next;
    }
    case "duplicate": {
      if (ws.panels.length >= MAX_PANELS) return ws;
      const i = ws.panels.findIndex((p) => p.id === a.id);
      if (i < 0) return ws;
      const panels = [...ws.panels.slice(0, i + 1), { ...ws.panels[i], ...a.patch, id: newId() }, ...ws.panels.slice(i + 1)];
      return { ...ws, panels, layout: layoutFor(panels.length, ws.layout), maximised: null };
    }
    case "close": {
      if (ws.panels.length <= 1) return ws;
      const panels = ws.panels.filter((p) => p.id !== a.id);
      return { ...ws, panels, layout: layoutFor(panels.length, ws.layout), maximised: null, pins: ws.pins.filter((p) => p.panel !== a.id) };
    }
    case "maximise":
      return { ...ws, maximised: a.id };
    case "split":
      return { ...ws, split: a.split };
    case "toggleSelect": {
      const own = ws.panels.find((p) => p.id === a.panel && !p.links.select);
      const current = own ? own.selection : ws.selection;
      const has = current.includes(a.entity);
      if (!has && current.length >= MAX_SELECTION) return ws;
      const selection = has ? current.filter((e) => e !== a.entity) : [...current, a.entity];
      if (own) return { ...ws, panels: ws.panels.map((p) => (p.id === own.id ? { ...p, selection } : p)) };
      return { ...ws, selection };
    }
    case "load":
      return a.ws;
    case "select":
      return { ...ws, selection: a.selection.slice(0, MAX_SELECTION) };
    case "pin": {
      // Pinning the same country and dataset again on the same panel moves it; a different
      // dataset gets a pin of its own. Past the limit the oldest pin goes.
      // An older pin with no dataset shows the panel's own: it counts as that dataset.
      // (A pyramid panel's cards show population, as the Explore page draws them.)
      const panel = ws.panels.find((p) => p.id === a.pin.panel);
      const own = panel?.view === "pyramid" ? "pop_total" : panel?.indicator;
      const rest = ws.pins.filter((p) => !samePin(p, a.pin)
        && !(p.entity === a.pin.entity && p.panel === a.pin.panel && !p.indicator && own === a.pin.indicator));
      return { ...ws, pins: [...rest, a.pin].slice(-MAX_PINS) };
    }
    case "unpin":
      return { ...ws, pins: ws.pins.filter((p) => !samePin(p, a)) };
    case "board": {
      const rest = ws.board.filter((b) => !(b.entity === a.item.entity && b.indicator === a.item.indicator));
      return { ...ws, board: a.on ? [a.item, ...rest].slice(0, MAX_BOARD) : rest, side: a.on ? true : ws.side };
    }
    case "clearBoard":
      return { ...ws, board: [] };
    case "side":
      return { ...ws, side: a.on };
    case "win":
      return { ...ws, win: WIN_RE.test(a.win) ? a.win : "" };
  }
}

// The countries a panel shows: the shared selection, or its own while unlinked.
export const selectionOf = (ws: Workspace, p: Panel) => (p.links.select ? ws.selection : p.selection);

// Overlays a map panel can draw over the countries. Most come from the warehouse's layers
// table (id = layer_id); three are made by the app: CrisisWatch outlines (this month's
// ratings), event markers and news that names a watch word. Timed layers follow the
// map's time window. Letters are the URL form (all 62 letters and digits are taken, so newer ones use "_" and
// punctuation, then accented letters such as "Ç"; never "." or "~", which split the URL; "&", "#", "%", "?" and
// accented letters are fine, as toQuery escapes them);
// the group and order are the Layers panel's.
export type LayerGroup = "sized" | "now" | "weather" | "conflict" | "quakes" | "cities" | "ports" | "airrail" | "energy" | "nature" | "water" | "sights" | "borders" | "names" | "spotted";
export type LayerDef = { letter: string; id: string; label: string; group: LayerGroup; timed?: boolean; made?: boolean; age?: string; hint?: string }; // age: how old its pictures are
const LAYER_LIST = [
  { letter: "/", id: "cartogram", label: "Cartogram (countries sized by a figure)", group: "sized", made: true, hint: "A circle or square for each country, its area in proportion to a figure you pick (people by default), placed near the country and nudged apart so none overlap; follows the map's year. Colour by continent, by the map's own colours, or one colour" },
  { letter: "Á", id: "advisories", label: "Travel advisories", group: "conflict", made: true, hint: "Countries outlined by their travel advice level: amber increased caution, orange reconsider travel, red do not travel; the popup says where only parts of a country are worse (New Zealand's SafeTravel by default; Australia, the UK, the US or the strictest of the four in Settings > World). Click a country for all four side by side" },
  { letter: "Å", id: "stress_now", label: "Stress now", group: "conflict", made: true, hint: "Countries outlined by our stress now score (or one group or part of it, picked on the Stress now page): red 7 or more, orange 4 to 7, yellow 2 to 4. Up to 20 parts in five groups: violence, unrest and politics, food and money, weather and nature, people and attention. The popup shows the group split, the top parts and when three or more parts jumped this week. Every country on the Stress now page" },
  { letter: "w", id: "crisiswatch", label: "CrisisWatch this month", group: "conflict", made: true, hint: "Countries Crisis Group rated worse, better or on alert this month, outlined" },
  { letter: "e", id: "events", label: "Events", group: "conflict", timed: true, made: true, hint: "Coups, conflicts, disasters, elections and other dated events in the time window" },
  { letter: "n", id: "news", label: "Reported in the news", group: "conflict", timed: true, made: true, hint: "News naming one of your watch words, placed on a city it names or its country; hollow until a dataset confirms it" },
  { letter: "œ", id: "newsdesk", label: "Newsdesk stories", group: "conflict", made: true, hint: "Newsdesk's stories of the last three days carried by two or more outlets, on a town their events name, else a big city named in them, else their country (a ring). Bigger for a higher Newsdesk score, coloured by theme, fainter the longer since last reported. Click one for what happened, who carries it and more from that country. Needs Newsdesk, the separate news app (Settings > Briefing)" },
  { letter: "ć", id: "under_covered", label: "Under-covered in the news", group: "conflict", made: true, hint: "Countries outlined by how little news they get for their share of harm (conflict deaths and newly displaced people) over the last 90 days: red under a fifth of their share, orange under half, yellow under one. Worked out by Newsdesk, the separate news app, from worldmodel's own figures (Settings > Briefing)" },
  { letter: "3", id: "conflict_events", label: "Fighting and unrest", group: "conflict", timed: true, hint: "Every located battle, bombing, killing of civilians, protest and riot in the time window (UCDP and ACLED); click one for Look closer links. Follows the time window below" },
  { letter: "Ã", id: "gps_jamming", label: "GPS interference (planes, today)", group: "conflict", hint: "Hexagons coloured by the share of planes reporting poor GPS accuracy today (UTC): red over 10%, amber 2-10%, green under 2%. Usually jamming or spoofing nearby, as around the Baltic, the Black Sea and the eastern Mediterranean. Counted every half hour from adsb.lol over the usual areas, New Zealand and the area in view; only where planes fly" },
  { letter: "4", id: "front_line", label: "Front line (Ukraine)", group: "conflict", hint: "Land held by Russia in Ukraine on the latest day (DeepStateMap); War trackers has every day with a slider" },
  { letter: "q", id: "earthquakes", label: "Earthquakes", group: "quakes", timed: true, hint: "USGS: magnitude 6 or more since 1900, 4.5 or more since 2016; GeoNet around New Zealand: 3 or more since 2016. Pick the smallest magnitude shown below the list" },
  { letter: "ù", id: "big_events", label: "Big events", group: "quakes", hint: "The events the app is following (Events > Big events: big quakes first, also cyclones, floods, fires and eruptions) and those of the last 90 days: red while still being checked, grey once closed, bigger for stronger quakes, a dark ring when there is news you have not looked at. Click one for its event screen" },
  { letter: "s", id: "storm_tracks", label: "Storm tracks (history)", group: "quakes", timed: true, hint: "Every tropical storm in the time window, from the monthly NOAA file" },
  { letter: "z", id: "storms_active", label: "Storms active now", group: "now", hint: "Tropical storms going on now (NOAA IBTrACS, read when turned on, at most hourly)" },
  { letter: "i", id: "fires_now", label: "Wildfires now (24 hours)", group: "spotted", age: "hours old", hint: "Every fire seen from space in the last 24 hours (NASA FIRMS, VIIRS), gathered into small squares; read when turned on, every 3 hours" },
  { letter: "d", id: "fires_week", label: "Wildfires this week", group: "spotted", age: "up to 7 days old", hint: "Fires seen in the last 7 days (NASA FIRMS, MODIS)" },
  { letter: "j", id: "heat_now", label: "Heatwaves (next 5 days)", group: "now", hint: "Big cities forecast to reach 35 °C or more on two or more of the next five days (Open-Meteo, every 6 hours)" },
  { letter: "!", id: "wx_temp", label: "Temperature (forecast)", group: "weather", made: true, hint: "Air temperature 2 m above the ground for the hour picked on the weather bar, now to a week ahead (NOAA GFS, drawn here; a new run every 6 hours)" },
  { letter: "$", id: "wx_rain", label: "Rain and snow (forecast)", group: "weather", made: true, hint: "How hard it rains or snows, in mm an hour, for the hour picked on the weather bar (NOAA GFS)" },
  { letter: "(", id: "wx_cloud", label: "Cloud cover (forecast)", group: "weather", made: true, hint: "Share of the sky covered by cloud, all heights, for the hour picked on the weather bar (NOAA GFS)" },
  { letter: ")", id: "wx_wind", label: "Wind (forecast)", group: "weather", made: true, hint: "Wind 10 m above the ground: shading for speed, arrows for the way it blows (NOAA GFS)" },
  { letter: ";", id: "wx_pressure", label: "Pressure lines (forecast)", group: "weather", made: true, hint: "Isobars: lines of equal air pressure at sea level every 4 hPa, darker every 20 hPa; close lines mean strong wind (NOAA GFS)" },
  { letter: "^", id: "wx_windlines", label: "Wind lines, moving (forecast)", group: "weather", made: true, hint: "Moving lines that flow with the wind 10 m above the ground for the hour on the weather bar, faster and brighter where it is stronger (from the forecast model's wind)" },
  { letter: "=", id: "wx_waves", label: "Waves (forecast)", group: "weather", made: true, hint: "Height of the waves (wind sea and swell together), arrows the way they travel, every 6 hours for the days ahead (NOAA GFS-Wave, WAVEWATCH III)" },
  { letter: "[", id: "wx_swell", label: "Swell (forecast)", group: "weather", made: true, hint: "Height of the main swell, the long waves from far-off storms, arrows the way it travels (NOAA GFS-Wave)" },
  { letter: "]", id: "air_now", label: "Air quality in big cities (now)", group: "weather", hint: "The air this hour in cities of a million people or more: US air quality index, with PM2.5, dust and ozone on the popup (Open-Meteo, CAMS forecast; every 3 hours)" },
  { letter: "{", id: "forecast_skill", label: "Best forecast model (by city)", group: "weather", hint: "In 77 key cities, the weather model whose forecasts for the next two days have been closest to what happened (temperature, wind and rain, last 60 days), checked against the airport's own weather reports; builds up from the day it is turned on (Settings > Climate > Weather)" },
  { letter: "Â", id: "weather_warnings", label: "Weather warnings now", group: "weather", hint: "Official severe weather warnings in force: MetService's for New Zealand (watches too, in their own colours) and every weather service that sends its warnings to the WMO, yellow to purple by severity; click one for what to expect and what to do. Read every 15 minutes while on" },
  { letter: "@", id: "wx_radar", label: "Rain radar (now)", group: "weather", made: true, hint: "Rain and snow seen by weather radars in the last 10 minutes, where there are radars (RainViewer, including New Zealand's)" },
  { letter: ":", id: "wx_satellite", label: "Clouds from satellite (now)", group: "spotted", made: true, age: "minutes old", hint: "Clouds in the latest infrared picture from Himawari (Asia, Australia, New Zealand, the Pacific) and GOES (the Americas), about an hour old; brighter = colder, higher cloud (NASA GIBS)" },
  { letter: "r", id: "coral_alerts", label: "Coral bleaching now", group: "spotted", age: "this week", hint: "Reef regions under bleaching heat stress this week (NOAA Coral Reef Watch, daily)" },
  { letter: "Q", id: "marine_heat", label: "Marine heatwaves (sea warmer than usual)", group: "spotted", made: true, age: "2 days old", hint: "How much warmer or cooler the sea surface is than usual for the day (NASA GIBS, MUR SST anomaly, two days ago)" },
  { letter: "Ą", id: "lidar_coverage", label: "Laser surveys available (NZ)", group: "nature", age: "LINZ, read monthly", hint: "Every LINZ laser (LiDAR) survey of New Zealand as an outline, coloured by the year it was flown (orange before 2014 to purple 2026 on); darker where a place was flown more than once. Click for the surveys there and a link to watch the place" },
  { letter: "Ā", id: "lidar_trees", label: "Tree height, laser surveys (NZ)", group: "nature", made: true, age: "survey years", hint: "How tall the trees and scrub are, 1 m detail, from LINZ's laser surveys (top surface minus bare ground): pale under 2 m to dark green over 30 m. Newest survey, or the year picked beside it (the Then year bar wins). Shows from zoom 12" },
  { letter: "ā", id: "lidar_relief", label: "Shaded ground, laser surveys (NZ)", group: "nature", made: true, age: "survey years", hint: "The bare ground with trees and buildings taken off, lit from four sides at 1 m: old pā terraces, ditches, river channels, slips and earthworks show. Shows from zoom 12" },
  { letter: "Ă", id: "lidar_tree_change", label: "Trees cut and grown (NZ laser)", group: "nature", made: true, age: "between surveys", hint: "Between the survey picked and the one before it at each place: red trees over 5 m now under 2 m (felled, fallen or slipped), blue new trees now over 5 m. Shows from zoom 12" },
  { letter: "ă", id: "lidar_ground_change", label: "Ground that moved (NZ laser)", group: "nature", made: true, age: "between surveys", hint: "Between the survey picked and the one before it: red ground that fell 0.5 m or more (slips, scour, digging), blue ground that rose (debris, river gravel, fill), darker for more. Shows from zoom 12" },
  { letter: "X", id: "tree_height", label: "Tree height", group: "spotted", made: true, age: "2019-2023", hint: "How tall the trees are, 1 km squares, from NASA's GEDI laser on the space station (2019-2021; 52°N to 52°S)" },
  { letter: "p", id: "plate_boundaries", label: "Tectonic plate boundaries", group: "quakes" },
  { letter: "f", id: "active_faults", label: "Active faults", group: "quakes" },
  { letter: "v", id: "volcanoes", label: "Volcanoes", group: "quakes" },
  { letter: "+", id: "map_landuse", label: "Land use (from the map)", group: "nature", hint: "Homes, shops and offices, industry, schools, parks, farms, forest, sport, cemeteries, military and more, each in its own colour, read from the map detail (OpenStreetMap); clearer as you zoom in. Needs map detail (online or local files), not Countries only" },
  { letter: "Ú", id: "farm_areas", label: "Crops and animals (where they are)", group: "nature", made: true, hint: "Where crops are grown and farm animals kept, in squares of about 10 km: pick up to eight (coffee, cattle and maize to start) and each square takes the colour of the strongest, or show the top crop or top animal everywhere. Click a square for everything grown and kept there (MapSPAM 2020 crop land, FAO livestock grids 2020)" },
  { letter: "k", id: "climate_zones", label: "Climate zones", group: "nature", made: true, hint: "Köppen-Geiger zones for 1991-2020 (five main groups), over the country colours; other periods and paths on Climate > Climate zones" },
  { letter: "x", id: "smoke", label: "Smoke, dust and haze (yesterday)", group: "spotted", made: true, age: "2 days old", hint: "NASA satellite aerosol map for two days ago (GIBS, MODIS); other days on the Pollution page" },
  { letter: "Ř", id: "weather_month", label: "Weather by month (squares)", group: "weather", made: true, age: "about a week old", hint: "Rain, temperature, snow, soil moisture, wind, humidity or the drought index for every half-degree square (about 55 km) in the map's month, coloured against that month's 1991-2020 normal or by its own figure (ERA5 monthly means, Copernicus; pick in Layers). Follows the month bar under the map. Click a square for its year round the clock against the normal (sunshine too, for the clicked square only)" },
  { letter: "ß", id: "sea_ice", label: "Sea ice (month)", group: "nature", hint: "Where the sea was at least 15% ice in the map's month, Arctic and Antarctic, since November 1978, with the 1981-2010 middle ice edge for that month dashed (NSIDC Sea Ice Index). Follows the month bar under the map; Climate > Sea ice has the totals" },
  { letter: "g", id: "tide_gauges", label: "Tide gauges (sea level trend)", group: "nature", hint: "How fast the sea has risen against the land at each long-running gauge (PSMSL)" },
  { letter: "1", id: "eez_lines", label: "Economic zones (sea borders)", group: "borders", hint: "Countries' exclusive economic zones out to 200 nautical miles, and where neighbours' zones meet (Marine Regions)" },
  { letter: "R", id: "rivers", label: "Rivers", group: "water", hint: "Rivers by size (HydroRIVERS, named from Natural Earth): the biggest and best-known first, down to 1 m³/s (0.1 in New Zealand) as you zoom in" },
  { letter: "B", id: "basins", label: "River basins", group: "water", hint: "Whole river basins (HydroBASINS); click one for its countries and people" },
  { letter: "À", id: "sea_floor", label: "Sea floor depth", group: "water", made: true, hint: "How deep the sea is, shaded so undersea mountains, ridges, trenches and canyons stand out: pale blue shallow shelves to dark blue deep ocean (GEBCO's latest world grid, about 450 m detail; land is under the country colours)" },
  { letter: "Õ", id: "depth_lines", label: "Depth lines", group: "water", made: true, hint: "Lines of equal depth under the sea, with their depths in metres: every 2,000 m zoomed out, 1,000 m and then 500 m closer in, plus the shallow ones near the coast (GEBCO grid, drawn by NOAA)" },
  { letter: "æ", id: "ne_lakes", label: "Lakes and reservoirs", group: "water", hint: "About 1,350 lakes, reservoirs and salt lakes with their names: the big ones zoomed out, smaller ones as you zoom in; click one for its area (Natural Earth)" },
  { letter: "è", id: "ne_ice", label: "Glaciers and ice shelves", group: "water", hint: "Ice on land (glaciers and ice caps) and the Antarctic ice shelves, with their names and areas (Natural Earth)" },
  { letter: "ê", id: "ne_reefs", label: "Reefs", group: "water", hint: "Coral and rock reefs as lines, from about a region's zoom: the Great Barrier Reef, Pacific atolls and more (Natural Earth)" },
  { letter: "ë", id: "ne_playas", label: "Dry salt lakes", group: "water", hint: "Salt flats and dry lake beds that fill only after rain: Salar de Uyuni, Etosha Pan, the Makgadikgadi Pans, the Great Salt Lake Desert... (Natural Earth)" },
  { letter: "Ö", id: "undersea_features", label: "Undersea mountains, ridges and trenches", group: "water", hint: "About 5,400 named shapes on the sea floor, with their names: ridges, rises, trenches, plateaus and fracture zones zoomed out, seamounts, guyots, banks and canyons closer in, small hills and knolls closest (the official GEBCO gazetteer of undersea feature names)" },
  { letter: "D", id: "nz_land_change", label: "Land cover change (NZ)", group: "nature", hint: "Land whose cover changed between New Zealand's last two LCDB surveys, coloured by what it became (red built-up, orange harvested, green forest)" },
  { letter: "T", id: "street_trees", label: "Street trees", group: "nature", hint: "Every tree in a council's list (Auckland first), from street level (zoom 12 and closer)" },
  { letter: "M", id: "electricity_mix", label: "Electricity mix (pies)", group: "energy", made: true, hint: "A pie of each place's electricity by source, sized by how much it makes: continents zoomed out, countries zoomed in; or main-source dots, or the map shaded by one source" },
  { letter: "W", id: "power_plants", label: "Power plants", group: "energy", hint: "About 35,000 power plants sized by capacity and coloured by fuel (WRI Global Power Plant Database)" },
  { letter: "|", id: "power_sites", label: "Power plant grounds", group: "energy", hint: "The land each power plant takes up, as OpenStreetMap maps it, coloured by kind of plant (coal, gas, nuclear, hydro, solar, wind...); also shown with Power plants when Site outlines is ticked. Big solar and wind farms from region zoom, the rest closer in" },
  { letter: "Y", id: "power_lines", label: "Power lines", group: "energy", hint: "High and medium voltage lines: mapped (OpenStreetMap) and predicted from night lights (World Bank gridfinder)" },
  { letter: "7", id: "power_links", label: "Power links between countries", group: "energy", hint: "Electricity traded between European countries in the latest year, a line between capitals, thicker for more, from the net exporter to the importer (Eurostat); hover a line for both directions" },
  { letter: "P", id: "ports", label: "Ports (by ship calls)", group: "ports", hint: "About 1,700 ports sized by ship calls a year (IMF PortWatch)" },
  { letter: "*", id: "port_pressure", label: "Ports against normal", group: "ports", timed: true, hint: "Ship calls against each port's normal for that time of year (IMF PortWatch), over the weeks at the end of the time window below (up to 26; any week since 2019); see Transport > Port pressure" },
  { letter: "E", id: "ports_all", label: "Every port", group: "ports", hint: "About 3,800 ports with harbour size (NGA World Port Index)" },
  { letter: "C", id: "chokepoints", label: "Shipping chokepoints", group: "ports", hint: "Straits and canals, sized by ships a day; click one for the countries on its shores" },
  { letter: "L", id: "shipping_lanes", label: "Shipping lanes", group: "ports" },
  { letter: "Þ", id: "arctic_routes", label: "Arctic sea routes", group: "ports", hint: "The Northern Sea Route, the Northwest Passage and the Transpolar route, with when each is usually open and how much shorter it is; turn on Sea ice to see this month's ice over them" },
  { letter: "A", id: "airports", label: "Airports", group: "airrail", hint: "Large and medium airports with scheduled flights (OurAirports)" },
  { letter: "I", id: "waterways", label: "Inland waterways", group: "airrail", hint: "Rivers and canals ships use: the US network, Europe's classed waterways and about 30 big rivers" },
  { letter: ">", id: "count_sites", label: "Road traffic counts", group: "airrail", hint: "Official roadside counters: NZ state highways (NZTA), England's motorways (WebTRIS) and NSW (with a free key), sized by vehicles a day over the last week and coloured by how that compares with the eight weeks before; click one for its busiest hours. Read once a week" },
  { letter: "é", id: "routes_flown", label: "Routes flown", group: "airrail", hint: "Lines between airports for the flights flown on each route (OpenSky's daily list of every flight, the last 7 days by default), wider for more flights a day. Pick an airport (type it, or click one) to see its routes in orange with flights a day; click a line for its airlines, plane types and flights over time" },
  { letter: "`", id: "airport_busy", label: "Airport busy hours", group: "airrail", hint: "Airports whose flights are counted each day (OpenSky): sized by flights a day, coloured by the busiest weekday hour against a published limit, or against the airport's own busiest hour of the past year; click one for flights by hour, limits, gates and delays" },
  { letter: "6", id: "railways", label: "Railways", group: "airrail", hint: "Intercity and freight railway lines across each country (Natural Earth); city metro lines are under People and places" },
  { letter: "ì", id: "ne_roads", label: "Main roads", group: "airrail", hint: "Highways and main roads across each country (Natural Earth, about 1:10 million): main highways zoomed out, the rest as you zoom in (Settings > Map can show all of them at every zoom)" },
  { letter: "í", id: "ne_ferries", label: "Ferry routes", group: "airrail", hint: "Car and passenger ferry routes, Cook Strait and Bass Strait to the Baltic and the Aegean; seasonal ones fainter (Natural Earth)" },
  { letter: "§", id: "rail_freight", label: "Freight trains (Australia)", group: "airrail", hint: "Freight trains over each stretch of Australia's interstate network (ARTC) in a year, thicker for more trains a week and coloured by the main kind of train (National Freight Data Hub, Dec 2022 to Nov 2023); hover for tonnes, kinds and speed" },
  { letter: "K", id: "cables", label: "Undersea cables", group: "airrail", hint: "Internet cables (TeleGeography); click one for the countries that rely on it" },
  { letter: "J", id: "cable_landings", label: "Cable landing points", group: "airrail" },
  { letter: "G", id: "gas_pipelines", label: "Gas pipelines", group: "energy", hint: "Operating and planned (Global Energy Monitor, files saved by hand); click one for its countries" },
  { letter: "O", id: "oil_pipelines", label: "Oil pipelines", group: "energy", hint: "Operating and planned (Global Energy Monitor, files saved by hand)" },
  { letter: "N", id: "lng_terminals", label: "LNG terminals", group: "energy" },
  { letter: "Û", id: "refineries", label: "Oil refineries", group: "energy", hint: "Oil refineries sized by crude capacity and coloured by kind: simple (needs light, sweet crude), cracking, or deep conversion (a coker: can run heavy, sour crude); hollow: closed or idle. US ones from EIA with the crude each one actually imported; the biggest elsewhere hand-checked" },
  { letter: "î", id: "big_mines", label: "Big mines", group: "energy", hint: "Named mines coloured by their main metal (copper, gold, iron ore, coal, lithium...) and sized by output against the biggest mine of the same metal; hollow: closed, not yet built or no output figure. Click one for who owns it, when it opened and its output over the years. From the open mine production database (to 2021), GEM's trackers, Wikidata and a typed-in list" },
  { letter: "ï", id: "big_fields", label: "Big oil and gas fields", group: "energy", hint: "Named oil and gas fields coloured by mainly oil, mainly gas or both, and sized by output (oil and gas as barrels of oil equivalent a day); hollow: shut, not yet producing or no output figure. Click one for a photo or satellite view, its output over the years, its share of its country's and the world's oil and gas, reserves left and how long it took from discovery. From Norway's and the UK's regulators, MBIE (New Zealand), GEM's extraction tracker where saved, Wikidata and a typed-in list of the giants" },
  { letter: "ð", id: "field_outlines", label: "Oil and gas field outlines", group: "energy", hint: "The outline of each oil and gas field under the sea bed or land, coloured by oil, gas or both: Norway (Sodir) and the UK (NSTA). Also shown with Big oil and gas fields when Site outlines is ticked" },
  { letter: "õ", id: "mine_outlines", label: "Mine outlines", group: "energy", hint: "The ground each mine takes up (pits, waste heaps, tailings, plants), outlined from satellite pictures of about 2019 (Maus et al.); from region zoom. Also shown with Big mines when Site outlines is ticked" },
  { letter: "ò", id: "steel_plants", label: "Steel plants", group: "energy", hint: "Steel plants of half a million tonnes a year and up, coloured by how they make steel (blast furnace, direct reduction, electric arc) and sized by capacity; hollow: not operating (Global Energy Monitor's tracker, saved by hand)" },
  { letter: "ó", id: "cement_plants", label: "Cement plants", group: "energy", hint: "Cement plants sized by capacity; pale: grinding only, buying clinker from elsewhere; hollow: not operating (Global Energy Monitor's tracker, saved by hand)" },
  { letter: "ô", id: "industry_sites", label: "Steel, cement and oil and gas grounds", group: "energy", hint: "The grounds of steel works, cement works and oil and gas sites (platforms, terminals) as OpenStreetMap maps them, from region zoom. Also shown with Steel plants and Cement plants when Site outlines is ticked" },
  { letter: ",", id: "timezones", label: "Time zones", group: "borders", hint: "Every time zone, out at sea too, coloured by how far ahead of or behind UTC it is now and labelled with the hours (DST: on daylight saving); hover one for its local time and when its clocks next change (timezone-boundary-builder)" },
  { letter: "}", id: "night", label: "Day and night now", group: "now", hint: "Where it is night now, darker through twilight to full night; moves with the Sun, worked out here (no download)" },
  { letter: "2", id: "airspace", label: "Flight information regions", group: "borders", hint: "The airspace each country's air traffic control covers, joined up per country, and each region as you zoom in (VATSIM's outlines, drawn from official charts; not for navigation)" },
  { letter: "F", id: "live_planes", label: "Planes now", group: "now", hint: "Planes in the air in the area in view (OpenSky Network), once a minute while on" },
  { letter: "5", id: "live_military", label: "Military planes now", group: "now", hint: "Military planes in the air in the area in view (adsb.lol's volunteer receivers, no key), once a minute while on; only planes that broadcast their position show" },
  { letter: "Ä", id: "street_photos", label: "Street photos", group: "now", hint: "Street-level photos people have shared (Panoramax, and Mapillary with a free token): zoom in to about a town, click a dot for the photo, which way it faces and when it was taken" },
  { letter: "Æ", id: "wildlife", label: "Wildlife seen lately", group: "now", hint: "Animals people photographed in the last 48 hours (whales and dolphins 7 days), coloured by group: birds, mammals, sea life, reptiles, insects (iNaturalist; plants in Settings). Rare species have blurred spots. Zoom in to about a country" },
  { letter: "È", id: "satellites", label: "Satellites in orbit now", group: "now", hint: "Satellites where they are now, moving every 10 seconds: space stations, navigation (GPS and others), weather and Earth imaging; Starlink and debris from the biggest breakups in Settings (CelesTrak orbits). Faded ones are in Earth's shadow. Passes over a city are on the Solar system page" },
  { letter: "É", id: "radio", label: "World radio", group: "now", hint: "Radio stations by where they are (Radio Browser, about 30,000 with a place): click one and press Play to listen. Nothing ever plays by itself, and it stops when you leave the tab" },
  { letter: "ö", id: "your_notes", label: "Your notes", group: "now", hint: "Notes you left on the map (right-click a spot: Add a note here); hover one to read it. All notes: Mine > Notes" },
  { letter: "-", id: "live_cameras", label: "Cameras", group: "now", hint: "Public traffic, beach and city cameras: NZ state highways, Queensland, NSW, London, California, Finland, and webcams worldwide with a free Windy key; click one for its latest picture or video" },
  { letter: "<", id: "road_traffic", label: "Road traffic now", group: "now", made: true, hint: "How fast traffic moves on each road now against free flow, green to red (TomTom, with a free key in Data status > Keys); shown while on, never saved" },
  { letter: "'", id: "live_trains", label: "Trains now", group: "now", hint: "Trains in Auckland, Wellington and Sydney where they are now, coloured by minutes late (the operators' live feeds, free keys); click one for its path" },
  { letter: "S", id: "live_ships", label: "Ships now", group: "now", hint: "Ships' latest positions in the area in view (aisstream.io, needs a free key); fills in over a few minutes" },
  { letter: "c", id: "major_cities", label: "Major cities", group: "cities" },
  { letter: "Z", id: "city_stress", label: "City stress", group: "cities", hint: "Our City stress score: traffic, cost of living, health care, crime and air, 0 (calm) to 10 (most stressful); see Cities > City stress" },
  { letter: "Ñ", id: "towns", label: "Towns and cities (15,000+)", group: "cities", hint: "Every town and city of 15,000 people or more (GeoNames), sized by people: the biggest in view first, smaller ones as you zoom in. Try Spikes for where people live inside a country" },
  { letter: "ø", id: "people_dots", label: "People as dots", group: "cities", hint: "One dot for every 10,000 people (1,000 when zoomed in), scattered inside each square of the GHSL population grid. Shows where people live at a glance" },
  { letter: "ñ", id: "pop_grid", label: "Population grid (people per square)", group: "cities", hint: "People in each square (GHSL, 2025): 1° squares for the world, 0.25° from a region's zoom, 0.1° closer in. Best as Spikes: a mountain map of where people live, countryside included" },
  { letter: "U", id: "urban_centres", label: "City outlines", group: "cities", hint: "The built-up outline of about 11,000 cities (GHSL), darker for those that grew more since 1975; smaller ones as you zoom in" },
  { letter: "Č", id: "cities_3d", label: "Cities you can open in 3D", group: "cities", hint: "Each city's edge in your colour, filled where we also have figures for its suburbs (New Zealand, England and Wales). Point at one to see it, click to go inside: 3D buildings, suburbs and busy hours, with a button back to this map. Smaller cities as you zoom in; colour and city size are picked below" },
  { letter: "u", id: "universities", label: "Universities", group: "cities" },
  { letter: "&", id: "map_schools", label: "School grounds (from the map)", group: "cities", hint: "Every school and kindergarten's grounds the map detail holds (OpenStreetMap), outlined in purple from about a region's zoom inward. Needs map detail (online or local files), not Countries only. University grounds come with the Universities layer while Site outlines is ticked" },
  { letter: "t", id: "transit_stations", label: "Metro and rail stations", group: "cities" },
  { letter: "Ê", id: "datacentres", label: "Data centres", group: "airrail", hint: "Data centres mapped in OpenStreetMap, with the operator where mapped; beside cable landing points you can see where cables and data centres meet. Incomplete: many are not mapped. Counts by country on the layer's Details page" },
  { letter: "%", id: "map_rail", label: "Railway stations and rail land (from the map)", group: "airrail", hint: "Every railway station and halt the map detail holds (OpenStreetMap), as blue dots from about a region's zoom, with railway land and platforms outlined as you zoom in. Covers small stations too, New Zealand included. Needs map detail (online or local files), not Countries only" },
  { letter: "l", id: "transit_lines", label: "Metro and rail lines", group: "cities", hint: "Straight lines between neighbouring stations, coloured by line (Wikidata)" },
  { letter: "_", id: "nz_wastewater", label: "COVID in wastewater (NZ)", group: "cities", hint: "New Zealand's wastewater test sites, sized by people served, coloured by how the latest week compares with the month before (PHF Science); all countries on the Disease page" },
  { letter: "h", id: "hospitals", label: "Hospitals", group: "cities", hint: "Hospitals from Wikidata, OpenStreetMap, Overture and official lists; pick lists and kinds once it is on" },
  { letter: "m", id: "military_bases", label: "Military bases", group: "conflict", hint: "Military, air and naval bases (Wikidata; the well-known ones)" },
  { letter: "o", id: "companies", label: "Big company head offices", group: "cities" },
  { letter: "?", id: "sector_routes", label: "Trade routes (sector on the map)", group: "ports", made: true, hint: "Curved lines for the 30 biggest trade routes of the sector the map shows, exporter to importer, wider for more (CEPII BACI); click a country for only its own routes. Pick a sector in the indicator drop-down" },
  { letter: "H", id: "heritage_sites", label: "World Heritage sites", group: "sights", hint: "UNESCO World Heritage sites; red rings are sites in danger" },
  { letter: "V", id: "visited_sites", label: "Most visited places", group: "sights", hint: "Places with a million or more visitors a year (Wikidata)" },
  { letter: "Ç", id: "historic_places", label: "Castles, forts, palaces and historic places", group: "sights", hint: "Castles, forts, palaces, manors, cathedrals and pā (Wikidata, the better known first), every place on the New Zealand Heritage List and China's national and provincial lists of protected sites (temples, pagodas, tombs, ancient cities, cave temples), coloured by kind, grey for ruins; with World in year on, only those standing in that year. Click one for its photos then and now, whether you can visit, and links. With Site outlines ticked, their building outlines come too as you zoom in" },
  { letter: "ç", id: "historic_outlines", label: "Castle and historic building outlines", group: "sights", hint: "The outline of each castle, fort, pā, palace and heritage building OpenStreetMap maps, from about a town's zoom inward, coloured by kind; also shown with Castles when Site outlines is ticked" },
  { letter: "#", id: "map_fun", label: "Theme parks and zoos (from the map)", group: "sights", hint: "The grounds of theme parks, zoos and water parks the map detail holds (OpenStreetMap), outlined in orange from about a region's zoom inward. Needs map detail (online or local files), not Countries only" },
  { letter: "ã", id: "ne_land_names", label: "Land names (ranges, deserts, plains)", group: "names", hint: "About 1,000 names of mountain ranges, deserts, plains, plateaus, basins, deltas, peninsulas, capes, islands and island groups, the big ones zoomed out (Natural Earth)" },
  { letter: "ä", id: "ne_sea_names", label: "Sea names (seas, gulfs, straits)", group: "names", hint: "About 300 names of oceans, seas, gulfs, bays, straits, sounds and channels: the Tasman Sea, Cook Strait, the Bay of Plenty... (Natural Earth)" },
  { letter: "å", id: "ne_peaks", label: "Peaks", group: "names", hint: "About 650 named summits with their heights, plus spot heights, depressions, passes and plateaus: the highest zoomed out (Natural Earth)" },
  { letter: "y", id: "history_world", label: "World in year …", group: "borders", made: true, hint: "States and empires as they were in a year of your choice, with its own year slider (Cliopatria borders, 3400 BC to 2024), events and beginnings from the years around it as dots, and rulers on hover" },
  { letter: "Ü", id: "alliances", label: "Alliances and blocs", group: "borders", made: true, hint: "Members of the alliances and blocs you pick (NATO to start; CSTO, Warsaw Pact, ANZUS, AUKUS, Quad, SCO, GCC, Arab League, EU, BRICS, Commonwealth, Antarctic Treaty or any group) in the map's month: the first filled in its colour, the others outlined; hatched while a member was suspended. Uses the borders of the time when those are loaded. Follows the month bar under the map" },
  { letter: "Œ", id: "ties", label: "Lines from a country", group: "borders", made: true, hint: "From the country you pick, lines to whoever it is fighting, its allies (defence, intelligence and security groups), its rivals (the other side in its wars and heavy sanctions), whom it buys from and sells to most (BACI), its bases abroad (and others' bases in it, dashed), or rings for how far its missiles reach (and dashed lines from those whose missiles reach it)" },
  { letter: "Ý", id: "borders_then", label: "Borders of the time", group: "borders", hint: "Every state's borders as they were in the map's month, 1886 to 2019, colonies too, with their names (CShapes 2.0); today's outlines are hidden meanwhile. After 2019 the 2019 borders. Follows the month bar under the map" },
  { letter: "Ć", id: "ohm_borders", label: "Borders of the time (OpenHistoricalMap)", group: "borders", made: true, hint: "Country and empire borders as OpenHistoricalMap's volunteers map them, dated to the day, as lines with their names, and the provinces and states inside countries as you zoom in. Follows the month bar under the map (the Then year in history mode, which also draws them unless Settings says otherwise). Strong from about 1700, patchy before; online map tiles, nothing stored. Click a name for its dates and links" },
  { letter: "Ŧ", id: "trade_routes", label: "Old trade routes", group: "borders", made: true, hint: "Silk Road, spice route, incense, amber, Saharan caravans, pounamu trails, Roman roads (every road as you zoom in), the Atlantic slave trade and more, with the great voyages as dotted lines. In history mode (Then) only those in use that year; on today's map all of them. Click one for what it carried and when" },
  { letter: "ý", id: "land_cessions", label: "Native land handed over (US, 1784-1894)", group: "borders", hint: "The 752 areas on Royce's land cession maps, each turning red in the year its treaty or law was signed: in Then mode only those signed by the year shown, the newest brightest. Click one for the nations named, the date and the treaty text (US Forest Service)" },
  { letter: "þ", id: "native_territories", label: "Traditional territories (Native Land)", group: "borders", hint: "Outlines of Indigenous peoples' traditional lands, mostly the Americas and Australia, from Native Land Digital; overlapping where peoples shared or moved. Not official or legal boundaries. Needs a free key (Settings > Keys)" },
  { letter: "ÿ", id: "native_languages", label: "Indigenous languages (Native Land)", group: "borders", hint: "Where each Indigenous language was spoken, from Native Land Digital. Needs a free key (Settings > Keys)" },
  { letter: "µ", id: "native_treaties", label: "Treaties with Indigenous nations (Native Land)", group: "borders", hint: "Areas covered by historical treaties in Canada, the US and elsewhere, from Native Land Digital. Needs a free key (Settings > Keys)" },
  { letter: "¶", id: "dplace_societies", label: "Peoples and how they lived", group: "borders", hint: "About 1,300 peoples as anthropologists recorded them, mostly 1850 to 1950 (D-PLACE's Ethnographic Atlas), coloured by where most of their food came from: farming, hunting, fishing, gathering or herding. Click one for how settled they were and how they were ruled" },
  { letter: "º", id: "native_lands", label: "Reservations and reserves", group: "borders", hint: "US reservations, trust lands and Oklahoma tribal areas (Census, 2020 people; income and poverty from the ACS) and Canada's reserves (Natural Resources Canada). The big ones show zoomed out, the rest from a region's zoom" },
  { letter: "à", id: "ne_disputed", label: "Disputed areas", group: "borders", hint: "About 100 places that two or more countries claim, or that broke away (Kashmir, Aksai Chin, Crimea, Taiwan, Western Sahara, the Kurils, the Spratlys...), hatched red, with disputed border lines dashed; click one for who holds it and who claims it (Natural Earth)" },
  { letter: "á", id: "ne_subunits", label: "Parts of countries", group: "borders", hint: "Outlines and names of the parts Natural Earth splits countries into: the UK's four nations, Greenland and the Faroes, Svalbard, Tasmania, the Chathams and Kermadecs, Belgium's regions and more" },
  { letter: "â", id: "ne_lat_lines", label: "Equator, tropics, polar circles, date line", group: "borders", hint: "The equator, the tropics of Cancer and Capricorn, the Arctic and Antarctic circles and the International Date Line (Natural Earth)" },
  { letter: "a", id: "antarctic_claims", label: "Antarctic claims", group: "borders" },
  { letter: "b", id: "antarctic_stations", label: "Antarctic research stations", group: "borders" },
  { letter: "8", id: "land_change", label: "Land change (worked out here)", group: "spotted", made: true, age: "yearly maps", hint: "Land whose cover changed between two years, read pixel by pixel from the land cover maps: built on, cleared, new bare ground, new farmland, trees grown, water gained or lost (years and source in Settings > Satellite; area totals on the Satellite page)" },
  { letter: "9", id: "water_change", label: "Water gained and lost since 1984", group: "spotted", made: true, age: "1984 to 2021", hint: "Lakes, reservoirs and rivers that appeared, vanished or changed between 1984-1999 and 2000-2021 (EC JRC Global Surface Water, 30 m from Landsat)" },
  { letter: "0", id: "ai_spotted", label: "Spotted by AI", group: "spotted", made: true, age: "your scans", hint: "What your local model reported in area scans (mines, solar farms, airports …) and map places a check said don't look right; start a scan on the Satellite page" },
  { letter: "Ë", id: "radar_ships", label: "Radar ship spots (possible dark ships)", group: "spotted", age: "3+ days old", hint: "Ships found in Sentinel-1 radar pictures by Global Fishing Watch over the last two weeks (pictures are 3+ days old; needs the free GFW_API_TOKEN). Grey ones matched a ship's AIS; orange ones had none that Global Fishing Watch or this app's saved ships could match: possible dark ships, deeper orange the surer. Click one for the reasons. Zoom in to about a region" },
  { letter: "Ì", id: "went_dark", label: "Ships gone silent at sea", group: "spotted", age: "last 7 days", hint: "Where ships this app saved stopped sending AIS while moving, away from ports, for 12 hours or more (last 7 days; Settings > Satellite). Red rings: other ships were still heard nearby; grey: most likely just out of receiver range" },
  { letter: "Î", id: "oil_slicks", label: "Oil slicks (possible)", group: "spotted", age: "last 60 days", hint: "Possible oil slicks found in Sentinel-1 radar pictures in the last 60 days by SkyTruth Cerulean, darker the surer its model was; click one for its page, which names the ships or rigs most likely behind it. Zoom in to about a region" },
  { letter: "Í", id: "disaster_events", label: "Disasters and events", group: "spotted", age: "last 3 months", hint: "GDACS orange and red alerts and Copernicus EMS emergency maps of the last 3 months; click one for before and after satellite pictures and the mappers' outlines of flooding and damage (Satellite > Disasters and events)" },
  { letter: "Ï", id: "building_changes", label: "Possible new buildings and bare ground", group: "spotted", age: "yearly maps since 2017", hint: "Patches of land that became built-up (blue), stopped being built-up (orange) or became bare ground such as mines, quarries and building sites (purple), from Esri's yearly 10 m land cover maps, 2017 on. Only areas you have looked at on Satellite > New buildings and bare ground show; click one for Then and now pictures" },
  { letter: "Ð", id: "watched_fields", label: "Watched fields", group: "spotted", age: "every few days", hint: "The fields you watch on Satellite > My fields, coloured by what their greenness shows: orange possibly bare or a sudden drop, green greener than usual" },
  { letter: "Ò", id: "forest_alerts", label: "Forest and plant loss alerts", group: "spotted", made: true, age: "last 90 days", hint: "Where trees and other plants were lost in the last 90 days, from Landsat and Sentinel pictures (Global Forest Watch's DIST alerts, worldwide, every few days); darker: surer" },
  { letter: "Ó", id: "tree_loss", label: "Tree cover lost each year", group: "spotted", made: true, age: "yearly since 2001", hint: "Tree cover lost each year since 2001 (University of Maryland, Hansen; Global Forest Watch), yearly from Landsat; includes forestry harvest as well as clearing" },
  { letter: "Ô", id: "renewables", label: "Solar farms and wind turbines (from space)", group: "spotted", age: "to mid 2024", hint: "Every commercial solar farm and onshore wind turbine Global Renewables Watch's models found in satellite pictures, late 2017 to mid 2024, with when each first showed (a refresh loads about 450 MB)" },
  { letter: "Ø", id: "gas_flares", label: "Gas flares (from space)", group: "spotted", age: "yearly, a year behind", hint: "Every gas flare the VIIRS satellites see burning at oil and gas sites, sized by gas burnt off in the latest year, red where it grew (World Bank Global Gas Flaring Tracker, 2012 on). Click one to see whether it is burning now" },
  { letter: "Ù", id: "mines", label: "Mines (from space)", group: "spotted", age: "about 2019", hint: "About 45,000 mines outlined by hand from satellite pictures (open pits, waste heaps, tailings), sized by area (Maus et al. 2022). Click one to see whether it is growing" },
  { letter: "ú", id: "my_zones", label: "My zones", group: "spotted", age: "your timetable", hint: "The zones you watch on Satellite > Things I watch > My zones, outlined and coloured by their last check: orange something changed, green no change, blue too cloudy, grey not checked yet. Click one for its latest report and pictures" },
  { letter: "û", id: "maxar_pictures", label: "New Maxar and Planet pictures", group: "spotted", age: "released for disasters", hint: "Boxes where Maxar Open Data (now called Vantor, 30-50 cm) and Planet (about 50 cm to 4 m) have released free pictures, mostly after disasters: bright red the ones first seen in the last 30 days, faint the older ones. Click a box to look at them in Then and now. Read from the app's daily copy of Maxar's list (Settings > Satellite)" },
  { letter: "Ş", id: "shipyards", label: "Shipyards", group: "spotted", age: "checked monthly", hint: "The world's big shipyards (typed in) and OpenStreetMap shipyards of 50 ha or more (any size in New Zealand and Australia), coloured by country (China orange, Korea teal, Japan purple) and sized by hulls afloat at the last monthly radar check. Click one for its card" },
  { letter: "ü", id: "projects_building", label: "Projects being built", group: "spotted", age: "checked monthly", hint: "The big projects watched on Satellite > Things I watch > Projects being built (power stations, mines, factories, motorways, bridges, new suburbs, towers, stadiums...), coloured by stage: grey listed, amber ground broken, orange spreading, red structures up, purple settling, green lights on. Hollow: finished, kept as history. Click one for its card" },
] as const satisfies readonly LayerDef[];
export const MAP_LAYERS: readonly LayerDef[] = LAYER_LIST;
// Every layer id, checked by the type checker wherever a layer is named in code (the starter layouts).
export type LayerId = (typeof LAYER_LIST)[number]["id"];
export const LAYER_GROUPS: { id: LayerGroup; label: string }[] = [
  { id: "sized", label: "Countries sized by a figure" },
  { id: "now", label: "Happening now" }, { id: "weather", label: "Weather now and forecasts" }, { id: "conflict", label: "Conflict and security" },
  { id: "quakes", label: "Earthquakes, volcanoes, storms" }, { id: "cities", label: "Cities, health and education" },
  { id: "ports", label: "Ports and shipping" }, { id: "airrail", label: "Air, rail and cables" },
  { id: "energy", label: "Energy, mines and pipelines" }, { id: "nature", label: "Climate, land and nature" },
  { id: "water", label: "Rivers, water and the sea floor" }, { id: "sights", label: "Sights and heritage" },
  { id: "borders", label: "Borders, Antarctica and the past" }, { id: "names", label: "Names on the map" }, { id: "spotted", label: "From satellite pictures" },
];
export const QUICK_SETS: { name: string; letters: string; hint: string }[] = [
  { name: "Conflict watch", letters: "wen34", hint: "CrisisWatch, events, news watch words, fighting and unrest, the front line" },
  { name: "Hazards", letters: "qzvpf", hint: "Earthquakes, storms now, volcanoes, plates, faults" },
  { name: "Weather", letters: "!$);", hint: "Temperature, rain, wind and pressure lines for the hour on the weather bar" },
  { name: "Hazards now", letters: "izjr", hint: "Fires, storms, heatwaves and coral bleaching happening now" },
  { name: "People and places", letters: "cutlo", hint: "Cities, universities, stations and lines, companies" },
  { name: "Trade routes", letters: "PCLK", hint: "Ports, chokepoints, shipping lanes, undersea cables" },
];

// The map's time window for timed layers: "7d", "30d", "90d", "1y", "year" (the year the
// country colours show, or last year on a map without colours) or "2026-01-01~2026-03-31".
// "" means the Settings default.
export const WINDOWS: { id: string; label: string }[] = [
  { id: "7d", label: "7 days" }, { id: "30d", label: "30 days" }, { id: "90d", label: "90 days" }, { id: "1y", label: "This year" },
  { id: "year", label: "Colour year" },
];
// The calendar year a window covers exactly (2025-01-01~2025-12-31), for the year arrows.
export function wholeYear(from: string, to: string): number | null {
  return from.slice(5) === "01-01" && to.slice(5) === "12-31" && from.slice(0, 4) === to.slice(0, 4) ? +from.slice(0, 4) : null;
}
const WIN_RE = /^(7d|30d|90d|1y|year|\d{4}-\d{2}-\d{2}~\d{4}-\d{2}-\d{2})$/;
const iso = (d: Date) => d.toISOString().slice(0, 10);
export function windowDates(win: string, year: number | null, today = new Date()): [string, string] {
  const m = win.match(/^(\d{4}-\d{2}-\d{2})~(\d{4}-\d{2}-\d{2})$/);
  if (m) return m[1] <= m[2] ? [m[1], m[2]] : [m[2], m[1]];
  if (win === "year") { const y = year ?? today.getUTCFullYear() - 1; return [`${y}-01-01`, `${y}-12-31`]; }
  if (win === "1y") return [`${today.getUTCFullYear()}-01-01`, iso(today)];
  const days = win === "7d" ? 7 : win === "90d" ? 90 : 30;
  return [iso(new Date(today.getTime() - days * 86_400_000)), iso(today)];
}

// URL form, kept readable:
//   ?l=4&p=map.tfr.1970~chart.tfr~table.gdp_growth.2023.chsyk.B.-20&s=NZL,AUS&s2=FRA
// Each panel is view.indicator[.year[.links[.group[.offset[.cols[.pyr[.xy[.range[.layers[.rk[.lv[.kf[.cg[.sp[.fa[.ms[.bg[.hx]]]]]]]]]]]]]]]]]], trailing defaults dropped,
// with extra table columns joined by ",";
// sN holds panel N's own selection while its selection is unlinked;
// pin=NZL:0:174.8:-41.3:tfr,AUS:1 holds pinned popups (country:panel number[:lng:lat][:indicator]);
// b=NZL:tfr,AUS:gdp_growth the pinboard; side=1 a shown pinboard (hidden by default).
const DEFAULT_LETTERS = LINKS.filter((l) => DEFAULT_LINKS[l.key]).map((l) => l.letter).join("");

function panelToken(p: Panel): string {
  const letters = LINKS.filter((l) => p.links[l.key]).map((l) => l.letter).join("") || "-";
  const parts = [p.view, p.indicator, p.year ?? "", letters === DEFAULT_LETTERS ? "" : letters, p.group === "A" ? "" : p.group,
    p.offset ? String(p.offset) : "", p.cols.join(","), p.pyr, p.xy, p.range, p.layers, p.rk, p.lv, p.kf, p.cg, p.sp, p.fa, p.ms, p.bg, p.hx];
  while (parts.length > 2 && parts[parts.length - 1] === "") parts.pop();
  return parts.join(".");
}

export function toQuery(ws: Workspace): string {
  const q = new URLSearchParams();
  q.set("l", ws.layout);
  q.set("p", ws.panels.map(panelToken).join("~"));
  if (ws.selection.length) q.set("s", ws.selection.join(","));
  ws.panels.forEach((p, i) => { if (!p.links.select && p.selection.length) q.set(`s${i}`, p.selection.join(",")); });
  if (ws.maximised) q.set("max", String(ws.panels.findIndex((p) => p.id === ws.maximised)));
  if (ws.split[0] !== 0.5 || ws.split[1] !== 0.5) q.set("split", ws.split.map((f) => Math.round(f * 100)).join("."));
  const pins = ws.pins.map((p) => {
    const i = ws.panels.findIndex((x) => x.id === p.panel);
    return i < 0 ? "" : [p.entity, i, ...(p.lng !== undefined && p.lat !== undefined ? [p.lng.toFixed(2), p.lat.toFixed(2)] : []),
      ...(p.indicator ? [p.indicator] : [])].join(":");
  }).filter(Boolean);
  if (pins.length) q.set("pin", pins.join(","));
  if (ws.board.length) q.set("b", ws.board.map((b) => `${b.entity}:${b.indicator}`).join(","));
  if (ws.side) q.set("side", "1");
  if (ws.win) q.set("w", ws.win);
  return q.toString().replace(/%7E/g, "~").replace(/%2C/g, ",").replace(/%3A/g, ":");
}

const list = (s: string | null) => (s || "").split(",").filter(Boolean).slice(0, MAX_SELECTION);

export function fromQuery(q: URLSearchParams): Workspace {
  const panels: Panel[] = (q.get("p") || "")
    .split("~")
    .filter(Boolean)
    .slice(0, MAX_PANELS)
    .map((s, i) => {
      const [view, indicator, year, letters, group, offset, cols, pyr, xy, range, layers, rk, lv, kf, cg, sp, fa, ms, bg, hx] = s.split(".");
      const l = letters === undefined || letters === "" ? DEFAULT_LETTERS : letters;
      return panel(`p${i}`, {
        view: VIEWS.includes(view as View) ? (view as View) : "map",
        indicator: indicator || "tfr",
        year: year && /^\d{4}$/.test(year) ? +year : null,
        links: Object.fromEntries(LINKS.map((k) => [k.key, l.includes(k.letter)])) as Links,
        group: group === "B" ? "B" : "A",
        offset: offset && /^-?\d{1,3}$/.test(offset) ? +offset : 0,
        selection: list(q.get(`s${i}`)),
        // Indicator ids (optionally "-year" for a fixed year), CHANGE_COL and the table's flags.
        cols: (cols || "").split(",").filter((c) => /^[a-z0-9_]+(-\d{4})?$/.test(c)).slice(0, 16),
        pyr: pyr && /^(-|\d{4})?a?$/.test(pyr) ? pyr : "",
        xy: xy && /^[a-z0-9_]*(,[a-z0-9_]*(,[xymaogslchbqpkK]{0,16}(,[a-z0-9_-]*(,(\d{4})?)?)?)?)?$/.test(xy) ? xy : "",
        range: range && RANGE_RE.test(range) ? range : "",
        layers: layers ? [...new Set(layers)].filter((c) => MAP_LAYERS.some((m) => m.letter === c)).join("") : "",
        rk: rk && RANK_RE.test(rk) ? rk : "",
        lv: (LIVE_TABS as readonly string[]).includes(lv ?? "") || (view === "places" && /^[a-z_]{1,40}$/.test(lv ?? ""))
          || (view === "landuse" && /^t-(lcdb|lc10|lcyears|osm)$/.test(lv ?? "")) || (view === "farm" && /^(t[ca]?|[ca])$/.test(lv ?? "")) ? lv! : "",
        kf: kf === "1" || kf === "0" ? kf : "",
        cg: cg && CARTO_RE.test(cg) ? cg : "",
        fa: fa && FARM_RE.test(fa) ? fa : "",
        ms: ms === "light" || ms === "deep" || ms === "signal" ? ms : "",
        bg: MAP_BACKGROUNDS.some((b) => b.id === bg) ? bg : "",
        hx: hx ? [...new Set(hx)].filter((c) => MAP_LAYERS.some((m) => m.letter === c)).join("") : "",
        sp: sp ? spikeLettersOk(sp, (c) => MAP_LAYERS.some((m) => m.letter === c && !!SPIKES[m.id])) : "",
      });
    });
  const win = WIN_RE.test(q.get("w") || "") ? q.get("w")! : "";
  if (!panels.length) return { ...DEFAULT, win };
  const wanted = LAYOUTS.find((l) => l.id === q.get("l"))?.id ?? "1";
  const layout = layoutFor(panels.length, wanted);
  const max = q.get("max");
  const split = (q.get("split") || "").split(".").map(Number);
  const frac = (n: number) => (n >= 20 && n <= 80 ? n / 100 : 0.5);
  const ENTITY = /^[A-Za-z0-9_-]{1,60}$/;
  const pins: Pin[] = (q.get("pin") || "").split(",").map((t) => t.split(":")).flatMap((parts) => {
    // country:panel, then lng:lat when on a map, then the indicator (older links have none).
    const [entity, i] = parts;
    const [lng, lat] = parts.length >= 4 ? [parts[2], parts[3]] : [undefined, undefined];
    const ind = parts.length === 3 ? parts[2] : parts.length >= 5 ? parts[4] : undefined;
    const p = panels[+i];
    if (!entity || !ENTITY.test(entity) || !p) return [];
    const ll = lng !== undefined && lat !== undefined && lng !== "" && lat !== "" && Number.isFinite(+lng) && Number.isFinite(+lat) ? { lng: +lng, lat: +lat } : {};
    return [{ entity, panel: p.id, ...ll, ...(ind && /^[a-z0-9_]+$/.test(ind) ? { indicator: ind } : {}) }];
  }).slice(-MAX_PINS);
  const board: BoardItem[] = (q.get("b") || "").split(",").map((t) => t.split(":"))
    .filter(([e, i]) => e && i && ENTITY.test(e) && /^[a-z0-9_]+$/.test(i))
    .map(([entity, indicator]) => ({ entity, indicator })).slice(0, MAX_BOARD);
  return {
    layout,
    panels,
    selection: list(q.get("s")),
    maximised: max !== null && panels[+max] ? panels[+max].id : null,
    split: [frac(split[0]), frac(split[1])],
    pins,
    board,
    side: q.get("side") === "1",
    win,
  };
}

// Chart year spans. Quick choices count from this year: history 5/10/25/50 years
// back or all, forecast none/5/10/25 years ahead or all. A dragged span is "1990-2030".
const RANGE_RE = /^((h(5|10|25|50|a))?(f(0|5|10|25|a))?|\d{4}-\d{4})$/;
export const HISTORY_CHOICES = ["5", "10", "25", "50", "a"] as const;
export const FORECAST_CHOICES = ["0", "5", "10", "25", "a"] as const;

export type ChartRange = { history: string; forecast: string; custom: [number, number] | null };

export function parseRange(range: string): ChartRange {
  const m = range.match(/^(\d{4})-(\d{4})$/);
  if (m) return { history: "", forecast: "", custom: [+m[1], +m[2]] };
  return { history: range.match(/h(\d+|a)/)?.[1] ?? "a", forecast: range.match(/f(\d+|a)/)?.[1] ?? "a", custom: null };
}

export function rangeString(r: { history: string; forecast: string }): string {
  return `${r.history === "a" ? "" : `h${r.history}`}${r.forecast === "a" ? "" : `f${r.forecast}`}`;
}

// The years to show, or null for everything.
export function chartSpan(range: string, today = new Date().getFullYear()): [number | null, number | null] {
  const r = parseRange(range);
  if (r.custom) return r.custom;
  return [r.history === "a" ? null : today - +r.history, r.forecast === "a" ? null : today + +r.forecast];
}

// Pyramid options, unpacked from the panel's pyr string.
export function pyramidOptions(pyr: string): { compare: "auto" | "none" | number; absolute: boolean } {
  const absolute = pyr.endsWith("a");
  const head = absolute ? pyr.slice(0, -1) : pyr;
  return { compare: head === "-" ? "none" : /^\d{4}$/.test(head) ? +head : "auto", absolute };
}

export function pyramidString(o: { compare: "auto" | "none" | number; absolute: boolean }): string {
  return `${o.compare === "none" ? "-" : o.compare === "auto" ? "" : o.compare}${o.absolute ? "a" : ""}`;
}

// Scatter options. colour: "" = one colour per continent, "sel" = only selected countries
// stand out, "subregion" = one colour per UN subregion, any other id = members of that group.
// labels: names of the key countries (New Zealand, Australia, the UK, the US, China,
// India) and selected ones, selected ones only, the biggest ("major") or all.
// trim: fit the axes to the bulk of the countries, outliers drawn at the edge.
// change: each country as a needle from the year `from` to the panel's year, coloured
// by which way it moved (dir: "y" the up figure, "x" the across figure, "b" both).
// shape: a soft shape behind all dots ("one"), one per colour group ("each") or none.
// lens: the lens over the dots (null = as Settings says).
export type ScatterOptions = {
  y: string; size: string; logX: boolean; logY: boolean; colour: string; labels: "key" | "selected" | "major" | "all"; trim: boolean;
  party: boolean; // line charts of one country: coloured by the party in government
  forecast: boolean; // line charts: each line extended by a statistical forecast (lib/forecast.ts)
  change: boolean; from: number | null; dir: "y" | "x" | "b"; shape: "one" | "each" | "none"; lens: boolean | null;
};

export function scatterOptions(xy: string): ScatterOptions {
  const [y = "", size = "", flags = "", colour = "", from = ""] = xy.split(",");
  return { y, size, logX: flags.includes("x"), logY: flags.includes("y"), colour, trim: flags.includes("o"), party: flags.includes("g"),
    forecast: flags.includes("s"),
    labels: flags.includes("a") ? "all" : flags.includes("m") ? "major" : flags.includes("l") ? "selected" : "key",
    change: flags.includes("c"), from: /^\d{4}$/.test(from) ? +from : null,
    dir: flags.includes("b") ? "b" : flags.includes("h") ? "x" : "y",
    shape: flags.includes("q") ? "none" : flags.includes("p") ? "each" : "one",
    lens: flags.includes("K") ? true : flags.includes("k") ? false : null };
}

export function scatterString(o: ScatterOptions): string {
  const flags = `${o.logX ? "x" : ""}${o.logY ? "y" : ""}${o.labels === "all" ? "a" : o.labels === "major" ? "m" : o.labels === "selected" ? "l" : ""}${o.trim ? "o" : ""}${o.party ? "g" : ""}${o.forecast ? "s" : ""}`
    + `${o.change ? "c" : ""}${o.dir === "b" ? "b" : o.dir === "x" ? "h" : ""}${o.shape === "none" ? "q" : o.shape === "each" ? "p" : ""}${o.lens === true ? "K" : o.lens === false ? "k" : ""}`;
  const s = [o.y, o.size, flags, o.colour, o.from === null ? "" : String(o.from)];
  while (s.length && s[s.length - 1] === "") s.pop();
  return s.join(",");
}

// Ranks (bump chart) options, packed as "years,who,among+order,top":
//   years: "" = from 1980 every 10 years; "1990:5" = from 1990 every 5; "1990+2005+2020" = those years;
//          "r" = every year in the panel's chart range (Back/Ahead).
//   who:   "" = the selected countries; "a" = all countries (selected ones in colour); "g:<id>" = a group's members.
//   among: "" = rank within the countries ranked; "w" = rank among the whole world. order: "l" = lowest first.
//   top:   how many to show (blank = the default in Settings, 0 = all).
export type RankYears = { mode: "step"; start: number; step: number; end?: number } | { mode: "list"; years: number[] } | { mode: "range" };
export type RankOptions = { years: RankYears; who: "selected" | "all" | string; world: boolean; lowFirst: boolean; top: number | null; values: boolean };
const RANK_RE = /^(r|\d{4}:\d{1,2}(:\d{4})?|\d{4}(\+\d{4}){0,24})?(,(a|g:[A-Za-z0-9_-]{1,40})?(,w?l?h?(,\d{0,3})?)?)?$/;

export function rankOptions(rk: string): RankOptions {
  const [years = "", who = "", flags = "", top = ""] = rk.split(",");
  let y: RankYears = { mode: "step", start: 1980, step: 10 };
  if (years === "r") y = { mode: "range" };
  else if (/^\d{4}:\d+(:\d{4})?$/.test(years)) {
    const [a, b, c] = years.split(":").map(Number);
    y = { mode: "step", start: a, step: Math.max(1, b), ...(c ? { end: c } : {}) };
  }
  else if (/^\d{4}(\+\d{4})*$/.test(years)) y = { mode: "list", years: [...new Set(years.split("+").map(Number))].sort((a, b) => a - b) };
  return { years: y, who: who === "a" ? "all" : who.startsWith("g:") ? who.slice(2) : "selected",
    world: flags.includes("w"), lowFirst: flags.includes("l"), top: top === "" ? null : +top, values: !flags.includes("h") };
}

export function rankString(o: RankOptions): string {
  const y = o.years.mode === "range" ? "r" : o.years.mode === "list" ? o.years.years.join("+")
    : o.years.start === 1980 && o.years.step === 10 && !o.years.end ? "" : `${o.years.start}:${o.years.step}${o.years.end ? `:${o.years.end}` : ""}`;
  const s = [y, o.who === "selected" ? "" : o.who === "all" ? "a" : `g:${o.who}`, `${o.world ? "w" : ""}${o.lowFirst ? "l" : ""}${o.values ? "" : "h"}`,
    o.top === null ? "" : String(o.top)];
  while (s.length && s[s.length - 1] === "") s.pop();
  return s.join(",");
}

// The years a ranks chart uses, inside what the indicator has.
export function rankYears(o: RankOptions, first: number, last: number, range: string): number[] {
  if (o.years.mode === "list") return o.years.years.filter((y) => y >= first && y <= last);
  if (o.years.mode === "range") {
    const [a, b] = chartSpan(range);
    const out: number[] = [];
    for (let y = Math.max(first, a ?? first); y <= Math.min(last, b ?? last); y++) out.push(y);
    return out;
  }
  const out: number[] = [];
  const stop = Math.min(last, o.years.end ?? last);
  for (let y = Math.max(o.years.start, first); y <= stop; y += o.years.step) out.push(y);
  // With a "to" year, it is shown even when the steps would skip it.
  if (o.years.end && o.years.end <= last && out.length && out[out.length - 1] !== o.years.end && o.years.end > out[out.length - 1]) out.push(o.years.end);
  return out;
}

// Ranks per year: values holds each entity's value per year (null = no figure).
// pool = who counts for the ranking; returns entity -> rank per year (null when no
// figure) and how many had a figure each year.
export function rankTable(values: Map<string, (number | null)[]>, pool: string[], lowFirst: boolean, nYears: number) {
  const ranks = new Map<string, (number | null)[]>();
  const counted: number[] = [];
  for (const id of pool) ranks.set(id, Array(nYears).fill(null));
  for (let i = 0; i < nYears; i++) {
    const have = pool.filter((id) => values.get(id)?.[i] !== null && values.get(id)?.[i] !== undefined)
      .sort((a, b) => (lowFirst ? values.get(a)![i]! - values.get(b)![i]! : values.get(b)![i]! - values.get(a)![i]!) || a.localeCompare(b));
    counted.push(have.length);
    have.forEach((id, n) => { ranks.get(id)![i] = n + 1; });
  }
  return { ranks, counted };
}

// The starter layouts of the Layouts menu are in lib/starters.ts.

// A link to the map coloured by one indicator, for other pages.
export function mapIndicatorHref(indicator: string, layers = ""): string {
  return `/?${toQuery({ ...DEFAULT, panels: [panel("p0", { view: "map", indicator, layers })] })}`;
}

// A link to the map with some layers on (and a time window for the timed ones), for other pages.
export function mapLayersHref(letters: string, win = ""): string {
  return `/?${toQuery({ ...DEFAULT, win, panels: [panel("p0", { layers: letters })] })}`;
}
