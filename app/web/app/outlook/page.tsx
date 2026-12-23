"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Fragment, Suspense, useEffect, useState } from "react";
import AskButton from "@/components/AskButton";
import CardAsk from "@/components/CardAsk";
import Flag from "@/components/Flag";
import Grid, { Guarded } from "@/components/Grid";
import { AttentionCard, CalendarList, JumpsCard, NowcastCard, OddsChart, OddsRow } from "@/components/outlook/OutlookParts";
import { openAsk } from "@/lib/ai";
import { get } from "@/lib/api";
import { logHistory } from "@/lib/history";
import ScoreHelp from "@/components/calls/ScoreHelp";
import NzNowcasts from "@/components/outlook/NzNowcasts";
import { NewsComingUp } from "@/components/NewsdeskFinds";
import { type AttentionTop, type Calendar, type OddsAll, type OddsReply, oddsTone, outlookApi } from "@/lib/outlook";
import ForecastHub from "@/components/ForecastHub";
import ResearchNote from "@/components/ResearchNote";
import { stressColour } from "@/lib/stress";
import { type Past, StripBar, TroubleStoryBody, fmt as fmtTrouble, fmtChange } from "@/components/outlook/TroubleStory";

type Tab = "trouble" | "recession" | "nowcasts" | "nzcast" | "calendar" | "attention";
const TABS: [Tab, string][] = [["trouble", "Trouble ahead"], ["recession", "Recession odds"], ["nowcasts", "Nowcasts"], ["nzcast", "NZ visitors and trade"], ["calendar", "Release calendar"], ["attention", "Wikipedia attention"]];
const KEY = ["NZL", "AUS", "GBR", "USA"];
const NAMES: Record<string, string> = { NZL: "New Zealand", AUS: "Australia", GBR: "United Kingdom", USA: "United States" };
const INTRO: Record<Tab, string> = {
  trouble: "Every country in one table: the app's latest chance of each kind of trouble. Each figure comes from a model that is graded on its own past calls, shown by the coloured dot (hover it for what the grade means). A blank means the app has no model for that country yet, usually because the figures it needs are missing.",
  recession: "The chance that a recession (two quarters running of falling GDP) starts within the next year, from a model fitted across all countries on the OECD leading indicator, central bank rate changes and recent growth. The US also shows the New York Fed's yield-curve model.",
  nowcasts: "This quarter's growth, estimated before the official figure comes out, from last quarter's growth and the months of the OECD leading indicator already out. Each card shows how far the method was off in past quarters.",
  nzcast: "New Zealand's visitor arrivals and goods trade by sea for the months Stats NZ has not published yet. Visitors come from the international flights landing in New Zealand that the app counts each day; trade from the tonnes going through NZ ports each week. Each is checked against the simple guess in its back-test, and saved so its record builds up.",
  calendar: "Figures and rate decisions coming up for New Zealand, Australia, the UK and the US, in New Zealand time. Where the app has a nowcast for a GDP release, it shows beside it.",
  attention: "How many people read each country's English Wikipedia article. A sudden jump usually means something is happening there, often before the data shows it.",
};

function OutlookView() {
  const router = useRouter();
  const params = useSearchParams();
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) || "recession");
  // The menu's direct links change only the address, so follow it.
  const urlTab = params.get("tab");
  useEffect(() => { if (urlTab && TABS.some(([t]) => t === urlTab)) setTab((urlTab) as Tab); }, [urlTab]); // eslint-disable-line react-hooks/exhaustive-deps
  const go = (t: Tab) => { setTab(t); router.replace(`/outlook?tab=${t}`, { scroll: false }); };
  useEffect(() => { logHistory({ kind: "page", title: "Outlook", url: "/outlook", detail: "page" }); }, []);
  return (
    <Grid className="sector-page">
      <ForecastHub />
      <div className="title-row"><h1>Outlook</h1>
        <AskButton title={`Outlook: ${TABS.find((t) => t[0] === tab)?.[1]}`} parts={async () => {
          const o = await outlookApi.odds(KEY);
          return [{ key: "description", kind: "description", label: "What this page shows", text: INTRO[tab] },
            { key: "data", kind: "data", label: "Recession odds", text: o.countries.map((c) => `${c.name}: ${c.odds ?? "no reading"}% (${c.month ?? ""})`).join("\n") }];
        }} />
        <span className="spacer" /><Link href="/settings#outlook" className="small muted">Settings</Link></div>
      <div className="seg" role="tablist">{TABS.map(([t, label]) => <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "on" : ""} onClick={() => go(t)}>{label}</button>)}</div>
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{INTRO[tab]}</p>
      {tab === "trouble" && <TroubleTab />}
      {tab === "recession" && <RecessionTab start={params.get("country") ?? "NZL"} />}
      {tab === "nowcasts" && <div className="cards-2">{KEY.map((e) => <NowcastCard key={e} entity={e} name={NAMES[e]} />)}</div>}
      {tab === "nzcast" && <NzNowcasts />}
      {tab === "calendar" && <CalendarTab />}
      {tab === "attention" && <AttentionTab />}
    </Grid>
  );
}

function RecessionTab({ start }: { start: string }) {
  const [pick, setPick] = useState(start);
  const [d, setD] = useState<OddsReply | null>(null);
  const [all, setAll] = useState<OddsAll | null>(null);
  const [error, setError] = useState<string | null>(null);
  const ents = KEY.includes(pick) ? KEY : [...KEY, pick];
  useEffect(() => {
    let live = true;
    outlookApi.odds(ents).then((x) => live && setD(x)).catch((e) => live && setError(String(e)));
    return () => { live = false; };
  }, [ents.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { outlookApi.oddsAll().then(setAll).catch(() => setAll(null)); }, []);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="muted">Working it out…</p>;
  if (d.countries.every((c) => c.odds === null)) return <p className="muted">No readings yet: the model needs the OECD leading indicators and quarterly GDP, which come with <code>.\refresh.bat</code>.</p>;
  const o = d.countries.find((c) => c.entity === pick) ?? d.countries[0];
  const full = d.models.full ?? Object.values(d.models)[0];
  return (
    <Guarded>
      <OddsRow data={{ ...d, countries: d.countries.filter((c) => KEY.includes(c.entity)) }} pick={pick} onPick={setPick} />
      <OddsChart o={o} note={d.note} />
      {all && all.countries.length > 0 && (
        <div className="card">
          <div className="card-head"><h3>Every country with a reading, highest odds first</h3>
            <CardAsk onAsk={() => openAsk({ title: "Recession odds by country", parts: [
              { key: "data", kind: "data", label: "Odds", text: all.countries.map((c) => `${c.name}: ${c.odds}% (${c.month})`).join("\n") }] })} /></div>
          <div className="odds-table">
            {all.countries.map((c) => (
              <button key={c.entity} className={`odds-line${pick === c.entity ? " on" : ""}`} onClick={() => setPick(c.entity)}>
                <span><Flag id={c.entity} />{c.name}</span>
                <span className="odds-bar"><i style={{ width: `${c.odds}%`, background: oddsTone(c.odds) }} /></span>
                <b>{c.odds.toFixed(0)}%</b>
                <span className="small muted">{c.in_recession ? "in recession" : c.month}</span>
              </button>
            ))}
          </div>
          {full && <p className="caption">Fitted on {full.months.toLocaleString()} country-months; in {full.base_rate}% of them a recession started within the next year. How well it ranks the past (AUC, 0.5 is chance, 1 perfect): {full.auc ?? "–"}. Click a country for its chart.</p>}
        </div>
      )}
    </Guarded>
  );
}

function CalendarTab() {
  const [countries, setCountries] = useState<string[]>(KEY);
  const [ahead, setAhead] = useState(42);
  const [d, setD] = useState<Calendar | null>(null);
  useEffect(() => {
    let live = true;
    setD(null);
    outlookApi.calendar(countries, ahead).then((x) => live && setD(x)).catch(() => live && setD({ items: [], notes: ["The calendar could not be loaded."], today: "" }));
    return () => { live = false; };
  }, [countries.join(","), ahead]); // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (e: string) => setCountries(countries.includes(e) ? countries.filter((x) => x !== e) : [...countries, e]);
  return (
    <div className="card">
      <div className="card-head"><h3>Coming up</h3>
        <CardAsk onAsk={() => openAsk({ title: "Data releases coming up", parts: [
          { key: "data", kind: "data", label: "Releases", text: (d?.items ?? []).filter((r) => !r.past).map((r) => `${r.nz_time} NZ | ${r.country} | ${r.title} | ${r.period}`).join("\n") }] })} /></div>
      <div className="long-tools">
        <div className="chips-row small">{KEY.map((e) => (
          <button key={e} className={`chip${countries.includes(e) ? " on" : ""}`} aria-pressed={countries.includes(e)} onClick={() => toggle(e)}><Flag id={e} />{NAMES[e]}</button>))}</div>
        <label className="small">Show <select value={ahead} onChange={(e) => setAhead(+e.target.value)}>
          <option value={14}>the next two weeks</option><option value={42}>the next six weeks</option><option value={120}>the next four months</option></select></label>
      </div>
      {!d ? <p className="muted">Loading…</p> : <CalendarList data={d} />}
      <p className="caption">Times are New Zealand time. Dates come from the publishers&apos; own schedules (BLS, BEA, the Fed, the RBNZ, the Bank of England, the RBA) and, for the UK and Australia&apos;s data releases, their live calendars. Stats NZ has no calendar the app can read, so its dates are estimated from its usual timing. Once a figure is out it shows beside the release, with the one before and the app's own forecast (GDP: the nowcast; rates: no change; the rest: the recent trend, damped). Market consensus forecasts come from paid surveys, so they are not shown. The bell asks the Briefing to tell you when the next figure is out.
        {d?.notes.length ? ` ${d.notes.join(" ")}` : ""}</p>
      <NewsComingUp ahead={ahead} countries={countries} />
    </div>
  );
}

function AttentionTab() {
  const [d, setD] = useState<AttentionTop | null>(null);
  const [pick, setPick] = useState("NZL");
  const [pickName, setPickName] = useState<string | null>(null);
  useEffect(() => { outlookApi.attentionTop().then(setD).catch(() => setD(null)); }, []);
  if (!d) return <p className="muted">Loading…</p>;
  return (
    <Guarded>
      <div className="card">
        <div className="card-head"><h3>{d.day ? `Countries among Wikipedia's most-read articles on ${d.day}` : "Most-read countries"}</h3>
          <CardAsk onAsk={() => openAsk({ title: "Countries people are reading about", parts: [
            { key: "data", kind: "data", label: "Most read", text: d.countries.map((c) => `#${c.rank} ${c.name}: ${c.views} views`).join("\n") }] })} /></div>
        {d.note && <p className="muted small">{d.note}</p>}
        {d.countries.length === 0 && !d.note && <p className="muted small">No country article made the day&apos;s top 1,000.</p>}
        <ol className="attention-top">
          {d.countries.map((c) => (
            <li key={c.entity}><Link href={`/entity/${c.entity}#attention`}><Flag id={c.entity} />{c.name}</Link>
              <span className="small muted"> #{c.rank} of all articles, {c.views.toLocaleString()} views</span></li>))}
        </ol>
        <p className="caption">Wikipedia&apos;s 1,000 most-read English articles that day, from Wikimedia; countries picked out by their article title.</p>
      </div>
      <JumpsCard onPick={(e, n) => { setPick(e); setPickName(n); document.getElementById("attention")?.scrollIntoView({ behavior: "smooth", block: "start" }); }} />
      <div className="card">
        <div className="card-head"><h3>Your key countries this week</h3></div>
        <div className="chips-row small">{d.key.map((k) => (
          <button key={k.entity} className={`chip${pick === k.entity ? " on" : ""}`} aria-pressed={pick === k.entity} onClick={() => { setPick(k.entity); setPickName(null); }}>
            <Flag id={k.entity} />{k.name}{k.ratio ? ` · ${k.ratio.toFixed(1)}× usual` : ""}</button>))}</div>
        <p className="caption">The last seven days&apos; average against the usual level. Pick one, or a country in the list above, for its 90 days below.</p>
      </div>
      <AttentionCard entity={pick} name={pickName ?? NAMES[pick] ?? pick} />
    </Guarded>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><OutlookView /></Suspense>;
}

type TroubleCell = { value: number; lo: number | null; hi: number | null; usual: number | null; target: string | null; id: string;
  kind: string | null; unit: string | null; grade: string; grade_label: string; grade_text: string;
  was?: { prev: number; prev_made: string; change: number; big: boolean; first: boolean };
  reasons?: { k: string; label: string; show: string | null; push: number }[] };
type TroubleRow = { entity: string; name: string; key: boolean; stress?: number | null } & Partial<Record<string, TroubleCell>>;
type TroubleAbout = Record<string, { what: string; from: string; research: string | null }>;
type TroubleMove = { entity: string; name: string; family: string; from: number; to: number; made_from: string; made_to: string; why: string };
type TroubleReply = { rows: TroubleRow[]; kinds: string[]; since: number; min_change?: number; moves: TroubleMove[]; about?: TroubleAbout };
type PastRow = { entity: string; name: string; key: boolean } & Partial<Record<string, Past>>;
const TROUBLE: [string, string, string][] = [
  ["downturn", "Economy shrinks next year", "Chance that yearly GDP falls next year, from a model fitted on every country since 1980 (recent growth, world growth, debt, inflation)."],
  ["recession", "Recession in 12 months", "Chance that a recession starts within a year, for countries with quarterly GDP and the OECD leading indicator."],
  ["currency_crash", "Currency loses 25% in 12 months", "Chance the currency loses a quarter of its value against the US dollar within a year (only saved at 2% or more, and only while the model beats the base rate)."],
  ["crisis", "CrisisWatch worse next month", "Chance that Crisis Group rates the country Deteriorated next month."],
  ["coup", "Coup attempt in 12 months", "Chance of a coup attempt within a year (only saved at 2% or more)."],
  ["protest_wave", "Protest wave in 3 months", "Chance of a month with twice the usual protests and riots within 3 months (only saved at 2% or more, and only while the model beats the base rate)."],
  ["fighting", "Deaths in fighting next month", "Expected deaths in organised fighting next month, with a range."],
  ["fighting_start", "Fighting starts in 6 months", "Chance that fighting (25 or more deaths) starts within 6 months where the last year was quiet."],
  ["quake", "Big quake nearby next month", "Chance of a magnitude 6 or bigger earthquake in or near the country next month."],
];
const GRADE_TONE: Record<string, string> = { proven: "var(--good, #2e7d32)", mixed: "var(--warn, #b7791f)", new: "var(--ink-3, #999)", weak: "var(--bad, #c62828)" };

const SINCE: [number, string][] = [[30, "Last month"], [91, "3 months ago"], [365, "A year ago"], [0, "Off"]];
const PAST_HEAD: Record<string, string> = { downturn: "Economy shrank", recession: "Recessions", crisis: "CrisisWatch Deteriorated",
  coup: "Coup attempts", fighting: "Deaths in fighting", quake: "Big quakes nearby", currency_crash: "Currency crashes",
  protest_wave: "Protest waves", fighting_start: "Fighting started" };
// The kind groups, so the economic columns and the conflict ones can be shown on their own.
const TROUBLE_GROUP: Record<string, "economy" | "conflict" | "nature"> = { downturn: "economy", recession: "economy", currency_crash: "economy",
  crisis: "conflict", coup: "conflict", protest_wave: "conflict", fighting: "conflict", fighting_start: "conflict", quake: "nature" };
// How each kind's past sorts: how often, as a number.
const pastScore = (k: string, p: Past | undefined): number => {
  if (!p) return -1;
  const n = (x: unknown) => (typeof x === "number" ? x : 0);
  if (k === "fighting") return n((p as Record<string, unknown>).year_avg);
  if (k === "downturn" || k === "crisis") return n(p.n) / Math.max(1, n(p.of));
  if (k === "quake") return n(p.months);
  return n(p.n);
};

function TroubleTab() {
  const [d, setD] = useState<TroubleReply | null>(null);
  const [past, setPast] = useState<{ rows: PastRow[] } | null>(null);
  const [view, setView] = useState<"now" | "past">("now");
  const [since, setSince] = useState(30);
  const [error, setError] = useState<string | null>(null);
  const [sort, setSort] = useState("downturn");
  const [filter, setFilter] = useState("");
  const [keysOnly, setKeysOnly] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [cellOpen, setCellOpen] = useState<string | null>(null);
  const [kinds, setKinds] = useState<"all" | "economy" | "conflict">("all");
  const [asc, setAsc] = useState(false);
  useEffect(() => { get<TroubleReply>("/outlook/trouble", { since }).then(setD).catch((e) => setError(String(e))); }, [since]);
  useEffect(() => { if (view === "past" && !past) get<{ rows: PastRow[] }>("/outlook/trouble/past").then(setPast).catch((e) => setError(String(e))); }, [view, past]);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="muted">Gathering the latest calls…</p>;
  if (!d.rows.length) return <p className="muted">No trouble forecasts yet. They come with <code>.\refresh.bat</code> once the figures they need are loaded.</p>;
  const f = filter.trim().toLowerCase();
  const pick = <T extends { entity: string; name: string; key: boolean }>(r: T) => (!keysOnly || r.key) && (!f || r.name.toLowerCase().includes(f) || r.entity.toLowerCase().includes(f));
  const dir = asc ? -1 : 1;
  const sortVal = (r: TroubleRow) => sort === "name" ? 0 : sort === "stress" ? (r.stress ?? -1) : ((r[sort] as TroubleCell | undefined)?.value ?? -1);
  const rows = d.rows.filter(pick).sort((a, b) => sort === "name" ? dir * -a.name.localeCompare(b.name) : dir * (sortVal(b) - sortVal(a)));
  const pastRows = (past?.rows ?? []).filter(pick).sort((a, b) => sort === "name" ? dir * -a.name.localeCompare(b.name) : dir * (pastScore(sort, b[sort]) - pastScore(sort, a[sort])));
  const cols = TROUBLE.filter(([k]) => kinds === "all" || TROUBLE_GROUP[k] === kinds);
  const sortBy = (k: string) => { if (sort === k) setAsc(!asc); else { setSort(k); setAsc(k === "name"); } };
  const arrow = (k: string) => sort === k ? (asc ? " ↑" : " ↓") : "";
  const mainReasons = (r: TroubleRow) => {
    const all = cols.flatMap(([k]) => ((r[k] as TroubleCell | undefined)?.reasons ?? []).filter((x) => x.push > 0).map((x) => ({ ...x, fam: k })));
    const seen = new Set<string>();
    return all.sort((a, b) => b.push / (b.fam === "fighting" ? 10 : 1) - a.push / (a.fam === "fighting" ? 10 : 1))
      .filter((x) => !seen.has(x.label) && seen.add(x.label)).slice(0, 2);
  };
  const names = Object.fromEntries(TROUBLE.map(([k, l]) => [k, l]));
  const mark = (c: TroubleCell, k: string) => {
    const w = c.was;
    if (!w || !w.big) return null;
    const up = w.change > 0;
    return <span className={`small ${up ? "tone-bad" : "tone-good"}`} style={{ marginLeft: 4 }}
      title={`${fmtTrouble(w.prev, k)} in the call made ${w.prev_made}${w.first ? " (the first call kept)" : ""}, now ${fmtTrouble(c.value, k)}`}>
      {up ? "▲" : "▼"}{fmtChange(w.change, k)}</span>;
  };
  const cell = (c: TroubleCell | undefined, k: string) => {
    if (!c) return <span className="muted">–</span>;
    const chance = c.kind === "chance";
    const v = chance ? `${Math.round(100 * c.value)}%` : Math.round(c.value).toLocaleString();
    const usual = c.usual !== null && c.usual !== undefined ? (chance ? `${Math.round(100 * c.usual)}%` : Math.round(c.usual).toLocaleString()) : null;
    const tip = `${c.grade_label}: ${c.grade_text}${usual ? `\nUsual: ${usual}` : ""}${c.target ? `\nFor ${c.target}` : ""}`;
    return (
      <span style={{ whiteSpace: "nowrap" }}>
        <span title={tip} className="trouble-cell" role="button" tabIndex={0} style={{ cursor: "pointer" }}
          onClick={(e) => { e.stopPropagation(); setCellOpen(cellOpen === `${c.id}` ? null : `${c.id}`); }}
          onKeyDown={(e) => { if (e.key === "Enter") { e.stopPropagation(); setCellOpen(cellOpen === `${c.id}` ? null : `${c.id}`); } }}>
          <i style={{ background: GRADE_TONE[c.grade] ?? "#999" }} />
          {chance && <span className="odds-bar"><i style={{ width: `${Math.min(100, 100 * c.value)}%`, background: oddsTone(100 * c.value) }} /></span>}
          <span className="mono">{v}</span>
        </span>{mark(c, k)}
      </span>
    );
  };
  const pastCell = (p: Past | undefined) => p ? (
    <div className="small" style={{ minWidth: 130, maxWidth: 190, whiteSpace: "normal" }}><b>{p.head}</b>{p.sub ? <div className="muted">{p.sub}</div> : null}
      {p.strip ? <StripBar s={p.strip} tail={40} height={8} /> : null}</div>) : <span className="muted">–</span>;
  const sinceLabel = SINCE.find(([n]) => n === since)?.[1].toLowerCase() ?? "";
  const shown = view === "now" ? rows : pastRows;
  return (
    <div className="card">
      <div className="card-head"><h3>{shown.length} countries</h3>
        <CardAsk onAsk={() => openAsk({ title: "Trouble ahead by country", parts: [
          { key: "description", kind: "description", label: "What the table shows", text: INTRO.trouble },
          { key: "data", kind: "data", label: "Chances", text: rows.slice(0, 60).map((r) => `${r.name}: ` + TROUBLE.filter(([k]) => r[k]).map(([k, label]) => `${label} ${r[k]!.kind === "chance" ? Math.round(100 * r[k]!.value) + "%" : Math.round(r[k]!.value)} (${r[k]!.grade_label})${r[k]!.was?.big ? `, was ${fmtTrouble(r[k]!.was!.prev, k)} on ${r[k]!.was!.prev_made}` : ""}`).join("; ")).join("\n") },
          ...(d.moves.length ? [{ key: "moves", kind: "data" as const, label: "Biggest moves", text: d.moves.map((m) => `${m.name}: ${names[m.family]} ${fmtTrouble(m.from, m.family)} → ${fmtTrouble(m.to, m.family)} (${m.why})`).join("\n") }] : [])] })} /></div>
      <div className="row" style={{ gap: 12, flexWrap: "wrap", marginBottom: 8, alignItems: "center" }}>
        <span className="seg" role="group" aria-label="Show">
          <button className={view === "now" ? "on" : ""} onClick={() => setView("now")}>Chance now</button>
          <button className={view === "past" ? "on" : ""} onClick={() => setView("past")}>Past</button>
        </span>
        {view === "now" && <label className="small">Change since <select value={since} onChange={(e) => setSince(Number(e.target.value))}>
          {SINCE.map(([n, l]) => <option key={n} value={n}>{l}</option>)}</select></label>}
        <input placeholder="Filter countries" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <label className="small"><input type="checkbox" checked={keysOnly} onChange={(e) => setKeysOnly(e.target.checked)} /> Key countries only</label>
        <span className="seg" role="group" aria-label="Kinds of trouble">
          {(["all", "economy", "conflict"] as const).map((k) => <button key={k} className={kinds === k ? "on" : ""} onClick={() => setKinds(k)}>{k === "all" ? "All kinds" : k === "economy" ? "Economy" : "Conflict and unrest"}</button>)}
        </span>
        <span className="small muted">{view === "now" ? "Click a column heading to sort, a country for its story. Dot = the model's track record: green good, amber mixed, grey short, red poor. ▲ more trouble expected, ▼ less."
          : "Each country's own record, from the figures the models learn from. Sort a column to see where it happened most."}</span>
      </div>
      {view === "now" && since > 0 && d.moves.length > 0 && (
        <div style={{ marginBottom: 10 }}>
          <b className="small">Biggest moves since {sinceLabel}</b>
          <div style={{ display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", marginTop: 4 }}>
            {d.moves.map((m) => (
              <button key={`${m.entity}:${m.family}`} className="card small" onClick={() => setOpen(m.entity)}
                style={{ margin: 0, textAlign: "left", borderLeft: `4px solid ${m.to > m.from ? "var(--bad, #c8371e)" : "var(--good, #2e7d32)"}`, cursor: "pointer" }}>
                <b>{m.name}</b>: {names[m.family]} {fmtTrouble(m.from, m.family)} → {fmtTrouble(m.to, m.family)}
                <div className="muted">{m.why}</div>
              </button>))}
          </div>
        </div>)}
      {view === "past" && !past ? <p className="muted">Working out each country&apos;s record…</p> : (
      <div style={{ overflowX: "auto" }}>
        <table className="trouble-table">
          <thead><tr><th><button className={`link${sort === "name" ? " strong" : ""}`} onClick={() => sortBy("name")}>Country{arrow("name")}</button></th>
            {cols.map(([k, label, about]) => (
            <th key={k} title={about}><button className={`link${sort === k ? " strong" : ""}`} onClick={() => sortBy(k)}>{view === "now" ? label : PAST_HEAD[k]}{arrow(k)}</button>
              {d.about?.[k] && <ColumnInfo k={k} a={d.about[k]} label={label} />}</th>))}
            {view === "now" && <><th><button className={`link${sort === "stress" ? " strong" : ""}`} onClick={() => sortBy("stress")} title="This country's Stress now score (0-10), what is happening now">Stress now{arrow("stress")}</button></th>
              <th title="The inputs pushing this country's chances up most, against the average country with the same model">Main reasons</th></>}</tr></thead>
          <tbody>{shown.map((r) => (
            <Fragment key={r.entity}>
              <tr className={`${r.key ? "key" : ""}${open === r.entity ? " on" : ""}`} style={{ cursor: "pointer" }} onClick={() => setOpen(open === r.entity ? null : r.entity)}>
                <td><Link href={`/entity/${r.entity}`} onClick={(e) => e.stopPropagation()}><Flag id={r.entity} />{r.name}</Link>
                  <span className="small muted"> {open === r.entity ? "▾" : "▸"}</span></td>
                {cols.map(([k]) => <td key={k} style={view === "past" ? { verticalAlign: "top" } : undefined}>
                  {view === "now" ? cell((r as TroubleRow)[k], k) : pastCell((r as PastRow)[k])}</td>)}
                {view === "now" && <><td>{(r as TroubleRow).stress != null ? <Link href={`/stress?pick=${r.entity}`} onClick={(e) => e.stopPropagation()}
                  style={{ fontWeight: 600, color: stressColour((r as TroubleRow).stress!) }}>{(r as TroubleRow).stress!.toFixed(1)}</Link> : <span className="muted">–</span>}</td>
                  <td className="small muted" style={{ whiteSpace: "normal", minWidth: 180 }}>{mainReasons(r as TroubleRow).map((x) => x.label.replace(/ \((score|log|log ratio)\)$/, "").toLowerCase()).join("; ") || "–"}</td></>}
              </tr>
              {view === "now" && cols.map(([k, label]) => { const c = (r as TroubleRow)[k] as TroubleCell | undefined;
                return c && cellOpen === c.id ? <tr key={`in-${k}`}><td colSpan={cols.length + 3} style={{ background: "var(--surface-2)", whiteSpace: "normal", padding: 10 }}>
                  <CellInputs c={c} fam={k} label={label} name={r.name} about={d.about?.[k]} /></td></tr> : null; })}
              {open === r.entity && <tr><td colSpan={cols.length + 3} style={{ background: "var(--surface-2)", whiteSpace: "normal", padding: 10 }}>
                <TroubleStoryBody entity={r.entity} name={r.name} />
              </td></tr>}
            </Fragment>))}</tbody>
        </table>
      </div>)}
      <p className="caption">Click a chance to see what pushes it up or down; click a country for its story (past, the forecast over time and why it moved).
        Main reasons are the two inputs pushing a country&apos;s chances up most against the average country with the same model. The Stress now column is what is
        happening now (0-10), not a forecast. Changes compare each figure with the latest call the app had made by then ({since ? sinceLabel : "off"}); where it had none that old, with its first call.
        Moves under {d.min_change ?? 3} points (a quarter for deaths) are not marked. The Past view counts from each source&apos;s start: GDP growth (yearly), quarterly GDP,
        CrisisWatch since 2003, coup attempts since 1950, deaths from UCDP and ACLED, magnitude 6+ quakes since 1976.</p>
      <ScoreHelp only={["Grades", "Calibration", "Corrected chances", "Brier skill"]} />
    </div>
  );
}

// What a Trouble ahead column predicts and from what, as a small fold-out under the heading.
function ColumnInfo({ k, a, label }: { k: string; a: { what: string; from: string; research: string | null }; label: string }) {
  const [open, setOpen] = useState(false);
  return (
    <span style={{ position: "relative" }}>
      <button className="link small" aria-label={`About ${label}`} aria-expanded={open} onClick={() => setOpen(!open)} style={{ marginLeft: 3 }}>ⓘ</button>
      {open && <span className="card small" style={{ position: "absolute", zIndex: 20, top: "100%", left: 0, width: 300, whiteSpace: "normal", fontWeight: 400, textAlign: "left", padding: 10 }}>
        <b>{label}</b><br />{a.what}<br /><span className="muted">From: {a.from}</span>
        {a.research ? <><br /><ResearchNote at={a.research} /></> : null}
        <br /><Link href="/predictions?tab=record">How it has done</Link></span>}
    </span>
  );
}

// One chance opened: each input's figure now and how far it pushes this country's chance against the average country.
function CellInputs({ c, fam, label, name, about }: { c: TroubleCell; fam: string; label: string; name: string;
  about?: { what: string; from: string; research: string | null } }) {
  const unit = fam === "fighting" ? "deaths" : "pts";
  const rs = c.reasons ?? [];
  const v = c.kind === "chance" || fam !== "fighting" ? `${Math.round(100 * c.value)}%` : Math.round(c.value).toLocaleString();
  const usual = c.usual != null ? (fam === "fighting" ? Math.round(c.usual).toLocaleString() : `${Math.round(100 * c.usual)}%`) : null;
  return (
    <div className="small">
      <div className="row" style={{ gap: 8, alignItems: "baseline", flexWrap: "wrap" }}>
        <b>{name} · {label}: {v}</b>
        {usual && <span className="muted">usual {usual}</span>}
        <span className="muted">model grade: {c.grade_label}</span>
        <span className="spacer" />
        <CardAsk onAsk={() => openAsk({ title: `${label}: ${name}`, entity: undefined, parts: [
          { key: "about", kind: "description", label: "The forecast", text: `${about?.what ?? label} From: ${about?.from ?? ""}` },
          { key: "data", kind: "data", label: "Inputs", text: `${label} ${v}${usual ? ` (usual ${usual})` : ""}. ` + rs.map((x) => `${x.label}: ${x.show ?? ""} (${x.push > 0 ? "+" : ""}${x.push} ${unit})`).join("; ") }] })} />
      </div>
      {rs.length ? <table className="summary-table" style={{ marginTop: 6 }}>
        <thead><tr><th>Input</th><th>Figure now</th><th className="num">Pushes it by</th></tr></thead>
        <tbody>{rs.map((x) => <tr key={x.k}><td>{x.label}</td><td>{x.show ?? "–"}</td>
          <td className="num" style={{ color: x.push > 0 ? "var(--bad, #c8371e)" : "var(--good, #2e7d32)" }}>{x.push > 0 ? "+" : ""}{x.push} {unit}</td></tr>)}</tbody>
      </table> : <p className="muted" style={{ margin: "4px 0" }}>This call was saved without its inputs (calls before December 2026), so only its reasons in words are kept; open the country for its story.</p>}
      <p className="muted" style={{ margin: "4px 0 0" }}>Each push is the input&apos;s weight times how far it is from the average country with this model, turned into {fam === "fighting" ? "deaths" : "percentage points"} at this chance.
        {about?.research ? <> <ResearchNote at={about.research} /></> : null}</p>
    </div>
  );
}
