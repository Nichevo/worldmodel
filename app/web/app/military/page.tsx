"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import AskButton from "@/components/AskButton";
import ChartCard from "@/components/ChartCard";
import CountryChoice from "@/components/CountryChoice";
import Flag from "@/components/Flag";
import Grid from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import { fmtMeasure } from "@/components/MilitaryCard";
import { api, type Indicator } from "@/lib/api";
import { entityVar } from "@/lib/look";
import { osintApi, type Military } from "@/lib/osint";

// Military strength: Global Firepower's counts side by side for the countries you pick, each with
// its rank among all countries and the change since the edition before; a second source where the
// app has one; long-run yearly figures (World Bank, SIPRI, FAS) that reach back before Global
// Firepower's editions; a year picker for all of these and the map; any measure over the years; and
// any measure as the map's colour.
const SETS: { name: string; ids: string[] }[] = [
  { name: "Key countries", ids: ["NZL", "AUS", "GBR", "USA"] },
  { name: "Five Eyes", ids: ["NZL", "AUS", "GBR", "USA", "CAN"] },
  { name: "Big powers", ids: ["USA", "CHN", "RUS", "IND", "GBR", "FRA"] },
  { name: "Asia-Pacific", ids: ["AUS", "NZL", "JPN", "KOR", "CHN", "IDN", "IND"] },
  { name: "Russia and Ukraine", ids: ["RUS", "UKR"] },
];

function MilitaryPage() {
  const router = useRouter();
  const params = useSearchParams();
  const [ids, setIds] = useState<string[]>(() => {
    const c = (params.get("c") ?? "").split(",").filter((x) => /^[A-Za-z0-9_]{2,12}$/.test(x));
    return c.length ? [...new Set([...c, ...(c.length === 1 ? ["NZL", "AUS", "GBR", "USA"].filter((k) => k !== c[0]) : [])])] : SETS[1].ids;
  });
  const [d, setD] = useState<Military | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [measure, setMeasure] = useState(params.get("m") ?? "gfp_personnel_active");
  const [mapVals, setMapVals] = useState<{ values: Record<string, number>; edition: number | null } | null>(null);
  const [group, setGroup] = useState("all");
  // The year picked (null: the latest of everything) and the measure drawn over the years.
  const [year, setYear] = useState<number | null>(() => { const y = Number(params.get("y")); return y >= 1900 && y <= 2100 ? y : null; });
  const [line, setLine] = useState(params.get("h") ?? "military_spending_usd");
  const [inds, setInds] = useState<Map<string, Indicator>>(new Map());
  useEffect(() => {
    let live = true;
    osintApi.military(ids, year).then((x) => live && setD(x)).catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [ids.join(","), year]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    let live = true;
    osintApi.militaryMap(measure, year).then((x) => live && setMapVals(x)).catch(() => live && setMapVals(null));
    return () => { live = false; };
  }, [measure, year]);
  useEffect(() => {
    api.indicators().then((l) => setInds(new Map(l.map((i) => [i.indicator_id, i])))).catch(() => {});
  }, []);
  const url = (o: { c?: string[]; m?: string; y?: number | null; h?: string }) => {
    const q = new URLSearchParams({ c: (o.c ?? ids).join(","), m: o.m ?? measure });
    const y = o.y === undefined ? year : o.y;
    if (y != null) q.set("y", String(y));
    const h = o.h ?? line;
    if (h !== "military_spending_usd") q.set("h", h);
    router.replace(`/military?${q}`, { scroll: false });
  };
  const go = (next: string[]) => { setIds(next); url({ c: next }); };
  const pickYear = (y: number | null) => { setYear(y); url({ y }); };
  const pickMap = (m: string) => { setMeasure(m); url({ m }); };
  const pickLine = (h: string) => { setLine(h); url({ h }); document.getElementById("over-years")?.scrollIntoView({ behavior: "smooth", block: "nearest" }); };
  const values = useMemo(() => Object.entries(mapVals?.values ?? {}).map(([entity_id, value]) => ({ entity_id, value, status: "E" as const })), [mapVals]);
  if (err) return <p className="error">{err}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const longMeasures = d.long_measures ?? [];
  const mGfp = d.measures.find((x) => x.id === measure);
  const mLong = longMeasures.find((x) => x.id === measure);
  const m = mGfp ?? (mLong ? { id: mLong.id, name: mLong.name, unit: mLong.unit } : undefined);
  const groups = [...new Map(d.measures.map((x) => [x.group, x.group_name])).entries()];
  const shown = d.measures.filter((x) => group === "all" || x.group === group).filter((x) => d.countries.some((c) => c.values[x.id]));
  const editions = d.editions ?? [];
  const first = d.years?.first ?? null;
  const last = d.years?.last ?? null;
  const shownYear = year ?? last;
  const longShown = longMeasures.filter((x) => (d.long ?? []).some((c) => c.values[x.id]));
  const lineInd = inds.get(line);
  const lineName = lineInd?.name ?? [...longMeasures, ...d.measures].find((x) => x.id === line)?.name ?? line;
  const named = d.countries.map((c) => ({ id: c.entity_id, name: c.name }));
  return (
    <Grid>
      <div className="title-row">
        <h1>Military strength{year != null ? `, ${year}` : ""}</h1>
        <AskButton title="Military strength" parts={() => [{ key: "data", kind: "data", label: `Global Firepower ${d.edition ?? "(none held for this year)"} counts`,
          text: ["Measure," + d.countries.map((c) => c.name).join(","), ...shown.map((x) => `${x.name},${d.countries.map((c) => c.values[x.id]?.value ?? "").join(",")}`)].join("\n") },
          { key: "long", kind: "data", label: `Long-run figures${year != null ? ` for ${year}` : ", latest"}`,
            text: ["Measure," + (d.long ?? []).map((c) => c.name).join(","), ...longShown.map((x) => `${x.name} (${x.source}),${(d.long ?? []).map((c) => c.values[x.id] ? `${c.values[x.id].value} (${c.values[x.id].year})` : "").join(",")}`)].join("\n") }]} />
      </div>
      {!d.loaded && (
        <p className="card">Nothing loaded yet from Global Firepower. Run <code>.\refresh.bat</code> (Settings &gt; Fighting, wars…: Military strength on): it reads Global Firepower&apos;s listing and
          a few country pages each time, New Zealand, Australia, the UK and the US first. If the site refuses, <code>.\verify.bat</code> opens the pages for you to save.</p>
      )}
      <div className="chips-row small">
        {d.countries.map((c, i) => (
          <span key={c.entity_id} className="chip"><i className="dot" style={{ background: entityVar(c.entity_id, i) }} />
            <Link href={`/entity/${c.entity_id}#military`}><Flag id={c.entity_id} />{c.name}</Link>
            {ids.length > 1 && <button aria-label={`Remove ${c.name}`} onClick={() => go(ids.filter((x) => x !== c.entity_id))}>×</button>}</span>
        ))}
        <CountryChoice value="" onChange={(id) => id && !ids.includes(id) && go([...ids, id].slice(0, 12))} label="Add a country" />
        {SETS.map((s) => <button key={s.name} className="small" onClick={() => go(s.ids)}>{s.name}</button>)}
      </div>
      {first != null && last != null && (
        <div className="card">
          <div className="chips-row small" style={{ alignItems: "center" }}>
            <b>Year</b>
            <button className="small" disabled={shownYear == null || shownYear <= first} onClick={() => pickYear(Math.max(first, (shownYear ?? last) - 1))} aria-label="Year before">◀</button>
            <input type="range" min={first} max={last} step={1} value={shownYear ?? last} style={{ flex: 1, minWidth: 160 }}
              onChange={(e) => pickYear(Number(e.target.value) >= last ? null : Number(e.target.value))} aria-label="Year" />
            <button className="small" disabled={year == null} onClick={() => pickYear(year != null && year + 1 < last ? year + 1 : null)} aria-label="Year after">▶</button>
            <input type="number" className="small" min={first} max={last} value={shownYear ?? ""} style={{ width: "5.5em" }} aria-label="Type a year"
              onChange={(e) => { const y = Number(e.target.value); if (y >= first && y <= last) pickYear(y >= last ? null : y); }} />
            <button className="small" disabled={year == null} onClick={() => pickYear(null)}>Latest</button>
            {editions.length > 0 && <span className="muted">Global Firepower editions held: {editions.map((e) => (
              <button key={e} className={`link small${d.edition === e ? " on" : ""}`} style={{ marginLeft: "0.4em", fontWeight: d.edition === e ? 700 : undefined }} onClick={() => pickYear(e === editions[editions.length - 1] && e >= last ? null : e)}>{e}</button>))}</span>}
          </div>
          <p className="caption">The year applies to the tables and the map. Each figure is the latest at or before it (a long-run figure at most 5 years older,
            unless it is the newest its source has).</p>
        </div>
      )}
      {d.loaded && d.edition == null && (
        <p className="card small">Global Firepower: no edition held for {year}. The first held is {editions[0]}; the app reads each new edition as it comes out
          (usually in January), so this table fills in year by year. Global Firepower does not publish its past editions as data. The long-run figures below cover {year}.</p>
      )}
      {d.loaded && d.edition != null && (
        <div className="card">
          <div className="card-head">
            <h3>Counts, Global Firepower {d.edition}{year != null && d.edition < year ? ` (its latest edition by ${year})` : ""}</h3>
            <select className="small" value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Which measures">
              <option value="all">All measures</option>{groups.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </div>
          <div style={{ overflowX: "auto" }}>
            <table className="small">
              <thead><tr><th>Measure</th>{d.countries.map((c) => <th key={c.entity_id} style={{ textAlign: "right" }}><Flag id={c.entity_id} />{c.name}</th>)}<th /></tr></thead>
              <tbody>
                {shown.map((x) => (
                  <tr key={x.id} className={x.id === measure ? "on" : undefined}>
                    <td>{x.name}</td>
                    {d.countries.map((c) => {
                      const v = c.values[x.id];
                      return (
                        <td key={c.entity_id} style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                          {v ? <><b>{fmtMeasure(v.value, x.unit)}</b>
                            {v.before != null && v.before !== v.value ? <span className={x.id === "gfp_power_index" ? "muted" : v.value > v.before ? "up" : "down"}> {v.value > v.before ? "▲" : "▼"}</span> : null}
                            <div className="muted">#{v.rank} of {v.of}{v.also ? ` · ${fmtMeasure(v.also.value, x.unit)} ${x.id === "gfp_budget_usd" ? "SIPRI" : "WB"} ${v.also.year}` : ""}</div></> : "–"}
                        </td>
                      );
                    })}
                    <td style={{ whiteSpace: "nowrap" }}><button className="link small" onClick={() => pickMap(x.id)}>Map</button>{" "}
                      <button className="link small" onClick={() => pickLine(x.id)}>Over the years</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="caption">Ranks are among the countries Global Firepower lists (lower PowerIndex is stronger; for every count, higher is more).
            ▲▼ change since its edition before. The second figure is the World Bank&apos;s armed forces personnel (from IISS) or SIPRI&apos;s military spending, where loaded.
            PowerIndex is Global Firepower&apos;s own score from an unpublished formula: read it as one outlet&apos;s view, not a measurement.</p>
        </div>
      )}
      {longShown.length > 0 && (
        <div className="card">
          <div className="card-head"><h3>Long-run figures{year != null ? `, ${year}` : ", latest"}</h3></div>
          <div style={{ overflowX: "auto" }}>
            <table className="small">
              <thead><tr><th>Measure</th>{(d.long ?? []).map((c) => <th key={c.entity_id} style={{ textAlign: "right" }}><Flag id={c.entity_id} />{c.name}</th>)}<th /></tr></thead>
              <tbody>
                {longShown.map((x) => (
                  <tr key={x.id} className={x.id === measure ? "on" : undefined}>
                    <td>{x.name} <span className="muted">({x.source})</span></td>
                    {(d.long ?? []).map((c) => {
                      const v = c.values[x.id];
                      return (
                        <td key={c.entity_id} style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                          {v ? <><b>{fmtMeasure(v.value, x.unit)}</b>{(year == null || v.year !== year) && <div className="muted">{v.year}</div>}</> : "–"}
                        </td>
                      );
                    })}
                    <td style={{ whiteSpace: "nowrap" }}><button className="link small" onClick={() => pickMap(x.id)}>Map</button>{" "}
                      <button className="link small" onClick={() => pickLine(x.id)}>Over the years</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="caption">Yearly figures that reach back before Global Firepower&apos;s editions: armed forces from 1985 (the World Bank stops at 2020),
            military spending from 1960, nuclear warheads from 1945 (nine countries), major arms bought and sold from 1960 in SIPRI&apos;s trend-indicator value
            (military capability transferred, not price). Spending is in current US dollars, so early years look small partly from inflation.</p>
        </div>
      )}
      <div id="over-years" className="card">
        <div className="card-head"><h3>{lineName} over the years</h3>
          <select className="small" value={line} onChange={(e) => pickLine(e.target.value)} aria-label="Measure over the years">
            <optgroup label="Long-run figures">{longMeasures.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</optgroup>
            {d.measures.length > 0 && <optgroup label="Global Firepower (one point per edition held)">{d.measures.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</optgroup>}
          </select></div>
        {lineInd ? <ChartCard indicator={lineInd} entities={named} kind="line" height={300} />
          : <p className="muted small">{inds.size ? "No figures held for this measure yet." : "Loading…"}</p>}
        {line.startsWith("gfp_") && editions.length < 2 && <p className="caption">Global Firepower: only the {editions[0] ?? ""} edition held so far, so one point each. A line grows as new editions are read.</p>}
      </div>
      {m && (d.loaded || mLong) && (
        <div className="card">
          <div className="card-head"><h3>{m.name} on the map{year != null ? `, ${year}` : ""}</h3>
            <select className="small" value={measure} onChange={(e) => pickMap(e.target.value)} aria-label="Measure">
              <optgroup label="Long-run figures">{longMeasures.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</optgroup>
              {d.measures.length > 0 && <optgroup label="Global Firepower">{d.measures.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</optgroup>}
            </select></div>
          <div className="map-box">
            <WorldMap values={values} unit={m.unit === "US$" ? "US dollars" : m.unit} decimals={m.unit === "score" ? 3 : m.unit === "%" ? 1 : 0} diverging={false}
              onPick={(iso3) => !ids.includes(iso3) && go([...ids, iso3].slice(0, 12))} selected={ids} />
          </div>
          <p className="caption">Click a country to add it to the table. {mGfp ? "Global Firepower" : mLong?.source} {mapVals?.edition ?? ""}{mGfp ? "" : " or the latest year before it"}; {values.length} countries.</p>
        </div>
      )}
      <p className="caption">Also on each country&apos;s page: Military strength and arms (who it buys weapons from and sells them to, SIPRI) and nuclear warheads (Federation of American Scientists).</p>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><MilitaryPage /></Suspense>;
}
