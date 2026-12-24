"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import ChartCard from "@/components/ChartCard";
import DriversCard from "@/components/DriversCard";
import EChart from "@/components/EChart";
import Grid, { Guarded } from "@/components/Grid";
import IndicatorSelect from "@/components/IndicatorSelect";
import PredictDialog from "@/components/PredictDialog";
import { api, type Entity, type Forecast, type ForecastErrors, type Forecaster, type Indicator, type TrackRecord, type WhatIf,
  type WhatIfLevers } from "@/lib/api";
import { cardLinesOption, inputOption, pyramidCompareOption, trackOption, whatifOption, type CardLine } from "@/lib/charts";
import { seriesColor, seriesVar } from "@/lib/colors";
import { formatValue } from "@/lib/format";
import { logHistory } from "@/lib/history";
import { useSettings } from "@/lib/settings";
import AskButton from "@/components/AskButton";
import { alikeApi, type Synthetic } from "@/lib/alike";
import { useTab } from "@/lib/tab";
import ForecastHub from "@/components/ForecastHub";
import ResearchNote from "@/components/ResearchNote";

// Forecasts: the population what-if (move fertility, life expectancy and
// migration away from the UN projection and see the population and its age
// shape change), a statistical forecast of any indicator, and forecasters' track
// records (how far the IMF's, OECD's and World Bank's past forecasts were from
// what happened, and who forecasts best).
const DEFAULTS: WhatIfLevers = { tfr: 0, e0: 0, mig: 1, extra: 0, phase: 10, hold: 0 };
// Ready-made scenarios, after the UN's own variants where there is one.
const PRESETS: { label: string; title: string; levers: WhatIfLevers }[] = [
  { label: "Low fertility", title: "The UN's low variant: half a child fewer per woman, reached within 5 years",
    levers: { ...DEFAULTS, tfr: -0.5, phase: 5 } },
  { label: "High fertility", title: "The UN's high variant: half a child more per woman, reached within 5 years",
    levers: { ...DEFAULTS, tfr: 0.5, phase: 5 } },
  { label: "Fertility stays as today", title: "The UN's constant-fertility idea: births per woman stay at this year's level",
    levers: { ...DEFAULTS, hold: 1 } },
  { label: "No migration", title: "The UN's zero-migration variant: no one moves in or out",
    levers: { ...DEFAULTS, mig: 0 } },
  { label: "Double migration", title: "Twice the UN's migration, in or out", levers: { ...DEFAULTS, mig: 2 } },
  { label: "Longer lives", title: "Five more years of life expectancy, built up over 25 years",
    levers: { ...DEFAULTS, e0: 5, phase: 25 } },
];
const FORECASTERS = [["imf_weo", "IMF"], ["oecd_eo", "OECD"], ["wb_gep", "World Bank"]] as const;
type Tab = "whatif" | "stat" | "track" | "synth";
const MAX_VS = 3; // countries to compare with, besides the main one
const HELD_LABEL: Record<string, string> = {
  tfr: "fertility", e0_male: "men's life expectancy", e0_female: "women's life expectancy", net_migration: "migration",
};

export default function ForecastsPage() {
  return (
    <Suspense fallback={<p className="muted">Loading…</p>}>
      <Forecasts />
    </Suspense>
  );
}

function num(v: string | null, d: number): number {
  const n = v === null ? NaN : Number(v);
  return Number.isFinite(n) ? n : d;
}

function Forecasts() {
  const params = useSearchParams();
  const [tab, setTab] = useTab<Tab>(["whatif", "track", "stat", "synth"], "whatif");
  // Scores moved to Predictions > Track record (December 2026); old links and bookmarks go there.
  useEffect(() => {
    if (params.get("tab") === "scores") window.location.replace(`/predictions?tab=record&e=${encodeURIComponent(params.get("e") ?? "NZL")}`);
  }, [params]);
  const [eventYear, setEventYear] = useState(num(params.get("ey"), 2008));
  const [entity, setEntity] = useState(params.get("e") ?? "NZL");
  const [levers, setLevers] = useState<WhatIfLevers>({
    tfr: num(params.get("tfr"), 0), e0: num(params.get("e0"), 0), mig: num(params.get("mig"), 1),
    extra: num(params.get("extra"), 0), phase: num(params.get("phase"), 10), hold: num(params.get("hold"), 0) ? 1 : 0,
  });
  const [indicator, setIndicator] = useState(params.get("ind") ?? "gdp_growth");
  const [forecaster, setForecaster] = useState(params.get("src") ?? "imf_weo");
  const [countries, setCountries] = useState<Entity[]>([]);
  // Countries to compare with: kept in the address as vs=AUS,GBR.
  const [vs, setVs] = useState<string[]>((params.get("vs") ?? "").split(",").filter((x) => /^[A-Za-z0-9_-]{1,60}$/.test(x)).slice(0, MAX_VS));

  useEffect(() => {
    Promise.all([api.entities("country"), api.entities()]).then(([c, all]) => {
      const groups = all.filter((e) => ["world", "continent"].includes(e.type));
      setCountries([...groups, ...c.sort((a, b) => a.short_name.localeCompare(b.short_name))]);
    }).catch(() => {});
  }, []);

  // The page's state lives in its address, so a what-if can be bookmarked or found in History.
  const query = useMemo(() => {
    const q = new URLSearchParams({ e: entity });
    const others = vs.filter((v) => v !== entity);
    if (others.length) q.set("vs", others.join(","));
    if (tab === "track") {
      q.set("tab", "track");
      q.set("ind", indicator);
      if (forecaster !== "imf_weo") q.set("src", forecaster);
    } else if (tab === "stat") {
      q.set("tab", "stat");
      q.set("ind", indicator);
    } else if (tab === "synth") {
      q.set("tab", "synth");
      q.set("ind", indicator);
      q.set("ey", String(eventYear));
    } else {
      for (const [k, v] of Object.entries(levers)) if (v !== DEFAULTS[k as keyof WhatIfLevers]) q.set(k, String(v));
    }
    return q.toString();
  }, [entity, vs, levers, tab, indicator, forecaster, eventYear]);
  useEffect(() => {
    if (query !== window.location.search.slice(1)) window.history.replaceState(null, "", `?${query}`);
  }, [query]);

  const nameOf = (id: string) => countries.find((c) => c.entity_id === id)?.short_name ?? id;
  const name = nameOf(entity);
  const others = vs.filter((v) => v !== entity).map((id) => ({ id, name: nameOf(id) }));
  useEffect(() => {
    const what = tab === "track" ? "Forecast track record" : tab === "stat" ? "Statistical forecast" : tab === "synth" ? "Synthetic comparison" : "Population what-if";
    const t = setTimeout(() => logHistory({ kind: "page", title: `${what}: ${name}`,
      url: `/forecasts?${query}`, entity, detail: "forecasts" }), 3000);
    return () => clearTimeout(t);
  }, [query, name, entity, tab]);

  return (
    <Grid className="forecasts">
      <ForecastHub />
      <div>
        <h1>Forecasts</h1>
        <p className="ink-2" style={{ marginTop: 0 }}>
          {tab === "whatif"
            ? "Change fertility, life expectancy or migration and see how the population and its ages would differ from the UN projection."
            : tab === "stat" ? "A statistical forecast of any indicator: simple models tried against the past, the best one used, with the ranges it fell inside."
            : tab === "synth" ? "Did an event change a country's path? The mix of other countries that tracked it best before the event shows what might have happened without it."
            : "How far forecasters' past forecasts of growth and inflation were from what happened, and who forecasts best."}
        </p>
      </div>
      <div className="controls">
        <div className="seg" role="tablist">
          <button role="tab" aria-selected={tab === "whatif"} className={tab === "whatif" ? "on" : ""} onClick={() => setTab("whatif")}>Population what-if</button>
          <button role="tab" aria-selected={tab === "stat"} className={tab === "stat" ? "on" : ""}
            onClick={() => setTab("stat")}>Statistical forecast</button>
          <button role="tab" aria-selected={tab === "track"} className={tab === "track" ? "on" : ""}
            onClick={() => { setTab("track"); if (!["gdp_growth", "inflation"].includes(indicator)) setIndicator("gdp_growth"); }}>Track record</button>
          <button role="tab" aria-selected={tab === "synth"} className={tab === "synth" ? "on" : ""}
            onClick={() => setTab("synth")}>Synthetic comparison</button>
          <Link role="tab" aria-selected={false} href={`/predictions?tab=record&e=${entity}`} className="small"
            title="How good the app's own forecasts have been: now on Predictions > Track record">Scores</Link>
        </div>
        <select value={entity} onChange={(e) => setEntity(e.target.value)} aria-label="Country">
          {!countries.some((c) => c.entity_id === entity) && <option value={entity}>{entity}</option>}
          {countries.map((c) => <option key={c.entity_id} value={c.entity_id}>{c.short_name}</option>)}
        </select>
        <Link className="small" href={`/entity/${entity}`}>Profile</Link>
        <span className="vs-picker small" role="group" aria-label="Compare with">
          <span className="muted">Compare with</span>
          {others.map((o, i) => (
            <span key={o.id} className="chip vs-chip" style={{ borderColor: seriesVar(i + 1) }}>
              <i className="swatch" style={{ background: seriesVar(i + 1) }} />{o.name}
              <button className="x" aria-label={`Stop comparing with ${o.name}`} onClick={() => setVs(vs.filter((v) => v !== o.id))}>×</button>
            </span>
          ))}
          {others.length < MAX_VS && (
            <select value="" onChange={(e) => e.target.value && setVs([...vs.filter((v) => v !== entity), e.target.value])} aria-label="Add a country to compare">
              <option value="">{others.length ? "Add another…" : "Add a country…"}</option>
              {countries.filter((c) => c.entity_id !== entity && !vs.includes(c.entity_id)).map((c) => <option key={c.entity_id} value={c.entity_id}>{c.short_name}</option>)}
            </select>
          )}
        </span>
      </div>
      {tab === "whatif" ? <WhatIfView entity={entity} levers={levers} setLevers={setLevers} others={others} />
        : tab === "stat" ? <StatView entity={entity} name={name} indicator={indicator} setIndicator={setIndicator} others={others} />
        : tab === "synth" ? <SynthView entity={entity} indicator={indicator} setIndicator={setIndicator} year={eventYear} setYear={setEventYear} />
        : <TrackView entity={entity} indicator={indicator} setIndicator={setIndicator} source={forecaster} setSource={setForecaster} others={others} />}
    </Grid>
  );
}

// ----------------------------------------------------------------------------- what-if
type Other = { id: string; name: string };

function WhatIfView({ entity, levers, setLevers, others }: { entity: string; levers: WhatIfLevers; setLevers: (l: WhatIfLevers) => void; others: Other[] }) {
  const [data, setData] = useState<WhatIf | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [year, setYear] = useState<number | null>(2050);

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      api.whatif(entity, levers).then((d) => { if (live) { setData(d); setError(null); } })
        .catch((e) => { if (live) { setError(String(e.message || e)); setData(null); } });
    }, 150);
    return () => { live = false; clearTimeout(t); };
  }, [entity, levers]);

  const set = (patch: Partial<WhatIfLevers>) => setLevers({ ...levers, ...patch });
  const changed = Object.entries(levers).some(([k, v]) => k !== "phase" && v !== DEFAULTS[k as keyof WhatIfLevers]);
  const preset = PRESETS.find((p) => Object.entries(p.levers).every(([k, v]) => levers[k as keyof WhatIfLevers] === v));
  const shownYear = data ? Math.min(data.years[data.years.length - 1], Math.max(data.base_year, year ?? 2050)) : null;
  const total = useCallback(() => whatifOption(data?.years ?? [], data?.baseline ?? [], data?.scenario ?? [], data?.ranges ?? {}, changed),
    [data, changed]);
  const pyr = data && shownYear !== null ? data.pyramids[String(shownYear)] : null;
  const pyramid = useCallback(() => {
    const side = (s: { male: number[]; female: number[] }) => data!.groups.map((age, i) => ({ age, male: s.male[i], female: s.female[i] }));
    return pyramidCompareOption({ label: changed ? `Your scenario, ${shownYear}` : `UN projection, ${shownYear}`, groups: side(changed ? pyr!.scenario : pyr!.baseline) },
      changed ? { label: "UN projection", groups: side(pyr!.baseline) } : null, true);
  }, [data, pyr, changed, shownYear]);

  const last = data ? data.years.length - 1 : 0;
  const heldFrom = (keys: string[]) => {
    const ys = keys.map((k) => data?.held[k]).filter((y): y is number => y !== undefined);
    return ys.length ? Math.min(...ys) : null;
  };
  const held = Object.entries(data?.held ?? {}).filter(([k]) => HELD_LABEL[k]);

  return (
    <>
      <div className="chips-row small" role="group" aria-label="Ready-made scenarios">
        <span className="muted">Scenarios:</span>
        {PRESETS.map((p) => (
          <button key={p.label} className={`chip${preset === p ? " on" : ""}`} aria-pressed={preset === p} title={p.title}
            onClick={() => setLevers(p.levers)}>{p.label}</button>
        ))}
      </div>
      <section className="card levers">
        <div className="lever">
          <label htmlFor="l-tfr">Fertility <b>{levers.tfr > 0 ? "+" : ""}{levers.tfr.toFixed(1)}</b> children per woman</label>
          <input id="l-tfr" type="range" min={-2} max={2} step={0.1} value={levers.tfr} onChange={(e) => set({ tfr: +e.target.value })} />
        </div>
        <div className="lever">
          <label htmlFor="l-e0">Life expectancy <b>{levers.e0 > 0 ? "+" : ""}{levers.e0.toFixed(1)}</b> years</label>
          <input id="l-e0" type="range" min={-10} max={10} step={0.5} value={levers.e0} onChange={(e) => set({ e0: +e.target.value })} />
        </div>
        <div className="lever">
          <label htmlFor="l-mig">Migration <b>{Math.round(levers.mig * 100)}%</b> of the UN&apos;s</label>
          <input id="l-mig" type="range" min={0} max={3} step={0.1} value={levers.mig} onChange={(e) => set({ mig: +e.target.value })} />
        </div>
        <div className="lever">
          <label htmlFor="l-extra">Extra migrants a year</label>
          <input id="l-extra" type="number" step={1000} value={levers.extra} onChange={(e) => set({ extra: Math.max(-5e6, Math.min(5e6, +e.target.value || 0)) })} />
        </div>
        <div className="lever">
          <label htmlFor="l-phase">Phased in over <b>{levers.phase}</b> {levers.phase === 1 ? "year" : "years"}</label>
          <input id="l-phase" type="range" min={0} max={30} step={1} value={levers.phase} onChange={(e) => set({ phase: +e.target.value })} />
        </div>
        <div className="lever">
          <label><input type="checkbox" checked={!!levers.hold} onChange={(e) => set({ hold: e.target.checked ? 1 : 0 })} /> Fertility stays at {"today's"} level</label>
          <span className="small muted">Instead of following the UN path; the fertility slider then moves it from there.</span>
        </div>
        <div className="lever-actions">
          <button onClick={() => setLevers(DEFAULTS)} disabled={!changed && levers.phase === DEFAULTS.phase}>Back to the UN projection</button>
          <span className="small muted">Fertility and life expectancy changes build up evenly over the phase-in; migration changes apply at once.</span>
        </div>
      </section>
      {error && <p className="error">{error}</p>}
      {data && (
        <>
          {held.length > 0 && (
            <p className="small warn-note">
              The UN&apos;s projected {held.map(([k]) => HELD_LABEL[k]).join(", ")} {held.length === 1 ? "is" : "are"} not loaded past {Math.min(...held.map(([, y]) => y))},
              so {held.length === 1 ? "it is" : "they are"} held at that level (shaded on the small charts). Run <code>.\refresh.bat</code> to load the full UN projection.
            </p>
          )}
          <Grid className="two">
            <section className="card">
              <h3>Population of {data.name}</h3>
              <div style={{ height: 300 }}><EChart option={total} height={300} label={`Population of ${data.name}, UN projection${changed ? " and your scenario" : ""}`} /></div>
              <p className="small muted" style={{ marginBottom: 0 }}>
                {changed
                  ? <>In {data.years[last]}: <b>{formatValue(data.scenario[last], "persons")}</b> against the UN&apos;s {formatValue(data.baseline[last], "persons")} ({pct(data.scenario[last], data.baseline[last])}).</>
                  : <>The UN projection from {data.base_year}. Move a slider to compare.</>}
                {Object.keys(data.ranges).length === 0 && " The UN's ranges show here once a refresh has loaded them."}
              </p>
            </section>
            <section className="card">
              <div className="pyr-head">
                <h3>Ages in {shownYear}</h3>
                <input type="range" min={data.base_year} max={data.years[last]} value={shownYear ?? data.base_year}
                  onChange={(e) => setYear(+e.target.value)} aria-label="Year for the age pyramid" />
              </div>
              {pyr && <div style={{ height: 300 }}><EChart option={pyramid} height={300} update="merge" label={`Population by age and sex in ${shownYear}`} /></div>}
            </section>
          </Grid>
          {others.length > 0 && <WhatIfCompare main={data} levers={levers} others={others} changed={changed} />}
          <Grid className="three">
            <InputChart title="Fertility (children per woman)" years={data.years} s={data.inputs.tfr} unit="" decimals={2} held={heldFrom(["tfr"])} />
            <InputChart title="Life expectancy at birth (years)" years={data.years} s={data.inputs.e0} unit="" decimals={1} held={heldFrom(["e0_male", "e0_female"])} />
            <InputChart title="Net migration (people a year)" years={data.years} s={data.inputs.net_migration} unit="persons" decimals={0} held={heldFrom(["net_migration"])} />
          </Grid>
          <section className="card">
            <h3>Key numbers</h3>
            <SummaryTable data={data} changed={changed} />
            <p className="small muted" style={{ marginBottom: 0 }}>
              How this works: the model ages the {data.base_year} population a year at a time by single year of age and sex, with
              births from the fertility path, deaths from life tables matching the life expectancy path, and net migrants
              spread over ages, mostly young adults. What you see is the UN projection plus the difference your changes make in
              the model, so at the default settings it is exactly the UN&apos;s.
              {data.raw_error.worst_total_pct !== null && <> On its own the model lands within {data.raw_error.worst_total_pct.toFixed(1)}% of the UN total for {data.name} in every year.</>}
            </p>
          </section>
        </>
      )}
    </>
  );
}

// The same changes applied to the comparison countries too; populations as an index
// (start year = 100) so countries of any size share one chart.
function WhatIfCompare({ main, levers, others, changed }: { main: WhatIf; levers: WhatIfLevers; others: Other[]; changed: boolean }) {
  const [more, setMore] = useState<Map<string, WhatIf | string>>(new Map());
  const key = others.map((o) => o.id).join(",");
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      Promise.all(key.split(",").map((id) => api.whatif(id, levers).then((d) => [id, d] as const)
        .catch((e) => [id, String(e.message || e)] as const)))
        .then((xs) => live && setMore(new Map<string, WhatIf | string>(xs)));
    }, 200);
    return () => { live = false; clearTimeout(t); };
  }, [key, levers]);
  const all: { d: WhatIf; i: number }[] = [{ d: main, i: 0 },
    ...others.flatMap((o, k) => { const d = more.get(o.id); return d && typeof d !== "string" ? [{ d, i: k + 1 }] : []; })];
  const failed = others.filter((o) => typeof more.get(o.id) === "string");
  const option = useCallback(() => {
    const lines: CardLine[] = all.flatMap(({ d, i }) => {
      const idx = (v: number[]) => d.years.map((y, j) => [y, (100 * v[j]) / v[0], "E"] as [number, number, string]);
      const un = idx(d.baseline).map((p) => [p[0], p[1], changed ? "P" : "E"] as [number, number, string]);
      return [{ key: `${d.entity}-un`, label: changed ? `${d.name}, UN` : d.name, color: seriesColor(i), points: un },
        ...(changed ? [{ key: `${d.entity}-sc`, label: `${d.name}, your scenario`, color: seriesColor(i), points: idx(d.scenario) }] : [])];
    });
    return cardLinesOption(lines, { unit: "", decimals: 0, refY: { value: 100, label: `${main.base_year} = 100` } });
  }, [all.map((x) => x.d.name).join(), changed]); // eslint-disable-line react-hooks/exhaustive-deps
  const end = main.years.length - 1;
  return (
    <section className="card">
      <h3>Compared: population, {main.base_year} = 100</h3>
      <EChart option={option} height={300} label="Population index for the compared countries" />
      <table className="summary-table">
        <thead><tr><th>Country</th><th className="num">{main.base_year}</th><th className="num">UN, {main.years[end]}</th>
          {changed && <><th className="num">Your scenario, {main.years[end]}</th><th className="num">Difference</th></>}</tr></thead>
        <tbody>{all.map(({ d, i }) => {
          const e = d.years.length - 1;
          return (
            <tr key={i}><td><i className="swatch" style={{ background: seriesVar(i) }} /> {d.name}</td>
              <td className="num">{formatValue(d.baseline[0], "persons")}</td>
              <td className="num">{formatValue(d.baseline[e], "persons")} ({pct(d.baseline[e], d.baseline[0])})</td>
              {changed && <><td className="num">{formatValue(d.scenario[e], "persons")}</td><td className="num">{pct(d.scenario[e], d.baseline[e])}</td></>}
            </tr>
          );
        })}</tbody>
      </table>
      <p className="small muted" style={{ marginBottom: 0 }}>
        The same changes are applied to every country.{changed ? " Dashed lines are the UN projection; solid lines your scenario." : ""}
        {failed.length > 0 && ` Not available for ${failed.map((o) => o.name).join(", ")}: ${more.get(failed[0].id)}`}
      </p>
    </section>
  );
}

function pct(a: number, b: number): string {
  const d = (100 * (a - b)) / b;
  return `${d > 0 ? "+" : ""}${d.toFixed(1)}%`;
}

function InputChart({ title, years, s, unit, decimals, held }: {
  title: string; years: number[]; s: { baseline: number[]; scenario: number[] }; unit: string; decimals: number; held: number | null;
}) {
  const option = useCallback(() => inputOption(years, s.baseline, s.scenario, unit, decimals, held), [years, s, unit, decimals, held]);
  return (
    <section className="card">
      <h3>{title}</h3>
      <EChart option={option} height={130} label={title} />
    </section>
  );
}

const ROWS: { key: keyof WhatIf["summary"][number]["baseline"]; label: string; fmt: (v: number | null) => string }[] = [
  { key: "total", label: "Population", fmt: (v) => formatValue(v, "persons") },
  { key: "share_0_14", label: "Under 15", fmt: (v) => formatValue(v, "percent", 1) },
  { key: "share_65_plus", label: "65 and over", fmt: (v) => formatValue(v, "percent", 1) },
  { key: "old_age_dependency", label: "65+ per 100 aged 15-64", fmt: (v) => formatValue(v, "", 1) },
  { key: "median_age", label: "Median age", fmt: (v) => formatValue(v, "", 1) },
];

function SummaryTable({ data, changed }: { data: WhatIf; changed: boolean }) {
  return (
    <div style={{ overflowX: "auto" }}>
      <table className="summary-table">
        <thead>
          <tr><th />{data.summary.map((s) => <th key={s.year} className="num">{s.year}</th>)}</tr>
        </thead>
        <tbody>
          {ROWS.map((r) => (
            <tr key={r.key}>
              <th scope="row">{r.label}</th>
              {data.summary.map((s) => (
                <td key={s.year} className="num">
                  {r.fmt(changed ? s.scenario[r.key] : s.baseline[r.key])}
                  {changed && s.year !== data.base_year && <div className="small muted">UN {r.fmt(s.baseline[r.key])}</div>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ----------------------------------------------------------------------------- statistical forecast
const STAT_CHOICES = ["gdp_growth", "inflation", "pop_total", "gdp_per_capita_usd", "life_expectancy", "tfr", "unemployment",
  "co2_per_capita", "govt_debt_gdp", "median_age"];

function StatView({ entity, name, indicator, setIndicator, others }: { entity: string; name: string; indicator: string; setIndicator: (i: string) => void; others: Other[] }) {
  const [inds, setInds] = useState<Indicator[]>([]);
  const [fc, setFc] = useState<Forecast | null>(null);
  const [error, setError] = useState<string | null>(null);
  const s = useSettings();
  useEffect(() => { api.indicators().then(setInds).catch(() => {}); }, []);
  useEffect(() => {
    let live = true;
    setFc(null);
    api.forecast(indicator, entity, s.forecast_horizon, false).then((f) => { if (live) { setFc(f); setError(null); } })
      .catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [indicator, entity, s.forecast_horizon]);
  const ind = inds.find((i) => i.indicator_id === indicator);
  const picks = useMemo(() => {
    const top = STAT_CHOICES.map((id) => inds.find((i) => i.indicator_id === id)).filter((i): i is Indicator => !!i);
    const rest = inds.filter((i) => i.enabled && !STAT_CHOICES.includes(i.indicator_id))
      .sort((a, b) => a.name.localeCompare(b.name));
    return { top, rest };
  }, [inds]);
  return (
    <Guarded>
      <div className="controls">
        <IndicatorSelect indicators={[...picks.top, ...picks.rest]} value={indicator} onChange={setIndicator} />
        <Link className="small" href="/settings">Forecast settings</Link>
      </div>
      {ind && <ChartCard indicator={ind} entities={[{ id: entity, name }, ...others]} height={320} forecast />}
      {error && <p className="error">{error}</p>}
      {fc && fc.points.length > 0 && <AddForecast fc={fc} name={name} indName={ind?.name ?? indicator} />}
      <DriversCard indicator={indicator} name={`${ind?.name ?? indicator}, ${name}`} fc={fc} />
      {fc && (
        <section className="card">
          <h3>Models tried for {name}</h3>
          <table className="summary-table">
            <thead><tr><th>Model</th><th className="num">Typical miss</th><th className="num">Forecasts scored</th></tr></thead>
            <tbody>
              {fc.models.map((m) => (
                <tr key={m.id} className={m.id === fc.model ? "selected" : ""}>
                  <td>{m.name}{m.id === fc.model ? " (used)" : ""}</td>
                  <td className="num">{m.mae === null ? "–" : formatValue(m.mae, fc.unit, fc.decimals)}</td>
                  <td className="num">{m.n}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small muted" style={{ marginBottom: 0 }}>
            Each model was refitted on the figures up to each of the last {fc.backtest_origins} years and asked to forecast
            up to {fc.backtest_depth} {fc.backtest_depth === 1 ? "year" : "years"} on; typical miss is the average distance from
            what happened. The simplest model within 5% of the best is used, as a small edge over a few years is more often
            luck than skill.{fc.transform === "log" ? " This series is modelled in percentage changes, so it cannot fall below zero." : ""}
            {" "}The UN, IMF and other sources&apos; own projections, where they exist, are the dashed lines.
          </p>
        </section>
      )}
    </Guarded>
  );
}

// ----------------------------------------------------------------------------- track record
const HORIZON = ["the year before", "the same year", "the next year", "2 years ahead", "3 years ahead", "4 years ahead", "5 years ahead"];

function TrackView({ entity, indicator, setIndicator, source, setSource, others }: {
  entity: string; indicator: string; setIndicator: (i: string) => void; source: string; setSource: (s: string) => void; others: Other[];
}) {
  const [one, setOne] = useState<TrackRecord | null>(null);
  const [all, setAll] = useState<TrackRecord | null>(null);
  const [best, setBest] = useState<Forecaster[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [from, setFrom] = useState(2005);
  const src = indicator === "inflation" && source === "wb_gep" ? "imf_weo" : source;
  useEffect(() => {
    let live = true;
    setOne(null); setAll(null);
    Promise.all([api.trackRecord(indicator, entity, src), api.trackRecord(indicator, undefined, src)])
      .then(([a, b]) => { if (live) { setOne(a); setAll(b); setError(null); } })
      .catch((e) => live && setError(String(e.message || e)));
    api.compareForecasters(indicator, entity).then((r) => live && setBest(r.forecasters)).catch(() => live && setBest(null));
    return () => { live = false; };
  }, [entity, indicator, src]);
  const unit = "percent";
  const option = useCallback(() => trackOption(one?.actual ?? [], one?.paths ?? [], unit, 1, from), [one, from]);
  const label = indicator === "inflation" ? "inflation" : "GDP growth";
  const who = one?.source_name ?? "IMF";
  const fewReleases = (one?.releases.length ?? 0) < 3;

  return (
    <>
      <div className="controls">
        <div className="seg" role="group" aria-label="What was forecast">
          <button className={indicator === "gdp_growth" ? "on" : ""} onClick={() => setIndicator("gdp_growth")}>GDP growth</button>
          <button className={indicator === "inflation" ? "on" : ""} onClick={() => setIndicator("inflation")}>Inflation</button>
        </div>
        <div className="seg" role="group" aria-label="Forecaster">
          {FORECASTERS.map(([id, name]) => (
            <button key={id} className={src === id ? "on" : ""} aria-pressed={src === id}
              disabled={indicator === "inflation" && id === "wb_gep"} title={indicator === "inflation" && id === "wb_gep" ? "The World Bank's outlook forecasts growth only" : ""}
              onClick={() => setSource(id)}>{name}</button>
          ))}
        </div>
        <label className="small">From <select value={from} onChange={(e) => setFrom(+e.target.value)}>
          {[1990, 2000, 2005, 2010, 2015, 2020].map((y) => <option key={y} value={y}>{y}</option>)}
        </select></label>
      </div>
      {error && <p className="error">{error}</p>}
      {one && fewReleases && (
        <p className="small warn-note">
          Only {one.releases.length === 1 ? `one ${who} release is` : `${one.releases.length} ${who} releases are`} stored so far ({one.releases.join(", ") || "none"}).
          {src === "imf_weo"
            ? <> Run <code>.\refresh.bat</code> to load the IMF&apos;s file of every forecast since 1990; each refresh after a new WEO (April and October) adds that release too.</>
            : <> The record builds up as <code>.\refresh.bat</code> stores each new edition ({src === "oecd_eo" ? "June and December" : "January and June"}); the first can be scored once the next year&apos;s figures are in.</>}
        </p>
      )}
      {best && best.length > 0 && <BestTable rows={best} label={label} />}
      {others.length > 0 && <TrackCompare entity={entity} others={others} indicator={indicator} label={label} src={src} who={who} all={all} />}
      {one && (
        <Grid className="two">
          <section className="card">
            <h3>{one.name}: {label}, {who} forecasts and what happened</h3>
            <EChart option={option} height={300} label={`${label} in ${one.name}: past ${who} forecasts and outcomes`} />
            <p className="small muted" style={{ marginBottom: 0 }}>
              Thin lines are what each release forecast (darker is newer); the thick line is what happened, from the
              {one.outcomes_from ? ` ${one.outcomes_from}` : " latest"} release.
            </p>
          </section>
          <section className="card">
            <h3>How far off, on average</h3>
            <ErrorTable stats={one.stats} seasons={one.seasons} />
            {all && all.stats.length > 0 && (
              <>
                <h3 style={{ marginTop: 14 }}>All countries together</h3>
                <ErrorTable stats={all.stats} seasons={all.seasons} />
              </>
            )}
            <p className="small muted" style={{ marginBottom: 0 }}>
              Error is forecast minus outcome, in percentage points. Bias above zero means {who} forecast too high on
              average; typical miss is the mean absolute error.
            </p>
          </section>
        </Grid>
      )}
      {all?.countries && all.countries.length > 0 && (
        <section className="card">
          <h3>Next-year {label} forecasts by country ({who})</h3>
          <div style={{ maxHeight: 360, overflow: "auto" }}>
            <table className="summary-table">
              <thead><tr><th>Country</th><th className="num">Forecasts</th><th className="num">Typical miss</th><th className="num">Bias</th></tr></thead>
              <tbody>
                {all.countries.map((c) => (
                  <tr key={c.entity_id} className={c.entity_id === entity || others.some((o) => o.id === c.entity_id) ? "selected" : ""}>
                    <td>{c.name}</td><td className="num">{c.n}</td><td className="num">{pts(c.mae)}</td><td className="num">{pts(c.bias, true)}</td>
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

// The compared countries side by side: each one's record for this forecaster, and who forecasts it best.
function TrackCompare({ entity, others, indicator, label, src, who, all }: {
  entity: string; others: Other[]; indicator: string; label: string; src: string; who: string; all: TrackRecord | null;
}) {
  const [best, setBest] = useState<Map<string, Forecaster[]>>(new Map());
  const ids = [entity, ...others.map((o) => o.id)];
  const key = ids.join(",");
  useEffect(() => {
    let live = true;
    Promise.all(key.split(",").map((id) => api.compareForecasters(indicator, id).then((r) => [id, r.forecasters] as const).catch(() => [id, [] as Forecaster[]] as const)))
      .then((xs) => live && setBest(new Map(xs)));
    return () => { live = false; };
  }, [key, indicator]);
  const row = (id: string) => all?.countries?.find((c) => c.entity_id === id);
  const winner = (id: string) => {
    const c = (best.get(id) ?? []).filter((r) => r.next_year_common.mae !== null);
    return c.length > 1 ? c.reduce((a, b) => (a.next_year_common.mae! <= b.next_year_common.mae! ? a : b)).name : null;
  };
  return (
    <section className="card">
      <h3>Compared: next-year {label} forecasts</h3>
      <table className="summary-table">
        <thead><tr><th>Country</th><th className="num">{who} forecasts scored</th><th className="num">Typical miss</th><th className="num">Bias</th><th>Best forecaster here</th></tr></thead>
        <tbody>{ids.map((id, i) => {
          const r = row(id);
          return (
            <tr key={id}><td><i className="swatch" style={{ background: seriesVar(i) }} /> {r?.name ?? others.find((o) => o.id === id)?.name ?? id}</td>
              <td className="num">{r?.n ?? "–"}</td><td className="num">{pts(r?.mae ?? null)}</td><td className="num">{pts(r?.bias ?? null, true)}</td>
              <td>{winner(id) ?? "–"}</td></tr>
          );
        })}</tbody>
      </table>
      <p className="small muted" style={{ marginBottom: 0 }}>
        Typical miss and bias in percentage points, for forecasts of the next year{src === "imf_weo" ? "" : ` by ${who}`}. Best forecaster is
        the closest over the years every forecaster was scored.
      </p>
    </section>
  );
}

// Who forecasts best: each forecaster's typical miss over the years all of them were scored.
function BestTable({ rows, label }: { rows: Forecaster[]; label: string }) {
  const scored = rows.filter((r) => r.this_year.n || r.next_year.n);
  const fair = (r: Forecaster, k: "this_year" | "next_year") => r[`${k}_common`].mae;
  const winner = (k: "this_year" | "next_year") => {
    const c = scored.filter((r) => fair(r, k) !== null);
    return c.length > 1 ? c.reduce((a, b) => (fair(a, k)! <= fair(b, k)! ? a : b)).source_id : null;
  };
  const w0 = winner("this_year"), w1 = winner("next_year");
  return (
    <section className="card">
      <h3>Who forecasts {label} best here</h3>
      <table className="summary-table">
        <thead>
          <tr><th>Forecaster</th><th className="num">This year: typical miss</th><th className="num">over shared years</th>
            <th className="num">Next year: typical miss</th><th className="num">over shared years</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.source_id}>
              <td>{r.name}{r.releases !== null ? <span className="small muted"> ({r.releases} {r.releases === 1 ? "release" : "releases"} scored)</span> : null}</td>
              <td className="num" title={`${r.this_year.n} forecasts`}>{pts(r.this_year.mae)}</td>
              <td className="num" title={`${r.this_year_common.n} forecasts over ${r.this_year_common_years} shared years`}>
                {w0 === r.source_id ? <b>{pts(fair(r, "this_year"))}</b> : pts(fair(r, "this_year"))}</td>
              <td className="num" title={`${r.next_year.n} forecasts`}>{pts(r.next_year.mae)}</td>
              <td className="num" title={`${r.next_year_common.n} forecasts over ${r.next_year_common_years} shared years`}>
                {w1 === r.source_id ? <b>{pts(fair(r, "next_year"))}</b> : pts(fair(r, "next_year"))}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="small muted" style={{ marginBottom: 0 }}>
        Typical miss is the average distance between forecast and outcome, in percentage points. The fair comparison is
        over shared years, the years every forecaster with a record forecast; bold is the closest. Worldmodel is the
        statistical forecast on this page, tried on the past with only the figures known before each year. Forecasters
        with no scored releases yet build a record as each edition is stored.
      </p>
    </section>
  );
}

function pts(v: number | null, signed = false): string {
  if (v === null) return "–";
  return `${signed && v > 0 ? "+" : ""}${v.toFixed(2)} pts`;
}

function ErrorTable({ stats, seasons }: { stats: ({ season: string; horizon: number } & ForecastErrors)[]; seasons: string[] }) {
  if (!stats.length) return <p className="small muted">No forecasts to score yet.</p>;
  const horizons = [...new Set(stats.map((s) => s.horizon))].sort((a, b) => a - b);
  const cols = seasons.filter((x) => stats.some((s) => s.season === x));
  const get = (season: string, h: number) => stats.find((s) => s.season === season && s.horizon === h);
  return (
    <table className="summary-table">
      <thead>
        <tr><th>Forecast for</th>{cols.map((c) => <Fragment key={c}><th className="num">{c}: typical miss</th><th className="num">bias</th></Fragment>)}</tr>
      </thead>
      <tbody>
        {horizons.map((h) => (
          <tr key={h}>
            <th scope="row">{HORIZON[h + 1] ?? `${h} years ahead`}</th>
            {cols.map((c) => {
              const x = get(c, h);
              return <Fragment key={c}><td className="num" title={x ? `${x.n} forecasts` : ""}>{pts(x?.mae ?? null)}</td><td className="num">{pts(x?.bias ?? null, true)}</td></Fragment>;
            })}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// "Add as a prediction": the app's forecast for the next year, into the Predictions log, so it is
// scored beside yours and the experts' when the figure arrives.
function AddForecast({ fc, name, indName }: { fc: Forecast; name: string; indName: string }) {
  const [open, setOpen] = useState(false);
  const p = fc.points[0];
  return (
    <p className="small">
      Next year&apos;s forecast: <b>{formatValue(p.mean, fc.unit, fc.decimals)}</b> ({formatValue(p.lo80, fc.unit, fc.decimals)} to {formatValue(p.hi80, fc.unit, fc.decimals)}, 80% range).{" "}
      <button className="link small" onClick={() => setOpen(true)}>Add as a prediction</button>
      {open && <PredictDialog title="Add the app's forecast as a prediction" onClose={() => setOpen(false)}
        initial={{ question: `${indName}, ${name}, ${p.year}`, kind: "number", who_kind: "app", who: `Worldmodel (${fc.model_name})`,
          value: Number(p.mean.toPrecision(4)), low: Number(p.lo80.toPrecision(4)), high: Number(p.hi80.toPrecision(4)), unit: fc.unit,
          indicator: fc.indicator, entity: fc.entity, year: p.year, due: `${p.year + 1}-06-30` }} />}
    </p>
  );
}

// ----------------------------------------------------------------------------- synthetic comparison
function SynthView({ entity, indicator, setIndicator, year, setYear }: {
  entity: string; indicator: string; setIndicator: (i: string) => void; year: number; setYear: (y: number) => void;
}) {
  const [inds, setInds] = useState<Indicator[]>([]);
  const [start, setStart] = useState<number | "">("");
  const [d, setD] = useState<Synthetic | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.indicators().then(setInds).catch(() => {}); }, []);
  useEffect(() => {
    let live = true;
    setBusy(true);
    const t = setTimeout(() => alikeApi.synthetic(entity, indicator, year, start || undefined)
      .then((x) => { if (live) { setD(x); setError(null); } })
      .catch((e) => { if (live) { setD(null); setError(String(e.message || e)); } })
      .finally(() => live && setBusy(false)), 300);
    return () => { live = false; clearTimeout(t); };
  }, [entity, indicator, year, start]);
  const ind = inds.find((i) => i.indicator_id === indicator);
  const unit = ind?.unit ?? "";
  const dec = ind?.decimals ?? 1;
  const paths = useCallback(() => {
    if (!d) return {};
    const pts = (v: number[]) => d.years.map((y, i) => [y, v[i], "E"] as [number, number, string]);
    return cardLinesOption([
      { key: "actual", label: d.name, color: seriesColor(0), points: pts(d.actual) },
      { key: "synth", label: `Synthetic ${d.name}`, color: seriesColor(1), points: d.years.map((y, i) => [y, d.synthetic[i], y >= d.event_year ? "P" : "E"] as [number, number, string]) },
    ], { unit, decimals: dec, refX: { value: d.event_year, label: String(d.event_year) } });
  }, [d, unit, dec]);
  const gaps = useCallback(() => {
    if (!d) return {};
    const own = d.actual.map((v, i) => v - d.synthetic[i]);
    return cardLinesOption([
      ...d.placebos.map((p) => ({ key: p.entity_id, label: p.entity_id, color: "rgba(128,128,128,0.35)",
        points: d.years.map((y, i) => [y, p.gap[i], "E"] as [number, number, string]) })),
      { key: "own", label: d.name, color: seriesColor(0), points: d.years.map((y, i) => [y, own[i], "E"] as [number, number, string]) },
    ], { unit, decimals: dec, refX: { value: d.event_year, label: String(d.event_year) }, refY: { value: 0, label: "no gap" } });
  }, [d, unit, dec]);
  const parts = () => d ? [
    { key: "lines", kind: "data" as const, label: `${d.name} and its synthetic comparison: ${ind?.name ?? indicator}`,
      text: ["Year\tActual\tSynthetic", ...d.years.map((y, i) => `${y}\t${d.actual[i]}\t${d.synthetic[i]}`)].join("\n") },
    { key: "weights", kind: "data" as const, label: "The mix", text: d.weights.map((w) => `${w.name}: ${(w.weight * 100).toFixed(1)}%`).join("\n") },
    { key: "test", kind: "description" as const, label: "Placebo test",
      text: `Fit before (RMSPE): ${d.pre_rmspe}; after: ${d.post_rmspe}; ratio ${d.ratio}; rank ${d.rank} of ${d.placebos.length + 1}; p = ${d.p_value}. ${d.verdict}` },
  ] : [];
  const yearsAll = Array.from({ length: new Date().getFullYear() - 1965 }, (_, i) => 1966 + i);
  return (
    <>
      <div className="controls">
        <IndicatorSelect indicators={inds.filter((i) => i.enabled)} value={indicator} onChange={setIndicator} />
        <label>Event year <select value={year} onChange={(e) => setYear(+e.target.value)}>
          {yearsAll.map((y) => <option key={y} value={y}>{y}</option>)}</select></label>
        <label>From <select value={start} onChange={(e) => setStart(e.target.value ? +e.target.value : "")}>
          <option value="">20 years before</option>
          {yearsAll.filter((y) => y < year - 4).map((y) => <option key={y} value={y}>{y}</option>)}</select></label>
        {busy && <span className="muted small">Working it out…</span>}
      </div>
      {error && <p className="error">{error}</p>}
      {d && (
        <>
          <Grid className="two">
            <section className="card">
              <div className="card-head">
                <h3>{d.name} and synthetic {d.name}: {ind?.name ?? indicator}</h3>
                <span className="card-actions"><AskButton title={`Synthetic comparison: ${d.name}, ${ind?.name ?? indicator}, ${d.event_year}`}
                  entity={entity} indicator={indicator} parts={parts} /></span>
              </div>
              <EChart option={paths} height={300} label={`${d.name} and its synthetic comparison`} />
              <p className="caption">
                Synthetic {d.name} is the mix below, fitted to {d.years[0]}-{d.event_year - 1}; dashed after {d.event_year}, where it shows a path
                without the event. Average gap after: <b>{formatValue(d.mean_gap_after, unit, dec)}</b>.
                Fit before: off by {formatValue(d.pre_rmspe, unit, dec)} on average ({(d.fit_share * 100).toFixed(0)}% of the usual level){d.fit_share > 0.2 ? ", a loose fit, so read the gap with care" : ""}.
              </p>
            </section>
            <section className="card">
              <h3>Is the gap unusual? <ResearchNote at="page.alike.synthetic" ours={{
                text: `Fit before ${d.event_year}: off by ${formatValue(d.pre_rmspe, unit, dec)} on average (${(d.fit_share * 100).toFixed(0)}% of the usual level, ${d.fit_share > 0.2 ? "a loose fit" : "a close fit"}). Placebo check: ${d.name} ranks ${d.rank} of ${d.placebos.length + 1}${d.p_value !== null ? ` (p = ${d.p_value})` : ""}.` }} /></h3>
              <EChart option={gaps} height={300} label="Gap between each country and its synthetic mix" />
              <p className="small" style={{ marginBottom: 4 }}><b>{d.verdict}</b></p>
              <p className="caption">
                Grey: each of {d.placebos.length} pool countries run the same way, as if it had the event. Ranked by how much bigger the gap is after
                than before: {d.name} is {d.rank} of {d.placebos.length + 1}{d.p_value !== null ? ` (p = ${d.p_value})` : ""}.
              </p>
            </section>
          </Grid>
          <section className="card">
            <h3>The mix</h3>
            <table className="small summary-table">
              <thead><tr><th>Country</th><th className="num">Weight</th></tr></thead>
              <tbody>{d.weights.map((w) => <tr key={w.entity_id}><td><Link href={`/entity/${w.entity_id}`}>{w.name}</Link></td>
                <td className="num">{(w.weight * 100).toFixed(1)}%</td></tr>)}</tbody>
            </table>
            <p className="caption">
              Weights from 0 to 1 adding up to 1 (Abadie&apos;s synthetic control), chosen from the {d.pool_size} countries with every year
              that were closest to {d.name} before {d.event_year}. Only this one indicator is matched, so a mix can track for the wrong reasons:
              check the countries make sense.
            </p>
          </section>
        </>
      )}
    </>
  );
}
