"use client";

// Inside a city: the city in 3D with its suburbs and counting places, play the day, two places compared,
// suburb figures and the camera counting trial.

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import { backToMap } from "@/lib/city3d";
import CityInsideMap, { type Camera, type MapColour } from "@/components/cities/CityInsideMap";
import { DayBar, PlaceCard, SuburbCard, SuburbTable, TrialCard, type View } from "@/components/cities/CityInside";
import {
  AMPM_COLOURS, breaks, BUILDING_KINDS, busyColour, insideApi, peakColour, placeAt, rampFor, type Inside, type Suburbs, type Trial,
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
  const [subs, setSubs] = useState<Suburbs | null>(null);
  const [subErr, setSubErr] = useState<string | null>(null);
  const [hour, setHour] = useState(8);
  const [weekend, setWeekend] = useState(false);
  const [view, setView] = useState<View>("hour");
  const [colourBy, setColourBy] = useState<string>("busy");
  const [shown, setShown] = useState(true);   // suburb colours and outlines on the map
  useEffect(() => { setShown(localStorage.getItem("inside_suburbs_shown") !== "0"); }, []);
  const show = (on: boolean) => { setShown(on); localStorage.setItem("inside_suburbs_shown", on ? "1" : "0"); };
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
      setHour(startHour(x.city.timezone));
      setPicked([]);
      if (x.suburbs_covered) {
        insideApi.suburbs(id).then((s) => live && setSubs(s)).catch((e) => live && setSubErr(String(e.message || e)));
      }
    }).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [id]);

  const onTrial = useCallback((t: Trial) => setD((x) => (x ? { ...x, trial: t } : x)), []);
  const pick = useCallback((pid: string) => setPicked((p) => (p.includes(pid) ? p : [pid, ...p].slice(0, 2))), []);

  const places = useMemo(() => (d?.activity.places ?? []).map((p) => {
    const pct = p.hourly ? placeAt(p, hour, weekend) : null;
    const colour = view === "peak" ? peakColour(p.peak_hour) : view === "ampm" ? (AMPM_COLOURS[p.am_pm ?? ""] ?? "#5b6270") : busyColour(pct);
    return { ...p, pct, colour };
  }), [d, hour, weekend, view]);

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
  const linkedPlace = suburb ? places.find((p) => p.id === d.activity.suburb_place[suburb]) : null;
  const legend = colour.kind === "measure" && subs ? subs.measures[colour.id] : null;

  const askAll = () => [
    { key: "curve", kind: "data" as const, label: `${c.name}: the day against its usual level`, text: [
      "Hour,Weekday %,Weekend %", ...d.activity.hours.map((h, i) => `${h},${d.activity.curve.weekday[i] ?? ""},${d.activity.curve.weekend[i] ?? ""}`)].join("\n") },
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
          places={places} picked={picked} suburb={suburb} onSuburb={setSuburb} onPlace={pick} />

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
            {drawerBtn("trial", d.trial.state === "running" ? "Camera trial ●" : "Camera trial")}
            {drawerBtn("about", "About")}
          </div>
        </div>

        {drawer && (
          <div className="inside-drawer inside-float">
            <button className="link small inside-close" onClick={() => setDrawer(null)} aria-label="Close">✕</button>
            {drawer === "list" && subs && <SuburbTable s={subs} measure={measure} setMeasure={(m) => { setMeasure(m); setColourBy(m); show(true); }} picked={suburb} onPick={setSuburb} />}
            {drawer === "trial" && <TrialCard cityId={c.city_id} nz={c.country_id === "NZL"} trial={d.trial} settings={d.trial_settings} onChange={onTrial} onPick={pick} />}
            {drawer === "about" && (
              <section className="inside-panel small">
                <p style={{ marginTop: 0 }}>Click a dot (a counting place or a trial camera) to open its card on the right, and a second to compare. Click a suburb for its figures.</p>
                <p>Buildings from Overture Maps (mostly OpenStreetMap; what each is comes from its tags, so many show as not known), heights{hx !== 1 ? ` drawn ×${hx}` : ""}. Seen from far out, the buildings 8 m or taller within 10 km stand up; closer in every building does, coloured by what it is. Light from where the sun is at the hour shown.</p>
                <p style={{ marginBottom: 0 }}>Counting places: {d.activity.places.length} within {Math.round(d.radius_km * 1.25)} km ({d.activity.hourly_count} by the hour). Each is set against its own usual daytime level, never against another place.</p>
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
                <PlaceCard id={pid} slot={i === 0 ? "A" : "B"} hour={hour} weekend={weekend} onClear={() => setPicked((p) => p.filter((x) => x !== pid))} />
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
              <DayBar hour={hour} setHour={setHour} weekend={weekend} setWeekend={setWeekend} view={view} setView={setView}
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
