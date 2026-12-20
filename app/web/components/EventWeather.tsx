"use client";

// The event screen's weather picker: a picture under the event map. NASA's true-colour satellite picture of a
// chosen day (the storm itself, for past days too), or the weather now (clouds from satellite, rain radar, the
// wind or rain forecast), from the same sources as the main map's weather layers.

import Link from "next/link";
import { useMemo, useState } from "react";
import EventMap from "@/components/EventMap";
import type { RasterTiles } from "@/components/WorldMap";
import type { BigEvent, Snapshot } from "@/lib/bigevents";
import { fmtHour, useRadar, useWeatherStatus, weatherRasters } from "@/lib/weather";

export type WxMode = "off" | "day" | "clouds" | "radar" | "wind" | "rain";
const MODES: { id: WxMode; label: string }[] = [
  { id: "off", label: "None" }, { id: "day", label: "Satellite on a day" }, { id: "clouds", label: "Clouds now" },
  { id: "radar", label: "Rain radar now" }, { id: "wind", label: "Wind forecast" }, { id: "rain", label: "Rain forecast" },
];
const LETTER: Partial<Record<WxMode, string>> = { clouds: ":", radar: "@", wind: ")", rain: "$" };
const TRUE_COLOUR = "VIIRS_SNPP_CorrectedReflectance_TrueColor";
const DAY_MS = 86_400_000;
const ymd = (t: number) => new Date(t).toISOString().slice(0, 10);
const dayWords = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

// The days worth a satellite look: from a day before the storm (or event) to its end, at most two weeks, none after today.
export function eventDays(ev: BigEvent, snap: Snapshot | undefined): string[] {
  const from = Date.parse(snap?.storm?.from ?? snap?.gdacs?.when ?? ev.time ?? ev.opened);
  const toRaw = Date.parse(snap?.storm?.to ?? snap?.gdacs?.to ?? "");
  if (!Number.isFinite(from)) return [];
  const today = Date.parse(`${ymd(Date.now())}T00:00:00Z`);
  const start = Date.parse(`${ymd(from)}T00:00:00Z`) - DAY_MS;
  const end = Math.min(today, Number.isFinite(toRaw) ? Date.parse(`${ymd(toRaw)}T00:00:00Z`) + DAY_MS : start + 5 * DAY_MS, start + 14 * DAY_MS);
  const out: string[] = [];
  for (let t = start; t <= end; t += DAY_MS) out.push(ymd(t));
  return out;
}

export function defaultWxMode(ev: BigEvent): WxMode {
  return ev.kind === "TC" || ev.kind === "FL" ? "day" : "off";
}

export function useEventWeather(ev: BigEvent, snap: Snapshot | undefined) {
  const [mode, setMode] = useState<WxMode>(() => defaultWxMode(ev));
  const days = useMemo(() => eventDays(ev, snap), [ev.id, snap?.storm?.from, snap?.storm?.to, snap?.gdacs?.when, snap?.gdacs?.to, ev.time]); // eslint-disable-line react-hooks/exhaustive-deps
  const [day, setDay] = useState<string | null>(null);
  // the strongest day by default: the storm's middle, else the event's own day
  const shownDay = day && days.includes(day) ? day : days[Math.min(days.length - 1, Math.max(0, Math.floor(days.length / 2)))] ?? null;
  const letters = LETTER[mode] ?? "";
  const { status: st, error } = useWeatherStatus(mode === "clouds" || mode === "wind" || mode === "rain");
  const { radar, error: radarError } = useRadar(mode === "radar");

  const rasters: RasterTiles[] = useMemo(() => {
    if (mode === "off") return [];
    if (mode === "day") {
      if (!shownDay) return [];
      const src = encodeURIComponent(`gibs:${TRUE_COLOUR}:${shownDay}`);
      return [{ tiles: `${location.origin}/api/v1/watch/pic/{z}/{x}/{y}?src=${src}`, maxzoom: 9, opacity: 1, over: true,
        attribution: "Satellite: NASA EOSDIS GIBS (VIIRS true colour)" }];
    }
    // the forecast at the hour nearest now
    return weatherRasters(letters, st, null, radar);
  }, [mode, shownDay, letters, st?.run, st?.on, radar?.frames.length]); // eslint-disable-line react-hooks/exhaustive-deps

  const old = Date.now() - Date.parse(snap?.storm?.to ?? ev.time ?? ev.opened) > 3 * DAY_MS;
  const controls = (
    <div className="small" style={{ marginTop: 6 }}>
      <div className="chips-row" role="radiogroup" aria-label="Weather on the map" style={{ alignItems: "center" }}>
        <span className="muted">On the map:</span>
        {MODES.map((m) => (
          <button key={m.id} role="radio" aria-checked={mode === m.id} className={mode === m.id ? "on" : ""}
            style={mode === m.id ? { background: "var(--accent)", color: "#fff", borderColor: "var(--accent)" } : undefined}
            onClick={() => setMode(m.id)}>{m.label}</button>))}
      </div>
      {mode === "day" && days.length > 0 && (
        <div className="chips-row" style={{ marginTop: 4, alignItems: "center" }}>
          <label htmlFor="ev-wx-day">Day</label>
          <input id="ev-wx-day" type="range" min={0} max={days.length - 1} value={Math.max(0, days.indexOf(shownDay ?? ""))}
            style={{ flex: "1 1 160px" }} aria-valuetext={shownDay ? dayWords(shownDay) : ""} onChange={(e) => setDay(days[+e.target.value])} />
          <span>{shownDay ? dayWords(shownDay) : ""}</span>
        </div>)}
      <p className="caption" style={{ margin: "4px 0 0" }}>
        {mode === "day" && (days.length
          ? "NASA's true-colour picture from the VIIRS satellite, taken in the early afternoon local time; dark stripes are gaps between its passes, and a picture for today fills in through the day."
          : "No day to show yet.")}
        {mode === "clouds" && "Clouds from satellite, about an hour old (Himawari over the Pacific and Asia, GOES over the Americas; none over Europe and Africa)."}
        {mode === "radar" && (radarError ? <span className="error">{radarError}</span> : radar?.frames.length
          ? <>Rain radar of {fmtHour(new Date((radar.frames.at(-1)?.time ?? 0) * 1000))} (RainViewer), only where there are radars: most islands and the open sea have none.</> : "Loading the rain radar…")}
        {(mode === "wind" || mode === "rain") && (error ? <span className="error">{error}</span>
          : st && !st.on ? <>Weather is switched off in <Link href="/settings#weather">Settings &gt; Climate</Link>.</>
            : st?.run ? `${st.model_name} forecast for the hour nearest now; the main map steps through the days.` : "Looking for the latest forecast…")}
        {(mode === "clouds" || mode === "radar" || mode === "wind" || mode === "rain") && old ? " This shows today, not the event's days." : ""}
      </p>
    </div>
  );
  return { rasters, controls, mode };
}

// The event map with its weather picker under it, and the storm's key when there is a track.
export function EventMapWithWeather({ ev, snap }: { ev: BigEvent; snap: Snapshot }) {
  const { rasters, controls } = useEventWeather(ev, snap);
  return (
    <>
      <EventMap ev={ev} snap={snap} rasters={rasters} />
      {controls}
    </>
  );
}
