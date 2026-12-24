// Every prediction in one list (API /calls): the app's own forecasts, your log and crowd questions,
// in one shape, for Forecasts > Coming up and Look back, the Briefing, the country page and charts.

import { get, send } from "@/lib/api";
import { dayText } from "./format";

export type GradeKey = "proven" | "mixed" | "new" | "weak";
export type Grade = {
  key: GradeKey; label: string; n: number; skill: number | null; from: "record" | "back-test"; text: string;
  right: number; settled: number; last5: ("right" | "wrong")[];
};
export type Member = {
  who: string; who_kind: string; group: string; value: number; lo: number | null; hi: number | null; made: string | null;
  /** 0 to 1: its share of the team call (0 = left out) */ weight: number; checked: number; skill: number | null;
  left_out: string | null; call_id: string | null;
};
export type Call = {
  id: string; src: "model" | "log" | "crowd" | "expert" | "team" | "newsdesk"; family: string; measure: string | null; group: string; entity: string | null;
  who_kind: "app" | "crowd" | "expert" | "you" | "team" | "ai" | "news"; who: string; question: string; topic: string; kind: "chance" | "number" | "date";
  value: number | string; lo: number | null; hi: number | null; unit: string | null; decimals?: number | null;
  usual: number | null; usual_label: string; made: string; due: string | null; origin?: string; target?: string; horizon?: number;
  why: string[]; href: string; actual: number | boolean | string | null; result?: "right" | "wrong"; surprise?: number;
  beat_usual?: boolean; miss?: number; state: "open" | "waiting" | "settled"; lane: string | null; grade: Grade;
  note: string | null; news: number | null; crowd_key?: string | null; log_id?: string; window_days?: number | null;
  /** Coming up: 0 to 1, how much it is worth a look; the later weeks of the same series folded into this card;
   *  how many related crowd questions (rungs of a ladder) it stands for; a notable call outside your key countries. */
  interest?: number; ahead?: { target: string; due: string | null; value: number; lo: number | null; hi: number | null }[];
  folded?: number; elsewhere?: boolean; week_ago?: number | null; model?: string;
  /** Team calls: each voice with its weight (or why it was left out); how far apart the voices sit (1 = as far as
   *  the app's own range); a plain average when no voice has a proven record yet. */
  members?: Member[]; disagree?: number; plain_average?: boolean;
  /** A chance that was capped or corrected from its record: the model's raw chance. */
  raw?: number | null;
  /** A wrong call's likely cause (units, stale, surprise, or your own tag) and who tagged it. */
  cause?: string; cause_by?: "app" | "you";
};
export type Held = {
  family: string; measure: string; entity: string; origin: string; target: string; horizon: number; value: number | null;
  lo: number | null; hi: number | null; reason: string; held_at: string; who: string; name: string;
};
export type CalBin = { lo: number; hi: number; n: number; said: number; happened: number };
export type CalRow = { group: string; who: string; who_kind: string; n: number; bins: CalBin[]; brier: number; gap: number; events: number; grade?: Grade };
export type CalBack = {
  family: string; label: string; n: number; use: boolean; why?: string; a?: number; b?: number; cut?: string | null;
  bins_raw: CalBin[]; bins_newer_raw?: CalBin[]; bins_newer_corrected?: CalBin[]; brier_raw_newer?: number; brier_corrected_newer?: number;
};
export type HealthRow = {
  family: string; who: string; last_made: string | null; age_days: number | null; stale: boolean; open: number; waiting: number;
  settled: number; held: number; backtest: "ready" | "failed" | "working" | "none"; graded_from: Record<string, number>;
  grades: Record<string, number>; problems: string[]; ok: boolean;
};
export type Lane = { key: string; label: string; total: number; calls: Call[] };
export type Pattern = { group: string; who: string; kind: string; text: string; weight: number; entity?: string };
export type Coming = {
  lanes: Lane[]; top: Call[]; hidden_weak: number; hidden_sure: number; keys: string[]; topics: Record<string, string>;
  names: Record<string, string>; hide_weak: boolean; updating?: string | null; // the last list, while a new one is worked out
};

/** "moved +11 points this week" for a crowd chance that moved, else null. */
export function movedWords(c: Call): string | null {
  if (c.kind !== "chance" || c.week_ago === null || c.week_ago === undefined) return null;
  const d = Math.round(100 * (Number(c.value) - c.week_ago));
  return Math.abs(d) >= 3 ? `moved ${d > 0 ? "+" : "−"}${Math.abs(d)} points this week` : null;
}
export type Back = {
  total: number; shown: number; right: number; wrong: number; waiting: number; beat_usual: number | null; beat_n: number; calls: Call[];
  patterns: Pattern[]; topics: Record<string, string>; names: Record<string, string>; keys: string[];
  misses?: Call[]; causes?: Record<string, number>; held?: Held[]; cause_names?: Record<string, string>;
};
export type Then = {
  call: Call; unit: string | null; decimals?: number | null; points: [string, number][]; split: string | null; target: string | null;
  note: string; recessions?: [string, string][]; error?: string;
};

type Q = Record<string, string | number | undefined>;
export const calls = {
  coming: (q: Q = {}) => get<Coming>("/calls/coming", q),
  back: (q: Q = {}) => get<Back>("/calls/back", q),
  briefing: () => get<{ off?: boolean; expects: Call[]; came_due: Back; names: Record<string, string> }>("/calls/briefing"),
  entity: (id: string) => get<{ calls: Call[]; hidden_weak: number; record: { total: number; right: number; wrong: number; waiting: number }; recent: Call[] }>(`/calls/entity/${id}`),
  series: (indicator: string, entity: string) => get<{ calls: Pick<Call, "id" | "origin" | "target" | "horizon" | "value" | "lo" | "hi" | "actual" | "result" | "made">[]; grade: Grade | null }>("/calls/series", { indicator, entity }),
  then: (id: string) => get<Then>(`/calls/${id}/then`),
  note: (id: string, note: string, cause?: string) => send<{ note: string; cause?: string }>("PUT", `/calls/${id}/note`, cause === undefined ? { note } : { note, cause }),
  calibration: () => get<{ record: CalRow[]; backtest: CalBack[] }>("/calls/calibration"),
  disagree: (q: Q = {}) => get<{ calls: Call[]; names: Record<string, string> }>("/calls/disagree", q),
  health: () => get<{ families: HealthRow[]; keeping: boolean; guards: boolean; build: string | null }>("/calls/health"),
  youVs: () => get<YouVs>("/calls/you-vs"),
};

/** The AI forecaster (a local model in Ollama): its job steps, tries and saved calls, and the past-question test. */
export type AiAnswer = { chance?: number; value?: number; low?: number; high?: number; spread?: number };
export type AiStep = { who: "forecaster" | "critic"; said?: AiAnswer | null; reasoning?: string; base_rate?: string;
  agree?: boolean; problems?: string[]; suggested?: number | null };
export type AiTry = { answer: AiAnswer; steps: AiStep[] };
export type AiJob = { id: string; kind: "forecast" | "pastcast"; title: string; state: "running" | "done" | "failed";
  steps: { at: string; text: string }[]; started: string; error: string | null;
  result: (AiForecastResult & Partial<Pastcast>) | null };
export type AiForecastResult = { prediction: { id: string; who: string }; final: AiAnswer; tries: AiTry[]; model: string;
  used: { as_of: string; figures?: number; similar?: number; news?: number; web?: { query: string; results: { title: string; url: string }[] } } };
export type AiItem = { id: string; at: string; question: string; kind: "chance" | "number"; model: string; final: AiAnswer;
  tries: AiTry[]; evidence: { label: string; text: string }[]; used: AiForecastResult["used"]; runs: number; rounds: number;
  outcome: { actual: number | boolean } | null; due: string | null; deleted: boolean };
export type PastRow = { key: string; title: string; site: string; closes: string; asked: string; ai: number; crowd: number | null;
  yes: boolean; brier_ai: number; brier_crowd: number | null };
export type Pastcast = { id: string; at: string; model: string; cutoff: string; runs: number; rows: PastRow[]; n: number;
  brier_ai?: number; brier_crowd?: number; brier_ai_same?: number; n_crowd?: number; words: string };
export type AiState = { running: AiJob | null; search: { ready: boolean; why: string; left_today: number | null; daily: number };
  settings: Record<string, unknown> };
export type YouVs = { rows: { id: string; question: string; value: number; actual: number; miss: number; unit: string | null;
  vs: { who: string; value: number; miss: number; closer: "you" | "them" | "tie" }[] }[];
  tally: { who: string; n: number; you: number; them: number }[] };
export const aiForecast = {
  state: () => get<AiState>("/ai-forecast/state"),
  start: (body: { call_id?: string; crowd_key?: string; model?: string; runs?: number; web?: boolean }) => send<AiJob>("POST", "/ai-forecast", body),
  job: (id: string) => get<AiJob>(`/ai-forecast/jobs/${id}`),
  stop: (id: string) => send<AiJob>("POST", `/ai-forecast/jobs/${id}/stop`),
  list: () => get<{ items: AiItem[] }>("/ai-forecast/list"),
  pastcast: (body: { cutoff: string; n: number; model?: string; runs?: number }) => send<AiJob>("POST", "/ai-forecast/pastcast", body),
  pastcasts: () => get<{ runs: Pastcast[] }>("/ai-forecast/pastcasts"),
};

/** The grade in plain words, with its numbers: what it is about (the record, not this call), what it was
 *  compared with, by how much, and over how many. */
export function gradeMeaning(g: Grade, c?: Pick<Call, "kind" | "usual_label" | "src">): string {
  const whose = c?.src === "team" ? "this team" : c?.src === "model" ? "this model" : "this forecaster";
  const guess = c?.kind === "chance" ? (c?.src === "model" || c?.src === "team" ? "the base rate" : "a coin toss (50%)")
    : c?.usual_label ? `the simple guess ("${c.usual_label}")` : "the simple guess";
  const over = g.from === "back-test" ? `${g.n.toLocaleString()} past forecasts made again from older figures (a back-test)`
    : `${g.n.toLocaleString()} of its own forecasts already checked`;
  if (g.key === "new") return `Short record: only ${g.settled} of ${whose}'s forecasts have been checked so far, and a grade needs 20. Until then, treat it as untested.`;
  const s = g.skill === null ? null : Math.round(100 * g.skill);
  const how = c?.kind === "chance" ? "its Brier score (how far its chances were from what happened, squared)" : "its typical miss";
  const by = s === null ? "" : s > 0 ? `${how} was ${s}% smaller than ${guess}'s` : s < 0 ? `${how} was ${-s}% bigger than ${guess}'s` : `${how} was the same as ${guess}'s`;
  const label = g.key === "proven" ? "Good track record" : g.key === "mixed" ? "Mixed record" : "Poor record";
  const rule = g.key === "proven" ? "10% or more better earns a good record" : g.key === "mixed" ? "better, but by less than the 10% a good record needs"
    : "no better than the simple guess, so it adds nothing yet";
  return `${label}: over ${over}, ${by} (${rule}). This is ${whose}'s record, not a promise about this one forecast.`;
}

/** A figure in a card: chances as %, numbers with their unit, a few significant digits. */
export function num(v: number | null | undefined, unit?: string | null, decimals?: number | null): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  const d = typeof decimals === "number" ? decimals : a >= 100 ? 0 : a >= 10 ? 1 : 2;
  let s: string;
  if (a >= 1e9) s = `${(v / 1e9).toFixed(2)} bn`;
  else if (a >= 1e6) s = `${(v / 1e6).toFixed(2)} m`;
  else s = v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 });
  if (unit === "chance") return `${Math.round(100 * v)}%`;
  const [before, after] = beside(unit ?? "");
  return `${before}${s}${after === "%" ? "%" : after ? ` ${after}` : ""}`;
}

/** What stands before and after a figure: "% of total population" is just %, and people need no unit. The question names the rest. */
function beside(unit: string): [string, string] {
  if (/^(%|percent\b)/.test(unit)) return ["", "%"];
  if (/^(persons?|people|number|count)$/i.test(unit)) return ["", ""];
  if (/^(current |constant [\w ]*)?(US\$|US dollars|USD)/i.test(unit)) return ["US$ ", ""];
  return ["", unit];
}

/** "Likely 2.1 to 3.4%": the unit once, after the second figure. */
export function rangeWords(c: Call): string | null {
  if (c.kind !== "number" || c.lo === null || c.hi === null) return null;
  const same = Math.floor(Math.log10(Math.abs(c.lo) || 1) / 3) === Math.floor(Math.log10(Math.abs(c.hi) || 1) / 3) || Math.abs(c.hi) < 1e6;
  return `Likely ${same ? num(c.lo, null, c.decimals).replace(/ (bn|m)$/, "") : num(c.lo, null, c.decimals)} to ${num(c.hi, c.unit, c.decimals)}`;
}

/** The question without the country, for a list where the country is the heading above: "Population, 2026". */
export function questionUnder(c: Call, place: string): string {
  const cut = c.question.replace(`, ${place},`, ",").replace(`, ${place}`, "").replace(`${place}: `, "").replace(`${place}'s `, "");
  return cut.length > 8 ? cut.charAt(0).toUpperCase() + cut.slice(1) : c.question;
}

/** The call in a few words: "62%", "14 ships", "2.4% (2.0 to 3.0)", "around 2027-03-01". */
export function callWords(c: Call, withRange = false): string {
  if (c.kind === "chance") return `${Math.round(100 * Number(c.value))}%`;
  if (c.kind === "date") return `around ${c.value}`;
  const v = num(Number(c.value), c.unit, c.decimals);
  return withRange && c.lo !== null && c.hi !== null ? `${v} (${num(c.lo, c.unit, c.decimals)} to ${num(c.hi, c.unit, c.decimals)})` : v;
}

export function actualWords(c: Call): string {
  if (c.actual === null || c.actual === undefined) return "Waiting for the figure";
  if (c.kind === "chance") return c.actual ? "Yes, it happened" : "No, it didn't";
  if (c.kind === "date") return String(c.actual);
  return num(Number(c.actual), c.unit, c.decimals);
}

export function usualWords(c: Call): string | null {
  if (c.usual === null || c.usual === undefined) return null;
  return `${c.usual_label || "usual"} ${c.kind === "chance" ? `${Math.round(100 * c.usual)}%` : num(c.usual, /^%/.test(c.unit ?? "") ? c.unit : null, c.decimals)}`;
}

/** "Due in 3 days", "Due today", "Due 14 Jan 2027". */
export function dueWords(due: string | null, today = new Date()): string {
  if (!due) return "No due date";
  const d = new Date(`${due}T00:00:00`);
  const t = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const days = Math.round((d.getTime() - t.getTime()) / 86400000);
  if (days === 0) return "Due today";
  if (days === 1) return "Due tomorrow";
  if (days > 1 && days <= 31) return `Due in ${days} days`;
  return `${days < 0 ? "Was due" : "Due"} ${dayText(due)}`;
}

/** Text for Ask AI: one call with its reasons and outcome. */
export function callForAI(c: Call, names: Record<string, string> = {}): string {
  return [
    `Question: ${c.question}`, `Who: ${c.who}`, c.entity ? `Place: ${names[c.entity] ?? c.entity}` : "",
    `Call: ${callWords(c, true)}`, usualWords(c) ? `Simple guess: ${usualWords(c)}` : "",
    `Made ${c.made}, due ${c.due ?? "?"}`, c.why.length ? `Reasons at the time: ${c.why.join("; ")}` : "",
    `What happened: ${actualWords(c)}`, c.result ? `Result: ${c.result}` : "",
    `Record of this forecaster: ${c.grade.label} (${c.grade.text})`, c.note ? `Lesson noted: ${c.note}` : "",
  ].filter(Boolean).join("\n");
}
