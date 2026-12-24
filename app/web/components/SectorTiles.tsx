"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import SectorFindResults from "@/components/SectorFind";
import { api, type SectorCard, type SectorList, type SectorOverview } from "@/lib/api";
import { sparkPath } from "@/lib/look";
import { change, groupVar, priceName } from "@/lib/prices";
import { money } from "@/lib/sectors";
import { saveSettings, useSettings } from "@/lib/settings";

// Every sector as a card with its own figures: world exports, its price, who makes the most and where New Zealand
// stands. "Its steps" opens the chain from raw material to product. Sectors can be hidden, one or a whole group.

const ord = (k: number) => {
  const s = ["th", "st", "nd", "rd"], v = k % 100;
  return `${k}${s[(v - 20) % 10] ?? s[v] ?? s[0]}`;
};
const short = (v: number) => money(v).replace("US$ ", "$").replace(" trillion", " trn").replace(" billion", " bn").replace(" million", " m");
export const pctSince = (now: number, then: number) => (then ? Math.round(100 * (now / then - 1)) : null);

export function Spark({ values, w = 88, h = 24, color }: { values: number[]; w?: number; h?: number; color: string }) {
  const d = sparkPath(values.map((v, i) => [i, v] as [number, number]), w, h);
  if (!d) return <svg width={w} height={h} aria-hidden="true" />;
  const end = d.split(/[ML]/).filter(Boolean).at(-1)!.split(",").map(Number);
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label="Last five years">
      <path d={d} fill="none" stroke={color} strokeWidth={1.6} strokeLinejoin="round" />
      <circle cx={end[0]} cy={end[1]} r={2.3} fill={color} />
    </svg>
  );
}

const SORTS = { group: "By group", trade: "Biggest trade", growth: "Fastest growing trade", move: "Biggest price move a year",
  concentrated: "Most concentrated", nz: "New Zealand's share" } as const;
type Own = SectorOverview["sectors"][string] | undefined;

// Filter chips for the sector tiles: one per group, plus New Zealand's own sectors.
function GroupFilter({ groups, grp, setGrp, nzOnly, setNzOnly, shown }: { groups: Record<string, string>;
  grp: string | null; setGrp: (g: string | null) => void; nzOnly: boolean; setNzOnly: (v: boolean) => void; shown: number }) {
  return (
    <div className="chips-row small sx-filter" role="group" aria-label="Filter sectors">
      <button className={`chip${!grp ? " on" : ""}`} aria-pressed={!grp} onClick={() => setGrp(null)}>All</button>
      {Object.entries(groups).map(([g, name]) => (
        <button key={g} className={`chip${grp === g ? " on" : ""}`} aria-pressed={grp === g} style={{ ["--sg" as string]: groupVar(g) }}
          onClick={() => setGrp(grp === g ? null : g)}>{name}</button>
      ))}
      <button className={`chip${nzOnly ? " on" : ""}`} aria-pressed={nzOnly} onClick={() => setNzOnly(!nzOnly)}
        title="Only sectors where New Zealand has its own players">NZ only</button>
      <span className="muted">{shown} shown</span>
    </div>
  );
}

function Tile({ s, o, group, openPrices, onHide }: { s: SectorCard; o: Own; group: string; openPrices: (ids: string[]) => void; onHide: () => void }) {
  const color = groupVar(s.group);
  const tr = o?.trade, mk = o?.makers;
  const tc = tr ? change(pctSince(tr.value, tr.then)) : null;
  const pc = o?.price ? change(o.price.y1) : null;
  return (
    <div className="card sx-tile" style={{ ["--sg" as string]: color }}>
      <span className="stripe" />
      <div className="hd">
        <Link href={`/sectors/${s.id}`}>{s.name}</Link>
        {group ? <span className="grp">{group}</span> : null}
        <span className="tools">
          {s.nz ? <span className="sector-nz" title="New Zealand has its own players in this sector">NZ</span> : null}
          <button className="link small" onClick={onHide} title={s.hidden ? "Show this sector in the list again" : "Leave this sector off the list (Settings keeps the choice)"}>{s.hidden ? "Show" : "Hide"}</button>
        </span>
      </div>
      <div className="two">
        <div>
          <div className="k">World exports{tr ? `, ${tr.year}` : ""}</div>
          <div className="n">{tr ? short(tr.value) : "–"}</div>
          {tr && tc ? <div className="k"><span className={tc.cls}>{tc.text}</span> since {tr.since}</div> : null}
        </div>
        <div>
          {o?.price ? (
            <button className="link" style={{ padding: 0, textAlign: "left" }} onClick={() => openPrices([o.price!.id])} title="Open on the Commodity prices tab">
              <div className="k">{priceName(o.price.name)}, 5 years</div>
              <Spark values={o.price.spark} w={120} h={22} color={color} />
              {pc ? <div className="k"><span className={pc.cls}>{pc.text}</span> on a year</div> : null}
            </button>
          ) : <div className="k">No price series</div>}
        </div>
      </div>
      {mk && mk.rows.length ? (
        <div className="makers">
          <span className="k">Who makes the most ({mk.stage.toLowerCase()}, {mk.year})</span>
          <span className="stack">
            {mk.rows.map((r, i) => <span key={r.entity_id} style={{ width: `${r.share ?? 0}%`, opacity: [1, 0.62, 0.36][i] }} />)}
          </span>
          <span>{mk.rows.map((r) => `${r.name} ${r.share}%`).join(", ")}</span>
        </div>
      ) : null}
      {o?.nz ? <div className="nzline">New Zealand: {ord(o.nz.rank)} of {o.nz.of} {o.nz.what === "exports" ? "sellers" : "makers"} of {o.nz.stage.toLowerCase()}, {o.nz.share.toFixed(1)}% of the world</div> : null}
      <details className="small">
        <summary>Its steps ({s.stages.length})</summary>
        <ol className="sector-chain">
          {s.stages.map((st) => (
            <li key={st.id}>
              <b>{st.name}</b>
              {st.production ? <span className="ink-2"> · made most in {st.production.top_name} ({st.production.top_share}%, {st.production.year})</span> : null}
              {st.exports ? <span className="ink-2"> · trade {money(st.exports.total)}, {st.exports.top_name} sells {st.exports.top_share}%</span> : null}
            </li>
          ))}
        </ol>
        {s.feeds ? <p className="caption">Feeds: {s.feeds}</p> : null}
      </details>
    </div>
  );
}

export default function SectorTiles({ list, focus, openPrices }: { list: SectorList; focus?: string; openPrices: (ids: string[]) => void }) {
  const s = useSettings();
  const [d, setD] = useState<SectorOverview["sectors"]>({});
  const [q, setQ] = useState("");
  const [grp, setGrp] = useState<string | null>(focus && list.groups[focus] ? focus : null); // the group chosen on the overview
  const [nzOnly, setNzOnly] = useState(false);
  const [sort, setSort] = useState<keyof typeof SORTS>("group");
  const [showHidden, setShowHidden] = useState(false);
  useEffect(() => { setGrp(focus && list.groups[focus] ? focus : null); }, [focus, list]);
  useEffect(() => { api.sectorsOverview().then((o) => setD(o.sectors)).catch(() => {}); }, []); // without figures the cards still show
  const hidden = useMemo(() => new Set((s.sectors_hidden || "").split(",").filter(Boolean)), [s.sectors_hidden]);
  const save = (ids: Set<string>) => saveSettings({ sectors_hidden: [...ids].join(",") });
  const toggle = (id: string) => {
    const next = new Set(hidden);
    if (next.has(id)) next.delete(id); else next.add(id);
    save(next);
  };
  // A whole group at once (say, food): hides every sector in it, or shows them all again.
  const inGroup = (g: string) => list.sectors.filter((x) => x.group === g).map((x) => x.id);
  const toggleGroup = (g: string) => {
    const ids = inGroup(g), next = new Set(hidden), allHidden = ids.every((id) => next.has(id));
    ids.forEach((id) => (allHidden ? next.delete(id) : next.add(id)));
    save(next);
  };
  const shown = useMemo(() => {
    const words = q.trim().toLowerCase();
    const rows = list.sectors.map((x) => ({ ...x, hidden: hidden.has(x.id) })).filter((x) => (showHidden || !x.hidden) && (!grp || x.group === grp) && (!nzOnly || x.nz)
      && (!words || `${x.name} ${x.feeds} ${x.stages.map((t) => t.name).join(" ")}`.toLowerCase().includes(words)));
    const by: Record<Exclude<keyof typeof SORTS, "group">, (o: Own) => number> = {
      trade: (o) => o?.trade?.value ?? 0,
      growth: (o) => (o?.trade ? pctSince(o.trade.value, o.trade.then) ?? -999 : -999),
      move: (o) => Math.abs(o?.price?.y1 ?? 0),
      concentrated: (o) => o?.makers?.rows[0]?.share ?? 0,
      nz: (o) => o?.nz?.share ?? 0,
    };
    return sort === "group" ? rows : rows.sort((a, b) => by[sort](d[b.id]) - by[sort](d[a.id]));
  }, [d, list, hidden, showHidden, q, grp, nzOnly, sort]);
  const tiles = (rows: SectorCard[]) => (
    <div className="sx-tiles">{rows.map((x) => <Tile key={x.id} s={x} o={d[x.id]} group={sort === "group" ? "" : list.groups[x.group]} openPrices={openPrices} onHide={() => toggle(x.id)} />)}</div>
  );
  return (
    <>
      <div className="chips-row small">
        <input type="search" placeholder="Find a sector or product" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Find a sector" />
        <label>Sort <select value={sort} onChange={(e) => setSort(e.target.value as keyof typeof SORTS)}>
          {Object.entries(SORTS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        {hidden.size ? <label><input type="checkbox" checked={showHidden} onChange={(e) => setShowHidden(e.target.checked)} /> Show the {hidden.size} hidden</label> : null}
      </div>
      <GroupFilter groups={list.groups} grp={grp} setGrp={setGrp} nzOnly={nzOnly} setNzOnly={setNzOnly} shown={shown.length} />
      <SectorFindResults q={q} />
      {sort !== "group" ? tiles(shown) : Object.entries(list.groups).map(([g, name]) => {
        const here = shown.filter((x) => x.group === g);
        if (!here.length) return null;
        const allHidden = inGroup(g).every((id) => hidden.has(id));
        return (
          <section key={g} id={`group-${g}`}>
            <h2>{name} <button className="link small" onClick={() => toggleGroup(g)} title="Hidden sectors stay loaded and keep their trade figures; they are only left off this list">
              {allHidden ? "Show this group" : "Hide this group"}</button></h2>
            {tiles(here)}
          </section>
        );
      })}
    </>
  );
}
