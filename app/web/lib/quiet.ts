import { useEffect, useState } from "react";
import { api, type QuietNotes, type SeriesRow } from "@/lib/api";
import type { Named } from "@/lib/charts";

// The line under a chart whose source has gone quiet (Settings: Notice figures that go quiet). The whole
// list is small and changes only with a new build, so it is asked for once per visit.
let asked: Promise<QuietNotes> | null = null;

export function useQuietNotes(on: boolean): QuietNotes | null {
  const [notes, setNotes] = useState<QuietNotes | null>(null);
  useEffect(() => {
    if (!on) { setNotes(null); return; }
    let live = true;
    asked ??= api.quietNotes().catch(() => { asked = null; return {}; });
    asked.then((n) => live && setNotes(n));
    return () => { live = false; };
  }, [on]);
  return notes;
}

// Only for the source the chart draws: another source may well go on.
export function quietNote(notes: QuietNotes | null, indicator: string, entities: Named[], rows: SeriesRow[]): string | null {
  const per = notes?.[indicator];
  if (!per) return null;
  const drawn = new Set(rows.filter((r) => r.status === "E" && !r.is_aggregate).map((r) => `${r.entity_id}|${r.source_id}`));
  const lines: string[] = [];
  for (const e of entities) {
    const n = [...(per[e.id] ?? []), ...(per["*"] ?? [])].find((x) => drawn.has(`${e.id}|${x.source_id}`));
    if (!n) continue;
    lines.push((per[e.id]?.includes(n)
      ? `${e.name} stops at ${n.last}: this source has nothing newer for it${n.others ? ` or for ${n.others} other place${n.others === 1 ? "" : "s"}` : ", though it has for others"}.`
      : `Stops at ${n.last}: this source has nothing newer for any country.`) + (n.why ? ` ${n.why}` : ""));
  }
  const all = [...new Set(lines)];
  return all.length ? all.slice(0, 3).join(" ") + (all.length > 3 ? ` The same goes for ${all.length - 3} more here.` : "") : null;
}
