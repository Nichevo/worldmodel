"use client";

// The panels of a city's Inside the city page: the day bar (play the day, the whole city's curve), a counting
// place's card (picture, now against its own average, the last week's squares, the quiet-time finder), the
// suburb card and table, and counting in the city's cameras (all of them, or a trial of a few) with what it has used.

import type * as echarts from "echarts";
import { useCallback, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import CameraView from "@/components/CameraView";
import { CAMERA_KIND } from "@/lib/layers";
import EChart from "@/components/EChart";
import {
  busyColour, BUSY_KEY, bytesText, FIRST_HOUR, hourText, IN_WEEK, insideApi, LAST_HOUR, LOAD_KEY, loadColour, pctText, placeAt, SLOW_KEY, slowColour, slowerColour, slowerText,
  isRoadCam, speedAt, trialPicture, WEEK_LABEL,
  type Counts, type Inside, type Place, type PlaceDetail, type RoadProps, type RoadsBy, type RoadsToday, type Suburbs, type Trial, type Webcam, type Week, type WeekKind,
} from "@/lib/cityinside";
import { dayText, formatValue } from "@/lib/format";

export type View = "hour" | "ampm" | "peak";

const clock = (t: number) => new Date(t * 1000).toLocaleTimeString("en-NZ", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Pacific/Auckland" });

const Chip = ({ c }: { c: string }) => <i className="inside-chip" style={{ background: c }} />;

// What the app is doing about today's road speeds, in a sentence.
export function todayText(t: RoadsToday, weeks: Week[]): string {
  const w = weeks.find((x) => x.id === t.week);
  const times = t.checks.filter((c) => c.odd).map((c) => clock(c.t)).join(" and ");
  const last = t.checks[t.checks.length - 1];
  if (t.state === "holiday") return `Not learning today: ${t.reason}, so it can't stand for a usual week.`;
  if (t.state === "odd" && last) {
    return `Today is an odd day: ${last.area}'s main roads took ${last.pct >= 0 ? `${last.pct}% longer` : `${-last.pct}% less time`} than usual (${times}). Reading has stopped until tomorrow and today is left out.`;
  }
  if (t.state === "learning") return `Learning a usual week ${IN_WEEK[t.week]}: ${w?.done ?? 0} of ${w?.of ?? 0} hours so far${w?.again ? ", as traffic had changed" : ""}.`;
  if (!t.checks.length) return t.a_day ? `Usual for today is known. ${t.a_day} random check${t.a_day === 1 ? "" : "s"} today will tell if it is an odd day.` : "Usual for today is known, and random checks are off.";
  return last.odd ? `The ${clock(last.t)} check looked odd round ${last.area}; looking again within the hour.`
    : `Today looks usual: ${t.checks.length} of ${t.a_day} random checks made.`;
}

const WEEK_LINE: Record<WeekKind, string> = { term: "#ff922b", holidays: "#4dabf7", christmas: "#b07cf0" };

// ----------------------------------------------------------------------------- the day bar
export function DayBar({ hour, setHour, weekend, setWeekend, view, setView, curve, places, cityName, suburbs, roadsBy, speeds, live, week, playing, setPlaying }: {
  playing: boolean; setPlaying: (p: boolean) => void;
  hour: number; setHour: (h: number) => void; weekend: boolean; setWeekend: (w: boolean) => void; view: View; setView: (v: View) => void;
  curve: Inside["activity"]["curve"]; places: number; cityName: string;
  suburbs: boolean;  // suburbs are coloured by how busy they are
  roadsBy: RoadsBy | null;   // what the roads' colours show (null: they are off)
  speeds: boolean;   // the day is roads' speeds against full speed, not counts against their averages
  live: { on: boolean; set: (on: boolean) => void; at: number | null; pct: number | null; roads: number } | null;   // roads' speeds now
  week: { on: WeekKind; set: (w: WeekKind) => void; all: Week[]; today: RoadsToday | null; curves: NonNullable<Inside["activity"]["week_curves"]> } | null;   // the kind of week the speeds are for
}) {
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setHour(hour >= LAST_HOUR ? FIRST_HOUR : hour + 1), 800);
    return () => clearInterval(t);
  }, [playing, hour, setHour]);
  const line = weekend ? curve.weekend : curve.weekday;
  const others = useMemo(() => !week ? [] : (Object.keys(week.curves) as WeekKind[]).filter((k) => k !== week.on)
    .map((k) => ({ k, line: (weekend ? week.curves[k]?.weekend : week.curves[k]?.weekday) ?? [] })).filter((o) => o.line.some((v) => v !== null)), [week, weekend]);
  const own = week ? WEEK_LINE[week.on] : "#ff922b";
  const hours = Array.from({ length: LAST_HOUR - FIRST_HOUR + 1 }, (_, i) => FIRST_HOUR + i);
  const option = useCallback((): echarts.EChartsOption => ({
    grid: { left: 36, right: 10, top: 10, bottom: 22 },
    xAxis: { type: "category", data: hours.map((h) => String(h).padStart(2, "0")), axisLabel: { color: "#adb5bd", fontSize: 10 } },
    yAxis: { type: "value", splitNumber: 2, axisLabel: { color: "#adb5bd", fontSize: 10, formatter: (v: number) => `${v > 0 ? "+" : ""}${v}%` },
      splitLine: { lineStyle: { color: "rgba(255,255,255,0.08)" } } },
    tooltip: { trigger: "axis", valueFormatter: (v) => (speeds ? slowerText : pctText)(typeof v === "number" ? v : null) },
    series: [...others.map((o): echarts.LineSeriesOption => ({ type: "line", name: WEEK_LABEL[o.k], data: o.line, smooth: true, symbol: "none",
      lineStyle: { color: WEEK_LINE[o.k], width: 1.5 }, itemStyle: { color: WEEK_LINE[o.k] } })),
    { type: "line", name: week ? WEEK_LABEL[week.on] : undefined, data: line, smooth: true, symbol: "none", lineStyle: { color: own, width: 2.5 }, itemStyle: { color: own },
      areaStyle: { color: own, opacity: 0.18 },
      markLine: { symbol: "none", silent: true, lineStyle: { color: "#ffffff", type: "solid", width: 1.5 },
        label: { show: false }, data: [{ xAxis: String(hour).padStart(2, "0") }] } }],
  }), [line, hour, speeds, others, week?.on, own]); // eslint-disable-line react-hooks/exhaustive-deps
  const now = line[hour - FIRST_HOUR];
  const dayWord = `${weekend ? "a weekend day" : "a weekday"}${week ? ` ${IN_WEEK[week.on]}` : ""}`;
  return (
    <section className="inside-panel inside-daybar">
      <div className="inside-row">
        {live && <button className={`chip-btn${live.on ? " on" : ""}`} aria-pressed={live.on} onClick={() => { setPlaying(false); live.set(true); }}
          title="The roads' speeds now, from NZTA">Now</button>}
        <button className={`chip-btn${live?.on ? "" : " on"}`} onClick={() => { live?.set(false); setPlaying(!playing); }} aria-pressed={playing}>{playing ? "Pause" : "Play the day"}</button>
        <b className="inside-clock">{live?.on && live.at ? clock(live.at) : hourText(hour)}</b>
        <input type="range" min={FIRST_HOUR} max={LAST_HOUR} value={hour} onChange={(e) => { setPlaying(false); live?.set(false); setHour(Number(e.target.value)); }}
          aria-label="Hour of the day" style={{ flex: 1 }} />
        <span className="seg sub">
          <button className={!weekend ? "on" : ""} onClick={() => setWeekend(false)}>Weekdays</button>
          <button className={weekend ? "on" : ""} onClick={() => setWeekend(true)}>Weekend</button>
        </span>
        {week && (
          <select value={week.on} onChange={(e) => week.set(e.target.value as WeekKind)} aria-label="Kind of week" title="Which kind of week the roads' usual speeds are for">
            {week.all.map((w) => <option key={w.id} value={w.id} disabled={!w.days && w.id !== week.on}>{WEEK_LABEL[w.id]}{!w.days && w.next ? ` (from ${dayText(w.next)})` : ""}</option>)}
          </select>
        )}
        <span className="seg sub">
          <button className={view === "hour" ? "on" : ""} onClick={() => setView("hour")}>By hour</button>
          <button className={view === "ampm" ? "on" : ""} onClick={() => setView("ampm")}>AM or PM</button>
          <button className={view === "peak" ? "on" : ""} onClick={() => setView("peak")}>Peak hour</button>
        </span>
      </div>
      {places ? (
        <>
          {speeds ? (
            <p className="small inside-muted" style={{ margin: "4px 0 0", maxWidth: "none" }}>
              {live?.on ? <>{cityName} now: driving its main roads takes <Chip c={slowerColour(live.pct)} /><b>{slowerText(live.pct)}</b> than at full speed
                ({live.roads} stretches of motorway and highway, NZTA).</>
                : now === null || now === undefined ? <>No speeds kept yet for {hourText(hour)} on {dayWord}. They build up while the app runs.</>
                : <>{cityName} at {hourText(hour)} on {dayWord}: driving its main roads usually takes <Chip c={slowerColour(now)} /><b>{slowerText(Math.round(now))}</b> than
                  at full speed{others.map((o) => { const v = o.line[hour - FIRST_HOUR]; return v === null || v === undefined ? null
                    : <span key={o.k}>, against {slowerText(Math.round(v))} {IN_WEEK[o.k]}</span>; })}.</>}
              {week?.today && <> <span className="inside-today">{todayText(week.today, week.all)}</span></>}
            </p>
          ) : <p className="small inside-muted" style={{ margin: "4px 0 0" }}>
            {cityName} at {hourText(hour)} on {weekend ? "a weekend day" : "a weekday"}: <b style={{ color: busyColour(now) }}>{pctText(now)}</b> against
            its counting places&apos; usual daytime level ({places} place{places === 1 ? "" : "s"} counting by the hour, each against its own average).
          </p>}
          <EChart option={option} height={80} label={speeds ? "How much longer the main roads take than at full speed, by hour" : "The whole city's day against its usual level"} />
        </>
      ) : (
        <p className="small inside-muted" style={{ margin: "6px 0 0" }}>
          No counting place here counts by the hour yet, so the day curve and the hour colours are empty. New Zealand&apos;s state highway
          counts are daily totals only: hourly figures come from NZTA&apos;s live road speeds (Settings › Inside a city) or from counting its cameras.
        </p>
      )}
      <div className="inside-key small">
        {week && others.length > 0 && <><b>Lines</b>{[week.on, ...others.map((o) => o.k)].map((k) => <span key={k}><i style={{ background: WEEK_LINE[k] }} />{WEEK_LABEL[k]}</span>)}</>}
        {roadsBy === "speed" && view === "hour" && <><b>Roads, speed</b>{SLOW_KEY.map(([t, c]) => <span key={t}><i style={{ background: c }} />{t}</span>)}</>}
        {roadsBy === "vehicles" && <><b title="The yearly average of NZTA's road counters, so the hour makes no difference">Roads, vehicles a day each way (same at every hour)</b>{LOAD_KEY.map(([t, c]) => <span key={t}><i style={{ background: c }} />{t}</span>)}<span><i style={{ background: "#5b6270" }} />no counter</span></>}
        {suburbs && (roadsBy === "speed" || roadsBy === "vehicles") && view === "hour" && <b>Suburbs</b>}
        {roadsBy === "cameras" && view === "hour" && <><b title="Vehicles seen in the counted cameras along each road, against each camera's own average">Roads by their cameras{suburbs ? ", and suburbs" : ""}</b><span><i style={{ background: "#5b6270" }} />no camera, or no count yet</span></>}
        {(!speeds || suburbs || (roadsBy === "cameras" && view === "hour")) && BUSY_KEY.map(([t, c]) => <span key={t}><i style={{ background: c }} />{t}</span>)}
      </div>
    </section>
  );
}

// ----------------------------------------------------------------------------- one counting place
function Squares({ d }: { d: PlaceDetail }) {
  if (!d.rows?.length) return <p className="small inside-muted">No hour-by-hour days yet.</p>;
  const hours = Array.from({ length: LAST_HOUR - FIRST_HOUR + 1 }, (_, i) => FIRST_HOUR + i);
  const speed = d.kind === "speed";
  return (
    <div className="inside-squares" role="table" aria-label={speed ? "A usual week hour by hour" : "The last week hour by hour"}>
      <div className="inside-sq-row" role="row">
        <span />
        {hours.map((h) => <span key={h} className="inside-sq-h">{h % 3 === 0 ? String(h).padStart(2, "0") : ""}</span>)}
      </div>
      {d.rows.map((r) => (
        <div key={r.day} className="inside-sq-row" role="row">
          <span className="inside-sq-day">{r.label}</span>
          {r.cells.map((c, i) => (
            <span key={i} className={`inside-sq${c.odd ? " odd" : ""}`} style={{ background: c.pct === null ? "var(--inside-line)" : speed ? slowColour(c.v, d.full) : busyColour(c.pct) }}
              title={`${r.label} ${hourText(hours[i])}: ${c.v === null ? "no figure" : `${c.v} ${d.unit}${speed ? "" : `, ${pctText(c.pct)} against its average`}`}${c.odd ? " (unusual for this hour)" : ""}`} />
          ))}
        </div>
      ))}
      <p className="caption">{speed ? `A usual week${d.week ? ` ${IN_WEEK[d.week]}` : ""}: each square is that hour's speed against this road's full speed (${d.full} km/h), green for full speed, red for very slow.`
        : `Each square is that hour against this place's own weekday daytime average (${d.average ?? "?"} ${d.unit}).`} A ring marks an hour well off the same hour on other days.</p>
    </div>
  );
}

function Quiet({ id, weekend, speed, week }: { id: string; weekend: boolean; speed: boolean; week: WeekKind | null }) {
  const [need, setNeed] = useState(2);
  const [start, setStart] = useState(7);
  const [end, setEnd] = useState(18);
  const [rows, setRows] = useState<PlaceDetail["quiet"] | null>(null);
  useEffect(() => {
    let live = true;
    insideApi.place(id, { need, start, end, weekend, week }).then((d) => live && setRows(d.quiet)).catch(() => live && setRows([]));
    return () => { live = false; };
  }, [id, need, start, end, weekend, week]);
  const pick = (v: number, set: (n: number) => void, lo: number, hi: number, label: string) => (
    <select value={v} onChange={(e) => set(Number(e.target.value))} aria-label={label}>
      {Array.from({ length: hi - lo + 1 }, (_, i) => lo + i).map((h) => <option key={h} value={h}>{label === "Hours needed" ? `${h} h` : hourText(h)}</option>)}
    </select>
  );
  return (
    <div className="inside-quiet">
      <p className="small" style={{ margin: "6px 0 4px" }}>
        <b>{speed ? "Fastest time" : "Quietest time"}</b> for {pick(need, setNeed, 1, 6, "Hours needed")} between {pick(start, setStart, 0, 22, "From")} and {pick(end, setEnd, 1, 24, "Until")}
        {weekend ? " at the weekend" : " on weekdays"}
      </p>
      {rows === null ? <p className="small inside-muted">Working out…</p> : rows.length === 0 ? <p className="small inside-muted">Not enough days yet.</p> : (
        <ol className="small" style={{ margin: 0, paddingLeft: 18 }}>
          {rows.map((r) => (
            <li key={r.from}><b>{hourText(r.from)}–{hourText(r.to)}</b> · {speed ? `a trip takes ${!r.pct ? "the usual time" : `${Math.abs(r.pct)}% ${r.pct < 0 ? "less" : "more"} time than usual`}` : `${pctText(r.pct)} against its average`} · {speed ? "faster" : "quieter"} than the rest of that day on {r.held} of {r.of} days</li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function PlaceCard({ id, road, slot, hour, weekend, week, onClear }: { id: string; road: (RoadProps & { seen: number | null }) | null; slot: "A" | "B"; hour: number; weekend: boolean; week: WeekKind | null; onClear: () => void }) {
  const [d, setD] = useState<PlaceDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setD(null); setErr(null);
    insideApi.place(id, { week }).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [id, week]);
  if (err) return <section className="inside-panel"><p className="small">{err}</p></section>;
  if (!d) return <section className="inside-panel"><p className="small inside-muted">Loading…</p></section>;
  const pct = d.hourly ? placeAt(d, hour, weekend) : null;
  const camera = d.kind === "camera", speed = d.kind === "speed";
  const usual = speed ? speedAt(d, hour, weekend) : null;
  return (
    <section className="inside-panel inside-place">
      <div className="inside-row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}><span className="inside-slot">{slot}</span> {d.name ?? d.id}</h3>
        <span>
          <AskButton title={`${d.name ?? d.id}: busy hours`} parts={() => [{ key: "place", kind: "data", label: `${d.name}: hours against its own average`, text: [
            `Place,${d.name}`, `Source,${d.source}`, `Unit,${d.unit}`, `Own weekday daytime average,${d.average}`,
            `Hour,Weekday %,Weekend %`, ...(d.weekday ?? []).map((v, i) => `${FIRST_HOUR + i},${v ?? ""},${d.weekend?.[i] ?? ""}`),
            ...(d.rows ?? []).map((r) => `${r.day},${r.cells.map((c) => c.pct ?? "").join(" ")}`)].join("\n") }]} />
          {" · "}<button className="link small" onClick={onClear}>Remove</button>
        </span>
      </div>
      <p className="small inside-muted" style={{ margin: "2px 0 6px" }}>{d.source}{d.about ? ` · ${d.about}` : ""}{d.days ? ` · ${d.days} day${d.days === 1 ? "" : "s"} kept${d.week ? ` ${IN_WEEK[d.week]}` : ""}` : ""}</p>
      {camera && <CameraPicture d={d} hour={hour} />}
      {camera && !d.rows?.length ? (
        <p className="small">{d.missed ? missedText(d.missed) : d.counted ? "The first counts come with the next round of the cameras."
          : "Vehicles are not counted in this camera. To count them, open Camera counts and start counting in all the cameras."}</p>
      ) : d.hourly ? (
        <>
          {speed ? (
            <p style={{ margin: "4px 0" }}>
              {d.now ? <>Now <Chip c={slowColour(d.now, d.full)} /><b>{d.now} km/h</b>{d.now_at ? ` (${clock(d.now_at)})` : ""}, full speed {d.full} km/h. </> : `Full speed ${d.full} km/h. `}
              At {hourText(hour)} {weekend ? "at the weekend" : "on weekdays"}: {usual ? <><Chip c={slowColour(usual, d.full)} /><b>{usual} km/h</b> usually</> : "no speeds kept yet"}
              {d.peak_hour !== null && d.peak_hour !== undefined && d.days > 1 ? <span className="small inside-muted"> · slowest at {hourText(d.peak_hour)}</span> : null}
            </p>
          ) : <p style={{ margin: "4px 0" }}>
            {d.missed && <><b>{missedText(d.missed)}</b> </>}
            {!!d.unclear_pct && <>{d.unclear_pct}% of its pictures so far were left out as unclear. </>}
            At {hourText(hour)} {weekend ? "at the weekend" : "on weekdays"}: <b style={{ color: busyColour(pct) }}>{pctText(pct)}</b>
            {d.peak_hour !== null && d.peak_hour !== undefined ? <span className="small inside-muted"> · busiest at {hourText(d.peak_hour)}{d.am_pm && d.am_pm !== "even" ? ` (a ${d.am_pm === "am" ? "morning" : "evening"} place)` : ""}</span> : null}
          </p>}
          {road && (road.vehicles || road.seen !== null) && (
            <p className="small" style={{ margin: "4px 0" }}>
              {road.vehicles && <><Chip c={loadColour(road.vehicles)} />About <b>{road.vehicles.toLocaleString("en-NZ")} vehicles</b> go this way on an average day
                <span className="inside-muted"> (NZTA{road.year ? `, ${road.year}` : ""}, {road.counters === 1 ? "one counter" : `the middle of ${road.counters} counters`} along it)</span>. </>}
              {road.seen !== null && <>{road.cams.length === 1 ? "The camera" : `The ${road.cams.length} cameras`} along it at {hourText(hour)}: <b style={{ color: busyColour(road.seen) }}>{pctText(road.seen)}</b>{road.seen ? ` against ${road.cams.length === 1 ? "its" : "their"} own average` : ""}.</>}
            </p>
          )}
          <Squares d={d} />
          <Quiet id={d.id} weekend={weekend} speed={speed} week={week} />
        </>
      ) : (
        <>
          {d.by_weekday && <Bars title="Vehicles on an average day, by day of the week" rows={d.by_weekday.map((v, i) => [["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][i], v])} />}
          {d.yearly && <Bars title={`Vehicles on an average day, by year${d.by_weekday ? "" : " (NZTA gives no daily counts here)"}`}
            rows={d.yearly.map((v, i, a) => [d.year ? String(d.year - (a.length - 1 - i)) : i === a.length - 1 ? "latest" : `${i - a.length + 1}`, v])} />}
          <p className="caption">A road counter, not a camera. It has no figures by the hour, so it doesn&apos;t change with the time of day.</p>
        </>
      )}
    </section>
  );
}

const missedText = (why: "down" | "failed" | "unclear") => (why === "unclear" ? "Rain or mist on its glass, or poor light, spoiled its last picture, so that one is left out of the averages, not counted as a quiet road. It is tried again every round."
  : why === "down" ? "NZTA says this camera is down, so it is not being counted now. It is tried again every round, and left out of the averages, not counted as empty."
  : "Its picture could not be read in the last round, so that round has no count for it.");

// A camera that is only looked at: a webcam (beach, harbour, city, scenery) or another country's road camera.
export function WebcamCard({ w, slot, onClear }: { w: Webcam; slot: "A" | "B"; onClear: () => void }) {
  return (
    <section className="inside-panel inside-place">
      <div className="inside-row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}><span className="inside-slot">{slot}</span> {w.cam.name ?? "Webcam"}</h3>
        <button className="link small" onClick={onClear}>Remove</button>
      </div>
      <CameraView cam={{ ...w.cam, lng: w.lon, lat: w.lat }} wallButton />
      <p className="caption" style={{ marginBottom: 0 }}>{w.cam.page_only ? "" : "Only shown here. "}Nothing is counted in it.</p>
    </section>
  );
}

// A row of bars with their values, for a road counter's few figures.
function Bars({ title, rows }: { title: string; rows: [string, number | null][] }) {
  const top = Math.max(1, ...rows.map(([, v]) => v ?? 0));
  const short = (v: number | null) => (v === null ? "–" : v >= 10_000 ? `${Math.round(v / 1000)}k` : v >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(Math.round(v)));
  return (
    <div>
      <p className="small" style={{ margin: "6px 0 2px" }}>{title}</p>
      <div className="inside-weekbars">
        {rows.map(([k, v]) => (
          <span key={k} title={`${k}: ${v === null ? "no figure" : `${Math.round(v).toLocaleString("en-NZ")} vehicles a day`}`}>
            <b>{short(v)}</b><i style={{ height: `${Math.round(((v ?? 0) / top) * 48)}px` }} />{k}</span>
        ))}
      </div>
    </div>
  );
}

// A camera's picture: NZTA's own now (asked for again every minute), or the kept one nearest the hour shown.
function CameraPicture({ d, hour }: { d: PlaceDetail; hour: number }) {
  const [now, setNow] = useState(true);
  const [tick, setTick] = useState(0);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    if (!now) return;
    const t = setInterval(() => { if (!document.hidden) setTick((n) => n + 1); }, 60_000);
    return () => clearInterval(t);
  }, [now]);
  const live = now && d.image;
  const src = live ? `${d.image}${d.image!.includes("?") ? "&" : "?"}t=${Math.floor(Date.now() / 60_000)}` : trialPicture(d.id.slice(4), hour);
  return (
    <figure className="inside-pic">
      {d.counted && d.image && (
        <span className="seg sub" style={{ marginBottom: 6 }}>
          <button className={now ? "on" : ""} onClick={() => setNow(true)}>Now</button>
          <button className={!now ? "on" : ""} onClick={() => setNow(false)}>Around {hourText(hour)}</button>
        </span>
      )}
      {failed === src ? <p className="small inside-muted">{live ? "NZTA's picture did not load. It is tried again every minute." : "No picture kept for this camera yet."}</p>
        // eslint-disable-next-line @next/next/no-img-element
        : <img key={tick} src={src} alt={`${d.name} camera, ${live ? "now" : `around ${hourText(hour)}`}`} referrerPolicy="no-referrer" onError={() => setFailed(src)} />}
      {d.counted && <figcaption className="caption">{live ? "" : `The kept picture nearest ${hourText(hour)}. `}Counts are vehicles in view in a still picture (parked ones too), not vehicles passing.</figcaption>}
    </figure>
  );
}

const webKind = (w: Webcam) => (isRoadCam(w) ? "Road camera" : `Webcam, ${(CAMERA_KIND[w.cam.kind ?? ""]?.label ?? "other").toLowerCase()}`);

// Every camera in reach by name, to open without hunting for it on the map.
export function CameraList({ cams, webcams, picked, onPick }: { cams: Place[]; webcams: Webcam[]; picked: string[]; onPick: (id: string) => void }) {
  const [q, setQ] = useState("");
  const counted = cams.some((c) => c.average !== null);
  const rows = useMemo(() => {
    const want = q.trim().toLowerCase();
    return cams.filter((c) => !want || `${c.name} ${c.about ?? ""}`.toLowerCase().includes(want))
      .sort((a, b) => (b.average ?? -1) - (a.average ?? -1) || (a.name ?? "").localeCompare(b.name ?? "", "en", { numeric: true }));
  }, [cams, q]);
  const others = useMemo(() => {
    const want = q.trim().toLowerCase();
    return webcams.filter((w) => !want || `${w.cam.name} ${w.cam.about ?? ""} ${webKind(w)}`.toLowerCase().includes(want))
      .sort((a, b) => Number(isRoadCam(a)) - Number(isRoadCam(b)) || (a.cam.name ?? "").localeCompare(b.cam.name ?? "", "en", { numeric: true }));
  }, [webcams, q]);
  if (!cams.length && !webcams.length) return null;
  return (
    <section className="inside-panel">
      <div className="inside-row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
        <h3 style={{ margin: 0 }}>All {cams.length + webcams.length} cameras</h3>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a camera" aria-label="Find a camera" style={{ width: 150 }} />
      </div>
      <div className="inside-table">
        <table className="summary-table small">
          <thead><tr><th>Camera</th>{counted && <><th className="num" title="Average vehicles in view on weekdays, 6 am to 10 pm">In view</th><th className="num">Busiest</th></>}</tr></thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.id} className={picked.includes(c.id) ? "on" : ""}>
                <td><button className="link small" style={{ textAlign: "left" }} onClick={() => onPick(c.id)}>{c.name}</button>{c.about ? <div className="inside-muted" style={{ fontSize: "0.75rem" }}>{c.about}</div> : null}</td>
                {counted && <><td className="num" title={c.missed ? missedText(c.missed) : undefined}>{c.missed === "down" ? "down" : <>{c.average ?? "–"}{c.missed === "unclear" && <span className="inside-muted"> · unclear now</span>}</>}</td><td className="num">{c.days > 1 && c.peak_hour !== null && c.peak_hour !== undefined ? hourText(c.peak_hour) : "–"}</td></>}
              </tr>
            ))}
            {others.map((w) => (
              <tr key={w.id} className={picked.includes(w.id) ? "on" : ""}>
                <td colSpan={counted ? 3 : 1}><button className="link small" style={{ textAlign: "left" }} onClick={() => onPick(w.id)}>{w.cam.name}</button>
                  <div className="inside-muted" style={{ fontSize: "0.75rem" }}>{webKind(w)}{w.cam.about ? ` · ${w.cam.about}` : ""}{w.cam.page_only ? " · opens on its own page" : ""}</div></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!rows.length && !others.length && <p className="small inside-muted">No camera matches.</p>}
      </div>
    </section>
  );
}

// ----------------------------------------------------------------------------- suburbs
const fmt = (v: unknown, m?: { unit: string; decimals: number }) =>
  typeof v === "number" ? `${formatValue(v, "", m?.decimals ?? 0)}${m?.unit === "%" ? "%" : m?.unit === "NZ$" ? " NZ$" : ""}` : "–";

export function SuburbCard({ s, id, place, onClose }: { s: Suburbs; id: string; place?: Place | null; onClose: () => void }) {
  const f = s.features.find((x) => x.properties.id === id);
  if (!f) return null;
  const p = f.properties;
  return (
    <section className="inside-panel">
      <div className="inside-row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>{p.name}</h3>
        <span>
          <AskButton title={`${p.name}: suburb figures`} parts={() => [{ key: "suburb", kind: "data", label: `${p.name} against the city`, text: [
            "Figure,Suburb,City,Unit", ...Object.entries(s.measures).map(([k, m]) => `${m.name},${p[k] ?? ""},${s.city[k] ?? ""},${m.unit}`)].join("\n") }]} />
          {" · "}<button className="link small" onClick={onClose}>Close</button>
        </span>
      </div>
      <table className="summary-table small">
        <thead><tr><th>Figure</th><th className="num">Here</th><th className="num">City</th></tr></thead>
        <tbody>
          {Object.entries(s.measures).filter(([k]) => k !== "people_2018").map(([k, m]) => (
            <tr key={k} title={m.about}><td>{m.name}</td><td className="num"><b>{fmt(p[k], m)}</b></td><td className="num inside-muted">{fmt(s.city[k], m)}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="caption">{s.level} from {s.source}. {place ? `Busy colour from ${place.name}, the nearest counting place.` : "No counting place close enough to colour it by busy hours."}</p>
    </section>
  );
}

export function SuburbTable({ s, measure, setMeasure, picked, onPick }: {
  s: Suburbs; measure: string; setMeasure: (m: string) => void; picked: string | null; onPick: (id: string) => void;
}) {
  const [q, setQ] = useState("");
  const [desc, setDesc] = useState(true);
  const m = s.measures[measure];
  const rows = useMemo(() => {
    const want = q.trim().toLowerCase();
    const r = s.features.map((f) => f.properties).filter((p) => !want || p.name.toLowerCase().includes(want));
    return r.sort((a, b) => {
      const x = typeof a[measure] === "number" ? (a[measure] as number) : -Infinity, y = typeof b[measure] === "number" ? (b[measure] as number) : -Infinity;
      return desc ? y - x : x - y;
    });
  }, [s, q, measure, desc]);
  return (
    <section className="inside-panel">
      <div className="inside-row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>{s.features.length} suburbs</h3>
        <AskButton title={`Suburbs by ${m?.name}`} parts={() => [{ key: "suburbs", kind: "data", label: `Suburbs by ${m?.name}`, text: [
          `Suburb,${Object.values(s.measures).map((x) => `${x.name} (${x.unit})`).join(",")}`,
          ...rows.map((p) => `${p.name},${Object.keys(s.measures).map((k) => p[k] ?? "").join(",")}`)].join("\n") }]} />
      </div>
      <div className="inside-row" style={{ margin: "6px 0" }}>
        <input type="search" placeholder="Find a suburb" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Find a suburb" />
        <select value={measure} onChange={(e) => setMeasure(e.target.value)} aria-label="Figure">
          {Object.entries(s.measures).map(([k, x]) => <option key={k} value={k}>{x.name}</option>)}
        </select>
        <button className="link small" onClick={() => setDesc(!desc)}>{desc ? "Highest first" : "Lowest first"}</button>
      </div>
      <div className="inside-table">
        <table className="summary-table small">
          <tbody>
            {rows.map((p) => (
              <tr key={p.id} className={p.id === picked ? "on" : ""} onClick={() => onPick(p.id)} style={{ cursor: "pointer" }}>
                <td>{p.name}</td><td className="num"><b>{fmt(p[measure], m)}</b></td>
                <td className="num inside-muted">{fmt(p.people, s.measures.people)} people</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {m && <p className="caption">{m.about}</p>}
    </section>
  );
}

// ----------------------------------------------------------------------------- counting in every camera
function countsText(c: Counts): string {
  const t = c.today, w = c.weeks?.find((x) => x.id === t?.week);
  if (!t) return "";
  const last = t.checks[t.checks.length - 1];
  const off = (pct: number) => `${Math.abs(pct)}% ${pct < 0 ? "fewer" : "more"} vehicles than usual`;
  if (c.round) return `Counting now: ${c.round.done} of ${c.round.of} cameras read.`;
  if (t.state === "holiday") return `Not counting today: ${t.reason}, so it can't stand for a usual week.`;
  if (t.state === "odd" && last) return `Today is an odd day: ${off(last.pct)} (${t.checks.filter((x) => x.odd).map((x) => clock(x.t)).join(" and ")}). Counting has stopped until tomorrow and today is left out.`;
  if (c.dark) return "The sun is down, so the next round is after sunrise.";
  if (t.state === "learning") return `Learning a usual week ${IN_WEEK[t.week]}: ${w?.done ?? 0} of ${w?.of ?? 0} hours so far${w?.again ? ", as traffic had changed" : ""}.`;
  if (!last) return t.a_day ? `Usual for today is known. ${t.a_day} random check${t.a_day === 1 ? "" : "s"} today will tell if it is an odd day.` : "Usual for today is known, and random checks are off.";
  return last.odd ? `The ${clock(last.t)} check looked odd (${off(last.pct)}); looking again within the hour.` : `Today looks usual: ${t.checks.length} of ${t.a_day} random checks made.`;
}

const LINES: ["weekday" | "weekend", string, string][] = [["weekday", "Weekdays", "#ff922b"], ["weekend", "Weekend", "#4dabf7"]];

export function CountsCard({ cityId, city, trialOn, onState }: { cityId: string; city: string; trialOn: boolean; onState: (on: boolean, rounds: number) => void }) {
  const [c, setC] = useState<Counts | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const got = useCallback((x: Counts) => { setC(x); setErr(null); onState(x.state === "on", x.used?.readings ?? 0); }, [onState]);
  useEffect(() => {
    let live = true;
    const ask = () => insideApi.counts(cityId).then((x) => live && got(x)).catch((e) => live && setErr(String(e.message || e)));
    ask();
    const t = setInterval(() => { if (!document.hidden) ask(); }, 30_000);
    return () => { live = false; clearInterval(t); };
  }, [cityId, got]);
  const act = (f: () => Promise<Counts>) => { setBusy(true); f().then(got).catch((e) => setErr(String(e.message || e))).finally(() => setBusy(false)); };
  const shown = c?.today && c.curves?.[c.today.week] ? c.today.week : (Object.keys(c?.curves ?? {}) as WeekKind[])[0];
  const curve = shown ? c?.curves?.[shown] : undefined;
  const option = useCallback((): echarts.EChartsOption => ({
    grid: { left: 28, right: 8, top: 8, bottom: 20 },
    xAxis: { type: "category", data: Array.from({ length: LAST_HOUR - FIRST_HOUR + 1 }, (_, i) => String(FIRST_HOUR + i).padStart(2, "0")), axisLabel: { color: "#adb5bd", fontSize: 10 } },
    yAxis: { type: "value", splitNumber: 2, axisLabel: { color: "#adb5bd", fontSize: 10 }, splitLine: { lineStyle: { color: "rgba(128,128,128,0.18)" } } },
    tooltip: { trigger: "axis", valueFormatter: (v) => (typeof v === "number" ? `${v} vehicles` : "no figure") },
    series: LINES.map(([k, name, color]) => ({ type: "line", name, data: curve?.[k] ?? [], smooth: true, symbol: "circle", symbolSize: 4, lineStyle: { color, width: 2 }, itemStyle: { color } })),
  }), [curve]);
  const u = c?.used ?? {}, on = c?.state === "on", cost = c?.cost;
  return (
    <section className="inside-panel">
      <div className="inside-row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>Vehicles in {city}&apos;s cameras</h3>
        <span className="small inside-muted">{!c ? "" : on ? `on, ${c.cameras} cameras` : c.state === "off" ? "stopped" : "not started"}</span>
      </div>
      {!c && !err && <p className="small inside-muted">Loading…</p>}
      {c && on && <p className="small" style={{ margin: "6px 0" }}>{countsText(c)}</p>}
      {c && !on && cost && (
        <p className="small" style={{ margin: "6px 0" }}>
          Counts the vehicles in all {c.cameras} working NZTA cameras in reach. It learns one usual week for each kind of week (a round of the cameras every {cost.every_min} minutes
          in daylight), then makes {cost.check.rounds} random checks a day. On this PC, about {cost.learn.minutes} minutes of counting on a full day of learning and {cost.check.minutes} minutes
          on a day of checks.
        </p>
      )}
      {c?.weeks?.map((w) => (
        <div key={w.id} className="inside-row small" style={{ gap: 8, margin: "3px 0" }}>
          <span style={{ width: 110 }}>{WEEK_LABEL[w.id]}</span>
          <span style={{ flex: 1, height: 6, borderRadius: 3, background: "var(--inside-line)", overflow: "hidden" }} aria-hidden="true">
            <i style={{ display: "block", height: "100%", width: `${w.of ? Math.round((100 * w.done) / w.of) : 0}%`, background: WEEK_LINE[w.id] }} /></span>
          <span className="inside-muted" style={{ width: 118, textAlign: "right" }}>{!w.done && w.next ? `from ${dayText(w.next)}` : `${w.done} of ${w.of} hours`}</span>
        </div>
      ))}
      {shown && curve && (
        <>
          <p className="small" style={{ margin: "8px 0 0" }}><b>Vehicles in view, average camera</b> <span className="inside-muted">{IN_WEEK[shown]}</span></p>
          <EChart option={option} height={110} label={`Vehicles in view of an average camera by hour, ${IN_WEEK[shown]}`} />
          <div className="inside-key small">{LINES.map(([k, name, color]) => <span key={k}><i style={{ background: color }} />{name}</span>)}</div>
        </>
      )}
      <p className="caption" style={{ margin: "6px 0" }}>
        It finds about 6 in 10 of the vehicles a person can make out by day, and none after dark. Single pictures jump about, so go by the hourly averages, and compare a camera only with
        itself. Pick a camera on the map or in the list below for its picture and its own hours.
      </p>
      {!!u.pictures && (
        <table className="summary-table small">
          <tbody>
            <tr><td>Pictures counted</td><td className="num"><b>{u.pictures.toLocaleString("en-NZ")}</b> in {u.readings ?? 0} round{u.readings === 1 ? "" : "s"}{u.failed ? ` (${u.failed} could not be read)` : ""}</td></tr>
            {!!u.unclear && <tr><td title="Compared with what the same camera usually shows. They are kept, and judged again once there are clearer ones to compare them with.">Left out: rain, mist or poor light</td><td className="num">{u.unclear.toLocaleString("en-NZ")}{u.unclear_last ? ` (${u.unclear_last} in the last round)` : ""}</td></tr>}
            <tr><td>Counting time on the processor</td><td className="num">{Math.round((u.count_seconds ?? 0) / 60)} min · {((u.count_seconds ?? 0) / u.pictures).toFixed(1)} s a picture</td></tr>
            <tr><td>Downloaded · disk used</td><td className="num">{bytesText(u.bytes_down)} · {bytesText(u.disk_bytes)}</td></tr>
            {on && cost && <tr><td>A full day: learning · checks</td><td className="num">{cost.learn.minutes} min · {cost.check.minutes} min</td></tr>}
          </tbody>
        </table>
      )}
      {u.error && <p className="small error">The last round failed: {u.error}</p>}
      {err && <p className="small error">{err}</p>}
      {c && (on || c.allowed !== false) && (
        <div className="inside-row" style={{ marginTop: 8 }}>
          {on ? <button className="chip-btn" disabled={busy} onClick={() => act(() => insideApi.stopCounts(cityId))}>Stop counting</button>
            : <button className="chip-btn on" disabled={busy || trialOn || !c.cameras} onClick={() => act(() => insideApi.startCounts(cityId))}>Count all {c.cameras} cameras</button>}
          {!on && trialOn && <span className="small inside-muted">Stop the trial below first.</span>}
        </div>
      )}
      {c && !on && c.allowed === false && <p className="small inside-muted">Switched off in Settings › Inside a city.</p>}
    </section>
  );
}

// ----------------------------------------------------------------------------- the camera trial
const when = (t?: number) => (t ? new Date(t * 1000).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" }) : "–");

export function TrialCard({ cityId, nz, trial, settings, onChange, onPick }: {
  cityId: string; nz: boolean; trial: Trial; settings: Inside["trial_settings"]; onChange: (t: Trial) => void; onPick: (id: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (trial.state !== "running") return;
    const t = setInterval(() => insideApi.trial().then(onChange).catch(() => {}), 60_000);
    return () => clearInterval(t);
  }, [trial.state, onChange]);
  const u = trial.used ?? {};
  const here = trial.city_id === cityId;
  const per = u.pictures ? (u.count_seconds ?? 0) / u.pictures : null;
  const n = settings.cam_trial_cameras ?? 4, hours = settings.cam_trial_hours ?? 24, every = settings.cam_trial_every_min ?? 15;
  const close = trial.state === "running" ? trial.way === "close" : settings.cam_trial_close !== false;
  const counted = u.pictures ? trial.way === "close" : close;   // the way the counts on show were made
  const act = (f: () => Promise<Trial>) => { setBusy(true); setErr(null); f().then(onChange).catch((e) => setErr(String(e.message || e))).finally(() => setBusy(false)); };
  return (
    <section className="inside-panel">
      <div className="inside-row" style={{ justifyContent: "space-between" }}>
        <h3 style={{ margin: 0 }}>Try a few cameras for a day</h3>
        <span className="small inside-muted">{trial.state === "none" ? "not run yet" : `${trial.state}${trial.city && !here ? ` in ${trial.city}` : ""}`}</span>
      </div>
      <p className="small" style={{ margin: "6px 0" }}>
        {n} NZTA cameras picked at random in the city, a picture of each every {every} minutes for {hours} hours while the sun is up,
        vehicles counted on this PC&apos;s processor ({close ? "looking closely: a 62 MB model" : "the quick way: a 9 MB model"}, downloaded once). One small picture per
        camera per hour is kept. Change these in Settings › Inside a city.
      </p>
      <p className="caption" style={{ margin: "0 0 6px" }}>
        {counted ? "Checked by eye on 36 daylight pictures, this way finds about 6 in 10 of the vehicles a person can make out: most of the near ones, few of the far-off ones."
          : "Checked by eye, the quick way finds a third of the vehicles at best, and about 1 in 8 on wide motorway views."} So compare a camera only with itself.
        NZTA&apos;s live road speeds are the better measure of how busy the roads are.
      </p>
      {trial.state !== "none" && (
        <>
          <table className="summary-table small">
            <tbody>
              <tr><td>Started · ends</td><td className="num">{when(trial.started)} · {when(trial.ends)}</td></tr>
              <tr><td>Pictures counted</td><td className="num"><b>{u.pictures ?? 0}</b>{u.failed ? ` (${u.failed} could not be read)` : ""}</td></tr>
              <tr><td>Downloaded</td><td className="num">{bytesText(u.bytes_down)}{u.model_bytes ? ` (model ${bytesText(u.model_bytes)})` : ""}</td></tr>
              <tr><td>Counting time on the processor</td><td className="num">{Math.round(u.count_seconds ?? 0)} s{per !== null ? ` · ${per.toFixed(2)} s a picture` : ""}</td></tr>
              <tr><td>Disk used</td><td className="num">{bytesText(u.disk_bytes)}</td></tr>
              <tr><td>Graphics card</td><td className="num">not used</td></tr>
              {per !== null && <tr><td>At this rate, all ~100 Auckland cameras every 15 min in daylight</td><td className="num">about {Math.round((100 * 48 * per) / 60)} min of counting a day</td></tr>}
            </tbody>
          </table>
          {trial.state === "running" && trial.dark && <p className="small" style={{ margin: "6px 0 0" }}>The sun is down, so the next pictures are read after sunrise.</p>}
          {trial.error && <p className="small error">{trial.error}</p>}
          {trial.cameras && here && (
            <p className="small" style={{ margin: "6px 0 0" }}>Cameras: {trial.cameras.map((c, i) => (
              <span key={c.id}>{i ? ", " : ""}<button className="link small" onClick={() => onPick(`cam:${c.id}`)}>{c.name ?? c.id}</button></span>))}</p>
          )}
        </>
      )}
      <div className="inside-row" style={{ marginTop: 8 }}>
        {trial.state === "running" ? (
          <button className="chip-btn" disabled={busy} onClick={() => act(insideApi.stopTrial)}>Stop the trial</button>
        ) : nz ? (
          <button className="chip-btn on" disabled={busy} onClick={() => act(() => insideApi.startTrial(cityId))}>
            {trial.state === "none" ? "Start the trial here" : "Start a new trial here"}</button>
        ) : <span className="small inside-muted">The trial uses NZTA&apos;s cameras, so it runs in New Zealand cities.</span>}
      </div>
      {err && <p className="small error">{err}</p>}
    </section>
  );
}
