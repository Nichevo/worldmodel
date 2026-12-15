"use client";

// Satellite > What changed?: the satellite watches' finds behind three ways in (near places you
// watch, in the news, for a commodity). Each find says how sure, how old its picture is, and
// "so what": the places the map knows near it and the figures it bears on.

import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import AskButton from "@/components/AskButton";
import WorldMap, { type MapMark } from "@/components/WorldMap";
import { refreshSettings, useSettings } from "@/lib/settings";
import { addZone, removeZone, zoneList } from "@/lib/zones";
import { CONF_LABEL, confClass, notNow, PLANT_STATE, satHome, type SatCommodity, type SatDoor, type SatFind, type SatHome, setWatchMark, type MarkKind } from "@/lib/watches";

const DOORS: { id: SatDoor; label: string; hint: string }[] = [
  { id: "near", label: "Near places I watch", hint: "New Zealand, your fields, the farming regions and places you add" },
  { id: "news", label: "In the news", hint: "Disasters and what is inside them, oil slicks, ships meeting at sea, plants gone quiet" },
  { id: "commodity", label: "For a commodity", hint: "Wheat, dairy, oil, gas, coal and more: finds where they are grown, refined or burnt" },
];
const COLOUR: Record<string, string> = { field: "#2b8a3e", region: "#2b8a3e", official: "#1c7ed6", built: "#1c7ed6", gone: "#e8590c", bare: "#862e9c",
  radar: "#f08c00", dark: "#c92a2a", slick: "#5f3dc4", event: "#e03131", meet: "#0b7285", heat: "#d9480f", lights: "#f59f00", crop: "#5c940d" };
const CHECK_CLASS: Record<string, string> = { agrees: "check-agrees", differs: "check-differs", unclear: "check-unclear", usual: "check-agrees" };
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");

export default function SatelliteHome({ door: door0, pick: pick0, onDoor }: { door?: string | null; pick?: string | null; onDoor?: (door: SatDoor, pick: string) => void }) {
  const s = useSettings();
  const [door, setDoor] = useState<SatDoor>(DOORS.some((d) => d.id === door0) ? (door0 as SatDoor) : "near");
  const [pick, setPick] = useState<string | null>(pick0 ?? null);
  const [got, setGot] = useState<SatHome | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<Record<string, string>>({});
  const [naming, setNaming] = useState<string | null>(null);
  const [focus, setFocus] = useState<string | null>(null); // the find picked on the map or in the list
  const map = useRef<maplibregl.Map | null>(null);
  const places = s.sat_places ?? {};
  const placeKey = JSON.stringify(places);

  useEffect(() => {
    let live = true;
    setErr(null);
    satHome(door, pick).then((d) => { if (live) { setGot(d); if (d.pick !== pick) setPick(d.pick); } })
      .catch((e) => { if (live) setErr(errText(e)); });
    return () => { live = false; };
  }, [door, pick, placeKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const choose = (d: SatDoor, p: string | null) => { setDoor(d); setPick(p); setGot(null); onDoor?.(d, p ?? ""); };
  const finds = got && got.door === door ? got.finds : [];

  // One numbered dot per find, the same number as its card. The picked one is drawn bigger and the
  // rest fainter; a click on a dot picks its card here rather than leaving the page.
  const marks: MapMark[] = useMemo(() => finds.map((f, i) => ({ f, i })).filter(({ f }) => f.lon != null && f.lat != null).map(({ f, i }) => ({
    key: f.id, lng: f.lon as number, lat: f.lat as number, color: COLOUR[f.watch] ?? "#495057", r: focus === f.id ? 13 : 9,
    opacity: focus && focus !== f.id ? 0.45 : f.confidence === "high" ? 1 : 0.75,
    text: String(i + 1), label: `<b>${i + 1}. ${f.title.replace(/[<>&]/g, "")}</b>${f.age ? `<br/>${f.age}` : ""}<br/><i>Click to show its card</i>`,
  })), [finds, focus]);
  const unmapped = finds.length - marks.length;

  // Fit the map to all the finds (or the place picked). MapLibre's loaded() is false while tiles are
  // still coming in, long after its "load" has fired, so the camera is moved straight away (it does
  // not need the style) instead of waiting for a "load" that may never come again.
  const fitAll = () => {
    const m = map.current;
    if (!m) return;
    const box = pick?.startsWith("place:") ? places[pick.slice(6)] : null;
    if (box) { m.fitBounds([[box[0], box[1]], [box[2], box[3]]], { padding: 30, duration: 0 }); return; }
    if (!marks.length) return;
    const lons = marks.map((k) => k.lng), lats = marks.map((k) => k.lat);
    const b: [[number, number], [number, number]] = [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]];
    if (b[1][0] - b[0][0] < 0.5 && b[1][1] - b[0][1] < 0.5) m.jumpTo({ center: [lons[0], lats[0]], zoom: 8 });
    else m.fitBounds(b, { padding: 40, maxZoom: 9, duration: 0 });
  };
  const fitKey = `${pick ?? ""}|${marks.map((k) => k.key).join(",")}`;
  useEffect(() => { setFocus(null); fitAll(); }, [fitKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Show one find: zoom to it on the map and bring its card into view.
  const show = (f: SatFind, scroll: boolean) => {
    setFocus(f.id);
    const m = map.current;
    if (m && f.lon != null && f.lat != null) m.flyTo({ center: [f.lon, f.lat], zoom: Math.max(m.getZoom(), 6), duration: 600 });
    if (scroll) document.getElementById(`sat-find-${f.id}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };

  const mark = (f: SatFind, v: "yes" | "no") => {
    setDone((d) => ({ ...d, [f.id]: v === "yes"
      ? "You said this is real. A watch whose finds are often real shows more of its less sure finds"
      : "You said this is a false alarm. A watch often wrong shows only its surest finds from now on" }));
    setWatchMark((f.mark_kind || f.watch) as MarkKind, f.mark_id || f.id, v, { confidence: f.confidence, lon: f.lon, lat: f.lat, label: f.title }).catch(() => undefined);
  };
  const later = (f: SatFind) => { setDone((d) => ({ ...d, [f.id]: "Hidden for a month; it comes back sooner only if it grows. This does not count as right or wrong" })); notNow(f.id, f.size).catch(() => undefined); };
  const addPlace = (name: string) => {
    const m = map.current;
    const n = name.trim().slice(0, 40);
    if (!m || !n) return;
    const b = m.getBounds();
    const box = [Math.max(-180, b.getWest()), Math.max(-90, b.getSouth()), Math.min(180, b.getEast()), Math.min(90, b.getNorth())].map((v) => Math.round(v * 1e4) / 1e4);
    // a watched place is a zone (Satellite > My zones), checked weekly; the zone list keeps sat_places in step
    addZone({ name: n, bbox: box, kind: "box", group: "Places I watch" }, false).then(() => refreshSettings())
      .then(() => { setNaming(null); choose("near", `place:${n}`); }).catch((e) => setErr(errText(e)));
  };
  const dropPlace = (n: string) => {
    zoneList().then((l) => { const z = l.zones.find((x) => x.name.slice(0, 40) === n); return z ? removeZone(z.id) : undefined; })
      .then(() => refreshSettings()).then(() => choose("near", "all")).catch((e) => setErr(errText(e)));
  };
  const boxes = Object.entries(places).map(([name, b]) => ({ name, west: b[0], south: b[1], east: b[2], north: b[3] }));

  return (
    <div className="sat-home">
      <div className="sat-doors" role="tablist" aria-label="Ways in">
        {DOORS.map((d) => (
          <button key={d.id} role="tab" aria-selected={door === d.id} className={`sat-door${door === d.id ? " on" : ""}`} onClick={() => choose(d.id, null)}>
            <b>{d.label}{got ? <span className="muted small"> · {got.doors[d.id] ?? 0}</span> : null}</b>
            <span className="small muted">{d.hint}</span>
          </button>))}
      </div>
      {got && got.door === door && (
        <div className="chips-row" style={{ margin: "10px 0" }}>
          {got.chips.map((c) => (
            <span key={c.id} className="row" style={{ gap: 2 }}>
              <button className={`chip${got.pick === c.id ? " on" : ""}`} aria-pressed={got.pick === c.id} onClick={() => choose(door, c.id)}>
                {c.label} <span className={got.pick === c.id ? "small" : "muted small"}>{c.count}</span></button>
              {c.id.startsWith("place:") && got.pick === c.id && (
                <button className="link small" title={`Stop watching ${c.label}`} aria-label={`Stop watching ${c.label}`} onClick={() => dropPlace(c.id.slice(6))}>×</button>)}
            </span>))}
          {door === "near" && (naming == null
            ? <button className="chip" onClick={() => setNaming("")} title="Watch the area the map shows now">+ Watch the map&apos;s view</button>
            : <form onSubmit={(e) => { e.preventDefault(); addPlace(naming); }} className="row small" style={{ gap: 6 }}>
                <input autoFocus value={naming} onChange={(e) => setNaming(e.target.value)} placeholder="Name this place" aria-label="Place name" maxLength={40} />
                <button type="submit" disabled={!naming.trim()}>Watch it</button>
                <button type="button" onClick={() => setNaming(null)}>Cancel</button>
              </form>)}
        </div>)}
      {got?.commodity && got.door === "commodity" && (
        <p className="small" style={{ margin: "0 0 8px" }}><b>{got.commodity.name}</b>: <Link href={got.commodity.href}>production, trade and prices</Link></p>)}
      {err && <p className="small error">{err}</p>}
      <div className="sat-body">
        <div className="sat-map-col">
          <div className="map-box sat-map">
            <WorldMap fill values={[]} unit="" decimals={0} diverging={false} marks={marks} boxes={boxes} onPick={() => {}} hideScale
              onMap={(m) => { map.current = m; }}
              onMark={(key) => { const f = finds.find((x) => x.id === key); if (f) show(f, true); }} />
          </div>
          {marks.length > 0 && (
            <div className="sat-map-note small">
              <span>{marks.length === 1 ? "The numbered dot is the find" : `Each numbered dot is the find with that number`}{unmapped > 0 ? ` (${unmapped} without a place not shown)` : ""}. Click a dot or a number to match them up.</span>
              <button className="link" onClick={() => { setFocus(null); fitAll(); }}>Show all finds</button>
            </div>)}
        </div>
        <div className="sat-finds">
          {!got && !err && <p className="muted small">Looking at what the watches found…</p>}
          {got && got.door === door && !finds.length && (
            <p className="muted small">Nothing here at the moment. Finds come from the watches (fields, farming regions, buildings and land, ships, slicks and events);
              {door === "near" ? " watch the map's view to add a place of your own." : " try another choice above."}</p>)}
          {finds.map((f, i) => (
            <div key={f.id} id={`sat-find-${f.id}`} className={`sat-find${done[f.id] ? " worth-done" : ""}${focus === f.id ? " on" : ""}`}>
              <div className="worth-head">
                {f.lon != null && f.lat != null
                  ? <button className="sat-num" style={{ background: COLOUR[f.watch] ?? "#495057" }} onClick={() => show(f, false)}
                      title="Show this find on the map" aria-label={`Show find ${i + 1} on the map`}>{i + 1}</button>
                  : <span className="sat-num" style={{ background: COLOUR[f.watch] ?? "#495057" }} title="This find has no single place on the map">{i + 1}</span>}
                <b>{f.title}</b>
                {f.confidence && <span className={`chip-conf ${confClass(f.confidence)}`}>{CONF_LABEL[f.confidence]}</span>}
              </div>
              {f.age && <div className="small muted">{f.age}</div>}
              <p className="small" style={{ margin: "2px 0" }}>{f.why ? `${f.why[0].toUpperCase()}${f.why.slice(1)}.` : ""}</p>
              {f.check_words && <p className={`small ${CHECK_CLASS[f.check ?? ""] ?? ""}`} style={{ margin: "2px 0" }}>{f.check_words}</p>}
              {(f.so_what.text || f.so_what.links.length > 0) && (
                <p className="small sat-so"><b>So what: </b>{f.so_what.text}
                  {f.so_what.links.map((l, k) => <span key={l.href}>{k ? " · " : " "}<Link href={l.href}>{l.label}</Link></span>)}</p>)}
              {done[f.id] ? <p className="small muted">{done[f.id]}.</p> : (
                <div className="chips-row small">
                  <Link href={f.open}>{f.open_label}</Link>
                  <AskButton title={`Satellite: ${f.title}`} parts={() => [
                    { key: "find", kind: "description", label: "The find", text: `${f.title}. How sure: ${f.confidence ?? "not given"}. Why: ${f.why}. ${f.age ?? ""}` },
                    { key: "sowhat", kind: "description" as const, label: "Near it and what it bears on", text: `${f.so_what.text} ${f.near.map((n) => `${n.name} (${n.layer}, ${n.km} km)`).join("; ")}` },
                    ...(f.check_words ? [{ key: "check", kind: "description" as const, label: "Against official figures", text: f.check_words }] : []),
                  ]} />
                </div>)}
              {!done[f.id] && (
                <div className="chips-row small sat-verdict">
                  <span className="muted">Is this a real change?</span>
                  <button onClick={() => mark(f, "yes")} title="Yes, it is real: this watch is right more often, so it shows more of its less sure finds">Yes, real</button>
                  <button onClick={() => mark(f, "no")} title="No, a false alarm: this watch is wrong more often, so it shows only its surest finds">No, false alarm</button>
                  <button onClick={() => later(f)} title="Not sure or not interested: hide it for a month (it comes back sooner only if it grows). Not counted as right or wrong">Hide for a month</button>
                </div>)}
            </div>))}
          {!!got?.more && <p className="small muted">{got.more} more not shown; pick a narrower choice above.</p>}
        </div>
      </div>
      {got?.commodity && got.door === "commodity" && <CommodityWatch c={got.commodity} />}
      {got?.notes.map((n) => <p key={n} className="caption">{n}</p>)}
      {!!got?.setup.length && (
        <div className="card sat-setup">
          <b className="small">Get more from it</b>
          <ul className="small">{got.setup.map((x) => <li key={x.text}>{x.text} <Link href={x.href}>{x.label}</Link></li>)}</ul>
        </div>)}
      <p className="caption">Possibilities to check, not findings: each says how sure and how old its picture is. Your answers to &quot;Is this a real change?&quot; tune
        each watch: one whose finds you often call real shows more of its less sure finds, one you often call a false alarm shows only its surest
        (<Link href="/spotting?tab=regions&view=checks">how these are picked</Link>).</p>
    </div>
  );
}

const VERDICT: Record<string, string> = { browner: "Browner than usual", greener: "Greener than usual", usual: "About usual", off_season: "Out of season" };
const STATE_CLASS: Record<string, string> = { quiet: "check-differs", new: "check-unclear", running: "check-agrees" };

// For a commodity: where it is grown (the farming regions' season so far) and the plants that make
// or burn it, with whether heat was seen at each lately (NASA FIRMS, read once a day).
function CommodityWatch({ c }: { c: SatCommodity }) {
  if (!c.regions.length && !c.plants && !c.crops) return null;
  return (
    <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 12, marginTop: 12 }}>
      {c.crops && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Crop health in the main growing countries</h3>
          {c.crops.length ? (
            <table className="summary-table small"><thead><tr><th>Country</th><th>Vegetation health</th><th>A year before</th><th>Provinces under stress</th></tr></thead>
              <tbody>{[...c.crops].sort((a, b) => a.vhi - b.vhi).map((r) => (
                <tr key={r.country}><td><Link href={`/entity/${r.country}`}>{r.country}</Link></td>
                  <td className={r.vhi < 40 ? "check-differs" : r.vhi > 60 ? "check-agrees" : ""}>{r.vhi} <span className="muted">{r.words}</span></td>
                  <td>{r.year_before ?? ""}</td>
                  <td>{r.stressed_share}% of {r.provinces}{r.stressed.length ? <span className="muted"> ({r.stressed.slice(0, 3).map((x) => x.name).join(", ")})</span> : null}</td></tr>))}
              </tbody></table>) : <p className="small muted">Read once a week while the app runs; the first reading takes a while (each province is asked a second apart).</p>}
          <p className="caption">NOAA&apos;s Vegetation Health Index for the week, over each crop&apos;s land only: 50 is a usual week for the time of year, under 40 is stress from drought or heat,
            over 60 is good. {c.crop_page && <a href={c.crop_page} target="_blank" rel="noreferrer">NOAA&apos;s province maps</a>} · <a href="https://www.cropmonitor.org/" target="_blank" rel="noreferrer">GEOGLAM Crop Monitor</a> (monthly expert report).</p>
        </div>)}
      {c.regions.length > 0 && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Where {c.name.toLowerCase()} is grown: the season so far</h3>
          <table className="summary-table small"><thead><tr><th>Farming region</th><th>Fields against usual</th></tr></thead>
            <tbody>{c.regions.map((r) => (
              <tr key={r.id}><td><Link href={r.href}>{r.name}</Link> <span className="muted">{r.country}</span></td>
                <td>{r.verdict ? `${VERDICT[r.verdict] ?? r.verdict}${r.diff != null ? ` (${r.diff > 0 ? "+" : ""}${r.diff.toFixed(2)})` : ""}` : <span className="muted">Not read yet</span>}</td></tr>))}
            </tbody></table>
          <p className="caption">Twelve sample fields per region from Sentinel-2, against the same weeks of past years. A browner season shows up months later in output and prices.</p>
        </div>)}
      {c.plants && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Are the plants running?</h3>
          {c.plants.days_kept < 5 ? (
            <p className="small muted">Heat at the plants is read once a day while the app runs ({c.plants.days_kept} day{c.plants.days_kept === 1 ? "" : "s"} so far).
              Each plant needs a few weeks before &quot;gone quiet&quot; means anything.</p>) : null}
          {c.plants.rows.length ? (
            <div className="scroll" style={{ maxHeight: 360 }}><table className="summary-table small">
              <thead><tr><th>Plant</th><th>Size</th><th>Lately</th><th>Usually hot</th><th>Heat last seen</th></tr></thead>
              <tbody>{c.plants.rows.map((p) => (
                <tr key={p.id}><td><Link href={`/?at=${p.lon},${p.lat},12&show=fires_week`}>{p.name}</Link> <span className="muted">{p.kind}{p.country ? `, ${p.country}` : ""}</span></td>
                  <td>{p.size ? `${Math.round(p.size).toLocaleString()}${p.kind.includes("power") ? " MW" : ""}` : ""}</td>
                  <td className={STATE_CLASS[p.state] ?? "muted"}>{PLANT_STATE[p.state]}{p.recent_days ? ` (${p.hot_recent} of ${p.recent_days} days)` : ""}</td>
                  <td>{p.usual != null ? `${Math.round(p.usual * 100)}% of days` : ""}</td>
                  <td>{p.last_hot ?? ""}</td></tr>))}
              </tbody></table></div>) : <p className="small muted">No {c.name.toLowerCase()} plants on the map yet (a refresh loads them).</p>}
          <p className="caption">Hot spots from NASA FIRMS (VIIRS, about 375 m) within 1.5 km of each plant. Cloud hides heat, and plants without flares may never show any,
            so only a change against a plant&apos;s own usual counts. Steel mills and smelters are not on the map yet.</p>
        </div>)}
    </div>
  );
}
