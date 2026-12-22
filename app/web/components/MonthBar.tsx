"use client";
// The month bar under a map while a layer that follows the month is on (alliances and blocs, borders of the
// time, sea ice): a slider from 1886 (1978 for sea ice alone) to last month, steps of a month or a year,
// jumps to well-known moments, Play, and Latest (follow the calendar).

import { useEffect, useRef, useState } from "react";
import { FIRST_MONTH, latestMonth, monthIndex, monthLabel, monthOf, setMapMonth, useMapMonth } from "@/lib/mapMonth";

const JUMPS: [string, string][] = [["1914-07", "1914"], ["1939-08", "1939"], ["1949-04", "NATO"], ["1955-05", "Warsaw Pact"],
  ["1962-10", "Cuba"], ["1985-07", "1985"], ["1991-12", "USSR ends"], ["2001-09", "2001"], ["2012-09", "Ice low"], ["2022-02", "2022"]];

// from: the first month when only layers with a later start are on (Weather by month: its first year held),
// stepping a month at a time like sea ice so the seasons show.
export default function MonthBar({ iceOnly = false, style = "", from }: { iceOnly?: boolean; style?: string; from?: string | null }) {
  const { month, latest } = useMapMonth();
  const first = from ?? (iceOnly ? "1978-11" : FIRST_MONTH);
  const monthly = iceOnly || !!from;
  const lo = monthIndex(first);
  const hi = monthIndex(latestMonth());
  const at = Math.max(lo, Math.min(hi, monthIndex(month)));
  const [playing, setPlaying] = useState(false);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const pos = useRef(at);
  pos.current = at;
  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);
  const go = (i: number) => setMapMonth(monthOf(Math.max(lo, Math.min(hi, i))));
  const play = () => {
    if (playing) { if (timer.current) clearInterval(timer.current); setPlaying(false); return; }
    // A year a step over long spans, a month a step for sea ice alone (the seasons show).
    const step = monthly ? 1 : 12;
    if (pos.current + step > hi) go(lo);
    setPlaying(true);
    timer.current = setInterval(() => {
      const next = pos.current + step;
      if (next > hi) { if (timer.current) clearInterval(timer.current); setPlaying(false); return; }
      go(next);
    }, monthly ? 450 : 900);
  };
  return (
    <div className={`month-bar${style ? ` map-style map-style-${style}` : ""}`} role="group" aria-label="The map's month">
      <span className="month-now" title="Alliances, borders of the time, sea ice and weather by month show this month">{monthLabel(monthOf(at))}{latest ? " (latest)" : ""}</span>
      <button className="small" onClick={() => go(at - 12)} title="A year back">«</button>
      <button className="small" onClick={() => go(at - 1)} title="A month back">‹</button>
      <input type="range" min={lo} max={hi} value={at} onChange={(e) => go(+e.target.value)} aria-label="Month" />
      <button className="small" onClick={() => go(at + 1)} title="A month on">›</button>
      <button className="small" onClick={() => go(at + 12)} title="A year on">»</button>
      <button className="small" onClick={play}>{playing ? "❚❚ Stop" : "▶ Play"}</button>
      {!latest && <button className="link small" onClick={() => setMapMonth("")}>Latest</button>}
      <span className="month-marks small">
        {JUMPS.filter(([m]) => m >= first).map(([m, label]) => (
          <button key={m} className="link small" onClick={() => setMapMonth(m)} title={monthLabel(m)}>{label}</button>
        ))}
      </span>
    </div>
  );
}
