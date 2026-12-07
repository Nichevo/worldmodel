// How sure is a figure (Settings > Look of charts > How sure marks; rules in the contract's
// sureness.yaml). A figure has an agreement mark worked out from its sources (solid, some
// disagreement, disputed, measures differ, one source), a hand-kept dispute that makes it
// disputed whatever the sources say, and a "disputed kind of number" that holds even with one
// source. The kinds come once a build; marks once per indicator.
import { useEffect, useState } from "react";
import { api, type SureKind, type SureKinds, type SureMark, type SureMarks } from "@/lib/api";
import { useSettings } from "@/lib/settings";

const LETTERS: Record<string, SureMark> = { s: "solid", m: "some", d: "disputed", f: "differ", o: "one" };
export const MARK_NAMES: Record<SureMark, string> = {
  solid: "Solid", some: "Some disagreement", disputed: "Disputed", differ: "Measures differ", one: "Only one source",
};

let kindsP: Promise<SureKinds | null> | null = null;
const marksP = new Map<string, Promise<SureMarks | null>>();

export function loadSureKinds(): Promise<SureKinds | null> {
  kindsP ??= api.sureKinds().catch(() => { kindsP = null; return null; });
  return kindsP;
}

export function loadSureMarks(indicator: string): Promise<SureMarks | null> {
  let p = marksP.get(indicator);
  if (!p) {
    p = api.sureMarks(indicator).catch(() => { marksP.delete(indicator); return null; });
    marksP.set(indicator, p);
  }
  return p;
}

export type SureState = { mark: SureMark | null; kind: SureKind | null; dispute: string | null };

// The marks for a figure. `marks` may be null (not loaded yet, or none for this indicator): the
// kind and the hand-kept dispute still apply.
export function sureOf(kinds: SureKinds | null, marks: SureMarks | null, indicator: string, entity: string,
  year?: number | null): SureState {
  const k = kinds?.kinds[indicator] ?? marks?.kind ?? null;
  const kind = k && (!k.countries || k.countries.includes(entity)) ? k : null;
  const dispute = marks?.disputes[entity] ?? marks?.disputes["*"] ?? kinds?.disputes[indicator]?.[entity]
    ?? kinds?.disputes[indicator]?.["*"] ?? null;
  const differ = !!(marks?.differ ?? kinds?.differ[indicator]);
  const byYear = marks?.marks[entity];
  let letter = year != null ? byYear?.[String(year)] : undefined;
  if (letter === undefined && year == null && byYear) {
    const ys = Object.keys(byYear).map(Number).sort((a, b) => b - a);
    letter = ys.length ? byYear[String(ys[0])] : undefined;
  }
  let mark: SureMark | null = letter ? LETTERS[letter] ?? null : differ ? "differ" : null;
  if (dispute && mark !== "differ") mark = "disputed";
  return { mark, kind, dispute };
}

// Whether a dot is drawn: "disagree" (the default) only where there is something to know,
// "all" also on solid figures, "off" never.
export function showsDot(s: SureState, setting: string | undefined): boolean {
  if (setting === "off") return false;
  if (s.kind) return true;
  if (!s.mark || s.mark === "one") return false;
  return s.mark !== "solid" || setting === "all";
}

export function useSureKinds(): SureKinds | null {
  const [k, setK] = useState<SureKinds | null>(null);
  useEffect(() => { let on = true; loadSureKinds().then((v) => { if (on) setK(v); }); return () => { on = false; }; }, []);
  return k;
}

// Marks for several indicators at once (a table's columns), keyed by indicator.
export function useSureMarks(indicators: string[]): Map<string, SureMarks> {
  const settings = useSettings();
  const key = [...new Set(indicators.filter(Boolean))].sort().join(",");
  const [got, setGot] = useState<Map<string, SureMarks>>(new Map());
  useEffect(() => {
    if (settings.sure_marks === "off" || !key) { setGot(new Map()); return; }
    let on = true;
    const ids = key.split(",");
    Promise.all(ids.map((i) => loadSureMarks(i))).then((all) => {
      if (on) setGot(new Map(ids.flatMap((i, n) => (all[n] ? [[i, all[n]!] as [string, SureMarks]] : []))));
    });
    return () => { on = false; };
  }, [key, settings.sure_marks]);
  return got;
}

// The gap in words: "9.8%" or "0.4 points".
export function gapText(gap: number | null, inPoints: boolean): string {
  if (gap === null || gap === undefined) return "";
  if (inPoints) return `${gap < 10 ? gap.toFixed(gap < 1 ? 2 : 1) : Math.round(gap)} points`;
  const p = gap * 100;
  return `${p < 10 ? p.toFixed(1) : Math.round(p)}%`;
}
