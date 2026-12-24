"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Flag from "@/components/Flag";
import Grid from "@/components/Grid";
import ResearchNote from "@/components/ResearchNote";
import WorldMap from "@/components/WorldMapLazy";
import { PressuresBody } from "@/components/wars/PressuresCard";
import { openAsk } from "@/lib/ai";
import { pressuresApi, scoreColor, times, type CheckRow, type PressureCheck, type PressureMap, type PressuresMeta } from "@/lib/pressures";
import { dayText } from "@/lib/format";

// Wars > What comes before fighting: a map of any pressure (or how many are high) in a month, with fighting; the
// league table of what came before fighting (each pressure's fighting after its high months against the same
// country's other months, an 80% range, the reverse direction, splits by condition); the watch list of countries
// with pressures piling up; and one country's strips when a country is picked.

export default function Pressures() {
  const router = useRouter();
  const params = useSearchParams();
  const [meta, setMeta] = useState<PressuresMeta | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [pressure, setPressure] = useState(params.get("pressure") ?? "count");
  const [month, setMonth] = useState<string>(params.get("month") ?? "");
  const [map, setMap] = useState<PressureMap | null>(null);
  const [country, setCountry] = useState(params.get("country") ?? "");
  const [measure, setMeasure] = useState("deaths");
  const [where, setWhere] = useState(params.get("where") ?? "all");
  const [side, setSide] = useState("yes");
  const [check, setCheck] = useState<PressureCheck | null>(null);

  useEffect(() => { pressuresApi.meta().then(setMeta).catch((e) => setErr(String(e.message || e))); }, []);
  useEffect(() => {
    if (!meta) return;
    let live = true;
    pressuresApi.map(pressure, month || undefined).then((m) => live && setMap(m)).catch(() => live && setMap(null));
    return () => { live = false; };
  }, [meta, pressure, month]);
  useEffect(() => {
    if (!meta) return;
    let live = true;
    setCheck(null);
    pressuresApi.check(measure, where, side).then((c) => live && setCheck(c)).catch((e) => live && setCheck({ measure, where, rows: [], note: String(e.message || e) }));
    return () => { live = false; };
  }, [meta, measure, where, side]);

  const pick = (iso: string) => {
    setCountry(iso);
    const q = new URLSearchParams(params.toString());
    q.set("tab", "pressures");
    q.set("country", iso);
    router.replace(`/wars?${q}`, { scroll: false });
  };
  const values = useMemo(() => (map?.rows ?? []).map((r) => ({ entity_id: r.entity_id, value: r.value, status: "",
    text: `${r.name}: ${pressure === "count" ? `${r.value} high (${r.shown})` : `${r.value.toFixed(1)} (${r.shown})`}; ${r.deaths3.toLocaleString()} deaths in fighting in 3 months` })), [map, pressure]);
  if (err) return <p className="card">{err.includes("404") ? <>What comes before fighting is switched off. <Link href="/settings#pressures">Settings</Link></> : err}</p>;
  if (!meta) return <p className="muted">Loading…</p>;
  const label = pressure === "count" ? "Pressures high at once" : meta.pressures.find((p) => p.id === pressure)?.label ?? pressure;
  const cond = meta.conditions.find((c) => c.id === where);
  const most = Math.max(2, ...(check?.rows ?? []).map((r) => r.hi));
  const name = (iso: string) => map?.rows.find((r) => r.entity_id === iso)?.name ?? iso;
  const empty = meta.pressures.every((p) => !p.countries);

  return (
    <Grid>
      <p className="ink-2" style={{ margin: 0 }}>Sixteen pressures, each scored month by month against a country&apos;s own usual (0 is usual; 2 is well above it), lined up
        against deaths in fighting since {meta.first.slice(0, 4)}. Studies say pressures add to the risk of fighting mostly where people already struggle, so the
        conditions matter as much as the pressures. <Link href="/stories/what-comes-before-fighting">The story</Link></p>
      {empty && <p className="card">No pressures scored yet. Run <code>.\refresh.bat</code>; drought and heat need a free Copernicus key (CDS_API_KEY, Settings &gt; Keys).</p>}

      <div className="card">
        <div className="card-head">
          <h3>{label}, {map?.month ?? meta.latest}</h3>
          <CardAsk onAsk={() => openAsk({ title: `${label}, ${dayText(map?.month)}`, parts: [{ key: "data", kind: "data", label: "Countries on the map",
            text: (map?.rows ?? []).slice().sort((a, b) => b.value - a.value).slice(0, 40).map((r) => `${r.name}: ${r.value} (${r.shown}); deaths 3 months ${r.deaths3}`).join("\n") }] })} />
        </div>
        <div className="chips-row small" style={{ gap: 8 }}>
          <label>Show <select value={pressure} onChange={(e) => setPressure(e.target.value)} aria-label="Pressure">
            <option value="count">How many are high at once</option>
            {Object.entries(meta.groups).map(([g, gl]) => (
              <optgroup key={g} label={gl}>{meta.pressures.filter((p) => p.group === g).map((p) => (
                <option key={p.id} value={p.id} disabled={!p.countries}>{p.label}{p.countries ? "" : " (no data yet)"}</option>))}</optgroup>))}
          </select></label>
          <label>Month <input type="month" value={month || meta.latest} min={meta.first} max={meta.latest} onChange={(e) => setMonth(e.target.value)} aria-label="Month" /></label>
          {month && <button className="link" onClick={() => setMonth("")}>Latest</button>}
          {pressure !== "count" && <ResearchNote at={`pressure.${pressure}`} />}
        </div>
        <div className="map-box">
          <WorldMap values={values} unit={pressure === "count" ? "high" : "score"} decimals={pressure === "count" ? 0 : 1} diverging={false}
            onPick={pick} selected={country ? [country] : []} />
        </div>
        <p className="caption">{pressure === "count" ? "How many of the sixteen pressures are high (well above the country's usual) in the month." : `Scored against each country's own usual: 0 is usual, 2 well above, ${meta.cap} the cap.`}{" "}
          Click a country to see its strips. Fighting is from UCDP and ACLED.</p>
      </div>

      {country && (
        <div className="card">
          <div className="card-head"><h3><Flag id={country} />Pressures and fighting: {name(country)}</h3>
            <Link className="small" href={`/entity/${country}`}>Country page →</Link></div>
          <PressuresBody entity={country} />
        </div>
      )}

      <div className="card" id="check">
        <div className="card-head">
          <h3>What came before fighting</h3>
          <CardAsk onAsk={() => openAsk({ title: "What came before fighting", parts: [{ key: "data", kind: "data", label: "League table",
            text: (check?.rows ?? []).map((r) => `${r.label}: ${times(r.ratio)} (${times(r.lo)}-${times(r.hi)}) after; ${r.before ? times(r.before.ratio) : "-"} before; ${r.months} high months, ${r.countries} countries`).join("\n") }] })} />
        </div>
        <div className="chips-row small" style={{ gap: 8 }}>
          <label>Outcome <select value={measure} onChange={(e) => setMeasure(e.target.value)} aria-label="Outcome">
            {Object.entries(meta.measures).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <label>Countries <select value={where} onChange={(e) => setWhere(e.target.value)} aria-label="Countries">
            <option value="all">All</option>
            {meta.conditions.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}</select></label>
          {cond && <span className="seg" role="group" aria-label="Which side">
            <button className={side === "yes" ? "on" : ""} aria-pressed={side === "yes"} onClick={() => setSide("yes")}>{cond.yes}</button>
            <button className={side === "no" ? "on" : ""} aria-pressed={side === "no"} onClick={() => setSide("no")}>{cond.no}</button></span>}
          {cond && <ResearchNote at={`condition.${cond.id}`} />}
        </div>
        {!check ? <p className="muted small">Working it out…</p> : check.note ? <p className="muted small">{check.note}</p> : (
          <table className="small" style={{ marginTop: 6 }}>
            <thead><tr><th>Pressure</th><th style={{ width: "34%" }}>Fighting in the 6 months after a high month, against usual</th>
              <th style={{ textAlign: "right" }}>After</th><th style={{ textAlign: "right" }}>Before</th><th style={{ textAlign: "right" }}>High months</th><th /></tr></thead>
            <tbody>{check.rows.map((r) => <CheckLine key={r.id} r={r} most={most} />)}</tbody>
          </table>)}
        <p className="caption">For each pressure: fighting in the 6 months after its high months, divided by the same country&apos;s fighting after its other months, then
          pooled over countries (each needs 3 high and 24 other months). The bar is the 80% range from resampling countries; a bar clear of 1 is marked.
          &quot;Before&quot; is the same in the 6 months before: if it is as big, fighting may be driving the pressure rather than the other way round
          (fighting raises food prices and sends refugees). {check?.where_label ? `Showing: ${check.where_label}.` : ""} Lining up is not proof of cause.</p>
      </div>

      <div className="card">
        <div className="card-head"><h3>Watch list</h3></div>
        <p className="small" style={{ margin: 0 }}>The watch list is now a view of <Link href="/stress?view=building">Stress now &gt; Building up</Link>: countries with
          3 or more pressures high and little fighting yet, with the forecast columns beside them. Every pressure is also a sortable column of the Stress now table
          (All parts), and each country&apos;s pressures are on its page under Trouble here &gt; Building up.</p>
      </div>
    </Grid>
  );
}

function CheckLine({ r, most }: { r: CheckRow; most: number }) {
  // a log scale from 1/most to most, 1 in the middle
  const x = (v: number) => 50 + 50 * Math.max(-1, Math.min(1, Math.log(v) / Math.log(most)));
  const up = r.ratio >= 1;
  return (
    <tr style={r.id === "count3" ? { fontWeight: 600 } : undefined}>
      <td>{r.label}</td>
      <td>
        <span style={{ position: "relative", display: "block", height: 12, background: "var(--surface-2, #eee)", borderRadius: 2 }}
          title={`${times(r.ratio)} (80% range ${times(r.lo)} to ${times(r.hi)})`}>
          <i style={{ position: "absolute", top: 3, bottom: 3, left: `${x(r.lo)}%`, width: `${Math.max(1, x(r.hi) - x(r.lo))}%`,
            background: r.clear ? (up ? "var(--bad, #c8371e)" : "var(--good, #2e7d32)") : "var(--ink-3, #999)", opacity: 0.45, borderRadius: 2 }} />
          <i style={{ position: "absolute", top: 0, bottom: 0, left: `calc(${x(r.ratio)}% - 2px)`, width: 4, background: r.clear ? (up ? "var(--bad, #c8371e)" : "var(--good, #2e7d32)") : "var(--ink-2, #555)", borderRadius: 2 }} />
          <i style={{ position: "absolute", top: -2, bottom: -2, left: "50%", width: 1, background: "var(--ink-3, #999)" }} />
        </span>
      </td>
      <td className="mono" style={{ textAlign: "right" }}>{times(r.ratio)}{r.clear ? "" : "?"}</td>
      <td className="mono muted" style={{ textAlign: "right" }}>{r.before ? times(r.before.ratio) : "–"}</td>
      <td style={{ textAlign: "right" }}>{r.months.toLocaleString()} <span className="muted">in {r.countries}</span></td>
      <td><ResearchNote at={r.research} /></td>
    </tr>
  );
}
