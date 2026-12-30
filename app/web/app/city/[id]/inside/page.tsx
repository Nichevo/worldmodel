"use client";

// Inside a city: the city in 3D with its suburbs, main roads and counting places, play the day, two places
// compared, suburb figures and counting in the city's cameras.

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import AskButton from "@/components/AskButton";
import { backToMap } from "@/lib/city3d";
import CityInsideMap, { type Camera, type MapColour } from "@/components/cities/CityInsideMap";
import { CameraList, CountsCard, DayBar, PlaceCard, SuburbCard, SuburbTable, TrialCard, WebcamCard, type View } from "@/components/cities/CityInside";
import {
  AMPM_COLOURS, breaks, BUILDING_KINDS, busyColour, bytesText, camerasPct, FIRST_HOUR, hourText, insideApi, isRoadCam, loadColour, peakColour, placeAt, rampFor, slowColour, slower, speedAt, type Inside, type Roads, type RoadsBy,
  type Suburbs, type Trial, type Webcam, type WeekKind, WEEK_LABEL,
} from "@/lib/cityinside";
import { useTabName } from "@/lib/tabname";

function startHour(tz: string | null): number {
  try {
    const h = Number(new Intl.DateTimeFormat("en-GB", { hour: "2-digit", hour12: false, timeZone: tz ?? undefined }).format(new Date()));
    return Math.min(21, Math.max(6, h));
  } catch {
    return 8;
  }
}

export default function CityInsidePage() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<Inside | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [counting, setCounting] = useState(false);   // every camera is being counted, so no trial
  // Which kinds of dot are on the map. Until chosen, road counters stay off where there are cameras: they are many.
  const [camerasChosen, setCamerasChosen] = useState<boolean | null>(null);
  const [webShown, setWebShown] = useState(true);
  const [countersChosen, setCountersChosen] = useState<boolean | null>(null);
  useEffect(() => {
    const was = (k: string) => { const v = localStorage.getItem(k); return v === null ? null : v === "1"; };
    setCamerasChosen(was("inside_cameras_shown")); setCountersChosen(was("inside_counters_shown")); setWebShown(was("inside_webcams_shown") !== false);
  }, []);
  const [subs, setSubs] = useState<Suburbs | null>(null);
  const [subErr, setSubErr] = useState<string | null>(null);
  const [hour, setHour] = useState(8);
  const [weekend, setWeekend] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [view, setView] = useState<View>("hour");
  const [colourBy, setColourBy] = useState<string>("busy");
  const [shown, setShown] = useState(true);   // suburb colours and outlines on the map
  useEffect(() => { setShown(localStorage.getItem("inside_suburbs_shown") !== "0"); }, []);
  const show = (on: boolean) => { setShown(on); localStorage.setItem("inside_suburbs_shown", on ? "1" : "0"); };
  const [roads, setRoads] = useState<Roads | null>(null);
  const [roadsShown, setRoadsShown] = useState(true);
  const [roadsBy, setRoadsByOnly] = useState<RoadsBy>("speed");   // what the roads' colours show
  useEffect(() => { const v = localStorage.getItem("inside_roads_by"); if (v === "vehicles" || v === "cameras") setRoadsByOnly(v); }, []);
  const setRoadsBy = (v: RoadsBy) => { setRoadsByOnly(v); localStorage.setItem("inside_roads_by", v); };
  useEffect(() => { setRoadsShown(localStorage.getItem("inside_roads_shown") !== "0"); }, []);
  const showRoads = (on: boolean) => { setRoadsShown(on); localStorage.setItem("inside_roads_shown", on ? "1" : "0"); };
  const [live, setLive] = useState(true);   // the roads now, rather than at the hour shown
  useEffect(() => {
    let on = true;
    setRoads(null); setLive(true);
    const ask = () => insideApi.roads(id).then((r) => on && setRoads(r)).catch(() => {});
    ask();
    // NZTA's speeds are new every four minutes or so; the first answer may be from before the app read them again.
    const soon = setTimeout(ask, 15_000), timer = setInterval(() => { if (!document.hidden) ask(); }, 120_000);
    return () => { on = false; clearTimeout(soon); clearInterval(timer); };
  }, [id]);
  const [measure, setMeasure] = useState("median_income");
  const [picked, setPicked] = useState<string[]>([]);
  const [suburb, setSuburb] = useState<string | null>(null);
  const [dark, setDarkOnly] = useState(true);
  useEffect(() => { setDarkOnly(localStorage.getItem("inside_look") !== "light"); }, []);
  const setDark = (on: boolean) => { setDarkOnly(on); localStorage.setItem("inside_look", on ? "dark" : "light"); };
  const [hx, setHx] = useState(1.5);
  const [drawer, setDrawer] = useState<"list" | "trial" | "about" | null>(null);
  const [dayOpen, setDayOpen] = useState(true);
  const [sky, setSky] = useState<GeoJSON.FeatureCollection | null>(null);
  const [skyNote, setSkyNote] = useState<string | null>(null);
  useEffect(() => {
    let live = true, timer: ReturnType<typeof setTimeout> | null = null;
    setSky(null); setSkyNote(null);
    const ask = () => insideApi.skyline(id).then((r) => {
      if (!live) return;
      if (r.features) { setSky({ type: "FeatureCollection", features: r.features }); setSkyNote(null); }
      else if (r.state === "working") { setSkyNote("Reading the city's taller buildings for the far-out view (under a minute, once)…"); timer = setTimeout(ask, (r.retry_in ?? 5) * 1000); }
      else if (r.state === "failed") setSkyNote(`The far-out buildings could not be read: ${r.error}`);
    }).catch(() => {});
    ask();
    return () => { live = false; if (timer) clearTimeout(timer); };
  }, [id]);
  const [kinds, setKinds] = useState<{ url: string | null; note?: string | null } | null>(null);
  const [kindsOk, setKindsOk] = useState(true);
  const search = useSearchParams();
  const from: Camera | null = useMemo(() => {
    const v = (search.get("from") ?? "").split(",").map(Number);
    return v.length === 5 && v.every(Number.isFinite) ? { lon: v[0], lat: v[1], zoom: v[2], bearing: v[3], pitch: v[4] } : null;
  }, [search]);
  useEffect(() => { insideApi.buildings().then(setKinds).catch(() => setKinds({ url: null })); }, []);
  useTabName(d && `Inside ${d.city.name}`);

  useEffect(() => {
    let live = true;
    setD(null); setErr(null); setSubs(null); setSubErr(null);
    insideApi.inside(id).then((x) => {
      if (!live) return;
      setD(x);
      setCounting(x.counting);
      setHour(startHour(x.city.timezone));
      setPicked([]);
      if (x.suburbs_covered) {
        insideApi.suburbs(id).then((s) => live && setSubs(s)).catch((e) => live && setSubErr(String(e.message || e)));
      }
    }).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [id]);

  // The first time ever, the roads' speeds are read after the city was: ask for its day again, now with them in it.
  const [again, setAgain] = useState(false);
  useEffect(() => { setAgain(false); }, [id]);
  useEffect(() => {
    if (!d || again || !roads?.features.length || d.activity.curve_of === "speed") return;
    setAgain(true);
    insideApi.inside(id).then((x) => setD((was) => (was && was.city.city_id === x.city.city_id ? { ...was, activity: x.activity } : was))).catch(() => {});
  }, [d, roads, again, id]);

  // Another kind of week: the same places with that week's speeds.
  const week = d?.activity.week ?? null;
  const setWeek = (w: WeekKind) => {
    setLive(false);
    insideApi.inside(id, w).then((x) => setD((was) => (was && was.city.city_id === x.city.city_id ? { ...was, activity: x.activity } : was))).catch(() => {});
  };

  // The main map's Cameras layer here. Lists still being read come a few seconds later.
  const [webcams, setWebcams] = useState<Webcam[]>([]);
  const lat = d?.city.lat, lon = d?.city.lon, reach = d && d.radius_km * 1.25;
  useEffect(() => {
    setWebcams([]);
    if (lat === undefined || lon === undefined || !reach) return;
    let on = true, timer: ReturnType<typeof setTimeout> | null = null, left = 4;
    const ask = () => insideApi.webcams(lat, lon, reach).then((r) => {
      if (!on) return;
      setWebcams(r.cams);
      if (r.retry_in && left-- > 0) timer = setTimeout(ask, r.retry_in * 1000);
    }).catch(() => {});
    ask();
    return () => { on = false; if (timer) clearTimeout(timer); };
  }, [lat, lon, reach]);

  // The dots again, with what the cameras have counted since: when counting starts, after a round, and now and then.
  const refresh = useCallback(() => {
    insideApi.inside(id, week).then((x) => setD((was) => (was && was.city.city_id === x.city.city_id ? { ...was, activity: x.activity } : was))).catch(() => {});
  }, [id, week]);
  const lastRound = useRef<string | null>(null);
  useEffect(() => { lastRound.current = null; }, [id]);
  const onCounts = useCallback((on: boolean, rounds: number) => {
    setCounting(on);
    const at = `${on} ${rounds}`;
    if (lastRound.current !== null && lastRound.current !== at) refresh();
    lastRound.current = at;
  }, [refresh]);
  useEffect(() => {
    if (!counting) return;
    const t = setInterval(() => { if (!document.hidden) refresh(); }, 300_000);
    return () => clearInterval(t);
  }, [counting, refresh]);

  const onTrial = useCallback((t: Trial) => setD((x) => (x ? { ...x, trial: t } : x)), []);
  const pick = useCallback((pid: string) => setPicked((p) => (p.includes(pid) ? p : [pid, ...p].slice(0, 2))), []);

  const nowSpeed = useMemo(() => new Map((roads?.features ?? []).map((f) => [f.properties.id, f.properties.now])), [roads]);
  const hasNow = (roads?.features ?? []).some((f) => f.properties.now);
  const isLive = live && hasNow;
  const places = useMemo(() => (d?.activity.places ?? []).map((p) => {
    const now = nowSpeed.get(p.id);
    // A road's speeds: longer than its usual trip is busier, as more vehicles than usual are at a counting place.
    const pct = isLive && p.kind === "speed" ? (now && p.average ? Math.round(100 * (p.average / now - 1)) : null) : p.hourly ? placeAt(p, hour, weekend) : null;
    const colour = view === "peak" ? peakColour(p.peak_hour) : view === "ampm" ? (AMPM_COLOURS[p.am_pm ?? ""] ?? "#5b6270") : busyColour(pct);
    return { ...p, pct, colour };
  }), [d, hour, weekend, view, isLive, nowSpeed]);

  // A choice kept from another city, without counters or counted cameras here, falls back to speed.
  const byVehicles = (roads?.features ?? []).some((f) => f.properties.vehicles), byCameras = (roads?.features ?? []).some((f) => f.properties.cams.length);
  const by: RoadsBy = (roadsBy === "vehicles" && byVehicles) || (roadsBy === "cameras" && byCameras) ? roadsBy : "speed";
  // The hours that have figures in a kind of week, for what the roads' colours show; and moving to an hour, or to the
  // nearest one that has some. Kinds of day that have none can't be picked.
  const dayKinds: (WeekKind | null)[] = week ? [week, ...(["christmas", "holidays", "term"] as WeekKind[]).filter((k) => k !== week)] : [null];
  const keptHours = (k: WeekKind | null, we: boolean): number[] => {
    const part = we ? "weekend" : "weekday", a = d?.activity;
    const has: unknown[] = (by === "cameras" ? k && a?.camera_weeks?.[k]?.[part] : k ? a?.week_curves?.[k]?.[part] : a?.curve[part]) || [];
    return has.flatMap((v, i) => (v !== null && v !== false ? [i + FIRST_HOUR] : []));
  };
  const goTo = (k: WeekKind | null, we: boolean, h: number) => {
    const has = keptHours(k, we);
    setPlaying(false); setLive(false); setView("hour"); setWeekend(we);
    setHour(has.length ? has.reduce((a, b) => (Math.abs(b - h) < Math.abs(a - h) ? b : a)) : h);
    if (k && k !== week) setWeek(k);
  };
  // Colouring by the cameras starts at an hour they have counts for, rather than with every road grey.
  const loaded = Boolean(d);
  useEffect(() => {
    if (by !== "cameras" || !loaded || keptHours(week, weekend).includes(hour)) return;
    for (const k of dayKinds) for (const we of [weekend, !weekend]) if (keptHours(k, we).length) { goTo(k, we, hour); return; }
  }, [by, loaded]); // eslint-disable-line react-hooks/exhaustive-deps
  const camsAt = useCallback((cams: string[]) => {
    const pct = new Map(places.map((p) => [p.id, p.pct]));
    return camerasPct(cams, (x) => pct.get(x));
  }, [places]);
  const roadLines = useMemo(() => {
    if (!roadsShown) return [];
    const at = new Map(places.map((p) => [p.id, p]));
    return (roads?.features ?? []).map((f) => {
      if (by === "vehicles") return { ...f, colour: loadColour(f.properties.vehicles) };
      if (by === "cameras") {
        const seen = f.properties.cams.map((x) => at.get(x)).find((x) => x && (view === "peak" ? x.peak_hour != null : x.am_pm));
        return { ...f, colour: view === "hour" ? busyColour(camsAt(f.properties.cams)) : seen?.colour ?? "#5b6270" };
      }
      const p = at.get(f.properties.id);
      const colour = view !== "hour" ? p?.colour ?? "#5b6270" : slowColour(isLive ? f.properties.now : p && speedAt(p, hour, weekend), f.properties.full);
      return { ...f, colour };
    });
  }, [roads, places, roadsShown, by, camsAt, view, isLive, hour, weekend]);
  const livePct = useMemo(() => slower((roads?.features ?? []).map((f) => ({ ...f.properties, speed: f.properties.now }))), [roads]);

  const suburbPct = useMemo(() => {
    const out: Record<string, number | null> = {};
    const by = new Map(places.map((p) => [p.id, p.pct]));
    for (const [sid, pid] of Object.entries(d?.activity.suburb_place ?? {})) out[sid] = by.get(pid) ?? null;
    return out;
  }, [places, d]);

  const colour: MapColour = useMemo(() => {
    if (!shown) return { kind: "none" };
    if (colourBy === "busy") return { kind: "busy" };
    if (colourBy === "none" || !subs) return { kind: "none" };
    const vals = subs.features.map((f) => f.properties[colourBy]).filter((v): v is number => typeof v === "number");
    return { kind: "measure", id: colourBy, breaks: breaks(vals) };
  }, [colourBy, subs, shown]);

  if (err) return <div className="card"><p>{err}</p><p><Link href={`/city/${id}`}>Back to the city</Link></p></div>;
  if (!d || !kinds) return <p className="muted">Loading…</p>;
  const c = d.city;
  const cams = d.activity.places.filter((p) => p.kind === "camera"), counters = d.activity.places.filter((p) => p.kind === "road");
  const have = new Set(cams.map((p) => p.id));
  const others = webcams.filter((w) => !have.has(`cam:${w.cam.id}`));   // not a counting place already
  const roadCams = others.filter(isRoadCam), webs = others.filter((w) => !isRoadCam(w));
  const countersShown = countersChosen ?? !cams.length;
  const camerasShown = camerasChosen ?? cams.length + roadCams.length <= 150;   // London alone has hundreds
  const showCameras = (on: boolean) => { setCamerasChosen(on); localStorage.setItem("inside_cameras_shown", on ? "1" : "0"); };
  const showWebs = (on: boolean) => { setWebShown(on); localStorage.setItem("inside_webcams_shown", on ? "1" : "0"); };
  const showCounters = (on: boolean) => { setCountersChosen(on); localStorage.setItem("inside_counters_shown", on ? "1" : "0"); };
  const linkedPlace = suburb ? places.find((p) => p.id === d.activity.suburb_place[suburb]) : null;
  const legend = colour.kind === "measure" && subs ? subs.measures[colour.id] : null;

  const road = (pid: string) => { const r = roads?.features.find((f) => f.properties.id === pid)?.properties; return r ? { ...r, seen: camsAt(r.cams) } : null; };

  const askAll = () => [
    { key: "curve", kind: "data" as const, label: d.activity.curve_of === "speed" ? `${c.name}: how much longer its main roads take than at full speed` : `${c.name}: the day against its usual level`, text: [
      "Hour,Weekday %,Weekend %", ...d.activity.hours.map((h, i) => `${h},${d.activity.curve.weekday[i] ?? ""},${d.activity.curve.weekend[i] ?? ""}`)].join("\n") },
    ...(Object.entries(d.activity.week_curves ?? {}) as [WeekKind, { weekday: (number | null)[]; weekend: (number | null)[] }][])
      .filter(([k, v]) => k !== week && v.weekday.concat(v.weekend).some((x) => x !== null))
      .map(([k, v]) => ({ key: `curve-${k}`, kind: "data" as const, label: `${c.name}: the same, ${WEEK_LABEL[k].toLowerCase()}`, text: [
        "Hour,Weekday %,Weekend %", ...d.activity.hours.map((h, i) => `${h},${v.weekday[i] ?? ""},${v.weekend[i] ?? ""}`)].join("\n") })),
    ...(hasNow ? [{ key: "now", kind: "data" as const, label: "Main roads now", text: ["Road,Speed now km/h,Full speed km/h", ...(roads?.features ?? []).map((f) => `${f.properties.name},${f.properties.now ?? ""},${f.properties.full}`)].join("\n") }] : []),
    ...(byVehicles ? [{ key: "vehicles", kind: "data" as const, label: "Vehicles on an average day, one way, by road (NZTA's counters)", text: ["Road,Vehicles a day,Year", ...(roads?.features ?? []).filter((f) => f.properties.vehicles).map((f) => `${f.properties.name},${f.properties.vehicles},${f.properties.year ?? ""}`)].join("\n") }] : []),
    { key: "places", kind: "data" as const, label: "Counting places", text: [
      "Place,Source,Days,Peak hour,Morning or evening", ...d.activity.places.map((p) => `${p.name},${p.source},${p.days},${p.peak_hour ?? ""},${p.am_pm ?? ""}`)].join("\n") },
    ...(subs ? [{ key: "city", kind: "data" as const, label: "City census figures", text: Object.entries(subs.measures).map(([k, m]) => `${m.name},${subs.city[k] ?? ""},${m.unit}`).join("\n") }] : []),
  ];
  const drawerBtn = (k: "list" | "trial" | "about", label: string) => (
    <button className={drawer === k ? "on" : ""} onClick={() => setDrawer(drawer === k ? null : k)}>{label}</button>
  );

  return (
    <div className={`inside-page inside-full${dark ? " dark" : ""}${dayOpen ? " day-open" : ""}${drawer ? " drawer-open" : ""}`}>
      <div className="inside-stage">
        <CityInsideMap lat={c.lat} lon={c.lon} km={d.radius_km} dark={dark} hour={hour} hx={hx} kinds={kinds.url} from={from} outlines={shown} skyline={sky} onKinds={setKindsOk} suburbs={subs} suburbPct={suburbPct} colour={colour}
          roads={roadLines} webcams={others.filter((w) => picked.includes(w.id) || (isRoadCam(w) ? camerasShown : webShown))} places={places} shows={(p) => (p.kind === "camera" ? camerasShown : countersShown)} picked={picked} suburb={suburb} onSuburb={setSuburb} onPlace={pick} />

        <div className="inside-left">
        <div className="inside-top inside-float">
          <div>
            <p className="small" style={{ margin: 0 }}>
              {from && <><a href={backToMap()} title="Back to the map as you left it"><b>‹ Back to the map</b></a> · </>}
              <Link href="/cities">Cities</Link> · <Link href={`/city/${c.city_id}`}>{c.name}</Link> · Inside the city
            </p>
            <h1 style={{ margin: "0 0 4px", fontSize: "1.35rem" }}>Inside {c.name}</h1>
          </div>
          <div className="inside-row">
            <span className="seg sub" title="Suburb colours and outlines on the map">
              <button className={shown ? "on" : ""} onClick={() => show(true)}>Suburbs on</button>
              <button className={!shown ? "on" : ""} onClick={() => show(false)}>Off</button>
            </span>
            {shown && (
              <select value={colourBy} onChange={(e) => setColourBy(e.target.value)} aria-label="Colour suburbs by">
                <option value="busy">How busy, now</option>
                {subs && Object.entries(subs.measures).filter(([k]) => k !== "people_2018").map(([k, m]) => <option key={k} value={k}>{m.name}</option>)}
              </select>
            )}
          </div>
          {!!roads?.features.length && (
            <div className="inside-row">
              <span className="seg sub" title="Colours on the motorways and highways, one line each way">
                <button className={roadsShown ? "on" : ""} onClick={() => showRoads(true)}>Roads on</button>
                <button className={!roadsShown ? "on" : ""} onClick={() => showRoads(false)}>Off</button>
              </span>
              {roadsShown && (
                <select value={by} onChange={(e) => setRoadsBy(e.target.value as RoadsBy)} aria-label="Colour roads by" title="Speed: how fast traffic moves, from NZTA. Vehicles a day: how much traffic each road carries, from NZTA's road counters. Busy by hour: what the counted cameras along it see, against their own average.">
                  <option value="speed">Speed</option>
                  <option value="vehicles" disabled={!byVehicles}>Vehicles a day</option>
                  <option value="cameras" disabled={!byCameras}>Busy by hour{byCameras ? "" : " (needs camera counts)"}</option>
                </select>
              )}
            </div>
          )}
          {(roads?.features.length ?? 0) > 0 && roadsShown && by !== "vehicles" && (
            <div className="inside-row">
              <select value={isLive && by === "speed" ? "now" : hour} aria-label="Hour" style={{ width: 88 }} title="The hour the roads' colours are for (the time slider below moves it too)"
                onChange={(e) => { if (e.target.value === "now") { setPlaying(false); setView("hour"); setLive(true); } else goTo(week, weekend, Number(e.target.value)); }}>
                {by === "speed" && hasNow && <option value="now">Now</option>}
                {(d?.activity.hours ?? []).map((h) => { const has = keptHours(week, weekend).includes(h); return <option key={h} value={h} disabled={!has}>{hourText(h)}{has ? "" : by === "cameras" ? " (not counted yet)" : " (none kept yet)"}</option>; })}
              </select>
              <select value={`${week ?? ""}:${weekend}`} aria-label="Kind of day" title="Which days the colours are for: weekdays or the weekend, in the Christmas break, the school holidays or term time"
                onChange={(e) => { const [k, we] = e.target.value.split(":"); goTo((k || null) as WeekKind | null, we === "true", hour); }}>
                {dayKinds.flatMap((k) => [false, true].map((we) => { const has = keptHours(k, we).length > 0; return (
                  <option key={`${k}:${we}`} value={`${k ?? ""}:${we}`} disabled={!has}>{we ? "Weekend" : "Weekdays"}{k ? `, ${WEEK_LABEL[k].replace(/^[ST]/, (x) => x.toLowerCase())}` : ""}{has ? "" : " (none yet)"}</option>); }))}
              </select>
            </div>
          )}
          {(cams.length > 0 || counters.length > 0 || others.length > 0) && (
            <div className="inside-row inside-shows small">
              {cams.length + roadCams.length > 0 && (
                <label title="Road cameras. Where vehicles are counted, the ring's colour is how busy each is against its own average"><input type="checkbox" checked={camerasShown} onChange={(e) => showCameras(e.target.checked)} />
                  <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8.5" /><rect x="5" y="7" width="6.6" height="5.8" rx="1.2" /><path d="M12.2 9.4 15 7.5v4.8l-2.8-1.9z" /></svg>
                  Road cameras ({cams.length + roadCams.length})</label>
              )}
              {webs.length > 0 && (
                <label title="Beach, harbour, city and scenery webcams from the main map's Cameras layer, to look at only"><input type="checkbox" checked={webShown} onChange={(e) => showWebs(e.target.checked)} />
                  <svg className="web" width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8.5" /><rect x="5" y="7" width="6.6" height="5.8" rx="1.2" /><path d="M12.2 9.4 15 7.5v4.8l-2.8-1.9z" /></svg>
                  Webcams ({webs.length})</label>
              )}
              {counters.length > 0 && (
                <label title={counters.some((p) => p.hourly) ? "Counters in the road, by the hour" : "Counters in the road: daily or yearly averages only, nothing by the hour"}>
                  <input type="checkbox" checked={countersShown} onChange={(e) => showCounters(e.target.checked)} /><i /> Road counters ({counters.length})</label>
              )}
            </div>
          )}
          <div className="inside-row">
            <label className="small" title="Buildings drawn taller than life, so the city stands out">Height ×
              <input type="range" min={1} max={3} step={0.25} value={hx} onChange={(e) => setHx(Number(e.target.value))} style={{ width: 70, verticalAlign: "middle" }} aria-label="Height" />
              {hx.toFixed(2).replace(/\.?0+$/, "")}
            </label>
            <span className="seg sub">
              <button className={dark ? "on" : ""} onClick={() => setDark(true)}>Dark</button>
              <button className={!dark ? "on" : ""} onClick={() => setDark(false)}>Light</button>
            </span>
            <AskButton title={`Inside ${c.name}`} entity={c.country_id} parts={askAll} />
          </div>
          <div className="seg sub inside-drawer-btns">
            {subs && drawerBtn("list", `Suburbs (${subs.features.length})`)}
            {drawerBtn("trial", d.trial.state === "running" || counting ? "Camera counts ●" : "Camera counts")}
            {drawerBtn("about", "About")}
          </div>
        </div>

        {drawer && (
          <div className="inside-drawer inside-float">
            <button className="link small inside-close" onClick={() => setDrawer(null)} aria-label="Close">✕</button>
            {drawer === "list" && subs && <SuburbTable s={subs} measure={measure} setMeasure={(m) => { setMeasure(m); setColourBy(m); show(true); }} picked={suburb} onPick={setSuburb} />}
            {drawer === "trial" && c.country_id === "NZL" && <CountsCard cityId={c.city_id} city={c.name} trialOn={d.trial.state === "running"} onState={onCounts} />}
            {drawer === "trial" && !counting && <TrialCard cityId={c.city_id} nz={c.country_id === "NZL"} trial={d.trial} settings={d.trial_settings} onChange={onTrial} onPick={pick} />}
            {drawer === "trial" && <CameraList cams={cams} webcams={others} picked={picked} onPick={pick} />}
            {drawer === "about" && (
              <section className="inside-panel small">
                <p style={{ marginTop: 0 }}>Click a road, a camera or a road counter to open its card on the right, and a second to compare. Click a suburb for its figures.</p>
                <p>Buildings from Overture Maps (mostly OpenStreetMap; what each is comes from its tags, so many show as not known), heights{hx !== 1 ? ` drawn ×${hx}` : ""}. Seen from far out, the buildings 8 m or taller within 10 km stand up; closer in every building does, coloured by what it is. Light from where the sun is at the hour shown.</p>
                {roads && roads.state !== "none" && (
                  <p>Road speeds: <a href={roads.link} target="_blank" rel="noreferrer">NZTA&apos;s Journey Planner</a>, {roads.features.length} stretches of motorway and highway, one line each way.
                    They show how fast traffic moves, and leave out local streets. For how much traffic there is, colour the roads by <b>Vehicles a day</b> (the yearly average of NZTA&apos;s counters along each stretch, its own way only, and all lanes together, so a wide road shows more) or <b>Busy by hour</b> (the vehicles seen in the counted cameras along it, both ways, against each camera&apos;s own average over every kind of week counted, so a holiday can be set beside term time). {roads.state === "off" ? "Reading them is switched off in Settings › Inside a city, so these are the last ones kept."
                      : `One usual week is learned for each kind of week (read every ${roads.every_min ?? 15} minutes from 6 am to 10 pm while the app runs); after that ${roads.today?.a_day ?? 4} random checks a day look for odd days and changes. While this page is open they are read about every four minutes.`}
                    {roads.weeks ? ` Learned so far: ${roads.weeks.map((w) => `${WEEK_LABEL[w.id].toLowerCase()} ${w.done} of ${w.of} hours`).join(", ")}.` : ""}
                    {roads.used?.readings ? ` So far: ${roads.used.readings} reading${roads.used.readings === 1 ? "" : "s"}, ${bytesText(roads.used.bytes_down)} downloaded, ${bytesText(roads.used.disk_bytes)} kept.` : ""}
                    {roads.used?.error ? ` The last read failed: ${roads.used.error}` : ""}</p>
                )}
                <p style={{ marginBottom: 0 }}>Within {Math.round(d.radius_km * 1.25)} km: {cams.length} traffic cameras ({cams.filter((p) => p.counted !== false).length} counted here) and {counters.length} road counters ({counters.filter((p) => p.hourly).length} by the hour, {counters.filter((p) => !p.hourly && p.by_weekday).length} by the day, the rest with yearly averages only). Each is set against its own usual daytime level, never against another place.</p>
              </section>
            )}
          </div>
        )}
        </div>

        {(picked.length > 0 || suburb) && (
          <div className={`inside-right${picked.length > 1 ? " pair" : ""}`}>
            {suburb && subs && <div className="inside-float inside-suburb"><SuburbCard s={subs} id={suburb} place={linkedPlace} onClose={() => setSuburb(null)} /></div>}
            {picked.map((pid, i) => (
              <div key={pid} className="inside-float">
                {pid.startsWith("web:") ? others.filter((w) => w.id === pid).map((w) => <WebcamCard key={pid} w={w} slot={i === 0 ? "A" : "B"} onClear={() => setPicked((p) => p.filter((x) => x !== pid))} />)
                : <PlaceCard id={pid} road={road(pid)} slot={i === 0 ? "A" : "B"} hour={hour} weekend={weekend} week={week} onClear={() => setPicked((p) => p.filter((x) => x !== pid))} />}
              </div>
            ))}
          </div>
        )}

        <div className="inside-lower">
          <div className="inside-keys">
            {shown && legend && colour.kind === "measure" && (
              <div className="inside-legend small">
                <b>{legend.name}</b>
                <div>{rampFor(colour.id).map((r, i) => <i key={r} style={{ background: r }} title={i === 0 ? `under ${colour.breaks[0]}` : `${colour.breaks[i - 1]} and up`} />)}</div>
                <span>lowest</span><span style={{ float: "right" }}>highest</span>
              </div>
            )}
            {kinds.url && kindsOk && (
              <div className="inside-bkey small" aria-label="Building colours">
                {BUILDING_KINDS.map(([label, col]) => <span key={label}><i style={{ background: col }} />{label}</span>)}
                <span><i style={{ background: dark ? "#4a5263" : "#cfcac2" }} />not known</span>
              </div>
            )}
          </div>
          {dayOpen ? (
            <div className="inside-float inside-day">
              <button className="link small inside-close" onClick={() => setDayOpen(false)} aria-label="Hide the day bar">▾ hide</button>
              <DayBar playing={playing} setPlaying={setPlaying} hour={hour} setHour={setHour} weekend={weekend} setWeekend={(w) => { setWeekend(w); setLive(false); }} view={view} setView={setView}
                suburbs={colour.kind === "busy"} roadsBy={roadsShown && roads?.features.length ? by : null} speeds={d.activity.curve_of === "speed"} live={hasNow ? { on: isLive, set: setLive, at: roads?.at ?? null, pct: livePct, roads: roads?.features.length ?? 0 } : null}
                week={week && roads?.weeks ? { on: week, set: setWeek, all: roads.weeks, today: roads.today ?? null, curves: d.activity.week_curves ?? {} } : null}
                curve={d.activity.curve} places={d.activity.hourly_count} cityName={c.name} />
            </div>
          ) : (
            <button className="chip-btn on inside-day-open" onClick={() => setDayOpen(true)}>▴ {String(hour).padStart(2, "0")}:00 · the day</button>
          )}
        </div>

        {(!kinds.url || !kindsOk) && (
          <p className="inside-note small">{kinds.note ?? "Overture's building tiles didn't load, so buildings are coloured by height."}</p>
        )}
        {skyNote && <p className="inside-note small" style={{ top: 48 }}>{skyNote}</p>}
        {!subs && d.suburbs_covered && (
          <p className="inside-note small">{subErr ?? "Reading the suburbs and their census figures (a few seconds the first time)…"}</p>
        )}
      </div>
    </div>
  );
}
