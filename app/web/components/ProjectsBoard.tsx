"use client";

// Settings > AI and satellite > Projects being built: how the watched list grows (new a month, pause, the
// kinds and their size rules, where first, how often, how long the review), what it keeps, a chart of the
// growth and the last 50 added with Remove.

import Link from "next/link";
import { useEffect, useState } from "react";
import { Guarded } from "@/components/Grid";
import { SettingRow } from "@/components/SettingsLayout";
import type { Settings } from "@/lib/api";
import { gb, type Growth, projectAction, projectGrowth, projectList, projectNext, type KindInfo } from "@/lib/projects";
import { dayText } from "@/lib/format";

// The size rules as the contract has them (world; the key countries and New Zealand keep their ratio to it).
const RULES: Record<string, [number | null, number | null, number | null]> = {
  power: [500, 200, 20], mine: [5, 2, null], oil_gas: [100, 50, null], steel: [1, 0.5, null], cement: [1, 0.5, null], chemicals: [500, 200, null],
  lng: [null, null, null], factory: [null, null, null], datacentre: [100, 50, null], dam: [null, null, null], port: [null, null, null], airport: [null, null, null],
  rail: [20, 10, 1], road: [10, 5, 1], bridge: [500, 300, 100], tunnel: [2, 1, 0.3], suburb: [100, 50, 30], tower: [200, 100, 100], stadium: [30000, 20000, null],
  hospital: [null, null, null], site: [100, 50, 30],
};

export default function ProjectsBoard({ s, save }: { s: Settings; save: (p: Partial<Settings>) => void }) {
  const [kinds, setKinds] = useState<Record<string, KindInfo>>({});
  const [growth, setGrowth] = useState<Growth | null>(null);
  const [next, setNext] = useState<{ listed: number; would_add: number; next: { id: string; name: string; kind: string; size?: number; unit?: string; country?: string }[] } | null>(null);
  const [first, setFirst] = useState(s.projects_first);
  const load = () => { projectGrowth().then(setGrowth).catch(() => undefined); };
  useEffect(() => { projectList().then((l) => setKinds(l.kinds)).catch(() => undefined); load(); projectNext(10).then(setNext).catch(() => undefined); }, []);
  useEffect(() => setFirst(s.projects_first), [s.projects_first]);
  const on = s.projects_kinds ?? {};
  const rules = s.projects_rules ?? {};
  const top = Math.max(1, ...(growth?.months ?? []).map((m) => m.total));
  const months = (growth?.months ?? []).slice(-24);
  return (
    <Guarded>
      <p className="small ink-2" style={{ marginTop: 0 }}>Big projects being built are taken a few at a time from the project lists and checked from satellite pictures
        (<Link href="/spotting?tab=projects">Satellite &gt; Things I watch &gt; Projects being built</Link>). The list grows slowly: 10 on the first day, then 80 more spread over the next five weeks (a few a day),
        then the number a month below, also a little each day. The hand-typed big chip, battery and car plants come in straight away. Nothing is ever deleted.</p>
      <SettingRow k="projects_on" label="Watch projects being built" hint="Adds projects and checks each one from the clearest new Sentinel-2 picture while the app runs (Planetary Computer, no key). Off: nothing is added or checked; what is kept stays." off={!s.projects_on}>
        <label className="switch"><input type="checkbox" checked={s.projects_on} onChange={(e) => save({ projects_on: e.target.checked })} /><span>{s.projects_on ? "On" : "Off"}</span></label>
      </SettingRow>
      <SettingRow k="projects_per_month" label="New projects a month" hint="After the slow start. 0 stops adding (the ones watched keep being checked).">
        <input type="number" min={0} max={1000} step={5} value={s.projects_per_month} onChange={(e) => save({ projects_per_month: Number(e.target.value) })} style={{ width: 80 }} />
      </SettingRow>
      <SettingRow k="projects_paused" label="Pause adding" hint="No new projects until you switch this off; checks go on." off={s.projects_paused}>
        <label className="switch"><input type="checkbox" checked={s.projects_paused} onChange={(e) => save({ projects_paused: e.target.checked })} /><span>{s.projects_paused ? "Paused" : "Adding"}</span></label>
      </SettingRow>
      <SettingRow k="projects_first" label="Countries first" hint="Taken first, in this order (three-letter codes); then the rest of the world, biggest over its size rule first.">
        <input value={first} onChange={(e) => setFirst(e.target.value)} onBlur={() => save({ projects_first: first })} style={{ width: 200 }} />
      </SettingRow>
      <SettingRow k="projects_every" label="Check each project" hint="Monthly keeps about 0.5 MB a project a month. Weekly sees more but keeps about four times as much. A cloudy check is tried again after a week, a failed one after two days.">
        <select value={s.projects_every} onChange={(e) => save({ projects_every: e.target.value as Settings["projects_every"] })}>
          <option value="monthly">Monthly</option><option value="weekly">Weekly</option></select>
      </SettingRow>
      <SettingRow k="projects_review_checks" label="Review after it looks finished" hint="This many more checks (and the end picture search) before a finished project is kept as history with no more checks.">
        <input type="number" min={1} max={48} value={s.projects_review_checks} onChange={(e) => save({ projects_review_checks: Number(e.target.value) })} style={{ width: 70 }} /> checks
      </SettingRow>
      <SettingRow k="projects_warn_gb" label="Warn when kept pictures pass" hint="No limit is set: the projects folder only warns past this size, and checks wait when the drive is 95% full. 0: never warn.">
        <input type="number" min={0} max={10000} value={s.projects_warn_gb} onChange={(e) => save({ projects_warn_gb: Number(e.target.value) })} style={{ width: 80 }} /> GB
      </SettingRow>
      <SettingRow k="projects_kinds" label="Kinds and size rules" hint="Untick a kind to leave it out of new picks. The size is the world rule; Australia, the UK and the US take half, New Zealand less (shown). Blank: the standard rule.">
        <div className="scroll"><table className="summary-table small"><thead><tr><th>Kind</th><th>World rule</th><th className="num">Key countries</th><th className="num">New Zealand</th></tr></thead>
          <tbody>{Object.entries(kinds).map(([k, v]) => {
            const [w, key, nz] = RULES[k] ?? [null, null, null];
            const own = rules[k];
            const scale = own != null && w ? own / w : 1;
            return (
              <tr key={k}>
                <td><label><input type="checkbox" checked={on[k] !== false} onChange={(e) => save({ projects_kinds: { ...on, [k]: e.target.checked } })} /> {v.label}</label></td>
                <td>{w == null ? <span className="muted">any size</span> : <><input type="number" min={0} value={own ?? ""} placeholder={String(w)} style={{ width: 80 }}
                  onChange={(e) => { const next = { ...rules }; if (e.target.value === "") delete next[k]; else next[k] = Number(e.target.value); save({ projects_rules: next }); }} /> {v.unit}</>}</td>
                <td className="num">{key == null ? "any" : `${+(key * scale).toFixed(2)} ${v.unit}`}</td>
                <td className="num">{nz == null ? "any" : `${+(nz * scale).toFixed(2)} ${v.unit}`}</td>
              </tr>);
          })}</tbody></table></div>
      </SettingRow>
      <SettingRow k="projects_fetch" label="Read the project lists" hint="A refresh reads EIA-860M (US), the UK's REPD and Wikidata (one query a month), and load.bat reads Global Energy Monitor's power and chemicals trackers and Te Waihanga's pipeline when saved in var\manual. Off: the lists are not read; the projects already watched go on." off={!s.projects_fetch}>
        <label className="switch"><input type="checkbox" checked={s.projects_fetch} onChange={(e) => save({ projects_fetch: e.target.checked })} /><span>{s.projects_fetch ? "On" : "Off"}</span></label>
      </SettingRow>
      <SettingRow k="projects_osm_fetch" label="Roads, rail, sites and towers from OpenStreetMap" hint="A refresh reads motorways, rail lines, bridges, tunnels, building sites of 20 ha and more and towers being built through Overpass, one 10° square at a time like the power plant grounds (New Zealand first), each square again after 90 days. Off: these kinds come only from the other lists." off={!s.projects_osm_fetch}>
        <label className="switch"><input type="checkbox" checked={s.projects_osm_fetch} onChange={(e) => save({ projects_osm_fetch: e.target.checked })} /><span>{s.projects_osm_fetch ? "On" : "Off"}</span></label>
      </SettingRow>

      <h3>How the list has grown</h3>
      {!growth || !months.length ? <p className="small muted">Nothing added yet.</p> : <>
        <div style={{ display: "flex", alignItems: "flex-end", gap: 3, height: 90 }} role="img" aria-label="Projects watched by month">
          {months.map((m) => (
            <div key={m.month} title={`${m.month}: ${m.added} added, ${m.finished} finished, ${m.total} in all`} style={{ flex: 1, display: "flex", flexDirection: "column", justifyContent: "flex-end", height: "100%" }}>
              <span style={{ height: `${((m.total - m.added) / top) * 100}%`, background: "#a5d8ff" }} />
              <span style={{ height: `${(m.added / top) * 100}%`, background: "#1c7ed6" }} />
            </div>))}
        </div>
        <p className="caption">{months[0].month} to {months.at(-1)!.month}: <span style={{ color: "#1c7ed6" }}>■</span> added that month <span style={{ color: "#a5d8ff" }}>■</span> watched before.
          {" "}{growth.lives.building} building, {growth.lives.review} in review, {growth.lives.history} kept as history; {growth.removed} removed by you. Kept: {gb(growth.bytes)}.</p>
      </>}
      {next && <p className="small">The lists hold {next.listed.toLocaleString()} projects; {next.would_add.toLocaleString()} pass the rules and are not watched yet.
        {next.next.length > 0 && <> Next up: {next.next.map((n) => `${n.name}${n.country ? ` (${n.country})` : ""}`).join(", ")}.</>}</p>}
      {growth && growth.last_added.length > 0 && <details className="small"><summary>The last {growth.last_added.length} added</summary>
        <table className="summary-table small"><tbody>{growth.last_added.map((p) => (
          <tr key={p.id}><td>{dayText(p.added)}</td><td><Link href={`/spotting?tab=projects&project=${p.id}`}>{p.name}</Link></td>
            <td>{kinds[p.kind]?.one ?? p.kind}</td><td>{p.country ?? ""}</td><td>{p.by === "you" ? "by you" : ""}</td>
            <td><button className="link" title="Taken off the list and never added again; its pictures stay in its folder" onClick={() => projectAction(p.id, "remove").then(load).catch(() => undefined)}>Remove</button></td></tr>))}</tbody></table>
      </details>}
    </Guarded>
  );
}
