"use client";

import Flag from "@/components/Flag";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import Beside from "@/components/Beside";
import Grid from "@/components/Grid";
import Help from "@/components/Help";
import WorldMap from "@/components/WorldMapLazy";
import type { Scale } from "@/components/WorldMap";
import { CW_COLOR, CW_LABEL, monthDetail } from "@/components/CrisisWatchCard";
import { osintApi, type OsintCwMonth } from "@/lib/osint";
import { api, type CrisisWatchMonth } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { dayText, plainText } from "@/lib/format";
import { mapLayersHref } from "@/lib/workspace";

// CrisisWatch on a world map, a month at a time: drag the slider through the months since 2003.
const ORDER = ["deteriorated", "risk_alert", "unchanged", "improved", "resolution_opportunity"];

type Row = CrisisWatchMonth["rows"][number];

// A month's text runs to a page for each country: its first sentence is the summary, and each later one that says
// what happened next begins a paragraph of its own ("Govt 2 Nov banned…").
const sentences = (t: string | null | undefined) => (t ?? "").replace(/ \./g, ".").split(/(?<=[a-z0-9)”"’%][.!?]) (?=[A-Z“"‘])/).filter(Boolean);
const firstLine = (t: string | null | undefined) => sentences(t)[0] ?? "";
function paragraphs(t: string | null | undefined): string[] {
  const [first, ...rest] = sentences(t);
  const out: string[] = [];
  rest.forEach((x, i) => { if (i % 3 === 0) out.push(x); else out[out.length - 1] += ` ${x}`; });
  return first ? [first, ...out] : [];
}

function CrisisWatchPage() {
  const router = useRouter();
  const params = useSearchParams();
  const [data, setData] = useState<CrisisWatchMonth | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [month, setMonth] = useState<string | undefined>(params.get("m") ?? undefined);
  const [pick, setPick] = useState<string | null>(null);
  const [only, setOnly] = useState<string | null>(null);
  const [find, setFind] = useState("");
  const [detail, setDetail] = useState<OsintCwMonth | null>(null);
  useEffect(() => {
    let live = true;
    api.crisiswatch(month).then((d) => live && setData(d)).catch((e) => live && setError(String(e.message || e)));
    return () => { live = false; };
  }, [month]);
  useEffect(() => {
    let live = true;
    if (data?.month) osintApi.cwMonth(data.month).then((d) => live && setDetail(d)).catch(() => live && setDetail(null));
    return () => { live = false; };
  }, [data?.month]);
  // Scores -2..2 (deteriorated .. resolution opportunity), one colour each.
  const scale: Scale = useMemo(() => ({ breaks: [-1.5, -0.5, 0.5, 1.5],
    colors: ORDER.map((k) => cssVar(CW_COLOR[k].slice(4, -1))) }), []);
  if (error) return <p className="error">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  if (!data.months.length) {
    return (
      <div>
        <h1>CrisisWatch</h1>
        <p>No CrisisWatch months stored yet. Run <code>.\refresh.bat</code> (Settings: CrisisWatch must be on), or save a month&apos;s page from
          crisisgroup.org/crisiswatch into <code>var\manual\crisiswatch</code> and run <code>.\load.bat</code>.</p>
      </div>
    );
  }
  const key = (r: Row) => r.entity_id + (r.place ?? "");
  const count = (k: string) => data.rows.filter((r) => r.subkind === k).length;
  const ordered = [...data.rows].sort((a, b) => ORDER.indexOf(a.subkind) - ORDER.indexOf(b.subkind) || a.name.localeCompare(b.name));
  const shown = ordered.filter((r) => (!only || r.subkind === only) && (!find || plainText(r.name).includes(plainText(find))));
  const here = ordered.find((r) => key(r) === pick) ?? ordered[0] ?? null; // the same country as the months go by, else the first
  const recorded = here ? detail?.countries[here.entity_id] : undefined;
  const i = data.months.indexOf(data.month ?? "");
  const values = data.rows.map((r) => ({ entity_id: r.entity_id, value: r.score, status: "E" }));
  const go = (m: string) => { setMonth(m); router.replace(`/crisiswatch?m=${m}`, { scroll: false }); };
  return (
    <Grid>
      <div className="title-row">
        <h1>CrisisWatch</h1> <Help note="crisiswatch" />
      </div>
      <div className="chips-row small">
        <button onClick={() => i > 0 && go(data.months[i - 1])} disabled={i <= 0} aria-label="Month before">◀</button>
        <input type="range" min={0} max={data.months.length - 1} value={i} onChange={(e) => go(data.months[+e.target.value])}
          aria-label="Month" style={{ flex: 1, minWidth: 200 }} />
        <button onClick={() => i < data.months.length - 1 && go(data.months[i + 1])} disabled={i >= data.months.length - 1} aria-label="Month after">▶</button>
        <b>{dayText(data.month)}</b>
        <span className="muted">{data.months.length} months, {dayText(data.months[0])} to {dayText(data.months[data.months.length - 1])}</span>
      </div>
      <Beside name="Countries rated" head={<>
        <input type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder="Find a country" aria-label="Find a country" />
        <div className="chips-row small" role="group" aria-label="Rating">
          {ORDER.filter((k) => count(k)).map((k) => <button key={k} className={`chip${only === k ? " on" : ""}`} aria-pressed={only === k} onClick={() => setOnly(only === k ? null : k)}>
            <i className="dot" style={{ background: CW_COLOR[k] }} /> {CW_LABEL[k]} {count(k)}</button>)}
        </div>
      </>} list={!shown.length ? <p className="small muted">None this month.</p> :
        <table className="small click-rows fits"><tbody>{shown.map((r) => (
          <tr key={key(r)} className={here && key(here) === key(r) ? "on" : ""} onClick={() => setPick(key(r))}>
            <td><i className="dot" style={{ background: CW_COLOR[r.subkind] }} title={CW_LABEL[r.subkind]} /> <button className="link"><Flag id={r.entity_id} />{r.name}</button>
              <div className="ink-2 two-lines">{r.place ? `${r.place}. ` : ""}{firstLine(r.detail)}</div></td>
          </tr>))}</tbody></table>}>
        <div className="card">
          <div className="map-box beside-map" style={{ height: 420 }}>
            <WorldMap fill values={values} unit="" decimals={0} diverging scale={scale} hideScale selected={here ? [here.entity_id] : []}
              onPick={(iso3) => { const r = ordered.find((x) => x.entity_id === iso3); if (r) { setPick(key(r)); setOnly(null); setFind(""); } }}
              legend={ORDER.map((k) => ({ label: CW_LABEL[k], color: cssVar(CW_COLOR[k].slice(4, -1)), shape: "dot" as const }))} />
          </div>
          <p className="caption">Grey land was not rated that month. <Link href={mapLayersHref("34w", `${data.month}-01~${new Date(Date.UTC(+data.month!.slice(0, 4), +data.month!.slice(5, 7), 0)).toISOString().slice(0, 10)}`)}>This month&apos;s fighting and unrest on the map</Link></p>
        </div>
        {here && <div className="card">
          <h3><Flag id={here.entity_id} />{here.name}{here.place ? <span className="muted small"> {here.place}</span> : null} <span className="small" style={{ color: CW_COLOR[here.subkind] }}>{CW_LABEL[here.subkind] ?? here.subkind}</span></h3>
          {paragraphs(here.detail).map((t, i) => <p key={i} className={i ? "small" : undefined}>{t}</p>)}
          {recorded && <p className="small ink-2">Recorded that month: {monthDetail(recorded) || "nothing in the event sources"}.
            {recorded.mismatch ? <> <b>Worth a second look: {recorded.mismatch.toLowerCase()}.</b></> : null}</p>}
          <p className="small"><Link href={`/entity/${here.entity_id}#crisiswatch`}>{here.name}&apos;s ratings over the years</Link>{here.url && <> · <a href={here.url} target="_blank" rel="noreferrer">On crisisgroup.org</a></>}</p>
        </div>}
      </Beside>
      <p className="caption">International Crisis Group, CrisisWatch. An entry covering two countries (Israel/Palestine, say) shows on both. Recorded that month: what UCDP, ACLED, the
        internet-outage monitors and OpenSanctions hold; &quot;worth a second look&quot; marks a rating that points the other way from the recorded violence against the three months before.</p>
    </Grid>
  );
}

export default function Page() {
  return <Suspense fallback={<p className="muted">Loading…</p>}><CrisisWatchPage /></Suspense>;
}
