"use client";

// Settings > Looking after the data > Timetables: the hourly refresh task runs only the groups whose
// time has come (live sources hourly, release sources the day after a release, big map files monthly,
// zones per zone...). Each group's timetable can be changed, run now, and a source moved to another group.

import Link from "next/link";
import { useEffect, useState } from "react";
import type { Settings } from "@/lib/api";
import { moveSource, runTimetable, setTimetable, type Timetables as TT, timetables } from "@/lib/zones";
import { timeText } from "@/lib/format";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const when = (iso: string | null) => (iso ? timeText(iso) : "–");
const DAYS: [string, string][] = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
const TIMES = Array.from({ length: 24 }, (_, i) => `${String(i).padStart(2, "0")}:00`);
const FIXED = new Set(["everything", "zones"]); // follow the scheduled refresh / each zone's own timetable

export default function Timetables({ s, save, remake }: { s: Settings; save: (p: Partial<Settings>) => Promise<void>; remake: () => Promise<void> }) {
  const [t, setT] = useState<TT | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [moving, setMoving] = useState("");
  const load = () => timetables().then(setT).catch((e) => setErr(errText(e)));
  useEffect(() => { load(); }, []);
  const change = (group: string, c: { every?: string; at?: string; day?: string }) => setTimetable(group, c).then(setT).catch((e) => setErr(errText(e)));
  const toggle = async (patch: Partial<Settings>) => { await save(patch); await remake(); load(); };
  const allSources = t ? t.groups.filter((g) => t.source_groups.includes(g.id)).flatMap((g) => g.sources.map((k, i) => ({ k, name: g.source_names[i], group: g.id }))) : [];
  allSources.sort((a, b) => a.name.localeCompare(b.name));
  const mv = allSources.find((x) => x.k === moving);
  return (
    <>
      <h3 id="timetables">Timetables</h3>
      <label className="small setting" style={{ display: "block" }}>
        <input type="checkbox" checked={s.timetables_on} onChange={(e) => toggle({ timetables_on: e.target.checked })} /> Wake every hour and fetch only what is due
        <span className="muted" style={{ display: "block", marginLeft: 22 }}>The refresh task also runs every hour, fetching only the groups below whose time has come, so live
          sources and your zones stay fresh without a full refresh. A run with nothing due takes a few seconds and builds nothing. Off: only the scheduled refresh above runs.</span>
      </label>
      <label className="small setting" style={{ display: "block" }}>
        <input type="checkbox" checked={s.timetables_hidden} disabled={!s.timetables_on} onChange={(e) => toggle({ timetables_hidden: e.target.checked })} /> No window for the hourly runs
        <span className="muted" style={{ display: "block", marginLeft: 22 }}>The hourly runs happen out of sight (Windows 10 or later). Off: a console window opens and closes each hour.</span>
      </label>
      {!t?.schedule_on && <p className="small warn-text">The scheduled refresh is off, so these timetables only run when you press Run now.</p>}
      {err && <p className="small error">{err}</p>}
      {t && (
        <div className="scroll"><table className="summary-table small">
          <thead><tr><th>Group</th><th>How often</th><th>Last run</th><th>Next</th><th></th></tr></thead>
          <tbody>{t.groups.map((g) => (
            <tr key={g.id}>
              <td><b>{g.label}</b><div className="muted">{g.what}{g.sources.length ? ` · ${g.sources.length} sources` : ""}</div></td>
              <td>{FIXED.has(g.id) ? (g.id === "zones" ? <Link href="/spotting?tab=zones">{g.every_label}</Link> : g.every_label) : <>
                <select value={g.every} onChange={(e) => change(g.id, { every: e.target.value })} aria-label={`${g.label}: how often`}>
                  {g.id === "releases" && <option value="release">The day after each release</option>}
                  {t.every.map((e) => <option key={e.id} value={e.id}>{e.label}</option>)}</select>
                {["daily", "weekly", "monthly"].includes(g.every) && <select value={g.at} onChange={(e) => change(g.id, { at: e.target.value })} aria-label="At">
                  {TIMES.map((x) => <option key={x} value={x}>{x}</option>)}</select>}
                {g.every === "weekly" && <select value={g.day} onChange={(e) => change(g.id, { day: e.target.value })} aria-label="Day">
                  {DAYS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}</>}</td>
              <td>{when(g.last)}{g.result ? <div className="muted">{g.result}</div> : null}</td>
              <td>{g.every === "release" ? "after the next release" : g.every === "off" ? "–" : when(g.next)}</td>
              <td><button className="link" onClick={() => runTimetable(g.id).then(() => { setNote(`${g.label}: started.`); setTimeout(load, 4000); }).catch((e) => setErr(errText(e)))}>Run now</button></td>
            </tr>))}</tbody>
        </table></div>)}
      {t && (t.known ? (
        <div className="small chips-row" style={{ flexWrap: "wrap", marginTop: 6 }}>
          <span>Move a source:</span>
          <select value={moving} onChange={(e) => setMoving(e.target.value)} aria-label="Source">
            <option value="">choose…</option>{allSources.map((x) => <option key={x.k} value={x.k}>{x.name}</option>)}</select>
          {mv && <>to <select value={mv.group} onChange={(e) => moveSource(mv.k, e.target.value).then((r) => { setT(r); setNote(`${mv.name} moved.`); }).catch((er) => setErr(errText(er)))} aria-label="Group">
            {t.groups.filter((g) => t.source_groups.includes(g.id)).map((g) => <option key={g.id} value={g.id}>{g.label}</option>)}</select>
            {t.moved[mv.k] && <button className="link" onClick={() => moveSource(mv.k, null).then(setT).catch((er) => setErr(errText(er)))}>put back</button>}</>}
          {Object.keys(t.moved).length > 0 && <span className="muted">{Object.keys(t.moved).length} moved by you</span>}
        </div>) : <p className="small muted">Which sources fall in each group shows after the next refresh.</p>)}
      {note && <p className="small muted">{note}</p>}
      <p className="small muted">Each source still waits its own days between fetches (Data status shows them); a group only says when the app looks.</p>
    </>
  );
}
