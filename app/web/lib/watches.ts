// Satellite watches (Satellite > Dark ships, Disasters and events, Buildings and land, Field watch):
// possible dark ships, ships gone silent at sea, disasters and events with before and after pictures,
// possible new buildings and bare ground, your fields' greenness, and your marks on the finds.

import { get, send } from "@/lib/api";
import { openAsk, toast, type AskPart } from "@/lib/ai";
import type { Source } from "@/lib/thennow";

export type Confidence = "high" | "medium" | "low";
type Fc<P> = { type: "FeatureCollection"; features: { type: "Feature"; geometry: { type: string; coordinates: number[] }; properties: P }[];
  note?: string | null; error?: string; count?: number; attribution?: string };

export type RadarSpot = { id: string; kind: "radar" | "optical"; when: string; length_m: number | null; speed_kn: number | null; score: number | null;
  matched: boolean; gfw_matched: boolean | null; our_match: { mmsi: number; name: string | null; km: number; minutes: number } | null;
  confidence: Confidence | null; reasons: string; others_near: number; name: string | null; mmsi: string | null; flag: string | null; colour: string; cell?: boolean; count?: number };
export type Silence = { id: string; mmsi: number; name: string | null; last_heard: string; heard_again: string | null; jump_km: number | null;
  silent_hours: number; others_near: number; confidence: Confidence; reasons: string; colour: string };
export type Mark = { kind: string; mark: "yes" | "no"; at: string; confidence?: string; label?: string };
export type WatchRate = { kind: string; confidence: string | null; yes: number; no: number; right_pct: number | null };

const box = (b: number[]) => ({ west: b[0], south: b[1], east: b[2], north: b[3] });
export const radarSpots = (b: number[], days = 14) => get<Fc<RadarSpot> & { unmatched?: number; from?: string; to?: string }>("/watch/radar-ships", { ...box(b), days });
export const wentDark = (b: number[], days = 7) => get<Fc<Silence>>("/watch/went-dark", { ...box(b), days });
export const watchMarks = () => get<{ marks: Record<string, Mark>; hit_rates: WatchRate[] }>("/watch/marks");
export type MarkKind = "radar" | "dark" | "slick" | "event" | "built" | "gone" | "bare" | "field" | "region" | "official" | "heat" | "meet" | "lights" | "crop" | "mine" | "zone" | "project" | "yard";
export const setWatchMark = (kind: MarkKind, id: string, mark: "yes" | "no" | null, about: Record<string, unknown> = {}) =>
  send<Mark | Record<string, never>>("POST", "/watch/marks", { kind, id, mark, ...about });

// ----------------------------------------------------------------------------- disasters and events
export type EventRow = { source: "ems" | "gdacs"; id: string; label: string; name: string; kind: string; category?: string; when: string;
  lon: number | null; lat: number | null; alert?: string; country?: string; iso3?: string; countries?: string[]; page?: string; about?: string;
  closed?: boolean; severity?: string };
export type EmsLayer = { id: string; what: string; label: string; draw: "fill" | "line" | "point"; colour: string; tiles: string; source_layer: string };
export type EmsCount = { group: string; thing: string | null; total: number | string | null; affected: number | null; unit: string };
export type EmsProduct = { type: string; label: string; monitoring: number; delivered: string; download: string | null;
  pictures: { sensor: string; kind: string; detail: string; taken: string }[]; layers: EmsLayer[]; counts: EmsCount[] };
export type EmsArea = { name: string; number: number; bbox: number[] | null; products: EmsProduct[] };
export type Ems = { code: string; name: string; about: string; category: string; sub: string; event_time: string; when: string; gdacs: string | null;
  countries: string[]; lon: number | null; lat: number | null; bbox: number[] | null; stats: Record<string, number | string>; areas: EmsArea[];
  report: string | null; download_all: string | null; page: string; attribution: string };
export type EventPicture = { id: string; kind: "sentinel-2" | "sentinel-1" | "truecolour" | "night" | "maxar"; side: "before" | "after"; when: string;
  label: string; maxzoom: number; ai: boolean; attribution: string; event?: string; new?: boolean; store?: string; radar?: boolean; metres?: number };
export type MaxarEvent = { id: string; title: string; page: string; about?: string; first?: string | null; last?: string | null; box?: number[] | null;
  centre?: number[] | null; pictures?: number; first_seen?: string | null; new?: boolean; store?: string; who?: string };
export type MaxarStatus = { state: string; error?: string | null; checked?: string | null; events?: number };
export type Unosat = { id: string; title: string; when: string; countries: string[]; damage: boolean; page: string; files: { name: string; format: string; url: string }[] };

export const eventList = (months = 6) => get<{ rows: EventRow[]; notes: string[]; attribution: string }>("/watch/events", { months });
export const emsActivation = (code: string) => get<Ems>(`/watch/ems/${encodeURIComponent(code)}`);
export const unosatList = (iso3?: string) => get<{ rows: Unosat[]; error?: string; attribution?: string }>("/watch/unosat", iso3 ? { country: iso3 } : {});
export const maxarList = () => get<{ rows: MaxarEvent[]; status?: MaxarStatus; error?: string | null }>("/watch/maxar");
export const maxarCheckNow = () => send<MaxarStatus>("POST", "/watch/maxar/check", {});
export const eventPictures = (lon: number, lat: number, day: string) =>
  get<{ lon: number; lat: number; day: string; pictures: EventPicture[]; notes: string[] }>("/watch/pictures", { lon: lon.toFixed(3), lat: lat.toFixed(3), day });

const origin = () => (typeof location !== "undefined" ? location.origin : "");

// The pictures as sources for the Then and now slider.
export function pictureSources(pics: EventPicture[]): Source[] {
  return pics.map((p) => ({ id: `event:${p.id}`, kind: "event" as const, label: `${p.side === "before" ? "Before" : "After"} · ${p.label}`, year: +p.when.slice(0, 4),
    ai: p.ai, tiles: `${origin()}/api/v1/watch/pic/{z}/{x}/{y}?src=${encodeURIComponent(p.id)}`, maxzoom: p.maxzoom, attribution: p.attribution, date: p.when,
    ...(p.kind === "maxar" ? { minzoom: 11, metres: p.metres ?? 0.5 } : p.kind.startsWith("sentinel") ? { metres: 10 } : {}) }));
}

// The first pair: the clearest Sentinel-2 before and after (else radar, else NASA's daily picture).
export function eventPair(pics: EventPicture[]): [string, string] | null {
  const pick = (side: "before" | "after") => {
    const mine = pics.filter((p) => p.side === side);
    const order = ["sentinel-2", "sentinel-1", "truecolour", "night"];
    for (const k of order) {
      const ks = mine.filter((p) => p.kind === k);
      if (ks.length) return side === "before" ? ks[ks.length - 1] : ks[0];
    }
    return null;
  };
  const a = pick("before"), b = pick("after");
  return a && b ? [`event:${a.id}`, `event:${b.id}`] : null;
}

// What changed? with two event pictures: both pictures side by side to the Ask AI box.
export async function askEventChange(lon: number, lat: number, zoom: number, a: Source, b: Source, about: string, model?: string | null) {
  toast("Getting both pictures…");
  let p: { picture: string; km: number };
  try {
    p = await send<{ picture: string; km: number }>("POST", "/watch/pair", { lon, lat, zoom: Math.round(zoom),
      a: { id: a.id.replace(/^event:/, ""), label: a.label }, b: { id: b.id.replace(/^event:/, ""), label: b.label } });
  } catch (e) {
    toast(`No pictures: ${String((e as Error).message || e).replace(/^\d+: /, "")}`);
    return;
  }
  const where = `${Math.abs(lat).toFixed(4)}°${lat < 0 ? "S" : "N"} ${Math.abs(lon).toFixed(4)}°${lon < 0 ? "W" : "E"}`;
  const parts: AskPart[] = [{ key: "where", kind: "page", label: "The two pictures",
    text: `Two satellite pictures of the same place side by side, about ${p.km} km across each, north up, centred at ${where}. LEFT (before): ${a.label}. RIGHT (after): ${b.label}.` },
  { key: "event", kind: "data", label: "The event", text: about }];
  openAsk({ title: `What changed? ${where}`, parts, picture: async () => p.picture, pictureTitle: "the two pictures", model: model ?? undefined, search: false,
    question: "What changed between the left (before) and right (after) pictures that fits this event: flooding, burnt land, damaged or missing buildings, "
      + "landslides, smoke, lights out? Say roughly how much of the picture each covers and how sure you are. Say if the pictures differ only in cloud, "
      + "season, light or detail, and don't claim damage you can't see." });
}

// ----------------------------------------------------------------------------- buildings and land
export type LandPatch = { id: string; kind: "built" | "gone" | "bare"; label: string; lon: number; lat: number; ha: number; year: number; years_held: number;
  was: string | null; confidence: Confidence; reasons: string; colour: string };
export type LandLook = { state: "done" | "working" | "failed" | "too_big" | "off"; error?: string; done?: number; of?: number;
  box?: number[]; squares?: number; read?: number; missing?: number; years?: { year: number; built_ha: number; added_ha: number | null }[];
  patches?: LandPatch[]; counts?: Record<string, number>; worked_out?: string; attribution?: string };
export const landLook = (b: number[]) => get<LandLook>("/watch/land", box(b.map((v) => Math.round(v * 1000) / 1000)));
export type LinzRow = { district: string; day: string; total: number | null; changed_12m: number | null; year_ago: number | null; growth: number | null;
  history: { day: string; total: number | null }[] };
export const linzBuildings = (start = false) =>
  get<{ rows: LinzRow[]; checked: string | null; state: string; has_key: boolean; error?: string; attribution?: string }>("/watch/linz-buildings", start ? { start: "true" } : {});

// ----------------------------------------------------------------------------- field watch
export type FieldFlag = { flag: "bare" | "greener" | "drop"; label: string; confidence: Confidence; reasons: string };
export type FieldRow = { id: string; name: string; lon: number; lat: number; ha: number; added: string; geometry: GeoJSON.Polygon; checked: string | null;
  last: string | null; latest: { day: string; ndvi: number; usual: number | null } | null; flags: FieldFlag[]; note: string | null; clear: number; cloudy: number };
export type FieldDetail = FieldRow & { line: { day: string; ndvi: number; usual: number | null }[]; past: { day: string; ndvi: number }[]; years_past: number;
  error?: string | null; attribution: string };
export const fieldList = () => get<{ fields: FieldRow[]; working: string | null; note?: string; attribution?: string }>("/watch/fields");
export const fieldDetail = (id: string) => get<FieldDetail>(`/watch/fields/${encodeURIComponent(id)}`);
export const addField = (body: { name: string; lon: number; lat: number; metres: number }) => send<FieldRow>("POST", "/watch/fields", body);
export const checkField = (id: string) => send<{ started: boolean }>("POST", `/watch/fields/${encodeURIComponent(id)}/check`);
export const renameField = (id: string, name: string) => send<FieldRow>("PATCH", `/watch/fields/${encodeURIComponent(id)}`, { name });
export const removeField = (id: string) => send<{ removed: string }>("DELETE", `/watch/fields/${encodeURIComponent(id)}`);

// Words for a confidence.
export const CONF_LABEL: Record<Confidence, string> = { high: "High", medium: "Medium", low: "Low" };
export const confClass = (c: Confidence | null | undefined) => (c === "high" ? "conf-high" : c === "medium" ? "conf-medium" : "conf-low");

// ----------------------------------------------------------------------------- Worth a look, quiet rules, region signals
export type WorthFind = { id: string; watch: string; group: string; title: string; confidence: Confidence | null; why: string;
  check: "agrees" | "differs" | "unclear" | "usual" | null; check_words: string | null; lon: number | null; lat: number | null; size: number;
  open: string; open_label: string; mark_kind?: string; mark_id?: string };
export type WatchRule = { watch: string; label: string; group: string; checks: number; right_high: number | null; right_medium: number | null;
  right_low: number | null; auto: string; why: string; set: string; lets: string };
export type Worth = { items: WorthFind[]; shown?: number; new?: number; total?: number; notes?: string[]; rules?: WatchRule[]; count?: number; off?: boolean; note?: string };
export const worthALook = (visit = false) => get<Worth>("/watch/worth-a-look", visit ? { visit: "true" } : {});
export const notNow = (id: string, size?: number) => send<{ until: string }>("POST", "/watch/worth-a-look/not-now", { id, size });
export const watchRules = () => get<{ rules: WatchRule[]; levels: string[] }>("/watch/rules");
export const setWatchRule = (watch: string, level: string) => send<WatchRule>("POST", "/watch/rules", { watch, level });
export const weekCount = () => get<{ count: number }>("/watch/week-count");
export const LEVEL_LABEL: Record<string, string> = { auto: "Follow my checks", all: "Low, medium and high", medium: "Medium and high", high: "High only", off: "Quiet" };

export type RegionPoint = { day: string; ndvi: number | null; n: number; low: number | null; high: number | null };
export type RegionWeather = { to: string; rain_mm: number; normal_mm: number | null; rain_pct: number | null; base?: string; soil?: number; soil_words?: string };
export type RegionSignal = { id: string; name: string; country: string; box: number[]; fields: number; fields_read: number; line: RegionPoint[];
  note: string | null; verdict: "browner" | "greener" | "usual" | "off_season" | null; label: string | null; confidence: Confidence | null;
  diff: number | null; below: number; above: number; pictures: number; weather: RegionWeather | null;
  check: "agrees" | "differs" | "unclear" | null; check_words: string | null; group?: string; grows?: string; irrigated?: boolean; tree_crop?: boolean;
  country_name?: string; crops?: { id: string; name: string }[]; pct?: RegionPct; usual?: number; season?: RegionSeason; ahead?: AheadPoint[] };
// North or south of the equator (or the tropics), the season there now, and when its fields are usually greenest.
export type RegionSeason = { hemisphere: "north" | "south" | "tropics"; now: string; greenest: string | null };
// The coming ten-day steps: the usual range, and a rough guess from today's gap to usual (halving each month).
export type AheadPoint = { day: string; low: number; high: number; guess: number | null };
export type WeatherAhead = { fetched: string | null; error: string | null; words: string; base?: string | null;
  next?: { from: string; to: string; days: number; rain_mm: number; usual_mm: number | null; rain_pct: number | null; temp: number | null; temp_diff: number | null;
    daily: { day: string; rain: number | null; temp: number | null }[] };
  months: { month: string; rain_mm: number | null; usual_mm: number | null; rain_pct: number | null; temp_diff: number | null; own_normal: boolean }[] };
export type UsdaForecast = { crop: string; commodity: string; where: string; year: number; production: number | null; unit: string; area: number | null; area_unit: string;
  yield: number | null; yield_unit: string; vs_last_pct: number | null; vs_5yr_pct: number | null; yield_vs_last_pct: number | null;
  history: { year: number; production: number | null }[]; release: string | null };
export type LayeredYear = { year: number; label?: string; points: { step: number; day: string; x?: string; ndvi: number; n: number }[] };
// How the rough guess ahead would have done in this region's own past: cases, how often closer than the usual alone, typical misses.
export type GuessCheck = { cases: number; better_pct: number | null; miss_guess: number | null; miss_usual: number | null; show: boolean };
// How fast the rounds are going: re-read gap now (days), fields still waiting for a first reading, Open-Meteo use today.
// When a big background round (run in quiet hours, quiet.py) last started, and whether it is waiting for its turn now.
export type QuietRound = { last: string | null; waiting: boolean; quiet_on: boolean; quiet_from: number; quiet_to: number; cap_hours: number };
export type RegionPace = { round?: QuietRound; filling?: boolean; every_days?: number | null; backlog?: { fields: number; unread: number; share: number } | null; weather_used: number;
  weather_budget: number; weather_stopped: boolean; rain_checks?: { have: number; of: number } };
// Beside each chart: greenness against usual (%), share of sample fields well below / above usual, rain in the last 60 days against normal.
export type RegionPct = { vs_usual: number | null; below: number | null; above: number | null; rain: number | null; rain_next?: number | null };
export type RegionSample = { id: string; name: string; lon: number; lat: number; kind: string; picked: string; geometry: GeoJSON.Polygon;
  latest: { day: string; ndvi: number; usual: number | null } | null; clear: number };
export type SummaryPoint = { day: string; diff: number; n: number; below: number };
export type SummaryCounts = { browner: number; greener: number; usual: number; off_season: number; waiting: number };
export type RegionSummary = { counts: SummaryCounts; judged: number; total: number; dry: string[]; wet: string[]; rain_known: number; dry_brown: string[];
  line: SummaryPoint[]; words: string[];
  by_group: (SummaryCounts & { group: string; n: number; browner_names: string[]; greener_names: string[]; line: SummaryPoint[] })[];
  by_crop: (SummaryCounts & { crop: string; name: string; n: number; regions: { id: string; name: string; verdict: string | null }[]; line: SummaryPoint[]; outlook?: CropOutlook; usda?: UsdaForecast | null })[];
  usda?: { fetched: string | null; tried: string | null; error: string | null; release: string | null } };
// Long-term price forecasts (World Bank CMO 2 years, OECD-FAO 10 years) and which way the season leans against them.
export type CropOutlook = { prices: string[]; lean: "above" | "below" | "none" | "unknown"; forecast: string; note: string };
export type WbForecast = { edition: string; published: string; url: string | null; actual_to: number; points: [number, number, boolean][];
  change_pct: number | null; from_year: number | null; to_year: number | null };
export type OecdForecast = { edition: string; points: [number, number][]; real: [number, number][]; from_year: number | null; base_year: number | null;
  to_year: number | null; change_pct: number | null; real_per_year: number | null };
export type PriceOutlook = { series: Record<string, { wb?: WbForecast; oecd?: OecdForecast; name?: string; unit?: string }>; crops: Record<string, string[]>;
  oecd: { edition: string | null; fetched: string | null; tried: string | null; error: string | null; how: string | null }; sources: { name: string; url: string }[];
  words: Record<string, string> };
export const priceOutlook = () => get<PriceOutlook>("/watch/price-outlook");
export const regionList = () => get<{ regions: RegionSignal[]; groups?: string[]; summary?: RegionSummary; working?: string | null; note?: string; attribution?: string; pace?: RegionPace }>("/watch/regions");
export type RegionSwap = { name: string; lon: number; lat: number; was?: string; now: string | null; day: string };
export type RegionMonth = { month: string; rain_mm: number | null; usual_mm: number | null; soil: number | null; soil_low: number | null; soil_mid: number | null; soil_high: number | null };
export type RegionClimate = { rows: { year: number; temp_diff: number; rain_mm: number | null }[]; base: number[]; base_temp: number; per_decade: number | null;
  last10_diff: number | null; rain_change_pct: number | null };
export const regionDetail = (id: string) => get<RegionSignal & { samples: RegionSample[]; swaps?: RegionSwap[]; rain_months?: RegionMonth[]; climate?: RegionClimate | null;
  sectors?: { id: string; name: string; href: string; prices: string[] }[]; attribution: string; weather_ahead?: WeatherAhead | null; years?: LayeredYear[];
  usda?: UsdaForecast[]; guess_check?: GuessCheck | null }>(`/watch/regions/${encodeURIComponent(id)}`);
export const dropSample = (rid: string, fid: string) => send<{ ok: boolean }>("DELETE", `/watch/regions/${encodeURIComponent(rid)}/samples/${encodeURIComponent(fid)}`);
export const runRegions = () => send<{ started: boolean; working: string | null }>("POST", "/watch/regions/run");
export type OfficialRow = { district: string; area: string; box: number[]; check: "agrees" | "differs" | null; built_from?: number; built_to?: number;
  built_added_ha?: number; homes?: number; homes_from?: number; homes_to?: number; m2_per_home?: number; words?: string };
export const officialCheck = () => get<{ rows: OfficialRow[]; release?: string | null; fetched?: string | null; attribution?: string; note?: string }>("/watch/official");

// ----------------------------------------------------------------------------- the Satellite home page
export type SatDoor = "near" | "news" | "commodity";
export type SoWhat = { text: string; links: { label: string; href: string }[]; sectors: string[] };
export type SatMember = { id: string; mark_kind: string; mark_id: string; title: string; confidence: Confidence | null; lon: number; lat: number;
  open: string | null; jump_km: number | null; when: string | null };
export type SatFind = WorthFind & { age: string | null; so_what: SoWhat; near: { layer: string; name: string; km: number }[]; doors: SatDoor[]; picks: string[];
  kind_of: string; source: string; source_kind: "sat" | "ais" | "report"; when?: string | null; less_sure?: boolean; members?: SatMember[];
  ship?: { mmsi: number; name: string | null; hours: number; again_lon: number | null; again_lat: number | null; jump_km: number | null; others: number | null } | null };
export type SatCount = { id: string; label: string; count: number };
export type SatHome = { door: SatDoor; pick: string; kind: string; kinds: SatCount[]; doors: Record<SatDoor, number>; chips: SatCount[];
  finds: SatFind[]; more: number; more_kinds: SatCount[]; held_back: number; sure: boolean; setup: { text: string; label: string; href: string }[];
  notes: string[]; places: Record<string, number[]>; commodity: SatCommodity | null };
export type SatPic = { src: string; label: string; day: string };
export type SatEvidence = { id: string; question: { text: string; answers: { value: "yes" | "no" | "unsure"; label: string }[] };
  evidence: { kind: "none" } | { kind: "pair"; before: SatPic | null; after: SatPic | null; zoom: number; notes: string[] }
    | { kind: "track"; track: number[][]; last: number[]; again: number[] | null; centre: number[]; zoom: number; bg: { src: string; label: string } }
    | { kind: "points"; points: { lon: number; lat: number; n: number }[]; centre: number[]; zoom: number; bg: { src: string; label: string } } };
export const satEvidence = (f: SatFind) => send<SatEvidence>("POST", "/watch/evidence", {
  id: f.id, watch: f.watch, lon: f.lon, lat: f.lat, when: f.when ?? null, size: f.size, ship: f.ship ?? null,
  members: f.members?.map((m) => ({ lon: m.lon, lat: m.lat })) ?? null });
export const satPicUrl = (lon: number, lat: number, zoom: number, src: string, size = 320) =>
  `/api/v1/watch/pic.jpg?lon=${lon.toFixed(5)}&lat=${lat.toFixed(5)}&zoom=${zoom}&src=${encodeURIComponent(src)}&size=${size}`;
export type SatCommodity = { id: string; name: string; href: string; prices: string[];
  regions: { id: string; name: string; country: string; verdict: string | null; diff: number | null; href: string }[];
  plants: { rows: PlantRow[]; days_kept: number; last_read: string | null } | null; crops: CropHealthRow[] | null; crop_page: string | null };
export const satHome = (door: SatDoor, pick?: string | null, kind = "all", more = false, sure = true) =>
  get<SatHome>("/watch/home", { door, pick: pick ?? undefined, kind: kind === "all" ? undefined : kind, more: more ? "true" : undefined, sure: sure ? undefined : "false" });

// ----------------------------------------------------------------------------- what is inside a disaster
export type InsidePlaces = Record<string, { count: number; items: { id: string; name: string; size: number | null; category: string | null; country: string | null }[];
  mw_by_fuel: Record<string, number> }>;
export type Inside = { box: number[]; how: string; people: number | null; places: InsidePlaces;
  farming: { crop_land_ha: number | null; crops: InsideFarm[]; animals: InsideFarm[] } | null;
  sectors: { id: string; name: string; why: string[]; weight: number }[]; words: string; notes: string[] };
export type InsideFarm = { id: string; name: string; amount: number; unit: string; of_world: number | null; share: number | null };
export const insideEvent = (e: { lon: number; lat: number; kind?: string | null; ems?: string | null; name?: string | null }) =>
  get<Inside>("/watch/inside", Object.fromEntries(Object.entries({ lon: e.lon, lat: e.lat, kind: e.kind, ems: e.ems, name: e.name })
    .filter(([, v]) => v != null && v !== "")) as Record<string, string | number>);

// ----------------------------------------------------------------------------- ships meeting at sea, fishing, plants
export type GfwShip = { name: string | null; flag: string | null; type: string | null; mmsi: string | null; id: string | null };
export type GfwEvent = { id: string; kind: string; start: string; end: string; hours: number | null; lat: number; lon: number; eez: string[];
  shore_km: number | null; port_km: number | null; vessel: GfwShip; other?: GfwShip; median_km?: number | null; speed_kn?: number | null; encounter_type?: string | null };
export type MeetFind = WorthFind & { sector?: string | null; flags?: string[]; when?: string | null };
export const meetingSpots = () =>
  get<{ spots: { name: string; box: number[] }[]; finds: MeetFind[]; on: boolean; has_key: boolean; attribution: string }>("/watch/meetings");
export const meetingsIn = (b: number[], kind: "encounter" | "loitering" = "encounter", days = 30) =>
  get<{ rows: GfwEvent[]; error?: string; from?: string; to?: string; attribution?: string; kind: string; days: number }>("/watch/meetings", { ...box(b), kind, days });
export type FishingAnswer = { country: string; zones: { id: string; name: string; iso3: string | null }[]; error?: string; from?: string; to?: string;
  total_hours?: number; own_share?: number | null; flags?: { flag: string; hours: number; share: number | null }[];
  months: number; by_month?: { month: string; hours: number }[]; attribution?: string };
export const fishingIn = (country: string, months = 12) => get<FishingAnswer>("/watch/fishing", { country, months });
export type PlantRow = { id: string; name: string; kind: string; sector: string | null; size: number | null; lat: number; lon: number; country: string | null;
  state: "running" | "quiet" | "new" | "cold" | "unknown"; days_kept: number; hot_recent: number; recent_days: number; usual: number | null; last_hot: string | null };
export const PLANT_STATE: Record<PlantRow["state"], string> = { running: "Running: heat seen lately", quiet: "Gone quiet", new: "Newly hot",
  cold: "No heat seen (says nothing)", unknown: "Too few days yet" };

// ----------------------------------------------------------------------------- crop health, night lights
export type CropHealthRow = { sector: string; country: string; year: number; week: number; vhi: number; words: string; year_before: number | null;
  provinces: number; stressed: { name: string; vhi: number }[]; stressed_share: number; read: string };
export const cropHealth = (sector?: string) => get<{ rows: CropHealthRow[]; watch: Record<string, string[]>; on: boolean; page: string; attribution: string }>(
  "/watch/crop-health", sector ? { sector } : {});
export type LightsPlace = { place: string; box: number[]; month: string; mean: number | null; year_before: number | null; change: number | null; lit_share: number | null };
export type LightsEvent = { id: string; name: string; kind: string | null; when: string; lon: number; lat: number; country: string | null; box: number[];
  nights: Record<string, { mean: number; lit_share: number; squares: number }>; read: string; before: number | null; after: number | null; drop: number | null;
  clear_before?: number; clear_after?: number };
export const nightLights = () => get<{ places: LightsPlace[]; events: LightsEvent[]; latest: string | null; has_key: boolean; on: boolean; attribution: string }>("/watch/night-lights");

// ----------------------------------------------------------------------------- gas flares and mines
export type FlareCountry = { entity_id: string; name: string; bcm: number | null; bcm_before: number | null; change: number | null;
  first_year: number | null; bcm_first: number | null; intensity: number | null; line: [number, number][] };
export type FlareRow = { id: string; name: string; country: string | null; kind: string | null; lat: number; lon: number; bcm: number | null;
  bcm_before: number | null; year: number | null; first_year: number | null; change: number | null;
  now: "quiet" | "new" | "running" | "cold" | "unknown" | "not watched"; last_hot: string | null };
export type FlaresBoard = { countries: { year: number | null; world?: number; rows: FlareCountry[] }; flares: FlareRow[]; country: string | null;
  days_kept: number; last_read: string | null; on: boolean; attribution: string };
export const flaresBoard = (country?: string) => get<FlaresBoard>("/watch/flares", country ? { country } : {});
export type MineRow = { id: string; name: string; country: string | null; km2: number; lon: number; lat: number; box: number[]; why: string;
  years: Record<string, number>; read: string | null; error: string | null; state: "growing" | "shrinking" | "steady" | "unknown";
  first: number | null; last: number | null; change: number | null; share: number | null; from?: number; to?: number };
export type MinesBoard = { rows: MineRow[]; watched: number; read: number; left_days: number; on: boolean; attribution: string };
export const minesBoard = (country?: string) => get<MinesBoard>("/watch/mines", country ? { country } : {});
