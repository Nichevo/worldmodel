"use client";

import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import EChart from "@/components/EChart";
import Fold from "@/components/Fold";
import { openAsk } from "@/lib/ai";
import { api, type PressureImpact, type PressurePatterns } from "@/lib/api";
import { cssVar } from "@/lib/colors";
import { useEntityNames } from "@/lib/flags";
import { compact, countText, dayText, plainText } from "@/lib/format";
import { backIn, MIN_SHIPS, pct, tone, weeksText } from "@/lib/pressure";
import { useRows } from "@/lib/rows";

// Transport > Port pressure > What has hit ports: every clear fall in ships since 2019 when something happened there,
// most ships lost first, beside what usually happens to ships after that kind of event.

const ask = (title: string, label: string, text: string) => openAsk({ title, parts: [{ key: title, kind: "data", label, text }] });

export default function PortHits({ onPlace }: { onPlace: (key: string) => void }) {
  const [hits, setHits] = useState<PressureImpact[] | null>(null);
  const [p, setP] = useState<PressurePatterns | null>(null);
  const [kind, setKind] = useState("");
  const [since, setSince] = useState(2019);
  const [find, setFind] = useState("");
  const name = useEntityNames();
  useEffect(() => {
    api.pressureImpacts({ limit: 2000 }).then(setHits).catch(() => setHits([]));
    api.pressurePatterns().then(setP).catch(() => setP({ curves: [], resilience: [], weeks_before: 4 }));
  }, []);
  const kinds = useMemo(() => {
    const n = new Map<string, { name: string; n: number }>();
    for (const h of hits ?? []) n.set(h.hazard, { name: h.hazard_name, n: (n.get(h.hazard)?.n ?? 0) + 1 });
    return [...n].sort((a, b) => b[1].n - a[1].n);
  }, [hits]);
  const words = plainText(find);
  const shown = useMemo(() => (hits ?? []).filter((h) => (!kind || h.hazard === kind) && +h.start_date.slice(0, 4) >= since
    && (!words || plainText(`${h.title} ${h.also.map((a) => a.title).join(" ")} ${h.place_name} ${h.entity_id ? name(h.entity_id) : ""}`).includes(words))), [hits, kind, since, words, name]);
  const { rows, more } = useRows(shown, { step: 15, what: "hits", again: `${kind}|${since}|${words}` });
  if (!hits || !p) return <div className="card"><p className="muted">Loading…</p></div>;
  if (!hits.length) return <div className="card"><h3>What has hit ports since 2019</h3><p className="small muted">No clear hits stored yet. They come with a refresh.</p></div>;
  const many = (id: string, one: string) => p.curves.find((c) => c.hazard === id)?.name ?? one;
  return (
    <div className="card">
      <div className="card-head"><h3>What has hit ports since 2019</h3>
        <CardAsk onAsk={() => ask("Biggest hits to ports", "Event, place, worst week, calls lost, back in",
          shown.slice(0, 60).map((r) => `${dayText(r.start_date)} ${r.title}\t${r.place_name}\t${r.worst_pct}%\t${r.lost_calls}\t${backIn(r)}`).join("\n"))} /></div>
      <div className="chips-row small">
        <button className={`chip${!kind ? " on" : ""}`} aria-pressed={!kind} onClick={() => setKind("")}>All {countText(hits.length)}</button>
        {kinds.map(([id, k]) => <button key={id} className={`chip${kind === id ? " on" : ""}`} aria-pressed={kind === id} onClick={() => setKind(kind === id ? "" : id)}>{many(id, k.name)} {k.n}</button>)}
        <input type="search" placeholder="Find an event, port or country" value={find} onChange={(e) => setFind(e.target.value)} aria-label="Find an event, port or country" style={{ width: 230 }} />
        <label>Since <select value={since} onChange={(e) => setSince(Number(e.target.value))}>
          {Array.from({ length: new Date().getFullYear() - 2018 }, (_, i) => 2019 + i).map((y) => <option key={y} value={y}>{y}</option>)}</select></label>
      </div>
      <div className="hits">
        <div>
          {shown.length ? (
            <div style={{ overflowX: "auto" }}><table className="small fits"><thead><tr><th>Event</th><th>Where</th><th className="num">Worst week</th><th className="num">Ships lost</th>
              <th className="num hide-narrow">Tonnes lost</th><th className="num">Back in</th></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.impact_id}><td>{r.title}<div className="muted">{dayText(r.start_date)}{r.also.length ? <span title={r.also.map((a) => `${a.title}, ${dayText(a.start_date)}`).join("\n")}> and {r.also.length === 1 ? r.also[0].title : `${r.also.length} other events`}</span> : null}</div></td>
                  <td><button className="link" onClick={() => onPlace(`${r.place_kind}:${r.place_id}`)}>{r.place_name}</button>{r.entity_id && r.place_kind === "port" ? <div className="muted">{name(r.entity_id)}</div> : null}</td>
                  <td className={`num ${tone(r.worst_pct)}`}>{pct(r.worst_pct)}</td>
                  <td className="num">{r.lost_calls == null ? "" : countText(Math.max(0, r.lost_calls))}</td>
                  <td className="num hide-narrow">{r.lost_tonnes == null ? "" : compact(Math.max(0, r.lost_tonnes))}</td>
                  <td className="num">{backIn(r)}</td></tr>))}</tbody></table></div>
          ) : <p className="small muted">No clear hits for these choices.</p>}
          {more}
        </div>
        <Usually p={p} kind={kind} onKind={setKind} />
      </div>
      <p className="caption">Clear hits only: places with {MIN_SHIPS} or more ships a week, a fall of 20% or more, and well outside the place&apos;s own ups and downs. Ships lost add up until two
        weeks are back within 10% of expected; where they never came back within six months, only the event and the month after it count.</p>
      <Fold head={<span className="small">How fast each port gets back</span>}><Fastest p={p} /></Fold>
    </div>
  );
}

// The average hit of each kind, week by week. With a kind picked: its own line and the middle half of its hits.
function Usually({ p, kind, onKind }: { p: PressurePatterns; kind: string; onKind: (k: string) => void }) {
  const f = p.curves.find((c) => c.hazard === kind);
  const option = useMemo(() => () => {
    const colours = ["--series-1", "--series-2", "--series-3", "--series-4", "--series-5", "--series-6", "--series-7", "--series-8"];
    const x = (k: number) => k - p.weeks_before, line = (v: (number | null)[]) => v.map((y, k) => [x(k), y == null ? null : +(y * 100).toFixed(1)]).filter(([k]) => k! >= 0);
    const drawn = f ? [f] : p.curves.slice(0, 5);
    return {
      tooltip: { trigger: "axis", valueFormatter: (v: unknown) => (typeof v === "number" ? `${Math.round(v)}%` : "") },
      legend: f ? undefined : { top: 0, textStyle: { color: cssVar("--ink-2") }, type: "scroll" },
      grid: { left: 44, right: 12, top: f ? 28 : 56, bottom: 36 },
      xAxis: { type: "value", name: "weeks after it began", nameLocation: "middle", nameGap: 22, min: 0, max: 16, axisLabel: { color: cssVar("--ink-2") } },
      yAxis: { type: "value", name: "% of expected", min: (v: { min: number }) => Math.min(60, Math.floor(v.min / 10) * 10), axisLabel: { color: cssVar("--ink-2") }, splitLine: { lineStyle: { color: cssVar("--border") } } },
      series: [
        ...(f ? [
          { type: "line", stack: "half", data: line(f.p25), showSymbol: false, lineStyle: { opacity: 0 }, silent: true, tooltip: { show: false } },
          { type: "line", stack: "half", data: line(f.p75.map((v, k) => (v == null || f.p25[k] == null ? null : v - f.p25[k]!))), showSymbol: false, lineStyle: { opacity: 0 },
            areaStyle: { color: cssVar("--ink-2"), opacity: 0.14 }, silent: true, tooltip: { show: false } }] : []),
        ...drawn.map((c) => { const color = cssVar(colours[p.curves.indexOf(c) % colours.length]);
          return { type: "line", name: c.name, data: line(c.mean), showSymbol: false, lineStyle: { width: 2, color }, itemStyle: { color } }; }),
      ],
    } as never;
  }, [p, f]);
  if (!p.curves.length) return null;
  return (
    <div>
      <h4>What usually happens to the ships{f ? ` after ${f.name.toLowerCase()}` : ""}</h4>
      <EChart height={260} label="Average ships against expected, by kind of event" option={option} />
      {f ? <p className="small">The middle one of {countText(f.n)}: <b className={tone(f.worst_median)}>{pct(f.worst_median)}</b> in the worst week{f.recover_median == null ? "" : <>, back in <b>{weeksText(f.recover_median)}</b></>}.
        {f.not_recovered ? ` ${countText(f.not_recovered)} were not back within six months.` : ""} The band is the middle half of them.</p> : (
        <table className="small click-rows fits"><thead><tr><th>Kind</th><th className="num">Hits</th><th className="num">Worst week</th><th className="num">Back in</th></tr></thead>
          <tbody>{p.curves.map((c) => (
            <tr key={c.hazard} onClick={() => onKind(c.hazard)}><td><button className="link">{c.name}</button></td><td className="num">{countText(c.n)}</td><td className={`num ${tone(c.worst_median)}`}>{pct(c.worst_median)}</td>
              <td className="num">{c.recover_median == null ? "over 6 months" : weeksText(c.recover_median)}</td></tr>))}</tbody></table>)}
    </div>
  );
}

function Fastest({ p }: { p: PressurePatterns }) {
  const name = useEntityNames();
  const ranked = p.resilience.filter((r) => r.events >= 2 && r.kind === "port");
  if (!ranked.length) return <p className="small muted">No port has had two clear hits yet.</p>;
  const table = (title: string, rows: PressurePatterns["resilience"]) => (
    <table className="small fits"><thead><tr><th>{title}</th><th className="num">Hits</th><th className="num">Back in</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.id}><td>{r.name} <span className="muted">{r.entity_id ? name(r.entity_id) : ""}</span></td><td className="num">{r.events}</td>
          <td className="num">{r.recover_median == null ? "over 6 months" : weeksText(r.recover_median)}</td></tr>))}</tbody></table>);
  const half = Math.min(10, Math.ceil(ranked.length / 2));
  return (
    <>
      <div className="two-col">{table("Fastest", ranked.slice(0, half))}{table("Slowest", [...ranked].reverse().slice(0, Math.min(half, ranked.length - half)))}</div>
      <p className="caption">Ports with two or more clear hits since 2019, by the middle time to get back. Bigger ports often have more ways to catch up.</p>
    </>
  );
}
