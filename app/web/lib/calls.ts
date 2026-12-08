// Every prediction in one list (API /calls): the app's own forecasts, your log and crowd questions,
// in one shape, for Predictions > Coming up and Look back, the Briefing, the country page and charts.

import { get, send } from "@/lib/api";

export type GradeKey = "proven" | "mixed" | "new" | "weak";
export type Grade = {
  key: GradeKey; label: string; n: number; skill: number | null; from: "record" | "back-test"; text: string;
  right: number; settled: number; last5: ("right" | "wrong")[];
};
export type Call = {
  id: string; src: "model" | "log" | "crowd"; family: string; measure: string | null; group: string; entity: string | null;
  who_kind: "app" | "crowd" | "expert" | "you"; who: string; question: string; topic: string; kind: "chance" | "number" | "date";
  value: number | string; lo: number | null; hi: number | null; unit: string | null; decimals?: number | null;
  usual: number | null; usual_label: string; made: string; due: string | null; origin?: string; target?: string; horizon?: number;
  why: string[]; href: string; actual: number | boolean | string | null; result?: "right" | "wrong"; surprise?: number;
  beat_usual?: boolean; miss?: number; state: "open" | "waiting" | "settled"; lane: string | null; grade: Grade;
  note: string | null; news: number | null; crowd_key?: string | null; log_id?: string; window_days?: number | null;
  /** Coming up: 0 to 1, how much it is worth a look; the later weeks of the same series folded into this card;
   *  how many related crowd questions (rungs of a ladder) it stands for; a notable call outside your key countries. */
  interest?: number; ahead?: { target: string; due: string | null; value: number; lo: number | null; hi: number | null }[];
  folded?: number; elsewhere?: boolean; week_ago?: number | null; model?: string;
};
export type Lane = { key: string; label: string; total: number; calls: Call[] };
export type Pattern = { group: string; who: string; kind: string; text: string; weight: number; entity?: string };
export type Coming = {
  lanes: Lane[]; top: Call[]; hidden_weak: number; hidden_sure: number; keys: string[]; topics: Record<string, string>;
  names: Record<string, string>; hide_weak: boolean;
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
  note: (id: string, note: string) => send<{ note: string }>("PUT", `/calls/${id}/note`, { note }),
};

/** A figure in a card: chances as %, numbers with their unit, a few significant digits. */
export function num(v: number | null | undefined, unit?: string | null, decimals?: number | null): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  const a = Math.abs(v);
  const d = typeof decimals === "number" ? decimals : a >= 100 ? 0 : a >= 10 ? 1 : 2;
  let s: string;
  if (a >= 1e9) s = `${(v / 1e9).toFixed(2)} bn`;
  else if (a >= 1e6) s = `${(v / 1e6).toFixed(2)} m`;
  else s = v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 });
  if (!unit) return s;
  if (unit === "%" || unit === "percent") return `${s}%`;
  if (unit === "chance") return `${Math.round(100 * v)}%`;
  return `${s} ${unit}`;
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
  return `${c.usual_label || "usual"} ${c.kind === "chance" ? `${Math.round(100 * c.usual)}%` : num(c.usual, c.unit, c.decimals)}`;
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
  return `${days < 0 ? "Was due" : "Due"} ${d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`;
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
