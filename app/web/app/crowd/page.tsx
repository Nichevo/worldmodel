"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import Beside from "@/components/Beside";
import AskButton from "@/components/AskButton";
import CrowdRow from "@/components/CrowdRow";
import CrowdTopics from "@/components/CrowdTopics";
import CountryChoice from "@/components/CountryChoice";
import Flag from "@/components/Flag";
import Grid, { Guarded } from "@/components/Grid";
import PunditsTab from "@/components/PunditsTab";
import WorldMap from "@/components/WorldMapLazy";
import { useEntityNames } from "@/lib/flags";
import { dayText, plainText } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { CATEGORY_TEXT, type ConflictRow, crowdApi, type CrowdEvents, type CrowdList, type CrowdQ, METACULUS_HIDDEN, pct } from "@/lib/predictions";
import { useSettings } from "@/lib/settings";
import { useTab } from "@/lib/tab";
import { FORECAST_VIEWS, viewLabel } from "@/lib/views";
import ForecastFrame from "@/components/ForecastFrame";
import ResearchNote from "@/components/ResearchNote";

// Forecasts, The crowd: Polymarket, Metaculus and Manifold questions matched to countries and
// indicators, the biggest moves, how the crowd did on what happened, and ViEWS conflict forecasts.

type Tab = "topics" | "questions" | "moves" | "events" | "pundits" | "conflict";
const INTRO: Record<Tab, string> = {
  topics: "The busiest open questions on each topic and your country, the crowd's chance as a bar, your own forecast marked where you made one, and the move this week.",
  questions: "Questions from Polymarket (a betting market), Metaculus (a forecasting community) and Manifold (play-money markets) on politics, economics, geopolitics, climate and science, matched to the countries and indicators they are about. Sport, crypto, entertainment and one day's weather in one city are left out.",
  moves: "Open yes/no questions whose chance moved most, from the chances the app saves at each refresh. Questions past their closing day are left out.",
  events: "Questions that have resolved: what the crowd said beforehand, when it first leaned the right way, and the surprises.",
  pundits: "Named forecasters (commentators, economists, officials) and how often their calls came true, as graded by Prediction Archive, with their open calls on your key countries. From Prediction Archive pages you save.",
  conflict: "ViEWS (Uppsala and the Peace Research Institute Oslo) forecasts deaths in state-based conflict for every country, month by month, for the next three years.",
};
const NOT_LOADED = <p>No crowd questions stored yet. They come with <code>.\refresh.bat</code>; Metaculus needs a free token
  (<code>METACULUS_TOKEN</code> in <code>.env</code>, see <Link href="/settings#keys">Settings &gt; Keys</Link>).</p>;

function CrowdView() {
  const router = useRouter();
  const params = useSearchParams();
  const [tab] = useTab(Object.keys(INTRO) as Tab[], "topics");
  const [filter, setFilter] = useState<{ category: string; country: string }>({ category: "", country: params.get("country") ?? "" });
  const name = `Forecasts: ${viewLabel(FORECAST_VIEWS, tab)}`;
  useEffect(() => { logHistory({ kind: "page", title: name, url: `/crowd?tab=${tab}`, detail: "page" }); }, [name, tab]);
  return (
    <ForecastFrame tab={tab} intro={<>{INTRO[tab]} <ResearchNote at={tab === "pundits" ? "page.crowd.pundits" : "forecast.crowd.model"} /></>} ask={
      <AskButton title={name} parts={async () => {
        const l = await crowdApi.list({ limit: 40 });
        return [{ key: "description", kind: "description", label: "What this page shows", text: INTRO[tab] },
          { key: "data", kind: "data", label: "Busiest open questions", text: l.items.map((q) => `${q.title} | ${q.site_name} | ${pct(q.chance)} | closes ${q.closes?.slice(0, 10) ?? "?"}`).join("\n") }];
      }} />}>
      {tab === "topics" && <CrowdTopics onMore={(category, country) => { setFilter({ category, country }); router.push("/crowd?tab=questions"); }} />}
      {tab === "questions" && <QuestionsTab key={`${filter.category}|${filter.country}`} country={filter.country} category={filter.category} />}
      {tab === "moves" && <MovesTab />}
      {tab === "events" && <EventsTab />}
      {tab === "pundits" && <PunditsTab country={filter.country} />}
      {tab === "conflict" && <ConflictTab />}
    </ForecastFrame>
  );
}

function QuestionsTab({ country: start, category: startCategory }: { country: string; category: string }) {
  const [list, setList] = useState<CrowdList | null>(null);
  const [site, setSite] = useState("");
  const [category, setCategory] = useState(startCategory);
  const [country, setCountry] = useState(start);
  const [status, setStatus] = useState("open");
  const [sort, setSort] = useState("busy");
  const [q, setQ] = useState("");
  const [followed, setFollowed] = useState(false);
  const [sure, setSure] = useState(false);
  const [limit, setLimit] = useState(50);
  useEffect(() => {
    const t = setTimeout(() => crowdApi.list({ site: site || undefined, category: category || undefined, country: country || undefined, status,
      sort, q: q || undefined, followed: followed ? "true" : undefined, near_sure: sure ? "true" : undefined, limit }).then(setList).catch(() => setList(null)), 200);
    return () => clearTimeout(t);
  }, [site, category, country, status, sort, q, followed, sure, limit]);
  if (list && !list.loaded) return <div className="card">{NOT_LOADED}</div>;
  return (
    <>
      <div className="chips-row small">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search the questions" aria-label="Search" />
        <select value={site} onChange={(e) => setSite(e.target.value)} aria-label="Site"><option value="">Every site</option>
          {Object.entries(list?.sites ?? {}).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category"><option value="">Every category</option>
          {Object.entries(list?.categories ?? {}).map(([c, label]) => <option key={c} value={c}>{label}</option>)}</select>
        <CountryChoice value={country} onChange={setCountry} />
        {country && <button onClick={() => setCountry("")}>All countries</button>}
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"><option value="open">Open</option>
          <option value="closed">Closed, not yet resolved</option><option value="resolved">Resolved</option><option value="">All</option></select>
        <select value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort"><option value="busy">Busiest</option>
          <option value="closing">Closing soonest</option><option value="newest">Newest</option><option value="moved">Moved most this week</option>
          <option value="resolved">Resolved lately</option></select>
        <label><input type="checkbox" checked={followed} onChange={(e) => setFollowed(e.target.checked)} /> Only followed</label>
      </div>
      {!list ? <p className="muted">Loading…</p> : (
        <>
          {(() => {
            const m = list.no_chance?.metaculus;
            return m && m.without >= m.open / 2 && (!site || site === "metaculus") ? (
              <p className="small ink-2" style={{ maxWidth: 860 }}>Metaculus: {m.without.toLocaleString()} of {m.open.toLocaleString()} open questions came without a chance
                (shown as <em>hidden</em>). {METACULUS_HIDDEN} By topic, Biggest moves and country cards show only questions with a chance.</p>) : null;
          })()}
          <p className="small muted">{list.total.toLocaleString()} questions
            {(list.hidden_sure > 0 || sure) && status === "open" && <span title="Under 3% or over 97%, and moved less than 5 points this week"> · {sure ? "as good as settled ones shown" : `${list.hidden_sure.toLocaleString()} as good as settled hidden`}{" "}
              <button className="link small" onClick={() => setSure(!sure)}>{sure ? "Hide them" : "Show them"}</button></span>}
            {" "}· {list.counts.filter((c) => c.status === "open").map((c) => `${list.sites[c.site] ?? c.site} ${c.n.toLocaleString()} open`).join(", ")}</p>
          <div className="crowd-list">{list.items.map((x) => <CrowdRow key={x.question_key} q={x} />)}</div>
          {list.total > list.items.length && <button className="link" onClick={() => setLimit(limit + 50)}>Show more</button>}
          <p className="caption">Matched to countries by names, people and places in the title (for example &quot;Luxon&quot; is New Zealand, &quot;the Fed&quot; the US), so a few matches
            will be wrong; Hide a question on its page. Polymarket&apos;s chance is the market price; Metaculus&apos;s is the community forecast; Manifold&apos;s is play money.</p>
        </>
      )}
    </>
  );
}

function MovesTab() {
  const s = useSettings();
  const [days, setDays] = useState(7);
  const [moves, setMoves] = useState<CrowdQ[] | null>(null);
  useEffect(() => { crowdApi.moves({ days }).then(setMoves).catch(() => setMoves([])); }, [days]);
  return (
    <>
      <div className="seg small">{[1, 7, 30].map((d) => <button key={d} className={days === d ? "on" : ""} onClick={() => setDays(d)}>{d === 1 ? "A day" : `${d} days`}</button>)}</div>
      {!moves ? <p className="muted">Loading…</p> : !moves.length ? (
        <p className="muted">No open question moved {s.crowd_move_points} points or more in {days} days{days === 1 ? "" : ""}. Moves need two refreshes at least {days} days apart.</p>
      ) : <div className="crowd-list">{moves.map((q) => <CrowdRow key={q.question_key} q={q} />)}</div>}
      <p className="caption">At least {s.crowd_move_points} percentage points (Settings &gt; Predictions). The change column is over the last week whatever the span chosen.</p>
    </>
  );
}

function EventsTab() {
  const [e, setE] = useState<CrowdEvents | null>(null);
  useEffect(() => { crowdApi.events().then(setE).catch(() => setE(null)); }, []);
  if (!e) return <p className="muted">Loading…</p>;
  if (!e.n) return <div className="card"><p>No resolved questions with saved chances yet. They build up as the app saves chances at each refresh
    and questions resolve; followed questions also get each site&apos;s own history.</p></div>;
  const Sum = ({ title, rows }: { title: string; rows: CrowdEvents["by_site"] }) => (
    <div className="card"><h3>{title}</h3>
      <table className="summary-table"><thead><tr><th /><th>Questions</th><th>Brier</th><th>Surprises</th><th>Typical lead</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.key}><td>{CATEGORY_TEXT[r.key] ?? r.key}</td><td>{r.n}</td><td>{r.brier?.toFixed(3) ?? "–"}</td><td>{r.surprises}</td>
          <td>{r.median_lead == null ? "–" : `${r.median_lead} days`}</td></tr>)}</tbody></table></div>
  );
  return (
    <Guarded>
      <Grid className="two"><Sum title="By site" rows={e.by_site} /><Sum title="By category" rows={e.by_category} /></Grid>
      <div className="card" style={{ overflowX: "auto" }}>
        <table className="summary-table">
          <thead><tr><th>Question</th><th>Resolved</th><th>Chance {e.score_days} days before</th><th>First leaned right</th><th /></tr></thead>
          <tbody>{e.items.map((i) => (
            <tr key={i.question_key}><td><Link href={`/crowd/question?key=${encodeURIComponent(i.question_key)}`}>{i.title}</Link>
              <div className="small muted">{i.site_name} · {dayText(i.closed)}</div></td>
              <td>{i.resolution}</td><td>{pct(i.chance)}</td>
              <td className="small">{i.first_right ? `${dayText(i.first_right)}${i.lead_days != null ? ` (${i.lead_days} days ahead)` : ""}` : "–"}</td>
              <td>{i.surprise && <b className="error small">Surprise</b>}</td></tr>))}</tbody>
        </table>
        <p className="caption">A surprise is a yes the crowd gave under 20%, or a no it gave over 80%, {e.score_days} days before closing. Lead is how long before closing
          the chance first crossed 50% the right way (for questions that resolved yes).</p>
      </div>
    </Guarded>
  );
}

function ConflictTab() {
  const [rows, setRows] = useState<ConflictRow[] | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [find, setFind] = useState("");
  const name = useEntityNames();
  useEffect(() => { crowdApi.conflict().then((r) => setRows(r.rows)).catch(() => setRows([])); }, []);
  if (!rows) return <p className="muted">Loading…</p>;
  if (!rows.length) return <div className="card"><p>No ViEWS forecasts stored yet. They come with <code>.\refresh.bat</code> about once a month
    (Settings &gt; Predictions, ViEWS conflict forecasts).</p></div>;
  const values = rows.map((r) => ({ entity_id: r.entity_id, value: Math.round(r.deaths), status: "F" }));
  const listed = rows.filter((r) => !find || plainText(name(r.entity_id)).includes(plainText(find)));
  const here = rows.find((r) => r.entity_id === pick);
  return (
    <Guarded>
      <Beside name="Countries" head={<input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a country" aria-label="Find a country" />} list={
        <table className="small click-rows fits">
          <thead><tr><th>Country</th><th className="num">Deaths</th><th className="num" title="The highest chance in any one month of 25 or more deaths">Worst month</th></tr></thead>
          <tbody>{listed.map((r) => <tr key={r.entity_id} className={r.entity_id === pick ? "on" : ""} onClick={() => setPick(r.entity_id)}>
            <td><Flag id={r.entity_id} /> <Link href={`/entity/${r.entity_id}#crowd`} onClick={(e) => e.stopPropagation()}>{name(r.entity_id)}</Link></td>
            <td className="num">{Math.round(r.deaths).toLocaleString("en")}</td><td className="num">{pct(r.chance)}</td></tr>)}</tbody></table>}>
        <div className="card">
          <h3>Predicted deaths in state-based conflict, next 12 months</h3>
          <div className="map-box beside-map" style={{ height: 520 }}><WorldMap fill values={values} unit="deaths" decimals={0} diverging={false} onPick={(iso) => setPick(iso)} selected={pick ? [pick] : []} /></div>
          {here ? <p><b>{name(here.entity_id)}</b>: {Math.round(here.deaths).toLocaleString("en")} deaths predicted, and up to {pct(here.chance)} chance of 25 or more in one month. <Link href={`/entity/${here.entity_id}#crowd`}>Open its page</Link></p>
            : <p className="small muted">Press a country on the map or in the list.</p>}
          <p className="caption">Worst month: the highest chance in any one month of 25 or more deaths. ViEWS forecasts are a model, not a crowd: they come from past fighting, politics and economics,
            and are best at saying where fighting continues rather than where it starts. Run {rows[0]?.run}.</p>
        </div>
      </Beside>
    </Guarded>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><CrowdView /></Suspense>;
}
