"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Help from "@/components/Help";
import { api, type MineralLeader, type MineralLeaders } from "@/lib/api";
import { openAsk } from "@/lib/ai";

// Who leads each mineral: one waffle per mineral (100 squares, 1 square = 1% of world
// output), filled with the leading country's share. The country leading the most
// minerals (or one picked from the count row) gets its own colour; any other leader
// shares a second colour, as in the USGS Mineral Commodity Summaries picture.

const WHAT: Record<string, string> = { mine: "mine output", smelter: "smelter output", refinery: "refinery output", plant: "plant output" };
const what = (m: MineralLeader) => `of world ${WHAT[m.what] ?? "output"}`;

function Waffle({ share, tone, label }: { share: number; tone: "pick" | "other"; label: string }) {
  const filled = Math.round(share);
  // filled from the bottom row up, left to right, like a glass filling
  const cells = Array.from({ length: 100 }, (_, i) => {
    const row = 9 - Math.floor(i / 10), col = i % 10;
    return { x: col * 10, y: row * 10, on: i < filled };
  });
  return (
    <svg className="waffle" viewBox="0 0 100 100" role="img" aria-label={label}>
      {cells.map((c, i) => (
        <rect key={i} x={c.x + 0.8} y={c.y + 0.8} width={8.4} height={8.4} rx={1.2}
          className={c.on ? `on ${tone}` : "off"} />
      ))}
      <line x1={0} x2={100} y1={50} y2={50} className="half" />
    </svg>
  );
}

function Mineral({ m, pick }: { m: MineralLeader; pick: string }) {
  const tone = m.leader.entity_id === pick ? "pick" : "other";
  const t = m.then;
  const moved = t ? Math.round(m.leader.share - t.share) : 0;
  return (
    <div className="leader">
      <Link className="leader-name" href={`/sectors/${m.sector}`} title={`Open the ${m.name.toLowerCase()} sector page`}>{m.name}</Link>
      <Waffle share={m.leader.share} tone={tone} label={`${m.leader.name} makes ${m.leader.share}% ${what(m)}`} />
      <div className={`leader-big ${tone}`}><b>{Math.round(m.leader.share)}%</b> <span>{m.leader.name}</span></div>
      <div className="leader-what muted">{what(m)}, {m.year}{m.basis === "listed" ? "*" : ""}</div>
      {m.next.length ? (
        <div className="leader-next muted">then {m.next.map((n) => `${n.name} ${n.share < 0.5 ? "under 1" : Math.round(n.share)}%`).join(", ")}</div>
      ) : null}
      {t ? (
        <div className="leader-then muted" title={t.leader.entity_id !== m.leader.entity_id ? `${t.leader.name} led in ${t.year}` : undefined}>
          {Math.abs(moved) < 1 ? `same as ${t.year}` : `${moved > 0 ? "up" : "down"} from ${Math.round(t.share)}% in ${t.year}`}
          {t.leader.entity_id !== m.leader.entity_id ? `; ${t.leader.name} led then` : ""}
        </div>
      ) : null}
    </div>
  );
}

export default function SectorLeaders() {
  const [every, setEvery] = useState(false);
  const [year, setYear] = useState<number | undefined>();
  const [d, setD] = useState<MineralLeaders | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  useEffect(() => {
    setError(null);
    api.sectorsLeaders(every, year).then(setD).catch((e) => setError(String(e.message || e)));
  }, [every, year]);
  const pick = chosen ?? d?.tally[0]?.entity_id ?? "";
  const pickName = d?.tally.find((t) => t.entity_id === pick)?.name ?? pick;
  const pickLeads = d?.tally.find((t) => t.entity_id === pick)?.leads ?? 0;
  const latest = useMemo(() => (d ? Math.max(0, ...d.minerals.map((m) => m.year)) : 0), [d]);
  if (error) return <p className="error">{error}</p>;
  if (!d) return <p className="muted">Loading…</p>;
  const n = d.minerals.length;
  const ask = () => openAsk({ title: "Who leads each mineral", page: "/sectors?tab=leaders",
    parts: [{ key: "data", kind: "data", label: "Leading country per mineral", text: d.minerals.map((m) =>
      `${m.name}: ${m.leader.name} ${m.leader.share}% ${what(m)} (${m.year})` + (m.next.length ? `; then ${m.next.map((x) => `${x.name} ${x.share}%`).join(", ")}` : "")
      + (m.then ? `; leader had ${m.then.share}% in ${m.then.year}` : "")).join("\n") }] });
  return (
    <div className="card leaders-card" style={{ gridColumn: "1 / -1" }}>
      <div className="card-head">
        <h3>Who leads each mineral <Help note="sectors_leaders" /></h3>
        <span className="chips-row small">
          <span className="seg small" role="group" aria-label="Which minerals">
            <button className={!every ? "on" : ""} aria-pressed={!every} onClick={() => setEvery(false)}>Critical minerals</button>
            <button className={every ? "on" : ""} aria-pressed={every} onClick={() => setEvery(true)}>Every mineral</button>
          </span>
          {d.years.length > 1 ? (
            <label className="small">Year{" "}
              <select value={year ?? ""} onChange={(e) => setYear(e.target.value ? Number(e.target.value) : undefined)}>
                <option value="">Latest</option>
                {[...d.years].reverse().map((y) => <option key={y} value={y}>{y}</option>)}
              </select>
            </label>
          ) : null}
          <CardAsk onAsk={ask} />
        </span>
      </div>
      {n ? (
        <>
          <p className="finding">One country makes at least half of the world&apos;s supply of {d.half} of these {n}.
            {pickLeads ? <> {pickName} leads {pickLeads} of the {n}.</> : null}</p>
          <div className="leaders-key small">
            <span><i className="sw pick" /> {pickName} leads</span>
            <span><i className="sw other" /> another country leads</span>
            <span><i className="sw off" /> rest of the world</span>
            <span><i className="sw half" /> half of world output</span>
            <span className="muted">1 square = 1%</span>
          </div>
          <div className="leaders-tally small" aria-label="Minerals led, by country">
            <span className="muted">Minerals led:</span>
            {d.tally.map((t) => (
              <button key={t.entity_id} className={`chip${t.entity_id === pick ? " on" : ""}`} aria-pressed={t.entity_id === pick}
                title={`Colour ${t.name}'s leads`} onClick={() => setChosen(t.entity_id)}>{t.name} {t.leads}</button>
            ))}
          </div>
          <div className="leaders-grid">
            {d.minerals.map((m) => <Mineral key={m.stage} m={m} pick={pick} />)}
          </div>
        </>
      ) : <p className="muted">No mineral production figures stored yet. They come from USGS and World Mining Data during <code>.\refresh.bat</code>.</p>}
      <p className="caption">
        Source: U.S. Geological Survey, Mineral Commodity Summaries (World Mining Data where USGS has nothing). {latest ? `${latest} figures are USGS estimates. ` : ""}
        Share of world mine, smelter or refinery output as labelled; withheld US figures left out.
        {d.minerals.some((m) => m.basis === "listed") ? " * Share of the countries listed (no world total given), so a little high." : ""}
        {d.missing.length ? ` No figures yet for ${d.missing.join(", ")}: they arrive with the next USGS refresh.` : ""}
        {" "}For foods, see <Link href="/land?tab=food">Land › Who grows the most</Link>.
      </p>
    </div>
  );
}
