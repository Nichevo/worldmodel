"use client";

// The extra rows on a country's map popup (not on the side panel's smaller cards): a record badge
// when the latest figure is the highest or lowest kept, what the app's own forecast expects (with its
// grade), how the country ranks in its group (best, this one, the middle, worst; /peers) and the
// calls coming up on it (/calls/entity). Each part shows once its answer is in, and not at all when
// there is none.
import { useEffect, useState } from "react";
import { api, type Forecast } from "@/lib/api";
import { calls, type Call, type Grade } from "@/lib/calls";
import { formatValue, dayText } from "@/lib/format";
import { get } from "@/lib/api";
import { useSettings } from "@/lib/settings";

type PeerRow = {
  indicator_id: string; better: "higher" | "lower"; of: number; year: number | null; middle: number | null;
  best: { name: string; value: number }; worst: { name: string; value: number };
  me: { name: string; value: number; rank: number; position: number } | null;
};
type Peers = { group: string; groups: { id: string; name?: string; label?: string }[]; rows: PeerRow[] };

const cache = new Map<string, Promise<unknown>>();
function once<T>(key: string, ask: () => Promise<T>): Promise<T> {
  if (!cache.has(key)) {
    const p = ask();
    p.catch(() => cache.delete(key));
    if (cache.size > 200) cache.clear();
    cache.set(key, p);
  }
  return cache.get(key) as Promise<T>;
}

// The latest point against all the others: "highest since 1960" or "lowest on record".
export function recordOf(points: { year: number; value: number }[]): { high: boolean; since: number } | null {
  if (points.length < 6) return null;
  const last = points[points.length - 1], rest = points.slice(0, -1);
  if (rest.every((p) => last.value > p.value)) return { high: true, since: points[0].year };
  if (rest.every((p) => last.value < p.value)) return { high: false, since: points[0].year };
  return null;
}

export function RecordBadge({ points }: { points: { year: number; value: number }[] }) {
  const r = recordOf(points);
  if (!r) return null;
  return <span className="mc-badge plain" title={`The latest figure is the ${r.high ? "highest" : "lowest"} of every year kept since ${r.since}`}>
    {r.high ? "highest" : "lowest"} since {r.since}</span>;
}

export default function PopupExtras({ entity, indicator, unit, decimals, lastYear }: {
  entity: string; indicator: string; unit: string; decimals: number; lastYear: number | null }) {
  const s = useSettings();
  const [fc, setFc] = useState<{ f: Forecast; grade: Grade | null } | null>(null);
  const [peers, setPeers] = useState<{ row: PeerRow; group: string } | null>(null);
  const [coming, setComing] = useState<Call[] | null>(null);
  useEffect(() => {
    let live = true;
    setFc(null); setPeers(null); setComing(null);
    once(`f|${indicator}|${entity}|${s.forecast_horizon}`, () => Promise.all([
      api.forecast(indicator, entity, s.forecast_horizon, false), calls.series(indicator, entity).catch(() => null)]))
      .then(([f, past]) => { if (live && f.points?.length) setFc({ f, grade: past?.grade ?? null }); }).catch(() => {});
    once(`p|${indicator}|${entity}`, () => get<Peers>(`/peers/${encodeURIComponent(entity)}`, { measures: indicator }))
      .then((d) => {
        const row = d.rows.find((r) => r.indicator_id === indicator);
        const g = d.groups.find((x) => x.id === d.group);
        if (live && row?.me && row.of > 2) setPeers({ row, group: (g?.name ?? g?.label ?? d.group).replace(/ \(\d+\)$/, "") });
      }).catch(() => {});
    once(`c|${entity}`, () => calls.entity(entity)).then((d) => live && setComing(d.calls)).catch(() => {});
    return () => { live = false; };
  }, [entity, indicator, s.forecast_horizon]);

  const fmt = (v: number) => formatValue(v, unit, decimals);
  const goal = fc?.f.points.find((p) => p.year >= (lastYear ?? 0) + 5) ?? fc?.f.points[fc.f.points.length - 1];
  const open = (coming ?? []).filter((c) => c.state === "open");
  return (
    <>
      {fc && goal && (
        <p className="small popup-expect" title={`${fc.f.model_name}; 80% range ${fmt(goal.lo80)} to ${fmt(goal.hi80)}`}>
          <b>App expects {fmt(goal.mean)}</b> by {goal.year}
          <span className="muted"> (likely {fmt(goal.lo80)} to {fmt(goal.hi80)}{fc.grade ? `; ${fc.grade.label.toLowerCase()}` : ""})</span></p>
      )}
      {peers && peers.row.me && (() => {
        const r = peers.row, me = r.me!;
        const hi = r.better === "lower" ? r.worst : r.best, lo = r.better === "lower" ? r.best : r.worst;
        return (
          <div className="popup-peers small" aria-label={`Among ${peers.group}`}>
            <div className="muted">Among {peers.group}{r.year ? `, ${r.year}` : ""}: #{me.rank} of {r.of}, counting {r.better === "lower" ? "lowest" : "highest"} first</div>
            <div className="peer4">
              <span>Highest: {hi.name}<b>{fmt(hi.value)}</b></span>
              <span className="me">{me.name}<b>{fmt(me.value)}</b></span>
              <span>Middle<b>{r.middle != null ? fmt(r.middle) : "–"}</b></span>
              <span>Lowest: {lo.name}<b>{fmt(lo.value)}</b></span>
            </div>
          </div>
        );
      })()}
      {open.length > 0 && (
        <p className="small popup-coming"><b>Coming up:</b> {open.slice(0, 2).map((c) => `${c.question}${c.due ? ` (due ${dayText(c.due)})` : ""}`).join("; ")}
          {open.length > 2 ? ` and ${open.length - 2} more` : ""} · <a href={`/entity/${entity}#coming-up`}>All</a></p>
      )}
    </>
  );
}
