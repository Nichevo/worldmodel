"use client";

// "The 17 rare earths" style card (contract sector_elements.yaml): the kinds of element, one row
// per element with its uses, origin, export rule and catch, filters, a side panel with a longer
// note, and the yearly oxide price where USGS gives one.

import { useEffect, useState } from "react";
import type { SectorElement, SectorElements as Elements } from "@/lib/api";
import { WithTerms } from "@/components/SectorExplain";
import { dayText } from "@/lib/format";

type Terms = { term: string; text: string }[];

function Spark({ s }: { s: [number, number][] }) {
  if (s.length < 2) return null;
  const vals = s.map(([, v]) => v);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const w = 64, h = 16;
  const pts = s.map(([, v], i) => `${(i / (s.length - 1)) * w},${h - ((v - lo) / (hi - lo || 1)) * (h - 2) - 1}`).join(" ");
  return <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true"><polyline points={pts} fill="none" stroke="currentColor" strokeWidth={1.3} /></svg>;
}

const money = (v: number) => (v >= 100 ? `$${Math.round(v).toLocaleString()}` : `$${v.toFixed(v >= 10 ? 0 : 1)}`);

function Price({ x }: { x: SectorElement }) {
  if (!x.prices.length) return null;
  const [y, v] = x.prices[x.prices.length - 1];
  return (
    <div className="el-price small" title={`${x.name} oxide in China, yearly average (USGS): ${x.prices.map(([a, b]) => `${a} ${money(b)}`).join(", ")}`}>
      <Spark s={x.prices} /> <b>{money(v)}/kg</b> <span className="muted">{y}</span>
    </div>
  );
}

const FILTERS: { key: string; label: string; test: (x: SectorElement) => boolean }[] = [
  { key: "all", label: "All", test: () => true },
  { key: "light", label: "Light", test: (x) => x.group === "light" },
  { key: "heavy", label: "Heavy", test: (x) => x.group === "heavy" },
  { key: "licence", label: "China licence needed", test: (x) => x.rule === "licence" },
  { key: "magnet", label: "Used in magnets", test: (x) => !!x.magnet },
];

export function SectorElementsCard({ e, terms }: { e: Elements; terms: Terms }) {
  const [filter, setFilter] = useState("all");
  const [open, setOpen] = useState<SectorElement | null>(null);
  const group = Object.fromEntries(e.groups.map((g) => [g.key, g]));
  const rule = Object.fromEntries(e.rules.map((r) => [r.key, r]));
  const shown = e.elements.filter(FILTERS.find((f) => f.key === filter)!.test);
  useEffect(() => {
    if (!open) return;
    const esc = (ev: KeyboardEvent) => { if (ev.key === "Escape") setOpen(null); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [open]);
  const usedRules = e.rules.filter((r) => e.elements.some((x) => x.rule === r.key && r.key !== "untraded"));
  return (
    <div className="card el-card" id="elements">
      <h3>{e.title}</h3>
      <p className="ink-2" style={{ marginTop: 0 }}><WithTerms text={e.intro} terms={terms} /></p>
      <div className="el-groups">
        {e.groups.map((g) => (
          <div key={g.key}><span className={`el-chip g-${g.key}`}>{g.name}</span><p className="small"><WithTerms text={g.text} terms={terms} /></p></div>
        ))}
      </div>
      <div className="el-bar small">
        <span className="muted">Show</span>
        {FILTERS.map((f) => (
          <button key={f.key} className={`chip${filter === f.key ? " on" : ""}`} aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>
            {f.label}{f.key === "all" ? ` ${e.elements.length}` : ` (${e.elements.filter(f.test).length})`}
          </button>
        ))}
        <span className="el-key">
          <span className="muted">China rule:</span>
          {usedRules.map((r) => <span key={r.key} className={`el-chip r-${r.key}`} title={r.note}>{r.name}</span>)}
        </span>
      </div>
      <div className="table-scroll">
        <table className="el-table">
          <thead><tr>
            <th scope="col">Element</th><th scope="col">Group</th><th scope="col">What it is</th><th scope="col">Main uses</th>
            <th scope="col">Where it comes from</th><th scope="col">China export rule</th><th scope="col">Watch out for</th>
          </tr></thead>
          <tbody>
            {shown.map((x) => (
              <tr key={x.sym}>
                <th scope="row">
                  <button className="link el-name" onClick={() => setOpen(x)} title={`More on ${x.name}`}>
                    <b>{x.sym}</b> <span className="muted">{x.z}</span><br />{x.name}
                  </button>
                  <Price x={x} />
                </th>
                <td><span className={`el-chip g-${x.group}`}>{x.group === "other" ? "Other" : group[x.group]?.name ?? x.group}</span>
                  {x.group_note ? <div className="caption">{x.group_note}</div> : null}</td>
                <td>{x.what}</td>
                <td><WithTerms text={x.uses} terms={terms} /></td>
                <td>{x.from}</td>
                <td><span className={`el-chip r-${x.rule}`} title={rule[x.rule]?.note}>{rule[x.rule]?.short ?? x.rule}</span></td>
                <td>{x.watch}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="el-notes">
        <div>
          <h4>Things true of all of them</h4>
          <ul className="small">{e.common.map((c) => <li key={c.title}><b>{c.title}.</b> <WithTerms text={c.text} terms={terms} /></li>)}</ul>
        </div>
        <div>
          <h4>Figures we have for each element</h4>
          <ul className="small">{e.figures.map((c) => <li key={c.title}><b>{c.title}</b>{/^[a-z]/.test(c.text) ? " " : ": "}{c.text}</li>)}</ul>
        </div>
      </div>
      <p className="caption">Written by hand, rough and rounded. Click an element for more. {e.checked ? `China's export rules checked ${dayText(e.checked)}.` : ""}</p>
      {open ? (
        <aside className="el-panel" role="dialog" aria-label={open.name}>
          <div className="el-panel-head">
            <h3><b>{open.sym}</b> {open.name} <span className="muted small">atomic number {open.z}</span></h3>
            <button className="link" onClick={() => setOpen(null)} aria-label="Close">✕</button>
          </div>
          <p><span className={`el-chip g-${open.group}`}>{group[open.group]?.name}</span>{" "}
            <span className={`el-chip r-${open.rule}`}>{rule[open.rule]?.name}</span></p>
          {open.more ? <p>{open.more}</p> : null}
          <p className="small"><b>Uses.</b> {open.uses}</p>
          <p className="small"><b>From.</b> {open.from}</p>
          <p className="small"><b>Watch out for.</b> {open.watch}</p>
          <p className="small"><b>China&apos;s rule.</b> {rule[open.rule]?.note}</p>
          {open.prices.length ? (
            <div className="small"><b>Oxide price in China, yearly average (USGS)</b>
              <table className="el-mini"><tbody>{open.prices.map(([y, v]) => <tr key={y}><td>{y}</td><td>{money(v)} per kg</td></tr>)}</tbody></table>
            </div>
          ) : <p className="caption">No free yearly price for {open.name.toLowerCase()}.</p>}
          <p className="small"><a href={`https://en.wikipedia.org/wiki/${open.name}`} target="_blank" rel="noreferrer">{open.name} on Wikipedia</a></p>
        </aside>
      ) : null}
    </div>
  );
}
