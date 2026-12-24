// Number formatting for values with units from the indicator catalogue.

// -$1.2 billion, not $-1.2 billion.
const signed = (sign: string, text: string): string => (sign && text.startsWith("-") ? `-${sign}${text.slice(1)}` : `${sign}${text}`);

export function formatValue(value: number | null | undefined, unit: string, decimals = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "no data";
  if (unit === "yes/no") return value >= 0.5 ? "Yes" : "No";
  if (unit === "rating score") return ratingLetters(value);
  if (unit === "outlook") return value > 0 ? "Positive" : value < 0 ? "Negative" : "Stable";
  const abs = Math.abs(value);
  if (unit === "persons" || unit.includes("dollars")) {
    const money = unit.includes("dollars") && !unit.includes("per person");
    const prefix = unit === "US dollars" || unit === "US dollars per person" ? "$" : "";
    let text: string;
    if (abs >= 1e12) text = `${(value / 1e12).toFixed(2)} trillion`;
    else if (abs >= 1e9) text = `${(value / 1e9).toFixed(2)} billion`;
    else if (abs >= 1e6) text = `${(value / 1e6).toFixed(2)} million`;
    else text = Math.round(value).toLocaleString("en");
    return money && !prefix ? `${text} intl $` : signed(prefix, text);
  }
  // The World Bank's own units for money: "current US$", "BoP, current US$", "includes gold, current US$".
  const dollars = /US\$$/.test(unit) && !/\bper\b/.test(unit) ? "$" : "";
  if (abs >= 1e6) return signed(dollars, countText(value));
  // A count of things has no decimals.
  const places = /^(number|count|events?|deaths|people|countries|places|ships|days|airports)$/.test(unit) && Number.isInteger(value) ? 0 : decimals;
  const n = value.toLocaleString("en", { minimumFractionDigits: places, maximumFractionDigits: places });
  return unit === "percent" ? `${n}%` : signed(dollars, n);
}

// A figure with what must stand beside it: 5.1% for a unit like "% of GDP", $2.92 for cents a litre.
export function valueText(value: number, unit: string, decimals = 1): string {
  if (unit === "NZ cents a litre") return `$${(value / 100).toFixed(2)}`;
  const text = formatValue(value, unit, decimals);
  return unit.startsWith("%") && !text.endsWith("%") ? `${text}%` : text;
}

// Credit ratings are stored as a score, AAA = 22 down to D = 1 (same scale for all three agencies,
// Moody's Aaa/Baa1 shown in S&P letters).
const RATING_LETTERS = ["D", "C", "CC", "CCC-", "CCC", "CCC+", "B-", "B", "B+", "BB-", "BB", "BB+", "BBB-", "BBB", "BBB+",
  "A-", "A", "A+", "AA-", "AA", "AA+", "AAA"];
export function ratingLetters(score: number): string {
  return RATING_LETTERS[Math.max(0, Math.min(21, Math.round(score) - 1))];
}

export function shortUnit(unit: string): string {
  if (unit === "percent") return "%";
  return unit;
}

export function compact(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1e12) return `${+(value / 1e12).toFixed(1)}T`;
  if (abs >= 1e9) return `${+(value / 1e9).toFixed(1)}B`;
  if (abs >= 1e6) return `${+(value / 1e6).toFixed(1)}M`;
  if (abs >= 1e3) return `${+(value / 1e3).toFixed(1)}k`;
  return `${+value.toFixed(2)}`;
}

export const SOURCE_LABEL: Record<string, string> = {
  un_wpp: "UN World Population Prospects",
  imf_weo: "IMF World Economic Outlook",
  world_bank_wdi: "World Bank WDI",
  owid_energy: "Our World in Data energy (Ember, Energy Institute, EIA)",
  owid_grapher: "Our World in Data charts (UCDP conflict deaths)",
  cia_factbook: "CIA World Factbook (1990-2025 editions)",
  wikidata: "Wikidata",
  powell_thyne: "Powell and Thyne coup data",
  ucdp_acd: "UCDP/PRIO Armed Conflict Dataset",
  emdat: "EM-DAT (CRED, UCLouvain)",
  notable: "Curated notable episodes",
};

export const SOURCE_SHORT: Record<string, string> = {
  un_wpp: "UN WPP", imf_weo: "IMF WEO", world_bank_wdi: "WDI", owid_energy: "OWID energy", owid_grapher: "OWID charts",
  cia_factbook: "Factbook", wikidata: "Wikidata", powell_thyne: "Powell & Thyne", ucdp_acd: "UCDP", emdat: "EM-DAT",
  notable: "Curated", worldmodel: "From the data",
};

// The date on this computer's calendar as YYYY-MM-DD. toISOString() gives the UTC date, which
// in New Zealand (UTC+12/13) is still yesterday until midday or 1 pm.
export function localDay(d: Date = new Date()): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

// One way to write a date everywhere: 24 Dec 2026. Takes a day ("2026-12-24"), a month ("2026-12"), a year, a full time
// or a Date. A day is the same day wherever it is read; a time is shown on this computer's clock.
// year: false leaves the year out; "auto" shows it only when it is not this one. weekday: "Thu 24 Dec 2026".
type DayWords = { year?: boolean | "auto"; weekday?: boolean };
export function dayText(d: string | number | Date | null | undefined, { year = true, weekday = false }: DayWords = {}): string {
  if (d === null || d === undefined || d === "") return "";
  const text = String(d);
  // Anything that is not a date or a time (a year, "2026-Q3", "last week") comes back as it is.
  if (typeof d === "string" ? !/^\d{4}-\d\d(-\d\d([T ].*)?)?$/.test(d) : typeof d === "number" && Math.abs(d) < 1e6) return text;
  const only = typeof d === "string" && /^\d{4}-\d\d(-\d\d)?$/.test(d);
  const at = d instanceof Date ? d : new Date(only ? `${d}${d.length === 7 ? "-01" : ""}T12:00:00Z` : typeof d === "string" ? d.replace(/^(\d{4}-\d\d-\d\d) /, "$1T") : d);
  if (Number.isNaN(at.getTime())) return text;
  const zone = only ? "UTC" : undefined;
  const y = at.toLocaleDateString("en-NZ", { year: "numeric", timeZone: zone });
  const month = at.toLocaleDateString("en-NZ", { month: "short", timeZone: zone }).slice(0, 3); // "Sept" in some browsers
  const day = only && String(d).length === 7 ? "" : `${at.toLocaleDateString("en-NZ", { day: "numeric", timeZone: zone })} `;
  const week = weekday && day ? `${at.toLocaleDateString("en-NZ", { weekday: "short", timeZone: zone })} ` : "";
  const withYear = year === true || (year === "auto" && y !== String(new Date().getFullYear()));
  return `${week}${day}${month}${withYear ? ` ${y}` : ""}`;
}

// A time on this computer's clock: 24 Dec 2026, 4:20 pm.
export function timeText(d: string | number | Date | null | undefined, words: DayWords = {}): string {
  if (d === null || d === undefined || d === "") return "";
  const at = d instanceof Date ? d : new Date(typeof d === "string" ? d.replace(/^(\d{4}-\d\d-\d\d) /, "$1T") : d);
  if (Number.isNaN(at.getTime())) return String(d);
  return `${dayText(at, words)}, ${clock(at)}`;
}

// 4:20 pm, on this computer's clock.
export function clock(d: string | number | Date): string {
  const at = d instanceof Date ? d : new Date(d);
  return at.toLocaleTimeString("en-NZ", { hour: "numeric", minute: "2-digit", hour12: true }).replace(/\s?([ap])\.?m\.?/i, (_, x) => ` ${x.toLowerCase()}m`);
}

// A time read from the warehouse is UTC but does not say so: this adds it, so dayText and timeText show the right day here.
export const utc = (d: string): string => (/(Z|[+-]\d\d:?\d\d)$/.test(d) ? d : `${d.replace(" ", "T")}Z`);

// A whole number of things, with no decimals: 1, 1,584, 4.28 billion.
export function countText(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const abs = Math.abs(v);
  return abs >= 1e12 ? `${(v / 1e12).toFixed(2)} trillion` : abs >= 1e9 ? `${(v / 1e9).toFixed(2)} billion` : abs >= 1e6 ? `${(v / 1e6).toFixed(2)} million` : Math.round(v).toLocaleString("en");
}

// For finding a name whatever its case or accents: "Göteborg" is "goteborg".
export const plainText = (s: string): string => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
