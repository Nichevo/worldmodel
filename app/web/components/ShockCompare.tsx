"use client";

import type { ECharts } from "echarts";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import EChart from "@/components/EChart";
import { align, bigMove, compareOption, foundShocks, monthName, timelineOption, WINDOWS, YEAR_WINDOWS,
  type Shock, type ShockMeasure } from "@/lib/shocks";
import { useSettings } from "@/lib/settings";

type Props = {
  points: [string, number][]; shocks: Shock[]; measure: ShockMeasure; unit: string;
  window?: [number, number]; yearly?: boolean; height?: number;
  // start on the lined-up view (the chart page's "Compare these" opens straight on it)
  startCompared?: boolean; label: string;
  // extra controls on the same row as the window buttons (area, series, country, money)
  controls?: React.ReactNode;
};

// One series with its shocks: the long timeline with a band per shock (the band is exactly the
// stretch compared) and "Compare the shocks", where every shock starts at 100 (or 0 points) and
// the newest one is bold. Hovering a band or a line shows its note; a click on a band lines them
// up with that shock picked; a click on a line opens its Big episode page when it has one.
export default function ShockCompare({ points, shocks, measure, unit, window: win0, yearly = false, height = 420, startCompared = false,
  label, controls }: Props) {
  const s = useSettings();
  // the usual windows, plus the area's own when it is not one of them (unemployment: 6 months before, 3 years after)
  const windows = useMemo(() => {
    const base = yearly ? YEAR_WINDOWS : WINDOWS;
    return win0 && !base.some((w) => w.w[0] === win0[0] && w.w[1] === win0[1])
      ? [{ w: win0, label: `−${win0[0]} to +${win0[1]} months` }, ...base] : base;
  }, [yearly, win0?.[0], win0?.[1]]); // eslint-disable-line react-hooks/exhaustive-deps
  const [win, setWin] = useState<[number, number]>(win0 ?? windows[0].w);
  useEffect(() => { if (win0) setWin(win0); }, [win0?.[0], win0?.[1]]); // eslint-disable-line react-hooks/exhaustive-deps
  const [compared, setCompared] = useState(startCompared);
  const [hot, setHot] = useState<string | null>(null);
  const [narrow, setNarrow] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => setNarrow(e.contentRect.width < 700));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const found = useMemo(() => (s.shocks_found ? foundShocks(points, shocks, measure, win) : []), [s.shocks_found, points, shocks, measure, win]);
  const all = useMemo(() => [...shocks, ...found].sort((a, b) => a.start.localeCompare(b.start)), [shocks, found]);
  const paths = useMemo(() => align(points, all, win[0], win[1], measure), [points, all, win, measure]);
  const option = useCallback(() => (compared ? compareOption(paths, measure, win, hot, yearly, narrow)
    : timelineOption(points, all, win, unit, hot, yearly)), [compared, paths, measure, win, hot, yearly, narrow, points, all, unit]);
  const router = useRouter();
  const byId = useMemo(() => new Map(all.map((x) => [x.id, x])), [all]);
  // the chart's own events, kept in refs so the handlers set once still see the latest state
  const state = useRef({ compared, byId });
  state.current = { compared, byId };
  const onReady = useCallback((c: ECharts) => {
    const idOf = (p: { componentType?: string; seriesId?: string; data?: unknown }) => {
      const d = (Array.isArray(p.data) ? p.data[0] : p.data) as { shockId?: string } | undefined;
      if (p.componentType === "markArea" || (p.seriesId === "labels" && d?.shockId)) return d?.shockId ?? null;
      if (p.componentType === "series" && p.seriesId && state.current.byId.has(p.seriesId)) return p.seriesId;
      return null;
    };
    c.on("mouseover", (p) => { const id = idOf(p as never); if (id) setHot(id); });
    c.on("globalout", () => setHot(null));
    c.on("click", (p) => {
      const id = idOf(p as never);
      if (!id) return;
      if (!state.current.compared) { setCompared(true); setHot(id); return; }
      const ep = state.current.byId.get(id)?.episode;
      if (ep) router.push(`/episodes/${ep}`);
    });
  }, [router]);

  const pick = (hot && byId.get(hot)) || paths.find((p) => p.latest)?.shock || all.at(-1);
  const pickPath = pick ? paths.find((p) => p.shock.id === pick.id) : undefined;
  const move = pickPath ? bigMove(pickPath, measure, yearly) : null;
  const missing = all.filter((x) => !x.found && !paths.some((p) => p.shock.id === x.id));
  if (!points.length) return <><div className="chips-row small" style={{ gap: 8, flexWrap: "wrap" }}>{controls}</div>
    <p className="muted">No figures stored for this series yet. They arrive with <code>.\refresh.bat</code>.</p></>;
  return (
    <div ref={box}>
      <div className="chips-row small" style={{ justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
        <span className="chips-row small" style={{ gap: 8, flexWrap: "wrap" }}>
          {controls}
          <span className="seg small" role="group" aria-label="Months compared">
            {windows.map((w) => <button key={w.label} className={win[0] === w.w[0] && win[1] === w.w[1] ? "on" : ""}
              aria-pressed={win[0] === w.w[0] && win[1] === w.w[1]} onClick={() => setWin(w.w)}>{w.label}</button>)}
          </span>
        </span>
        <button className="link" onClick={() => setCompared(!compared)} aria-pressed={compared}
          title={compared ? "Back to the long timeline" : "Line every shock up at its start, the start = 100"}>
          {compared ? "Back to the timeline" : "Compare the shocks"}</button>
      </div>
      <p className="small muted" style={{ margin: "6px 0 0" }}>
        {compared ? (measure === "index" ? "Each shock's start = 100" : "Change in points from each shock's start")
          + `, from ${win[0] / (yearly ? 12 : 1)} ${yearly ? "years" : "months"} before to ${win[1] / (yearly ? 12 : 1)} after. Hover a line for its note${all.some((x) => x.episode) ? "; click one to open its Big episode page" : ""}.`
          : `Each grey band is the stretch the comparison draws. Hover a band for its note, click it to compare.`}
      </p>
      <EChart option={option} height={height} label={label} onReady={onReady} />
      {pick && (
        <div className="shock-note" aria-live="polite">
          <b><i>{pick.title}</i>{move ? `, ${move.text}` : ""}</b> <span className="muted small">from {monthName(pick.start)}</span>
          <br /><span className="small">{pick.note}</span>
          {pick.url && <> <a className="small" href={pick.url} target="_blank" rel="noreferrer">Read more</a></>}
          {pick.episode && <> · <a className="small" href={`/episodes/${pick.episode}`}>Big episode page</a></>}
        </div>
      )}
      {missing.length > 0 && <p className="caption">Not drawn (no figure at the start): {missing.map((x) => `${x.start.slice(0, 4)} ${x.title}`).join(", ")}.</p>}
      {found.length > 0 && <p className="caption">Dashed grey lines are big moves the app found itself (Settings: Found shocks).</p>}
    </div>
  );
}
