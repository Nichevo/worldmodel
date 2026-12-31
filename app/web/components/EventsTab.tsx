"use client";

// Satellite > Disasters and events: GDACS alerts and Copernicus EMS emergency maps, and for any event
// (or any place and day) before and after satellite pictures with the mappers' outlines on top,
// their counts of damage, UNOSAT's assessments and Maxar's sharp pictures as links.

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import Grid from "@/components/Grid";
import ThenNow, { type Overlay } from "@/components/ThenNow";
import { useSettings } from "@/lib/settings";
import {
  askEventChange, type Ems, emsActivation, eventList, eventPair, eventPictures, type EventPicture, type EventRow, type Inside, insideEvent, maxarList, type MaxarEvent, pictureSources,
  type Unosat, unosatList,
} from "@/lib/watches";
import { distanceKm } from "@/lib/distance";
import { dayText, plainText } from "@/lib/format";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const day = (s?: string | null) => (s ? s.slice(0, 10) : "");
const dayWords = (s?: string | null) => dayText(day(s));
const km = distanceKm;
type Filter = "all" | "ems" | "red" | "orange";

export default function EventsTab({ start, model }: { start?: { lon?: number; lat?: number; day?: string; event?: string }; model?: string | null }) {
  const s = useSettings();
  const [list, setList] = useState<{ rows: EventRow[]; notes: string[]; attribution: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [q, setQ] = useState("");
  const [sel, setSel] = useState<EventRow | null>(null);
  const [place, setPlace] = useState<{ lon: number; lat: number; day: string; zoom: number } | null>(
    start?.lon != null && start?.lat != null && start?.day ? { lon: start.lon, lat: start.lat, day: start.day, zoom: 12 } : null);
  const [pics, setPics] = useState<{ pictures: EventPicture[]; notes: string[] } | null>(null);
  const [ems, setEms] = useState<Ems | null>(null);
  const [emsErr, setEmsErr] = useState<string | null>(null);
  const [layersOn, setLayersOn] = useState<Record<string, boolean>>({});
  const [unosat, setUnosat] = useState<Unosat[] | null>(null);
  const [inside, setInside] = useState<Inside | null>(null);
  const [maxar, setMaxar] = useState<MaxarEvent[]>([]);
  const [missing, setMissing] = useState<string | null>(null); // the event the link asked for, not in the list
  const [form, setForm] = useState({ lon: start?.lon?.toFixed(4) ?? "", lat: start?.lat?.toFixed(4) ?? "", day: start?.day ?? "" });

  useEffect(() => {
    eventList(6).then((d) => {
      setList(d);
      if (start?.event) {
        const hit = d.rows.find((r) => r.id === start.event);
        if (hit) pick(hit);
        else setMissing(start.event);
      } else if (start?.lon == null) { // nothing asked for: open on the newest large one, a red alert or one the mappers worked on
        const newest = [...d.rows].filter((r) => r.lon != null).sort((a, b) => b.when.localeCompare(a.when));
        const hit = newest.find((r) => r.alert === "red" || r.source === "ems") ?? newest.find((r) => r.alert === "orange") ?? newest[0];
        if (hit) pick(hit);
      }
    }).catch((e) => setErr(errText(e)));
    maxarList().then((d) => setMaxar(d.rows)).catch(() => undefined);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // the pictures for the place and day
  useEffect(() => {
    if (!place) return;
    setPics(null);
    eventPictures(place.lon, place.lat, place.day).then(setPics).catch((e) => setPics({ pictures: [], notes: [errText(e)] }));
  }, [place?.lon, place?.lat, place?.day]); // eslint-disable-line react-hooks/exhaustive-deps

  const nearbyEms = (r: EventRow) => (list?.rows ?? []).filter((e) => e.source === "ems" && e.lon != null && r.lon != null
    && km([e.lon, e.lat!], [r.lon, r.lat!]) < 600 && Math.abs(Date.parse(e.when) - Date.parse(r.when)) < 21 * 86_400_000);

  function pick(r: EventRow) {
    setSel(r);
    setEms(null);
    setEmsErr(null);
    setLayersOn({});
    setUnosat(null);
    setInside(null);
    if (r.lon != null && r.lat != null) setPlace({ lon: r.lon, lat: r.lat, day: day(r.when), zoom: r.source === "ems" ? 11 : 9 });
    const code = r.source === "ems" ? r.id : nearbyEms(r)[0]?.id;
    if (r.lon != null && r.lat != null) insideEvent({ lon: r.lon, lat: r.lat, kind: r.kind, ems: code, name: r.name }).then(setInside).catch(() => setInside(null));
    if (code) {
      emsActivation(code).then((d) => {
        setEms(d);
        const first = d.areas.find((a) => a.products.some((p) => p.layers.length));
        if (first?.bbox) setPlace({ lon: (first.bbox[0] + first.bbox[2]) / 2, lat: (first.bbox[1] + first.bbox[3]) / 2, day: day(d.event_time || d.when), zoom: 13 });
        const on: Record<string, boolean> = {};
        for (const a of d.areas) for (const p of a.products) for (const l of p.layers) if (!["notAnalysedA", "hydrographyA", "modelledEventA"].includes(l.what)) on[l.id] = true;
        setLayersOn(on);
      }).catch((e) => setEmsErr(errText(e)));
    }
    const iso = r.iso3 ?? null;
    unosatList(iso ?? undefined).then((d) => setUnosat(d.rows.slice(0, iso ? 12 : 0))).catch(() => setUnosat([]));
  }

  const rows = useMemo(() => (list?.rows ?? []).filter((r) => (filter === "all" ? true : filter === "ems" ? r.source === "ems" : r.alert === filter))
    .filter((r) => !q || plainText(`${r.label} ${r.country ?? ""} ${(r.countries ?? []).join(" ")}`).includes(plainText(q))), [list, filter, q]);
  const overlays: Overlay[] = useMemo(() => (ems?.areas ?? []).flatMap((a) => a.products.flatMap((p) => p.layers.filter((l) => layersOn[l.id])
    .map((l) => ({ id: l.id, tiles: l.tiles, source_layer: l.source_layer, draw: l.draw, colour: l.colour, label: l.label })))), [ems, layersOn]);
  const extra = useMemo(() => pictureSources(pics?.pictures ?? []), [pics]);
  const pair = useMemo(() => eventPair(pics?.pictures ?? []), [pics]);
  const about = sel ? `${sel.label} (${sel.source === "ems" ? "Copernicus EMS activation" : `GDACS ${sel.alert ?? ""} alert`}), ${day(sel.when)}${sel.country ? `, ${sel.country}` : ""}. ${sel.about ?? ""}`
    : place ? `A place at ${place.lat.toFixed(3)}, ${place.lon.toFixed(3)} round ${dayText(place.day)}.` : "";
  // Maxar's releases over the event's place (within about 50 km of its box), else by name
  const maxarHits = sel ? maxar.filter((m) => {
    if (m.box && sel.lon != null && sel.lat != null) {
      const pad = 0.5;
      if (sel.lon >= m.box[0] - pad && sel.lon <= m.box[2] + pad && sel.lat >= m.box[1] - pad && sel.lat <= m.box[3] + pad) return true;
    }
    const words = `${sel.country ?? ""} ${(sel.countries ?? []).join(" ")} ${sel.name}`.toLowerCase().split(/[^a-z]+/).filter((w) => w.length > 3);
    return words.some((w) => m.title.toLowerCase().includes(w) || m.id.toLowerCase().includes(w));
  }) : [];
  const go = () => {
    const lon = +form.lon, lat = +form.lat;
    if (!Number.isFinite(lon) || !Number.isFinite(lat) || !/^\d{4}-\d{2}-\d{2}$/.test(form.day)) { setErr("Give a longitude, latitude and day (YYYY-MM-DD)."); return; }
    setErr(null);
    setSel(null);
    setEms(null);
    setPlace({ lon, lat, day: form.day, zoom: 12 });
  };

  if (s.watch_disasters === false) return <div className="card"><p className="small">Disasters and events are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p></div>;
  return (
    <>
      <Grid className="list-first">
        <div className="card list-first-list">
          <h3>Events</h3>
          <div className="chips-row small">
            {([["all", "All"], ["ems", "Mapped by EMS"], ["red", "Red alerts"], ["orange", "Orange"]] as const).map(([v, t]) => (
              <button key={v} className={filter === v ? "on" : ""} onClick={() => setFilter(v)}>{t}</button>))}
          </div>
          <input type="search" placeholder="Filter: place or kind" value={q} onChange={(e) => setQ(e.target.value)} style={{ width: "100%", marginBottom: 6 }} />
          {err && <p className="small error">{err}</p>}
          {list?.notes.map((n, i) => <p key={i} className="small warn-text">{n}</p>)}
          {!list && !err && <p className="small muted">Reading GDACS and Copernicus EMS…</p>}
          <ul className="small" style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {rows.slice(0, 300).map((r) => (
              <li key={`${r.source}:${r.id}`} style={{ padding: "5px 0", borderBottom: "1px solid var(--line)" }}>
                <button className={`link${sel?.id === r.id ? " on" : ""}`} style={{ textAlign: "left", fontWeight: sel?.id === r.id ? 700 : 400 }} onClick={() => pick(r)}>
                  <span style={{ display: "inline-block", width: 9, height: 9, borderRadius: 5, marginRight: 6,
                    background: r.alert === "red" ? "#c92a2a" : r.alert === "orange" ? "#f08c00" : "#1971c2" }} />{r.label}</button>
                <div className="muted">{dayWords(r.when)}{r.country ? ` · ${r.country}` : r.countries?.length ? ` · ${r.countries.join(", ")}` : ""}{r.source === "ems" ? " · EMS maps" : ""}</div>
              </li>))}
          </ul>
          <h4>Any place and day</h4>
          <div className="chips-row small">
            <input aria-label="Latitude" placeholder="Latitude" value={form.lat} onChange={(e) => setForm({ ...form, lat: e.target.value })} style={{ width: 90 }} />
            <input aria-label="Longitude" placeholder="Longitude" value={form.lon} onChange={(e) => setForm({ ...form, lon: e.target.value })} style={{ width: 90 }} />
            <input aria-label="Day" type="date" value={form.day} onChange={(e) => setForm({ ...form, day: e.target.value })} />
            <button onClick={go}>Pictures</button>
          </div>
          {list?.attribution && <p className="caption">{list.attribution}</p>}
        </div>

        <div style={{ minWidth: 0 }}>
          {sel && (
            <div className="card">
              <h3 style={{ marginTop: 0 }}>{sel.label}</h3>
              <p className="small" style={{ margin: "2px 0" }}>{dayWords(sel.when)}{sel.country ? `, ${sel.country}` : ""}{sel.severity ? `. ${sel.severity}` : ""}
                {sel.page && <> · <a href={sel.page} target="_blank" rel="noreferrer">{sel.source === "ems" ? "On Copernicus EMS" : "On GDACS"}</a></>}</p>
              {sel.about && <p className="small muted">{sel.about}</p>}
              {sel.source === "gdacs" && !ems && !emsErr && nearbyEms(sel).length === 0 && <p className="small muted">Copernicus EMS has not mapped this one (none within 600 km and three weeks).</p>}
              {emsErr && <p className="small warn-text">{emsErr}</p>}
            </div>)}
          {sel && inside && <InsideCard d={inside} />}
          {ems && (
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Mapped by Copernicus EMS: {ems.code} {ems.name !== sel?.label ? `(${ems.name})` : ""}</h3>
              {Object.keys(ems.stats).length > 0 && <p className="small">{Object.entries(ems.stats).map(([k, v]) => `${k}: ${typeof v === "number" ? v.toLocaleString() : v}`).join(" · ")}</p>}
              <div className="scroll"><table className="summary-table small">
                <thead><tr><th>Area</th><th>Map</th><th>Pictures used</th><th>Counts (affected of total)</th><th>Outlines on the pictures</th></tr></thead>
                <tbody>{ems.areas.flatMap((a) => a.products.map((p, i) => (
                  <tr key={`${a.number}-${i}`}>
                    <td>{i === 0 && <>{a.bbox ? <button className="link" onClick={() => setPlace({ lon: (a.bbox![0] + a.bbox![2]) / 2, lat: (a.bbox![1] + a.bbox![3]) / 2, day: place?.day ?? day(ems.event_time), zoom: 13 })}>{a.name}</button> : a.name}</>}</td>
                    <td>{p.label}{p.monitoring ? ` (update ${p.monitoring})` : ""}<br /><span className="muted">{dayWords(p.delivered)}</span></td>
                    <td>{p.pictures.map((x, j) => <div key={j}>{x.sensor} {x.detail ? `(${x.detail})` : ""} {dayWords(x.taken)}</div>)}</td>
                    <td>{p.counts.filter((c) => c.affected != null || typeof c.total === "number").slice(0, 6).map((c, j) => (
                      <div key={j}>{c.thing ?? c.group}: {c.affected != null ? `${c.affected.toLocaleString()} of ` : ""}{typeof c.total === "number" ? c.total.toLocaleString() : c.total}{c.unit ? ` ${c.unit}` : ""}</div>))}</td>
                    <td>{p.layers.map((l) => (
                      <label key={l.id} style={{ display: "block" }}><input type="checkbox" checked={!!layersOn[l.id]} onChange={(e) => setLayersOn({ ...layersOn, [l.id]: e.target.checked })} />{" "}
                        <i style={{ display: "inline-block", width: 9, height: 9, background: l.colour, marginRight: 4 }} />{l.label}</label>))}
                      {p.download && <a className="small" href={p.download}>Files</a>}</td>
                  </tr>)))}</tbody>
              </table></div>
              <p className="caption">Outlines and counts as drawn by {ems.attribution}, from the pictures listed; buildings are coloured by damage grade: dark red destroyed, red damaged,
                orange possibly damaged, green no visible damage. <a href={ems.page} target="_blank" rel="noreferrer">The activation on EMS</a>
                {ems.report && <> · <a href={ems.report} target="_blank" rel="noreferrer">Their report</a></>}</p>
            </div>)}

          {place ? (
            <>
              {pics?.notes.map((n, i) => <p key={i} className="small warn-text">{n}</p>)}
              {!pics && <p className="small muted">Finding pictures before and after {dayText(place.day)}…</p>}
              {pics && !pics.pictures.length && <p className="small warn-text">No pictures were found round {dayText(place.day)} here.</p>}
              <ThenNow key={`${place.lon},${place.lat},${place.day}`} start={{ lon: place.lon, lat: place.lat, zoom: place.zoom }} model={model} places={false}
                extra={extra} pair={pair} overlays={overlays} onTimelapse={() => {}}
                onAsk={(lon, lat, zoom, a, b) => void askEventChange(lon, lat, zoom, a, b, about, model)} />
              <p className="caption">Before and after: the clearest Sentinel-2 pictures (10 m) in the 45 days either side, Sentinel-1 radar (sees through cloud and at night;
                flood water shows black), and NASA&apos;s daily true colour (smoke, dust) and night lights (lights out after storms and wars; cloud hides them). What changed? sends
                both pictures to your local AI, whose answer is a reading, not a damage count.</p>
            </>
          ) : <div className="card">
            {start?.event && !list && !err ? <p className="small muted">Opening event {start.event}: reading GDACS and Copernicus EMS (the first read can take a minute)…</p>
              : missing ? <p className="small warn-text">Event {missing} is not in the last six months of GDACS and Copernicus EMS events{err ? "" : " the app could read"}.
                  {list?.notes.length ? ` ${list.notes.join(" ")}` : ""} Pick one from the list, or give a place and a day.</p>
              : <p className="small muted">Pick an event, or give a place and a day, for pictures before and after.</p>}</div>}

          {sel && (unosat?.length || maxarHits.length) ? (
            <div className="card">
              {!!unosat?.length && <>
                <h4 style={{ marginTop: 0 }}>UNOSAT assessments for {sel.country ?? "this country"}</h4>
                <ul className="small">{unosat.map((u) => <li key={u.id}><a href={u.page} target="_blank" rel="noreferrer">{u.title}</a> <span className="muted">{dayText(u.when)}</span>
                  {u.damage && <span className="chip-conf conf-medium" style={{ marginLeft: 6 }}>damage</span>}</li>)}</ul>
                <p className="caption">UNOSAT (UNITAR), via the Humanitarian Data Exchange: maps and files of damage, floods and shelters they counted from sharp pictures.</p>
              </>}
              {!!maxarHits.length && <>
                <h4>Maxar/Vantor and Planet sharp pictures that may be this event</h4>
                <ul className="small">{maxarHits.map((m) => <li key={m.id}><a href={m.page} target="_blank" rel="noreferrer">{m.title}</a>
                  {m.first ? <span className="muted"> {dayText(m.first)}{m.last && m.last !== m.first ? ` to ${dayText(m.last)}` : ""}, {m.pictures} pictures</span> : null}
                  {m.centre ? <> · <Link href={`/spotting?tab=thennow&lon=${m.centre[0]}&lat=${m.centre[1]}&z=14`}>Then and now</Link></> : null}</li>)}</ul>
                <p className="caption">Maxar Open Data Program, now called Vantor, and Planet&apos;s disaster data (both CC BY-NC 4.0): very sharp pictures released for big disasters, matched by place (or name).
                  Those covering the picked place are also in the Before and After lists above.</p>
              </>}
            </div>) : null}
        </div>
      </Grid>
    </>
  );
}

const PLACE_NAMES: Record<string, string> = { major_cities: "Big cities", ports: "Ports", airports: "Airports", power_plants: "Power plants", refineries: "Refineries",
  lng_terminals: "LNG terminals", hospitals: "Hospitals", datacentres: "Data centres" };

// What is inside the event's area: people, places, crops and animals the app already holds, and
// the commodities that makes it matter to.
export function InsideCard({ d }: { d: Inside }) {
  const places = Object.entries(d.places).sort((a, b) => Object.keys(PLACE_NAMES).indexOf(a[0]) - Object.keys(PLACE_NAMES).indexOf(b[0]));
  const crops = (d.farming?.crops ?? []).filter((c) => (c.of_world ?? 0) >= 0.0005).slice(0, 5);
  const animals = (d.farming?.animals ?? []).filter((c) => (c.of_world ?? 0) >= 0.0005).slice(0, 4);
  return (
    <div className="card">
      <h3 style={{ marginTop: 0 }}>What is inside</h3>
      <p className="small" style={{ margin: "2px 0 6px" }}>{d.words}</p>
      {places.length > 0 && (
        <div className="scroll"><table className="summary-table small"><tbody>
          {places.map(([lid, o]) => (
            <tr key={lid}><td>{PLACE_NAMES[lid] ?? lid}</td><td>{o.count}</td>
              <td>{o.items.slice(0, 5).map((i) => i.name).join(", ")}{o.count > 5 ? " …" : ""}
                {Object.keys(o.mw_by_fuel).length > 0 && <span className="muted"> ({Object.entries(o.mw_by_fuel).map(([f, mw]) => `${f} ${mw.toLocaleString()} MW`).join(", ")})</span>}</td></tr>))}
        </tbody></table></div>)}
      {(crops.length > 0 || animals.length > 0) && (
        <p className="small" style={{ margin: "6px 0" }}><b>Farming: </b>{[...crops, ...animals].map((c) => `${c.name} ${((c.of_world ?? 0) * 100).toFixed(1)}% of the world's`).join(" · ")}</p>)}
      {d.sectors.length > 0 && (
        <p className="small" style={{ margin: "6px 0" }}><b>So what: </b>it bears on {d.sectors.slice(0, 6).map((s, i) => (
          <span key={s.id}>{i ? ", " : ""}<Link href={`/sectors/${s.id}`}>{s.name}</Link> <span className="muted">({s.why.join("; ")})</span></span>))}.</p>)}
      {d.notes.map((n) => <p key={n} className="caption">{n}</p>)}
    </div>
  );
}
