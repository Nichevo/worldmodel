"use client";

// Satellite > Things I watch > Projects being built: big projects under construction, taken a few at a
// time from the project lists and checked every month from satellite pictures. A filter bar over the whole
// list (kept in the address, and as saved filters in this browser), a map that follows it, the collection
// log (so you can see it working), and each project's card with its start and end pictures and stage ladder.

import { Guarded } from "@/components/Grid";
import QuietRoundWords from "@/components/QuietRoundWords";
import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark } from "@/components/WorldMap";
import { useSettings } from "@/lib/settings";
import {
  addProject, addProjectsNow, answerProject, type CollectionLog, gb, KEY, LIFE_LABEL, type Life, type Pic, type Project, projectAction, projectCheckFile, projectDetail,
  projectFile, projectList, type ProjectList, projectLog, type ProjectRow, STAGE_COLOUR, type StageId, thenNowHref,
} from "@/lib/projects";
import { tilesFor } from "@/lib/thennow";
import { timeText, dayText } from "@/lib/format";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const when = (iso: string | null | undefined) => (iso ? timeText(iso) : "–");
const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);

// ----------------------------------------------------------------------------- filters
type Filters = { q: string; where: string; kind: string; stage: string; life: string; started: string; size: string; moved: string; sharp: string; source: string; view: boolean };
const NO_FILTERS: Filters = { q: "", where: "", kind: "", stage: "", life: "", started: "", size: "", moved: "", sharp: "", source: "", view: false };
const KEYS = Object.keys(NO_FILTERS) as (keyof Filters)[];
const fromParams = (p: URLSearchParams): Filters => {
  const f = { ...NO_FILTERS };
  for (const k of KEYS) { const v = p.get(`f_${k}`); if (v != null) (f as Record<string, unknown>)[k] = k === "view" ? v === "1" : v; }
  return f;
};
const WHERE: [string, string][] = [["", "Anywhere"], ["NZL", "New Zealand"], ["key", "Australia, UK, US"], ["rest", "Rest of the world"]];
const STARTED: [string, string][] = [["", "Any time"], ["2027", "2027 on"], ["2025", "2025-26"], ["2023", "2023-24"], ["old", "Before 2023"], ["unknown", "Not known"]];
const MOVED: [string, string][] = [["", "Any"], ["30", "Moved in the last 30 days"], ["90", "Moved in the last 90 days"], ["never", "Not moved yet"]];
const SHARP: [string, string][] = [["", "Any"], ["both", "Sharp start and end"], ["end", "Sharp end picture"], ["none", "No sharp picture yet"]];
const SIZES: [string, string][] = [["", "Any size"], ["2", "2× the smallest of its kind or more"], ["5", "5× or more"], ["10", "10× or more"]];

function where(r: ProjectRow): string { return r.country === "NZL" ? "NZL" : KEY.includes(r.country ?? "") ? "key" : "rest"; }
function startedOf(r: ProjectRow): string {
  const y = Number(String(r.begun ?? "").slice(0, 4));
  if (!y) return "unknown";
  return y >= 2027 ? "2027" : y >= 2025 ? "2025" : y >= 2023 ? "2023" : "old";
}
function movedOf(r: ProjectRow, now: number): string[] {
  if (!r.moved) return ["never"];
  const days = (now - Date.parse(r.moved)) / 864e5;
  return [...(days <= 30 ? ["30"] : []), ...(days <= 90 ? ["90"] : [])];
}
function sharpOf(r: ProjectRow): string[] { return [...(r.start_sharp && r.end_sharp ? ["both"] : []), ...(r.end_sharp ? ["end"] : []), ...(!r.start_sharp && !r.end_sharp ? ["none"] : [])]; }

function matches(r: ProjectRow, f: Filters, skip: keyof Filters | null, now: number, bounds: number[] | null, sizeRank: (r: ProjectRow) => number): boolean {
  const on = (k: keyof Filters) => k !== skip && f[k];
  if (on("q") && !`${r.name} ${r.country ?? ""} ${(r.sources ?? []).join(" ")}`.toLowerCase().includes(f.q.toLowerCase())) return false;
  if (on("where") && where(r) !== f.where && r.country !== f.where) return false;
  if (on("kind") && r.kind !== f.kind) return false;
  if (on("stage") && r.stage !== f.stage) return false;
  if (on("life") && r.life !== f.life) return false;
  if (on("started") && startedOf(r) !== f.started) return false;
  if (on("size") && sizeRank(r) < Number(f.size)) return false;
  if (on("moved") && !movedOf(r, now).includes(f.moved)) return false;
  if (on("sharp") && !sharpOf(r).includes(f.sharp)) return false;
  if (on("source") && !(r.sources ?? []).includes(f.source)) return false;
  if (f.view && skip !== "view" && bounds && !(r.lon >= bounds[0] && r.lon <= bounds[2] && r.lat >= bounds[1] && r.lat <= bounds[3])) return false;
  return true;
}

// ----------------------------------------------------------------------------- small pieces
function Ladder({ stages, now }: { stages: { id: StageId; label: string }[]; now: StageId }) {
  const at = stages.findIndex((s) => s.id === now);
  return (
    <div className="chips-row small" style={{ gap: 2, flexWrap: "wrap" }} aria-label="Stage">
      {stages.map((s, i) => (
        <span key={s.id} title={s.label} style={{ padding: "2px 8px", borderRadius: 10, background: i <= at ? STAGE_COLOUR[s.id] : "transparent",
          color: i <= at ? "#fff" : "var(--ink-3, #888)", border: `1px solid ${STAGE_COLOUR[s.id]}`, fontWeight: i === at ? 700 : 400 }}>{s.label}</span>))}
    </div>
  );
}

// A still view of a place from a tile set: 3 × 3 tiles round the middle at the given zoom.
function TileView({ pic, lon, lat, zoom = 16 }: { pic: Pic; lon: number; lat: number; zoom?: number }) {
  const tpl = tilesFor(pic.src, pic.release);
  if (!tpl) return <p className="small muted">{pic.label}</p>;
  const n = 2 ** zoom;
  const fx = ((lon + 180) / 360) * n;
  const r = (lat * Math.PI) / 180;
  const fy = ((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2) * n;
  const x0 = Math.floor(fx) - 1, y0 = Math.floor(fy) - 1;
  const ox = (fx - Math.floor(fx)) * 100 / 3, oy = (fy - Math.floor(fy)) * 100 / 3;
  const tiles = [];
  for (let j = 0; j < 3; j++) for (let i = 0; i < 3; i++) tiles.push([x0 + i, y0 + j]);
  return (
    <div style={{ position: "relative", width: "100%", maxWidth: 420, aspectRatio: "1", overflow: "hidden", borderRadius: 4, background: "#ddd" }}>
      <div style={{ position: "absolute", width: "150%", height: "150%", left: `${-25 - ox + 100 / 6}%`, top: `${-25 - oy + 100 / 6}%`,
        display: "grid", gridTemplateColumns: "repeat(3, 1fr)" }}>
        {tiles.map(([x, y]) => (
          // eslint-disable-next-line @next/next/no-img-element
          <img key={`${x}-${y}`} alt="" loading="lazy" style={{ width: "100%", display: "block" }}
            src={tpl.replace("{z}", String(zoom)).replace("{x}", String(((x % n) + n) % n)).replace("{y}", String(y))} />))}
      </div>
    </div>
  );
}

function Picture({ title, file, pic, s2day, p }: { title: string; file?: string; pic?: Pic; s2day?: string | null; p: Project }) {
  return (
    <div className="card" style={{ padding: 8, flex: "1 1 260px", minWidth: 240 }}>
      <h4 style={{ margin: "0 0 6px" }}>{title}</h4>
      {pic ? <>
        <TileView pic={pic} lon={p.lon} lat={p.lat} />
        <div className="small">{pic.label}{pic.metres ? ` · ${pic.metres < 1 ? `${Math.round(pic.metres * 100)} cm` : `${pic.metres} m`}` : ""}</div>
      </> : <p className="small muted">{title.startsWith("Start") ? "No sharp picture from before the work found yet." : "The sharpest picture after it looks finished is looked for at each check, and for two years after it finishes."}</p>}
      {file && <>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={projectFile(p.id, file)} alt="" loading="lazy" style={{ width: "100%", marginTop: 6, borderRadius: 4 }} />
        <div className="small muted">Sentinel-2 10 m{s2day ? `, ${s2day}` : ""} (kept in the project&apos;s folder)</div></>}
    </div>
  );
}

function WorkedChart({ p }: { p: Project }) {
  const rows = p.series.filter((r) => r.worked != null);
  const esri = Object.entries(p.esri?.years ?? {});
  if (!rows.length && !esri.length) return <p className="small muted">No clear picture measured yet.</p>;
  const W = 520, H = 120;
  const pts = rows.map((r, i) => [rows.length === 1 ? W / 2 : (i / (rows.length - 1)) * (W - 20) + 10, H - 10 - (r.worked ?? 0) * (H - 20)]);
  const before = rows.flatMap((r, i) => (r.base != null ? [[pts[i][0], H - 10 - r.base * (H - 20)]] : []));
  const last = rows.at(-1);
  const built = rows.map((r, i) => [pts[i][0], H - 10 - (r.built ?? 0) * (H - 20)]);
  return (
    <div>
      {rows.length > 0 && <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", maxWidth: W }} role="img" aria-label="Bare or built share by check">
        <line x1={10} x2={W - 10} y1={H - 10} y2={H - 10} stroke="#ccc" />
        {before.length > 0 && <polyline fill="none" stroke="#868e96" strokeWidth={1.5} strokeDasharray="2 3" points={before.map((q) => q.join(",")).join(" ")} />}
        {before.map((q, i) => <circle key={`b${i}`} cx={q[0]} cy={q[1]} r={2} fill="#868e96" />)}
        <polyline fill="none" stroke="#e8590c" strokeWidth={2} points={pts.map((q) => q.join(",")).join(" ")} />
        <polyline fill="none" stroke="#7048e8" strokeWidth={2} strokeDasharray="4 3" points={built.map((q) => q.join(",")).join(" ")} />
        {pts.map((q, i) => <circle key={i} cx={q[0]} cy={q[1]} r={3} fill="#e8590c"><title>{`${rows[i].day}: bare or built ${pct(rows[i].worked)}, built-looking ${pct(rows[i].built)}${rows[i].base != null ? `; same weeks before the work (${rows[i].base_day}): ${pct(rows[i].base)}` : ""}`}</title></circle>)}
        <text x={12} y={12} fontSize={10} fill="#e8590c">Bare or built share ({pct(rows.at(-1)?.worked)} now)</text>
        <text x={220} y={12} fontSize={10} fill="#7048e8">Built-looking ({pct(rows.at(-1)?.built)})</text>
      </svg>}
      {last && <p className="caption">{last.base != null ? `Grey: the same place in the same weeks of the year before the work began (${pct(last.base)}). Only what is above it counts as work, so a dry summer or bare winter trees do not.`
        : "No clear picture from the same weeks before the work yet, so these shares do not move the stage by themselves."}</p>}
      {esri.length > 0 && <div className="small" style={{ marginTop: 4 }}><span className="muted">Esri yearly land cover inside the box: </span>
        {esri.map(([y, v]) => <span key={y} style={{ marginRight: 10 }}>{y} bare {Math.round(v.bare)} ha, built {Math.round(v.built)} ha</span>)}</div>}
      {p.sections && p.series.at(-1)?.sections && <div style={{ marginTop: 6 }}>
        <div className="small muted">Along the route (each box {2} km wide; darker = more cleared or built):</div>
        <div style={{ display: "flex", gap: 2, marginTop: 2 }}>{p.series.filter((r) => r.sections).at(-1)!.sections!.map((v, i) => (
          <span key={i} title={`km ${p.sections![i]?.km}: ${pct(v)}`} style={{ flex: 1, height: 14, borderRadius: 2, background: v == null ? "#eee" : `rgba(232,89,12,${Math.min(1, 0.15 + (v ?? 0) * 1.5)})` }} />))}</div>
      </div>}
    </div>
  );
}

function ProjectCard({ id, list, onChanged, onClose }: { id: string; list: ProjectList; onChanged: () => void; onClose: () => void }) {
  const [p, setP] = useState<Project | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => projectDetail(id).then(setP).catch((e) => setErr(errText(e)));
  useEffect(() => { setP(null); load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <div className="card"><p className="small error">{err}</p></div>;
  if (!p) return <div className="card"><p className="small muted">Opening the project…</p></div>;
  const kind = list.kinds[p.kind];
  const q = typeof p.question === "object" ? p.question : null;
  const act = (what: "stop" | "again" | "check" | "remove") => { setBusy(true); projectAction(p.id, what).then(() => { setBusy(false); onChanged(); if (what === "remove") onClose(); else load(); }).catch((e) => { setBusy(false); setErr(errText(e)); }); };
  const say = (said: "yes" | "no" | "unsure") => answerProject(p.id, said).then(() => { load(); onChanged(); }).catch((e) => setErr(errText(e)));
  return (
    <div className="card" style={{ borderLeft: `4px solid ${kind?.colour ?? "#888"}` }}>
      <div className="chips-row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
        <h3 style={{ margin: 0 }}>{p.name} <span className="muted small">{kind?.one}{p.size ? `, ${p.size.toLocaleString()} ${p.unit ?? ""}` : ""}{p.country ? ` · ${p.country}` : ""}</span></h3>
        <button className="link small" onClick={onClose}>Close</button>
      </div>
      <p className="small muted" style={{ margin: "2px 0 8px" }}>{LIFE_LABEL[p.life]}{p.end ? ` (${list.ends[p.end] ?? p.end}${p.ended ? `, ${p.ended}` : ""})` : ""}
        {p.life === "review" && p.review_left != null ? ` · ${p.review_left} more checks before it is kept as history` : ""}
        {" · "}from {(p.sources ?? []).join(", ")}{p.begun ? ` · work began ${p.begun}` : ""}{p.expected ? ` · expected ${p.expected}` : ""}
        {p.url && <> · <a href={p.url} target="_blank" rel="noreferrer">more about it</a></>}</p>
      {(p.what || p.owner || p.approx) && <p className="small" style={{ margin: "0 0 8px" }}>{p.owner ? `${p.owner}. ` : ""}{p.what ?? ""}
        {p.approx && <span className="muted">{p.what || p.owner ? " · " : ""}the place is approximate (to within a couple of km)</span>}</p>}
      <Ladder stages={list.stages} now={p.stage} />
      {p.end_note && <p className="small" style={{ marginTop: 8 }}><b>End note:</b> {p.end_note}</p>}
      <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 10 }}>
        <Picture title="Start" file={p.files.start} pic={p.start_pic} s2day={p.start_s2} p={p} />
        <Picture title="End (or latest)" file={p.files.end} pic={p.end_pic} s2day={p.end_s2} p={p} />
      </div>
      <p className="small"><Link href={thenNowHref(p, p.start_pic?.src, p.end_pic?.src)}>Open the start and end pictures in Then and now</Link> (slide between them, and every picture in between)</p>
      {q && p.life !== "history" && (
        <div className="card" style={{ padding: 8, background: "var(--panel-2, #f8f9fa)" }}>
          <div className="small"><b>Look and answer:</b> {q.ask} <span className="muted">(stage {list.stages.find((s) => s.id === q.stage)?.label ?? q.stage})</span></div>
          <div className="chips-row small" style={{ marginTop: 4 }}>
            <button onClick={() => say("yes")} title="The stage stays">Yes</button>
            <button onClick={() => say("no")} title="The stage goes back one">No</button>
            <button onClick={() => say("unsure")} title="Nothing changes">Can&apos;t tell</button>
          </div>
        </div>)}
      <h4>Bare or built ground over time</h4>
      <WorkedChart p={p} />
      <h4>Stages</h4>
      <ul className="small">{p.stages.map((s, i) => <li key={i}><b>{list.stages.find((x) => x.id === s.stage)?.label}</b> {dayText(s.day)}: {s.why}</li>)}
        {(p.undone ?? []).map((s, i) => <li key={`u${i}`} className="muted">{list.stages.find((x) => x.id === s.stage)?.label} of {dayText(s.day)} undone by your answer on {s.undone}</li>)}</ul>
      <h4>Checks ({p.checks ?? 0})</h4>
      {!p.checks_kept.length ? <p className="small muted">{p.life === "history" ? "No checks kept." : `First check ${when(p.next)}.`}</p> : (
        <div className="scroll"><table className="summary-table small"><thead><tr><th>Day</th><th>Picture of</th><th>What it saw</th><th></th></tr></thead>
          <tbody>{p.checks_kept.map((c) => <tr key={c.day}><td>{dayText(c.day)}</td><td>{c.picture_day ?? (c.cloudy ? "cloudy" : "–")}</td><td>{c.summary}</td>
            <td><a href={projectCheckFile(p.id, c.day, "report.html")} target="_blank" rel="noreferrer">Report</a></td></tr>)}</tbody></table></div>)}
      {p.error && <p className="small error">Last check failed: {p.error}</p>}
      <div className="chips-row small" style={{ marginTop: 8, flexWrap: "wrap" }}>
        {p.life !== "history" && <button disabled={busy} onClick={() => act("check")}>Check now</button>}
        {p.life !== "history" ? <button disabled={busy} onClick={() => act("stop")} title="Keep it as history now; no more checks">Stop watching (keep as history)</button>
          : <button disabled={busy} onClick={() => act("again")}>Watch again</button>}
        <button disabled={busy} onClick={() => act("remove")} title="Taken off the list and never added again; its pictures stay in its folder">Remove</button>
        <span className="muted">Next check {p.life === "history" ? "none (history)" : when(p.next)} · folder {p.folder}</span>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------- the collection log
function AddNow({ onDone }: { onDone: () => void }) {
  const [n, setN] = useState(10);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const go = () => {
    setBusy(true); setMsg(null);
    addProjectsNow(n).then((r) => {
      setBusy(false);
      setMsg(r.added.length ? `Added ${r.added.length}: ${r.added.slice(0, 6).map((a) => a.name).join(", ")}${r.added.length > 6 ? "…" : ""}. `
        + (r.checking ? "Their first checks run now, one after another (a minute or two each)." : "A round is running; they are checked straight after it.")
        : r.note ?? "Nothing was added.");
      onDone();
    }).catch((e) => { setBusy(false); setMsg(errText(e)); });
  };
  return (
    <div className="chips-row small" style={{ flexWrap: "wrap", gap: 8, marginTop: 6 }}>
      <label>Add <select value={n} onChange={(e) => setN(Number(e.target.value))} disabled={busy}>
        {[5, 10, 25, 50].map((v) => <option key={v} value={v}>{v}</option>)}</select></label>
      <button disabled={busy} onClick={go} title="The next projects in the queue are added straight away, outside the slow start, and checked now rather than in the quiet hours">
        {busy ? "Adding…" : "Add projects now"}</button>
      {msg && <span>{msg}</span>}
    </div>
  );
}

function LogCard({ log, onChanged }: { log: CollectionLog; onChanged: () => void }) {
  const top = Math.max(1, ...log.days.map((d) => d.clear + d.cloudy + d.failed));
  const warn = log.warn_gb > 0 && log.bytes > log.warn_gb * 1e9;
  return (
    <div className="card">
      <h3 style={{ marginTop: 0 }}>Collection log: the last 30 days</h3>
      <div style={{ display: "flex", alignItems: "flex-end", gap: 2, height: 80 }} role="img" aria-label="Checks a day">
        {log.days.map((d) => (
          <div key={d.day} title={`${d.day}: ${d.clear} clear, ${d.cloudy} cloudy, ${d.failed} failed; ${d.added} added`} style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "flex-end", height: "100%", position: "relative" }}>
            {d.added > 0 && <span style={{ position: "absolute", top: 0, left: "50%", transform: "translateX(-50%)", width: 6, height: 6, borderRadius: 3, background: "#2b8a3e" }} />}
            <span style={{ height: `${(d.failed / top) * 70}%`, background: "#e03131" }} />
            <span style={{ height: `${(d.cloudy / top) * 70}%`, background: "#adb5bd" }} />
            <span style={{ height: `${(d.clear / top) * 70}%`, background: "#1c7ed6" }} />
          </div>))}
      </div>
      <p className="caption"><span style={{ color: "#1c7ed6" }}>■</span> clear checks <span style={{ color: "#adb5bd" }}>■</span> cloudy <span style={{ color: "#e03131" }}>■</span> failed
        {" "}<span style={{ color: "#2b8a3e" }}>●</span> projects added that day</p>
      <p className="small">
        {!log.on ? <b>The watch is switched off. </b> : log.paused ? <b>Adding is paused (checks go on). </b> : null}
        {log.working ? `Checking ${log.working} now. ` : ""}
        {log.due_now ? `${log.due_now} due, checked two at a time each round. ` : "Nothing due. "}
        <QuietRoundWords r={log.round} what="Check rounds" />
        {log.next ? `Next check ${when(log.next)}. ` : ""}
        {log.ramp_end && log.started ? `Started ${dayText(log.started)}; the slow start ends ${dayText(log.ramp_end)}. ` : "Not started yet: the first 10 come on the first day, then a few a day. "}
        {log.may_add_now ? `${log.may_add_now} more may be added now (a few each 15 minutes). `
          : log.on && !log.paused && log.next_add && log.waiting_to_add ? `Next added ${when(log.next_add)} (a few a day under the slow start). ` : ""}
        {log.waiting_to_add != null ? `${log.waiting_to_add.toLocaleString()} listed projects wait their turn. ` : ""}
        Kept: {gb(log.bytes)}{warn ? <b className="warn-text"> (over your {log.warn_gb} GB warning)</b> : ""}.
        {log.disk_full && <b className="warn-text"> The drive is nearly full: checks wait.</b>}
      </p>
      {log.on && <AddNow onDone={onChanged} />}
      {log.recent.length > 0 && <details className="small"><summary>What was done lately</summary>
        <ul>{log.recent.slice(0, 40).map((r, i) => <li key={i}><span className="muted">{when(r.t)}</span> {r.what}{r.name ? `: ${r.name}` : ""}{r.note ? ` (${r.note})` : ""}</li>)}</ul></details>}
    </div>
  );
}

// ----------------------------------------------------------------------------- the tab
export default function ProjectsTab() {
  const s = useSettings();
  const router = useRouter();
  const path = usePathname();
  const params = useSearchParams();
  const [list, setList] = useState<ProjectList | null>(null);
  const [log, setLog] = useState<CollectionLog | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [f, setF] = useState<Filters>(() => fromParams(new URLSearchParams(params.toString())));
  const [open, setOpen] = useState<string | null>(params.get("project"));
  const [map, setMap] = useState<maplibregl.Map | null>(null);
  const [bounds, setBounds] = useState<number[] | null>(null);
  const [saved, setSaved] = useState<Record<string, Filters>>({});
  const [adding, setAdding] = useState<{ name: string; kind: string; lon?: number; lat?: number; size?: string } | null>(null);
  const now = Date.now();

  const load = () => { projectList().then(setList).catch((e) => setErr(errText(e))); projectLog().then(setLog).catch(() => undefined); };
  useEffect(() => { load(); try { setSaved(JSON.parse(localStorage.getItem("projects-filters") ?? "{}")); } catch { /* private mode */ } }, []);
  useEffect(() => { if (!list?.working) return; const t = setTimeout(load, 10000); return () => clearTimeout(t); }, [list]);
  // the filters and the open project in the address, so a view can be kept or shared
  useEffect(() => {
    const q = new URLSearchParams(params.toString());
    for (const k of KEYS) { const v = f[k]; if (v === "" || v === false) q.delete(`f_${k}`); else q.set(`f_${k}`, v === true ? "1" : String(v)); }
    if (open) q.set("project", open); else q.delete("project");
    const next = `${path}?${q.toString()}`;
    if (next !== `${path}?${params.toString()}`) router.replace(next, { scroll: false });
  }, [f, open]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!map) return;
    const upd = () => { const b = map.getBounds(); setBounds([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()]); };
    upd(); map.on("moveend", upd);
    return () => { map.off("moveend", upd); };
  }, [map]);

  const rows = list?.projects ?? [];
  const sizeRank = useMemo(() => {
    const byKind: Record<string, number[]> = {};
    for (const r of rows) if (r.size) (byKind[r.kind] ??= []).push(r.size);
    const small: Record<string, number> = {};
    for (const [k, v] of Object.entries(byKind)) small[k] = Math.min(...v);
    return (r: ProjectRow) => (r.size && small[r.kind] ? r.size / small[r.kind] : 0);
  }, [rows]);
  const shown = useMemo(() => rows.filter((r) => matches(r, f, null, now, bounds, sizeRank)), [rows, f, bounds, sizeRank]); // eslint-disable-line react-hooks/exhaustive-deps
  const count = (k: keyof Filters, v: string) => rows.filter((r) => matches(r, { ...f, [k]: v }, null, now, bounds, sizeRank)).length;
  const sources = useMemo(() => [...new Set(rows.flatMap((r) => r.sources ?? []))].sort(), [rows]);
  const countries = useMemo(() => [...new Set(rows.map((r) => r.country).filter(Boolean) as string[])].sort(), [rows]);
  const set = <K extends keyof Filters>(k: K, v: Filters[K]) => setF((x) => ({ ...x, [k]: v }));
  const anyOn = KEYS.some((k) => f[k] !== NO_FILTERS[k]);

  const marks: MapMark[] = useMemo(() => shown.slice(0, 3000).map((r) => ({
    key: r.id, lng: r.lon, lat: r.lat, color: STAGE_COLOUR[r.stage], hollow: r.life === "history", r: r.id === open ? 8 : 5,
    label: `<b>${r.name}</b><br/>${list?.kinds[r.kind]?.one ?? r.kind}${r.size ? `, ${r.size.toLocaleString()} ${r.unit ?? ""}` : ""}<br/>${list?.stages.find((x) => x.id === r.stage)?.label ?? r.stage} · ${LIFE_LABEL[r.life]}`,
    text: r.id === open ? r.name : undefined })), [shown, open, list]);
  // the map follows the filters (unless "in view" is the filter)
  useEffect(() => {
    if (!map || f.view || !shown.length) return;
    const lons = shown.map((r) => r.lon), wide = Math.max(...lons) - Math.min(...lons) > 180;
    const xs = wide ? lons.map((x) => (x < -30 ? x + 360 : x)) : lons, ys = shown.map((r) => r.lat); // projects all round the world: the Pacific in the middle
    const b = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    map.fitBounds([[b[0] - 0.2, b[1] - 0.2], [b[2] + 0.2, b[3] + 0.2]], { padding: 40, maxZoom: 10, duration: 500 });
  }, [map, f.q, f.where, f.kind, f.stage, f.life, f.started, f.size, f.moved, f.sharp, f.source, list != null]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!map || !adding) return;
    const click = (e: maplibregl.MapMouseEvent) => setAdding((a) => (a ? { ...a, lon: e.lngLat.lng, lat: e.lngLat.lat } : a));
    map.on("click", click);
    return () => { map.off("click", click); };
  }, [map, adding != null]); // eslint-disable-line react-hooks/exhaustive-deps

  const saveFilter = () => {
    const name = KEYS.filter((k) => f[k] !== NO_FILTERS[k]).map((k) => (k === "view" ? "in view" : String(f[k]))).join(", ").slice(0, 60) || "All";
    const next = { ...saved, [name]: f };
    setSaved(next); try { localStorage.setItem("projects-filters", JSON.stringify(next)); } catch { /* private mode */ }
  };
  const dropFilter = (n: string) => { const next = { ...saved }; delete next[n]; setSaved(next); try { localStorage.setItem("projects-filters", JSON.stringify(next)); } catch { /* private mode */ } };
  const lives: Life[] = ["building", "review", "history"];

  const sel = (k: keyof Filters, opts: [string, string][], label: string) => (
    <label>{label} <select value={String(f[k])} onChange={(e) => set(k, e.target.value as never)}>
      {opts.map(([v, l]) => <option key={v} value={v}>{l}{v ? ` (${count(k, v)})` : ""}</option>)}</select></label>);

  return (
    <Guarded>
      {s.projects_on === false && <div className="card"><p className="small warn-text">The projects watch is switched off in <Link href="/settings#projects">Settings &gt; AI and satellite &gt; Projects being built</Link>; what is kept stays.</p></div>}
      {log && <LogCard log={log} onChanged={load} />}
      <div className="card">
        <div className="chips-row small" style={{ flexWrap: "wrap", gap: 8 }}>
          <input type="search" placeholder="Search names, countries, lists" value={f.q} onChange={(e) => set("q", e.target.value)} style={{ width: 220 }} />
          {sel("where", [...WHERE, ...countries.filter((c) => c !== "NZL").map((c): [string, string] => [c, c])], "Where")}
          {sel("kind", [["", "Any kind"], ...Object.entries(list?.kinds ?? {}).map(([k, v]): [string, string] => [k, v.label])], "Kind")}
          {sel("stage", [["", "Any stage"], ...(list?.stages ?? []).map((x): [string, string] => [x.id, x.label])], "Stage")}
          {sel("life", [["", "Any"], ...lives.map((l): [string, string] => [l, LIFE_LABEL[l]])], "Life")}
          {sel("started", STARTED, "Work began")}
          {sel("size", SIZES, "Size")}
          {sel("moved", MOVED, "Stage moved")}
          {sel("sharp", SHARP, "Pictures")}
          {sel("source", [["", "Any list"], ...sources.map((x): [string, string] => [x, x])], "From")}
          <label><input type="checkbox" checked={f.view} onChange={(e) => set("view", e.target.checked)} /> Only in the map view</label>
        </div>
        <div className="chips-row small" style={{ flexWrap: "wrap", marginTop: 6 }}>
          <b>{shown.length.toLocaleString()} of {rows.length.toLocaleString()} projects</b>
          <span className="muted">{lives.map((l) => `${rows.filter((r) => r.life === l).length} ${LIFE_LABEL[l].toLowerCase()}`).join(" · ")}</span>
          {anyOn && <button onClick={() => setF(NO_FILTERS)}>Clear filters</button>}
          {anyOn && <button onClick={saveFilter}>Save this filter</button>}
          {Object.keys(saved).map((n) => <span key={n}><button className="link" onClick={() => setF({ ...NO_FILTERS, ...saved[n] })}>{n}</button> <button className="link muted" aria-label={`Drop ${n}`} onClick={() => dropFilter(n)}>×</button></span>)}
          <button onClick={() => setAdding(adding ? null : { name: "", kind: "site" })}>{adding ? "Cancel" : "＋ Watch a project by hand"}</button>
        </div>
        {adding && (
          <div className="chips-row small" style={{ flexWrap: "wrap", marginTop: 6 }}>
            <input placeholder="Name" value={adding.name} onChange={(e) => setAdding({ ...adding, name: e.target.value })} />
            <select value={adding.kind} onChange={(e) => setAdding({ ...adding, kind: e.target.value })}>
              {Object.entries(list?.kinds ?? {}).map(([k, v]) => <option key={k} value={k}>{v.one}</option>)}</select>
            <input placeholder={`Size (${list?.kinds[adding.kind]?.unit || "optional"})`} value={adding.size ?? ""} onChange={(e) => setAdding({ ...adding, size: e.target.value })} style={{ width: 110 }} />
            <span className="muted">{adding.lon != null ? `at ${adding.lat!.toFixed(4)}, ${adding.lon.toFixed(4)}` : "click the map where it is"}</span>
            <button className="on" disabled={!adding.name || adding.lon == null} onClick={() => addProject({ name: adding.name, kind: adding.kind, lon: adding.lon!, lat: adding.lat!, size: adding.size ? Number(adding.size) : undefined })
              .then((p) => { setAdding(null); load(); setOpen(p.id); }).catch((e) => setErr(errText(e)))}>Watch it</button>
          </div>)}
        {err && <p className="small error">{err}</p>}
        <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} marks={marks} look="satellite" onMap={setMap}
          onMark={(k) => { setOpen(k); return true; }}
          legend={(list?.stages ?? []).map((x) => ({ label: x.label, color: STAGE_COLOUR[x.id], shape: "dot" as const }))} /></div>
        <p className="caption">Dots are coloured by stage; hollow ones are finished and kept as history. The map follows the filters.</p>
      </div>

      {open && list && <ProjectCard id={open} list={list} onChanged={load} onClose={() => setOpen(null)} />}

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Projects</h3>
        {!rows.length ? <p className="small muted">None yet. The first 10 are taken on the first day (the hand-typed big plants, then New Zealand first), once the lists are read: run refresh.bat (and load.bat gem_power for Global Energy Monitor&apos;s power tracker).</p> : (
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>Project</th><th>Kind</th><th className="num">Size</th><th>Where</th><th>Stage</th><th>Life</th><th>Pictures</th><th>Added</th><th>Next check</th></tr></thead>
            <tbody>{shown.slice(0, 500).map((r) => (
              <tr key={r.id} className={r.id === open ? "selected" : ""}>
                <td><button className="link" onClick={() => setOpen(r.id)}>{r.name}</button>{r.question && <span title="A question waits for you"> ●</span>}{r.error && <span className="error" title={r.error}> !</span>}</td>
                <td><span style={{ display: "inline-block", width: 8, height: 8, borderRadius: 4, background: list?.kinds[r.kind]?.colour, marginRight: 4 }} />{list?.kinds[r.kind]?.one ?? r.kind}</td>
                <td className="num">{r.size ? `${r.size.toLocaleString()} ${r.unit ?? ""}` : "–"}</td>
                <td>{r.country ?? "–"}</td>
                <td><span style={{ color: STAGE_COLOUR[r.stage] }}>●</span> {list?.stages.find((x) => x.id === r.stage)?.label}</td>
                <td>{LIFE_LABEL[r.life]}{r.end && r.end !== "finished" ? ` (${list?.ends[r.end] ?? r.end})` : ""}</td>
                <td>{r.start_sharp ? "start" : ""}{r.start_sharp && r.end_sharp ? " + " : ""}{r.end_sharp ? "end" : ""}{!r.start_sharp && !r.end_sharp ? <span className="muted">–</span> : ""}</td>
                <td>{dayText(r.added)}{r.by === "you" ? " (you)" : ""}</td>
                <td>{r.life === "history" ? <span className="muted">–</span> : when(r.next)}</td>
              </tr>))}</tbody>
          </table></div>)}
        {shown.length > 500 && <p className="small muted">The first 500 shown; narrow the filters to see the rest.</p>}
        <p className="caption">Kept in {list?.folder ?? "the projects folder"}: each project&apos;s checks (pictures, shares, a report), start.jpg and end.jpg. {list?.attribution}.
          How the list grows and what it takes is set in <Link href="/settings#projects">Settings &gt; AI and satellite &gt; Projects being built</Link>.</p>
      </div>
    </Guarded>
  );
}
