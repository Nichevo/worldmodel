"use client";

// Satellite > My zones: zones you draw on the map (box, free shape, circle, an outline the map shows,
// or a KML/GeoJSON file), each checked from the clearest new Sentinel-2 picture on its own timetable.
// Every check keeps its pictures and a report in the zone's folder; this tab shows the list and reports.

import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useState } from "react";
import { Guarded } from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import LidarCard from "@/components/LidarCard";
import { type Drawn, type DrawMode, useZoneDraw } from "@/components/ZoneDraw";
import { useSettings } from "@/lib/settings";
import type { Settings } from "@/lib/api";
import { CONF_LABEL, confClass, type Mark, setWatchMark, watchMarks } from "@/lib/watches";
import {
  addZone, ALERT_LABEL, areaKm2, CHANGE_COLOUR, CHECK_LABEL, checkAllZones, checkZone, type CheckBrief, DAY_LABEL, EVERY_LABEL, importZones, openZoneFolder, pct,
  removeZone, ringsOf, updateZone, type ZoneAlert, type ZoneCheck, zoneCheck, zoneChecks, type ZoneChecks, type ZoneEvery, zoneFile, zoneList, type ZoneList,
  type ZoneRow, zonesExportUrl, zonesMonthUrl,
} from "@/lib/zones";
import { timeText, dayText } from "@/lib/format";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const COLOURS = ["#2563eb", "#d9480f", "#2b8a3e", "#862e9c", "#c2255c", "#0b7285", "#5c940d", "#495057"];
const DEFAULT_CHECKS: ZoneChecks = { pictures: true, shares: true, patches: true, finds: true, linz: true, lidar: true, maxar: true, radar: true, ai: false };
const km2Of = (g: Drawn["geometry"]) => ringsOf(g).reduce((a, r) => a + areaKm2(r), 0);
// What shows under and over the drawing map (kept in this browser): a photo to draw round, and map details.
const BACKGROUNDS: [Settings["map_look"], string, string][] = [
  ["sharp", "Aerial photo", "LINZ aerial photos in New Zealand (with your free LINZ key), Esri World Imagery elsewhere: sharp enough to see buildings and fences"],
  ["satellite", "Satellite 10 m", "Sentinel-2 cloudless picture by EOX: the same 10 m detail the zone checks use"],
  ["relief", "Relief", "Hills and valleys"], ["plain", "Plain map", "No picture"]];
const DETAILS: [string, string][] = [["towns", "Towns"], ["rivers", "Rivers"], ["ne_lakes", "Lakes"], ["railways", "Rail"], ["urban_centres", "City outlines"],
  ["mine_outlines", "Mine outlines"], ["ports", "Ports"]];
const DETAILS_DEFAULT = ["towns", "rivers", "ne_lakes"];
const kept = <T,>(k: string, d: T): T => { try { const v = localStorage.getItem(k); return v ? (JSON.parse(v) as T) : d; } catch { return d; } };
const keep = (k: string, v: unknown) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } };
const when = (iso: string | null | undefined) => (iso ? timeText(iso) : "–");
const sizeText = (km2: number) => (km2 >= 10 ? `${Math.round(km2).toLocaleString()} km²` : km2 >= 1 ? `${km2.toFixed(1)} km²` : `${Math.round(km2 * 100)} ha`);

type Form = { name: string; group: string; colour: string; every: ZoneEvery; day: string; checks: ZoneChecks; alert: ZoneAlert };
const blankForm = (groups: string[]): Form => ({ name: "", group: groups[0] ?? "My zones", colour: COLOURS[0], every: "weekly", day: "mon", checks: { ...DEFAULT_CHECKS }, alert: "high" });

function ZoneForm({ form, setForm, groups, km2, bigKm, onSave, onCancel, saving, isNew }: {
  form: Form; setForm: (f: Form) => void; groups: string[]; km2: number; bigKm: number; onSave: (check: boolean) => void; onCancel: () => void; saving: boolean; isNew: boolean;
}) {
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm({ ...form, [k]: v });
  const side = Math.sqrt(km2);
  return (
    <div className="card zone-form" style={{ borderLeft: `4px solid ${form.colour}` }}>
      <h3 style={{ marginTop: 0 }}>{isNew ? "New zone" : `Settings for ${form.name}`} <span className="muted small">{sizeText(km2)}</span></h3>
      {side > bigKm && <p className="small warn-text">This zone is bigger than {bigKm}×{bigKm} km, so its pictures are kept coarser than 10 m (set in Settings &gt; Satellite). Changed patches are still found on a 1000-point grid.</p>}
      <div className="chips-row small" style={{ flexWrap: "wrap", gap: 10 }}>
        <label>Name <input value={form.name} onChange={(e) => set("name", e.target.value)} placeholder="e.g. Port of Tauranga" style={{ width: 200 }} /></label>
        <label>Group <input list="zone-groups" value={form.group} onChange={(e) => set("group", e.target.value)} style={{ width: 140 }} />
          <datalist id="zone-groups">{groups.map((g) => <option key={g} value={g} />)}</datalist></label>
        <span>Colour {COLOURS.map((c) => <button key={c} aria-label={`colour ${c}`} onClick={() => set("colour", c)}
          style={{ width: 18, height: 18, padding: 0, background: c, borderRadius: 4, border: form.colour === c ? "2px solid #000" : "1px solid #ccc", marginRight: 2 }} />)}</span>
      </div>
      <div className="chips-row small" style={{ flexWrap: "wrap", gap: 10, marginTop: 8 }}>
        <label>How often <select value={form.every} onChange={(e) => set("every", e.target.value as ZoneEvery)}>
          {Object.entries(EVERY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        {(form.every === "weekly" || form.every === "fortnightly") && <label>on <select value={form.day} onChange={(e) => set("day", e.target.value)}>
          {Object.entries(DAY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>}
        <label>Tell me on the Briefing <select value={form.alert} onChange={(e) => set("alert", e.target.value as ZoneAlert)}>
          {Object.entries(ALERT_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      </div>
      <fieldset className="small" style={{ marginTop: 8, border: "none", padding: 0 }}>
        <legend className="muted">Each check</legend>
        {CHECK_LABEL.map(([k, label]) => (
          <label key={k} style={{ display: "block" }}><input type="checkbox" checked={form.checks[k]} onChange={(e) => set("checks", { ...form.checks, [k]: e.target.checked })} /> {label}</label>))}
      </fieldset>
      <div className="chips-row small" style={{ marginTop: 8 }}>
        {isNew ? <>
          <button className="on" disabled={saving} onClick={() => onSave(true)}>Save and check now</button>
          <button disabled={saving} onClick={() => onSave(false)}>Save</button></>
          : <button className="on" disabled={saving} onClick={() => onSave(false)}>Save settings</button>}
        <button disabled={saving} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

function Picture({ src, label, note }: { src: string; label: string; note?: string }) {
  return (
    <figure style={{ margin: 0, flex: "1 1 260px", minWidth: 220 }}>
      <a href={src} target="_blank" rel="noreferrer"><img src={src} alt={label} style={{ width: "100%", display: "block", borderRadius: 4, background: "#eee" }} /></a>
      <figcaption className="small muted">{label}{note ? ` · ${note}` : ""}</figcaption>
    </figure>
  );
}

function CheckReport({ zone, checks, day, setDay, marks, onMark, onCheck, onEdit, onEditShape, onRemove, working }: {
  zone: ZoneRow; checks: CheckBrief[]; day: string | null; setDay: (d: string) => void; marks: Record<string, Mark>;
  onMark: (p: { id: string; v: "yes" | "no"; conf: string; lon: number; lat: number; label: string }) => void;
  onCheck: () => void; onEdit: () => void; onEditShape: () => void; onRemove: () => void; working: boolean;
}) {
  const [c, setC] = useState<ZoneCheck | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [folderNote, setFolderNote] = useState<string | null>(null);
  const [sure, setSure] = useState(false);
  useEffect(() => { setC(null); setErr(null); if (day) zoneCheck(zone.id, day).then(setC).catch((e) => setErr(errText(e))); }, [zone.id, day]);
  const f = (n: string) => (day ? zoneFile(zone.id, day, n) : "");
  const markOf = (letter: string) => (day ? marks[`zone|${zone.id}:${day}:${letter}`]?.mark : undefined);
  const shareRow = (k: "green" | "water" | "bare", label: string) => {
    const u = c?.usual?.[k];
    return (
      <tr key={k}><td>{label}</td><td className="num">{pct(c?.shares?.[k])}</td><td className="num">{pct(c?.shares_before?.[k])}</td>
        <td className="num">{u ? `${pct(u[0])} to ${pct(u[1])}` : "–"}</td></tr>);
  };
  return (
    <div className="card" id="zone-report">
      <h3 style={{ marginTop: 0 }}>
        <span style={{ display: "inline-block", width: 12, height: 12, background: zone.colour, borderRadius: 3, marginRight: 6 }} />
        {zone.name} <span className="muted small">{zone.group} · {sizeText(zone.km2)} · {EVERY_LABEL[zone.every]}{zone.every === "weekly" || zone.every === "fortnightly" ? ` (${DAY_LABEL[zone.day]})` : ""}</span>
      </h3>
      <div className="chips-row small" style={{ flexWrap: "wrap" }}>
        {checks.length > 0 && <label>Check <select value={day ?? ""} onChange={(e) => setDay(e.target.value)}>
          {checks.map((k) => <option key={k.day} value={k.day}>{dayText(k.day)}{k.picture_day ? ` (picture ${dayText(k.picture_day)})` : k.cloudy ? " (cloudy)" : ""}</option>)}</select></label>}
        <button disabled={working} onClick={onCheck}>{working ? "Checking…" : "Check now"}</button>
        {day && <a href={f("report.html")} target="_blank" rel="noreferrer">Open report (print to PDF)</a>}
        <button className="link" onClick={() => openZoneFolder(zone.id, day ?? undefined).then((r) => setFolderNote(r.opened ? null : `Saved in ${r.folder}`)).catch((e) => setFolderNote(errText(e)))}>Open folder</button>
        <button className="link" onClick={onEditShape} disabled={zone.kind === "circle" || zone.geometry.type !== "Polygon"}
          title={zone.kind === "circle" ? "Circles can't be reshaped; draw a new one" : zone.geometry.type !== "Polygon" ? "Outlines in several parts can't be reshaped" : ""}>Edit outline</button>
        <button className="link" onClick={onEdit}>Edit settings</button>
        <Link href={`/spotting?tab=thennow&lon=${zone.centre[0].toFixed(5)}&lat=${zone.centre[1].toFixed(5)}&z=13`}>Then and now</Link>
        {!sure ? <button className="link" onClick={() => setSure(true)}>Stop watching</button> : <span className="warn-text">
          Stop watching {zone.name}? Its saved checks stay in its folder. <button onClick={onRemove}>Yes, stop</button> <button onClick={() => setSure(false)}>Keep it</button></span>}
      </div>
      {folderNote && <p className="small muted">{folderNote}</p>}
      {zone.error && <p className="small error">Last check failed: {zone.error}</p>}
      {err && <p className="small error">{err}</p>}
      {!checks.length && <p className="small muted">{working ? "Checking now: looking for the clearest recent picture…" : "Not checked yet."} Next check {when(zone.next)}.</p>}
      {c && (
        <>
          <p className={c.confidence === "high" ? "" : "ink-2"}>
            {c.confidence && <span className={`chip-conf ${confClass(c.confidence)}`}>{CONF_LABEL[c.confidence]}</span>} <b>{c.summary}</b>
          </p>
          <p className="small muted">
            {c.picture ? <>Picture {dayText(c.picture.day)}, {pct(c.picture.clear)} of the zone clear{c.picture.metres ? `, ${c.picture.metres} m per pixel` : ""}. </> : null}
            {c.before?.day ? <>Compared with the picture of {dayText(c.before.day)} (check {c.before.check}). </> : <>First check, so nothing to compare with yet; the same weeks of past years are the yardstick. </>}
            {c.cloudy ? `${c.candidates} pictures looked at, none clear enough. ` : ""}Checked {when(c.checked)} UTC.
          </p>
          {c.widespread && <p className="small warn-text">{c.widespread}</p>}
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 8 }}>
            {c.files.before && <Picture src={f(c.files.before)} label="Before" note={c.before?.day ?? undefined} />}
            {c.files.after && <Picture src={f(c.files.after)} label="After" note={c.picture?.day} />}
            {c.files.changes && <Picture src={f(c.files.changes)} label="What changed" note="lettered patches" />}
          </div>
          {(c.files.plant_health_before || c.files.plant_health_after || c.files.radar) && (
            <details className="small"><summary>Plant health and radar pictures</summary>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 6 }}>
                {c.files.plant_health_before && <Picture src={f(c.files.plant_health_before)} label="Plant health before" note="red = growing plants" />}
                {c.files.plant_health_after && <Picture src={f(c.files.plant_health_after)} label="Plant health after" />}
                {c.files.radar && <Picture src={f(c.files.radar)} label="Radar (sees through cloud)" note={c.radar?.day} />}
              </div></details>)}
          {c.radar?.error && <p className="small muted">Radar picture failed: {c.radar.error}</p>}
          {c.shares && (
            <table className="summary-table small" style={{ maxWidth: 560, marginTop: 8 }}>
              <thead><tr><th>Share of the zone</th><th className="num">Now</th><th className="num">Last check</th><th className="num">Same weeks, 3 past years</th></tr></thead>
              <tbody>{shareRow("green", "Green (plants)")}{shareRow("water", "Water")}{shareRow("bare", "Bare or built")}</tbody>
            </table>)}
          {!!c.patches.length && (
            <>
              <h4>Changed patches</h4>
              <table className="summary-table small">
                <thead><tr><th></th><th>What</th><th className="num">Size</th><th>How sure</th><th>Why</th><th>Your check</th></tr></thead>
                <tbody>{c.patches.map((p) => (
                  <tr key={p.letter}>
                    <td><b style={{ color: CHANGE_COLOUR[p.kind] ?? "#333" }}>{p.letter}</b></td>
                    <td>{p.label}</td><td className="num">{p.ha} ha</td>
                    <td><span className={`chip-conf ${confClass(p.confidence)}`}>{CONF_LABEL[p.confidence]}</span></td>
                    <td className="muted">{p.why}</td>
                    <td className="chips-row" style={{ margin: 0 }}>
                      <button className={markOf(p.letter) === "yes" ? "on" : ""} onClick={() => onMark({ id: `${zone.id}:${day}:${p.letter}`, v: "yes", conf: p.confidence, lon: p.lon, lat: p.lat, label: `${zone.name} ${p.letter}: ${p.label}` })}>✓ Looks right</button>
                      <button className={markOf(p.letter) === "no" ? "on" : ""} onClick={() => onMark({ id: `${zone.id}:${day}:${p.letter}`, v: "no", conf: p.confidence, lon: p.lon, lat: p.lat, label: `${zone.name} ${p.letter}: ${p.label}` })}>✗ Wrong</button>
                      <Link href={`/spotting?tab=thennow&lon=${p.lon.toFixed(5)}&lat=${p.lat.toFixed(5)}&z=16`}>look closer</Link>
                    </td>
                  </tr>))}</tbody>
              </table>
            </>)}
          {!!c.finds?.length && (<><h4>Found inside the zone</h4><ul className="small">{c.finds.map((x, i) => (
            <li key={i}>{x.confidence && <span className={`chip-conf ${confClass(x.confidence as "high")}`}>{CONF_LABEL[x.confidence as "high"] ?? x.confidence}</span>} {x.text}
              {x.when ? <span className="muted"> · {dayText(x.when)}</span> : null}{x.open ? <> · <Link href={x.open}>open</Link></> : null}</li>))}</ul></>)}
          {!!c.linz_new?.length && (<p className="small">New aerial photos cover it: {c.linz_new.map((s) => `${s.title} (${s.years})`).join("; ")}. <Link href={`/spotting?tab=thennow&lon=${zone.centre[0].toFixed(5)}&lat=${zone.centre[1].toFixed(5)}&z=15`}>See it in Then and now</Link>.</p>)}
          {!!c.lidar_new?.length && (<p className="small">New laser survey over the zone: {c.lidar_new.map((s) => `${s.title} (${s.years})`).join("; ")}. Its trees, ground and changes are on the laser card below.</p>)}
          {!!c.maxar_new?.length && (<><h4>Maxar/Vantor and Planet sharp pictures and ICEYE radar over the zone</h4><ul className="small">{c.maxar_new.map((m) => (
            <li key={m.id}>{dayText(m.when)} · {m.sat}{m.event ? ` (${m.event})` : ""}{m.new ? <b> · new release</b> : null} · <Link href={`/spotting?tab=thennow&lon=${m.lon}&lat=${m.lat}&z=15&pick=${encodeURIComponent(m.id)}`}>see it in Then and now</Link></li>))}</ul></>)}
          {c.ai && (c.ai.words ? <p className="small"><b>Local AI note</b> ({c.ai.model}): {c.ai.words}</p> : c.ai.error ? <p className="small muted">Local AI note failed: {c.ai.error}</p> : null)}
          <p className="caption">{c.attribution}. Changes are possibilities to check, not facts: a ploughed field, a dry summer or a high tide can all look like change.</p>
        </>)}
    </div>
  );
}

export default function MyZonesTab({ focus }: { focus?: string | null }) {
  const s = useSettings();
  const [map, setMap] = useState<maplibregl.Map | null>(null);
  const [list, setList] = useState<ZoneList | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [mode, setMode] = useState<DrawMode>(null);
  const [drawn, setDrawn] = useState<Drawn | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [editing, setEditing] = useState<string | null>(null); // a zone whose settings or outline are being changed
  const [shape, setShape] = useState<Drawn | null>(null); // the outline being reshaped
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState<string | null>(focus ?? null);
  const [checks, setChecks] = useState<CheckBrief[]>([]);
  const [day, setDay] = useState<string | null>(null);
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [imp, setImp] = useState<{ text: string; found: { name: string; km2: number }[] } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [bg, setBg] = useState<Settings["map_look"]>("sharp");
  const [details, setDetails] = useState<string[]>(DETAILS_DEFAULT);
  useEffect(() => { setBg(kept("zones-map-bg", "sharp")); setDetails(kept("zones-map-details", DETAILS_DEFAULT)); }, []);
  const pickBg = (v: Settings["map_look"]) => { setBg(v); keep("zones-map-bg", v); };
  const flipDetail = (id: string) => { const next = details.includes(id) ? details.filter((d) => d !== id) : [...details, id]; setDetails(next); keep("zones-map-details", next); };

  const load = () => zoneList().then(setList).catch((e) => setErr(errText(e)));
  const loadMarks = () => watchMarks().then((d) => setMarks(d.marks)).catch(() => undefined);
  const loadChecks = (id: string, keepDay = false) => zoneChecks(id).then((d) => {
    setChecks(d.checks);
    setDay((cur) => (keepDay && cur && d.checks.some((k) => k.day === cur) ? cur : d.checks[0]?.day ?? null));
  }).catch((e) => setErr(errText(e)));
  useEffect(() => { load(); loadMarks(); }, []);
  useEffect(() => { if (open) loadChecks(open); else { setChecks([]); setDay(null); } }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { // while zones are being checked, look again now and then
    if (!list?.working && !list?.queue.length) return;
    const t = setTimeout(() => { load(); if (open) loadChecks(open, true); }, 8000);
    return () => clearTimeout(t);
  }, [list]); // eslint-disable-line react-hooks/exhaustive-deps

  const zones = list?.zones ?? [];
  const groups = useMemo(() => [...new Set(zones.map((z) => z.group))], [zones]);
  const zone = zones.find((z) => z.id === open) ?? null;
  const bigKm = s.zones_full_km ?? 50;

  const { hint } = useZoneDraw(map, mode, setMode, (d) => {
    setDrawn(d); setEditing(null); setShape(null);
    setForm({ ...blankForm(groups), name: d.name ?? "", colour: COLOURS[zones.length % COLOURS.length] });
  }, shape ?? drawn, (d) => (shape ? setShape(d) : setDrawn(d)));

  const fitTo = (b: number[]) => map?.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 60, maxZoom: 15, duration: 600 });
  const fitAll = (m: maplibregl.Map, zs: ZoneRow[]) => {
    if (!zs.length) { m.jumpTo({ center: [174.8, -41.2], zoom: 5 }); return; }
    const b = zs.reduce((a, z) => [Math.min(a[0], z.bbox[0]), Math.min(a[1], z.bbox[1]), Math.max(a[2], z.bbox[2]), Math.max(a[3], z.bbox[3])], [180, 90, -180, -90]);
    m.fitBounds([[b[0], b[1]], [b[2], b[3]]], { padding: 60, maxZoom: 13, duration: 0 });
  };
  useEffect(() => { if (map && list) { const z = zones.find((x) => x.id === focus); if (z) fitTo(z.bbox); else fitAll(map, zones); } }, [map, list != null]); // eslint-disable-line react-hooks/exhaustive-deps

  const areas = useMemo(() => ({
    key: zones.map((z) => `${z.id}${z.colour}${z.km2}${dayText(z.last?.day) || ""}`).join(",") + `|${open}|${shape ? "s" : ""}`,
    data: { type: "FeatureCollection" as const, features: zones.filter((z) => !(shape && z.id === editing)).map((z) => ({
      type: "Feature" as const, geometry: z.geometry, properties: { key: z.id, color: z.colour, opacity: z.id === open ? 0.35 : 0.18, sort: z.id === open ? 2 : 1,
        label: `<b>${z.name}</b><br/>${z.last?.summary ?? "Not checked yet"}<br/>Next check ${when(z.next)}` } })) },
  }), [zones, open, shape, editing]);

  const cancel = () => { setDrawn(null); setForm(null); setEditing(null); setShape(null); setMode(null); };
  const save = (check: boolean) => {
    if (!form) return;
    setSaving(true); setErr(null);
    const body = { name: form.name.trim() || (drawn?.name ?? ""), group: form.group.trim() || "My zones", colour: form.colour, every: form.every, day: form.day, checks: form.checks, alert: form.alert };
    const done = (id: string) => { setSaving(false); cancel(); setOpen(id); load(); loadChecks(id); };
    if (editing) {
      updateZone(editing, body).then((z) => done(z.id)).catch((e) => { setSaving(false); setErr(errText(e)); });
    } else if (drawn) {
      addZone({ ...body, geometry: drawn.circle ? undefined : drawn.geometry, circle: drawn.circle, kind: drawn.kind, source: drawn.source }, check)
        .then((z) => done(z.id)).catch((e) => { setSaving(false); setErr(errText(e)); });
    }
  };
  const saveShape = () => {
    if (!shape || !editing) return;
    setSaving(true);
    updateZone(editing, { geometry: shape.geometry, kind: shape.kind }).then((z) => { setSaving(false); setShape(null); setEditing(null); load(); setOpen(z.id); })
      .catch((e) => { setSaving(false); setErr(errText(e)); });
  };
  const startEdit = (z: ZoneRow) => {
    setDrawn(null); setShape(null); setEditing(z.id);
    setForm({ name: z.name, group: z.group, colour: z.colour, every: z.every, day: z.day, checks: { ...DEFAULT_CHECKS, ...z.checks }, alert: z.alert });
  };
  const startShape = (z: ZoneRow) => { setForm(null); setDrawn(null); setEditing(z.id); setShape({ geometry: z.geometry, kind: z.kind }); fitTo(z.bbox); };
  const pickFile = (file: File) => file.text().then((text) => importZones(text, true).then((r) => setImp({ text, found: r.found ?? [] }))).catch((e) => setErr(errText(e)));
  const doImport = () => imp && importZones(imp.text, false).then((r) => {
    setImp(null); load();
    setNote(`Added ${r.added?.length ?? 0} zones${r.problems?.length ? `; left out: ${r.problems.join("; ")}` : ""}.`);
  }).catch((e) => setErr(errText(e)));
  const max = list?.max ?? 40;
  const busy = (id: string) => list?.working === id || !!list?.queue.includes(id);

  const tools: [Exclude<DrawMode, null>, string][] = [["box", "▭ Box"], ["shape", "✎ Free shape"], ["circle", "◯ Circle"], ["pick", "⌖ Pick an outline"]];
  return (
    <Guarded>
      <div className="card">
        {s.zones_on === false && <p className="small warn-text">Zone checks are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>; zones can still be drawn and checked by hand.</p>}
        <div className="chips-row small" style={{ flexWrap: "wrap" }}>
          <span className="muted">Draw a zone:</span>
          {tools.map(([m, label]) => (
            <button key={m} className={mode === m ? "on" : ""} disabled={zones.length >= max || !!shape} onClick={() => { setForm(null); setDrawn(null); setEditing(null); setMode(mode === m ? null : m); }}>{label}</button>))}
          <label style={{ cursor: "pointer", border: "1px solid var(--line, #ccc)", borderRadius: 6, padding: "2px 8px" }}>⤓ Import KML or GeoJSON
            <input type="file" accept=".kml,.geojson,.json,application/vnd.google-earth.kml+xml,application/geo+json" style={{ display: "none" }}
              onChange={(e) => { const f = e.target.files?.[0]; if (f) pickFile(f); e.target.value = ""; }} /></label>
          <span className="muted">{zones.length} of {max} zones{list?.working ? `; checking ${zones.find((z) => z.id === list.working)?.name ?? "a zone"}…` : ""}</span>
        </div>
        <div className="chips-row small" style={{ flexWrap: "wrap", marginTop: 6 }}>
          <span className="muted">Background:</span>
          <span className="seg" role="group" aria-label="Map background">{BACKGROUNDS.map(([v, label, tip]) => (
            <button key={v} title={tip} className={bg === v ? "on" : ""} aria-pressed={bg === v} onClick={() => pickBg(v)}>{label}</button>))}</span>
          <span className="muted" style={{ marginLeft: 8 }}>Show:</span>
          {DETAILS.map(([id, label]) => (
            <label key={id}><input type="checkbox" checked={details.includes(id)} onChange={() => flipDetail(id)} /> {label}</label>))}
        </div>
        {hint && <p className="small" style={{ margin: "6px 0", color: "#2563eb" }}>{hint}</p>}
        {shape && (
          <p className="small" style={{ margin: "6px 0" }}>Drag a corner to move it, click a small dot to add a corner, right-click a corner to drop it. {sizeText(km2Of(shape.geometry))}.{" "}
            <button className="on" disabled={saving} onClick={saveShape}>Save outline</button> <button onClick={cancel}>Cancel</button></p>)}
        {err && <p className="small error">{err}</p>}
        {note && <p className="small">{note} <button className="link" onClick={() => setNote(null)}>OK</button></p>}
        {imp && (
          <div className="small" style={{ margin: "6px 0" }}>
            {imp.found.length ? <>Found {imp.found.length} shapes: {imp.found.slice(0, 12).map((x) => `${x.name} (${sizeText(x.km2)})`).join(", ")}{imp.found.length > 12 ? "…" : ""}.{" "}
              <button className="on" onClick={doImport}>Add them as zones</button> </> : "No shapes found in that file. "}
            <button onClick={() => setImp(null)}>Cancel</button>
          </div>)}
        <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} areas={areas} look={bg} layers={details}
          onArea={mode || shape ? undefined : (k) => setOpen(k)} onMap={setMap} /></div>
        <p className="caption">Zoom in on the aerial photo to draw round a place; roads and street names show when map detail is on (<Link href="/settings#map-detail">Settings &gt; Map detail</Link>).
          Pick an outline works on anything the map draws with an edge: lakes, city and mine outlines, parks and districts from the map detail. Zones up to {bigKm}×{bigKm} km are checked at 10 m.</p>
      </div>

      {form && <ZoneForm form={form} setForm={setForm} groups={groups} km2={drawn ? km2Of(drawn.geometry) : zones.find((z) => z.id === editing)?.km2 ?? 0} bigKm={bigKm}
        onSave={save} onCancel={cancel} saving={saving} isNew={!editing} />}

      {zone && <CheckReport zone={zone} checks={checks} day={day} setDay={setDay} marks={marks} working={busy(zone.id)}
        onMark={(p) => setWatchMark("zone", p.id, marks[`zone|${p.id}`]?.mark === p.v ? null : p.v, { confidence: p.conf, lon: p.lon, lat: p.lat, label: p.label }).then(loadMarks).catch(() => undefined)}
        onCheck={() => checkZone(zone.id).then(load).catch((e) => setErr(errText(e)))}
        onEdit={() => startEdit(zone)} onEditShape={() => startShape(zone)}
        onRemove={() => removeZone(zone.id).then((r) => { setOpen(null); setNote(r.note); load(); }).catch((e) => setErr(errText(e)))} />}
      {zone && zone.checks?.lidar !== false && s.lidar_on !== false && s.lidar_zones !== false && <LidarCard kind="zone" id={zone.id} name={zone.name} />}

      <div className="card">
        <div className="chips-row small" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
          <h3 style={{ margin: 0 }}>{zones.length ? `${zones.length} zone${zones.length === 1 ? "" : "s"} watched` : "Zones watched"}</h3>
          <span className="chips-row" style={{ margin: 0 }}>
            <button disabled={!zones.length || !!list?.working} onClick={() => checkAllZones().then(load).catch((e) => setErr(errText(e)))}>Check all now</button>
            <a href={zonesMonthUrl()} target="_blank" rel="noreferrer">Monthly summary</a>
            <a href={zonesExportUrl("kml")} download>Export KML</a>
            <a href={zonesExportUrl("geojson")} download>Export GeoJSON</a>
          </span>
        </div>
        {!zones.length ? <p className="small muted">No zones yet. Draw one on the map above: a box round a port, a free shape round a farm or a forest, a circle round a mine,
          or pick a district&apos;s outline. Places you watch on the Satellite home page become zones too.</p> : (
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>Zone</th><th className="num">Size</th><th>How often</th><th>Last clear picture</th><th>What changed</th><th>Next check</th><th></th></tr></thead>
            <tbody>{groups.map((g) => [
              <tr key={`g-${g}`}><td colSpan={7} className="muted" style={{ fontWeight: 600, paddingTop: 8 }}>{g}</td></tr>,
              ...zones.filter((z) => z.group === g).map((z) => (
                <tr key={z.id} className={z.id === open ? "selected" : ""}>
                  <td><span style={{ display: "inline-block", width: 10, height: 10, background: z.colour, borderRadius: 2, marginRight: 6 }} />
                    <button className="link" onClick={() => { setOpen(z.id); fitTo(z.bbox); }}>{z.name}</button></td>
                  <td className="num">{sizeText(z.km2)}</td>
                  <td>{EVERY_LABEL[z.every]}{z.every === "weekly" || z.every === "fortnightly" ? ` (${DAY_LABEL[z.day]})` : ""}</td>
                  <td>{z.picture_day ?? <span className="muted">{z.checked ? "none clear yet" : busy(z.id) ? "checking…" : "not checked"}</span>}
                    {z.cloudy_run >= 2 && <span className="muted"> · cloudy {z.cloudy_run} checks</span>}</td>
                  <td>{z.error ? <span className="error">failed: {z.error.slice(0, 80)}</span> : z.last?.summary ? <>
                    {z.last.confidence && <span className={`chip-conf ${confClass(z.last.confidence)}`}>{CONF_LABEL[z.last.confidence]}</span>} {z.last.summary}</> : <span className="muted">–</span>}</td>
                  <td>{busy(z.id) ? "now" : when(z.next)}</td>
                  <td><button className="link" disabled={busy(z.id)} onClick={() => checkZone(z.id).then(load).catch((e) => setErr(errText(e)))}>Check now</button></td>
                </tr>)),
            ])}</tbody>
          </table></div>)}
        <p className="caption">Each check is saved in {list?.folder ?? "the zones folder"} with its pictures, a changes map (PNG and GeoJSON), the figures (CSV) and a report page.
          Checks run while the app is open, and from the hourly refresh task when it is set up (Settings &gt; Looking after the data &gt; Timetables). {list?.attribution ?? ""}</p>
      </div>

      <div className="card">
        <h3>How to read a check</h3>
        <ul className="small">
          <li>Each check takes the clearest Sentinel-2 picture since the last one (10 m per pixel; at least 85% of the zone clear for a High call), and compares it with the picture of the last check.</li>
          <li>Green, water and bare-or-built shares come from plant and water indexes. The same weeks of the three past years show what is usual for the season, so spring growth or a dry summer isn&apos;t called a change.</li>
          <li>Changed patches are 1 ha or larger. High means the zone was clear, the patch is 2 ha or more, and the same change didn&apos;t happen at this time last year.</li>
          <li>After three cloudy checks in a row, a radar picture (Sentinel-1, sees through cloud) is kept so there is still something to look at.</li>
          <li>Mark patches ✓ or ✗: the Briefing&apos;s Worth a look card goes quieter for watches that are often wrong.</li>
        </ul>
      </div>
    </Guarded>
  );
}

