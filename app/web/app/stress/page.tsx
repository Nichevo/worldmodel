"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, Suspense, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import Flag from "@/components/Flag";
import { Cards } from "@/components/Grid";
import ResearchNote from "@/components/ResearchNote";
import Tabs from "@/components/Tabs";
import WeightsCheck from "@/components/WeightsCheck";
import { Breakdown, GroupBar, GroupKey, HowMade, MonthBreakdown, ScoreStrip } from "@/components/stress/StressParts";
import { api } from "@/lib/api";
import { useSettings, saveSettings } from "@/lib/settings";
import { STRESS_VIEWS } from "@/lib/views";
import { useView } from "@/lib/tab";
import { GROUP_COLOUR, partValue, stressApi, stressColour, stressWorld, type StressPast, type StressPastOne, type StressRow,
  type StressWorld } from "@/lib/stress";
import { mapLayersHref } from "@/lib/workspace";
import { dayText } from "@/lib/format";
import { textIn } from "@/lib/look";

// Every country's stress now: sortable on any column, each row opens to show where its score comes from, a
// "building up" view (pressures piling up with little fighting yet) and a Past view (monthly scores from 2018).

type View = "now" | "building" | "past";
type Show = "fig" | "s10" | "pts";
const AHEAD: [string, string][] = [["fighting", "Deaths next month"], ["fighting_start", "Fighting starts (6 mo)"], ["coup", "Coup (12 mo)"],
  ["crisis", "CrisisWatch worse"], ["downturn", "Economy shrinks"]];

function useGroupsList() {
  const [groups, setGroups] = useState<Map<string, Set<string>>>(new Map());
  useEffect(() => {
    let live = true;
    Promise.all(["continent", "subregion", "bloc", "alliance"].map((t) => api.memberships({ type: t }).catch(() => [])))
      .then((all) => {
        if (!live) return;
        const m = new Map<string, Set<string>>();
        for (const rows of all) for (const r of rows) { const s = m.get(r.group_name) ?? new Set<string>(); s.add(r.member_id); m.set(r.group_name, s); }
        setGroups(m);
      });
    return () => { live = false; };
  }, []);
  return groups;
}

function StressPage() {
  const params = useSearchParams();
  const pick = params.get("pick");
  const st = useSettings();
  const [view] = useView<View>(STRESS_VIEWS);
  const [d, setD] = useState<StressWorld | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [tries, setTries] = useState(0);
  const [only, setOnly] = useState(false);
  const [sortK, setSortK] = useState("score");
  const [dir, setDir] = useState(-1);
  const [filter, setFilter] = useState("");
  const [region, setRegion] = useState("");
  const [cause, setCause] = useState("");
  const [minScore, setMinScore] = useState(0);
  const [show, setShow] = useState<Show>("fig");
  const [cols, setCols] = useState<"groups" | "parts">("groups");
  const [ahead, setAhead] = useState(false);
  const [open, setOpen] = useState<string | null>(pick);
  const groups = useGroupsList();
  useEffect(() => {
    setErr(null);
    stressWorld(ahead).then(setD).catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [ahead, tries]);
  useEffect(() => { if (pick && d) document.getElementById(`stress-${pick}`)?.scrollIntoView({ block: "center" }); }, [pick, d]);

  const inRegion = (id: string) => { if (!region.trim()) return true; const g = groups.get(region.trim()); return g ? g.has(id) : true; };
  const sortVal = (r: StressRow, k: string): number | string => {
    if (k === "name") return r.name;
    if (k === "score" || k === "rank") return r.score;
    if (k === "wk") return r.week_change;
    if (k === "jump") return r.jumping.length;
    if (k === "known") return r.known;
    if (k === "high") return r.high;
    if (k === "deaths3") return r.deaths3 ?? -1;
    if (k.startsWith("g:")) return r.groups[k.slice(2)] ?? 0;
    if (k.startsWith("a:")) return r.ahead?.[k.slice(2)] ?? -1;
    const c = r.parts[k];
    return c?.score ?? -1;
  };
  const rows = useMemo(() => {
    let r = d?.countries ?? [];
    if (view === "building") r = r.filter((x) => x.building_up);
    if (only) r = r.filter((x) => x.together);
    if (cause) r = r.filter((x) => x.main === cause);
    if (minScore > 0) r = r.filter((x) => x.score >= minScore);
    const f = filter.trim().toLowerCase();
    if (f) r = r.filter((x) => x.name.toLowerCase().includes(f) || x.entity_id.toLowerCase() === f);
    r = r.filter((x) => inRegion(x.entity_id));
    return [...r].sort((a, b) => { const x = sortVal(a, sortK), y = sortVal(b, sortK);
      return (typeof x === "string" ? x.localeCompare(y as string) : x - (y as number)) * dir; });
  }, [d, view, only, cause, minScore, filter, region, groups, sortK, dir]); // eslint-disable-line react-hooks/exhaustive-deps

  const sortBy = (k: string) => { if (sortK === k) setDir(-dir); else { setSortK(k); setDir(k === "name" ? 1 : -1); } };
  const Th = ({ k, label, title, num }: { k: string; label: string; title?: string; num?: boolean }) => (
    <th title={title} className={num ? "num" : undefined} aria-sort={sortK === k ? (dir < 0 ? "descending" : "ascending") : "none"} style={{ whiteSpace: "nowrap" }}>
      <button className={`link${sortK === k ? " strong" : ""}`} onClick={() => sortBy(k)}>{label}{sortK === k ? (dir < 0 ? " ▼" : " ▲") : ""}</button></th>);
  const cell = (r: StressRow, id: string, group: string) => {
    const c = r.parts[id];
    const j = r.jumping.includes(id);
    if (!c || c.score === null) return <td key={id} className="muted small">no figure</td>;
    const txt = show === "fig" ? partValue(id, c.value, c.shown) : show === "s10" ? c.score.toFixed(1) : (c.points ?? 0).toFixed(2);
    return (
      <td key={id} style={{ color: j ? "var(--bad, #c92a2a)" : undefined, fontWeight: j ? 600 : undefined, whiteSpace: "nowrap" }} title={`${c.score} of 10, +${(c.points ?? 0).toFixed(2)} points`}>
        {txt}{j ? " ↑" : ""}
        <span style={{ display: "block", height: 3, background: "var(--surface-2, #eee)", borderRadius: 2, marginTop: 2 }}>
          <i style={{ display: "block", height: "100%", width: `${c.score * 10}%`, background: GROUP_COLOUR[group] ?? "#999", borderRadius: 2 }} /></span>
      </td>);
  };
  const nCols = 6 + (cols === "groups" ? (d?.groups.length ?? 0) : (d?.parts.length ?? 0)) + (ahead ? AHEAD.length : 0) + (view === "building" ? 2 : 0);
  const mapBy = st.stress_map_by || "score";

  return (
    <Cards>
      <div className="title-row"><h1>Stress now</h1>
        {d && <AskButton title="Stress now" parts={async () => [
          { key: "description", kind: "description", label: "What this page shows", text: `A 0-10 score per country from ${d.parts.length} parts in ${d.groups.length} groups (${d.groups.map((g) => g.name.toLowerCase()).join(", ")}); points = part score × weight ÷ ${d.total_weight}.` },
          { key: "data", kind: "data", label: "Top 40", text: d.countries.slice(0, 40).map((r) => `${r.name} ${r.score} (${d.groups.map((g) => `${g.name.toLowerCase()} ${(r.groups[g.id] ?? 0).toFixed(1)}`).join(", ")})${r.together ? `; jumping: ${r.jumping.join(", ")}` : ""}`).join("\n") }]} />}
      </div>
      <p className="muted" style={{ maxWidth: "80ch", marginTop: 0 }}>A 0 to 10 score for each country from {d ? d.parts.length : "up to 20"} things this app already gathers, in five groups: violence,
        unrest and politics, food and money, weather and nature, people and attention. Click any country to see its score built up part by part, with each
        figure&apos;s source and date. Click any column heading to sort. <b>Jumping together</b> marks countries where {d?.together ?? 3} or more parts got clearly worse this week.
        What is happening now, not a forecast: chances of what comes next are on <Link href="/outlook?tab=trouble">Forecasts &gt; Trouble ahead</Link>.
        {" "}<Link href={mapLayersHref("Å")}>On the map</Link> <ResearchNote at="page.stress.main" /></p>
      <div style={{ margin: "6px 0 10px" }}><Tabs page={STRESS_VIEWS} tab={view} /></div>
      {err && !d && <p>Could not read the scores ({err}). Just after a new build they can take a few minutes to work out;
        if start.bat is not running, start it. <button className="link" onClick={() => setTries((n) => n + 1)}>Try again</button></p>}
      {!d && !err && <p className="muted">Working it out…</p>}
      {d && view !== "past" && <HowMade w={d} />}
      {d && view === "building" && <p className="small" style={{ maxWidth: "80ch" }}>
        Countries where {d.building_up?.high_pressures ?? 3} or more pressures are high in {d.pressures_month ?? "the latest month"} and fewer than {d.building_up?.max_deaths3 ?? 25} people
        died in fighting over the last 3 months: trouble piling up before any fighting. The conditions that make pressures matter more, the league table and the
        country timelines are on <Link href="/wars?tab=pressures">Wars &gt; What comes before fighting</Link>.
        {!d.pressures && " The pressures are off in Settings, so this view is empty."}</p>}
      {d && view !== "past" && <>
        <div className="row" style={{ gap: 10, flexWrap: "wrap", margin: "8px 0", alignItems: "center" }}>
          <input type="search" placeholder="Filter countries" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter countries" />
          <input list="stress-groups" placeholder="Region or bloc" value={region} onChange={(e) => setRegion(e.target.value)} aria-label="Region or bloc" style={{ width: 170 }} />
          <datalist id="stress-groups">{[...groups.keys()].sort().map((g) => <option key={g} value={g} />)}</datalist>
          <select value={cause} onChange={(e) => setCause(e.target.value)} aria-label="Main cause">
            <option value="">Any main cause</option>{d.groups.map((g) => <option key={g.id} value={g.id}>Mostly {g.name.toLowerCase()}</option>)}</select>
          <label className="small">Score at least <input type="number" min={0} max={10} step={0.5} value={minScore} onChange={(e) => setMinScore(Number(e.target.value) || 0)} style={{ width: 60 }} aria-label="Lowest score" /></label>
          <label className="small"><input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} /> Only jumping together ({d.countries.filter((c) => c.together).length})</label>
          <label className="small" title="The app's own forecasts beside each row (never part of the score)"><input type="checkbox" checked={ahead} onChange={(e) => setAhead(e.target.checked)} /> Forecast columns</label>
        </div>
        <div className="row" style={{ gap: 10, flexWrap: "wrap", margin: "0 0 8px", alignItems: "center" }}>
          <span className="seg" role="group" aria-label="Columns">
            <button className={cols === "groups" ? "on" : ""} onClick={() => setCols("groups")}>Groups</button>
            <button className={cols === "parts" ? "on" : ""} onClick={() => setCols("parts")}>All {d.parts.length} parts</button></span>
          <span className="seg" role="group" aria-label="Show">
            {([["fig", "Figures"], ["s10", "0-10"], ["pts", "Points"]] as [Show, string][]).map(([v, l]) =>
              <button key={v} className={show === v ? "on" : ""} onClick={() => { setShow(v); setCols("parts"); }}>{l}</button>)}</span>
          <GroupKey groups={d.groups} />
          <span className="small muted">Fighting and protests to {dayText(d.fighting_to)}{d.crisiswatch_month ? `; CrisisWatch ${dayText(d.crisiswatch_month)}` : ""}{d.pressures_month ? `; pressures ${dayText(d.pressures_month)}` : ""}</span>
        </div>
        <div style={{ overflowX: "auto" }}>
          <table className="small">
            <thead><tr><Th k="rank" label="#" num /><Th k="name" label="Country" /><Th k="score" label="Score" num /><th>Made of</th>
              <Th k="wk" label="Week" num title="Change on a week before" />
              {view === "building" && <><Th k="high" label="Pressures high" num /><Th k="deaths3" label="Deaths, 3 months" num /></>}
              {cols === "groups" ? d.groups.map((g) => <Th key={g.id} k={`g:${g.id}`} label={g.name} num title={`Points from ${g.name.toLowerCase()} (out of the score)`} />)
                : d.parts.map((p) => <Th key={p.id} k={p.id} label={p.name} title={`${p.about} (${p.source}; ${p.upto})`} />)}
              {ahead && AHEAD.map(([k, l]) => <Th key={k} k={`a:${k}`} label={l} num title="The app's latest forecast (Forecasts > Trouble ahead); not part of the score" />)}
              <Th k="jump" label="Jumping this week" /></tr></thead>
            <tbody>{rows.map((r) => (
              <Fragment key={r.entity_id}>
                <tr id={`stress-${r.entity_id}`} onClick={() => setOpen(open === r.entity_id ? null : r.entity_id)} style={{ cursor: "pointer",
                  background: open === r.entity_id ? "var(--surface-2, rgba(0,0,0,0.05))" : undefined }} aria-expanded={open === r.entity_id}
                  tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter") setOpen(open === r.entity_id ? null : r.entity_id); }}>
                  <td className="num">{r.rank}</td>
                  <td style={{ whiteSpace: "nowrap" }}><span className="muted">{open === r.entity_id ? "▾ " : "▸ "}</span><Flag id={r.entity_id} /> <Link href={`/entity/${r.entity_id}#stress`} onClick={(e) => e.stopPropagation()}>{r.name}</Link>
                    {r.known < r.of ? <span className="muted" title={`${r.of - r.known} parts have no figure for ${r.name} and are left out`}> ({r.known}/{r.of})</span> : null}</td>
                  <td className="num"><b style={{ color: textIn(stressColour(r.score)) }}>{r.score.toFixed(1)}</b></td>
                  <td><GroupBar r={r} groups={d.groups} /></td>
                  <td className="num" title={d.week_ends.map((w, i) => `${dayText(w)}: ${r.weeks[i]?.toFixed(1)}`).slice(-8).join("\n")}
                    style={{ color: r.week_change > 0 ? "var(--bad, #c92a2a)" : r.week_change < 0 ? "var(--good, #2e7d32)" : undefined }}>{r.week_change > 0 ? "+" : ""}{r.week_change.toFixed(1)}</td>
                  {view === "building" && <><td className="num">{r.high}</td><td className="num">{r.deaths3 ?? "–"}</td></>}
                  {cols === "groups" ? d.groups.map((g) => <td key={g.id} className={r.groups[g.id] ? "num" : "num muted"}>{r.groups[g.id] ? r.groups[g.id].toFixed(1) : "0"}</td>)
                    : d.parts.map((p) => cell(r, p.id, p.group))}
                  {ahead && AHEAD.map(([k]) => { const v = r.ahead?.[k];
                    return <td key={k} className="num">{v == null ? <span className="muted">–</span> : k === "fighting" ? Math.round(v).toLocaleString() : `${Math.round(100 * v)}%`}</td>; })}
                  <td>{r.together && <span className="stress-flag" style={{ marginLeft: 0 }}>{r.jumping.length}</span>} {r.jumping.map((j) => d.parts.find((p) => p.id === j)?.name.toLowerCase()).join(", ")}</td>
                </tr>
                {open === r.entity_id && <tr><td colSpan={nCols} style={{ whiteSpace: "normal", background: "var(--surface-2, rgba(0,0,0,0.03))" }}>
                  <div className="row" style={{ gap: 12, alignItems: "center", flexWrap: "wrap" }}>
                    <span className="small muted">Last {r.weeks.length} weeks</span>
                    <span style={{ flex: "1 1 240px", maxWidth: 420 }}><ScoreStrip v={r.weeks} labels={d.week_ends} height={30} /></span>
                  </div>
                  <Breakdown r={r} w={d} name={r.name} /></td></tr>}
              </Fragment>))}</tbody>
          </table>
          {!rows.length && <p className="muted small">No country matches.{view === "building" ? " No country has that many pressures high with so little fighting this month." : ""}</p>}
        </div>
        <p className="caption">Groups view: each group&apos;s points (they add up to the score). All parts view: each part&apos;s figure, 0-10 score or points, with a thin 0-10 bar;
          red ↑ = jumped this week. Sorting a part sorts by its 0-10 score. (n/{d.parts.length}) after a name: parts with no figure there are left out of its average.
          Week: change on a week before (hover for the last 8 weeks). Weekly scores before the app saved them are worked out from the data held, with travel advice and
          Wikipedia attention as they are now.</p>
        <div className="row small" style={{ gap: 8, alignItems: "center", flexWrap: "wrap", margin: "6px 0" }}>
          <span>Map layer Å colours countries by</span>
          <select value={mapBy} onChange={(e) => saveSettings({ stress_map_by: e.target.value })} aria-label="What the map layer shows">
            <option value="score">the score</option>
            <optgroup label="A group">{d.groups.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}</optgroup>
            <optgroup label="One part">{d.parts.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</optgroup>
          </select>
          <Link href={mapLayersHref("Å")}>Open the map</Link>
        </div>
        <WeightsCheck what="countries" missing="skip" parts={d.parts.map((p) => ({ id: p.id, name: p.name, weight: p.weight }))}
          rows={d.countries.map((r) => ({ id: r.entity_id, name: r.name, href: `/entity/${r.entity_id}`,
            parts: Object.fromEntries(d.parts.map((p) => [p.id, r.parts[p.id]?.score ?? null])) }))} />
      </>}
      {d && view === "past" && <PastView d={d} groups={groups} />}
    </Cards>
  );
}

function PastView({ d, groups }: { d: StressWorld; groups: Map<string, Set<string>> }) {
  const [p, setP] = useState<StressPast | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [atLeast, setAtLeast] = useState(5);
  const [filter, setFilter] = useState("");
  const [region, setRegion] = useState("");
  const [sortK, setSortK] = useState("months_high");
  const [dir, setDir] = useState(-1);
  const [open, setOpen] = useState<string | null>(null);
  useEffect(() => { setP(null); stressApi.past(atLeast).then(setP).catch((e) => setErr(String(e))); }, [atLeast]);
  if (err) return <p className="small tone-bad">Could not work out the past: {err}</p>;
  if (!p) return <p className="muted">Working out each country&apos;s monthly scores since 2018…</p>;
  const f = filter.trim().toLowerCase();
  const g = groups.get(region.trim());
  const rows = p.countries.filter((r) => (!f || r.name.toLowerCase().includes(f)) && (!g || g.has(r.entity_id)))
    .sort((a, b) => {
      const v = (r: typeof a) => sortK === "name" ? r.name : sortK === "worst" ? r.worst.score : sortK === "last_high" ? (r.last_high ?? "") : sortK === "mean" ? r.mean : r.months_high;
      const x = v(a), y = v(b);
      return (typeof x === "string" ? x.localeCompare(y as string) : (x as number) - (y as number)) * dir;
    });
  const sortBy = (k: string) => { if (sortK === k) setDir(-dir); else { setSortK(k); setDir(k === "name" ? 1 : -1); } };
  const Th = ({ k, label }: { k: string; label: string }) => (
    <th><button className={`link${sortK === k ? " strong" : ""}`} onClick={() => sortBy(k)}>{label}{sortK === k ? (dir < 0 ? " ▼" : " ▲") : ""}</button></th>);
  const used = d.parts.filter((x) => x.history);
  return (
    <>
      <p className="small" style={{ maxWidth: "80ch" }}>Each country&apos;s own stress record, month by month from {p.months[0]} to {p.months[p.months.length - 1]}, from the
        {" "}{used.length} parts that have a past ({d.parts.filter((x) => !x.history).map((x) => x.name.toLowerCase()).join(", ")} are left out, so past months are made of
        the rest). Click a country, then any month in its strip, to see that month built up.</p>
      <div className="row" style={{ gap: 10, flexWrap: "wrap", margin: "8px 0", alignItems: "center" }}>
        <input type="search" placeholder="Filter countries" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter countries" />
        <input list="stress-groups-past" placeholder="Region or bloc" value={region} onChange={(e) => setRegion(e.target.value)} aria-label="Region or bloc" style={{ width: 170 }} />
        <datalist id="stress-groups-past">{[...groups.keys()].sort().map((x) => <option key={x} value={x} />)}</datalist>
        <label className="small">Count months at <select value={atLeast} onChange={(e) => setAtLeast(Number(e.target.value))} aria-label="Months at or above">
          {[2, 3, 4, 5, 6, 7].map((n) => <option key={n} value={n}>{n} or more</option>)}</select></label>
      </div>
      <div style={{ overflowX: "auto" }}>
        <table className="small">
          <thead><tr><Th k="name" label="Country" /><Th k="months_high" label={`Months at ${atLeast}+`} /><Th k="last_high" label="Last time" />
            <Th k="worst" label="Worst month" /><Th k="mean" label="Average" /><th style={{ minWidth: 260 }}>Score by month</th></tr></thead>
          <tbody>{rows.map((r) => (
            <Fragment key={r.entity_id}>
              <tr style={{ cursor: "pointer" }} onClick={() => setOpen(open === r.entity_id ? null : r.entity_id)}>
                <td style={{ whiteSpace: "nowrap" }}><span className="muted">{open === r.entity_id ? "▾ " : "▸ "}</span><Flag id={r.entity_id} /> {r.name}</td>
                <td className="num">{r.months_high}</td>
                <td>{r.last_high ? (r.last_high === p.months[p.months.length - 1] ? "now" : r.last_high) : <span className="muted">never</span>}</td>
                <td>{dayText(r.worst.month)}: <b style={{ color: textIn(stressColour(r.worst.score)) }}>{r.worst.score.toFixed(1)}</b>{r.worst.groups.length ? <span className="muted"> ({r.worst.groups.join(", ")})</span> : null}</td>
                <td className="num">{r.mean.toFixed(1)}</td>
                <td><ScoreStrip v={r.strip} labels={p.months} height={18} /></td>
              </tr>
              {open === r.entity_id && <tr><td colSpan={6} style={{ whiteSpace: "normal", background: "var(--surface-2, rgba(0,0,0,0.03))" }}><PastCountry id={r.entity_id} d={d} /></td></tr>}
            </Fragment>))}</tbody>
        </table>
      </div>
    </>
  );
}

function PastCountry({ id, d }: { id: string; d: StressWorld }) {
  const [p, setP] = useState<StressPastOne | null>(null);
  const [i, setI] = useState<number | null>(null);
  useEffect(() => { stressApi.pastOne(id).then((x) => { setP(x); setI(x.scores.length - 1); }).catch(() => setP(null)); }, [id]);
  if (!p) return <p className="muted small">Loading…</p>;
  const k = i ?? p.scores.length - 1;
  return (
    <div>
      <ScoreStrip v={p.scores} labels={p.months} height={48} onPick={setI} picked={k} />
      <div className="small muted" style={{ display: "flex", justifyContent: "space-between" }}><span>{p.months[0]}</span><span>{p.months[p.months.length - 1]}</span></div>
      <MonthBreakdown parts={d.parts} month={p.months[k]} scores={Object.fromEntries(p.part_ids.map((pid) => [pid, p.by_part[pid]?.[k] ?? null]))} />
    </div>
  );
}

export default function Page() {
  return <Suspense><StressPage /></Suspense>;
}
