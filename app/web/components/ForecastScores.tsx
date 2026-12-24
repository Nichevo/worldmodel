"use client";

// Forecasts > Track record: how good the app's own forecasts have been. Each kind of forecast is
// made again from the past using only the figures there were then (a rolling-origin
// back-test) and scored against what came and against simple baselines; the running record
// scores the forecasts saved after each refresh as their figures come in. The API works it
// all out in the background after each new build, so this view polls until a part is ready.
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { Guarded } from "@/components/Grid";
import IndicatorSelect from "@/components/IndicatorSelect";
import ResearchNote from "@/components/ResearchNote";
import { api, type Indicator, type LeagueRow, type LiveScores, type ScoreRow, type ScoresPart, type ScoreTable, type SignalsSummary } from "@/lib/api";
import Fold from "@/components/Fold";
import { dayText, formatValue, timeText } from "@/lib/format";

type Family = "disease" | "stat" | "nowcast" | "recession" | "fighting" | "fighting_start" | "protest_wave" | "currency_crash" | "coup" | "aftershock" | "fires" | "price"
  | "monthly" | "policy" | "market" | "storage" | "weekly" | "quake" | "crisis" | "crop" | "port" | "downturn" | "nzcast" | "live" | "signals";
const FAMILIES: [Family, string][] = [
  ["disease", "Flu and RSV"], ["stat", "Yearly figures"], ["nowcast", "Nowcasts"], ["recession", "Recession odds"],
  ["fighting", "Fighting"], ["fighting_start", "Fighting starts"], ["protest_wave", "Protest waves"], ["currency_crash", "Currency crashes"], ["coup", "Coups"], ["aftershock", "Aftershocks"], ["fires", "Fires"], ["price", "Prices"],
  ["monthly", "Monthly figures"], ["policy", "Central banks"], ["market", "Market ranges"], ["storage", "Gas storage"],
  ["weekly", "Other diseases"], ["quake", "Big quakes"], ["crisis", "CrisisWatch"], ["crop", "Crop health"], ["port", "Port traffic"],
  ["downturn", "Shrinking economies"], ["nzcast", "NZ visitors and trade"], ["live", "Running record"], ["signals", "Warning signs"],
];
// The research note on whether each kind of forecast can be done well (contract catalogues/research.yaml).
const RESEARCH: Record<string, string> = {
  disease: "forecast.disease.model", stat: "forecast.stat.model", monthly: "forecast.stat.model", nowcast: "forecast.nowcast.model",
  recession: "forecast.recession.model", fighting: "forecast.fighting.last", fighting_start: "forecast.fighting_start.past",
  coup: "forecast.coup.recent", aftershock: "forecast.aftershock.model", price: "forecast.price.model", market: "forecast.price.model",
  crowd: "forecast.crowd.model", quake: "forecast.quake.q3", crisis: "forecast.crisis.det", downturn: "forecast.downturn.g", protest_wave: "pressure.protests", currency_crash: "pressure.inflation_fx",
};
const ODDS = ["recession", "fighting_start", "protest_wave", "currency_crash", "coup", "aftershock", "policy", "quake", "crisis", "downturn"];
// Back-tests kept as one table per measure (a picker above the table), not one table for the family.
const PER_MEASURE = ["disease", "price", "monthly", "policy", "market", "weekly", "crop", "nzcast"];
const FAMILY_BASES: Record<string, string[]> = {
  disease: ["last", "usual"], stat: ["naive"], nowcast: ["prev"], fighting: ["last", "views"], fires: ["last"], price: ["naive"],
  monthly: ["naive"], market: ["naive"], storage: ["usual", "last"], weekly: ["last"], crop: ["last", "usual"], port: ["last", "usual"],
  nzcast: ["usual"],
};
const EVENTS: Record<string, [string, string]> = { // column, and "mean chance before ..."
  recession: ["Recessions", "a recession"], fighting_start: ["Started", "fighting starting"], protest_wave: ["Waves", "a wave"], currency_crash: ["Crashes", "a crash"], coup: ["Coup attempts", "an attempt"], aftershock: ["Aftershocks", "an aftershock"],
  policy: ["Moves", "a move"], quake: ["Quakes", "a quake"], crisis: ["Got worse", "a worse rating"],
  downturn: ["Shrank", "a shrinking year"],
};
const STAT_DEFAULT = ["gdp_growth", "inflation", "unemployment", "pop_total", "life_expectancy", "tfr", "govt_debt_gdp", "gdp_per_capita_usd"];
const BASES: Record<string, string> = {
  last: "Same as last week", usual: "Usual for the week", naive: "Last value carries on", prev: "Last quarter's growth again",
  views: "ViEWS forecast",
};
const baseName = (fam: string, b: string) =>
  fam === "fighting" && b === "last" ? "Same as last month" : fam === "fires" && b === "last" ? "Same as this week"
    : (fam === "price" || fam === "market") && b === "naive" ? "No change" : fam === "monthly" && b === "naive" ? "Same as last month"
    : fam === "storage" && b === "last" ? "No change" : fam === "storage" && b === "usual" ? "Usual for the date"
    : (fam === "crop" || fam === "port") && b === "last" ? "Same as now" : fam === "crop" && b === "usual" ? "A usual week (50)"
    : fam === "port" && b === "usual" ? "Normal for the week"
    : fam === "nzcast" && b === "usual" ? "Same month last year, grown as lately" : BASES[b] ?? b;
const UNIT: Record<string, [string, string]> = {
  disease: ["week", "weeks"], stat: ["year", "years"], nowcast: ["", ""], recession: ["month", "months"], fighting: ["month", "months"], fighting_start: ["month", "months"], protest_wave: ["month", "months"], currency_crash: ["month", "months"],
  coup: ["month", "months"], aftershock: ["day", "days"], fires: ["day", "days"], price: ["month", "months"],
  monthly: ["month", "months"], policy: ["month", "months"], market: ["day", "days"], storage: ["day", "days"],
  weekly: ["week", "weeks"], quake: ["month", "months"], crisis: ["month", "months"], crop: ["week", "weeks"], port: ["week", "weeks"],
  downturn: ["year", "years"], nzcast: ["month", "months"],
};

const pct = (v: number | null | undefined, d = 0) => (v === null || v === undefined ? "–" : `${(100 * v).toFixed(d)}%`);
const ahead = (fam: string, h: number) => (fam === "nowcast" ? "This quarter" : `${h} ${h === 1 ? (UNIT[fam] ?? ["", ""])[0] : (UNIT[fam] ?? ["", ""])[1]} ahead`);

function Skill({ v }: { v: number | null | undefined }) {
  if (v === null || v === undefined) return <>–</>;
  const s = Math.round(100 * v);
  return <span className={`tone ${s > 2 ? "good" : s < -2 ? "bad" : ""}`} title="How much smaller the typical miss is than the better baseline's">
    {s > 0 ? `${s}% better` : s < 0 ? `${-s}% worse` : "same"}</span>;
}

function Cover({ v, aim = 0.8 }: { v: number | null | undefined; aim?: number }) {
  if (v === null || v === undefined) return <>–</>;
  const off = v - aim;
  return <span className={`tone ${Math.abs(off) <= 0.07 ? "good" : off < -0.15 ? "bad" : ""}`}
    title={`Should be about ${Math.round(aim * 100)}%. Less means the ranges were too narrow; more, too wide.`}>{pct(v)}</span>;
}

// Poll one part until the API has worked it out.
function usePart(part: string | null) {
  const [held, setGot] = useState<{ part: string; r: ScoresPart } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!part) return;
    let live = true, timer: ReturnType<typeof setTimeout> | undefined;
    setGot(null);
    setErr(null);
    const ask = () => api.forecastScores(part).then((r) => {
      if (!live) return;
      setGot({ part, r });
      if (r.status === "working") timer = setTimeout(ask, 4000);
    }).catch((e) => live && setErr(String(e.message || e)));
    ask();
    return () => { live = false; if (timer) clearTimeout(timer); };
  }, [part]);
  // Only this part's answer: a switch shows "Loading" until the new part's arrives.
  return { got: held && held.part === part ? held.r : null, err };
}

function SignalsView() {
  const [s, setS] = useState<SignalsSummary | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { api.forecastSignals().then(setS).catch((e) => setErr(String(e))); }, []);
  if (err) return <p className="error">{err}</p>;
  if (!s) return <p className="muted">Loading…</p>;
  return (
    <section className="card">
      <h3>Early warning signs being saved</h3>
      <p className="small ink-2" style={{ marginTop: 0 }}>
        Signals that can come before fighting jumps or a crisis gets worse, kept per country and day while the app runs, so
        forecasts can learn from them once there is enough history (a year or so). Nothing is forecast from them yet.
        Switch off in <Link href="/settings">Settings</Link> &gt; Forecasts.
      </p>
      <div className="table-wrap">
        <table className="summary-table">
          <thead><tr><th>Signal</th><th>Days kept</th><th>From</th><th>To</th><th>Countries</th><th>Well above their usual this week</th></tr></thead>
          <tbody>
            {s.signals.map((r) => (
              <tr key={r.signal}>
                <td>{r.label}{s.errors?.[r.signal === "mil_planes" ? "mil" : r.signal === "outage" ? "ioda" : r.signal === "news_items" ? "news" : "gps"]
                  ? <span className="small warn-text"> (last try failed)</span> : null}</td>
                <td>{r.days}</td><td>{dayText(r.first) || "–"}</td><td>{dayText(r.last) || "–"}</td><td>{r.countries ?? "–"}</td>
                <td className="small">{(r.rising ?? []).length ? r.rising!.map((x) => `${x.entity} ${x.ratio}×`).join(", ") : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {s.errors && Object.keys(s.errors).length ? (
        <p className="small muted">{Object.entries(s.errors).map(([k, v]) => `${k}: ${v}`).join(" · ")}</p>
      ) : null}
    </section>
  );
}

function Waiting({ got, err }: { got: ScoresPart | null; err: string | null }) {
  if (err) return <p className="error">{err}</p>;
  if (!got) return <p className="muted">Loading…</p>;
  if (got.status === "failed") return <p className="error">Could not work this out: {got.error}</p>;
  return (
    <p className="muted">
      Working this out in the background: every forecast is made again from the past, which takes a few minutes after each
      refresh{got.working_on ? ` (now: ${got.working_on.replace("stat:", "yearly ")}${got.queued ? `, ${got.queued} more waiting` : ""})` : ""}.
      This page fills in by itself when it is ready.
    </p>
  );
}

// Every model on one line, the best against a plain guess first; pressing one opens its scores.
function League({ onOpen }: { onOpen: (f: Family) => void }) {
  const [rows, setRows] = useState<LeagueRow[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true, timer: ReturnType<typeof setTimeout> | undefined;
    const ask = () => api.forecastLeague().then((r) => {
      if (!live) return;
      setRows(r.rows);
      if (r.rows.some((x) => x.state === "working")) timer = setTimeout(ask, 8000);
    }).catch((e) => live && setErr(String(e.message || e)));
    ask();
    return () => { live = false; clearTimeout(timer); };
  }, []);
  if (err) return <p className="error">{err}</p>;
  if (!rows) return <p className="muted">Loading…</p>;
  const beat = rows.filter((r) => (r.skill ?? 0) > 0.02).length, judged = rows.filter((r) => r.skill != null).length;
  return (
    <section className="card">
      <h3>{judged ? `${beat} of the app's ${judged} models beat a plain guess` : "The app's models"}</h3>
      <table className="summary-table click-rows fits">
        <thead><tr><th>Model</th><th>Against a plain guess</th><th className="num hide-narrow">Measures that beat it</th><th className="num" title="Should be about 80%: less means the ranges are too narrow">Inside its range</th><th className="num hide-narrow">Forecasts checked</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.family} onClick={() => onOpen(r.family as Family)}>
            <td><button className="link">{FAMILY_NAME[r.family] ?? r.family}</button>{r.h ? <span className="muted small"> {ahead(r.family, r.h)}</span> : null}</td>
            <td>{r.state === "ready" ? <Skill v={r.skill} /> : <span className="muted">{r.state === "working" ? "being worked out" : r.state === "failed" ? "could not be worked out" : "not enough figures yet"}</span>}</td>
            <td className="num hide-narrow">{r.measures > 1 ? `${r.better} of ${r.judged}` : "–"}</td>
            <td className="num">{r.odds ? <span className="muted" title="A chance has no range: open it to see how often what it called came true">a chance</span> : <Cover v={r.cover} />}</td>
            <td className="num hide-narrow">{r.n ? r.n.toLocaleString("en") : "–"}</td>
          </tr>))}</tbody>
      </table>
      <p className="small"><button className="link" onClick={() => onOpen("live")}>Running record: the forecasts saved after each refresh</button> · <button className="link" onClick={() => onOpen("signals")}>Early warning signs being saved</button></p>
      <Fold head="How these are worked out"><p className="small">Each forecast is made again at points in the past using only the figures there were then, and set against what came. <b>Against a plain guess</b> compares its
        typical miss with the better of two or so guesses that need no model, such as &quot;same as last time&quot;: a forecast should beat them to be worth anything. <b>Inside its range</b> should be about 80%: less means the
        shaded ranges are too narrow. The line is for the nearest forecast in every country together; press a model for those further ahead and each country. <Link href="/settings">Settings</Link> can stop the
        saving or change how many years of flu and RSV are checked.</p></Fold>
    </section>
  );
}

export default function ForecastScores({ entity, name }: { entity: string; name: string }) {
  // The model open is in the address (&model=), so Back returns to the table and a link can go straight to one.
  const params = useSearchParams();
  const asked = params.get("model");
  const fam = FAMILIES.find(([f]) => f === asked)?.[0] ?? null;
  const setFam = (f: Family | null) => {
    const q = new URLSearchParams(params.toString());
    if (f) q.set("model", f); else q.delete("model");
    window.history.pushState(null, "", `?${q}`);
    window.scrollTo({ top: 0 });
  };
  const [indicator, setIndicator] = useState("gdp_growth");
  const part = !fam ? null : fam === "stat" ? `stat:${indicator}` : fam === "signals" ? "live" : fam;
  const { got, err } = usePart(part);
  if (!fam) return <Guarded><League onOpen={setFam} /></Guarded>;
  return (
    <Guarded>
      <p style={{ margin: 0 }}><button className="link" onClick={() => setFam(null)}>← Every model</button></p>
      <h2 style={{ margin: 0 }}>{FAMILY_NAME[fam] ?? FAMILIES.find(([f]) => f === fam)?.[1]}</h2>
      {fam === "stat" && <StatPicker value={indicator} onChange={setIndicator} />}
      {fam === "signals" ? <SignalsView />
        : got?.status !== "ready" ? <Waiting got={got} err={err} />
        : fam === "disease" ? <DiseaseScores res={got.result as Record<string, ScoreTable>} entity={entity} at={got.computed_at} />
        : PER_MEASURE.includes(fam) ? <DiseaseScores fam={fam} res={got.result as Record<string, ScoreTable>} entity={entity} at={got.computed_at} />
        : fam === "live" ? <LiveView res={got.result as LiveScores} entity={entity} />
        : !got.result ? <p className="muted">No figures to back-test this with.</p>
        : <Scores fam={fam} t={got.result as ScoreTable} entity={entity} at={got.computed_at} />}
      <p className="caption">Selected country: {name}. It is listed first under each country table when it has scores.</p>
    </Guarded>
  );
}

function StatPicker({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const [inds, setInds] = useState<Indicator[]>([]);
  useEffect(() => { api.indicators().then(setInds).catch(() => {}); }, []);
  const list = useMemo(() => {
    const top = STAT_DEFAULT.map((id) => inds.find((i) => i.indicator_id === id)).filter((i): i is Indicator => !!i);
    const rest = inds.filter((i) => i.enabled && i.available && !STAT_DEFAULT.includes(i.indicator_id)).sort((a, b) => a.name.localeCompare(b.name));
    return [...top, ...rest];
  }, [inds]);
  return (
    <div className="controls">
      <IndicatorSelect indicators={list} value={value} onChange={onChange} />
      <span className="small muted">The eight headline figures are worked out after each refresh; any other takes a minute or two when picked.</span>
    </div>
  );
}

function DiseaseScores({ res, entity, at, fam = "disease" }: { res: Record<string, ScoreTable>; entity: string; at?: string; fam?: string }) {
  const ids = Object.keys(res || {});
  const [m, setM] = useState<string>(ids[0] ?? "");
  useEffect(() => { if (!ids.includes(m) && ids.length) setM(ids[0]); }, [ids.join(","), m]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!ids.length) return <p className="muted">{fam === "price" ? "No monthly prices with enough years to back-test (the World Bank Pink Sheet comes with refresh)."
    : fam === "disease" ? "No weekly flu or RSV figures with enough past seasons to back-test."
    : fam === "weekly" ? "No weekly COVID, measles, dengue, whooping cough or norovirus figures with enough weeks to back-test yet."
    : fam === "crop" ? "Not enough weeks of crop health kept yet (the Crop health board on the Satellite page reads them once a week)."
    : "No figures with enough history to back-test yet; they come with refresh (Settings > Sources: monthly economic figures and markets)."}</p>;
  const t = res[m] ?? res[ids[0]];
  return (
    <>
      <div className="controls">
        <select value={m} onChange={(e) => setM(e.target.value)} aria-label="Measure">
          {ids.map((id) => <option key={id} value={id}>{res[id].label}</option>)}
        </select>
      </div>
      <Scores fam={fam} t={t} entity={entity} at={at} />
    </>
  );
}

function missText(fam: string, t: ScoreTable, r: ScoreRow, base?: string): string {
  const b = base ? r.base?.[base] : undefined;
  const v = base ? b : { mae: r.mae, rel: r.rel };
  if (!v || v.mae === undefined) return "–";
  if (r.group) { // pooled across countries: in a common scale
    if (fam === "disease") return `${pct(v.rel, 1)} of usual peak`;
    if (t.rel_is_share) return pct(v.rel, 1);
  }
  return formatValue(v.mae, t.unit ?? "", t.decimals ?? 2);
}

function Scores({ fam, t, entity, at, live }: { fam: string; t: ScoreTable; entity: string; at?: string; live?: boolean }) {
  const hs = useMemo(() => Array.from(new Set(t.pooled.map((r) => r.h))).sort((a, b) => a - b), [t]);
  const [h, setH] = useState<number>(hs[0] ?? 1);
  const [filter, setFilter] = useState("");
  const odds = ODDS.includes(fam);
  const bases = FAMILY_BASES[fam] ?? [];
  const [evCol, evWord] = EVENTS[fam] ?? ["Events", "one"];
  const cH = hs.includes(h) ? h : hs[0];
  const rows = t.countries.filter((r) => r.h === cH && (!filter || (r.name ?? r.e ?? "").toLowerCase().includes(filter.toLowerCase())))
    .sort((a, b) => (b.e === entity ? 1 : 0) - (a.e === entity ? 1 : 0));
  const span = t.from && t.to ? `${dayText(t.from)} to ${dayText(t.to)}` : "";
  const head = odds
    ? <tr><th>{live ? "" : "Who"}</th><th className="num">Checked</th><th className="num">{evCol}</th><th className="num">Brier score</th>
        <th className="num">{fam === "aftershock" ? "Usual week's" : "Base rate's"}</th><th className="num">Skill</th>
        <th className="num">Mean chance before {evWord}</th><th className="num">… before none</th></tr>
    : <tr><th></th><th className="num">Checked</th><th className="num">Typical miss</th>{bases.map((b) => <th key={b} className="num">{baseName(fam, b)}</th>)}
        <th className="num">Skill</th><th className="num">Inside 80% range</th>{fam === "stat" && <th className="num">Inside 95%</th>}</tr>;
  const cells = (r: ScoreRow) => odds
    ? <><td className="num">{r.n}</td><td className="num">{r.events}</td><td className="num">{r.brier?.toFixed(3)}</td>
        <td className="num">{r.base_brier?.toFixed(3)}</td><td className="num"><Skill v={r.skill} /></td>
        <td className="num">{pct(r.mean_p_events)}</td><td className="num">{pct(r.mean_p_none)}</td></>
    : <><td className="num">{r.n}</td><td className="num">{missText(fam, t, r)}</td>
        {bases.map((b) => <td key={b} className="num">{missText(fam, t, r, b)}</td>)}
        <td className="num"><Skill v={r.skill} /></td><td className="num"><Cover v={r.cover} /></td>
        {fam === "stat" && <td className="num"><Cover v={r.cover95} aim={0.95} /></td>}</>;
  return (
    <>
      <section className="card">
        <h3>{t.label}{live ? ": forecasts saved after each refresh" : ": made again from the past"}{" "}
          {RESEARCH[fam] && <ResearchNote at={RESEARCH[fam]} label="Research" />} <ResearchNote at="page.predictions.scores" label="How scores work" /></h3>
        <p className="small ink-2" style={{ marginTop: 0 }}>
          {live ? `${t.n} scored${t.waiting ? `, ${t.waiting} waiting for their figures` : ""}${t.first ? `; saved since ${dayText(t.first.slice(0, 10))}` : ""}.`
            : fam === "disease" ? `Forecasts made after every week of the last ${t.years} years (${span}), each from the weeks before it only.`
            : fam === "stat" ? `Forecasts made from each of the last ${t.origins} years of each country's figures, each from the years before it only (target years ${span}).${t.honest?.picked_on ? ` Scored fairly: the method was picked on ${t.honest.picked_on} and the scores below are of ${t.honest.scored_on} only, which had no say in the pick (method picked: ${METHOD_NAME[t.method_scored ?? "auto"] ?? t.method_scored}).` : ""}${t.method && t.method !== "auto" ? ` From now on the saved forecasts use ${METHOD_NAME[t.method] ?? t.method}, the best over all the years.` : t.method ? " Saved forecasts use each country's own best method." : ""}${t.honest && t.honest.flattering_skill !== null && t.honest.fair_skill !== null && t.honest.flattering_skill - t.honest.fair_skill > 0.02 ? ` Picked and scored on the same years it would have looked ${Math.round(100 * (t.honest.flattering_skill - t.honest.fair_skill))} points better than it fairly is.` : ""}`
            : fam === "downturn" ? `The chance each country's economy shrinks the next year, made for each of the last ${t.years ?? 15} years from a model fitted only on the years whose outcome was known by then, for every country with yearly growth figures (${span}).`
            : fam === "nzcast" ? `Each of the last 36 months made again one and two months before Stats NZ published it, from international flights landing (visitors) or tonnes through NZ ports (trade), fitted only on the months known then (${span}).`
            : fam === "nowcast" ? `Each of the last 20 quarters estimated from the quarters before it (${span}). The 80% range uses the misses before each quarter only.`
            : fam === "fighting" ? `Deaths in fighting forecast for each of the last ${t.months ?? 48} months from the months before it, in every country with fighting (${span}). Counted from UCDP and ACLED; ViEWS's own forecasts are scored only in the running record.${t.pressures ? (t.pressures.kept.length ? ` Pressures taken in as inputs: ${t.pressures.kept.map((k) => k.label.toLowerCase()).join(", ")} (typical miss ${t.pressures.miss_with?.toFixed(3)} against ${t.pressures.miss_without?.toFixed(3)} without, on the last ${t.pressures.test_months} months, which they were not chosen on).` : ` Pressures were tried as inputs (drought, prices, fighting next door and others) but none made the forecast better on months they were not chosen on, so none is used${t.pressures.mode === "better" ? "" : ` (Settings: ${t.pressures.mode})`}.`) : ""}`
            : fam === "fighting_start" ? `The chance that fighting starts (25 or more deaths within 6 months) in a country with fewer than 10 deaths in the year before, for each of the last ${t.months ?? 48} months, from a model refitted every six months on what was known then (${span}). Inputs: how many pressures were high, fighting next door, staple food prices, drought, income, farm jobs, groups shut out of power and fighting in the last 10 years.`
            : fam === "protest_wave" || fam === "currency_crash" ? `${fam === "protest_wave" ? "The chance of a protest wave (a month with twice the usual protests and riots, and 10 more) within 3 months" : "The chance the currency loses a quarter of its value against the US dollar within 12 months"}, for each of the last ${t.months ?? 48} months, from a model refitted every six months on what was known then (${span}).${t.gate ? (t.gate.better ? ` It beats the base rate (Brier ${t.gate.brier} against ${t.gate.brier_base}), so its calls are saved and shown on Trouble ahead.` : ` It does not beat the base rate yet${t.gate.brier != null ? ` (Brier ${t.gate.brier} against ${t.gate.brier_base})` : ""}, so no calls are saved.`) : ""}`
            : fam === "coup" ? `The model refitted for each of the last ${t.years} years on the years before it, and its chance of a coup attempt that year in every country (${span}).`
            : fam === "aftershock" ? `Every quake of magnitude 6 or more since 2016 on the map (5.5 or more around New Zealand), its chance of an aftershock in the week from a day after it, against the usual chance of such a quake there in any week. Rows are by size of aftershock.`
            : fam === "fires" ? `Fire counts kept once a day while the app runs, each day's forecast for the week after set against what came (${span}). It learns the time of year once a year of counts is kept.`
            : fam === "price" ? `Each price forecast three months ahead from each of the last ten years' months, using only the months before (${span}).`
            : fam === "monthly" ? `Each of the last three years' months forecast from the months before it, every country with the figure, with the trend share learned on the eight years before those (${span}).`
            : fam === "policy" ? `The chance of a move within three months for every central bank in each of the last four years' months, from a model fitted only on the years before (${span}).`
            : fam === "market" ? `The last year's days, each with a 30-day range from the five years before it. The call is "no change"; what counts is that about 8 in 10 land inside the range (${span}).`
            : fam === "storage" ? `Every Monday of the last two years, the fill four weeks on from the usual change at that time of year in the five years before (${span}).`
            : fam === "weekly" ? `Every week of the last two years forecast 1, 2 and 4 weeks ahead from the weeks before it, with the trend share learned on the years before those (${span}).`
            : fam === "quake" ? `The chance of a quake of 6 or more in or near each country, for each of the last ten years' months, from a model fitted only on the years before (${span}). Countries with none since 1900 are left out.`
            : fam === "crisis" ? `The chance CrisisWatch rates each listed country Deteriorated the month after, for each of the last four years' months, from a model fitted only on the years before (${span}).`
            : fam === "crop" ? `The kept weeks of crop health (about a year), the later two fifths forecast four weeks ahead from a pull back toward 50 fitted on the earlier weeks (${span}).`
            : fam === "port" ? `Every port with 30 or more calls in a normal week, each week of the last year forecast two weeks ahead from a fade rate fitted on the years before (${span}).`
            : `The model refitted every third month of the last ${t.years} years on the recessions known by then, and its odds of a recession starting within a year (to ${span.split(" to ")[1] ?? ""}).`}
          {!live && at ? ` Worked out ${timeText(at)}.` : ""}
        </p>
        {t.n === 0 ? <p className="muted">Nothing to score yet.</p> : (
          <div className="table-wrap">
            <table className="summary-table">
              <thead>{head}</thead>
              <tbody>
                {t.pooled.map((r) => (
                  <tr key={`${r.h}-${r.group}`}>
                    <td>{hs.length > 1 ? `${ahead(fam, r.h)}, ` : ""}{r.group === "all" ? (fam === "aftershock" ? "all quakes" : fam === "price" ? "this price" : fam === "market" ? "this market" : fam === "port" ? "all ports" : "all countries") : "NZ, Australia, UK, US"}</td>
                    {cells(r)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {fam === "stat" && t.methods && Object.keys(t.methods).length > 1 && (
          <p className="small">Skill of each method on the newer years (against &quot;last value carries on&quot;):{" "}
            {Object.entries(t.methods).sort((a, b) => (b[1] ?? -9) - (a[1] ?? -9)).map(([k, v]) =>
              `${METHOD_NAME[k] ?? k} ${v === null ? "–" : `${v > 0 ? "+" : ""}${Math.round(100 * v)}%`}`).join(" · ")}</p>
        )}
        {odds && t.calibration && (
          <p className="small"><b>Correction from its record:</b> <span className={t.calibration.use ? "tone good" : "muted"}>{t.calibration.why}</span>{" "}
            <Link href="/predictions?tab=record&view=calibration">See &quot;when it said X%&quot;</Link></p>
        )}
        {!odds && t.n > 0 && (
          <p className="caption">
            {fam === "disease" ? "Pooled misses are shown as a share of each country's usual peak, so countries can be added up; country rows are in the measure's own units."
              : fam === "stat" && t.rel_is_share ? "Pooled misses are shown as a share of the figure, so countries of different sizes can be added up."
              : "Misses are in the figure's own units."}
          </p>
        )}
      </section>
      {t.countries.length > 0 && (
        <section className="card">
          <h3>By country{!odds && t.unit && t.unit !== "chance" ? ` (misses in ${t.unit === "%" ? "percentage points" : t.unit})` : ""}</h3>
          <div className="controls">
            {hs.length > 1 && (
              <div className="seg" role="group" aria-label="How far ahead">
                {hs.map((x) => <button key={x} className={x === cH ? "on" : ""} onClick={() => setH(x)}>{ahead(fam, x)}</button>)}
              </div>
            )}
            <input type="search" placeholder="Filter countries" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter countries" />
          </div>
          <div className="table-wrap" style={{ maxHeight: 520, overflowY: "auto" }}>
            <table className="summary-table">
              <thead>{head}</thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.e} className={r.e === entity ? "selected" : ""}>
                    <td>{r.name}</td>{cells(r)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}

const METHOD_NAME: Record<string, string> = { naive: "no change (the last figure carries on)", mean: "back toward its usual level",
  drift: "the recent average change carries on", trend: "a straight-line trend", damped: "a trend that fades",
  team: "a team of the three best methods (their average)", auto: "each country's own best method" };

const FAMILY_NAME: Record<string, string> = { disease: "Flu and RSV", stat: "Yearly figures", nowcast: "Nowcasts", recession: "Recession odds",
  fighting: "Fighting", fighting_start: "Fighting starts", protest_wave: "Protest waves", currency_crash: "Currency crashes", coup: "Coups", aftershock: "Aftershocks", fires: "Fires", price: "Prices", monthly: "Monthly figures",
  policy: "Central banks", market: "Market ranges", storage: "Gas storage", weekly: "Other diseases", quake: "Big quakes",
  crisis: "CrisisWatch", crop: "Crop health", port: "Port traffic", downturn: "Shrinking economies", nzcast: "NZ visitors and trade", team: "Team calls" };

function LiveView({ res, entity }: { res: LiveScores; entity: string }) {
  const list = useMemo(() => Object.entries(res?.families ?? {}).flatMap(([f, ms]) => Object.entries(ms).map(([m, t]) => ({ f, m, t }))), [res]);
  const [pick, setPick] = useState(0);
  if (!res) return <p className="muted">No record yet.</p>;
  const cur = list[Math.min(pick, list.length - 1)];
  return (
    <>
      <section className="card">
        <p className="small ink-2" style={{ margin: 0 }}>
          {res.saved ? `${res.saved.toLocaleString()} forecasts saved${res.first ? ` since ${dayText(res.first.slice(0, 10))}` : ""}` : "No forecasts saved yet"}
          {res.keeping ? `; ${res.added.toLocaleString()} new after the latest refresh.` : ". Saving is off in Settings > Forecasts."}{" "}
          Only the first forecast made from each set of figures is kept, so a refresh that brings nothing new adds nothing.
          Weekly flu and RSV, fires and aftershocks are scored within days or weeks; fighting and prices within months; yearly figures, nowcasts, recession and coup odds take months to years.
        </p>
      </section>
      {cur && (
        <>
          <div className="controls">
            <select value={pick} onChange={(e) => setPick(Number(e.target.value))} aria-label="Forecast">
              {list.map((x, i) => <option key={`${x.f}-${x.m}`} value={i}>{FAMILY_NAME[x.f] ?? x.f}: {x.t.label ?? x.m}{x.t.n ? ` (${x.t.n} scored)` : ""}</option>)}
            </select>
          </div>
          <Scores fam={cur.f} t={{ ...cur.t, label: cur.t.label ?? `${FAMILY_NAME[cur.f]}: ${cur.m}` }} entity={entity} live />
        </>
      )}
    </>
  );
}
