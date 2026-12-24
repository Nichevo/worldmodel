import type { PressureImpact } from "@/lib/api";
import { cssVar } from "@/lib/colors";

// Words and colours shared by Transport > Port pressure, its hits, Port watch and a port's card on the map.

export const pct = (v: number | null | undefined, d = 0) => (v == null ? "" : `${v > 0 ? "+" : ""}${v.toFixed(d).replace(/^-0$/, "0")}%`);
export const tone = (v: number | null | undefined) => (v == null ? "" : v <= -10 ? "tone-bad" : v >= 10 ? "tone-good" : "");
export const MIN_SHIPS = 20; // fewer ships a week than this, and one more or less is a big change

// The weekly figures count in whole weeks, so the time to get back is said in weeks too.
export function weeksText(days: number): string {
  if (days <= 0) return "the same week";
  const w = +(days / 7).toFixed(1);
  return `${w} week${w === 1 ? "" : "s"}`;
}

// How long a hit took to pass: "4 weeks"; "not yet" while it is young; "over 6 months" once it is not.
export function backIn(i: { start_date: string; recover_days: number | null }): string {
  if (i.recover_days != null) return weeksText(i.recover_days);
  return Date.now() - Date.parse(i.start_date) > 26 * 7 * 864e5 ? "over 6 months" : "not yet";
}

// One hit in a sentence or two.
export function hitText(i: PressureImpact): string {
  const what = i.place_kind === "chokepoint" ? "ships" : "ship calls";
  const lost = i.lost_calls && i.lost_calls >= 1 ? ` About ${Math.round(i.lost_calls).toLocaleString("en")} ${what} lost.` : "";
  if (i.worst_pct > -5) return "No fall to see in the ships.";
  const back = i.recover_days != null ? `back to normal ${i.recover_days <= 0 ? "the same week" : `after ${weeksText(i.recover_days)}`}${i.catchup_pct != null && i.catchup_pct > 10 ? `, then up to ${Math.round(i.catchup_pct)}% busier than normal catching up` : ""}`
    : backIn(i) === "not yet" ? "not back to normal yet" : "not back to normal within six months";
  return `${Math.abs(i.worst_pct).toFixed(0)}% fewer ships than expected in the worst week, ${back}.${lost}`;
}

// The map layer's colours, for a dot drawn by the page itself.
export const pressureColor = (v: number | null | undefined) =>
  v == null ? cssVar("--muted") : cssVar(v <= -28 ? "--div-neg-3" : v <= -8 ? "--div-neg-1" : v < 8 ? "--surface-2" : v < 28 ? "--div-pos-1" : "--div-pos-3");
