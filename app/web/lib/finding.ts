// A chart's headline: one short sentence saying what the chart shows, worked out from
// its own figures ("1.56 in 2023, the lowest since records began in 1960"), so a
// title says the finding and not just the measure. Estimates only; projections never count.

import type { SeriesRow } from "@/lib/api";
import { formatValue } from "@/lib/format";
import { periodWords, px, xLabel } from "@/lib/period";

type Named = { id: string; name: string };

// The lines worth ranking: the world and blocs (small-letter ids) are the lines countries are held against, and in a
// total they are always "the highest". With no two countries, the blocs are ranked; the world only on its own.
function ranked(all: Named[]): Named[] {
  const countries = all.filter((e) => /^[A-Z]/.test(e.id));
  if (countries.length) return countries;
  const blocs = all.filter((e) => e.id !== "world");
  return blocs.length ? blocs : all;
}

export function finding(rows: SeriesRow[], all: Named[], unit: string, decimals: number): string | null {
  const entities = ranked(all.filter((e) => rows.some((r) => r.entity_id === e.id && r.status === "E")));
  const est = rows.filter((r) => r.status === "E" && entities.some((e) => e.id === r.entity_id));
  if (!est.length) return null;
  const fmt = (v: number) => formatValue(v, unit, decimals);
  if (entities.length === 1) return one(est, entities[0].name, fmt);
  // Several: who is highest and lowest in the latest year they all share, else each one's latest.
  const byE = new Map<string, SeriesRow[]>();
  for (const r of est) byE.set(r.entity_id, [...(byE.get(r.entity_id) ?? []), r]);
  const lasts = entities.map((e) => ({ e, r: (byE.get(e.id) ?? []).at(-1) })).filter((x): x is { e: Named; r: SeriesRow } => !!x.r);
  if (lasts.length < 2) return lasts.length ? one(byE.get(lasts[0].e.id)!, lasts[0].e.name, fmt) : null;
  const year = Math.min(...lasts.map((x) => px(x.r.period)));
  const at = lasts.map((x) => ({ e: x.e, r: (byE.get(x.e.id) ?? []).filter((r) => px(r.period) <= year).at(-1) }))
    .filter((x): x is { e: Named; r: SeriesRow } => !!x.r && px(x.r.period) === year);
  if (at.length < 2) return null;
  at.sort((a, b) => b.r.value - a.r.value);
  const top = at[0], low = at[at.length - 1];
  if (top.r.value === low.r.value) return `${top.e.name} and ${low.e.name} level at ${fmt(top.r.value)} in ${xLabel(year)}`;
  return `${top.e.name} highest at ${fmt(top.r.value)} in ${xLabel(year)}; ${low.e.name} lowest at ${fmt(low.r.value)}`;
}

function one(est: SeriesRow[], name: string, fmt: (v: number) => string): string | null {
  const pts = [...est].sort((a, b) => px(a.period) - px(b.period));
  const last = pts[pts.length - 1];
  const y = px(last.period), v = last.value;
  const first = periodWords(pts[0].period);
  const before = pts.slice(0, -1);
  const head = `${name}: ${fmt(v)} in ${periodWords(last.period)}`;
  if (before.length >= 10) {
    if (before.every((p) => p.value < v)) return `${head}, the highest since records began in ${first}`;
    if (before.every((p) => p.value > v)) return `${head}, the lowest since records began in ${first}`;
    // The highest (or lowest) for a long while: the last year it was at least this high (low).
    const hiSince = [...before].reverse().find((p) => p.value >= v);
    const loSince = [...before].reverse().find((p) => p.value <= v);
    if (hiSince && y - px(hiSince.period) >= 10) return `${head}, the highest since ${periodWords(hiSince.period)}`;
    if (loSince && y - px(loSince.period) >= 10) return `${head}, the lowest since ${periodWords(loSince.period)}`;
  }
  // Otherwise the change over ten years (or as far back as the figures go).
  const back = pts.filter((p) => px(p.period) <= y - 10).at(-1) ?? (pts.length > 1 ? pts[0] : null);
  if (!back || back === last) return head;
  const d = v - back.value;
  if (Math.abs(d) < Math.abs(back.value) * 0.005) return `${head}, about the same as in ${back.period}`;
  return `${head}, ${d > 0 ? "up" : "down"} from ${fmt(back.value)} in ${back.period}`;
}

// The plain-English line under a chart (Settings > Look of charts): one more thing worth saying beyond the headline.
// A run of rises or falls ("Rose 6 years in a row"), else, with several lines, who changed most over ten years, else
// how fast the last change was against the usual change.
export function standsOut(rows: SeriesRow[], all: Named[], unit: string, decimals: number): string | null {
  const entities = ranked(all.filter((e) => rows.some((r) => r.entity_id === e.id && r.status === "E")));
  const est = rows.filter((r) => r.status === "E" && entities.some((e) => e.id === r.entity_id));
  if (!est.length) return null;
  const fmt = (v: number) => formatValue(v, unit, decimals);
  const byE = new Map<string, SeriesRow[]>();
  for (const r of est) byE.set(r.entity_id, [...(byE.get(r.entity_id) ?? []), r]);
  for (const v of byE.values()) v.sort((a, b) => px(a.period) - px(b.period));
  const runOf = (pts: SeriesRow[]) => {
    let n = 0, dir = 0;
    for (let i = pts.length - 1; i > 0; i--) {
      const d = Math.sign(pts[i].value - pts[i - 1].value);
      if (!d || (dir && d !== dir)) break;
      dir = d; n++;
    }
    return { n, dir };
  };
  // The longest current run among the lines, if 4 or more steps.
  let best: { name: string; n: number; dir: number; pts: SeriesRow[] } | null = null;
  for (const e of entities) {
    const pts = byE.get(e.id) ?? [];
    const r = runOf(pts);
    if (r.n >= 4 && (!best || r.n > best.n)) best = { name: e.name, ...r, pts };
  }
  if (best) {
    const step = best.pts.length > 1 ? periodStep(best.pts) : "periods";
    return `${entities.length > 1 ? `${best.name} has` : "It has"} ${best.dir > 0 ? "risen" : "fallen"} ${best.n} ${step} in a row.`;
  }
  if (entities.length > 1) {
    const ch = entities.map((e) => {
      const pts = byE.get(e.id) ?? [];
      const last = pts.at(-1);
      if (!last) return null;
      const back = pts.filter((p) => px(p.period) <= px(last.period) - 10).at(-1);
      return back ? { e, d: last.value - back.value, from: back.period } : null;
    }).filter((x): x is { e: Named; d: number; from: string } => !!x);
    if (ch.length >= 2) {
      ch.sort((a, b) => b.d - a.d);
      const up = ch[0], down = ch[ch.length - 1];
      if (up.d === down.d) return null;
      const top = up.d > 0 ? `${up.e.name} rose the most (+${fmt(up.d)})` : `${up.e.name} fell the least (${fmt(up.d)})`;
      const bottom = down.d < 0 ? `${down.e.name} fell the most (${fmt(down.d)})` : `${down.e.name} rose the least (+${fmt(down.d)})`;
      return `Over ten years ${top}; ${bottom}.`;
    }
    return null;
  }
  const pts = byE.get(entities[0]?.id ?? "") ?? [];
  if (pts.length < 8) return null;
  const steps = pts.slice(1).map((p, i) => Math.abs(p.value - pts[i].value)).filter((x) => Number.isFinite(x));
  const last = steps.at(-1)!;
  const usual = [...steps.slice(0, -1)].sort((a, b) => a - b)[Math.floor((steps.length - 1) / 2)];
  if (!usual) return null;
  if (last > 2.5 * usual) return `The last change (${fmt(pts.at(-1)!.value - pts.at(-2)!.value)}) was ${Math.round(last / usual)} times the usual size.`;
  if (last < 0.25 * usual) return "The last change was much smaller than usual.";
  return null;
}

function periodStep(pts: SeriesRow[]): string {
  const p = String(pts.at(-1)!.period);
  return /-Q\d$/.test(p) ? "quarters" : /^\d{4}-\d{2}-\d{2}$/.test(p) ? "days" : /^\d{4}-\d{2}$/.test(p) ? "months" : "years";
}
