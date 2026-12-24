"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import Beside from "@/components/Beside";
import AskButton from "@/components/AskButton";
import CardAsk from "@/components/CardAsk";
import CountryChoice from "@/components/CountryChoice";
import EChart from "@/components/EChart";
import Fold from "@/components/Fold";
import Flag from "@/components/Flag";
import Grid, { Guarded } from "@/components/Grid";
import ResearchNote from "@/components/ResearchNote";
import Tabs from "@/components/Tabs";
import WorldMap from "@/components/WorldMapLazy";
import { openAsk } from "@/lib/ai";
import {
  type Causes, causesOption, FORECAST_MEASURES, type ForecastMap, type ForecastView, type Compare, compareOption, diseaseApi, type Notifiable, notifiableOption, sparkPoints, fmt, heatOption, KEY, KEY_NAMES, LEVEL_TONE, type Long, longOption, type Measure, type Measures,
  type Now, type OutbreakGroup, type Seasons, seasonOption, trendWord, weekLabel,
} from "@/lib/disease";
import { entityColors } from "@/lib/look";
import { dayText, plainText } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { useRows } from "@/lib/rows";
import { useSettings } from "@/lib/settings";
import { useView } from "@/lib/tab";
import { DISEASE_VIEWS, viewLabel } from "@/lib/views";

// Flu, COVID, RSV, measles and other infections: how much there is now against the usual for the
// time of year, this season against past ones, the key countries side by side, a century of yearly
// cases, and outbreak news.
type Tab = "now" | "seasons" | "compare" | "long" | "causes" | "outbreaks";
const INTRO: Record<Tab, string> = {
  now: "The latest week in each country against what is usual for that week of the year (the average of the same weeks in 2015-2019, or of earlier years leaving out 2020 and 2021 where 2015-2019 is missing).",
  seasons: "This season against earlier ones, week by week. Southern countries' seasons run January to December; northern ones July to June, so a winter is not split in two. The shaded band is the normal range of 2015-2019.",
  compare: "New Zealand, Australia, the United Kingdom and the United States on one scale over the same years.",
  long: "Yearly cases reported to WHO, per million people, back as far as the records go. Pandemic years are shaded. Below, every notifiable disease in New Zealand since 2006.",
  causes: "What people die of: deaths per 100,000 people from each broad group of causes, age-standardised so countries with older people can be compared, from death certificates reported to the WHO Mortality Database.",
  outbreaks: "Unusual outbreaks WHO has reported, the one reported last first. Press one for its latest news and every report.",
};

function DiseaseView() {
  const router = useRouter();
  const params = useSearchParams();
  const [tab, setTab] = useView<Tab>(DISEASE_VIEWS);
  const [measure, setMeasure] = useState(params.get("measure") ?? "flu_pct_positive");
  const [country, setCountry] = useState(params.get("country") ?? "NZL");
  const [meta, setMeta] = useState<Measures | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const go = (t: Tab, m = measure, c = country) => {
    setTab(t); setMeasure(m); setCountry(c);
    router[t === tab ? "replace" : "push"](`/disease?tab=${t}&measure=${m}&country=${c}`, { scroll: false }); // a new tab can be stepped back from
  };
  useEffect(() => { logHistory({ kind: "page", title: "Disease", url: "/disease", detail: "page" }); }, []);
  useEffect(() => { diseaseApi.measures().then(setMeta).catch((e) => setErr(String(e.message || e))); }, []);
  const m = meta?.measures.find((x) => x.id === measure) ?? null;
  const weekly = tab === "now" || tab === "seasons" || tab === "compare";
  return (
    <Grid className="sector-page">
      <div className="title-row"><h1>Disease</h1>
        <AskButton title={`Disease: ${viewLabel(DISEASE_VIEWS, tab)}`} parts={async () => {
          const n = await diseaseApi.now(measure);
          return [{ key: "description", kind: "description", label: "What this page shows", text: INTRO[tab] },
            { key: "data", kind: "data", label: `${n.measure?.label ?? measure}, latest week`,
              text: n.rows.map((r) => `${r.name}: ${fmt(r.value, n.measure)} (usual ${fmt(r.usual, n.measure)}, ${n.levels?.[r.level] ?? r.level}) week of ${dayText(r.week)}`).join("\n") }];
        }} />
        <span className="spacer" /><Link href="/settings#disease" className="small muted">Settings</Link></div>
      <Tabs page={DISEASE_VIEWS} tab={tab} onPick={(t) => go(t as Tab)} />
      <p className="ink-2" style={{ marginTop: 0, maxWidth: 860 }}>{INTRO[tab]}</p>
      {err && <p className="error">{err}</p>}
      {weekly && meta && <MeasurePick meta={meta} value={measure} onChange={(x) => go(tab, x)} />}
      {meta && !meta.measures.some((x) => x.places) && (
        <p className="card">Nothing loaded yet. Run <code>.\refresh.bat</code> (Settings &gt; Disease on). WHO FluNet, New Zealand wastewater, UKHSA, the US CDC,
          ECDC, Our World in Data, WHO yearly counts, OpenDengue and WHO outbreak news all come in on their own; weekly deaths from the Human Mortality
          Database need a free login, so save its STMF file into <code>var\manual\hmd_stmf</code>.</p>
      )}
      {tab === "now" && <NowTab measure={measure} m={m} onCountry={(c) => go("seasons", measure, c)} />}
      {tab === "seasons" && <SeasonsTab measure={measure} country={country} onCountry={(c) => go("seasons", measure, c)} />}
      {tab === "compare" && <CompareTab measure={measure} />}
      {tab === "long" && <><LongTab /><NotifiableCard /></>}
      {tab === "causes" && <CausesTab country={country} onCountry={(c) => go("causes", measure, c)} />}
      {tab === "outbreaks" && <OutbreaksTab />}
    </Grid>
  );
}

function MeasurePick({ meta, value, onChange }: { meta: Measures; value: string; onChange: (id: string) => void }) {
  const names = new Map(meta.diseases.map((d) => [d.key, d.name]));
  const groups = new Map<string, Measure[]>();
  for (const x of meta.measures) {
    if (!x.places && x.id !== value) continue;
    groups.set(x.disease, [...(groups.get(x.disease) ?? []), x]);
  }
  return (
    <div className="chips-row small">
      <label>Measure <select value={value} onChange={(e) => onChange(e.target.value)}>
        {[...groups].map(([d, ms]) => (
          <optgroup key={d} label={names.get(d) ?? d}>
            {ms.map((x) => <option key={x.id} value={x.id}>{x.label}{x.places ? ` (${x.places} places)` : " (none loaded)"}</option>)}
          </optgroup>
        ))}
      </select></label>
      {(() => { const x = meta.measures.find((y) => y.id === value); return x ? <span className="muted">{x.unit}. {x.sources}</span> : null; })()}
    </div>
  );
}

function LevelPill({ level, words }: { level: Now["rows"][number]["level"]; words?: Record<string, string> }) {
  return <span className="pill small" style={{ color: `var(${LEVEL_TONE[level]})`, borderColor: `var(${LEVEL_TONE[level]})` }}>{words?.[level] ?? level.replace("_", " ")}</span>;
}

function NowTab({ measure, m, onCountry }: { measure: string; m: Measure | null; onCountry: (c: string) => void }) {
  const [d, setD] = useState<Now | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const settings = useSettings();
  const canForecast = FORECAST_MEASURES.includes(measure);
  const [mode, setMode] = useState<"now" | "forecast" | null>(null);
  const showFc = canForecast && (mode ?? (settings.disease_forecast ? "forecast" : "now")) === "forecast";
  const [fm, setFm] = useState<ForecastMap | null>(null);
  useEffect(() => {
    let live = true;
    setFm(null);
    if (showFc) diseaseApi.forecastMap(measure).then((x) => live && setFm(x)).catch(() => live && setFm({ measure: {} as Measure, rows: [] }));
    return () => { live = false; };
  }, [measure, showFc]);
  useEffect(() => {
    let live = true;
    setD(null);
    diseaseApi.now(measure).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [measure]);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  if (!d.rows.length) return <p className="muted">No weeks loaded for this measure yet.</p>;
  const countries = d.rows.filter((r) => /^[A-Z]{3}$/.test(r.entity));
  const values = countries.map((r) => ({ entity_id: r.entity, value: r.ratio !== null ? r.ratio * 100 : r.value, status: "E" }));
  const byRatio = countries.some((r) => r.ratio !== null);
  const rows = d.rows.filter((r) => !filter || r.name.toLowerCase().includes(filter.toLowerCase()));
  const none = showFc && !!fm && !fm.rows.length;
  const levels = "Level: under 67% of usual is low, 67 to 150% usual, 150 to 300% high, over 300% well above usual. A place needs at least three earlier years to have a usual.";
  const finder = (
    <div className="chips-row small">
      <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Find a place" aria-label="Find a place" />
      <CardAsk onAsk={() => openAsk({ title: `${d.measure.label} now`, parts: [{ key: "data", kind: "data", label: "Latest week",
        text: d.rows.map((r) => `${r.name}: ${fmt(r.value, m ?? d.measure)}, usual ${fmt(r.usual, m ?? d.measure)}, ${r.trend ?? ""}`).join("\n") }] })} />
    </div>);
  const places = (
    <table className="small click-rows fits">
      <thead><tr><th>Place</th><th className="num">Value</th><th className="num">Against usual</th><th>Level</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.entity} style={{ fontWeight: KEY.includes(r.entity) ? 600 : undefined }} onClick={() => onCountry(r.entity)}
          title={`Week of ${weekLabel(r.week)}${r.trend ? `, ${trendWord(r.trend)}` : ""}${r.usual !== null ? `; usual ${fmt(r.usual, d.measure)}` : ""}`}>
          <td><button className="link"><Flag id={r.entity} />{r.name}</button> <span className="muted">{trendWord(r.trend)}</span></td>
          <td className="num">{fmt(r.value, d.measure)}</td>
          <td className="num">{r.ratio !== null ? `${Math.round(r.ratio * 100)}%` : "–"}</td>
          <td><LevelPill level={r.level} words={d.levels} /></td>
        </tr>))}</tbody>
    </table>);
  return (
    <>
      {canForecast && (
        <div className="chips-row small">
          <span className="seg">
            <button className={!showFc ? "on" : ""} onClick={() => setMode("now")}>Latest week</button>
            <button className={showFc ? "on" : ""} onClick={() => setMode("forecast")}>Forecast peak</button>
          </span>
          {showFc && fm?.signals && <span className="muted">Latest southern season {fm.signals.southern?.ratio ? `${Math.round(fm.signals.southern.ratio * 100)}%` : "–"} of
            usual, northern {fm.signals.northern?.ratio ? `${Math.round(fm.signals.northern.ratio * 100)}%` : "–"}</span>}
        </div>
      )}
      {showFc && !none && (
        <Beside name="Forecast peaks" head={<h3 style={{ margin: 0 }}>Forecast peak in each place</h3>} list={!fm ? null :
          <table className="small click-rows fits">
            <thead><tr><th>Place</th><th className="num">Peak</th><th>Around</th><th className="num">Of usual</th></tr></thead>
            <tbody>{fm.rows.map((r) => (
              <tr key={r.entity} style={{ fontWeight: KEY.includes(r.entity) ? 600 : undefined }} onClick={() => onCountry(r.entity)} title={`${r.season} season${r.weeks_seen ? "" : ", not started"}; likely ${fmt(r.peak_lo, m ?? d.measure)} to ${fmt(r.peak_hi, m ?? d.measure)}`}>
                <td><button className="link"><Flag id={r.entity} />{r.name}</button></td>
                <td className="num">{r.peak_passed ? <span className="muted">passed</span> : fmt(r.peak, m ?? d.measure)}</td>
                <td className="muted">{weekLabel(r.peak_week)}</td>
                <td className="num" style={{ color: r.vs_normal >= 1.3 ? "var(--bad)" : r.vs_normal <= 0.77 ? "var(--good)" : undefined }}>{Math.round(r.vs_normal * 100)}%</td>
              </tr>))}</tbody>
          </table>}>
        <div className="card">
          <h3>Forecast peak of each country&apos;s season under way (or next), as % of its usual peak</h3>
          {!fm ? <p className="muted beside-wait">Working out forecasts…</p> : (
            <>
              <div className="map-box beside-map" style={{ height: 520 }}>
                <WorldMap fill values={fm.rows.filter((r) => /^[A-Z]{3}$/.test(r.entity)).map((r) => ({ entity_id: r.entity, value: Math.round(r.vs_normal * 100), status: "P" }))}
                  unit="% of usual peak" decimals={0} diverging={false} onPick={onCountry} />
              </div>
              <p className="caption">Each forecast scales the country&apos;s past seasons by how big the latest season was in the other hemisphere (at half
                strength) and fits them to the weeks seen so far. Press a country for its forecast chart and how well past forecasts did.</p>
            </>
          )}
        </div>
        </Beside>
      )}
      {none && <p className="small muted">No forecasts yet: each needs three or more earlier seasons. The latest week is shown instead.</p>}
      {showFc && !none ? null : countries.length > 1 ? (
        <Beside name="Places" head={<><h3 style={{ margin: 0 }}>Latest week in each place</h3>{finder}</>} list={places}>
        <div className="card">
          <h3>{byRatio ? "Latest week as % of the usual for the time of year" : `Latest week: ${d.measure.label}`}</h3>
          <div className="map-box beside-map" style={{ height: 520 }}>
            <WorldMap fill values={values.filter((v) => byRatio ? countries.find((c) => c.entity === v.entity_id)?.ratio !== null : true)}
              unit={byRatio ? "% of usual" : d.measure.unit} decimals={0} diverging={false} onPick={onCountry} />
          </div>
          <p className="caption">Press a country to see its seasons. Places whose latest week is more than 8 weeks behind the newest are left off. {levels}</p>
        </div>
        </Beside>
      ) : (
        <div className="card"><div className="card-head"><h3>{d.measure.label}, latest week in each place</h3></div>{finder}{places}<p className="caption">{levels}</p></div>
      )}
    </>
  );
}

function SeasonsTab({ measure, country, onCountry }: { measure: string; country: string; onCountry: (c: string) => void }) {
  const [v, setV] = useState<Seasons | null>(null);
  const [heat, setHeat] = useState<Seasons | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const settings = useSettings();
  const canForecast = FORECAST_MEASURES.includes(measure);
  const [showFc, setShowFc] = useState<boolean | null>(null);
  const fcOn = canForecast && (showFc ?? settings.disease_forecast);
  const [fc, setFc] = useState<ForecastView | null>(null);
  useEffect(() => {
    let live = true;
    setFc(null);
    if (fcOn) diseaseApi.forecast(country, measure).then((x) => live && setFc(x)).catch(() => live && setFc(null));
    return () => { live = false; };
  }, [country, measure, fcOn]);
  useEffect(() => {
    let live = true;
    setV(null); setHeat(null); setErr(null);
    diseaseApi.seasons(country, measure).then((x) => live && setV(x)).catch((e) => live && setErr(String(e.message || e)));
    diseaseApi.heat(country, measure).then((x) => live && setHeat(x)).catch(() => live && setHeat(null));
    return () => { live = false; };
  }, [country, measure]);
  const color = entityColors([country])[0] ?? "var(--accent)";
  const h = v?.headline;
  return (
    <>
      <div className="chips-row small">
        {KEY.map((k) => <button key={k} className={`chip${k === country ? " on" : ""}`} aria-pressed={k === country} onClick={() => onCountry(k)}><Flag id={k} />{KEY_NAMES[k]}</button>)}
        <CountryChoice value={country} onChange={onCountry} label="Another country" />
      </div>
      {err && <p className="error">{err}</p>}
      {!v && !err && <p className="muted">Loading…</p>}
      {v && !v.seasons.length && <p className="muted">{v.note ?? "No weeks loaded for this country and measure."}</p>}
      {v && v.seasons.length > 0 && (
        <>
          {h && (
            <div className="card">
              <h2 style={{ margin: 0 }}>{h.rank === 1 ? `The ${h.season} season is the highest since ${h.since ?? "records began"}` :
                `The ${h.season} season peaked at ${fmt(h.peak, v.measure)}, #${h.rank} of ${h.of} seasons`}</h2>
              <p className="ink-2" style={{ margin: "4px 0 0" }}>
                Peak {fmt(h.peak, v.measure)} in the week of {weekLabel(h.peak_week)}. Latest week ({weekLabel(h.latest_week)}) {fmt(h.latest, v.measure)}
                {h.usual !== null ? `, against a usual ${fmt(h.usual, v.measure)} for the time of year` : ""}.
              </p>
            </div>
          )}
          <div className="card">
            <div className="card-head"><h3>{v.measure.label}, each season week by week</h3>
              <label className="small"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> All past seasons</label>
              {canForecast && <label className="small"><input type="checkbox" checked={fcOn} onChange={(e) => setShowFc(e.target.checked)} /> Forecast</label>}
              <CardAsk onAsk={() => openAsk({ title: `${v.measure.label} seasons, ${country}`, entity: country, parts: [{ key: "data", kind: "data", label: "Season peaks",
                text: v.seasons.map((s) => `${s.label}: peak ${fmt(s.peak, v.measure)}`).join("\n") }] })} /></div>
            <EChart option={() => seasonOption(v, color, all, fcOn ? fc?.forecast : null)} height={380} label={`${v.measure.label} by season`} />
            <p className="caption">{v.season_note ?? ""} {v.sources?.length ? `Source: ${v.sources.join(", ")}.` : ""}</p>
          </div>
          {fcOn && fc && <ForecastCard f={fc} country={country} />}
          {heat && heat.seasons.length > 1 && (
            <div className="card">
              <h3>Every season at a glance</h3>
              <EChart option={() => heatOption(heat)} height={Math.max(220, 26 * heat.seasons.length + 80)} label="Seasons heat strip" />
              <p className="caption">Darker means more. Hover a week to see the main flu strain that week, where WHO FluNet has strain counts.</p>
            </div>
          )}
        </>
      )}
    </>
  );
}

function ForecastCard({ f, country }: { f: ForecastView; country: string }) {
  const x = f.forecast;
  if (!x) return <div className="card"><h3>Forecast</h3><p className="muted small">{f.note}</p></div>;
  const m = f.measure;
  const sig = f.signal;
  const sk = f.skill;
  const pct = (r: number) => `${Math.round(r * 100)}%`;
  return (
    <div className="card">
      <div className="card-head"><h3>{x.label} season forecast <ResearchNote at="forecast.disease.model" /></h3>
        <CardAsk onAsk={() => openAsk({ title: `${m.label} forecast, ${country}`, entity: country, parts: [{ key: "data", kind: "data", label: "Forecast",
          text: [`Season ${x.label}: peak ${fmt(x.peak, m)} (likely ${fmt(x.peak_lo, m)} to ${fmt(x.peak_hi, m)}) around ${x.peak_week}; usual peak ${fmt(x.normal_peak, m)}.`,
            sig ? `Other (${sig.hemisphere}) hemisphere's latest season: ${sig.ratio !== null ? pct(sig.ratio) : "unknown"} of usual.` : "",
            sk?.of ? `Past forecasts missed the peak by ${pct(sk.miss ?? 0)} typically (own seasons only: ${pct(sk.plain_miss ?? 0)}).` : ""].join("\n") }] })} /></div>
      <p style={{ margin: "0 0 6px" }}>
        {x.peak_passed ? <>The peak looks to have passed. </> : <>Peak expected around <b>{weekLabel(x.peak_week)}</b> at <b>{fmt(x.peak, m)}</b>{" "}
          (likely {fmt(x.peak_lo, m)} to {fmt(x.peak_hi, m)}), </>}
        {!x.peak_passed && <span style={{ color: x.vs_normal >= 1.3 ? "var(--bad)" : x.vs_normal <= 0.77 ? "var(--good)" : undefined }}>{pct(x.vs_normal)} of the usual peak</span>}
        {!x.peak_passed && "."} {x.weeks_seen ? `${x.weeks_seen} weeks of this season seen so far.` : "The season has not started yet."}
      </p>
      {sig && (
        <p className="small" style={{ margin: "0 0 6px" }}>
          <b>Other hemisphere:</b> the latest {sig.hemisphere} season was {sig.ratio !== null ? <b>{pct(sig.ratio)} of usual</b> : "not known"}
          {sig.countries.length ? <> (median of {sig.countries.length}: {sig.countries.slice(0, 6).map((c) => `${c.name} ${c.season} ${pct(c.ratio)}`).join(", ")}
            {sig.countries.length > 6 ? "…" : ""})</> : null}.
          {x.signal_used !== null ? ` Used at half strength, so the forecast starts at ${pct(x.signal_used)} of usual` : " Not used"}
          {x.fit_weight ? `, then fitted to the weeks seen (${pct(x.fit_weight)} weight)` : ""}.
        </p>
      )}
      {sk && sk.of ? (
        <details className="small">
          <summary>How good it has been: the peak forecast before each season missed by {pct(sk.miss ?? 0)} typically, against {pct(sk.plain_miss ?? 0)}{" "}
            for expecting the usual peak; {sk.inside} of {sk.of} peaks fell in the range.</summary>
          <table className="small"><thead><tr><th>Season</th><th style={{ textAlign: "right" }}>Forecast</th><th style={{ textAlign: "right" }}>Range</th>
            <th style={{ textAlign: "right" }}>Usual-peak guess</th><th style={{ textAlign: "right" }}>Actual peak</th></tr></thead>
            <tbody>{sk.rows.map((r) => <tr key={r.season}><td>{r.season}</td><td style={{ textAlign: "right" }}>{fmt(r.forecast, m)}</td>
              <td style={{ textAlign: "right" }} className="muted">{fmt(r.lo, m)}-{fmt(r.hi, m)}</td><td style={{ textAlign: "right" }} className="muted">{fmt(r.plain, m)}</td>
              <td style={{ textAlign: "right" }}><b>{fmt(r.actual, m)}</b></td></tr>)}</tbody></table>
        </details>
      ) : null}
      <p className="caption">Built from {x.from_seasons.length} earlier seasons ({x.from_seasons[0]} to {x.from_seasons[x.from_seasons.length - 1]}), each scaled to the usual peak
        and the other hemisphere&apos;s signal, and slid and fitted to the weeks seen; the dashed line is their weighted middle, the shading the middle 80%.
        A new strain can make any season break the pattern.{" "}
        <Link href={`/predictions?tab=record&model=disease&e=${country}`}>Week-by-week scores over the last few years, against plain guesses</Link>.</p>
    </div>
  );
}

function CompareTab({ measure }: { measure: string }) {
  const [years, setYears] = useState(5);
  const [ids, setIds] = useState<string[]>(KEY);
  const [c, setC] = useState<Compare | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [more, setMore] = useState("");
  useEffect(() => {
    let live = true;
    setC(null);
    diseaseApi.compare(measure, ids, years).then((x) => live && setC(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [measure, ids.join(","), years]); // eslint-disable-line react-hooks/exhaustive-deps
  const missing = c ? ids.filter((i) => !c.series.some((s) => s.entity === i)) : [];
  return (
    <>
      <div className="chips-row small">
        <span className="seg">{[2, 5, 10, 20].map((y) => <button key={y} className={years === y ? "on" : ""} onClick={() => setYears(y)}>{y} years</button>)}</span>
        {ids.map((i) => <span key={i} className="chip"><Flag id={i} />{KEY_NAMES[i] ?? i}
          {ids.length > 1 && <button aria-label={`Remove ${i}`} onClick={() => setIds(ids.filter((x) => x !== i))}>×</button>}</span>)}
        <CountryChoice value={more} onChange={(x) => { setMore(""); if (x && !ids.includes(x)) setIds([...ids, x]); }} label="Add a country" />
      </div>
      {err && <p className="error">{err}</p>}
      {!c && !err && <p className="muted">Loading…</p>}
      {c && (
        <div className="card">
          <div className="card-head"><h3>{c.measure?.label ?? measure}</h3>
            <CardAsk onAsk={() => openAsk({ title: `${c.measure?.label ?? measure}: key countries`, parts: [{ key: "data", kind: "data", label: "Weekly values",
              text: c.series.map((s) => `${s.name}: ${s.points.slice(-12).map((p) => `${p[0]} ${fmt(p[1], c.measure)}`).join("; ")}`).join("\n") }] })} /></div>
          {c.series.length ? <EChart option={() => compareOption(c, ids)} height={400} label="Countries compared" /> : <p className="muted">No weeks loaded for these countries.</p>}
          {missing.length > 0 && <p className="caption">No {c.measure?.label.toLowerCase() ?? "data"} for {missing.map((i) => KEY_NAMES[i] ?? i).join(", ")}.
            Countries measure differently (lab tests, hospital admissions, GP visits), so some measures exist for only one or two.</p>}
        </div>
      )}
    </>
  );
}

function LongTab() {
  const [indicator, setIndicator] = useState("measles_cases");
  const [ids, setIds] = useState<string[]>(KEY);
  const [log, setLog] = useState(true);
  const [l, setL] = useState<Long | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [more, setMore] = useState("");
  useEffect(() => {
    let live = true;
    setL(null);
    diseaseApi.long(indicator, ids).then((x) => live && setL(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [indicator, ids.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  const choices = useMemo(() => l?.choices ?? [], [l]);
  return (
    <>
      <div className="chips-row small">
        <label>Disease <select value={indicator} onChange={(e) => setIndicator(e.target.value)}>
          {(choices.length ? choices : [{ id: indicator, label: indicator }]).map((y) => <option key={y.id} value={y.id}>{y.label}</option>)}
        </select></label>
        <label><input type="checkbox" checked={log} onChange={(e) => setLog(e.target.checked)} /> Log scale</label>
        {ids.map((i) => <span key={i} className="chip"><Flag id={i} />{KEY_NAMES[i] ?? i}
          {ids.length > 1 && <button aria-label={`Remove ${i}`} onClick={() => setIds(ids.filter((x) => x !== i))}>×</button>}</span>)}
        <CountryChoice value={more} onChange={(x) => { setMore(""); if (x && !ids.includes(x)) setIds([...ids, x]); }} label="Add a country" />
      </div>
      {err && <p className="error">{err}</p>}
      {!l && !err && <p className="muted">Loading…</p>}
      {l && (
        <div className="card">
          <div className="card-head"><h3>{l.indicator.label}{l.unit ? `, ${l.unit}` : ""}</h3>
            <CardAsk onAsk={() => openAsk({ title: `${l.indicator.label} over the years`, parts: [{ key: "data", kind: "data", label: "Yearly",
              text: l.series.map((s) => `${s.name}: ${s.points.map((p) => `${p[0]} ${Math.round(p[1] * 10) / 10}`).join("; ")}`).join("\n") }] })} /></div>
          {l.series.length ? <EChart option={() => longOption(l, ids, log)} height={400} label="Yearly cases" /> : <p className="muted">No yearly figures loaded.</p>}
          <p className="caption">{l.indicator.sources}. Counts are cases reported, so a jump can also mean better reporting.</p>
        </div>
      )}
    </>
  );
}

function NotifiableCard() {
  const [d, setD] = useState<Notifiable | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [all, setAll] = useState(false);
  useEffect(() => { diseaseApi.notifiable().then(setD).catch(() => setD(null)); }, []);
  if (!d || !d.diseases.length) return null;
  const sel = d.diseases.find((x) => x.key === pick) ?? d.diseases[0];
  const list = d.diseases.filter((x) => !filter || x.name.toLowerCase().includes(filter.toLowerCase()));
  const shown = all || filter ? list : list.slice(0, 20);
  const nz = entityColors(["NZL"])[0] ?? "var(--accent)";
  return (
    <div className="card">
      <div className="card-head"><h3>New Zealand&apos;s notifiable diseases, {d.year}</h3>
        <input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter diseases" aria-label="Filter diseases" />
        <CardAsk onAsk={() => openAsk({ title: `New Zealand notifiable diseases ${d.year}`, entity: "NZL", parts: [{ key: "data", kind: "data", label: "Cases by disease",
          text: d.diseases.map((x) => `${x.name}: ${x.latest} cases in ${x.year} (usual ${x.usual !== null ? Math.round(x.usual) : "–"})`).join("\n") }] })} /></div>
      <div className="cards-2">
        <div style={{ overflowX: "auto" }}>
          <table className="small">
            <thead><tr><th>Disease</th><th style={{ textAlign: "right" }}>Cases</th><th style={{ textAlign: "right" }}>Per 100,000</th>
              <th style={{ textAlign: "right" }}>Against 5 years before</th><th /></tr></thead>
            <tbody>{shown.map((x) => (
              <tr key={x.key} style={{ fontWeight: x.key === sel.key ? 700 : undefined }}>
                <td><button className="link" onClick={() => setPick(x.key)}>{x.name}</button></td>
                <td style={{ textAlign: "right" }}>{Math.round(x.latest).toLocaleString()}</td>
                <td style={{ textAlign: "right" }} className="muted">{x.latest_rate !== null ? x.latest_rate.toFixed(1) : "–"}</td>
                <td style={{ textAlign: "right", color: x.ratio !== null && x.ratio >= 1.5 ? "var(--bad)" : x.ratio !== null && x.ratio <= 0.67 ? "var(--good)" : undefined }}>
                  {x.ratio !== null ? `${Math.round(x.ratio * 100)}%` : "–"}</td>
                <td><svg width="80" height="18" aria-hidden><path d={sparkPoints(x.cases.map((p) => [String(p[0]), p[1]]), 80, 18)} fill="none" stroke={nz} strokeWidth="1.2" /></svg></td>
              </tr>
            ))}</tbody>
          </table>
          {!filter && list.length > 20 && <button className="link small" onClick={() => setAll(!all)}>{all ? "Show the top 20" : `Show all ${list.length}`}</button>}
        </div>
        <div>
          <h4 style={{ margin: "0 0 4px" }}>{sel.name}: cases a year</h4>
          <EChart option={() => notifiableOption(sel.name, sel.cases, nz)} height={300} label={`${sel.name} cases in New Zealand`} />
        </div>
      </div>
      <p className="caption">Cases notified to public health services in the year, from PHF Science&apos;s Notifiable Diseases Intelligence Dashboard
        (EpiSurv). &quot;Against 5 years before&quot; compares with the average of the five years before, leaving out 2020 and 2021.
        PHF Science leaves out rates worked out from very few cases.</p>
    </div>
  );
}

function CausesTab({ country, onCountry }: { country: string; onCountry: (c: string) => void }) {
  const [ids, setIds] = useState<string[]>(KEY.includes(country) ? KEY : [...KEY, country]);
  const [c, setC] = useState<Causes | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [cause, setCause] = useState("");
  const [more, setMore] = useState("");
  useEffect(() => {
    let live = true;
    diseaseApi.causes(ids).then((x) => live && setC(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [ids.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps
  if (err) return <p className="error">{err}</p>;
  if (!c) return <p className="muted">Loading…</p>;
  if (!c.causes.length) return <p className="muted">No causes of death loaded yet; they come with <code>.\refresh.bat</code> (Our World in Data charts).</p>;
  const pickCause = cause || c.causes[0].id;
  const one = c.series.find((s) => s.entity === country);
  const latest = one ? c.causes.map((k) => ({ k, p: one.causes[k.id]?.[one.causes[k.id].length - 1] })).filter((x) => x.p) : [];
  return (
    <Guarded>
      <div className="chips-row small">
        {ids.map((k) => <button key={k} className={`chip${k === country ? " on" : ""}`} aria-pressed={k === country} onClick={() => onCountry(k)}><Flag id={k} />{KEY_NAMES[k] ?? c.series.find((s) => s.entity === k)?.name ?? k}</button>)}
        <CountryChoice value={more} onChange={(x) => { setMore(""); if (x && !ids.includes(x)) setIds([...ids, x].slice(-8)); onCountry(x); }} label="Another country" />
      </div>
      <div className="card">
        <div className="card-head"><h3>{one?.name ?? country}: deaths per 100,000 by cause</h3>
          <CardAsk onAsk={() => openAsk({ title: `Causes of death: ${one?.name ?? country}`, entity: country, parts: [{ key: "data", kind: "data", label: "Latest year",
            text: latest.map((x) => `${x.k.name}: ${x.p![1].toFixed(1)} per 100,000 (${x.p![0]})`).join("\n") }] })} /></div>
        {one && Object.keys(one.causes).length
          ? <EChart option={() => causesOption(c, "country", country, ids)} height={400} label="Deaths by cause" />
          : <p className="muted">The WHO Mortality Database has no figures for this country.</p>}
        {latest.length > 0 && <p className="caption">Latest year {Math.max(...latest.map((x) => x.p![0]))}. {c.source}.</p>}
      </div>
      <div className="card">
        <div className="card-head"><h3>One cause across countries</h3>
          <select value={pickCause} onChange={(e) => setCause(e.target.value)} aria-label="Cause">{c.causes.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}</select></div>
        <EChart option={() => causesOption(c, "cause", pickCause, ids)} height={360} label="One cause across countries" />
        <p className="caption">Countries report causes from death certificates a year or more late, and New Zealand&apos;s figures in the WHO database stop
          in 2018. Changes to how causes are coded (ICD revisions) can make small steps in a line.</p>
      </div>
    </Guarded>
  );
}

function OutbreaksTab() {
  const [items, setItems] = useState<OutbreakGroup[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [keyOnly, setKeyOnly] = useState(false);
  const [find, setFind] = useState("");
  useEffect(() => { diseaseApi.outbreakList().then(setItems).catch((e) => setErr(String(e.message || e))); }, []);
  const shown = useMemo(() => (items ?? []).filter((o) => (!keyOnly || o.places.some((p) => KEY.includes(p.entity)))
    && (!find || plainText(`${o.name} ${o.places.map((p) => p.name).join(" ")}`).includes(plainText(find)))), [items, keyOnly, find]);
  const { rows, more } = useRows(shown, { step: 40, what: "outbreaks", again: `${keyOnly}|${find}` });
  if (err) return <p className="error">{err}</p>;
  if (!items) return <p className="muted">Loading…</p>;
  return (
    <div className="card">
      <div className="chips-row small">
        <input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a disease or a country" aria-label="Find a disease or a country" style={{ width: 260 }} />
        <button className={`chip${keyOnly ? " on" : ""}`} aria-pressed={keyOnly} onClick={() => setKeyOnly(!keyOnly)}>Only New Zealand, Australia, the UK and the US</button>
      </div>
      {!shown.length ? <p className="muted">{items.length ? "No outbreak matches." : "No outbreak reports loaded yet."}</p> : rows.map((o) => (
        <Fold key={o.key} head={<span><b>{o.name}</b> <span className="ink-2">{o.places.slice(0, 3).map((p) => <span key={p.entity}><Flag id={p.entity} />{p.name} </span>)}{o.places.length > 3 ? `and ${o.places.length - 3} more ` : ""}</span>
          <span className="muted small">{dayText(o.last)}{o.reports.length > 1 ? `, ${o.reports.length} reports since ${dayText(o.first)}` : ""}</span></span>}>
          {o.detail && <p style={{ marginTop: 0 }}>{o.detail}{o.detail.length >= 500 ? "…" : ""}</p>}
          <p className="small">Countries: {o.places.map((p, i) => <span key={p.entity}>{i ? ", " : ""}<Link href={`/entity/${p.entity}#disease`}>{p.name}</Link></span>)}</p>
          <p className="small">WHO&apos;s reports: {o.reports.map((r, i) => <span key={`${r.day}${r.url}`}>{i ? ", " : ""}{r.url ? <a href={r.url} target="_blank" rel="noreferrer" title={r.places.join(", ")}>{dayText(r.day)}</a> : dayText(r.day)}</span>)}</p>
        </Fold>))}
      {more}
      <p className="caption">WHO Disease Outbreak News. Reports on the same disease in the same country within a year are one outbreak. They carry no death counts, so they stay off country charts.</p>
    </div>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><DiseaseView /></Suspense>;
}
