import type { SectorExtraction } from "@/components/SectorFields";
import { timedFetch } from "./speed";
// Typed helpers for the local worldmodel API (proxied at /api by next.config.mjs).

export type AddressCheck = {
  checked_at: string | null; checked: number; remembered: number; every_days: number;
  problems: { source_id: string; gone: boolean; results: { url: string; status: "ok" | "gone" | "down"; code: number | null; note: string }[] }[];
};

export type Entity = {
  entity_id: string;
  name: string;
  short_name: string;
  type: string;
  iso3: string | null;
  iso2?: string | null;
  valid_from: string | null;
  valid_to: string | null;
};

export type GroupRef = { entity_id: string; short_name: string; type: string; valid_from: string | null; valid_to: string | null };

export type EntityDetail = Entity & {
  synonyms: string | null;
  description: string | null;
  groups: GroupRef[];
  members: GroupRef[];
  membership_history: { member_id: string; short_name: string; valid_from: string | null; valid_to: string | null }[];
  successions: { predecessor_id: string; successor_id: string; date: string; kind: string }[];
  subdivision?: RegionPlace | null; // where a region sits: its level and parent
};

export type Indicator = {
  indicator_id: string;
  name: string;
  description: string;
  synonyms: string[];
  domain: string;
  unit: string;
  decimals: number;
  breakdowns: string;
  agg_method: string;
  first_year: number | null;
  last_year: number | null;
  last_estimate_year: number | null;
  main_year?: number | null; // latest estimate year with good country coverage: where maps open
  available: boolean;
  countries: number;
  default_on: boolean;
  enabled: boolean; // switched on in the Indicators page, so it appears in panel menus
  sources: { source_id: string; series: string; rank: number; notes: string; source_name: string | null; licence: string | null }[];
  ratio?: { numerator: string; denominator: string; multiplier: number }; // one of your ratios
  grade?: Grade | null; // A core, B good, C usable, D exploratory (yours when you set one)
  type?: MeasureType; // level, per person, rate or share...
  starred?: boolean; // kept in every drop-down whatever its grade
  // sits under another indicator in the drop-downs: part (adds up to it), sex (women's or men's figure), share (% of it)
  part_of?: { parent: string; kind: "part" | "sex" | "share" } | null;
  // sector figures worked out when asked for (ids sec__item__measure__show): what the id stands for
  sector?: { item: string; kind: "s" | "t" | "h"; key: string; label: string; sector: string | null; stages: string[];
    measure: SectorMeasureKey; show: SectorShow } | null;
};
export type SectorMeasureKey = "x" | "m" | "net" | "p";
export type SectorShow = "world" | "own" | "usd" | "t" | "unit" | "pp" | "chg" | "ppt";

export type Grade = "A" | "B" | "C" | "D";
export type QualityShow = "A" | "B" | "C" | "all" | "starred";
export type MeasureType = "level" | "per_person" | "rate" | "index" | "money" | "count" | "projection";
export type QualityScore = "history" | "up_to_date" | "coverage" | "standing" | "health" | "definition";
export type IndicatorQuality = { scores: Record<QualityScore, number>; notes: Record<QualityScore, string>; definition: string;
  source_id: string; grade: Grade; worked_grade: Grade; overridden?: boolean; starred: boolean; type: MeasureType };
export type QualityList = { scores: Record<QualityScore, string>; grades: Record<Grade, string>; types: Record<MeasureType, string>;
  weights: Record<QualityScore, number>; indicators: Record<string, IndicatorQuality> };
export type QualityChange = { indicator_id: string; name: string; from?: Grade; to?: Grade; note?: string };
export type QualitySummary = { totals: Record<Grade, number>; by_domain: Record<string, Record<Grade, number>>;
  by_source: Record<string, Record<Grade, number>>; since: string | null;
  changes: { lost: QualityChange[]; gained: QualityChange[]; stale: QualityChange[]; flagged: QualityChange[]; starred_fell: QualityChange[] } | null;
  starred: { indicator_id: string; name: string; grade: Grade | null }[] };
export const GRADE_TEXT: Record<Grade, string> = { A: "Core", B: "Good", C: "Usable", D: "Exploratory" };
export const TYPE_TEXT: Record<MeasureType, string> = { level: "Level", per_person: "Per person", rate: "Rate or share",
  index: "Index or score", money: "Money", count: "Count", projection: "Projection" };

export type Ratio = { id: string; name: string; numerator: string; denominator: string; multiplier: number; unit: string;
  decimals: number; description: string };

export type SeriesRow = {
  entity_id: string;
  indicator_id: string;
  period: string;
  value: number;
  status: "E" | "P" | "I"; // E as published, P the source's projection, I our estimate (lib/estimates.ts)
  source_id: string;
  vintage: string;
  is_aggregate: boolean;
  coverage: number | null;
  how?: string | null; // our estimates: how it was made
  members_estimated?: number | null; // group figures: members filled with our estimates
};

export type ProfileRow = {
  indicator_id: string;
  name: string;
  unit: string;
  decimals: number;
  period: string;
  value: number;
  source_id: string;
  vintage: string;
  is_aggregate: boolean;
  coverage: number | null;
  trend?: [number, number][]; // the last ten years, for a sparkline and the change since the year before
  rank?: number | null; // among countries, highest first, in the same year and source
  of?: number | null;
  better?: "higher" | "lower" | "neither";
};

export type Meta = {
  build_id: string;
  built_at: string;
  schema_version: string;
  warehouse: string;
  is_sample: boolean;
  vintages: { source_id: string; vintage: string; release: string; retrieved_at: string; origin: string; is_latest: boolean }[];
};

export type Source = {
  source_id: string;
  name: string;
  short_name: string;
  publisher: string;
  url: string;
  licence: string;
  licence_url: string;
  cadence: string;
  attribution: string;
  status: string;
};

export type DatasetIndicator = {
  source_id: string;
  indicator_id: string;
  name: string;
  domain: string;
  first_year: number | null;
  last_year: number | null;
  last_estimate_year: number | null;
  countries: number;
  row_count: number;
};

export type Dataset = Source & {
  latest_vintage: { vintage: string; release: string; retrieved_at: string; origin: string } | null;
  indicators: DatasetIndicator[];
  row_count: number;
  on_demand: { stored: number; stale: number; budget: WikiBudget; background: boolean } | null; // Wikipedia
};

export type EnergyFlow = {
  entity: string;
  year: number | null;
  years: number[];
  unit?: string;
  source_id?: string | null;
  vintage?: string | null;
  coverage?: number | null; // for a group: the share of its people whose countries are in the sum
  population?: number | null;
  sources?: { source_id: string; name: string; first: number; last: number }[];
  nodes: { name: string; kind: "source" | "electricity" | "use" | "loss" }[];
  links: { source: string; target: string; value: number }[];
  totals: { primary_supply: number; supply_by_group: Record<string, number>; electricity_generated: number;
    heat_generated?: number; use_by_sector: Record<string, number> } | null;
};

export type GridNow = {
  country: string; name: string; tz: string; source: string; read_at?: string; at?: string | null; error?: string; note?: string;
  series: { fuel: string; points: [string, number][] }[]; // generation by fuel, MW
  mix: { fuel: string; mw: number; capacity?: number }[]; // the latest reading
  lines: { name: string; unit: string; points: [string, number][] }[]; // demand, links over time
  links: { name: string; mw: number }[];
  demand_mw?: number | null; renewable_share?: number | null; carbon_g_kwh?: number | null;
};

export type Pyramid = {
  entity: string;
  year: number;
  groups: { age: string; male?: number; female?: number; total?: number }[];
  years_available: number[];
  status: string | null;
  source_id: string | null;
  vintage: string | null;
};

// score: 0 the name itself, 1 its start, 2 in the name, 3 another name for it, 4 in its description (figures).
export type SearchHit = { kind: "entity" | "indicator" | "city"; id: string; name: string; detail: string; score: number;
  unit?: string | null; within?: string | null };

// The Source guide (Data > Source guide): /guide, /guide/<source>.
export type GuideHow = "download" | "key" | "pages" | "file" | "computed" | "live";
export type GuideRow = { source_id: string; name: string; short_name: string; publisher: string; subject: string; how: GuideHow; tables: string[];
  rows: number; fetched: string | null; cadence: string; licence: string; needs_key: boolean };
export type GuideColumn = { name: string; type: string; meaning: string; unit: string; filled: number };
export type GuideIndicator = { indicator_id: string; name: string | null; unit: string | null; series: string | null; agg_method: string | null;
  first_year: number; last_year: number; places: number; rows: number };
export type GuideTable = { table: string; description: string; rows: number; columns: GuideColumn[];
  examples: Record<string, string | number | boolean | null>[]; indicators?: GuideIndicator[] };
export type GuideField = { name: string; type: string; empty: number; examples: string[]; named: boolean };
export type GuideFile = { name: string; bytes: number; format?: string; note?: string; list_at?: string; items?: number; sheet?: string;
  rows_read?: number; fields?: GuideField[]; member_count?: number; members?: { name: string; bytes: number }[]; inside?: GuideFile[] };
export type GuideProfile = { vintage?: string; made_at?: string; file_count?: number; bytes?: number;
  kinds?: { pattern: string; files: number; bytes: number; example: string }[]; files?: GuideFile[] };
export type GuideCode = { module?: string; description?: string; urls?: string[]; pauses?: number[]; retry_waits?: number[];
  manual?: boolean; frozen?: boolean; files_only?: boolean; pack?: string | null; switch?: string | null; needs_env?: string[];
  needs_settings?: string[]; fetch_every_days?: number | null };
export type GuideSource = {
  source: { id: string; name: string; short_name: string; publisher: string; url: string; licence: string; licence_url: string;
    cadence: string; attribution: string; standing: number | null; docs_url: string };
  how: GuideHow; how_label: string; manual_folder: string | null; unlocks?: string | null;
  fetch: { can: string[]; method: string | null; last_error: string | null };
  api: { name: string | null; env: string[]; needs_key: boolean; signup: string | null; how_to_get: string | null; limits: string | null };
  addresses: string[]; code: GuideCode; profile: GuideProfile;
  vintages: { vintage: string; release: string; retrieved_at: string; origin: string; rows: number }[];
  tables: GuideTable[]; rows: number; explain?: GuideExplain | null;
};

// A live feed explained (contract feed_docs.yaml): fields are [name, what it holds, unit, example].
export type GuideExplain = {
  explain: string; ask?: string; sign_in?: string; request?: string; notes?: string[];
  messages?: { name: string; about?: string; sample?: string; fields?: [string, string, string, string][] }[];
};

// The Speed page (Data > Speed; worldmodel_api/speed.py).
export type SpeedKind = "api" | "page" | "layer";
export type SpeedRow = {
  name: string; n: number; median_ms: number; p95_ms: number; max_ms: number; slow: number; errors: number;
  queries: number; q_ms: number; repeat: number; repeat_sql: string; mb: number;
  calls: number | null; slowest_call: { url: string; ms: number } | null; data_ms: number | null; features: number | null;
  trend: [string, number][]; median_before_ms: number | null; why: string; by: Record<string, number> | null;
};
export type SpeedSummary = { days: number; processes: string[]; from: string; recording: boolean; counting: boolean;
  slow_s: Record<SpeedKind, number>; kinds: Record<SpeedKind, SpeedRow[]>; timed: Record<SpeedKind, number>; slower: number };
export type SpeedSweepRow = { kind: SpeedKind; name: string; ms: number; status?: number; queries?: number | null; repeat?: number | null;
  bytes?: number | null; calls?: number | null; slowest?: { url: string; ms: number } | null; data_ms?: number | null; features?: number | null; error?: string | null };
export type SpeedSweep = { id: string; at: string; how: string;
  kinds: Partial<Record<SpeedKind, { count: number; total_s: number; slow: number; failed: number }>>;
  slowest: SpeedSweepRow[]; slower: { kind: SpeedKind; name: string; ms: number; before_ms: number }[] };
export type SpeedSweepStatus = { running: boolean; id: string | null; done: number; of: number; now: string; error: string | null };
export type ApiProcess = { process: string; up: boolean; pid: number | null; port: number | null; up_s: number; restarts: number; now: number;
  calls_minute: number | null; calls: number; busy: number | null; memory: number | null };
export type ApiProcesses = { readers: number; same_page: boolean; door: { pid: number; memory: number | null } | null; processes: ApiProcess[] };
export type SpeedInside = { path: string; status: number; ms: number; bytes: number; queries: number | null; q_ms?: number;
  encode_ms?: number | null; work_ms?: number | null; verdict: string; parts?: { what: string; ms: number }[];
  top_queries?: { sql: string; n: number; ms: number }[]; functions?: { fn: string; line: number; own_ms: number; cum_ms: number; calls: number }[];
  saved?: string };

export class ApiError extends Error {}

// The same request already on its way is shared rather than sent twice (the menu, the banner
// and the page often ask for /meta, /storage or /problems at the same moment).
const inFlight = new Map<string, Promise<unknown>>();

export function get<T>(path: string, params: Record<string, string | number | undefined> = {}): Promise<T> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") qs.set(k, String(v));
  const url = `/api/v1${path}${qs.toString() ? `?${qs}` : ""}`;
  const known = inFlight.get(url);
  if (known) return known as Promise<T>;
  const p = fetchJson<T>(url).finally(() => inFlight.delete(url));
  inFlight.set(url, p);
  return p;
}

// The same as get, but given up after `ms` milliseconds (a card under a clicked dot says the
// server is busy and offers to try again, rather than waiting for ever).
export class SlowError extends ApiError {}

export function getWithin<T>(path: string, params: Record<string, string | number | undefined>, ms: number): Promise<T> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== "") qs.set(k, String(v));
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), ms);
  return fetchJson<T>(`/api/v1${path}${qs.toString() ? `?${qs}` : ""}`, ctl.signal)
    .catch((e) => { throw ctl.signal.aborted ? new SlowError(`no answer after ${Math.round(ms / 1000)} seconds`) : e; })
    .finally(() => clearTimeout(timer));
}

// The same as get, but not shared with other callers and stopped when `signal` aborts (a map
// layer asking for a new view drops its older question, and gives up on one that hangs).
export function getAbortable<T>(path: string, signal: AbortSignal): Promise<T> {
  return fetchJson<T>(`/api/v1${path}`, signal);
}

// Until the API has answered once, a refused connection (the web app's proxy turns it into a
// plain-text 500) or a network error is taken as the API still starting and asked again
// quietly for up to about 20 seconds; after that, errors show at once as before.
let apiSeen = false;
const STARTING_WAITS = [500, 1000, 2000, 3000, 4000, 5000, 5000];

function fromApi(res: Response): boolean {
  return (res.headers.get("content-type") ?? "").includes("json");
}

// A list the API works out on its own thread (busy.py) answers 503 {"working": true} until it is ready:
// ask again quietly (for up to about half an hour) rather than show an error.
const WORKING_WAIT = 5000;
const WORKING_TRIES = 120;

// What the API says it is still working out, for pages that want to show it while they wait.
const workingWatchers = new Set<(url: string, note: string | null) => void>();
export function onWorking(fn: (url: string, note: string | null) => void): () => void {
  workingWatchers.add(fn);
  return () => { workingWatchers.delete(fn); };
}

async function stillWorking(res: Response, url: string): Promise<boolean> {
  if (res.status !== 503 || !fromApi(res)) return false;
  try {
    const d = await res.clone().json();
    if (!d.working) return false;
    workingWatchers.forEach((fn) => fn(url, typeof d.detail === "string" ? d.detail : null));
    return true;
  } catch {
    return false;
  }
}

// A page the API keeps per build (prebuilt.py) answers with the build before's copy, and the header X-Past-Copy
// (when that copy was made), while its new copy is worked out. PastCopyBanner shows a note for these.
const pastCopyWatchers = new Set<(url: string, madeAt: string) => void>();
export function onPastCopy(fn: (url: string, madeAt: string) => void): () => void {
  pastCopyWatchers.add(fn);
  return () => { pastCopyWatchers.delete(fn); };
}

function notePastCopy(res: Response, url: string): void {
  const made = res.headers.get("x-past-copy");
  if (made) pastCopyWatchers.forEach((fn) => fn(url, made));
}

async function fetchOnce(url: string, signal?: AbortSignal): Promise<Response> {
  for (let i = 0, w = 0; ; i++) {
    try {
      const res = await timedFetch(url, () => fetch(url, { signal })); // timed for the Speed page (lib/speed.ts)
      if (w < WORKING_TRIES && !signal?.aborted && (await stillWorking(res, url))) {
        w++;
        i--;
        await new Promise((r) => setTimeout(r, WORKING_WAIT));
        continue;
      }
      if (apiSeen || fromApi(res) || res.ok || res.status < 500 || i >= STARTING_WAITS.length) {
        if (fromApi(res)) apiSeen = true;
        notePastCopy(res, url);
        return res;
      }
    } catch (e) {
      if (apiSeen || signal?.aborted || i >= STARTING_WAITS.length) throw e;
    }
    await new Promise((r) => setTimeout(r, STARTING_WAITS[i]));
  }
}

async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetchOnce(url, signal);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {}
    throw new ApiError(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

// Who belonged to each group in a month (the map's Alliances and blocs layer).
export type BlocMember = { id: string; name: string; status: "in" | "suspended" | "stronger"; note?: string };
export type MapBloc = { id: string; name: string; colour: string; stronger_label: string; members: BlocMember[]; exists: boolean; from: string; to: string };
export type MapBlocs = { month: string; day: string; blocs: MapBloc[]; offered: { id: string; name: string; colour: string; from: string; to: string }[]; checked_until: string };

export type SavedLayout = { name: string; query: string; saved_at: string };

// The Settings page; defaults and ranges live in the contract (worldmodel_contract.local).
export type Settings = {
  click_mode: "popup" | "select";
  hover_sparkline: boolean;
  popup_tabs: boolean;
  side_panel: boolean;
  map_toolbar_float: boolean;
  map_key: "card" | "below"; // the map page's key: a card on the map that folds away, or rows under the map
  map_key_folded: boolean; // new maps open with the key folded to its chip
  disk_limit_gb: number;
  storage_warn_pct: number; // storage warnings from this share of a limit ...
  storage_critical_pct: number; // ... and stronger from this one
  drive_free_warn_gb: number; // warn when the drive has less free than this (0: never)
  expiry_warn_days: number; // warn this many days before saved data first reaches the age it is deleted at (0: never)
  pictures_limit_gb: number;
  numbeo_daily: number;
  distance_key_cities: string;
  wikipedia_countries_daily: number;
  wikipedia_cities_daily: number;
  wikipedia_background: boolean;
  history_paused: boolean;
  history_retention_days: number;
  problem_banner: boolean;
  todo_badge: "new" | "all" | "off"; // the number on the Data menu: new To do items since you last looked, all of them, or none
  events_on_charts: boolean;
  show_estimates: boolean; // our estimates where a source has none (lib/estimates.ts); off: sourced values only
  projections_on_charts: boolean; // projected years (dashed) on charts
  year_strips: boolean; // indicator drop-downs show each indicator's years (history, forecasts)
  sure_marks: "disagree" | "all" | "off"; // "how sure" marks beside figures (off hides dots, chart bands, table column and filter)
  sure_band: boolean; // shade the range between sources on charts that show one source
  sure_map_hatch: boolean; // hatch disputed countries on coloured maps
  chart_end_labels: boolean; // names and latest values at the line ends instead of a legend
  chart_values: boolean; // values written on bars
  scatter_lens: boolean; // bubble charts open with the lens (a circle listing the countries under it)
  chart_findings: boolean; // chart titles say what the chart shows
  event_labels: boolean; // event bands named on the chart
  shocks_compare: boolean; // "Compare these" on charts with event bands
  shocks_found: boolean; // big moves found in the figures drawn beside the typed-in shocks
  profile_charts: string; // indicator ids charted on country pages, in order ("" = standard set, "none" = none)
  profile_cards_hidden: string; // country page cards switched off
  profile_average: string; // a group whose average joins country page charts of rates ("" for none)
  profile_saved: Record<string, { charts: string; hidden: string }>; // named country page set-ups
  voting_compare: string; // who a country's UN votes are compared with (ids; eu = EU members' average)
  crisiswatch_fetch: boolean;
  holidays_fetch: boolean; // refresh reads public holidays (Nager.Date) // refresh reads CrisisWatch, one month's page at a time
  crisiswatch_backfill: number; // older months filled in per refresh
  scrape_gap_seconds: number; // seconds between pages read by the scraping tools
  relations_scan: boolean; // look for relationships after each refresh
  relations_indicators: "on" | "all"; // the indicators switched on, or every one (overnight)
  relations_min_countries: number;
  relations_min_years: number;
  relations_max_minutes: number;
  relations_fdr: number; // share of reported pairs allowed to be chance finds
  relations_only_new: boolean; // skip the scan when nothing it reads has changed
  sectors_trade_fetch: boolean; // refresh downloads BACI trade by product
  sectors_trade_from: number; // first year of trade kept
  sectors_hidden: string; // sectors left off the Sectors page, comma-separated ids
  climate_fetch: boolean; // refresh fetches the climate sources
  climate_storms_from: number; // first year of storm tracks kept
  climate_live_map: boolean; // the storms map asks GDACS for what is happening now
  power_fetch: boolean; // refresh reads WRI power plants and gridfinder power lines
  power_sites_fetch: boolean; // refresh reads power plant grounds from OpenStreetMap (Overpass, 40 squares a month)
  energy_flows_fetch: boolean; // refresh reads UN energy statistics and Eurostat power trade
  grid_now: boolean; // Grid now cards read live while open
  econ_monthly_fetch: boolean; // OECD short-term indicators and confidence, World Bank Global Economic Monitor, Eurostat HICP, monthly
  econ_more_fetch: boolean; // more free economic figures: OECD prices/labour/national accounts, BIS, Eurostat, FRED, WGI, ratings, fuel prices
  econ_hover_preview: boolean; // Economy pages: show a figure's recent line when the pointer rests on it
  outlook_fetch: boolean; // OECD leading indicators, quarterly GDP, US yield curve and GDPNow downloaded at refresh
  calendar_live: boolean; // the release calendar reads the ONS and ABS calendars once a day
  attention_on: boolean; // Wikipedia page views per country
  attention_all_on: boolean; // the Outlook tab's biggest jumps: every country article fetched twice a day in the background
  hazards_live: boolean; // the map's fires, heatwave and coral layers read NASA, Open-Meteo and NOAA when on
  weather_maps: boolean; // the map's weather layers read NOAA, RainViewer, NASA and Open-Meteo while one is on
  weather_detail: "1p00" | "0p50" | "0p25"; // forecast map grid
  weather_days: number; // forecast days downloaded for the maps
  weather_point: "open_meteo" | "met_norway"; // click-for-forecast and city Forecast cards
  weather_model: "gfs" | "ecmwf";           // forecast maps: NOAA GFS or ECMWF IFS open data
  weather_waves: boolean;                   // Waves and Swell layers download NOAA's wave model
  weather_air: boolean;                     // Air quality layer and air line on forecast cards (Open-Meteo CAMS)
  weather_skill: boolean;                   // record and score 8 models' forecasts for 78 cities (Forecast accuracy)
  internet_speeds_fetch: boolean; // refresh reads Ookla's open Speedtest files
  internet_speeds_from: number; // first year of internet speeds kept
  internet_speeds_per_refresh: number; // Ookla files read in one refresh at most
  party_colours: boolean; // country page charts coloured by the governing party
  party_office: "government" | "state";
  event_kinds: string;
  disaster_min_deaths: number;
  transport_min_deaths: number; // air, sea and rail accidents from this many deaths
  ranks_top_n: number; // lines on a Ranks panel unless it sets its own (0 = all)
  forecast_horizon: number; // years the Forecast button looks ahead
  forecast_ranges: "80+95" | "80" | "none";
  forecast_official: boolean; // also draw the IMF's, OECD's and World Bank's own projections
  forecast_scores_keep: boolean; // save each refresh's forecasts and score them as figures come in
  forecast_backtest_years: number; // years of weekly flu and RSV forecasts back-tested on Forecasts > Track record
  forecast_yearly_max: number; // yearly figures whose forecasts are kept and scored (headline 8, then the most covered)
  forecast_backtest_wide: boolean; // back-test those other yearly figures too, in the background
  forecast_guards: boolean; // check each forecast before keeping it; hold back units slips, stale figures, impossible chances
  forecast_recalibrate: boolean; // correct chance models from their own back-test when it helps
  trouble_revisions: boolean; // keep every Trouble ahead call that moves
  trouble_backcast: boolean; // Trouble ahead lines start years back with a dotted back-cast
  trouble_news: boolean; // news and events around each change
  trouble_min_change: number; // smallest move marked, percentage points
  pressures_on: boolean; // What comes before fighting: monthly pressures, the league table, watch list, inputs to the fighting forecasts
  drought_fetch: boolean; // Copernicus ERA5 drought index (SPEI) by country and farmland
  cds_wait_minutes: number; // minutes a refresh watches the Copernicus queue; the rest is collected next refresh
  heat_fetch: boolean; // Copernicus ERA5 monthly temperature against usual
  food_prices_fetch: boolean; // WFP market prices of staple foods and fuel (HDX)
  epr_fetch: boolean; // ETH Ethnic Power Relations: groups shut out of power
  pressures_from: number; // first year scored
  pressures_in_forecast: "better" | "all" | "none"; // pressures as inputs to the fighting forecast
  stress_parts: "all" | "original"; // Stress now: all 20 parts, or the original six
  research_links: boolean; // "Research" notes across the app and the research library
  research_check: boolean; // monthly OpenAlex check of the studies (citations, free copies, dead links)
  calls_teams: boolean; // team calls: one best guess per question from the voices with the best records
  calls_hide_weak: boolean; // Coming up and the Briefing leave out calls graded no better than a simple guess
  event_forecasts_live: boolean; // read fires and quakes daily for the fire and aftershock forecasts
  warning_signals_save: boolean; // save GPS jamming, military planes, outages and news per country and day
  calls_briefing: boolean; // the Briefing shows what the app expects and what came due
  base_map: "online" | "local" | "plain"; // map detail under the colours
  map_centre: "pacific" | "atlantic"; // where world maps open centred
  quality_show: QualityShow; // indicator drop-downs list grades up to this (starred ones always)
  quality_type: "" | MeasureType; // and only this measure type
  quality_on_titles: boolean; // the grade beside chart titles
  markets_daily: boolean; // refresh fetches daily exchange rates and gas storage
  storage_chart: "clock" | "lines"; // how the Storage page draws a year
  storage_years: number; // years in the band and average a year is set against
  fx_partners: Record<string, string>; // country id -> its Currency card's partners (comma-separated ids)
  discover_on: boolean; discover_checks: string; discover_keep: number; discover_key_countries: string; discover_key_boost: number;
  discover_merge: boolean; discover_tune: boolean; discover_ai: boolean; discover_better: Record<string, "higher" | "lower" | "neither">;
  news_on: boolean; news_sources: string; news_feeds: string; news_reliefweb_app: string; news_keep_days: number; news_every_hours: number;
  basemap_regions: string; // countries (lower-case ISO3, comma-separated) the local map file holds in full detail
  basemap_world_zoom: number;
  basemap_region_zoom: number;
  basemap_limit_gb: number;
  places_fetch: boolean; // refresh fetches metro and rail, universities and companies
  map_hospital_beds: number; // the Hospitals map layer shows hospitals with at least this many beds
  map_newsdesk_min: number; // the Newsdesk stories map layer shows stories with at least this Newsdesk score (0-100)
  map_newsdesk_hidden: string; // Newsdesk themes the map layer leaves out, comma separated
  map_news_window: "6h" | "24h" | "3d" | "7d"; // how far back the map's news layers (Newsdesk stories, News watch, war updates) reach
  map_quake_min: number; // the Earthquakes map layer shows quakes of at least this magnitude
  map_hospitals_unsized: boolean; // ... and well-known hospitals with no bed count
  map_hospitals_all: boolean; // the Hospitals layer shows every hospital from every list (the two above apply when off)
  map_city_card: boolean; // a city dot on the main map opens a short card first (else straight to the city page)
  map_place_icons: boolean; // a symbol in each port, airport, hospital ... dot once zoomed in a little
  map_site_outlines: boolean; // zoomed in, those places' grounds from the map detail tinted in the layer's colour
  map_real_size: boolean; // zoomed in close, those places drawn about their real size over the site
  map_hospital_sources: string; // lists whose hospitals the map shows: wikidata, osm, overture, national (comma separated)
  map_hospital_kinds: string; // likely kinds the map shows: hospital, unsure, clinic
  map_ships_hidden: string; // ship kinds the Ships layer leaves out, comma separated
  map_planes_hidden: string; // plane types the Planes layer leaves out, comma separated
  map_landuse_hidden: string; // kinds the Land use (from the map) layer leaves out (homes, shops, farms ...)
  map_cameras_hidden: string; // camera kinds and owners the Cameras layer leaves out (traffic, beach, caltrans, windy, offline ...)
  hospitals_osm_fetch: boolean; // OpenStreetMap hospitals (healthsites.io) and hospital counts
  hospitals_overture_fetch: boolean; // Overture hospitals for the countries below
  hospitals_overture_countries: string; // three-letter codes; empty: contract health.py's list
  hospitals_overture_confidence: number; // Overture places below this confidence are left out
  hospitals_national_fetch: boolean; // Brazil CNES, WHO Africa list and your own lists
  wikipedia_empires_daily: number; // Long history: Wikipedia pages for empires, dynasties and voyages
  history_borders_fetch: boolean; // refresh fetches Cliopatria's borders
  nature_zones_fetch: boolean; // refresh reads the Köppen-Geiger climate zones once
  nature_climate_extras_fetch: boolean; // Berkeley Earth, PSMSL tide gauges, ND-GAIN
  nature_pollution_fetch: boolean; // UN SDG water and protected key areas
  nature_species_fetch: boolean; // GRIIS, IUCN Red List, EPPO
  nature_protected_fetch: boolean; // WDPA protected areas
  transport_ports_fetch: boolean; // PortWatch, World Port Index, shipping lanes
  port_goods_fetch: boolean; // goods by port (NZ, Europe, UK, US, Australia)
  port_weather_fetch: boolean; // daily gusts, rain and waves at ports (Open-Meteo history)
  port_weather_ports: number; // how many ports get weather
  port_strikes_acled: boolean; // port strikes found in ACLED as well as the typed-in list
  strike_watch: boolean; // Transport > Strike watch tab
  risk_watch: boolean; // Transport > Sea lane watch and Port watch tables
  risk_watch_forecast: boolean; // Port watch reads Open-Meteo's 7-day forecast
  transport_air_fetch: boolean; // OurAirports, Eurostat airport traffic
  transport_waterways_fetch: boolean; // inland waterways and river freight
  tourism_fetch: boolean; // UNESCO World Heritage sites
  rivers_fetch: boolean; // HydroRIVERS and HydroBASINS
  railways_fetch: boolean; // Natural Earth railways
  rail_freight_fetch: boolean; // Australia's freight trains by rail segment (NFDH)
  us_fetch: boolean; // US states and counties
  cables_fetch: boolean; // TeleGeography undersea cables
  sea_borders_fetch: boolean; // Marine Regions economic zones and VATSIM flight regions
  undersea_names_fetch: boolean; // GEBCO gazetteer of undersea feature names
  natural_earth_fetch: boolean; // Natural Earth extras: names, peaks, lakes, ice, roads, ferries, disputed areas, small islands
  map_worldview: string; // country borders as Natural Earth draws them ("default") or as a country does ("chn", "ind"...)
  roads_world: "major" | "all"; // Main roads layer at world zoom
  timezones_fetch: boolean; // timezone-boundary-builder time zone outlines
  borders_then_fetch: boolean; // CShapes 2.0 country borders 1886-2019
  sea_ice_map_fetch: boolean; // NSIDC monthly sea ice outlines for the map
  energy_infrastructure_fetch: boolean; // GEM pipelines and LNG terminals
  live_planes: boolean; // the map's Planes now layer
  gps_jamming: boolean; // count planes reporting poor GPS accuracy (adsb.lol) every half hour
  plane_emergencies: boolean; // ring planes squawking 7700/7600/7500 and log them
  emergency_checks: boolean; // second opinion (adsb.lol), routes, OpenSky records, Aviation Herald headlines
  street_photos: boolean; // the map's Street photos layer (Panoramax, Mapillary with a token)
  wildlife_live: boolean; // the map's Wildlife seen lately layer (iNaturalist)
  wildlife_plants: boolean; // ...plants and fungi too
  satellites_on: boolean; // Satellites now layer and the passes card (CelesTrak)
  satellites_starlink: boolean; // ...Starlink too
  satellites_debris: boolean; // ...debris from the biggest breakups
  satellites_all: boolean; // ...every other active satellite
  who_watched_on: boolean; // Satellite > Who watched here
  radio_on: boolean; // the map's World radio layer (Radio Browser)
  watch_dark_ships: boolean; // radar ship spots (Global Fishing Watch) and ships gone silent at sea
  watch_optical_ships: boolean; // ...also Sentinel-2 optical ship spots
  watch_dark_hours: number; // hours silent before a ship counts as gone silent
  watch_dark_port_km: number; // ...when last heard more than this far from a port
  watch_disasters: boolean; // the Events list and map layer (GDACS, Copernicus EMS)
  watch_slicks: boolean; // possible oil slicks (SkyTruth Cerulean)
  watch_buildings: boolean; // possible new buildings, buildings gone and new bare ground (Esri yearly land cover)
  watch_linz_outlines: boolean; // NZ buildings per district from LINZ outlines (needs LINZ_DATA_API_KEY)
  watch_fields: boolean; // field watch (Sentinel-2 greenness through Planetary Computer)
  watch_fields_max: number; // at most this many fields
  watch_fields_days: number; // fields read again after this many days
  watch_regions: boolean; // region signals: sample fields per farming region with rain and soil moisture
  price_outlook_fetch: boolean;
  region_fill_daytime: boolean; // new sample fields read in the day at idle moments, not only in quiet hours
  region_forecasts: boolean; // weather outlook + USDA production forecasts beside the farming regions // OECD-FAO 10-year world prices beside the farming regions
  watch_regions_world: boolean; // the 118 extra big farming regions round the world
  region_samples: number; // sample fields per farming region (8 to 40)
  region_check_days: number; // each sample field is read again after this many days (5 to 30), stretched while first readings wait
  region_weather_budget: number; // Open-Meteo calls a day the farming regions may use (500 to 9000)
  watch_consents: boolean; // built-up land in NZ growth areas against homes consented (Stats NZ)
  watch_plant_heat: boolean; // are the plants running: FIRMS hot spots at refineries, LNG terminals and big fossil plants
  watch_night_lights: boolean; // night lights from NASA Black Marble (EARTHDATA_TOKEN)
  watch_crop_health: boolean; // crop health by province (NOAA Vegetation Health Index)
  watch_mines: boolean; // mine activity: bare ground year by year at the watched mines
  watch_meetings: boolean; // ships meeting at sea and waiting about (Global Fishing Watch events)
  worth_a_look_count: number; // finds on the Briefing's Worth a look card (0 off)
  sat_places: Record<string, number[]>; // Satellite page: your own places to watch, name -> [west, south, east, north]
  projects_on: boolean; // Projects being built: the watch runs while the app runs
  projects_per_month: number; // new projects added a month after the slow start (0 stops adding)
  projects_paused: boolean; // adding paused; watched ones keep being checked
  projects_kinds: Record<string, boolean>; // kind -> false to leave it out
  projects_rules: Record<string, number>; // kind -> your own world size rule
  projects_first: string; // countries taken first, in order (ISO3, comma-separated)
  projects_every: "monthly" | "weekly"; // how often each project is checked
  projects_review_checks: number; // checks after it looks finished before it is history
  projects_warn_gb: number; // warn when kept pictures pass this many GB
  projects_fetch: boolean; // refresh reads the project lists
  projects_osm_fetch: boolean; // refresh reads roads, rail, sites and towers being built from OpenStreetMap
  shipyards_fetch: boolean; // refresh reads ships built (UNCTAD) and the monthly yard output figures
  shipyards_osm_fetch: boolean; // refresh reads shipyard outlines from OpenStreetMap
  shipyards_osm_min_ha: number; // OpenStreetMap yards at least this big are watched (any size in NZ and Australia)
  shipyards_watch: boolean; // Shipyards: hulls afloat counted from radar while the app runs
  shipyards_every: "monthly" | "fortnightly"; // how often each yard is checked
  shipyards_new_ships: boolean; // look for new ships first heard in a yard (ship store)
  zones_on: boolean; // My zones: drawn zones are checked from satellite pictures on their own timetables
  zones_full_km: number; // zones up to this wide get 10 m pictures
  zones_radar: boolean; // radar picture after three cloudy checks
  aerials_on: boolean; // national aerial photos + NAIP in Then and now
  maxar_on: boolean; // Maxar Open Data: daily check for new releases, pictures in Then and now, Big events, zones
  lidar_on: boolean; // Laser surveys (NZ, LINZ): list read monthly, map layers, the Laser surveys tab
  lidar_zones: boolean; // zones in New Zealand get a laser card
  lidar_places: boolean; // main NZ cities worked out without being asked
  lidar_map_year: string; // laser map layers: "newest" or the survey nearest a year
  elevation_peaks_fetch: boolean; // Height along a path: peak names from OpenStreetMap (Overpass)
  elevation_lidar: boolean; // Height along a path: LINZ laser heights for short NZ paths
  bigevents_on: boolean; // Big events: big quakes and disasters open as events and are checked on a timetable
  bigevents_quake_min: number; // quakes this big anywhere open as events
  bigevents_quake_near_min: number; // smaller quakes open when near New Zealand or Australia
  bigevents_near_km: number; // how near counts as near
  bigevents_geonet_min: number; // GeoNet quakes this big open as events
  bigevents_pager: string; // USGS PAGER alert that opens an event (green, yellow, orange, red)
  bigevents_gdacs: string; // GDACS alert that opens an event (orange, red)
  bigevents_backfill_days: number; // first start picks up events from this many days back
  bigevents_keep_days: number; // events are checked for this many days, then closed (kept)
  bigevents_pictures: boolean; // each check looks for satellite pictures before and after
  bigevents_news_search: boolean; // each event searches GDELT and Google News for its own news
  bigevents_guess_place: boolean; // a news-only event is placed at the town its headline names (OpenStreetMap)
  bigevents_notify: boolean; // browser notice when a new event opens
  timetables_on: boolean; // the refresh task wakes hourly and runs only what is due
  timetables_hidden: boolean; // the hourly task runs without a window
  watch_forest_alerts: boolean; // forest loss alert and tree cover loss layers (Global Forest Watch tiles)
  renewables_fetch: boolean; // refresh reads Global Renewables Watch (solar farms and wind turbines)
  flaring_fetch: boolean; // refresh reads the World Bank gas flaring tracker
  mines_fetch: boolean; // refresh reads the mining polygons (mines outlined from satellite pictures)
  big_mines_fetch: boolean; // refresh reads named mines by metal (Big mines layer, Sectors > Mines)
  fields_fetch: boolean; // refresh reads oil and gas fields (Sodir, NSTA, MBIE, Wikidata; GEM when saved)
  plants_fetch: boolean; // load reads GEM steel and cement plant trackers saved in var\manual
  industry_sites_fetch: boolean; // refresh reads steel, cement and oil and gas grounds from OpenStreetMap
  datacentres_fetch: boolean; // data centres from OpenStreetMap, yearly
  weather_warnings: boolean; // the map's Weather warnings now layer (MetService + WMO)
  weather_warnings_min: "moderate" | "severe" | "extreme"; // smallest WMO warning shown outside NZ
  advisories_on: boolean; // read the NZ/AU/UK/US travel advisory registers daily
  advisories_map_by: "nz" | "au" | "gb" | "us" | "strictest"; // whose level colours the map layer
  stress_map_by: string; // the Stress now map layer: "score", a group id or a part id
  live_ships: boolean; // the map's Ships now layer
  ships_collect: boolean; // keep an aisstream connection open and save ships (var/live/ships)
  ships_area: "pacific" | "world"; // where ships are collected
  ships_world_every_hours: number; // whole-world 10-minute snapshot this often (0: none)
  ships_thin: boolean; // map: zoomed out, one ship per small square (the biggest)
  ships_quiet_days: number; // map: ships not heard lately drawn faded for up to this many days (0: not drawn)
  ships_keep_days: number; // days of saved ships kept
  openwaters_ships: boolean; // also take ships from Open Waters AIS (no key)
  openwaters_areas: "gaps" | "view"; // gaps: aisstream's weak areas every few minutes plus a small map view; view: the map view only
  openwaters_every_minutes: number; // minutes between asks for the gap areas
  openwaters_history: boolean; // fill in collected ships' past positions and port calls from Open Waters
  openwaters_history_days: number; // ... going back this many days
  openwaters_history_nz: boolean; // ... ships of any kind in New Zealand waters first
  openwaters_history_per_day: number; // ... at most this many ships a day
  ship_size_by_length: boolean; // map: ship shapes sized by the ship's length
  ship_schedules: boolean; // cargo ships: ETA history, port calls, on time or late
  port_lists_fetch: boolean; // read the ports' arrival lists hourly (NZ and Australia)
  carrier_schedules: boolean; // ask Maersk, Hapag-Lloyd and CMA CGM schedules (with their keys)
  schedules_keep_days: number; // days of schedules kept
  ship_services: boolean; // learn liner services from port calls, fill gaps with estimates
  services_keep_days: number; // days of port calls kept for learning services
  planes_collect: boolean; // save the planes OpenSky sends the map (var/live/planes)
  planes_world: boolean; // background whole-world plane requests
  routes_flown: boolean; // daily OpenSky list of every flight: routes, plane recent flights, airport busy hours
  routes_long_flights: boolean; // also each busy-hours airport's departures and arrivals (flights over two hours)
  routes_keep_days: number;
  inferred_schedules: boolean; // work out timetables from flights seen (airport card)
  inferred_countries: string; // countries whose airports are learned, three-letter codes
  inferred_asks_day: number; // extra OpenSky asks a day for them
  plane_colour_by: "kind" | "height" | "speed" | "climb"; // map: what the planes' colour shows
  plane_path_by_height: boolean; // map: a clicked plane's path coloured by height
  plane_photos: boolean; // a clicked plane's photos (planespotters.net, Commons)
  planes_types: boolean; // aircraft database: type, registration, flag
  planes_logos: boolean; // airline logos beside airliners
  planes_badges: boolean; // flags and logos beside planes on the map when zoomed in
  planes_keep_days: number; // days of saved planes kept
  flight_lookups_month: number; // plane card: AeroDataBox schedule look-ups a month at most (0: off)
  flight_fares: boolean; // plane card: fares seen lately for the route (Travelpayouts)
  ship_owners_gfw: boolean; // ship details ask Global Fishing Watch for owners (GFW_API_TOKEN)
  ship_owners_wikidata: boolean; // ... and Wikidata by IMO
  ship_owners_equasis: boolean; // ... and show an Equasis link
  live_cameras: boolean; // the map's Cameras layer (road agencies, Windy webcams)
  live_military_planes: boolean; // the map's Military planes now layer (adsb.lol)
  airport_hours_fetch: boolean; // count each airport's flights by hour once a day (OpenSky)
  airport_hours_world: boolean; // ... the world's busiest airports too
  airport_gates_fetch: boolean; // gates and stands from OpenStreetMap, monthly
  airport_delays_fetch: boolean; // EUROCONTROL delays (Europe), FAA status (US)
  city_suburbs_fetch: boolean; // city view: read suburbs and census figures the first time a city is opened
  map_city3d_colour: "orange" | "blue" | "green" | "pink" | "purple"; // Cities you can open in 3D (main map layer)
  map_city3d_least: number;
  map_city3d_names: boolean;
  city_skyline: boolean; // city view: taller buildings from far out (read once per city)
  city_building_kinds: boolean; // city view: colour buildings by what they are (Overture Maps)
  road_speeds: boolean; // city view: learn New Zealand's usual road speeds from NZTA's live ones, then only check
  road_speeds_every_min: number; // minutes between reads while a week is being learned
  road_speeds_checks: number; // random checks a day after that
  cam_counts: boolean; // city view: allow counting vehicles in all of a NZ city's cameras
  cam_counts_every_min: number; // minutes between rounds while a week is being learned
  cam_counts_checks: number; // random rounds a day after that
  cam_counts_skip_unclear: boolean; // leave out pictures spoiled by rain or mist
  cam_trial: boolean; // city view: allow the camera counting trial
  cam_trial_cameras: number; // cameras the trial picks
  cam_trial_hours: number; // how long the trial runs
  cam_trial_every_min: number; // minutes between pictures
  cam_trial_close: boolean; // count with the larger model, in pieces
  road_counts_fetch: boolean; // roadside traffic counts weekly (NZTA, WebTRIS, NSW)
  road_traffic_live: boolean; // the map's Road traffic now layer (TomTom tiles, not saved)
  trains_live: boolean; // the map's Trains now layer
  trains_collect: boolean; // keep reading trains and save their positions
  trains_keep_days: number; // days of saved train positions kept
  conflict_events_fetch: boolean; // UCDP located events
  acled_on: boolean; // ACLED battles, protests and riots (free account)
  acled_from_year: number;
  wars_fetch: boolean; // Oryx, claimed losses, DeepState front line
  oryx_backfill: boolean;
  outages_fetch: boolean; // IODA and Cloudflare Radar
  disease_fetch: boolean; // the Disease page's sources
  disease_forecast: boolean; // flu and RSV season forecasts shown by default
  ioda_from_year: number;
  sanctions_now_fetch: boolean; // OpenSanctions
  gfp_fetch: boolean; // Global Firepower
  gfp_pages_per_refresh: number;
  land_history_fetch: boolean; // HYDE land use back to 1700
  land_cities_fetch: boolean; // GHSL urban centres
  farm_grid_fetch: boolean; // MapSPAM crop + GLW livestock grids (map layer Crops and animals)
  weather_grid_fetch: boolean; // ERA5 monthly weather on half-degree squares (map layer Weather by month)
  weather_grid_from: number; // first year of those squares fetched (1940-2020)
  weather_grid_measure: "rain" | "temp" | "snow" | "sun" | "soil" | "wind" | "humid" | "drought"; // what the Weather by month layer shows
  weather_grid_show: "normal" | "value"; // colour its squares against the 1991-2020 normal or by the month's own figure
  pop_grid_fetch: boolean; // GHSL population grid
  land_trees_fetch: boolean; // Global Forest Watch and council tree lists
  council_trees_overseas: boolean;
  land_nz_fetch: boolean; // NZ LCDB and MPI forestry files saved by hand
  land_city_cover: boolean; // city land cover from the WorldCover pictures
  land_cover_year: "2021" | "2020";
  crowd_polymarket: boolean; // refresh reads Polymarket questions
  crowd_metaculus: boolean; // refresh reads Metaculus (needs METACULUS_TOKEN)
  crowd_manifold: boolean; // refresh reads Manifold questions
  crowd_comments: boolean; // Metaculus comments on followed and busy questions
  crowd_mine: boolean; // your own Metaculus forecasts
  crowd_categories: string; // comma list of politics, economics, geopolitics, climate, science
  crowd_move_points: number; // a move this many points in a week is news
  crowd_score_days: number; // crowd scored on its chance this many days before closing
  inbox_downloads: boolean; // also file recent downloads whose source is certain (copied, never moved)
  inbox_downloads_days: number;
  inbox_downloads_folder: string; // blank: your own Downloads folder
  sources_off: string; // comma-separated sources switched off: never fetched, never on the To do list
  refresh_alongside: boolean; // slow sites fetched in lanes of their own during a refresh
  build_reuse: boolean; // skip a rebuild when nothing new came in; reuse unchanged build steps
  warm_after_build: boolean; // the slowest pages worked out once after each new build
  marketmonitor_file: boolean; // var/out/marketmonitor.json written after each new build, for other apps
  prebuilt_keep: boolean; // slow answers that only change with a build kept on disk, read back after a restart
  prebuilt_stale: boolean; // while a new build's copy is made, show the last one marked as the past copy
  profile_tab: "overview" | "everything"; // the part a country page opens on
  profile_chart_size: "small" | "full"; // a country page's charts: small ones that open large, or all at full size
  timeline_view: "strip" | "list"; // a country's Timeline: lanes on one line of years, or a list
  money_unit: "usd" | "nzd" | "ppp"; // money figures as stored (US$), in NZ$ or in fair-price (PPP) dollars
  money_per_person: boolean; // money totals divided by population
  favourites: { name: string; href: string }[]; // pages you starred (Mine menu)
  nav_favourites: boolean; // favourites on the menu bar too, as many as fit
  colour_safe: boolean; // colours that work for red-green colour blindness
  text_size: "normal" | "large" | "larger";
  page_width: "narrow" | "wide" | "whole"; // how wide pages may spread (Settings > Look and feel)
  page_widths: Record<string, "narrow" | "wide" | "whole">; // page key -> width, from the width button in the top bar
  lan_view_only: boolean; // other devices on the network can only look
  schedule_on: boolean;
  schedule_often: "weekly" | "daily";
  schedule_day: string;
  schedule_time: string;
  schedule_wake: boolean; // Windows wakes a sleeping PC for the scheduled refresh
  refresh_note: boolean; // the Briefing's note on the last scheduled refresh
  selfcheck_weekly: boolean; // the app checks itself once a week and keeps the results
  backup_on_update: boolean;
  backup_nightly: boolean; // the scheduled refresh backs up what changed
  backup_full_days: number; // a full backup at least this often
  backup_folder: string;
  backup_keep: number;
  backup_keys: boolean;
  address_check_days: number;
  quiet_check: boolean; // look for figures that stopped being updated after each build
  layout_check: boolean; // compare each download with the last one
  layout_hold: boolean; // keep the old data when a new download looks wrong
  backup_big_mb: number;
  nas_backup_folder: string; // a second copy on a network drive; blank: NAS_BACKUP_FOLDER in .env, else off
  nas_backup_days: number;
  nas_backup_full_days: number;
  nas_backup_keep: number;
  nas_backup_gathered: boolean; // also what the app gathered and cannot fetch again
  nas_backup_big_mb: number;
  views_fetch: boolean; // ViEWS conflict forecasts
  predictions_on_charts: boolean; // your predictions as dots on charts
  speed_record: boolean; // time every API call, page and map layer (Speed page)
  speed_queries: boolean; // count warehouse queries in each call
  speed_slow_api_s: number;
  speed_slow_page_s: number;
  speed_slow_layer_s: number;
  speed_keep_days: number;
  build_memory_gb: number; // most memory the database may hold in a rebuild (0 = no limit)
  memory_record: boolean; // note the memory each refresh and build uses (Data status > Refreshes)
  db_threads: number; // CPU threads for the API's warehouse reads (0 = every core)
  api_readers: number; // extra API processes that only answer reads (0 = one process); next start.bat
  api_same_page: boolean; // a page's calls keep to one of them
  background_process: boolean; // heavy background work in a helper program beside the API
  background_wait_idle: boolean; // background work waits until the app has not been used for background_idle_minutes
  background_idle_minutes: number;
  quiet_hours_on: boolean; // the biggest rounds run in quiet hours (quiet_hours_from to quiet_hours_to, this PC's clock)
  quiet_hours_from: number;
  quiet_hours_to: number;
  web_dev_mode: boolean; // start.bat runs the development server instead of the built app
  find_data: boolean; // the Find data page and its links (Dateno search, needs DATENO_API_KEY)
  data_console: boolean; // read-only SQL questions to the warehouse, from this PC only
  query_ai: boolean; // Query page: the local AI may place words its rules don't know
  api_public_on: boolean; // the public API for scripts, Python, Excel and AI assistants
  api_daily_limit: number; // calls a day per key
  digest_on: boolean; // the weekly digest on the Briefing
  watchlist_on: boolean; // watchlist alerts on the Briefing
  map_look: "plain" | "relief" | "satellite" | "sharp" | "night" | "landcover"; // under the country colours
  relief_style: "classic" | "grey" | "satellite";
  relief_shading: number; // 0..1
  map_colours_over: number; // 0..1, how solid the country colours are over a picture
  night_year: "2016" | "2012" | "latest";
  map_3d: boolean;
  map_3d_exaggeration: number;
  plain_map_borders: boolean;
  map_globe: boolean;
  globe_space: boolean;
  globe_grid: boolean;
  map_spike_height: number; // px, the tallest spike
  map_spike_width: number; // px at the foot
  map_spike_join: "0" | "1" | "2"; // degrees; "0" off
  map_spike_scale: "linear" | "sqrt";
  map_spike_label: boolean;
  map_tiles: "local_first" | "online";
  map_tiles_starter: boolean;
  landuse_nz_ready: boolean;
  land_cover_years_keep: "every5" | "every" | "none";
  spot_change_source: "lc10" | "lcyears"; // Land change layer: Esri 10 m or ESA 300 m
  spot_change_from: number; // Land change layer: first year
  spot_change_to: number; // ... last year
  sea_floor_style: "colour" | "grey"; // Sea floor depth layer: GEBCO's colours, or grey shading only
  spot_water_show: "changes" | "all"; // Water layer: only changes, or water that stayed too
  spot_background: "map" | "satellite"; // under the Spotting change maps: as the main map, or satellite
  spot_ask_model: string; // Ask the picture: "" = the biggest model that can see pictures
  spot_scan_model: string; // Area scans: "" = the smallest model that can see pictures
  spot_min_sure: number; // Spotted by AI layer: at least this sure (0-1)
  sharp_outside_nz: "esri" | "eox"; // Satellite (sharp) background outside New Zealand
  sharp_save_maxzoom: number; // saved LINZ aerial photos stop at this zoom
  timelapse_summers: boolean; // timelapse: each year's picture from the summer months
  map_true_size: boolean;
  space_fetch: boolean;
  space_values: boolean;
  orbit_approaches: boolean; // Space > Earth orbit close approaches (CelesTrak SOCRATES)
  zones_scenario: string; // ssp126, ssp245 or ssp585 for future climate zones
  history_series_fetch: boolean; // refresh fetches long-run figures (OWID)
  history_events_fetch: boolean; // refresh fetches events far back (Wikidata) and NOAA's hazards
  history_event_min_links: number; // events shown: articles in at least this many Wikipedias
  history_events_on_charts: boolean; // events as marks on the long charts
  map_history_year: number; // the year the Map's "World in year" layer shows
  map_month: string; // the month the Map's alliances, borders of the time and sea ice show ("YYYY-MM"; "" = the latest)
  map_blocs: string; // the groups the Alliances and blocs layer shows, comma-separated (first filled, the rest outlined)
  map_ties_entity: string; // the country the "Lines from a country" layer starts from
  map_ties_kind: string; // ... and what it draws: fighting, allies, rivals, buys, sells, bases, missiles
  map_tour: boolean; // the main map offers a tour of today's stories and the wars
  map_style_default: "light" | "deep" | "signal"; // the style new map panels open with (lib/mapStyle)
  history_map_groups: string; // what the World-in-year maps mark: war, built, belief, city, disaster (comma list)
  history_map_window: number; // ... from this many years either side
  history_map_labels: number; // ... names written on the best-known this many
  history_map_rulers: boolean; // rulers of the biggest states under the map
  history_map_rulers_most: number;
  history_map_places: boolean; // World-in-year maps show castles, forts, palaces, pā and historic places standing that year
  history_map_nations: boolean; // World-in-year maps show the typed-in North American nations (first_peoples.yaml)
  first_peoples_fetch: boolean; // refresh reads US land cessions, D-PLACE peoples, US reservations and Canada's reserves
  native_land_fetch: boolean; // refresh reads Native Land Digital territories, languages and treaties (needs NATIVE_LAND_API_KEY)
  history_map_undated: boolean; // ... and also those with no known building year, drawn faint (off: left out of past years)
  historic_places_fetch: boolean; // refresh fetches castles, forts, palaces, pā and the NZ Heritage List (Wikidata, monthly)
  historic_sites_fetch: boolean; // refresh reads their outlines and visiting details from OpenStreetMap (Overpass)
  historic_min_links: number; // castles and palaces outside NZ shown: those with articles in this many Wikipedias
  historic_photos: boolean; // a historic place's card fetches its dated photos from Wikimedia Commons
  peoples_fetch: boolean; // refresh reads where peoples and cultures lived (historical-basemaps)
  roman_roads_fetch: boolean; // refresh reads the Roman roads (Itiner-e)
  history_map_peoples: boolean; // history maps show peoples and cultures where no state's borders are recorded
  history_map_voyages: boolean; // the Old trade routes layer also draws the great voyages near their years
  seshat_military_fetch: boolean; // refresh reads which states had which weapons (Seshat)
  history_map_weapons: boolean; // the World map by year opens coloured by each state's weapons
  history_keep_today: boolean; // the Map's history mode (Then) keeps today's layers on
  history_here: boolean; // the Map's history mode shows the History here card
  history_here_tab: string; // ... opened at this tab
  ohm_states_fetch: boolean; // refresh reads OpenHistoricalMap's list of countries and empires with exact dates
  history_ohm: boolean; // history maps draw OpenHistoricalMap's border lines for the year (online tiles)
  history_ohm_inner: "zoom" | "always" | "off"; // ... and the provinces inside countries
  history_ohm_date: "month" | "july"; // ... at the month bar's month when it shows, else 1 July
  history_ohm_where: "both" | "then"; // ... on Then mode and World in year, or Then mode only
  history_border_source: "both" | "cliopatria" | "ohm"; // history maps' borders
  pack_nz: boolean; // refresh fetches the New Zealand pack
  ai_enabled: boolean; // Ask AI buttons, AI notes page, highlight menu's Ask AI
  ollama_url: string;
  ai_model: string; // "" = the first model installed
  ai_model_compare: string; // "" = no side-by-side model
  ai_compare_default: boolean; // side by side from the start
  ai_temperature: number;
  ai_context_tokens: number;
  ai_context_default: string; // context parts ticked by default: data,description,events,highlight
  ai_search_engine: "brave" | "searxng" | "off";
  searxng_url: string;
  ai_search_results: number;
  ai_search_default: boolean; // Search the web ticked when the box opens
  ai_research_quotes: boolean; // studies from the reading list go with each question, to quote as [R1]
  ai_steps: boolean; // steps in the app under each answer (Do it / Undo)
  ai_gpu_pause: boolean; // another program (such as Forge) can pause the local AI with a file (docs/gpu-pause.md)
  ai_gpu_pause_slim: boolean; // while paused, use less memory too (helper stopped, fewer readers, kept answers let go)
  api_readers_paused: number; // readers left running while paused with ai_gpu_pause_slim on
  brave_daily_limit: number; // 0 = no limit
  ai_forecast_runs: number;
  ai_forecast_rounds: number;
  ai_forecast_web: boolean;
  ai_forecast_brave_daily: number;
  ai_forecast_sees_others: boolean;
  brave_monthly_limit: number; // 0 = no limit
  brave_free_monthly: number;
  brave_price_per_1000: number;
  highlight_menu: boolean; // selecting text shows Ask AI / Save highlight
  start_page: "briefing_after_refresh" | "briefing" | "map" | "board"; // what the app opens on
  briefing_days: number; // the Briefing's Happening lane looks back this far
  briefing_blocks_hidden: string; // Briefing blocks left off its front page
  briefing_lines: number; // lines in each block there
  briefing_since_visit: boolean; // the Briefing opens on Since last visit
  on_this_day: boolean; // the Briefing's On this day card
  map_hexagons: "auto" | "on" | "off"; // crowded dot layers as hexagon counts
  map_hex_layers: Record<string, "auto" | "on" | "off">; // one layer's own choice, over map_hexagons
  map_hex_number: Record<string, "count" | "size">; // what a layer's hexagons show: how many dots, or its figure added up
  map_hex_px: number; // hexagon size on screen
  map_hex_from: number; // Automatic: hexagons above this many dots in view
  map_3d_buildings: boolean; // with 3D on, buildings stand up when zoomed in (online base map)
  air_change_hours: number; // How far by air: hours added for each change of plane
  start_board: string; // start_page "board": which board
  records_scope: "key" | "all"; // the Records board starts on key countries or every country
  chart_lines: boolean; // a plain-English line under each chart
  chart_notes: boolean; // your notes as marks on charts
  github_checks: boolean; // the morning note says when GitHub's checks failed on the newest code
  screen_seconds: number; // screen mode: seconds per panel
  map_open_layers: string; // layer letters the opening map turns on
  map_window: "7d" | "30d" | "90d" | "1y"; // time window for timed map layers
  map_remember: "always" | "visit" | "off"; // the Map link opens the map as it was left
  map_layer_sets: Record<string, string>; // your own quick sets: name -> layer letters
  map_layer_opacity: Record<string, number>; // how solid each picture layer is: layer letter -> 0-1 (Spotting shares 8 and 9)
  news_watch_words: string; // comma-separated words that put a news item on the map
  news_watch_headline: boolean; // a watch word counts only in the headline
  news_watch_outlets: number; // outlets needed before a reported item shows on the map
  news_previews: boolean; // opening a news item on the map reads its article's page once for a picture and summary
  newsdesk_on: boolean; // Briefing Top stories and country In the news from Newsdesk, the separate news app
  newsdesk_url: string; // Newsdesk's address (its summary file is read when it does not answer)
  newsdesk_folder: string; // blank: a Newsdesk folder beside the worldmodel folder
  newsdesk_week: boolean; // Briefing > Week shows Newsdesk's weekly report
  newsdesk_forecasts: boolean; // Predictions lists and scores Newsdesk's storyline chances
  newsdesk_war_updates: boolean; // Wars and the Fighting map layer show Newsdesk's war updates (unchecked Telegram posts)
  newsdesk_highlights: boolean; // Briefing "From the news desk", country pages and the Under-covered map layer: Newsdesk's Worth a look
  newsdesk_upcoming: boolean; // Outlook release calendar, Briefing and country pages: Newsdesk's Coming up and alerts
  world_dataverse_fetch: boolean; // refresh downloads WORLD Policy's files from Harvard Dataverse
  world_dataverse_name: string;
  world_dataverse_email: string;
  world_dataverse_institution: string;
  world_dataverse_position: string;
  world_dataverse_purpose: string;
  world_dataverse_datasets: string;
  flags_on: boolean; // small flags beside country names
};

// Text sources about a country: the CIA Factbook (an edition per year, 1990-2025) and Wikidata facts.
export type TextField = { field: string; field_key: string; content: string };
export type Texts = {
  entity_id: string; source_id: string; editions: (number | null)[]; edition: number | null; vintage: string | null;
  sections: { section: string; fields: TextField[] }[];
};

export type WikiImage = {
  role: "photo" | "flag" | "map"; file: string; src: string | null; width: number | null; height: number | null;
  artist: string | null; licence: string | null; licence_url: string | null; page_url: string | null;
};
export type WikiBudget = { day: string; used: number; limit: number; background_limit: number };
export type Wikipedia = {
  status: "ok" | "stale" | "none" | "off"; message: string | null; budget: WikiBudget;
  page: {
    entity_id: string; title: string; url: string | null; description: string | null; extract: string;
    images: WikiImage[]; wikidata_item: string | null; fetched_at: string; licence: string;
  } | null;
};

// The Long history page (years are whole numbers, negative for BC).
export type LongPower = {
  id: string; name: string; era: "then" | "now" | "dynasty"; group: string | null; entity: string | null; colour: string | null;
  wikipedia: string | null; has_borders: boolean; from?: number; to?: number; peak_km2?: number; peak_year?: number;
};
export type LongSeriesMeta = { name: string; unit: string; from: string; source: string; note?: string };
export type LongFactorMeta = { id: string; name: string; how: string; series?: string[]; periods?: string };
export type LongOverview = {
  counts: { polities: number; long_series: number; history_events: number; history_rulers?: number };
  powers: LongPower[]; dynasties: string[]; regions: { id: string; name: string }[];
  pacific: { id: string; name: string; note: string }; series: Record<string, LongSeriesMeta>;
  factors: LongFactorMeta[]; stages: { n: number; name: string; about: string }[]; event_kinds: Record<string, string>;
  voyages: { id: string; name: string; who: string; power: string | null; from: number; to: number }[];
};
export type LongSize = { id: string; name: string; colour: string | null; group: string | null; points: [number, number | null][] };
export type LongFrame = { key: string; name: string; from: number; to: number; area_km2: number };
export type LongEvent = {
  event_id: string; kind: string; title: string; year: number; end_year: number | null; month: number | null; day: number | null;
  lat: number | null; lon: number | null; place: string | null; entity_id: string | null; region: string | null;
  deaths: number | null; size: number | null; size_unit: string | null; links: number | null; url: string | null;
  source_id: string; when: string; about?: boolean; note?: string | null;
};
export type LongRuler = { name: string; post: string | null; from: number; to: number | null; when: string; url: string | null; links: number | null };
// History here: the main map's history mode for the area in view and one year (/long/here).
export type HerePlace = { id: string; name: string; kind: string; kind_word: string; built: number | null; ruin_then: boolean;
  links: number | null; lon: number; lat: number; img: string | null; wiki: string | null; nz: string | null; voyage: string | null;
  site: string | null; today?: string; visit?: { label: string; tone: "ok" | "partly" | "no" | "unknown"; details: [string, string][] } };
export type HereWeapon = { id: string; name: string; year: number; here: number | null; what: string | null; wiki: string | null; place: string | null };
export type LongHere = {
  year: number; window: number; box: number[]; region: string; wide: boolean;
  era: { from: number; to: number; name: string }; eras: { from: number; to: number; name: string }[];
  states: { name: string; area_km2: number; parts: number; hue: number; from: number | null; to: number | null; age: number | null;
    ruler: { name: string; post: string | null; when: string; url: string | null } | null;
    weapons: { level: number; name: string; estimated: boolean; from: string } | null; power: string | null }[];
  states_total: number;
  weapons: { levels: { level: number; name: string; note: string | null; states: number }[];
    estimate: { level: number; name: string; note: string | null } | null; newest: HereWeapon[]; next: HereWeapon[];
    battles: { id: string; name: string; year: number; lat: number; lon: number; weapons: string[]; what: string | null; wiki: string | null }[] };
  places: { loaded: boolean; standing?: number; ruins?: number; kinds?: Record<string, number>;
    centuries?: { from: number; standing: number; ruins: number }[]; best?: HerePlace[]; visit?: HerePlace[]; visit_total?: number; undated?: number };
  countries: { entity_id: string; name: string; population: number | null }[];
  people: { series: { entity_id: string; name: string; population: number | null; gdp_per_capita: number | null;
    points: [number, number][]; gdp_points: [number, number][] }[]; total: number | null };
  faith: { shares: { id: string; name: string; share: number }[] | null; used: { years: number[]; sources: string[]; countries: number } | null;
    begun: { title: string; kind: string; year: number; when: string; url: string | null }[]; from: number };
  events: { event_id: string; kind: string; title: string; year: number; when: string; lat: number | null; lon: number | null;
    place: string | null; url: string | null; links: number | null; deaths: number | null }[];
  more: { episodes: { id: string; title: string; start: number; end: number }[];
    voyages: { id: string; name: string; who: string | null; from: number; to: number }[];
    inventions: { id: string; name: string; year: number; place: string | null; wiki: string | null }[];
    aotearoa: { intro: string; links: { label: string; href: string }[]; events: { year: number; title: string; what?: string; wiki?: string }[] } | null };
  land?: HereLand; // first peoples' land in view (absent from older APIs)
};
export type HereLand = { loaded: boolean; nations: { id: string; name: string; from: number; to: number; note: string | null; wiki: string | null;
    family: string; food: string }[];
  in_view?: number; signed?: number; km2?: number; km2_all?: number; first?: number | null; last?: number | null;
  decades?: { decade: number; km2: number }[];
  latest?: { id: string; name: string; year: number; date: string | null; tribes: string | null; states: string | null; km2: number; treaty: string | null }[] };
// First peoples of North America (/first-peoples): the typed-in lists and the US land handed over by decade.
export type FirstPeoples = {
  families: Record<string, { name: string; color: string }>;
  nations: { id: string; name: string; from: number; to: number; lat: number; lon: number; radius_km: number; family: string; food: string;
    wiki: string | null; note: string | null }[];
  events: { id: string; kind: string; title: string; year: number; end_year: number; lat: number; lon: number; place: string | null;
    deaths: number | null; wiki: string | null }[];
  population: { estimates: { year: number; low: number; high: number; note: string; wiki?: string }[];
    census: { year: number; alone: number; any?: number }[]; source: string };
  shares: { entity: string; people: string; year: number; count: number; any?: number; total: number; url: string; share: number; share_any?: number }[];
  decades: { decade: number; n: number; km2: number }[]; cessions: number; cession_km2: number; loaded: Record<string, number>;
};
export type LongStateRulers = { state: string; area_km2: number; hue: number; rulers: LongRuler[] };
export type LongVoyage = { id: string; name: string; who: string; power: string | null; wikipedia: string;
  stops: { year: number; place: string; lat: number; lon: number }[] };
export type LongPowerCard = {
  id: string; name: string; era: string; group: string | null; entity: string | null; colour: string | null; wikipedia: string | null;
  frames: LongFrame[]; bbox: [number, number, number, number] | null; from: number | null; to: number | null;
  peak: LongFrame | null; events: LongEvent[]; voyages: LongVoyage[]; sizes: [number, number | null][]; rulers?: LongRuler[];
};
export type GeoFeature = { type: "Feature"; geometry: GeoJSON.Geometry; properties: Record<string, unknown> };
export type GeoCollection = { type: "FeatureCollection"; features: GeoFeature[]; year?: number };
export type LongRuled = { step: number; regions: { id: string; name: string; note?: string | null;
  segments: { name: string; from: number; to: number; area_km2: number; hue: number; china: boolean }[] }[] };
export type LongLine = { entity: string; entity_name: string; series: string; name: string; unit: string; source: string;
  note: string | null; points: [number, number][] };
export type LongRegionPop = { id: string; name: string; points: [number, number][]; countries: number };
export type LongFactors = {
  countries: string[]; years: number[]; note: string | null;
  factors: { id: string; name: string; how: string; lines: { entity: string; name: string; points: [number, number][] }[] }[];
  index: { entity: string; name: string; points: [number, number][] }[];
};
export type LongThenNow = { measure: string; name: string; note: string | null;
  lines: { id: string; name: string; colour: string | null; points: [number, number | null][]; peak: [number, number] | null }[] };
export type LongCycle = { stages: { n: number; name: string; about: string }[];
  countries: { entity: string; name: string; stage: number | null; reasons: string[]; order_began: number | null;
    figures: Record<string, { value: number; year: number; avg5: number }> }[] };
export type LongCountry = { entity_id: string; name: string; series: LongLine[]; capital: { name: string; lat: number; lon: number } | null;
  ruled: { name: string; part: string; from: number; to: number; hue: number }[]; events: LongEvent[] };

export type HistoryKind = "page" | "view" | "indicator" | "pin" | "fetch" | "ai" | "highlight";
export type HistoryEntry = {
  id: string; at: string; kind: HistoryKind; title: string; url?: string; entity?: string; indicator?: string;
  detail?: string; star: boolean; note: string;
};

export type Popup = {
  entity: string; name: string; type: string; indicator: string; year: number;
  value: number | null; status: string | null; rank: number | null; of: number;
  change10: { from_year: number; value: number } | null;
  region: { entity_id: string; name: string } | null;
  series: { entity: [number, number, string][]; region: [number, number, string][]; world: [number, number, string][] };
};

// The countries behind a by-country indicator: where a country's migrants come from (in) or live (out).
export type Partners = {
  indicator: string; entity: string; direction: "in" | "out"; year: number | null; years: number[]; total: number | null;
  rows: { entity_id: string; name: string; value: number; source_id: string }[];
};

export type MapRange = { indicator: string; years: number[]; last_estimate_year: number | null; rows: Record<string, (number | null)[]> };

export type StorageLevel = "ok" | "warn" | "critical" | "full";
export type Storage = {
  home: string; total: number; level: StorageLevel; warn_at: number; critical_at: number; freeable: number;
  categories: { key: string; label: string; bytes: number }[];
  limits: { key: string; label: string; used: number; limit: number; level: StorageLevel; free?: number; free_warn?: number }[];
};

// Saved data close to the age (or count) its Settings keep it for (/storage/expiring).
export type Expiring = {
  key: string; label: string; setting: string; keep: number; unit: "days" | "backups"; oldest: string;
  deletes_from: string | null; days_left: number; href: string; what: string; due: boolean; ok: boolean;
};

export type RefreshSource = {
  source_id: string; status?: "new" | "unchanged" | "skipped" | "waiting" | "error"; vintage?: string; seconds?: number;
  download_bytes?: number; rows?: number; added?: number; changed?: number; removed?: number; error?: string; note?: string;
};
export type RefreshRun = {
  build_id: string | null; kind: "refresh" | "build" | "load"; status: "ok" | "failed"; started_at: string; finished_at: string | null;
  checks?: Record<"pass" | "warn" | "fail" | "skip", number>; sources: RefreshSource[];
  disk: Record<string, number> | null; backfilled?: boolean; error?: string;
};

// One distinct failure from the refresh log (worldmodel_contract.local.problems).
export type Problem = {
  key: string; kind: "check" | "fetch" | "build" | "warning"; title: string; explain: string; todo: string; summary: string;
  examples: string[]; times: number; in_a_row: number; first_seen: string; last_seen: string; open: boolean;
  fixed_at: string | null; build_id: string | null; check_id?: string; source_id?: string; source_name?: string; shrink?: boolean;
};

// Dated events and episodes (/events), and the around-the-event view (/around).
export type EventRow = {
  event_id: string; entity_id: string; entity_name: string | null; source_id: string; kind: string; subkind: string | null;
  title: string; start_date: string; end_date: string | null; precision: "day" | "month" | "year"; size: number | null;
  size_unit: string | null; deaths: number | null; affected: number | null; damage_usd: number | null; place: string | null;
  url: string | null; detail: string | null; color?: string | null; milestone_id?: string;
};
export type EventKind = { kind: string; n: number; sources: string[]; first: string; last: string; subkinds: { subkind: string; n: number }[] };
export type Milestone = { id: string; entity_id: string; title: string; start_date: string; end_date: string | null;
  subkind: string | null; note: string; url: string | null };
export type EventQuery = { entities?: string[]; members?: boolean; kinds?: string[]; sources?: string[]; start?: string;
  end?: string; min_size?: number; q?: string; limit?: number };
export type Around = {
  indicator: { indicator_id: string; name: string; unit: string }; mode: "value" | "index"; compare: string; offsets: number[];
  events: { event_id: string; entity_id: string; entity_name: string | null; title: string; kind: string; subkind: string | null;
    year: number; start_date: string; values: (number | null)[]; compare: (number | null)[] | null; compare_id?: string | null; diff: (number | null)[] | null }[];
  mean: (number | null)[]; mean_compare: (number | null)[] | null; mean_diff: (number | null)[] | null; n: number; note: string;
};

// The world beyond borders: UN voting, CrisisWatch, and places beyond any one country.
export type Voting = {
  entity: string; name: string; lines: { id: string; name: string; points: [number, number][] }[];
  ideal: [number, number][]; closest: { entity_id: string; name: string; value: number }[];
  furthest: { entity_id: string; name: string; value: number }[]; closest_year: number | null; council: EventRow[];
};
export type CrisisWatchMonth = {
  months: string[]; month: string | null;
  rows: { entity_id: string; name: string; subkind: string; title: string; detail: string | null; place: string | null; url: string | null; score: number }[];
};
// Newsdesk (the separate news app): stories from its summary package.
export type NewsdeskStory = { id: number; title: string; started_at: string | null; first_seen: string | null; last_seen: string | null;
  articles: number | null; outlets: number | null; languages: number | null; score: number | null;
  leaning: { lean?: Record<string, number>; est?: Record<string, number> } | null; themes: string[] | null; countries: string[] | null; entities: string[] | null;
  market_moving: boolean | null; outlet_names: string[] | null; link: string | null };
export type NewsdeskStories = { ok: boolean; off?: boolean; error: string | null; made_at: string | null; home: string | null;
  entity?: string; stories: NewsdeskStory[] };
// The main map's Newsdesk layer: each story with what happened (up to 3 events) and where it is drawn.
export type NewsdeskEvent = { what: string | null; place: string | null; day: string | null; kind: string | null; countries: string[] | null; reports: number | null };
export type NewsdeskMapStory = NewsdeskStory & { events: NewsdeskEvent[];
  at: { name: string | null; lat: number | null; lon: number | null; how: "town" | "city" | "country"; country: string | null; said: string | null } | null };
export type NewsdeskMap = { ok: boolean; off?: boolean; error: string | null; made_at: string | null; home: string | null;
  stories: NewsdeskMapStory[]; countries: Record<string, string[]> };
// Newsdesk's war updates: posts of the last 24 hours from public Telegram channels, in English where translated,
// tagged by country and kind. Unchecked posts. With placed, where each is drawn (a big city it names, else its country).
export type WarUpdateKind = "escalation" | "calming" | "development";
export type NewsdeskUpdate = { id: number; at: string | null; channel: string | null; text: string | null; original: string | null;
  language: string | null; countries: string[]; kind: WarUpdateKind; url: string | null;
  where?: { name: string | null; lat: number | null; lon: number | null; how: "town" | "city" | "country"; country: string | null; said: string | null } };
export type NewsdeskUpdates = { ok: boolean; off?: boolean; error: string | null; made_at: string | null; home: string | null;
  countries?: string[]; updates: NewsdeskUpdate[] };
// Newsdesk's Worth a look (its analysis pages' best finds) and the news share against the harm share by country.
export type NewsdeskHighlight = { kind: "signs" | "blind" | "campaign" | "link" | "under" | "first"; name: string; what: string; link: string | null; countries: string[] };
export type NewsdeskHighlights = { ok: boolean; off?: boolean; error: string | null; made_at: string | null; home: string | null;
  from: string | null; to: string | null; items: NewsdeskHighlight[];
  under_covered: { country: string; ratio: number; harm: number | null; news: number | null }[] };
// Newsdesk's Coming up (named in the news, next 30 days) and alerts on its watched storylines (last 3 days).
export type NewsdeskComingItem = { day: string; day_to: string; what: string; kind: "scheduled" | "deadline" | "expiry" | "threat" | "prediction";
  approx: boolean; by: string | null; outlets: number | null; countries: string[]; link: string | null };
export type NewsdeskComing = { ok: boolean; off?: boolean; error: string | null; made_at: string | null; home: string | null;
  items: NewsdeskComingItem[]; alerts: { kind: "jump" | "worse" | "due"; title: string; what: string; at: string | null; link: string | null }[] };
// A country's people and organisations most named in Newsdesk's last 7 days (matched on Wikidata there).
export type NewsdeskPeople = { ok: boolean; off?: boolean; error: string | null; home: string | null;
  people: { id: string; kind: string; name: string; who: string | null; articles: number | null; link: string | null }[] };
// Travel advisories from four governments on one 1-4 scale (0: no level given).
export type AdvisoryRow = { level: number; words: string | null; parts: boolean | null; updated: string | null; url: string | null };
export type AdvisoryRegister = { id: "nz" | "au" | "gb" | "us"; name: string; short: string; url: string; read: string | null; count: number; error: string | null };
export type AdvisoryChange = { date: string; register: string; entity: string; from: number | null; to: number; words: string | null; url: string | null };
export type AdvisoryWorld = { on: boolean; updating: boolean; registers: AdvisoryRegister[]; levels: Record<string, string>;
  countries: Record<string, Partial<Record<"nz" | "au" | "gb" | "us", AdvisoryRow>> & { strictest?: { level: number; by: string[] } | null }> };
export type AdvisoryCountry = { entity: string; updating: boolean; registers: AdvisoryRegister[]; levels: Record<string, string>;
  rows: AdvisoryWorld["countries"][string]; changes: AdvisoryChange[] };
export type EmergencyOutcome = { kind: "planned" | "returned" | "diverted" | "landed" | "landed_unlisted" | "flying" | "lost" | "unknown";
  label: string; basis: "estimated" | "record"; how?: string | null; also?: string | null; record?: string | null; cleared?: string | null;
  planned?: { from: string | null; to: string | null } | null; after_min?: number | null };
export type PlaneEmergency = { at: number; id: string; code: string; what: string; callsign: string | null; airline: string | null;
  airline_code?: string | null; model: string | null; type?: string | null; reg: string | null; country: string | null; altitude_m: number | null;
  lon: number; lat: number; source: string; sources?: string[]; last?: number | null; hits?: number | null; cleared?: number | null;
  check?: { state: "confirmed" | "repeated" | "contradicted" | "once"; label: string; note: string | null };
  over?: { iso3: string | null; name: string };
  outcome?: EmergencyOutcome;
  report?: { title: string; url: string; kind: string; source: string; match: "likely" | "possible"; how: string } | null;
  links?: { label: string; href: string }[] };
export type BeyondOther = { entity_id: string; short_name: string; name: string; type: "organisation" | "bloc" | "alliance" | "armed_group";
  description: string | null; valid_from: string | null; valid_to: string | null; sanctions_on: number; first_year: number | null;
  most_imposed: number | null; events: number };
export type Zone = {
  entity_id: string; short_name: string; name: string; description: string | null; indicators: string[]; by_country: string[];
  layers: string[]; treaties: { treaty: string; joined: number; signed_only: number; title: string | null }[];
};

// Laws and rules as values by year.
// The relationship scan (run after each refresh): pairs of figures worth a look.
export type RelationLabel = "together" | "first" | "holds";
export type RelationScan = { build_id: string; finished_at: string; seconds: number; partial: boolean; stale: boolean;
  indicators: number; pairs_possible: number; pairs_tested: number; pairs_thin: number; pairs_kept: number;
  pairs_new?: number; pairs_reused?: number; // pairs tested this time / kept from the scan before
  label_counts: Record<RelationLabel, number>; events_tested: number; events_kept: number;
  settings: Record<string, number | string>; domains: string[]; labels: Record<RelationLabel, string>;
  groups: Record<string, string>; event_kinds: string[] };
export type RelationPair = { x: string; y: string; x_name: string; y_name: string; x_domain: string; y_domain: string;
  x_unit: string; y_unit: string; labels: RelationLabel[]; score: number; n_obs: number; n_countries: number;
  year_from: number; year_to: number; r: number; r_two_way: number; q_together: number; beta: number | null;
  slope: number | null; q_holds: number | null; control_used: boolean; first: "x" | "y" | "both" | null; best_lag: number | null;
  q_x_first: number; q_y_first: number; countries_x_first: number | null; countries_y_first: number | null;
  countries_tested: number | null; lags: (number | null)[]; groups: Record<string, [number, number, number]>;
  in_drivers: boolean; near_same: boolean; same_source: boolean; note: string; saved_driver?: boolean; flipped?: boolean;
  built_from?: string | null };
export type BuiltFilter = "last" | "hide" | "only" | "mixed";
export type RelationList = { scan: RelationScan | null; total: number; rows: RelationPair[] };
export type RelationDetail = { pair: RelationPair | null; x: string; y: string; kind_x: string; kind_y: string;
  points: [string, number, number, number][]; names: Record<string, string> };
export type EventLink = { kind: string; indicator_id: string; name: string; domain: string; n_events: number; h: number[];
  effect: (number | null)[]; se: (number | null)[]; n: number[]; effect_3: number; p: number; q: number;
  significant: boolean; built_in: boolean; diverging_before: boolean; pre_trend: number | null; unit: string };
export type Driver = { id: string; driver: string; target: string; slope: number; lag: number; driver_name: string;
  target_name: string; driver_unit: string; target_unit: string; target_kind: "pct" | "diff"; added_at: string };
export type ApiKey = { source: string; name: string; signup: string | null; how: string | null; unlocks: string | null;
  limits: string | null; status: string; active: boolean; env: { name: string; set: boolean }[] };

export type LawRule = { indicator_id: string; name: string; description: string; unit: string; decimals: number; domain: string;
  countries: number; first: number; last: number };
export type LawMap = { indicator: { indicator_id: string; name: string; description: string; unit: string; decimals: number };
  years: number[]; year: number | null; rows: { entity_id: string; name: string; value: number; since: number | null }[] };
export type EntityLaws = { entity: string; rules: { indicator_id: string; name: string; unit: string; decimals: number; year: number;
  value: number; source_id: string; since: number | null; changed: boolean }[]; changes: EventRow[] };

export type WhatIfLevers = { tfr: number; e0: number; mig: number; extra: number; phase: number; hold: number }; // hold: 1 = fertility stays as in the base year
export type WhatIfSide = { male: number[]; female: number[] };
export type WhatIfSummary = { total: number; share_0_14: number; share_65_plus: number; old_age_dependency: number | null; median_age: number | null };
export type WhatIf = {
  entity: string; name: string; type: string; base_year: number; years: number[]; groups: string[];
  baseline: number[]; scenario: number[];
  births: { baseline: number[]; scenario: number[] }; deaths: { baseline: number[]; scenario: number[] };
  pyramids: Record<string, { baseline: WhatIfSide; scenario: WhatIfSide }>;
  inputs: Record<"tfr" | "e0" | "net_migration", { baseline: number[]; scenario: number[] }>;
  held: Record<string, number>;
  raw_error: { worst_total_pct: number | null; by_year: Record<string, { total_pct: number; worst_group_pct?: number }> };
  summary: ({ year: number } & Record<"baseline" | "scenario", WhatIfSummary>)[];
  ranges: Record<string, (number | null)[]>;
  levers: WhatIfLevers;
};
export type ForecastErrors = { n: number; bias: number | null; mae: number | null; rmse: number | null };
export type TrackRecord = {
  indicator: string; entity: string | null; name: string | null; releases: string[]; outcomes_from: string | null;
  sources: string[];
  source: string; source_name: string; seasons: string[];
  stats: ({ season: string; horizon: number } & ForecastErrors)[];
  paths?: { release: string; points: [number, number][] }[];
  actual?: [number, number][];
  years?: ({ year: number } & ForecastErrors)[];
  countries?: ({ entity_id: string; name: string } & ForecastErrors)[];
};

export type ForecastPoint = { year: number; mean: number; lo80: number; hi80: number; lo95: number; hi95: number };
export type Forecast = {
  indicator: string; entity: string; unit: string; decimals: number; source: string;
  model: string; model_name: string; transform: "log" | "none"; history_start: number; history_end: number; last_value: number;
  models: { id: string; name: string; mae: number | null; n: number }[]; backtest_origins: number; backtest_depth: number;
  points: ForecastPoint[];
  backtest: { origin: number; year: number; forecast: number; actual: number }[];
  official: { source_id: string; name: string; release: string; points: [number, number][] }[];
};
export type Forecaster = {
  source_id: string; name: string; releases: number | null;
  this_year: ForecastErrors; this_year_common: ForecastErrors; this_year_common_years: number;
  next_year: ForecastErrors; next_year_common: ForecastErrors; next_year_common_years: number;
};

export type Topic = { id: string; name: string; intro: string; map: string; indicators: string[]; missing: string[] };
export type RankingRow = { entity_id: string; name: string; value: number; status: string; source_id: string; continent?: string | null;
  ten_years_before: number | null; rank: number };
export type Ranking = { indicator: string; year: number | null; rows: RankingRow[]; world: RankingRow | null };
export type ChangeRow = { entity_id: string; name: string; type: string; from: number; to: number; change: number;
  pct: number | null; projected: boolean; source_id: string; continent?: string | null; from_period?: string; to_period?: string };
export type IndicatorChange = { indicator: string; start: number | null; end: number | null; last_estimate_year: number | null;
  last_year: number | null; rows: ChangeRow[]; groups: ChangeRow[]; world: ChangeRow | null; growing: number; shrinking: number;
  freq?: string; years?: number[]; suggest?: { start: number; end: number; countries: number } | null };

export type SourceRef = { source_id: string; name: string };
export type ComparedIndicator = {
  indicator_id: string; name: string; unit: string; domain: string; countries: number; differing: number; sources: SourceRef[];
};
export type SourceComparison = {
  indicator: string; entity: string; name: string;
  sources: (SourceRef & { rank: number; points: [number, number, string][] })[];
  differences: { year: number; source_b: string; value_a: number; value_b: number; diff: number; rel: number | null; flagged: boolean }[];
};
export type Divergence = {
  indicator_id: string; indicator_name: string; unit: string; decimals: number; entity_id: string; entity_name: string; year: number;
  source_a: string; source_a_name: string; value_a: number; source_b: string; source_b_name: string; value_b: number;
  diff: number; rel: number | null; flagged: boolean;
};

// Local AI (Ollama) and web search; see app/api/worldmodel_api/ai.py.
export type AIModel = { name: string; size: number | null; parameters: string | null; family: string | null; quantization: string | null;
  vision?: boolean }; // can take pictures
export type SearchUsage = {
  engine: string; today: number; month: number; daily_limit: number | null; monthly_limit: number | null;
  free_monthly: number; price_per_1000: number; estimated_cost_usd: number; by_day: Record<string, number>;
};
export type AIStatus = {
  enabled: boolean; ollama: { url: string; ok: boolean; error: string | null; version: string | null };
  models: AIModel[]; default_model: string | null; compare_model: string | null;
  search: { engine: string; ready: boolean; why: string | null; brave_key: boolean; usage: SearchUsage };
  gpu?: GpuStatus;
};
/** Another program (such as Forge) pausing the local AI: GET /gpu (docs/gpu-pause.md). */
export type GpuStatus = {
  paused: boolean; by: string | null; reason: string | null; until: string | null; words: string | null;
  expired: boolean; ignored: boolean; folder: string; pause_file: string; state_file: string;
  state: { busy: boolean; model: string | null; models: string[]; calls: number; ts: string; memorySlim?: boolean };
  memory?: { slim: boolean; on: boolean; since: number | null;
    last: { before: number | null; after: number | null; helper_stopped: boolean; layers_dropped: number } | null };
};
export type WebResult = { title: string; url: string; snippet: string };
export type WebSearch = { query: string; results: WebResult[]; engine?: string; usage?: SearchUsage };
export type ContextPart = { label: string; text: string };
export type AIStats = {
  prompt_tokens: number | null; answer_tokens: number | null; tokens_per_s: number | null; first_token_s: number | null;
  load_s: number | null; total_s: number | null; error?: string;
};
export type AIAnswer = {
  id: string; created_at: string; question: string; context: ContextPart[]; model: string; temperature: number;
  web: WebSearch | null; answer: string; stats: AIStats; title: string; page: string; entity: string | null;
  indicator: string | null; group: string | null; rating: -1 | 0 | 1; tags: string[]; note: string;
  picture?: string; // "sent", or why the chart picture was not sent
  research?: { ref: string; id: string; who: string; year: number; title: string; url: string | null; finding: string;
    numbers?: string | null; claim: string; says: string }[]; // studies from the reading list given to the model
  steps?: { kind: string; label: string; href: string }[]; // steps in the app the answer points to
};
export type AIUsage = {
  models: { model: string; questions: number; prompt_tokens: number; answer_tokens: number; tokens_per_s: number | null;
    first_token_s: number | null; thumbs_up: number; thumbs_down: number; with_web: number }[];
  questions_by_day: Record<string, number>; search: SearchUsage;
};
export type AskEvent =
  | { type: "start"; id: string; model: string }
  | { type: "thinking" }
  | { type: "token"; text: string }
  | { type: "done"; answer: AIAnswer }
  | { type: "error"; message: string; id?: string };

// Highlights: things kept, see app/api/worldmodel_api/highlights.py.
export type HighlightKind = "text" | "chart" | "table" | "answer";
export type HighlightTable = { columns: string[]; rows: (string | number | null)[][]; unit?: string | null };
export type Highlight = {
  id: string; kind: HighlightKind; created_at: string; updated_at: string | null; title: string; text: string;
  page_url: string; page_title: string; entities: string[]; indicator: string | null; query: string | null;
  table: HighlightTable | null; answer_id: string | null; question: string | null; model: string | null;
  sources: string | null; tags: string[]; note: string; picture: boolean;
};
export type NewHighlight = Partial<Omit<Highlight, "id" | "created_at" | "updated_at" | "picture">> & { kind: HighlightKind; picture?: string };

// Streams one answer: calls onEvent for each line the API sends.
export async function askStream(body: Record<string, unknown>, onEvent: (e: AskEvent) => void, signal?: AbortSignal): Promise<void> {
  const res = await fetch("/api/v1/ai/ask", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });
  if (!res.ok || !res.body) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch {}
    onEvent({ type: "error", message: detail });
    return;
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let nl: number;
    while ((nl = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, nl).trim();
      buf = buf.slice(nl + 1);
      if (line) onEvent(JSON.parse(line) as AskEvent);
    }
  }
  if (buf.trim()) onEvent(JSON.parse(buf) as AskEvent);
}

export interface BuildRow {
  build_id: string; file: string; made: string | null; status: "live" | "kept" | "failed";
  seconds: number | null; steps: Record<string, number> | null; dbt_slowest: [string, number][];
  schema_version: string | null; usable: boolean; why_not: string | null; size: number; report: string | null;
}
export interface BuildList {
  live: string | null; newest: string | null; went_back: boolean; builds: BuildRow[];
  history: { build_id: string; made: string | null; seconds: number; steps: Record<string, number>; status: string }[];
}

export interface MemoryGroup { group: string; peak: number; seconds: number }
export interface MemoryStage {
  name: string; group: string; at: number; seconds: number; peak: number; peak_db: number | null;
  low_free: number | null; with?: string[]; running?: boolean;
}
export interface MemoryRun {
  file: string; kind: string; label: string; started_at: string; finished_at: string | null;
  state: "finished" | "failed" | "stopped" | "running" | "stopped partway"; seconds: number; peak: number;
  peak_stage: string | null; peak_db: number | null; commit_peak: number | null; start_bytes: number | null;
  pc_total: number | null; low_free: number | null; low_free_stage: string | null; short: boolean;
  stage_now: string | null; db_limit: string | null; db_threads: number | null; groups: MemoryGroup[];
  usual?: number | null; over?: boolean;
  // one run in full (/memory-runs/{file}, and "newest")
  stages?: MemoryStage[];
  models?: { name: string; at: number; seconds: number; peak: number; peak_db: number | null; alongside: number; running?: boolean }[];
  points?: [number, number, number | null, number | null][];
  others_when_low?: { name: string; bytes: number; count: number }[]; args?: string[];
}
export interface MemoryRuns {
  runs: MemoryRun[]; newest: MemoryRun | null; folder: string;
  note: { file: string; label: string; started_at: string; words: string; over: boolean; short: boolean; peak_stage: string | null } | null;
  rules: { over_times: number; over_gb: number; low_free_gb: number; low_free_share: number };
}

export async function send<T>(method: "PUT" | "POST" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api/v1${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const d = (await res.json()).detail;
      detail = typeof d === "string" ? d : detail;
    } catch {}
    throw new ApiError(`${res.status}: ${detail}`);
  }
  return res.json() as Promise<T>;
}

// Cities (GeoNames list; populations from UN WUP; costs from WhereNext and Numbeo).
export type CityRow = {
  city_id: string; name: string; country_id: string; country: string | null; admin1: string | null; lat: number; lon: number;
  capital: "national" | "regional" | ""; geonames_population: number | null; population: number | null;
  population_year: number | null; population_2035: number | null; wn_cost_index: number | null;
  wn_monthly_cost_usd: number | null; numbeo_cost_index: number | null; numbeo_purchasing_power: number | null;
};
export type CitySeries = {
  indicator_id: string; name: string; unit: string; decimals: number; description: string; source: string;
  source_name: string | null; points: { year: number; value: number; status: string }[];
};
export type CityDetail = {
  city: CityRow & { ascii_name: string; timezone: string | null; elevation: number | null; feature_code: string };
  series: CitySeries[]; others: CityRow[]; places?: PlaceRow[]; scores?: CityScoreForCity[];
};
// Scores made from several city figures (contract city_scores.yaml), such as City stress.
export type CityScorePart = {
  indicator: string; name: string; full_name: string; unit: string; decimals: number; description: string; source_id: string;
  worse_when: "higher" | "lower"; weight: number; cities: number;
};
export type CityScoreRow = {
  city_id: string; name: string; country_id: string; country: string | null; lat: number | null; lon: number | null;
  population: number | null; score: number; rank: number; n_parts: number;
  parts: Record<string, { value: number; year: number; points: number }>;
};
export type CityScores = {
  id: string; name: string; about: string; unit: string; high_is: string; min_parts: number; year: number | null;
  parts: CityScorePart[]; rows: CityScoreRow[]; missing_parts: string[]; how: string; note: string | null;
  years: number[]; scores: { id: string; name: string }[];
  published: { source: string; url: string; note: string;
    cities: { name: string; country: string; score: number; city_id: string | null; ours: number | null; our_rank: number | null }[] } | null;
};
export type CityScoreForCity = {
  id: string; name: string; about: string; score: number; rank: number; of: number; how: string;
  parts: (CityScorePart & { value: number; year: number; points: number })[];
  history: { year: number; score: number; rank: number; of: number }[];
};
// Metro and rail systems, universities and big companies (Wikidata), biggest first.
export type PlaceKind = "transit" | "university" | "company";
export type PlaceRow = {
  place_id: string; kind: PlaceKind; subkind: string | null; name: string; country_id: string; country: string | null;
  city_id: string | null; city: string | null; lat: number | null; lon: number | null; founded: string | null; url: string | null;
  size: number | null;
  facts: { length_km?: number; stations?: number; riders?: number; riders_year?: number; students?: number; students_year?: number;
    revenue?: number; currency?: string; revenue_year?: number; revenue_usd?: number; staff?: number; staff_year?: number;
    industry?: string; wikidata?: string };
};
export type NumbeoCompare = {
  places: { kind: "cities" | "countries"; id: string; name: string; country_id: string | null; url: string | null; fetched_at: string | null;
    summary: { single_without_rent?: number; family_without_rent?: number }; values: Record<string, number>;
    before: Record<string, number> | null; before_fetched_at: string | null }[];
  items: { item: string; section: string }[];
  years: number[]; year: number | null; since: number | null;
};
export type NumbeoPrices = {
  name: string; budget: { day: string; used: number; limit: number };
  prices: { url: string; fetched_at: string; currency: string; city: string | null; country: string;
    items: { section: string; item: string; value: number }[];
    summary: { single_without_rent?: number; family_without_rent?: number } } | null;
};

// Looking after the sources: the To do list, the inbox, jobs started from the app, every source's health.
export type TodoItem = {
  key: string; kind: "inbox" | "load" | "download" | "failing" | "check" | "warning" | "key" | "form" | "wish" | "held" | "quiet"; title: string; why: string;
  source_id: string | null; link: string | null; command: string | null; button: "assign" | "load" | "get" | "refresh" | "key" | "accept_shrink" | "let_through" | "ended" | null;
  what: string | null; folder: string | null; uses: number; uses_names: string[]; order: number;
  name?: string; candidates?: string[]; env?: string[]; times?: number; todo_text?: string; wish_id?: string; quiet_id?: string;
  mark?: { done?: string; snooze_until?: string; at?: string };
};
// Sources that change without failing: figures gone quiet, and downloads whose columns or units changed.
export type QuietLine = {
  id: string; kind: "part" | "whole" | "key" | "straggler"; source_id: string; name: string; last: string; text: string;
  ended: boolean; new: boolean; since: string | null; addresses: string[]; why: string | null; instead: { id: string; name: string }[];
  members: { indicator_id: string; name: string; last: string; places: number | null; stopped: number; usual_days: number | null;
    entities: { id: string; name: string }[] }[];
};
export type ChangedDownload = {
  source_id: string; name: string; vintage: string; against: string; at: string; held: boolean; why: string[]; why_n: number;
  gone: string[]; added: string[]; units: string[]; rebased: string[]; addresses: string[];
};
export type SourceChanges = { at: string | null; quiet: QuietLine[]; changed: ChangedDownload[] };
export type QuietNotes = Record<string, Record<string, { source_id: string; last: string; ended: boolean; others: number; why?: string | null }[]>>;
// Find data (Dateno's index of open datasets).
export type FoundFile = { n: number; name: string; format: string | null; url: string; size: number | null };
export type FoundDataset = {
  id: string; title: string; text: string; url: string | null; publisher: string | null; portal: string | null;
  portal_url: string | null; portal_kind: string | null; countries: { id: string; name: string }[]; formats: string[];
  topics: string[]; tags: string[]; licence: string | null; licence_url: string | null; created: string | null;
  changed: string | null; files: FoundFile[]; more_files: number;
};
export type FindQuota = { day_left: number | null; day_limit: number | null; month_left: number | null; month_limit: number | null; day_resets_in: number | null; at: string };
export type FindFacet = { key: string; name: string; values: { value: string; count: number }[] };
export type FindResult = {
  q: string; filters: string[]; offset: number; limit: number; total: number; total_more: boolean; items: FoundDataset[];
  facets: FindFacet[]; from_cache: boolean; quota: FindQuota | null;
};
export type DataWish = { id: string; title: string; url: string | null; publisher: string | null; portal: string | null; countries: string[]; formats: string[]; licence: string | null; note: string; added: string };
export type FindStatus = {
  on: boolean; key_set: boolean; env: string; quota: FindQuota | null; found_folder: string; max_download_mb: number;
  found: { name: string; path: string; folder: string; bytes: number; at: string }[]; wishes: DataWish[];
};

export type TodoList = { items: TodoItem[]; count: number; hidden: TodoItem[] };
export type InboxState = {
  inbox: string; downloads: string | null; downloads_on: boolean; downloads_days: number;
  waiting: { name: string; size: number; source_id: string | null; candidates: string[]; how: string; candidate_names: Record<string, string> }[];
  recent: { at: string; name: string; from: string; source_id: string; source_name: string; how: string; to: string }[];
  sources: { source_id: string; name: string }[];
};
export type Job = {
  running: boolean; kind: "refresh" | "inbox" | "get" | "backup" | "nas" | "load" | "scrape" | "check" | "watch" | "weblist" | null;
  label: string | null; lines: string[];
  exit_code: number | null; sources?: string[]; started_at?: string; finished_at?: string | null; by?: "app" | "outside";
  progress?: {
    total: number; done: number; current: string | null; started_at: string; finished_at: string | null; seconds_left: number | null;
    note?: string | null; // how the current source's wait is going
    lanes?: Record<string, { since: string; note: string | null }>; // slow sites fetched alongside, still running
  };
};
export type SourceHealth = {
  source_id: string; name: string; publisher: string; cadence: string; url: string;
  state: "failing" | "never" | "due" | "ok" | "off"; off: boolean; by_hand: boolean; method: string | null;
  last_ok: string | null; loaded: string | null; release: string | null; rows: number | null; due: string | null; bytes: number;
  failing: string | null; note: string; uses: number; uses_names: string[]; group: string; fetched: boolean; scraper: boolean; on_demand: boolean;
  history: [string, "n" | "u" | "w" | "e", number | null][]; // the last 90 days' tries: day, new / unchanged / waiting / failed, rows
  worse: boolean; // worked before, failed its last 3 tries
};
export type LastNight = {
  id: string; started_at: string; finished_at: string | null; new: number; unchanged: number;
  failed: { source_id: string; name: string; error: string }[]; status: string | null; build_id: string | null;
  build_skipped: boolean; error: string | null;
};
export type SelfCheckRow = { part: string; what: string; status: "ok" | "slow" | "fail" | "note"; detail: string };
export type PastCheck = { at: string; how: string; counts: { ok?: number; slow?: number; fail?: number; note?: number }; new: SelfCheckRow[] };
export type Upkeep = {
  schedule: { available: boolean; exists: boolean; next_run?: string; status?: string };
  backup_folder: string; backups: { name: string; bytes: number; at: string; kind?: "full" | "changes" }[]; env_file: string;
  nas?: { folder: string | null; from_env: boolean; due: boolean; last_ok: string | null; last_try: string | null;
    last_file: string | null; last_mb: number | null; error: string | null };
};
export type ManualFile = {
  source_id: string; name: string; by_hand: boolean; optional: boolean; get: string; what: string; cadence: string; folder: string;
  files: string[]; last_loaded: string | null; todo: "download" | "load" | null; why: string; command: string;
};

export type ScraperRun = { at: string; planned: number; read: number; stopped: string | null; url: string; gap_seconds: number };
export type Scraper = {
  source_id: string; name: string; run: string; reads: string; setting: string | null;
  setting_value: number | boolean | string | null; last_run: ScraperRun | null; last_loaded: string | null;
  today: string | null; problem: string | null;
};
export type Scrapers = { gap_seconds: number; sources: Scraper[] };
export type FetchMethod = "auto" | "site" | "verify" | "file";
export type FetchWay = {
  source_id: string; name: string; can: Exclude<FetchMethod, "auto">[]; kind: "download" | "api" | "pages" | null;
  kind_label: string; choice: FetchMethod; auto: Exclude<FetchMethod, "auto">; method: Exclude<FetchMethod, "auto">;
  since: string | null; why: string | null; retry_from: string | null; last_kind: string | null; last_error: string | null;
  last: { at: string; status: string; note: string } | null;
};
// Web sources: every source read from web pages or saved from your own browser (/web-sources).
export type WebPage = {
  id: string; key: string; source: string; what: string; url: string; file: string; how: "page" | "file"; by_hand?: boolean;
  only_by_name: boolean; pdf_archive?: boolean; saved_at: string | null; fresh_days?: number; due: boolean; hint?: string;
};
export type PageFind = {
  at: string; url: string; what: string; looked_for: string; problem: string; asked: number;
  found: { kind: string; url: string; label: string; ok: boolean; usable: boolean; note: string; size?: number; hits?: number }[];
};
export type WebSource = {
  source_id: string; name: string; short: string; site: string; app_reads: boolean; names: string[]; on_demand: boolean;
  run: string; reads: string; method: string | null; why: string | null; retry_from: string | null; pages: WebPage[]; due_pages: number;
  last_run: Scraper["last_run"]; last_loaded: string | null; check: { at: string; ok: boolean; url: string; note: string } | null;
  find: PageFind | null; moves: { from: string; to: string; kind: string; at: string }[]; problem: string | null;
  state: "changed" | "due" | "stopped" | "fine" | "fresh"; state_note: string;
};
export type QueueItem = {
  id: string; source: string; what: string; url: string; how: "page" | "file"; hint: string;
  status: "waiting" | "arrived" | "turned_down"; note: string; file: string | null; at: string | null; opened_at?: string | null;
};
export type SaveQueue = { running: boolean; until: string | null; updated_at: string | null; watching: string[]; drop: string | null; items: QueueItem[]; notes: string[] };
export type JobBrief = Pick<Job, "running" | "kind" | "label" | "exit_code" | "sources" | "started_at" | "finished_at">;
export type WebSources = { written_at: string | null; gap_seconds: number; sources: WebSource[]; queue: SaveQueue; job: JobBrief };
// Web sources > Add a page: the tables on a page, and your choice of columns (worldmodel_contract.mytables).
export type TableSpec = {
  table: number; headers: string[]; country: number; year_mode: "headings" | "column" | "fixed";
  value_cols?: number[]; year_col?: number | null; value_col?: number | null; year?: number; scale?: number; names?: Record<string, string>;
};
export type PageTable = {
  index: number; rows: number; columns: number; headers: string[]; caption: string; near: string; sample: string[][];
  countries: number; numeric: number[]; guess: TableSpec;
};
export type FoundTables = { page_key: string; url: string; title: string; tables: PageTable[]; note?: string };
export type TablePreview = {
  count: number; countries: number; years: number[]; missed: string[];
  rows: { name: string; entity_id: string; entity: string; year: number; value: number }[];
};
export type MyTable = {
  id: string; name: string; unit: string; url: string; every_days: number; domain: string; decimals: number; added_at: string;
  note?: string | null; indicator_id: string; site: string; read_at: string | null; due: boolean; rows: number; countries: number;
  first: number | null; last: number | null;
};

export type FetchWays = { written_at: string | null; labels: Record<FetchMethod, string>; blocked_in_a_row: number; sources: FetchWay[] };

// ----------------------------------------------------------------------------- climate
export type IndName = Record<string, { name: string; unit: string; decimals: number }>;
export type EnsoPhase = { name: string; strength: string; value: number; month: string } | null;
export type ClimateOverview = {
  world: Record<string, [number, number][]>; monthly: Record<string, [string, number][]>;
  sea_ice: Record<string, [number, number][]>; ice_sheets: Record<string, [number, number][]>;
  enso: EnsoPhase; names: IndName; emission_maps: string[];
};
export type ClimateHead = { id: string; label: string; value: string; note: string; tone: string; tab: string; spark: number[] };
export type ClimateHeadlines = {
  keys: string[]; side?: string[]; home: string; heads: ClimateHead[]; records: { level: "record" | "decade"; text: string; tab: string }[];
  compare: { id: string; title: string; note?: string; rows: { entity_id: string; name: string; value: number; year: number; text: string; note?: string }[] }[];
  lines: { id: string; name: string; points: [number, number][] }[]; finding: string;
};
export type HeadTileData = { id: string; label: string; value: string; note: string; tone: string; tab: string };
export type Ranked = { indicator: string; name: string; unit: string; decimals: number; year: number; of: number; lower_better: boolean; line: string;
  min: number; max: number; rows: { entity_id: string; name: string; value: number; year: number; rank: number | null; key: boolean }[];
  guide: { value: number; label: string; meeting: number | null } | null };
export type Recovery = { indicator: string; base: number; finding: string;
  lines: { id: string; name: string; points: [number, number][]; latest: number; year: number; of_base: number | null }[] };
export type LandCover = { entity: string; name?: string; first?: number; last?: number; finding?: string;
  parts: { id: string; label: string; points: [number, number][]; latest: number | null; change: number | null }[] };
export type Hazards = { fires: number | null; fires_window: string | null; enabled: boolean;
  hot: { name: string; peak: number; day: string; days: number }[] | null; reefs: { name: string; level: number; label: string }[] | null };
export type LandMix = { entity: string; name: string; year: number; since: number; finding: string;
  parts: { id: string; label: string; indicator: string | null; ha: number | null; share: number; year: number; change: number | null }[] } | null;
export type CountryPorts = { entity: string; to?: string; finding: string; total_12m?: number; change?: number | null;
  ports: { port_id: string; name: string; calls_12m: number; change: number | null; months: [string, number][] }[] };
export type ClimateDisaster = { kind: string; subkind: string; title: string; start_date: string; deaths: number | null;
  affected: number | null; damage_usd: number | null; url: string | null; source_id: string };
export type ClimateCountry = {
  entity: string; temperature: Record<string, [number, number][]>; gases: Record<string, [number, number][]>;
  sectors: Record<string, [number, number][]>; consumption: Record<string, [number, number][]>;
  net_zero: { year: number; status: number | null } | null; carbon_price: [number, number][]; wildfire_area: [number, number][];
  projections: Record<string, [number, number | null, number | null, number | null][]>;
  disasters: ClimateDisaster[]; enso: { el_nino?: string; la_nina?: string; temp_r?: number; years?: number } | null; names: IndName;
};
export type ClimateEnso = {
  series: Record<string, [string, number][]>; phase: EnsoPhase;
  episodes: { subkind: string; title: string; start_date: string; end_date: string | null; size: number }[];
  notes: Record<string, { name: string; el_nino: string; la_nina: string }>;
  link: { entity_id: string; name: string; temp_r: number; years: number; note: boolean }[];
};
export type ClimateStorms = { years: number[]; basins: string[]; counts: number[][]; strong: number[]; strong_by?: number[][]; total?: number };
export type ClimateLive = { rows: { id: string; type: string; name: string; alert: string; country: string; from: string; lon: number; lat: number; url: string }[];
  off?: boolean; error?: string; fetched?: string };
export type ClimatePolicy = { rows: { entity_id: string; name: string; net_zero_year?: number; net_zero_status?: number; carbon_price?: number;
  carbon_price_year?: number; ghg_per_capita?: number; co2_share_world?: number; paris?: string | null }[]; paris_count: number };

// ----------------------------------------------------------------------------- climate zones, pollution, nature
export type ZoneDef = { n: number; code: string; name: string; colour: string; group: string };
export type ZonesInfo = { zones: ZoneDef[]; groups: { code: string; name: string; colour: string }[]; scenarios: Record<string, string>;
  periods: { period: string; scenario: string }[]; scenario: string };
export type ZoneTwin = { city_id: string; name: string; population: number; now: string | null; later: string | null;
  twin: { name: string; country_id: string; city_id: string } | null };
// variant (central, low, high) -> year -> zone code (or group letter) -> % of land
export type ZonesCountry = { entity: string; zones: Record<string, Record<string, Record<string, number>>>;
  groups: Record<string, Record<string, Record<string, number>>>; people: Record<string, number>; people_note?: string;
  twins: ZoneTwin[]; scenario?: string; legend: Omit<ZonesInfo, "periods" | "scenario"> };
export type Pledge = { year: number; base_year: number; cut: number; cut_high?: number; note: string; base_value: number | null;
  target: number | null; target_low: number | null };
export type Pledges = { entity: string; indicator: string; pledges: Pledge[]; note: string };
export type NatureEvent = { kind: string; subkind: string | null; title: string; start_date: string | null; end_date: string | null; precision?: string;
  place: string | null; url: string | null; detail: string | null; entities: string[] };
export type IndicatorNames = Record<string, { name: string; unit: string; decimals: number }>;
export type Latest = Record<string, { year: number; value: number; source_id: string }>;
export type PollutionPage = { tabs: Record<"air" | "water" | "ocean" | "borders", string[]>; names: IndicatorNames; events: NatureEvent[] };
export type PollutionCountry = PollutionPage & { entity: string; latest: Latest };
// ----------------------------------------------------------------------------- transport, tourism, networks
export type Chokepoint = { id: string; name: string; now: number | null; year_before: number | null; change: number | null; capacity: number | null; as_of: string };
export type PortRow = { port_id: string; name: string; entity_id: string | null; calls: number; import_t: number | null; export_t: number | null; year: number };
export type PortMonths = { id: string; entity_id?: string | null;
  months: { year: number; month: number; calls: number | null; import_t: number | null; export_t: number | null }[] };
export type AirportYears = { name: string | null; years: { year: number; passengers: number | null; freight_t: number | null }[] };
export type AirportRow = { airport: string; name: string | null; entity_id: string | null; year: number; passengers: number | null; freight_t: number | null };
export type Accident = { subkind: string | null; title: string; start_date: string | null; place: string | null; url: string | null; detail: string | null;
  deaths: number | null; entities: string[] };
export type TransportPage = { tabs: Record<"sea" | "air" | "rivers" | "rail" | "safety", string[]>; names: IndicatorNames; chokepoints: Chokepoint[]; choke_finding?: string;
  ports: PortRow[]; airports: AirportRow[]; infrastructure: NatureEvent[]; accidents: Accident[]; min_deaths: number;
  loaded: Record<string, number>; chokepoint_shores: Record<string, string[]> };
export type NetworkItem = { id: string; name: string | null; rfs?: number | null; planned?: boolean | null; status?: string | null;
  area?: number; share?: number; of_country?: number | null; transboundary?: boolean; countries?: number };
export type TransportCountry = { entity: string; tabs: TransportPage["tabs"]; names: IndicatorNames; latest: Latest; ports: PortRow[];
  airports: AirportRow[]; accidents: Accident[]; infrastructure: NatureEvent[]; networks?: Record<string, NetworkItem[]>; counts?: Record<string, number> };
export type ChokepointSeries = { id: string; name: string; points: { week: string; transits: number; tankers: number | null; container: number | null;
  dry_bulk: number | null; cargo: number | null; capacity: number | null }[]; depends: { id: string; name: string }[] };
export type PressurePlace = { kind: "port" | "chokepoint"; id: string; name: string; entity_id: string | null; weekly: number | null;
  vs_normal: number | null; lat: number | null; lon: number | null; as_of: string };
// also: other events that point at the same fall in ships (one fall is listed once)
export type PressureImpact = { impact_id: string; event_key: string; origin: "portwatch" | "events" | "strikes"; title: string; hazard: string;
  hazard_name: string; also: { title: string; hazard: string; start_date: string }[];
  entity_id?: string | null; start_date: string; end_date: string | null; place_kind?: "port" | "chokepoint"; place_id?: string;
  place_name?: string; base_weekly: number; worst_pct: number; worst_week: string | null; lost_calls: number | null;
  lost_tonnes: number | null; recover_days: number | null; catchup_pct: number | null; clear: boolean; curve?: (number | null)[] };
export type PortLink = { direction: "out" | "in"; port_id: string; name: string; entity_id: string | null; days: number | null;
  capacity_t: number | null; share: number | null; lat: number | null; lon: number | null; vs_normal?: number };
export type PressureDetail = { kind: "port" | "chokepoint"; id: string; name: string; entity_id: string | null; fact?: string | null;
  top?: string | null; weeks: { week: string; value: number; tonnes: number | null; normal: number | null; ratio: number | null }[];
  impacts: PressureImpact[]; links: PortLink[]; mix: { type: string; name: string; calls: number; share: number }[];
  monthly_types?: ({ month: string } & Record<string, number | string | null>)[];
  year_calls?: number; year_import_t?: number; year_export_t?: number;
  disruptions: { event_id: string; name: string; hazard: string; alert: string | null; severity: string | null; start_date: string;
    end_date: string | null; distance_km: number | null }[];
  knock_on?: PortLink[]; expect?: { title: string; hazard: string; name: string; n: number; weeks: { week: string; value: number | null }[] } | null;
  cause_weeks?: CauseWeek[] };
export type CauseKey = "strike" | "storm" | "weather" | "holiday" | "none";
export type DayKind = "strike" | "storm" | "wind" | "swell" | "rain" | "holiday";
export type CauseWeek = { week: string; cause: CauseKey } & Partial<Record<DayKind, number>>;
export type CausePort = { id: string; name: string; entity_id: string | null; normal: number; lost: number; lost_pct: number | null;
  by: Record<CauseKey, number | null>; days: Record<DayKind, number>; weather: boolean };
export type CauseCost = { cause: DayKind; name: string; weeks: number; per_day_pct: number | null; recover_days: number | null;
  worst_pct: number | null; events: number };
export type PortCauses = { ports: CausePort[]; years: number; since?: string; weather_ports: number; names?: Record<CauseKey, string>;
  costs: { rows: CauseCost[]; ordinary_pct: number | null; years?: number } };
export type PortStrike = { strike_id: string; origin: string; title: string; kind: string; start_date: string; end_date: string;
  approx: boolean; ref: string | null; ports: string[]; entity_id: string | null; lost_calls: number | null; worst_pct: number | null;
  recover_days: number | null };
export type LabourAgreement = { id: string; name: string; employer: string | null; union: string | null; country: string; ports: string[];
  port_ids: string[]; missing_ports: string[]; end: string | null; days_to_end: number | null; status: string; status_name: string;
  past: { ended: string; strike: boolean; note?: string }[]; ref: string | null; search: string | null;
  signals: { recent_strikes: number; protests: number }; chance: number; level: "low" | "medium" | "high"; why: string[] };
export type WatchPart = { part: "base" | "weather" | "storm" | "strike" | "conflict" | "falling"; p: number; label: string };
export type WatchCrowd = { key: string; site: string; title: string; url: string | null; chance: number; closes: string | null };
export type WatchRow = { kind: "port" | "chokepoint"; id: string; name: string; entity_id: string | null; lat: number | null; lon: number | null;
  weekly: number | null; now_weekly: number | null; normal_weekly: number | null; usual_weekly: number | null; vs_normal: number | null; vs_usual: number | null;
  basis: "normal" | "usual"; status: "normal" | "below" | "disrupted" | null; as_of: string; parts: WatchPart[]; tags: string[];
  region: string | null; chance: number | null; level: "low" | "medium" | "high" | null; note?: string; score: number;
  impact: { lost: number; days: number | null; share: number | null; level: string | null; text: string; basis: string; lines: string[] } | null;
  key?: string; main?: boolean; shores?: string[]; detour?: string | null; crowd?: WatchCrowd[];
  trade?: { year: number | null; world_usd: number; keys: { id: string; name: string; share: number }[] } | null };
export type RiskWatch = { rows: WatchRow[]; count: number; notes: string[]; as_of: string | null; today: string; forecast_ports: number; alerts: number;
  refreshing?: boolean;  // the last answer, while a newer one is worked out
  // judged: the places with enough ships a week (20) to call; the other counts are of these
  tiles: { total: number; judged: number; disrupted: number; below: number; normal: number; high: number; medium: number; storms: number };
  regions: { id: string; name: string }[]; key_countries: string[] };
export type StrikeWatch = { agreements: LabourAgreement[]; past_rounds: number; past_struck: number; today: string; strikes: PortStrike[] };
export type PressurePatterns = { weeks_before: number;
  curves: { hazard: string; name: string; n: number; worst_median: number | null; recover_median: number | null; not_recovered: number;
    mean: (number | null)[]; p25: (number | null)[]; p75: (number | null)[] }[];
  resilience: { kind: string; id: string; name: string; entity_id: string | null; events: number; recover_median: number | null;
    not_recovered: number; weekly: number | null; worst_median: number | null; size_band?: number }[] };
export type PressureCountry = { entity: string; ports: (PressurePlace & { weeks: { week: string; value: number; normal: number | null; ratio: number | null }[] })[];
  impacts: PressureImpact[] };
export type GoodsRow = { id: string; name: string; in_t: number | null; out_t: number | null; in_v: number | null; out_v: number | null };
export type GoodsCountry = { entity_id: string; name: string; ports: number; sources: string[]; last: string };
export type GoodsPort = { key: string; name: string; port_id: string | null; kind: "sea" | "air"; source: string; freq: string;
  currency: string | null; from: string; to: string; in_t: number | null; out_t: number | null; in_v: number | null; out_v: number | null };
export type GoodsPortDetail = { key: string; name: string; port_id: string | null; kind: "sea" | "air"; entity_id: string; source: string;
  source_id: string; currency: string | null; freq: string; from: string; to: string; measure: "value" | "tonnes";
  years: { year: number; full: boolean; in_t: number | null; out_t: number | null; in_v: number | null; out_v: number | null }[];
  goods: GoodsRow[]; partners: GoodsRow[];
  mix: { keys: { id: string; name: string }[]; rows: { year: number; id: string; v: number | null }[] } };
export type TourismPage = { tabs: Record<"visitors" | "money" | "standing" | "nz", string[]>; names: IndicatorNames;
  top: { entity_id: string; name: string; year: number; value: number; indicator: string }[]; loaded: Record<string, number> };
export type HeritageSite = { name: string; type: string | null; year: number | null; danger?: number; url?: string; about?: string };
export type TourismCountry = { entity: string; tabs: TourismPage["tabs"]; names: IndicatorNames; latest: Latest;
  origins: { id: string; name: string; year: number; value: number; indicator: string }[]; sites: HeritageSite[] };
export type Pest = { code: string; name: string; kind: string; note: string; countries: number; loaded: boolean;
  here?: { present: boolean; statuses: string[] } | null };
export type Comeback = { name: string; countries: string[]; from: string; to: string; how: string; url: string };
export type Restoration = { name: string; countries: string[]; start: number; what: string; url: string };
export type NaturePage = { losing: string[]; invasive: string[]; recovering: string[]; names: IndicatorNames; disease: NatureEvent[];
  pest_events: NatureEvent[]; pests: Pest[]; comebacks: Comeback[]; restoration: Restoration[]; protected: { n: number; km2: number | null } };
export type NatureCountry = { entity: string; latest: Latest; names: IndicatorNames;
  species: { scientific_name: string; category: string; year: number | null; url: string | null }[]; pests: Pest[];
  events: NatureEvent[]; comebacks: Comeback[]; restoration: Restoration[] };

// ----------------------------------------------------------------------------- sectors
export type SectorRank = { entity_id: string; name: string; value: number; share: number | null };
export type SectorMeasure = {
  year: number; years: number[]; rows: SectorRank[]; total: [number, number][];
  concentration: [number, number | null, number | null, number][]; countries: number;
};
export type SectorLead = { year: number; total: number; top: string; top_name: string; top_share: number } | null;
export type SectorCard = {
  id: string; name: string; group: string; kind: string; feeds: string; hidden: boolean; nz: boolean;
  stages: { id: string; name: string; unit: string; exports: SectorLead; production: SectorLead }[];
};
// Sector figures on the map (ids sec__item__measure__show, worked out by the API when asked for).
export type SectorChoices = { groups: Record<string, string>; chapters: Record<string, string>;
  sectors: { id: string; name: string; group: string; stages: { id: string; name: string; production: boolean }[] }[] };
export type SectorMapRoutes = { indicator: string; year: number | null; entity: string | null;
  routes: { from: string; from_name: string; to: string; to_name: string; value: number }[] };
export type SectorMapPopup = { indicator: string; entity: string; name: string; sector: string | null; label: string;
  tonnes_of: string; production_of: string | null; production_unit: string | null;
  price: { id: string; name: string; unit: string; points: [number, number][] } | null;
  series: Record<"x" | "m" | "xq" | "mq" | "p", [number, number][]>;
  partners: { buyers?: { entity_id: string; name: string; value: number; year: number }[]; sellers?: { entity_id: string; name: string; value: number; year: number }[] } };
export type SectorList = { groups: Record<string, string>; sectors: SectorCard[]; has_trade: boolean };
// The Sectors overview and the Commodity prices tab.
export type PriceStats = { date: string; value: number; m1: number | null; y1: number | null; y5: number | null; y10: number | null;
  low10: number; high10: number; pos10: number; first: string; real_vs_1980?: number };
export type PriceItem = PriceStats & { id: string; name: string; unit: string; decimals: number; spark: number[];
  places?: string[] }; // the places it is also priced in (two or more), for the Sectors overview's drill-down
export type PriceGap = { mode: "diff"; place: string; other: string; date: string; now: number; usual: number; unit: string }
  | { mode: "ratio"; place: string; other: string; date: string; now: number; usual: number };
export type PriceDrill = {
  id: string;
  local?: { name: string; lines: { id: string; place: string; name: string; unit: string; points: [string, number][] }[];
    gap: { mode: "places"; rows: PriceGap[] } | { mode: "currency"; date: string; world_y1: number; nzd_y1: number } | null };
  sellers: PerTonne | null;
  buyers?: PerTonne | null;
};
// What each seller gets (side x) or each buyer pays (side m) per tonne, one year.
export type PerTonne = { side: "x" | "m"; stage: string; stage_name: string; sector: string; year: number; years: number[]; unit: string;
  world: number; count: number; map: string; rows: { entity_id: string; name: string; value: number; trade: number; tonnes: number }[] };
export type PriceGroup = { id: string; name: string; sector_group: string | null; index: PriceItem | null; items: PriceItem[] };
export type TradeGroup = { id: string; name: string; year: number; value: number; since: number; then: number; sectors: number;
  top: { entity_id: string; name: string; share: number }[] };
export type LeaderRow = { entity_id: string; name: string; value: number; share: number };
export type MineralLeader = {
  stage: string; sector: string; name: string; what: string; critical: boolean; indicator: string; unit: string;
  year: number; basis: "world" | "listed"; total: number; countries: number; leader: LeaderRow; next: LeaderRow[];
  then: { year: number; share: number; leader: { entity_id: string; name: string } } | null;
};
export type MineralLeaders = {
  minerals: MineralLeader[]; missing: string[]; tally: { entity_id: string; name: string; leads: number }[];
  half: number; years: number[]; every: boolean;
};

export type SectorOverview = {
  heads: { world_trade: { year: number; value: number; then_year: number; then: number } | null;
    rises: PriceItem[]; falls: PriceItem[];
    concentrated: { sector: string; name: string; stage: string; top: { entity_id: string; name: string; share: number | null } }[] };
  board: PriceGroup[]; trade_groups: TradeGroup[];
  nz: { sector: string; name: string; stage: string; share: number; rank: number; of: number; year: number; price_y1: number | null }[];
  sectors: Record<string, {
    trade: { year: number; value: number; since: number; then: number } | null; price: PriceItem | null;
    makers: { stage: string; year: number; rows: { entity_id: string; name: string; share: number | null }[] } | null;
    nz: { stage: string; what: "exports" | "production"; share: number; rank: number; of: number; year: number } | null }>;
};
export type PriceRow = PriceStats & { id: string; name: string; unit: string; decimals: number; source_id: string | null;
  group: string; group_name: string; sectors: { id: string; name: string }[] };
export type PricesTable = { items: PriceRow[]; groups: { id: string; name: string }[]; deflator: [number, number][] };
export type PriceSeries = { series: { id: string; name: string; unit: string; points: [string, number][] }[]; deflator: [number, number][] };
export type PriceSide = { entity_id: string; name: string; value: number; share: number | null; of_own: number | null };
export type PriceTrade = { stage: string; stage_name: string; sector: string; sellers: PriceSide[]; buyers: PriceSide[];
  sellers_year?: number; buyers_year?: number };
export type SectorRoute = { from: string; from_name: string; to: string; to_name: string; value: number };
export type SectorReliance = { entity_id: string; name: string; production: number; imports: number; exports: number; use: number; reliance: number };
export type SectorStage = {
  id: string; name: string; unit: string; hs: string[]; production_indicator: string | null; production_unit: string; production_note: string | null;
  how: { inputs?: string; energy?: string; time?: string; waste?: string } | null;
  exports: SectorMeasure | null; imports: SectorMeasure | null; production: SectorMeasure | null; reserves: SectorMeasure | null;
  exports_tonnes: [number, number][]; unit_value: [number, number][]; reliance: SectorReliance[]; routes: SectorRoute[];
  country: { entity_id: string; name: string; series: Record<string, [number, number][]>;
    rank: Record<string, { rank: number | null; of: number; listed: boolean }> };
  // a refined fuel (JODI Oil, tonnes): biggest users, importers and exporters, and the chosen country's balance
  fuel?: { use: SectorMeasure | null; imports: SectorMeasure | null; exports: SectorMeasure | null;
    country: { entity_id: string; name: string; series: Record<"output" | "use" | "imports" | "exports", [number, number][]> } };
};
export type SectorCompany = { name: string; country: string; country_name: string; step: string; step_name: string; note: string; nz: boolean };
export type SectorPrice = { id: string; name: string; unit: string; points: [string, number][] };
// Ways of making it (contract sector_routes.yaml): the routes a sector's product is made by.
export type RouteNeed = { rate: number; say: string; num: string; tone?: "good" | "bad" };
export type RouteStep = { name: string; note?: string; what?: string; in?: string; energy?: string; time?: string; out?: string; watch?: string;
  col?: number; span?: number };
export type ProcessRoute = { id: string; name: string; aka?: string; colour?: number; line: string; share?: string; share_of?: string;
  needs: Record<string, RouteNeed>; facts?: Record<string, string>; good?: string[]; bad?: string[]; end?: "result" | "then"; steps: RouteStep[];
  takes?: { noun: string; at: string; why: string; grades: string[]; of: number } };
// Grades of a raw material and the plants that can use them (contract sector_grades.yaml).
export type GradeAxis = { name: string; unit?: string; min: number; max: number; more?: string; flip?: boolean; log?: boolean;
  cuts?: { at: number; label: string; side?: "above" | "below" }[] };
export type MaterialGrade = { id: string; name: string; where?: string[]; where_names: string[]; x: number; y?: number; size?: number; cls: string;
  note?: string; year?: number };
export type GradePlant = { id: string; name: string; route?: string; box: { x: [number, number]; y?: [number, number] }; why?: string;
  wasteful?: string; takes: string[] };
export type RefineryCargo = { name: string; state?: string; kind: string; kbd?: number; imports_kbd?: number; api: number; sulfur?: number;
  from: [string, number][]; year?: number; note?: string };
export type SectorGrades = { key: string; at: string; title: string; summary: string; noun?: string; plant_noun?: string; plant_plural?: string;
  x: GradeAxis; y?: GradeAxis; size_unit?: string;
  classes: { id: string; name: string; colour: number }[]; grades: MaterialGrade[]; plants: GradePlant[];
  countries?: { title: string; grade_parts: string[]; plant_parts: string[];
    rows: { c: string; name: string; grades: number[]; plants: number[]; fit: "good" | "mid" | "bad"; label: string; note?: string }[] };
  buyers?: Record<string, { name: string; share: number }[]>; sources?: string; evidence?: string;
  cargoes?: { year: number | null; rows: RefineryCargo[]; kinds: Record<string, { count: number; api: number; sulfur: number }> } | null };
export type SectorRoutes = { at: string; title: string; summary: string; per: string;
  result: { name: string; note?: string }; then?: { name: string; note?: string };
  needs: Record<string, string>; list: ProcessRoute[]; links?: { from: string; to: string; text: string }[];
  why?: { title: string; text: string }[]; coming?: string; sources?: string; fact_names: Record<string, string>;
  key: string; verb?: string; tag?: string;
  before?: { title: string; tiles: { big: string; text: string }[] };
  machines?: { title: string; sizes?: string[]; rows: { name: string; sub?: string; does?: string; makers: string; price?: string;
    hard?: ["low" | "med" | "high", string]; need?: ["must" | "opt" | "no", string][] }[] };
  lists?: { title: string; items: { lead: string; text: string }[] }[];
  research?: { name: string; aka?: string; ready: "lab" | "pilot" | "demo" | "early"; line: string; promise?: string; catch?: string; who?: string; when?: string;
    inventions?: { id: string; name: string }[] }[];
  countries?: { title: string; year: number; parts: { name: string; colour?: number; data?: string }[]; world?: number[]; source?: string;
    size?: { unit: string; data?: string; per?: number }; from_data?: boolean;
    rows: { c: string; name: string; split: number[]; size?: number; note?: string }[] } };
export type SectorElement = {
  sym: string; z: number; name: string; group: string; group_note?: string; what: string; uses: string; from: string;
  rule: string; watch: string; magnet?: boolean; more?: string; price?: string; prices: [number, number][];
};
export type SectorElements = {
  title: string; intro: string; checked?: string;
  groups: { key: string; name: string; text: string }[];
  rules: { key: string; name: string; short: string; note: string }[];
  elements: SectorElement[]; common: { title: string; text: string }[]; figures: { title: string; text: string }[];
};
export type SectorLink = { name: string; sector?: string; sector_name?: string; note?: string };
export type SectorExplain = {
  what: string; why: string; who: string; nz: string;
  terms: { term: string; text: string }[]; scale?: string[];
  price?: { title: string; total?: string; parts: { name: string; value?: string; share: number }[]; note?: string; source?: string };
  needs: SectorLink[]; into: SectorLink[];
  whatif: { title: string; text: string; level: "low" | "med" | "high"; links: { sector: string; name: string }[] }[];
  jobs?: string; emissions?: string;
};
export type SectorFind = {
  sectors: { sector: string; name: string; group: string }[];
  methods: { sector: string; sector_name: string; stage: string; name: string; note: string }[];
  research: { sector: string; sector_name: string; stage: string; name: string; ready: string }[];
  inventions: { id: string; name: string }[];
};
export type MineRow = {
  id: string; name: string; country: string | null; country_name: string | null; metal: string; also: string[];
  output: number | null; year: number | null; unit: string; share: number | null; owners: string | null; operator: string | null;
  opened: number | null; closed: number | null; years: number | null; status: string | null; kind: string | null; rank: number | null;
  series: [number, number][]; note: string | null; found: string | null; wiki: string | null; lon: number; lat: number; stale: boolean;
};
export type MineList = {
  total: number; rows: MineRow[]; counts: Record<string, number>; stored: number; sources: string[];
  metals: { id: string; name: string; colour: string; unit: string; sector: string | null }[];
  countries: { entity_id: string; name: string }[];
};
type Cited = { source: string; source_name?: string; source_url?: string };
export type LeadMetal = Cited & { metal: string; name: string; colour: string; sector: string | null; years: number; parts?: number[]; estimated?: boolean };
export type LeadWaiting = Cited & { name: string; c: string; country_name: string; metal: string; metal_name: string; found?: number; started?: number;
  years: number | null; waiting_so_far: number | null; note?: string };
export type MineLeadTimes = {
  parts: string[]; headline: (Cited & { years: number; text: string }) | null; by_metal: LeadMetal[];
  earlier: (Cited & { metal: string; name: string; years: number; studies?: number; mines?: number; note?: string })[];
  by_period: (Cited & { period: string; years: number; note?: string })[];
  by_country: (Cited & { c: string; name: string; years: number })[]; waiting: LeadWaiting[];
  sources: { id: string; name: string; year: number; url: string }[];
};
export type SectorMining = {
  metal: string; metal_name: string; unit: string; mines: MineRow[]; total: number; stored: number;
  lead: LeadMetal | null; earlier: MineLeadTimes["earlier"]; waiting: LeadWaiting[]; headline: MineLeadTimes["headline"]; parts: string[];
};
export type SectorDetail = {
  id: string; name: string; group: string; group_name: string; kind: string; feeds: string; sources: string;
  stages: SectorStage[]; prices: SectorPrice[]; companies: SectorCompany[]; high_hhi: number; routes: SectorRoutes[];
  grades: SectorGrades[]; explain: SectorExplain | null; elements?: SectorElements | null; mining: SectorMining | null; extraction?: SectorExtraction | null;
  nav: { prev: { id: string; name: string } | null; next: { id: string; name: string } | null; position: number; of: number };
  electric?: { sales_share: Record<string, [number, number][]>; stock_share: Record<string, [number, number][]>;
    names: Record<string, string>; ranking: { entity_id: string; name: string; year: number; value: number }[] };
  battery?: {
    chemistries: Record<string, string | number>[]; high_hhi: number;
    materials: { material: string; sector: string; name: string;
      steps: { stage: string; name: string; year: number; top: SectorRank[]; top3: number | null; hhi: number | null; high: boolean }[] }[];
    rules: { country: string; name: string; year: number; text: string }[];
  };
};
export type ChapterRow = {
  chapter: string; name: string; exports: number | null; imports: number | null; balance: number;
  exports_since: number | null; imports_since: number | null; exports_change: number | null; imports_change: number | null;
  export_partners: { entity_id: string; name: string; value: number }[]; import_partners: { entity_id: string; name: string; value: number }[];
};
export type StandPart = { year: number; value: number; rank: number; of: number; share: number | null };
export type CountryStage = { sector: string; sector_name: string; group: string; stage: string; name: string; unit: string;
  exports?: StandPart; imports?: StandPart; production?: StandPart };
export type SectorsByCountry = {
  country: string; name: string; year: number | null; since: number | null; years: number[];
  chapters: ChapterRow[]; totals: [number, number, number][]; stages: CountryStage[];
  economy: { id: string; name: string; points: [number, number][] }[];
};

// Markets: a currency against its partners, storage levels, and a country's regions.
export type FxPartner = { entity_id: string; name: string; currency: string | null; currency_name: string | null; points: [string, number][] };
export type FxData = {
  entity: string; currency: string | null; currency_name: string | null; mode: "rate" | "index"; partners: FxPartner[];
  first_year: number | null; last_date: string | null; default_partners: boolean; step?: "day" | "week" | "month"; start?: number; end?: number;
  twi: { name: string; points: [string, number][] }[];
  choices: { entity_id: string; currency: string; name: string; currency_name: string }[];
};
export type StorageItem = { indicator_id: string; entity_id: string; entity_name: string; group: string; name: string; unit: string;
  decimals: number; frequency: string; last: string; points: number;
  region_id: string | null; region: string | null; subregion_id: string | null; subregion: string | null; summable: boolean };
export type StorageTotals = {
  indicator_id: string; name: string; unit: string; decimals: number; frequency: string; by: "region" | "subregion" | "country";
  group: string | null; group_name: string; step: "year" | "month"; periods: string[];
  parts: { id: string; name: string; points: [string, number | null][] }[]; countries: number[]; total: [string, number][] };
export type StorageSeries = {
  indicator_id: string; entity_id: string; entity_name: string; name: string; unit: string; decimals: number; frequency: string;
  year: number; years_back: number[]; band: { day: number; low: number; high: number; mean: number }[];
  years: Record<string, [number, number, string][]>;
  latest: { date: string; value: number; average: number | null; year_ago: number | null };
  events: { title: string; kind: string; date: string; day: number }[];
};
export type Regions = {
  country: string; level: string | null; regions: { entity_id: string; name: string; code: string; level: string; parent_id: string }[];
  measures: { indicator_id: string; name: string; unit: string; decimals: number; source: string | null; source_id: string | null;
    domain: string | null; years: number[]; values: Record<string, Record<string, number>> }[];
};
export type RegionPlace = { level: string; parent_id: string; parent_name: string; parent_level: string | null; children: number };
export type RegionFact = { indicator_id: string; name: string; unit: string; decimals: number; domain: string | null; source_id: string | null;
  year: number; value: number; rank: number; of: number; lowest: number; highest: number; middle: number; parent_value: number | null;
  spark: [number, number][] };
export type RegionFacts = { entity_id: string; place: RegionPlace | null; facts: RegionFact[] };

export type Tone = "good" | "bad" | "neutral";
export type Find = {
  key: string; kind: string; category: string; tone: Tone; better?: string; score: number; rank_score: number;
  headline: string; detail: string; entities: string[]; indicator_id?: string; indicator_name?: string; unit?: string; decimals?: number;
  source_id?: string; years?: number[]; value?: number | null; tags: string[]; my_tags: string[]; rating: number; never: boolean;
  first_seen?: string | null; new?: boolean; stale?: boolean; pair?: [string, string];
  merged?: number; members?: { entity_id: string; name: string; detail: string; value?: number | null }[]; // one find for several countries
  chart?: { series: { entity_id: string; name: string; points: [number, number][] }[]; mark: number[] };
  // news items
  source?: string; outlet?: string; date?: string; url?: string | null; topic?: string;
};
export type NewsState = { on: boolean; running: boolean; finished_at?: string | null; due: boolean;
  errors: Record<string, { at: string; error: string }>; last: Record<string, { at: string; items: number }> };
export type DiscoverTab = "finds" | "interesting" | "hidden" | "news";
export type DiscoverFeed = {
  items: Find[]; total: number; names: Record<string, string>; build_id: string; last_visit: string | null; new_count: number;
  facets: { categories: Record<string, number>; kinds: Record<string, number>; tones: Record<string, number>;
    entities: Record<string, number>; tags: Record<string, number> };
  kinds: Record<string, string>; categories: string[]; never: string[]; news: NewsState;
};

// The Briefing, the "Latest on" strip and the map's events: one shared card for everything
// (see app/api/worldmodel_api/briefing.py).
export type BriefKind = "feed" | "find" | "event" | "due" | "yours";
export type BriefCard = {
  kind: BriefKind; key: string; title: string; detail: string; date: string | null; entities: string[]; source: string;
  url: string | null; href: string | null; tone: Tone; group: string | null;
  rating?: string | number; word?: string; confirmed?: boolean; n_outlets?: number; new?: boolean;
  chance?: number; change?: number; // a crowd question: its chance now, and the move
  find_kind?: string; chart?: Find["chart"]; // Discover finds: their kind and small chart
};
export type Briefing = {
  days: number; since: string; build_id: string; crisiswatch_month: string | null; key_countries: string[];
  names: Record<string, string>; news_due: boolean;
  lanes: { happening: BriefCard[]; found: BriefCard[]; due: BriefCard[]; yours: BriefCard[] };
};
export type EntityLatest = {
  entity_id: string; days: number; cards: BriefCard[]; names: Record<string, string>;
  crisiswatch: { month: string; subkind: string; label: string; detail: string | null; place: string | null; url: string | null;
    previous: string | null } | null;
};
export type MapEvent = EventRow & { group: string };
export type WatchHit = {
  key: string; word: string; words: string[]; date: string; entity_id: string; entities: string[]; headline: string;
  detail: string; url: string | null; outlets: string[]; urls: string[]; n_outlets: number; confirmed: boolean;
  confirmed_by?: string; place: { name: string; lat: number; lon: number } | null; group: string; tone: Tone;
  image?: string | null; time?: string | null; outlet?: string | null; source?: string | null; articles?: NewsArticle[];
};
// One news report: a feed item, a Wikipedia Current events line or a ReliefWeb entry, with any picture it came with.
export type NewsArticle = {
  key: string; source: string | null; outlet: string | null; date: string; time?: string | null; headline: string;
  detail?: string | null; url: string | null; topic?: string | null; image?: string | null; tone?: Tone; entities?: string[];
};
// A country's news in numbers over the map's window (GET /news/stats), for the news panel's numbers card.
export type NewsStats = {
  entity: string; start: string; end: string; total: number; world_total: number;
  before: number | null; before_start: string; before_end: string;
  kinds: { key: string; label: string }[]; mine: Record<string, number>; world: Record<string, number>;
  tone: { bad: number; neutral: number; good: number }; step: "day" | "week";
  series: { date: string; n: number; trouble: number }[];
  outlets: { name: string; n: number }[]; n_outlets: number; found_by: { source: string; n: number }[];
  with: { entity: string; n: number }[]; rank: number | null; countries: number; by_key: Record<string, string>;
};
// What an article's own page offers for link previews (read once when opened on the map).
export type NewsPreview = { url: string; title?: string; description?: string; image?: string; site?: string; published?: string;
  error?: string; note?: string; off?: boolean };
export type MapEvents = { start: string; end: string; events: MapEvent[]; watch: WatchHit[]; words: string[] };


// Religion and languages (/religion, /languages and each country's mix).
export type RelGroup = { id: string; name: string };
export type RelPoint = { year: number; projected: boolean; shares: Record<string, number>; edition?: number; text?: string; people?: number };
export type Religion = {
  groups: RelGroup[]; small?: (RelGroup & { inside: string })[]; sources: { id: string; name: string }[]; years: number[]; world: Record<string, RelPoint[]>;
  map: { year: number | null; group: string; since: number | null;
    rows: { entity_id: string; source: string; largest: string | null; largest_share: number | null; share: number | null; change?: number;
      share_year?: number | null; share_source?: string | null }[] };
};
export type EntityReligion = { entity_id: string; groups: RelGroup[]; small?: RelGroup[]; sources: { id: string; name: string; points: RelPoint[] }[] };
export type RelLinkStep = { key: string; label: string; b: number | null; lo: number | null; hi: number | null; n: number; grade: string; steps?: number };
export type RelLinkSplit = { parts: { key: string; label: string; share: number }[]; shared: number; unexplained: number; religion_alone: number };
export type RelLinkDot = { entity_id: string; x: number; y: number; rx: number; ry: number; region: string | null };
export type RelLinkPair = { a: string; b: string; xa: number; xb: number; ya: number; yb: number; alike: string[] };
export type RelLinks = {
  n: number; logged: boolean; ladder: RelLinkStep[]; split: RelLinkSplit | null; dots: RelLinkDot[]; pairs: RelLinkPair[];
  within: RelLinkStep | null; measure: { id: string; name: string; unit: string }; outcome: { id: string; name: string; unit: string };
  factors: { id: string; name: string }[]; lo: number; hi: number; regions: { id: string; name: string }[]; reading: string | null;
};
export type RelLinksMeta = {
  measures: { id: string; name: string; unit: string }[]; outcomes: { id: string; name: string; unit: string }[];
  factors: { id: string; name: string; default: boolean }[]; regions: { id: string; name: string }[];
  grid: { measures: string[]; outcomes: string[] }; split_outcomes: string[];
};
export type RelLinksGrid = {
  measures: { id: string; name: string }[]; outcomes: { id: string; name: string }[];
  cells: { measure: string; outcome: string; n: number; raw: number | null; after: number | null; flag: string | null }[];
  factors: { id: string; name: string }[]; lo: number; hi: number;
};
export type RelScanRow = {
  id: string; name: string; unit: string; area: string; n: number; raw: number | null; after: number | null; lo: number | null; hi: number | null;
  grade: string; q: number | null; chance: boolean; status: "holds" | "goes" | "unclear" | "appears" | "flips" | "few" | "chance" | "none"; depends: string[] | null;
  logged: boolean; only: Record<string, number | null>; reading: string;
};
export type RelScan = {
  measure: { id: string; name: string; unit: string }; lo: number; hi: number; factors: { id: string; name: string }[];
  tested: number; countries: number; counts: Record<string, number>; areas: string[]; rows: RelScanRow[];
  // places: countries with some of a share or presence measure; note: why nothing was tested (too few such countries)
  places?: number | null; note?: string | null;
};
export type RelScanFigure = {
  indicator: { id: string; name: string; unit: string }; lo: number; hi: number; factors: { id: string; name: string }[];
  rows: { measure: string; name: string; n: number; raw: number | null; after: number | null; lo: number | null; hi: number | null; grade: string; status: string; depends?: string[] | null; logged: boolean }[];
  note?: string | null;
};
export type RelLinksSplits = { measure: string; rows: ({ outcome: string; name: string; n: number } & RelLinkSplit)[] };
export type RelConflicts = { years: { year: number; conflicts: number; claims: number; identity: number }[]; claims: Record<string, number> };
export type RelFighting = {
  entity_id: string; conflict_years: number[]; claim_years: number[]; identity_years: number[]; relac_loaded: boolean;
  restrictions: { year: number; gri: number | null; shi: number | null }[]; mix: { year: number; value: number }[];
};
export type Languages = {
  top: { code: string; name: string; speakers: number; home?: number; countries: number; official_in: number }[];
  lang: string; lang_name: string;
  map: { entity_id: string; share: number; official: number | null }[];
  main: { entity_id: string; code: string; name: string; share: number }[];
  counts: { entity_id: string; lang_count?: number; lang_endangered?: number; lang_official_count?: number }[];
  languages: { code: string; name: string }[];
};
export type CrisisWave = { year: number; share: number; count: number; of: number };
export type Crises = {
  kinds: { id: string; name: string }[];
  selected: string[];
  years: [number, number] | null;
  waves: Record<string, CrisisWave[]>;
  strips: { entity_id: string; years: number; spells: { kind: string; from: number; to: number }[] }[];
  countries: number;
  banks: BankCrises;
};
export type BankCrises = { // the IMF's list of systemic banking crises
  source: { name: string; short: string; url: string }; years: [number, number]; longest: number; countries: number;
  waves: { year: number; count: number }[];
  spells: { entity_id: string; from: number; to: number | null; borderline: boolean }[];
};
export type EntityLanguages = {
  entity_id: string;
  languages: { code: string; name: string; share: number | null; speakers: number | null; official: string | null }[];
  counts: Record<string, number>;
  endangered: { name: string; status: string; family: string; level: number }[];
  factbook: { edition: number; content: string } | null;
};

// Series asked for within a few milliseconds of each other for the same countries and years
// (a country page draws dozens of charts at once) go in one /series-many request: browsers
// open only six connections at a time, so dozens of small requests queue behind each other.
type SeriesWait = { indicator: string; resolve: (r: SeriesRow[]) => void; reject: (e: unknown) => void };
const seriesQueue = new Map<string, { params: Record<string, string | number | undefined>; waits: SeriesWait[] }>();
function batchedSeries(indicator: string, entities: string[], start?: number, end?: number): Promise<SeriesRow[]> {
  const key = `${entities.join(",")}|${start ?? ""}|${end ?? ""}`;
  return new Promise((resolve, reject) => {
    let q = seriesQueue.get(key);
    if (!q) {
      q = { params: { entities: entities.join(","), start, end }, waits: [] };
      seriesQueue.set(key, q);
      setTimeout(() => {
        seriesQueue.delete(key);
        const waits = q!.waits;
        if (waits.length === 1) {
          get<{ rows: SeriesRow[] }>("/series", { indicator: waits[0].indicator, ...q!.params }).then((r) => waits[0].resolve(r.rows), waits[0].reject);
          return;
        }
        const ids = [...new Set(waits.map((w) => w.indicator))];
        const chunks: string[][] = [];
        for (let i = 0; i < ids.length; i += 60) chunks.push(ids.slice(i, i + 60));
        for (const chunk of chunks) {
          get<Record<string, SeriesRow[]>>("/series-many", { indicators: chunk.join(","), ...q!.params })
            .then((by) => waits.filter((w) => chunk.includes(w.indicator)).forEach((w) => w.resolve(by[w.indicator] ?? [])))
            .catch((e) => waits.filter((w) => chunk.includes(w.indicator)).forEach((w) => w.reject(e)));
        }
      }, 8);
    }
    q.waits.push({ indicator, resolve, reject });
  });
}

// Forecasts > Track record: back-tests and the running record of the app's own forecasts.
export type ScoreRow = {
  h: number; group?: "all" | "key"; e?: string; name?: string; n: number;
  mae?: number; rel?: number; bias?: number; cover?: number | null; cover95?: number | null;
  best_base?: string | null; skill?: number | null; base?: Record<string, { mae: number; rel: number; n: number }>;
  brier?: number; base_brier?: number; events?: number; mean_p?: number; rate?: number;
  mean_p_events?: number | null; mean_p_none?: number | null;
};
export type ScoreTable = {
  pooled: ScoreRow[]; countries: ScoreRow[]; from: string | null; to: string | null; n: number;
  label?: string; unit?: string; decimals?: number; rel_is_share?: boolean; years?: number; origins?: number; months?: number;
  indicator?: string; waiting?: number; first?: string; method?: string; methods?: Record<string, number | null>;
  /** Yearly figures: the method picked on the older half of the forecast dates (scored on the newer half only), and the two skills. */
  method_scored?: string; method_names?: Record<string, string>;
  honest?: { picked_on: string | null; scored_on: string | null; flattering_skill: number | null; fair_skill: number | null };
  /** Chance models: the correction learned from the back-test (forecast_checks.learn). */
  calibration?: import("@/lib/calls").CalBack;
  /** Fighting: the pressures tried as inputs, the ones kept (only if the test months went better) and the misses. */
  pressures?: { mode: string; kept: { id: string; label: string; weight: number; research: string }[]; tried: string[];
    miss_without: number | null; miss_with: number | null; test_months: number };
  /** Protest wave and currency crash: whether the back-test beats the base rate (only then are calls saved). */
  gate?: { better: boolean; brier?: number; brier_base?: number; n: number; note?: string };
};
export type LiveScores = {
  saved: number; first: string | null; added: number; keeping: boolean;
  families: Record<string, Record<string, ScoreTable>>;
};
export type SignalsSummary = {
  path: string;
  errors?: Record<string, string>;
  signals: { signal: string; label: string; unit: string; days: number; first?: string; last?: string; countries?: number;
    rising?: { entity: string; now: number; usual: number | null; ratio: number | null }[] }[];
};

export type LeagueRow = { family: string; odds: boolean; measures: number; better: number; worse: number; judged: number; n: number; h: number | null; unit: string | null;
  skill: number | null; cover: number | null; state: "ready" | "working" | "failed" | "none" };
export type ScoresPart = {
  status: "ready" | "working" | "failed"; error?: string; working_on?: string | null; queued?: number;
  part?: string; seconds?: number; computed_at?: string;
  // disease: by measure; stat, nowcast, recession: one table; live: the running record
  result?: Record<string, ScoreTable> | ScoreTable | LiveScores | null;
};
export type ScoresState = {
  build: string | null; ready: string[]; working_on: string | null; queued: string[]; failed: Record<string, string>;
  defaults: string[]; stat_default: string[]; horizons: Record<string, number[]>; horizon_unit: Record<string, string>;
  baselines: Record<string, string>;
};

// Castles, forts, palaces, pā and historic places (lib/layers.ts historic_places): one place's card and its photos.
export type HistoricPlace = {
  id: string; name: string; kind: string; kind_word: string; cls: string | null;
  built: { year: number; source: string; how: string | null; text?: string | null }[];
  state: "standing" | "ruin" | "gone"; gone_y: number | null; ruin_y: number | null; desig: string[] | null; nz: string | null;
  links_count: number | null; img: string | null; cat: string | null; wiki: string | null; lng: number | null; lat: number | null;
  countries: string[]; visit: { label: string; tone: "ok" | "partly" | "no" | "unknown"; details: [string, string][] };
  osm: string | null; outline: string | null; has_outline: boolean; links: { label: string; href: string }[]; source: string | null;
  // China's protected-site lists: the Chinese name, the list's number and kind, and the era it is listed under
  zh?: string | null; list_code?: string | null; list_kind?: string | null; era?: string | null; era_en?: string | null;
};
export type HistoricPhoto = { file: string; thumb: string; page: string | null; year: number | null; date: string | null; by: string | null;
  licence: string | null; uploaded: string | null };
export type HistoricPhotos = { photos: HistoricPhoto[]; main?: HistoricPhoto | null; then?: HistoricPhoto | null; now?: HistoricPhoto | null;
  count?: number; note?: string | null };

// Economy now (country card) and the World grid (/economy): latest economic figures.
export type EconFigure = {
  id: string; label: string; key: boolean; indicator_id: string; name: string; unit: string; decimals: number | null; freq: string;
  latest: { period: string; value: number }; previous: { period: string; value: number } | null;
  change: number | null; change_kind: "pt" | "pct"; year_ago: { period: string; value: number } | null; change_year: number | null;
  spark: [string, number][]; source_id: string; source: string; stale: boolean; good?: string | null;
  next: { date: string; title: string; period: string; estimated: boolean; url?: string } | null;
};
export type EconNow = { entity: string; groups: { name: string; figures: EconFigure[] }[]; missing: { id: string; label: string; group: string }[]; count: number };
export type EconCell = { value: number; period: string; indicator_id: string; change: number | null; stale: boolean;
  change_year?: number | null; spark?: [string, number][]; source?: string };
export type EconGrid = {
  set: string; sets: string[];
  columns: { id: string; label: string; group: string; change_kind: "pt" | "pct"; unit: string; decimals: number | null; good?: string | null }[];
  rows: { entity_id: string; name: string; cells: Record<string, EconCell> }[];
  figures: { id: string; label: string; group: string }[];
};
// Economy hub: World now, a country's full economy page, a board for one figure.
export type EconTile = { id: string; label: string; value?: number; text?: string; unit?: string; note: string;
  indicator?: string; entity?: string; figure?: string };
export type EconLatest = { entity_id: string; name: string; figure: string; label: string; indicator_id: string; period: string; date: string;
  value: number; before: number; change: number | null; change_kind: "pt" | "pct"; unit: string; decimals: number | null };
export type EconWorld = { tiles: EconTile[]; latest: EconLatest[]; key: string[]; names: Record<string, string>;
  coming: { date: string; title: string; entity_id: string; estimated: boolean }[];
  rate_moves: { entity_id: string; rate: number; change: number }[] };
export type EconCountry = { entity: string; name: string; peers: string; count: number; top: string[];
  groups: { name: string; figures: EconFigure[]; findings: string[]; ranks: Record<string, { rank: number; of: number }>;
    links: { label: string; href: string }[] }[];
  missing: { id: string; label: string; group: string }[] };
export type EconBoard = {
  figure: { id: string; label: string; group: string; good: string | null; change_kind: "pt" | "pct"; unit: string; decimals: number | null; indicators: string[] };
  set: string; sets: string[]; freq: string; columns: string[]; line: number | null;
  rows: { entity_id: string; name: string; indicator_id: string; freq: string; points: [string, number][]; latest: { period: string; value: number };
    change_year: number | null; source: string }[];
  share: [string, number, number][]; moves: { entity_id: string; name: string; value: number; change_year: number | null }[];
  figures: { id: string; label: string; group: string }[];
};
export type CentralBank = { entity_id: string; name: string; rate: number; month: string; last_move: { month: string; change: number } | null;
  year_change: number | null; inflation: number | null; real_rate: number | null; next: { date: string; title: string; estimated: boolean } | null };
export type CentralBanks = { banks: CentralBank[]; moves: [string, number, number][] };
export type EconCycles = {
  clock: { entity_id: string; name: string; month: string; level: number; change_3m: number; phase: "expansion" | "slowdown" | "contraction" | "recovery";
    trail: [string, number][] }[];
  curves: { entity_id: string; name: string; month: string; spread: number; inverted: boolean; months_inverted_2y: number; run: number;
    points: [string, number][] }[];
};
export type EconRevisions = { entity: string; figures: { figure: string; label: string; indicator_id: string; source_id: string;
  rows: { period: string; first: number; now: number; releases: number }[]; mean_abs: number | null; revised: number }[] };
// Markets tab, Currencies page, commodity links and figure alerts.
export type MarketRow = {
  label: string; entity_id: string; indicator_id: string; freq: string; value: number; date: string; period: string;
  unit: string; decimals: number | null; week: number | null; month: number | null; year: number | null; stale: boolean;
  spark: [string, number][]; source: string;
};
export type Markets = { groups: { name: string; note: string; change: "pt" | "pct"; rows: MarketRow[] }[] };
export type CurrencyTie = { price_id: string; name: string; r: number; months: number; currency_line?: [string, number][]; price_line?: [string, number][] };
export type CurrencyRow = {
  currency: string; name: string; entity_id: string; country: string; value: number; date: string;
  day: number | null; month: number | null; year: number | null; spark: [string, number][];
  twi: { value: number; period: string; year: number | null } | null; cheap_dear: number | null;
  rate: number | null; rate_gap: number | null; tie: CurrencyTie | null; major: boolean;
};
export type Currencies = { base: string; base_name: string; bases: { code: string; name: string }[]; base_rate: number | null; rows: CurrencyRow[] };
export type PriceIndex = { usd: [string, number][]; local: [string, number][]; year: number | null; covers: number | null;
  source: string | null; // an index made for the country (ANZ's for New Zealand), when it is not the app's own
  basket: { price_id: string; name: string; stage: string; share: number; year: number | null }[] };
export type CommodityLinks = { entity: string; currency: string | null; currency_name: string | null; exports: PriceIndex; imports: PriceIndex;
  terms: [string, number][]; tie: CurrencyTie | null };
export type PriceMatters = { price_id: string; stage_name: string; year: number | null; rows: {
  entity_id: string; name: string; value: number; share: number | null; of_own: number | null; of_gdp: number | null;
  currency_year: number | null; growth: { value: number; what: string; period: string } | null }[] };
export type FigureAlert = { entity: string; figure: string; period: string | null };

export const api = {
  economyMarkets: () => get<Markets>("/economy/markets"),
  economyCurrencies: (base: string) => get<Currencies>("/economy/currencies", { base }),
  economyLinks: (entity: string) => get<CommodityLinks>(`/economy/links/${encodeURIComponent(entity)}`),
  economyMatters: (priceId: string) => get<PriceMatters>(`/economy/matters/${encodeURIComponent(priceId)}`),
  economyAlerts: () => get<{ alerts: FigureAlert[] }>("/economy/alerts"),
  economyAlertSet: (entity: string, figure: string, on: boolean) => send<{ alerts: FigureAlert[] }>("POST", "/economy/alerts", { entity, figure, on }),
  economyNow: (entity: string) => get<EconNow>("/economy/now", { entity }),
  economyGrid: (o: { set?: string; countries?: string; figures?: string } = {}) => get<EconGrid>("/economy/grid", o),
  economyWorld: () => get<EconWorld>("/economy/world"),
  economyCentralBanks: () => get<CentralBanks>("/economy/central-banks"),
  economyCycles: () => get<EconCycles>("/economy/cycles"),
  economyRevisions: (entity: string) => get<EconRevisions>(`/economy/revisions/${encodeURIComponent(entity)}`),
  economyCountry: (entity: string) => get<EconCountry>(`/economy/country/${encodeURIComponent(entity)}`),
  economyBoard: (figure: string, o: { set?: string; periods?: number; line?: number } = {}) =>
    get<EconBoard>(`/economy/board/${encodeURIComponent(figure)}`, o),
  briefing: (days?: number) => get<Briefing>("/briefing", { days }),
  entityLatest: (id: string, days = 30) => get<EntityLatest>(`/entities/${encodeURIComponent(id)}/latest`, { days }),
  mapEvents: (start: string, end: string) => get<MapEvents>("/map-events", { start, end }),
  newsPreview: (url: string) => get<NewsPreview>("/news/preview", { url }),
  newsAbout: (entity: string, start: string, end: string) =>
    get<{ entity: string; items: NewsArticle[] }>("/news/about", { entity, start, end }),
  newsStats: (entity: string, start: string, end: string) => get<NewsStats>("/news/stats", { entity, start, end }),
  discover: (o: { tab?: DiscoverTab; category?: string; kind?: string; tone?: string; entity?: string; tag?: string; q?: string;
    sort?: string; new?: string; since?: string; until?: string; limit?: number; offset?: number } = {}) => get<DiscoverFeed>("/discover", o),
  discoverMark: (key: string, change: { rating?: number; tags?: string[]; tone?: Tone | null }) =>
    send<{ key: string; rating: number; my_tags: string[]; tone: Tone }>("PUT", `/discover/${encodeURIComponent(key)}`, change),
  discoverNever: (kind: string, on: boolean) => send<{ never: string[] }>("PUT", `/discover-never/${encodeURIComponent(kind)}`, { on }),
  discoverSeen: () => send<{ last_visit: string }>("POST", "/discover-seen"),
  discoverEntity: (entity: string, limit = 5) => get<{ items: Find[]; total: number }>(`/discover-entity/${encodeURIComponent(entity)}`, { limit }),
  discoverRescan: () => send<{ finds: number }>("POST", "/discover-rescan"),
  newsFetch: (force = false) => send<NewsState & { started: boolean }>("POST", `/news/fetch${force ? "?force=true" : ""}`),
  fx: (entity: string, o: { partners?: string; start?: number; end?: number; mode?: "rate" | "index" } = {}) =>
    get<FxData>(`/fx/${encodeURIComponent(entity)}`, o),
  storageList: () => get<StorageItem[]>("/storage-levels"),
  storageSeries: (indicator: string, entity: string, years?: number) =>
    get<StorageSeries>(`/storage-levels/${encodeURIComponent(indicator)}/${encodeURIComponent(entity)}`, { years }),
  storageTotals: (indicator: string, o: { by?: string; group?: string; step?: string; top?: number } = {}) =>
    get<StorageTotals>(`/storage-levels/${encodeURIComponent(indicator)}/totals`, o),
  regions: (country: string, opts: { level?: string; indicator?: string } = {}) =>
    get<Regions>(`/regions/${encodeURIComponent(country)}`, { level: opts.level, indicator: opts.indicator }),
  regionShapes: (parent: string, level?: string) =>
    get<GeoJSON.FeatureCollection>(`/region-shapes/${encodeURIComponent(parent)}`, { level }),
  cropLevels: () => get<CropLevel[]>("/crops/levels"),
  cropTop: (level: string, year?: number | null) => get<CropTop>("/crops/top", { level, year: year ?? undefined }),
  cropWhere: (crop: string, level: string, year?: number | null) =>
    get<CropWhere>(`/crops/where/${encodeURIComponent(crop)}`, { level, year: year ?? undefined }),
  cropPlace: (entity: string) => get<CropPlace>(`/crops/place/${encodeURIComponent(entity)}`),
  regionCountries: () => get<{ entity_id: string; name: string; regions: number; level: string; below: number }[]>("/region-countries"),
  regionFacts: (id: string) => get<RegionFacts>(`/region-facts/${encodeURIComponent(id)}`),
  manualFiles: () => get<ManualFile[]>("/manual-files"),
  scrapers: () => get<Scrapers>("/scrapers"),
  fetchMethods: () => get<FetchWays>("/fetch-methods"),
  webSources: () => get<WebSources>("/web-sources"),
  webQueue: () => get<{ queue: SaveQueue; job: JobBrief; due: WebPage[] }>("/web-sources/queue"),
  webRun: (kind: "scrape" | "check" | "watch" | "weblist", sources?: string[]) => send<Job>("POST", "/web-sources/run", { kind, sources }),
  webOpened: (id: string) => send<{ note: string }>("POST", "/web-sources/opened", { id }),
  webOpenAll: (ids?: string[]) => send<{ opened: number; note: string }>("POST", "/web-sources/open-all", { ids }),
  webStopWatch: () => send<{ stopping: boolean }>("POST", "/web-sources/stop-watch"),
  webLoadArrived: () => send<Job>("POST", "/web-sources/load-arrived"),
  webMove: (source_id: string, url: string, to: string) => send<WebSources>("PUT", "/web-sources/moves", { source_id, url, to }),
  webUnmove: (source_id: string, url: string) =>
    send<WebSources>("DELETE", `/web-sources/moves?${new URLSearchParams({ source_id, url })}`),
  webDismiss: (source_id: string) => send<WebSources>("POST", `/web-sources/finds/${encodeURIComponent(source_id)}/dismiss`),
  webDrop: async (file: File): Promise<{ saved: string; note: string }> => {
    const res = await fetch(`/api/v1/web-sources/drop?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    if (!res.ok) {
      let detail = res.statusText;
      try { const d = (await res.json()).detail; detail = typeof d === "string" ? d : detail; } catch {}
      throw new ApiError(`${res.status}: ${detail}`);
    }
    return res.json();
  },
  myTables: () => get<{ tables: MyTable[]; every: number[] }>("/my-tables"),
  myTablesFind: (url: string) => send<FoundTables>("POST", "/my-tables/find", { url }),
  myTablesFindFile: async (file: File, url = ""): Promise<FoundTables> => {
    const res = await fetch(`/api/v1/my-tables/find-file?${new URLSearchParams({ name: file.name, url })}`, { method: "POST", body: file });
    if (!res.ok) {
      let detail = res.statusText;
      try { const d = (await res.json()).detail; detail = typeof d === "string" ? d : detail; } catch {}
      throw new ApiError(`${res.status}: ${detail}`);
    }
    return res.json();
  },
  myTablesPreview: (page_key: string, spec: TableSpec) => send<TablePreview>("POST", "/my-tables/preview", { page_key, spec }),
  myTablesAdd: (body: { page_key: string; spec: TableSpec; name: string; unit: string; every_days: number; url: string; decimals: number }) =>
    send<{ added: MyTable; note: string }>("POST", "/my-tables", body),
  myTablesEdit: (id: string, change: { name?: string; unit?: string; every_days?: number }) =>
    send<{ tables: MyTable[]; every: number[] }>("PATCH", `/my-tables/${encodeURIComponent(id)}`, change),
  myTablesRead: (id: string) => send<{ note: string }>("POST", `/my-tables/${encodeURIComponent(id)}/read`),
  myTablesDelete: (id: string) => send<{ tables: MyTable[]; every: number[]; note: string }>("DELETE", `/my-tables/${encodeURIComponent(id)}`),
  setFetchMethod: (id: string, method: FetchMethod) => send<FetchWay>("PUT", `/fetch-methods/${encodeURIComponent(id)}`, { method }),
  cities: (q: { country?: string; q?: string; min_population?: number; limit?: number; sort?: string } = {}) =>
    get<{ rows: CityRow[]; note: string | null }>("/cities", q),
  places: (q: { kind?: PlaceKind; country?: string; city?: string; q?: string; limit?: number } = {}) =>
    get<{ rows: PlaceRow[]; note: string | null }>("/places", q),
  city: (id: string) => get<CityDetail>(`/cities/${encodeURIComponent(id)}`),
  cityDistances: (id: string, add: string[] = []) =>
    get<CityDistances>(`/cities/${encodeURIComponent(id)}/distances`, add.length ? { add: add.join(",") } : {}),
  cityScores: (score = "stress", year?: number) => get<CityScores>("/cities/scores", { score, year }),
  cityWikipedia: (id: string) => get<Wikipedia>(`/cities/${encodeURIComponent(id)}/wikipedia`),
  numbeo: (kind: "cities" | "entities", id: string) => get<NumbeoPrices>(`/${kind}/${encodeURIComponent(id)}/numbeo`),
  fetchNumbeo: (kind: "cities" | "entities", id: string, name?: string) =>
    send<NumbeoPrices>("POST", `/${kind}/${encodeURIComponent(id)}/numbeo`, { name: name || null }),
  meta: () => get<Meta>("/meta"),
  aiStatus: () => get<AIStatus>("/ai/status"),
  gpuStatus: () => get<GpuStatus>("/gpu"),
  aiSearch: (question: string, model?: string, query?: string) => send<WebSearch>("POST", "/ai/search", { question, model, query }),
  aiAnswers: (q: { q?: string; entity?: string; indicator?: string; model?: string; limit?: number } = {}) => get<AIAnswer[]>("/ai/answers", q),
  aiPatchAnswer: (id: string, patch: { rating?: -1 | 0 | 1; tags?: string[] | string; note?: string }) => send<AIAnswer>("PATCH", `/ai/answers/${id}`, patch),
  aiDeleteAnswer: (id: string) => send<{ deleted: string }>("DELETE", `/ai/answers/${id}`),
  aiStats: () => get<AIUsage>("/ai/stats"),
  highlights: (q: { q?: string; kind?: string; tag?: string; entity?: string } = {}) =>
    get<{ items: Highlight[]; tags: { tag: string; count: number }[] }>("/highlights", q),
  addHighlight: (item: NewHighlight) => send<Highlight>("POST", "/highlights", item),
  patchHighlight: (id: string, patch: { title?: string; note?: string; tags?: string[] | string }) => send<Highlight>("PATCH", `/highlights/${id}`, patch),
  deleteHighlight: (id: string) => send<{ deleted: string }>("DELETE", `/highlights/${id}`),
  sources: () => get<Source[]>("/sources"),
  datasets: () => get<Dataset[]>("/datasets"),
  checks: () => get<{ check_id: string; kind: string; status: string; detail: string }[]>("/build-checks"),
  entities: (type?: string) => get<Entity[]>("/entities", { type }),
  entity: (id: string) => get<EntityDetail>(`/entities/${encodeURIComponent(id)}`),
  profile: (id: string) => get<ProfileRow[]>(`/entities/${encodeURIComponent(id)}/profile`),
  texts: (id: string, source = "cia_factbook", edition?: number | null) =>
    get<Texts>(`/entities/${encodeURIComponent(id)}/texts`, { source, edition: edition ?? undefined }),
  textHistory: (id: string, key: string, source = "cia_factbook") =>
    get<{ edition: number; field: string; content: string }[]>(`/entities/${encodeURIComponent(id)}/texts/history`, { key, source }),
  wikipedia: (id: string) => get<Wikipedia>(`/entities/${encodeURIComponent(id)}/wikipedia`),
  indicators: () => get<Indicator[]>("/indicators"),
  quality: () => get<QualityList>("/quality"),
  qualitySummary: () => get<QualitySummary>("/quality/summary"),
  setQuality: (id: string, change: { starred?: boolean; grade?: Grade | null }) =>
    send<IndicatorQuality>("PUT", `/quality/${encodeURIComponent(id)}`, change),
  search: (q: string, cities = false) => get<SearchHit[]>("/search", { q, cities: cities ? "true" : undefined }),
  series: (indicator: string, entities: string[], start?: number, end?: number) => batchedSeries(indicator, entities, start, end),
  // With `back`, a country missing that year gets its latest figure from up to `back` years before, with its `year`.
  map: (indicator: string, year: number, back = 0) =>
    get<{ rows: { entity_id: string; value: number; status: string; year?: number }[] }>("/map", back ? { indicator, year, back } : { indicator, year }).then((r) => r.rows),
  memberships: (q: { type?: string; group?: string }) =>
    get<{ group_id: string; group_name: string; member_id: string }[]>("/memberships", q),
  pyramid: (entity: string, year: number) => get<Pyramid>("/pyramid", { entity, year }),
  energyFlow: (entity: string, year?: number, source?: string) =>
    get<EnergyFlow>("/energy-flow", { entity, ...(year ? { year } : {}), ...(source ? { source } : {}) }),
  gridNow: (country: string) => get<GridNow>(`/grid-now/${country}`),
  learn: () => get<LearnPage>("/learn", { t: Date.now() }),
  quiz: (topic?: string, seed?: number, familiar = true) => get<Quiz>("/learn/quiz", { topic, seed, familiar: String(familiar) }),
  quizScore: (topic: string, right: number, asked: number) => send<LearnRecord>("POST", "/learn/quiz/score", { topic, right, asked }),
  guess: (entity: string, indicator: string, hide_from: number) => get<GuessChart>("/learn/guess", { entity, indicator, hide_from }),
  guessCheck: (entity: string, indicator: string, hide_from: number, drawn: [number, number][]) =>
    send<GuessResult>("POST", "/learn/guess", { entity, indicator, hide_from, drawn }),
  consoleTables: () => get<ConsoleTables>("/console/tables"),
  consoleQuery: (sql: string, limit: number) => send<ConsoleResult>("POST", "/console/query", { sql, limit }),
  consoleSave: (name: string, sql: string) => send<SavedQuery[]>("POST", "/console/saved", { name, sql }),
  consoleDrop: (name: string) => send<SavedQuery[]>("DELETE", `/console/saved?name=${encodeURIComponent(name)}`),
  partners: (indicator: string, entity: string, direction: "in" | "out", year?: number, limit = 10) =>
    get<Partners>("/partners", { indicator, entity, direction, year, limit }),
  layouts: () => get<SavedLayout[]>("/layouts"),
  mapBlocs: (groups: string[], month: string) => get<MapBlocs>(`/map/blocs?groups=${encodeURIComponent(groups.join(","))}&month=${month}`),
  mapBorders: (month: string) => get<GeoJSON.FeatureCollection & { note?: string; loaded?: boolean }>(`/map/borders?month=${month}&zoom=3`),
  saveLayout: (name: string, query: string) => send<SavedLayout>("PUT", `/layouts/${encodeURIComponent(name)}`, { query }),
  deleteLayout: (name: string) => send<{ deleted: string }>("DELETE", `/layouts/${encodeURIComponent(name)}`),
  settings: () => get<{ settings: Settings; defaults: Settings; view_only?: boolean }>("/settings"),
  saveSettings: (patch: Partial<Settings>) => send<{ settings: Settings; defaults: Settings }>("PUT", "/settings", patch),
  switchIndicators: (changes: Record<string, boolean>) => send<{ changed: number }>("PUT", "/indicator-switches", changes),
  resetIndicators: () => send<{ reset: boolean }>("DELETE", "/indicator-switches"),
  history: (q: { q?: string; kind?: string; starred?: boolean; since?: string; until?: string; limit?: number } = {}) =>
    get<HistoryEntry[]>("/history", { ...q, starred: q.starred ? "true" : undefined }),
  logHistory: (entry: { kind: HistoryKind; title: string; url?: string; entity?: string; indicator?: string; detail?: string }) =>
    send<{ entry: HistoryEntry | null }>("POST", "/history", entry),
  markHistory: (id: string, mark: { star?: boolean; note?: string }) => send<{ id: string; star: boolean; note: string }>("PATCH", `/history/${id}`, mark),
  clearHistory: (keepStarred = true, before?: string) =>
    send<{ deleted: number }>("DELETE", `/history?keep_starred=${keepStarred}${before ? `&before=${before}` : ""}`),
  popup: (entity: string, indicator: string, year: number) => get<Popup>("/popup", { entity, indicator, year }),
  mapRange: (indicator: string, start?: number, end?: number) => get<MapRange>("/map/range", { indicator, start, end }),
  storage: () => get<Storage>("/storage"),
  freeUp: () => send<{ removed: string[]; freed_bytes: number }>("POST", "/storage/free-up"),
  expiring: (all = false) => get<{ warn_days: number; items: Expiring[] }>("/storage/expiring", { all: all ? "true" : undefined }),
  keepAsIs: (key: string) => send<{ warn_days: number; items: Expiring[] }>("POST", `/storage/expiring/${encodeURIComponent(key)}/keep`),
  refreshLog: () => get<RefreshRun[]>("/refresh-log"),
  builds: () => get<BuildList>("/builds"),
  memoryRuns: () => get<MemoryRuns>("/memory-runs"),
  memoryRun: (file: string) => get<MemoryRun>(`/memory-runs/${encodeURIComponent(file)}`),
  useBuild: (id: string) => send<BuildList>("POST", `/builds/${encodeURIComponent(id)}/use`),
  problems: () => get<Problem[]>("/problems"),
  acceptShrink: (source_id: string) =>
    send<{ source_id: string; vintage: string; at: string }>("POST", `/problems/accept-shrink/${encodeURIComponent(source_id)}`),
  events: (q: EventQuery) => get<EventRow[]>("/events", {
    entities: q.entities?.join(","), members: q.members ? "true" : undefined, kinds: q.kinds?.join(","),
    sources: q.sources?.join(","), start: q.start, end: q.end, min_size: q.min_size, q: q.q, limit: q.limit }),
  numbeoCompare: (q: { year?: number; since?: number } = {}) => get<NumbeoCompare>("/numbeo/compare", q),
  eventKinds: () => get<EventKind[]>("/events/kinds"),
  milestones: () => get<Milestone[]>("/milestones"),
  addMilestone: (m: Partial<Milestone>) => send<Milestone>("POST", "/milestones", m),
  saveMilestone: (id: string, m: Partial<Milestone>) => send<Milestone>("PUT", `/milestones/${id}`, m),
  deleteMilestone: (id: string) => send<{ deleted: string }>("DELETE", `/milestones/${id}`),
  ratios: () => get<Ratio[]>("/ratios"),
  addRatio: (r: Partial<Ratio>) => send<Ratio>("POST", "/ratios", r),
  changeRatio: (id: string, r: Partial<Ratio>) => send<Ratio>("PUT", `/ratios/${id}`, r),
  deleteRatio: (id: string) => send<{ deleted: string }>("DELETE", `/ratios/${id}`),
  voting: (entity: string, compare?: string) => get<Voting>(`/entities/${encodeURIComponent(entity)}/voting`, { compare }),
  crisiswatch: (month?: string) => get<CrisisWatchMonth>("/crisiswatch", { month }),
  newsdeskTop: (limit = 8) => get<NewsdeskStories>(`/newsdesk/top?limit=${limit}`),
  newsdeskMap: () => get<NewsdeskMap>("/newsdesk/map"),
  newsdeskUpdates: (q: { countries?: string[]; war?: string; placed?: boolean; limit?: number } = {}) => get<NewsdeskUpdates>("/newsdesk/updates", {
    countries: q.countries?.join(",") || undefined, war: q.war, placed: q.placed ? "true" : undefined, limit: q.limit }),
  newsdeskHighlights: (country?: string) => get<NewsdeskHighlights>("/newsdesk/highlights", { country }),
  newsdeskPeople: (country: string) => get<NewsdeskPeople>(`/newsdesk/people/${encodeURIComponent(country)}`),
  newsdeskComing: (country?: string) => get<NewsdeskComing>("/newsdesk/coming", { country }),
  newsdeskAbout: (entity: string, limit = 8) => get<NewsdeskStories>(`/newsdesk/about/${encodeURIComponent(entity)}?limit=${limit}`),
  advisories: () => get<AdvisoryWorld>("/advisories"),
  advisory: (entity: string) => get<AdvisoryCountry>(`/advisories/${encodeURIComponent(entity)}`),
  emergencies: (days = 7) => get<{ on: boolean; checks_on: boolean; days: number; codes: Record<string, string>; rows: PlaneEmergency[];
    check_error: string | null; reports_error: string | null; reports_read_at: number | null; opensky_client: boolean }>("/live/emergencies", { days }),
  religion: (year?: number, group?: string, since?: number) => get<Religion>("/religion", { year, group, since }),
  religionLinksMeta: () => get<RelLinksMeta>("/religion/links/meta"),
  religionLinks: (measure: string, outcome: string, account: string, lo: number, hi: number) =>
    get<RelLinks>("/religion/links", { measure, outcome, account, lo, hi }),
  religionLinksGrid: (account: string, lo: number, hi: number, outcomes?: string) =>
    get<RelLinksGrid>("/religion/links/grid", { account, lo, hi, outcomes }),
  religionScan: (measure: string, account: string, lo?: number, hi?: number) => get<RelScan>("/religion/scan", { measure, account, lo, hi }),
  religionScanFigure: (indicator: string, account?: string) => get<RelScanFigure>("/religion/scan/figure", { indicator, account }),
  religionLinksSplits: (measure: string, account: string, lo: number, hi: number) =>
    get<RelLinksSplits>("/religion/links/splits", { measure, account, lo, hi }),
  religionConflicts: () => get<RelConflicts>("/religion/conflicts"),
  entityReligionFighting: (id: string) => get<RelFighting>(`/entities/${encodeURIComponent(id)}/religion-fighting`),
  entityReligion: (id: string) => get<EntityReligion>(`/entities/${encodeURIComponent(id)}/religion`),
  languages: (lang?: string, top?: number) => get<Languages>("/languages", { lang, top }),
  crises: (kind?: string, start?: number, entity?: string) => get<Crises>("/crises", { kind, start, entity }),
  entityLanguages: (id: string) => get<EntityLanguages>(`/entities/${encodeURIComponent(id)}/languages`),
  zones: () => get<Zone[]>("/zones"),
  beyondOthers: () => get<BeyondOther[]>("/beyond/others"),
  relationships: (q: { label?: string; domain?: string; group?: string; q?: string; indicator?: string; drivers?: boolean;
    hide_same?: boolean; first?: boolean; hide_same_source?: boolean; built?: BuiltFilter; lag?: number; limit?: number; offset?: number }) =>
    get<RelationList>("/relationships", { ...q, built: q.built && q.built !== "last" ? q.built : undefined, drivers: q.drivers ? "true" : undefined, first: q.first ? "true" : undefined,
      hide_same: q.hide_same === false ? "false" : undefined, hide_same_source: q.hide_same_source ? "true" : undefined }),
  climate: () => get<ClimateOverview>("/climate"),
  ranked: (indicator: string, keys: string) => get<Ranked>(`/look/ranked/${encodeURIComponent(indicator)}?keys=${encodeURIComponent(keys)}`),
  recovery: (indicator: string, keys: string) => get<Recovery>(`/look/recovery/${encodeURIComponent(indicator)}?keys=${encodeURIComponent(keys)}`),
  landCover: (entity: string) => get<LandCover>(`/look/land-cover/${encodeURIComponent(entity)}`),
  hazards: (entity: string) => get<Hazards>(`/hazards/${encodeURIComponent(entity)}`),
  landMix: (entity: string) => get<LandMix>(`/look/land-mix/${encodeURIComponent(entity)}`),
  transportHeads: (home: string) => get<HeadTileData[]>(`/transport/heads?home=${encodeURIComponent(home)}`),
  // A port's ship calls and cargo each month (IMF PortWatch), an airport's passengers and freight each
  // year (by its codes), and the PortWatch port nearest a place (for a World Port Index dot).
  portMonths: (id: string) => get<PortMonths>(`/transport/port/${encodeURIComponent(id)}`),
  airportYears: (codes: string[]) => get<AirportYears>(`/transport/airport?${codes.map((c) => `code=${encodeURIComponent(c)}`).join("&")}`),
  portNear: (lat: number, lon: number) => get<{ id: string; name: string | null; km: number } | null>("/transport/port-near", { lat, lon }),
  countryPorts: (entity: string) => get<CountryPorts>(`/transport/ports/${encodeURIComponent(entity)}`),
  climateHeadlines: (keys: string, more = "") => get<ClimateHeadlines>(`/climate/headlines?keys=${encodeURIComponent(keys)}${more ? `&with=${encodeURIComponent(more)}` : ""}`),
  climateCountry: (id: string) => get<ClimateCountry>(`/climate/country/${encodeURIComponent(id)}`),
  climateEnso: () => get<ClimateEnso>("/climate/enso"),
  climateStorms: () => get<ClimateStorms>("/climate/storms"),
  climateLive: () => get<ClimateLive>("/climate/live"),
  climatePolicy: () => get<ClimatePolicy>("/climate/policy"),
  climatePledges: (id: string) => get<Pledges>(`/climate/pledges/${encodeURIComponent(id)}`),
  climateZones: () => get<ZonesInfo>("/climatezones"),
  climateZonesCountry: (id: string, scenario?: string) => get<ZonesCountry>(`/climatezones/country/${encodeURIComponent(id)}`, { scenario }),
  pollution: () => get<PollutionPage>("/pollution"),
  transport: () => get<TransportPage>("/transport"),
  transportCountry: (id: string) => get<TransportCountry>(`/transport/country/${encodeURIComponent(id)}`),
  pressurePlaces: (o: { entity?: string; end?: string; weeks?: number } = {}) => get<PressurePlace[]>("/transport/pressure/places", o),
  pressure: (kind: string, id: string, event?: string) =>
    get<PressureDetail>(`/transport/pressure/${kind}/${encodeURIComponent(id)}${event ? `?event=${encodeURIComponent(event)}` : ""}`),
  pressureImpacts: (o: { entity?: string; hazard?: string; since?: number; kind?: string; all?: boolean; limit?: number } = {}) => {
    const p = new URLSearchParams();
    if (o.entity) p.set("entity", o.entity);
    if (o.hazard) p.set("hazard", o.hazard);
    if (o.since) p.set("since", String(o.since));
    if (o.kind) p.set("kind", o.kind);
    if (o.all) p.set("clear", "false");
    if (o.limit) p.set("limit", String(o.limit));
    return get<PressureImpact[]>(`/transport/impacts?${p}`);
  },
  pressurePatterns: () => get<PressurePatterns>("/transport/patterns"),
  goodsCountries: () => get<GoodsCountry[]>("/transport/goods/countries"),
  goodsPorts: (entity: string) => get<GoodsPort[]>(`/transport/goods/ports/${encodeURIComponent(entity)}`),
  goodsFor: (portId: string) => get<string[]>(`/transport/goods/for/${encodeURIComponent(portId)}`),
  goodsPort: (key: string) => get<GoodsPortDetail>(`/transport/goods/port/${encodeURIComponent(key)}`),
  pressureSpan: () => get<{ first: string | null; last: string | null }>("/transport/pressure/span"),
  portCauses: (o: { ports?: string[]; entity?: string; years?: number } = {}) => {
    const q = new URLSearchParams();
    (o.ports ?? []).forEach((p) => q.append("port", p));
    if (o.entity) q.set("entity", o.entity);
    if (o.years) q.set("years", String(o.years));
    return get<PortCauses>(`/transport/pressure/causes${q.toString() ? `?${q}` : ""}`);
  },
  strikeWatch: () => get<StrikeWatch>("/transport/strike-watch"),
  riskWatch: (q: Record<string, string | number | undefined>) => get<RiskWatch>("/transport/watch", q),
  pressureCountry: (entity: string) => get<PressureCountry>(`/transport/pressure-country/${encodeURIComponent(entity)}`),
  chokepoint: (id: string, start?: number) => get<ChokepointSeries>(`/transport/chokepoint/${encodeURIComponent(id)}${start ? `?start=${start}` : ""}`),
  tourism: () => get<TourismPage>("/tourism"),
  tourismCountry: (id: string) => get<TourismCountry>(`/tourism/country/${encodeURIComponent(id)}`),
  pollutionCountry: (id: string) => get<PollutionCountry>(`/pollution/country/${encodeURIComponent(id)}`),
  nature: () => get<NaturePage>("/nature"),
  natureCountry: (id: string) => get<NatureCountry>(`/nature/country/${encodeURIComponent(id)}`),
  protectedAreas: (b: { west: number; south: number; east: number; north: number; limit?: number }) =>
    get<GeoJSON.FeatureCollection>("/nature/protected", b),
  sectors: () => get<SectorList>("/sectors"),
  sectorsOverview: () => get<SectorOverview>("/sectors/overview"),
  sectorsLeaders: (every = false, year?: number) =>
    get<MineralLeaders>(`/sectors/leaders?every=${every}${year ? `&year=${year}` : ""}`),
  sectorMines: (p: { metal?: string; country?: string; status?: string; q?: string; sort?: string; limit?: number }) =>
    get<MineList>("/sectors/mines", p),
  mineLeadTimes: () => get<MineLeadTimes>("/sectors/mine-lead-times"),
  sectorIndicators: (ids: string[]) => get<Indicator[]>("/indicators/sector", { ids: ids.join(",") }),
  sectorChoices: () => get<SectorChoices>("/sectors/measure/choices"),
  sectorRoutes: (indicator: string, year: number | null, entity?: string | null) =>
    get<SectorMapRoutes>("/sectors/measure/routes", { indicator, ...(year ? { year } : {}), ...(entity ? { entity } : {}) }),
  sectorPopup: (indicator: string, entity: string) => get<SectorMapPopup>("/sectors/measure/popup", { indicator, entity }),
  sectorPrices: () => get<PricesTable>("/sectors/prices"),
  sectorPriceSeries: (ids: string[]) => get<PriceSeries>("/sectors/prices/series", { ids: ids.join(",") }),
  sectorPriceDrill: (id: string, year?: number) => get<PriceDrill>(`/sectors/prices/${encodeURIComponent(id)}/drill`, { year }),
  sectorPriceTrade: (id: string) => get<PriceTrade>(`/sectors/prices/${encodeURIComponent(id)}/trade`),
  sectorGlossary: () => get<{ term: string; text: string }[]>("/sectors/glossary"),
  sectorFind: (q: string) => get<SectorFind>("/sectors/find", { q }),
  sector: (id: string, q: { year?: number; country?: string } = {}) => get<SectorDetail>(`/sectors/${encodeURIComponent(id)}`, q),
  sectorsByCountry: (q: { country?: string; year?: number; since?: number }) => get<SectorsByCountry>("/sectors/by-country", q),
  relationPair: (x: string, y: string) => get<RelationDetail>("/relationships/pair", { x, y }),
  relationFair: (x: string, y: string, account: string, lo: number, hi: number) => get<RelLinks>("/relationships/fair", { x, y, account, lo, hi }),
  eventLinks: (q: { kind?: string; indicator?: string; built_in?: boolean; diverging?: boolean }) =>
    get<{ scan: RelationScan | null; total: number; rows: EventLink[] }>("/relationships/events",
      { ...q, built_in: q.built_in ? "true" : undefined, diverging: q.diverging ? "true" : undefined }),
  drivers: () => get<Driver[]>("/drivers"),
  addDriver: (driver: string, target: string) => send<Driver>("POST", "/drivers", { driver, target }),
  deleteDriver: (id: string) => send<{ deleted: string }>("DELETE", `/drivers/${encodeURIComponent(id)}`),
  keys: () => get<ApiKey[]>("/keys"),
  setKey: (env: string, value: string) => send<{ env: string; set: boolean; file: string }>("PUT", `/keys/${env}`, { value }),
  todo: () => get<TodoList>("/todo"),
  todoKeys: () => get<{ keys: string[] | null; working?: boolean }>("/todo/keys"),
  findStatus: () => get<FindStatus>("/find/status"),
  findSearch: (q: string, country: string | null, filters: string[], offset = 0, sort: "relevance" | "quality" = "relevance") => {
    const qs = new URLSearchParams({ q, offset: String(offset), sort });
    if (country) qs.set("country", country);
    for (const f of filters) qs.append("f", f);
    return get<FindResult>(`/find/search?${qs}`);
  },
  findSimilar: (id: string) => get<{ items: FoundDataset[] }>(`/find/similar/${encodeURIComponent(id)}`),
  findDownload: (id: string, n: number) => send<{ path: string; folder: string; bytes: number; name: string }>("POST", "/find/download", { id, n }),
  findWish: (dataset: FoundDataset, note = "") => send<{ items: DataWish[] }>("POST", "/find/wishes", { dataset, note }),
  findUnwish: (id: string) => send<{ items: DataWish[] }>("DELETE", `/find/wishes/${encodeURIComponent(id)}`),
  todoMark: (key: string, action: "done" | "snooze" | "clear", days?: number) =>
    send<TodoList>("PUT", `/todo/${encodeURIComponent(key)}`, { action, days }),
  inbox: () => get<InboxState>("/inbox"),
  inboxAssign: (name: string, source_id: string) => send<{ filed: unknown; job: Job }>("POST", "/inbox/assign", { name, source_id }),
  job: () => get<Job>("/jobs"),
  startJob: (kind: Job["kind"], sources?: string[]) => send<Job>("POST", "/jobs", { kind, sources }),
  addressCheck: () => get<AddressCheck>("/address-check"),
  guide: () => get<{ labels: Record<GuideHow, string>; subjects: string[]; sources: GuideRow[] }>("/guide"),
  guideSource: (id: string) => get<GuideSource>(`/guide/${encodeURIComponent(id)}`),
  sourceHealth: () => get<{ sources: SourceHealth[]; off: string[] }>("/source-health"),
  sourceChanges: () => get<SourceChanges>("/source-changes"),
  quietNotes: () => get<QuietNotes>("/source-changes/notes"),
  quietEnded: (id: string, ended: boolean) => send<{ id: string; ended: boolean }>("PUT", "/source-changes/ended", { id, ended }),
  letThrough: (sid: string) => send<{ source_id: string; vintage: string }>("POST", `/source-changes/let-through/${encodeURIComponent(sid)}`),
  changeSeen: (sid: string) => send<{ source_id: string }>("POST", `/source-changes/seen/${encodeURIComponent(sid)}`),
  lastNight: () => get<{ run: LastNight | null }>("/refresh/last-night"),
  problemReport: (what?: string) => send<{ text: string }>("POST", "/problem-report", { what: what ?? "" }),
  speed: (days = 7) => get<SpeedSummary>("/speed", { days }),
  speedSweeps: () => get<{ sweeps: SpeedSweep[] }>("/speed/sweeps"),
  speedSweepStart: () => send<SpeedSweepStatus>("POST", "/speed/sweep"),
  speedSweepStatus: () => get<SpeedSweepStatus>("/speed/sweep/status"),
  speedSweepStop: () => send<SpeedSweepStatus>("POST", "/speed/sweep/stop"),
  speedSweepAdd: (id: string, rows: SpeedSweepRow[], how?: string) => send<{ id: string; rows: number }>("POST", `/speed/sweep/${id}/add`, { rows, how }),
  speedInside: (path: string, process?: string) => send<SpeedInside>("POST", `/speed/inside${process ? `?process=${encodeURIComponent(process)}` : ""}`, { path }),
  speedProcesses: () => get<ApiProcesses>("/speed/processes"),
  selfcheckHistory: () => get<{ checks: PastCheck[]; weekly: boolean }>("/selfcheck/history"),
  selfcheckSave: (rows: SelfCheckRow[], ok: number) => send<{ counts: PastCheck["counts"] }>("POST", "/selfcheck/save", { rows, ok }),
  upkeep: () => get<Upkeep>("/upkeep"),
  setSchedule: (on: boolean, often: string, day: string, time: string, wake?: boolean) =>
    send<{ ok: boolean; message: string; schedule: Upkeep["schedule"] }>("PUT", "/upkeep/schedule", { on, often, day, time, wake }),
  laws: () => get<LawRule[]>("/laws"),
  lawMap: (indicator: string, year?: number) => get<LawMap>(`/laws/${encodeURIComponent(indicator)}`, { year }),
  entityLaws: (entity: string) => get<EntityLaws>(`/entities/${encodeURIComponent(entity)}/laws`),
  around: (q: { indicator: string; event_id?: string; entity?: string; kind?: string; subkind?: string; q?: string;
    before?: number; after?: number; compare?: string; mode?: string; min_size?: number }) => get<Around>("/around", q),
  whatif: (entity: string, l: WhatIfLevers) => get<WhatIf>("/whatif", { entity, ...l }),
  trackRecord: (indicator: string, entity?: string, source = "imf_weo") => get<TrackRecord>("/track-record", { indicator, entity, source }),
  compareForecasters: (indicator: string, entity?: string) =>
    get<{ indicator: string; entity: string | null; forecasters: Forecaster[] }>("/track-record/compare", { indicator, entity }),
  forecast: (indicator: string, entity: string, horizon: number, official = true) =>
    get<Forecast>("/forecast", { indicator, entity, horizon, official: official ? "true" : "false" }),
  forecastScores: (part: string) => get<ScoresPart>("/forecast-scores", { part }),
  forecastScoresState: () => get<ScoresState>("/forecast-scores/state"),
  forecastLeague: () => get<{ rows: LeagueRow[] }>("/forecast-scores/league"),
  forecastSignals: () => get<SignalsSummary>("/forecast-scores/signals"),
  topics: () => get<Topic[]>("/topics"),
  topic: (id: string) => get<Topic>(`/topics/${id}`),
  ranking: (indicator: string, year?: number) => get<Ranking>(`/indicators/${indicator}/ranking`, { year }),
  indicatorChange: (indicator: string, p: { start?: number; end?: number; among?: string; min_people?: number; keep?: string }) =>
    get<IndicatorChange>(`/indicators/${indicator}/change`, p),
  comparedIndicators: () => get<ComparedIndicator[]>("/sources/indicators"),
  compareSources: (indicator: string, entity: string) => get<SourceComparison>("/sources/compare", { indicator, entity }),
  longOverview: () => get<LongOverview>("/long"),
  longSizes: (powers?: string[]) => get<LongSize[]>("/long/sizes", { powers: powers?.join(",") }),
  longPower: (id: string) => get<LongPowerCard>(`/long/power/${encodeURIComponent(id)}`),
  longShape: (key: string) => get<GeoFeature>(`/long/shape/${encodeURIComponent(key)}`),
  longExpansion: (id: string) => get<GeoCollection>(`/long/power/${encodeURIComponent(id)}/expansion`),
  longWorld: (year: number, geometry = true) => get<GeoCollection>("/long/world", { year, geometry: geometry ? undefined : "false" }),
  firstPeoples: () => get<FirstPeoples>("/first-peoples"),
  longShapes: (keys: string[]) => send<Record<string, GeoJSON.Geometry>>("POST", "/long/shapes", { keys }),
  longRuled: (step = 10) => get<LongRuled>("/long/ruled", { step }),
  longSeries: (entities: string[], series: string[], start?: number, end?: number) =>
    get<LongLine[]>("/long/series", { entities: entities.join(","), series: series.join(","), start, end }),
  longRegions: () => get<LongRegionPop[]>("/long/regions"),
  longEvents: (q: { start?: number; end?: number; kind?: string; region?: string; entity?: string; bbox?: string; limit?: number; min_links?: number } = {}) =>
    get<LongEvent[]>("/long/events", q),
  longEventWikipedia: (url: string) => get<Wikipedia>("/long/event-wikipedia", { url }),
  historicPlace: (id: string) => get<HistoricPlace>(`/heritage/place/${encodeURIComponent(id)}`),
  historicPhotos: (id: string) => get<HistoricPhotos>(`/heritage/photos/${encodeURIComponent(id)}`),
  historicOutline: (id: string) => get<{ geometry: GeoJSON.Geometry | null }>(`/heritage/outline/${encodeURIComponent(id)}`),
  longHere: (bbox: number[], year: number, window: number, kind?: string) =>
    get<LongHere>("/long/here", { bbox: bbox.map((v) => v.toFixed(1)).join(","), year, window, kind: kind || undefined }),
  longRulers: (year: number, most = 6, states?: string[]) => get<LongStateRulers[]>("/long/rulers", { year, most, states: states?.join(",") }),
  longVoyages: (power?: string) => get<LongVoyage[]>("/long/voyages", { power }),
  longFactors: (start = 1500, step = 10) => get<LongFactors>("/long/factors", { start, step }),
  longThenNow: (measure: string, powers?: string[]) => get<LongThenNow>("/long/thenandnow", { measure, powers: powers?.join(",") }),
  longCycle: (entities?: string[]) => get<LongCycle>("/long/cycle", { entities: entities?.join(",") }),
  longWikipedia: (id: string) => get<Wikipedia>(`/long/wikipedia/${encodeURIComponent(id)}`),
  longCountry: (id: string) => get<LongCountry>(`/long/country/${encodeURIComponent(id)}`),
  divergence: (q: { indicator?: string; entity?: string; flagged?: boolean; limit?: number }) =>
    get<Divergence[]>("/sources/divergence", { ...q, flagged: q.flagged ? "true" : undefined }),
  sureKinds: () => get<SureKinds>("/sure/kinds"),
  sure: (indicator: string, entity: string, year?: number) => get<SureFigure>("/sure", { indicator, entity, year }),
  sureMarks: (indicator: string) => get<SureMarks>("/sure/marks", { indicator }),
  sureRange: (indicator: string, entity: string) => get<SureRange>("/sure/range", { indicator, entity }),
  sureSummary: (yearFrom?: number) => get<SureSummary>("/sure/summary", { year_from: yearFrom }),
};

// ----------------------------------------------------------------------------- how sure is a figure
export type SureMark = "solid" | "some" | "disputed" | "differ" | "one";
export type SureKind = { id: string; name: string; why: string; countries?: string[] | null };
export type SureKinds = {
  kinds: Record<string, SureKind>; differ: Record<string, string>;
  disputes: Record<string, Record<string, string>>; // indicator -> country ("*" every one) -> why
  marks: Record<SureMark, string>;
};
export type SureFigure = {
  indicator: string; entity: string; year: number | null; unit: string; decimals: number;
  mark: SureMark; data_mark: SureMark; gap: number | null; in_points: boolean;
  sources: { source_id: string; name: string; value: number; repeats: string | null; repeats_name: string | null }[];
  source_count: number; dispute: string | null; differ: string | null; kind: SureKind | null;
};
export type SureMarks = {
  indicator: string; marks: Record<string, Record<string, string>>; // entity -> year -> letter (s m d f o)
  disputes: Record<string, string>; kind: SureKind | null; differ: string | null;
};
export type SureRange = { indicator: string; entity: string; years: [number, number, number, SureMark][] };
export type SureMeasure = {
  indicator_id: string; name: string; unit: string; domain: string; in_points: boolean;
  sources: { source_id: string; name: string }[]; countries: number; median_gap: number | null; over_20: number;
  counts: Record<SureMark, number>; differ: string | null; kind: SureKind | null;
  top: { entity_id: string; name: string; year: number; gap: number; mark: SureMark; values: [string, number, string | null][] }[];
};
export type SureSummary = { measures: SureMeasure[]; check: { indicator_id: string; name: string; why: string }[]; year_from: number };

// ----------------------------------------------------------------------------- public API (Settings > API access)
export type PublicKey = { id: string; name: string; start: string; made: string; last_used: string | null; today: number; total: number; daily_limit: number | null };
export type ApiCall = { at: string; who: string; from: string; path: string; query: string; status: number };
export type ApiAccess = { on: boolean; daily_limit: number; keys: PublicKey[]; recent: ApiCall[]; local: boolean; mcp_command: string };
export const apiAccess = {
  get: () => get<ApiAccess>("/api-access"),
  make: (name: string) => send<{ id: string; name: string; key: string }>("POST", "/api-access/keys", { name }),
  revoke: (id: string) => send<{ ok: boolean }>("DELETE", `/api-access/keys/${id}`),
};

export type CityLeg = { city_id: string; name: string; country_id: string; country: string | null; lat: number; lon: number;
  timezone: string | null; population: number; kind: "key" | "added" | "nearest"; km: number; bearing: number };
export type CityDistances = { city: { city_id: string; name: string; country_id: string; lat: number; lon: number; timezone: string | null };
  key: CityLeg[]; added: CityLeg[]; nearest: CityLeg[]; key_names: string[]; missing: string[] };

// The Learn page (learn.yaml) and the Data console.
export type TourStop = { path: string; target?: string; text: string };
export type Tour = { id: string; name: string; stops: TourStop[] };
export type GuessPreset = { entity: string; indicator: string; hide_from: number; ask: string };
export type LearnRecord = { guesses: { entity: string; indicator: string; hide_from: number; score: number; at: string }[];
  quiz: { topic: string; right: number; asked: number; at: string }[] };
export type LearnPage = { topics: { id: string; name: string; indicators: string[] }[]; guesses: GuessPreset[]; tours: Tour[]; record: LearnRecord };
export type QuizQuestion = { kind: "higher" | "top" | "risefall"; question: string; year: number; from_year?: number; country?: string;
  choices: { id: string; label: string; value: number | null }[]; answer: string; values?: [number, number][];
  indicator_id: string; indicator: string; unit: string; decimals: number; source_id: string | null };
export type Quiz = { seed: number; topic: string; questions: QuizQuestion[]; topics: { id: string; name: string }[] };
export type GuessChart = { entity_id: string; name: string; indicator_id: string; indicator: string; unit: string; decimals: number | null;
  source_id: string; hide_from: number; first: number; last: number; shown: [number, number][]; y_min: number; y_max: number };
export type GuessResult = { score: number; years: number; gap: number | null; actual: [number, number][] };
export type SavedQuery = { name: string; sql: string; at: string };
export type ConsoleTables = { tables: { table: string; columns: { name: string; type: string }[] }[]; saved: SavedQuery[]; max_rows: number };
export type ConsoleResult = { columns: string[]; rows: (string | number | boolean | null)[][]; more: boolean; limit: number };

// Land > Top crops: the crop on the most land in each place.
export type CropLevel = { level: string; label: string; places: number; years: number[]; source: string };
export type CropShare = { crop: string; ha: number; share: number | null };
export type CropTop = {
  level: string; label: string; year: number | null; years: number[]; unit: string; source: string; note: string;
  places: { id: string; name: string; total_ha: number; top: CropShare[] }[];
  crops: { id: string; name: string; color: string; top_in: number; ha: number }[];
};
export type CropWhere = { crop: string; name: string; color: string; level: string; year: number | null;
  values: Record<string, { ha: number; share: number | null; rank: number }> };
export type CropPlace = { entity_id: string; level: string; years: number[]; source: string;
  crops: { id: string; name: string; color: string; ha: Record<string, number> }[] };
