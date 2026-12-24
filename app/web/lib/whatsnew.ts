// What is new for you: Since you last looked, the Records board, On this day, your boards and notes,
// and the morning note's extra lines (API: routes/whatsnew.py).

import { get, send } from "@/lib/api";
import type { Watch } from "@/lib/predictions";
import { countText } from "./format";

export type Expected = { mean: number; lo: number | null; hi: number | null; model?: string };
export type FigureOut = {
  entity_id: string; name: string; figure: string; label: string; indicator_id: string; period: string; value: number;
  before: number; before_period: string; seen_at: string; unit: string; decimals: number;
  expected: Expected | null; surprise: "above" | "below" | "cut" | "raised" | null;
};
export type RecordRow = {
  indicator_id: string; entity_id: string; period: string; date: string; freq: string; value: number;
  kind: "high" | "low" | "high10" | "low10"; kind_name: string; since: string; last_time: string | null; spark: number[];
  seen_at: string; indicator_name: string; unit: string; decimals: number; topic: string | null; name: string;
  also?: string[]; // near-copies of the figure that set the same record
};
export type StressMove = { entity_id: string; name: string; before: number; now: number; change: number; from: string; to: string };
export type Broke = { source_id: string; name: string; error: string; at: string };
export type WhatsNew = {
  since: string; previous: string | null; days: number | null; keys: string[];
  figures: FigureOut[]; records: RecordRow[]; watch: Watch[]; moves: StressMove[]; broke: Broke[]; surprises: number;
};
export type BoardCard = {
  id: string; kind: "chart" | "figure" | "country" | "page"; title: string; size: "s" | "m" | "l";
  indicator?: string; entities?: string[]; entity?: string; href?: string; picture?: boolean;
};
export type Board = { id: string; name: string; cards: BoardCard[]; created_at: string };
export type Note = {
  id: string; kind: "point" | "date" | "country" | "place"; text: string; created_at: string; changed_at?: string;
  indicator?: string; entity?: string | null; period?: string; everywhere?: boolean; date?: string;
  lat?: number; lon?: number; title?: string | null;
};
export type FigureNow = { indicator: string; entity: string; indicator_name: string; name: string; unit: string; decimals: number;
  value: number | null; period?: string; before?: number | null; before_period?: string | null };
export type MorningExtras = {
  slower: { kind: string; name: string; before_ms: number; now_ms: number }[];
  github: { repo: string; failed: { name: string; url: string | null }[]; running: string[]; checks: number; sha: string | null; url: string } | null;
};

export const news = {
  visit: () => send<{ last: string; previous: string | null }>("POST", "/whatsnew/visit"),
  since: (days?: number) => get<WhatsNew>("/whatsnew", { days }),
  records: (p: { scope?: string; entity?: string; kind?: string; topic?: string; freq?: string; limit?: number } = {}) =>
    get<{ scope: string; keys: string[]; count: number; items: RecordRow[]; topics: string[]; kinds: Record<string, string> }>("/records", p),
  onThisDay: () => get<{ day: string; items: { year: number; title: string; kind: string; entity_id: string | null; name: string | null }[] }>("/on-this-day"),
  morning: () => get<MorningExtras>("/morning-extras"),
  figureNow: (indicator: string, entity: string) => get<FigureNow>("/figure-now", { indicator, entity }),
};

export const boardsApi = {
  list: () => get<{ boards: Board[]; start_board: string }>("/boards"),
  add: (name: string) => send<Board>("POST", "/boards", { name }),
  change: (id: string, patch: { name?: string; order?: string[] }) => send<Board>("PATCH", `/boards/${id}`, patch),
  remove: (id: string) => send<{ deleted: string }>("DELETE", `/boards/${id}`),
  addCard: (id: string, card: Partial<Omit<BoardCard, "picture">> & { picture?: string }) => send<BoardCard>("POST", `/boards/${id}/cards`, card),
  changeCard: (id: string, cid: string, patch: { size?: string; title?: string }) => send<BoardCard>("PATCH", `/boards/${id}/cards/${cid}`, patch),
  removeCard: (id: string, cid: string) => send<{ deleted: string }>("DELETE", `/boards/${id}/cards/${cid}`),
};

// Notes, kept once per page load and asked again after any change.
let notesP: Promise<Note[]> | null = null;
const listeners = new Set<() => void>();
export function allNotes(): Promise<Note[]> {
  notesP ??= get<{ items: Note[] }>("/notes").then((r) => r.items).catch(() => { notesP = null; return []; });
  return notesP;
}
export function onNotesChange(f: () => void): () => void {
  listeners.add(f);
  return () => { listeners.delete(f); };
}
function changed() { notesP = null; listeners.forEach((f) => f()); }
export const notesApi = {
  list: (p: { kind?: string; entity?: string; indicator?: string; q?: string } = {}) =>
    get<{ items: Note[]; names: Record<string, string> }>("/notes", p),
  add: (n: Partial<Note>) => send<Note>("POST", "/notes", n).then((x) => { changed(); return x; }),
  change: (id: string, text: string) => send<Note>("PATCH", `/notes/${id}`, { text }).then((x) => { changed(); return x; }),
  remove: (id: string) => send<{ deleted: string }>("DELETE", `/notes/${id}`).then((x) => { changed(); return x; }),
};

// The notes that belong on a chart of this indicator and these countries: notes on its points, and date notes
// for these countries (or for every country).
export function notesFor(all: Note[], indicator: string, entities: string[]): Note[] {
  const want = new Set(entities);
  return all.filter((n) => (n.kind === "point" && n.indicator === indicator && want.has(n.entity ?? ""))
    || (n.kind === "point" && n.everywhere && want.has(n.entity ?? ""))
    || (n.kind === "date" && (!n.entity || want.has(n.entity))));
}

// A figure in its unit, short: 5.6%, 3.35%, 589,000, 4.28 billion.
export function fig(v: number | null | undefined, unit: string, decimals = 1): string {
  if (v == null || !Number.isFinite(v)) return "–";
  const pct = /^%|percent/i.test(unit) ? "%" : "";
  if (Math.abs(v) >= 1e6) return /US\$$/.test(unit) ? `US$ ${countText(v)}` : countText(v);
  const d = Math.abs(v) >= 1000 ? 0 : Math.min(3, Math.max(decimals, Math.abs(v) < 10 ? 1 : 0));
  return `${v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: pct ? Math.min(d, 1) : 0 })}${pct}`;
}

// Notes drawn on a line chart: a pin on each noted point, a thin dashed line at each noted date.
export function noteSeries(notes: Note[], rows: { entity_id: string; period: string; value: number }[], px: (p: string) => number): object | null {
  if (!notes.length) return null;
  const pins = notes.filter((n) => n.kind === "point").map((n) => {
    const r = rows.find((x) => x.entity_id === n.entity && x.period === n.period);
    return r ? { coord: [px(r.period), r.value], value: "✎", note: n.text } : null;
  }).filter(Boolean);
  const lines = notes.filter((n) => n.kind === "date" && n.date).map((n) => ({ xAxis: px(n.date!), note: n.text, label: { formatter: "✎", position: "end" } }));
  if (!pins.length && !lines.length) return null;
  return {
    id: "your-notes", name: "Your notes", type: "line", data: [], silent: false,
    markPoint: pins.length ? { symbol: "pin", symbolSize: 26, itemStyle: { color: "#8a6d1f" }, label: { formatter: "✎", fontSize: 10 },
      tooltip: { formatter: (p: { data: { note: string } }) => `Your note: ${p.data.note}` }, data: pins } : undefined,
    markLine: lines.length ? { symbol: "none", lineStyle: { type: "dashed", color: "#8a6d1f", width: 1 },
      tooltip: { formatter: (p: { data: { note: string } }) => `Your note: ${p.data.note}` }, data: lines } : undefined,
  };
}
