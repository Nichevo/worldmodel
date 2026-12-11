"use client";

// Big mines by metal: the Sectors > Mines tab (how long new mines take, then every named mine
// with filters), and the sector page's "Mines" card (its metal's lead time and biggest mines).
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Help from "@/components/Help";
import { api, type LeadMetal, type MineLeadTimes, type MineList, type MineRow, type SectorMining } from "@/lib/api";
import { openAsk } from "@/lib/ai";
import { MINE_METALS, STATUS_WORDS, metalColour, metalName, tonnes } from "@/lib/mines";

const PART_LOOK = ["mine-part-a", "mine-part-b", "mine-part-c"];
const mapHref = (r: { lon: number; lat: number }) => `/?at=${r.lon},${r.lat},9&show=big_mines`;

function Spark({ s, colour }: { s: [number, number][]; colour: string }) {
  if (s.length < 3) return null;
  const top = Math.max(...s.map(([, v]) => v));
  const w = 70, h = 18;
  const pts = s.map(([, v], i) => `${(i / (s.length - 1)) * w},${h - (v / (top || 1)) * (h - 2) - 1}`).join(" ");
  return <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-label={`Output ${s[0][0]} to ${s[s.length - 1][0]}`} role="img">
    <polyline points={pts} fill="none" stroke={colour} strokeWidth={1.4} /></svg>;
}

/** One stacked bar per metal: finding and studies, waiting after feasibility, building. */
function LeadBars({ rows, parts, max }: { rows: LeadMetal[]; parts: string[]; max: number }) {
  return (
    <div className="mine-lead">
      {rows.map((r) => (
        <div key={r.metal} className="mine-lead-row">
          {r.sector ? <Link href={`/sectors/${r.sector}`} className="mine-lead-name">{r.name}</Link> : <span className="mine-lead-name">{r.name}</span>}
          <div className="mine-lead-bar" style={{ width: `${(100 * r.years) / max}%` }}
            title={(r.parts ?? []).map((p, i) => `${parts[i]}: about ${p} years`).join("\n")}>
            {(r.parts ?? [r.years]).map((p, i) => <span key={i} className={PART_LOOK[i]} style={{ width: `${(100 * p) / r.years}%` }} />)}
          </div>
          <b className="mine-lead-n">{r.years}</b>
        </div>
      ))}
      <div className="mine-lead-key small muted">
        {parts.map((p, i) => <span key={p}><i className={PART_LOOK[i]} />{p}</span>)}
        <span>years from discovery to first production</span>
      </div>
    </div>
  );
}

export function LeadTimes() {
  const [d, setD] = useState<MineLeadTimes | null>(null);
  useEffect(() => { api.mineLeadTimes().then(setD).catch(() => setD(null)); }, []);
  if (!d) return null;
  const max = Math.max(20, ...d.by_metal.map((r) => r.years));
  const ask = () => openAsk({ title: "How long new mines take", page: "/sectors?tab=mines",
    parts: [{ key: "data", kind: "data", label: "Years from discovery to production", text: [
      ...d.by_metal.map((r) => `${r.name}: ${r.years} years${r.parts ? ` (${r.parts.map((p, i) => `${d.parts[i]} ${p}`).join(", ")})` : ""}`),
      ...d.by_period.map((r) => `${r.period}: ${r.years} years`), ...d.by_country.map((r) => `${r.name}: ${r.years} years`)].join("\n") }] });
  const estimated = d.by_metal.some((r) => r.estimated);
  return (
    <div className="card" style={{ gridColumn: "1 / -1" }}>
      <div className="card-head"><h3>How long a new mine takes <Help note="sectors_mines" /></h3><CardAsk onAsk={ask} /></div>
      {d.headline ? <p className="ink-2" style={{ marginTop: 0 }}>{d.headline.text}</p> : null}
      <LeadBars rows={d.by_metal} parts={d.parts} max={max} />
      <div className="mine-lead-more">
        <div>
          <h4>Getting longer</h4>
          <table className="small"><tbody>
            {d.by_period.map((r) => <tr key={r.period}><td>{r.period}</td><td className="num"><b>{r.years}</b> years</td></tr>)}
          </tbody></table>
        </div>
        {d.by_country.length ? (
          <div>
            <h4>Slowest countries</h4>
            <table className="small"><tbody>
              {d.by_country.map((r) => <tr key={r.c}><td>{r.name}</td><td className="num"><b>{r.years}</b> years</td></tr>)}
            </tbody></table>
          </div>
        ) : null}
        <div>
          <h4>Named mines</h4>
          <table className="small"><tbody>
            {d.waiting.map((r) => <tr key={r.name}><td>{r.name} <span className="muted">({r.metal_name.toLowerCase()}, {r.country_name})</span></td>
              <td className="num">{r.years ? <><b>{r.years}</b> years{r.found && r.started ? ` (${r.found}–${r.started})` : ""}</>
                : r.waiting_so_far ? <>waiting <b>{r.waiting_so_far}</b> years</> : "–"}</td></tr>)}
          </tbody></table>
        </div>
      </div>
      <p className="caption">
        Averages over many mines, not a forecast for any one mine. {estimated ? "The split into stages is read off S&P Global's published chart by eye (about half a year either way); the totals are S&P's. " : ""}
        Sources: {d.sources.map((s, i) => <span key={s.id}>{i ? "; " : ""}{s.url ? <a href={s.url} target="_blank" rel="noreferrer">{s.name}</a> : s.name}</span>)}.
      </p>
    </div>
  );
}

function MineTable({ rows, showMetal }: { rows: MineRow[]; showMetal: boolean }) {
  return (
    <div className="table-scroll">
      <table className="small mine-table">
        <thead><tr><th>Mine</th>{showMetal ? <th>Metal</th> : null}<th>Country</th><th className="num">Output</th><th className="num">Share of world</th>
          <th>Owners</th><th className="num">Opened</th><th className="num">Years running</th><th>Output since 2000</th><th /></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className={r.country === "NZL" ? "selected" : ""}>
              <td title={r.note ?? undefined}>{r.wiki ? <a href={r.wiki} target="_blank" rel="noreferrer">{r.name}</a> : r.name}
                {r.status && r.status !== "operating" ? <span className="muted"> · {(STATUS_WORDS[r.status] ?? r.status).toLowerCase()}</span> : null}</td>
              {showMetal ? <td><i className="dot-sw" style={{ background: metalColour(r.metal) }} />{metalName(r.metal)}</td> : null}
              <td>{r.country_name ?? "–"}</td>
              <td className="num" title={r.unit}>{r.output !== null ? <>{tonnes(r.output, r.unit)}<span className="muted"> {r.year}</span></> : "–"}{r.stale ? <span className="muted" title="The newest figure any list gives is over three years old"> *</span> : null}</td>
              <td className="num">{r.share !== null ? `${r.share < 0.1 ? "<0.1" : r.share.toFixed(r.share < 10 ? 1 : 0)}%` : "–"}</td>
              <td>{r.owners ?? r.operator ?? "–"}</td>
              <td className="num">{r.opened ?? "–"}</td>
              <td className="num">{r.years ?? "–"}{r.closed ? <span className="muted"> (to {r.closed})</span> : null}</td>
              <td><Spark s={r.series} colour={metalColour(r.metal)} /></td>
              <td><Link href={mapHref(r)} title="Show it on the map">Map</Link></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const PAGE = 100;

export default function SectorMines({ metal, setMetal }: { metal: string; setMetal: (m: string) => void }) {
  const [country, setCountry] = useState("");
  const [status, setStatus] = useState("");
  const [text, setText] = useState("");
  const [sort, setSort] = useState("output");
  const [limit, setLimit] = useState(PAGE);
  const [d, setD] = useState<MineList | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setLimit(PAGE); }, [metal, country, status, text, sort]);
  useEffect(() => {
    const t = setTimeout(() => api.sectorMines({ metal: metal || undefined, country: country || undefined, status: status || undefined,
      q: text || undefined, sort, limit }).then((x) => { setD(x); setError(null); }).catch((e) => setError(String(e.message || e))), text ? 300 : 0);
    return () => clearTimeout(t);
  }, [metal, country, status, text, sort, limit]);
  const shown = useMemo(() => MINE_METALS.filter(([k]) => d?.counts[k]), [d]);
  const ask = () => d && openAsk({ title: `Biggest ${metal ? metalName(metal).toLowerCase() + " " : ""}mines`, page: `/sectors?tab=mines${metal ? `&metal=${metal}` : ""}`,
    parts: [{ key: "data", kind: "data", label: "Mines", text: d.rows.slice(0, 40).map((r) =>
      `${r.name} (${r.country_name}, ${metalName(r.metal)}): ${r.output !== null ? tonnes(r.output, r.unit) + " in " + r.year : "no output figure"}`
      + `${r.share !== null ? `, ${r.share}% of world` : ""}; owners ${r.owners ?? "?"}; opened ${r.opened ?? "?"}`).join("\n") }] });
  return (
    <>
      <LeadTimes />
      <div className="card" style={{ gridColumn: "1 / -1" }}>
        <div className="card-head">
          <h3>{metal ? `Biggest ${metalName(metal).toLowerCase()} mines` : "Biggest mines"}</h3>
          <span className="chips-row small">
            <Link href="/?show=big_mines">All on the map</Link>
            <CardAsk onAsk={ask} />
          </span>
        </div>
        <div className="chips-row small" role="group" aria-label="Metal">
          <button className={`chip${!metal ? " on" : ""}`} aria-pressed={!metal} onClick={() => setMetal("")}>All metals</button>
          {shown.map(([k, name, c]) => (
            <button key={k} className={`chip${metal === k ? " on" : ""}`} aria-pressed={metal === k} onClick={() => setMetal(k)}>
              <i className="dot-sw" style={{ background: c }} />{name} <span className="muted">{d?.counts[k]}</span>
            </button>
          ))}
        </div>
        <div className="chips-row small">
          <label>Country{" "}
            <select value={country} onChange={(e) => setCountry(e.target.value)}>
              <option value="">Any</option>
              {(d?.countries ?? []).map((c) => <option key={c.entity_id} value={c.entity_id}>{c.name}</option>)}
            </select>
          </label>
          <label>Status{" "}
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Any</option>
              {Object.entries(STATUS_WORDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <label>Sort by{" "}
            <select value={sort} onChange={(e) => setSort(e.target.value)}>
              <option value="output">Size</option><option value="years">Years running</option><option value="opened">Oldest first</option><option value="name">Name</option>
            </select>
          </label>
          <input type="search" placeholder="Find a mine or owner" value={text} onChange={(e) => setText(e.target.value)} aria-label="Find a mine or owner" />
        </div>
        {error ? <p className="error">{error}</p> : !d ? <p className="muted">Loading…</p> : !d.stored ? (
          <p className="muted">No mines stored yet. A refresh reads them (Settings &gt; Sectors: Named mines by metal); if the download fails, save
            open_database_mine_production.zip from <a href="https://zenodo.org/records/7369478" target="_blank" rel="noreferrer">Zenodo</a> into
            var\manual\mine_production and run load.bat mine_production.</p>
        ) : (
          <>
            <p className="small muted" style={{ margin: "0 0 .4rem" }}>{d.total.toLocaleString()} mine{d.total === 1 ? "" : "s"}{d.total > d.rows.length ? `, the first ${d.rows.length} shown` : ""}.</p>
            <MineTable rows={d.rows} showMetal={!metal} />
            {d.total > d.rows.length ? <p><button className="link" onClick={() => setLimit(limit + PAGE)}>Show {Math.min(PAGE, d.total - d.rows.length)} more</button></p> : null}
          </>
        )}
        <p className="caption">
          Output is the mine&apos;s own figure in its metal&apos;s unit (metal content for copper, gold, zinc and the like; ore for iron, coal and bauxite;
          lithium as lithium carbonate equivalent). Share of world is of the world&apos;s mine output that year where the two are counted the same way.
          * the newest figure is over three years old. Years running count from the modern operation&apos;s opening. From {d?.sources.join(", ") ?? "several lists"}:
          big mines are well covered to 2021, small and many Chinese state mines are not.
        </p>
      </div>
    </>
  );
}

/** The sector page's card: how long a new mine of this metal takes, and its biggest mines. */
export function MiningCard({ m, sector }: { m: SectorMining; sector: string }) {
  const lead = m.lead;
  return (
    <div className="card" id="mines">
      <div className="card-head">
        <h3>{m.metal_name} mines <Help note="sectors_mines" /></h3>
        <span className="chips-row small">
          <Link href={`/sectors?tab=mines&metal=${m.metal}`}>All {m.total} mines</Link>
          <Link href="/?show=big_mines">On the map</Link>
        </span>
      </div>
      {lead ? (
        <>
          <p style={{ margin: "0 0 .3rem" }}>A new {m.metal_name.toLowerCase()} mine takes about <b>{lead.years} years</b> from discovery to first production.</p>
          <LeadBars rows={[lead]} parts={m.parts} max={20} />
        </>
      ) : m.headline ? <p style={{ marginTop: 0 }}>{m.headline.text}</p> : null}
      {m.earlier.length ? <p className="small muted">{m.earlier.map((e) => `${e.source_name?.split(",")[0] ?? "An earlier study"} (${e.source_name?.match(/\b(20\d\d)\b/)?.[1] ?? ""}): ${e.years} years${e.studies ? `, ${e.studies} of them finding and studies` : ""}`).join("; ")}.</p> : null}
      {m.waiting.length ? <p className="small">{m.waiting.map((w) => `${w.name} (${w.country_name}): ${w.years ? `${w.years} years` : w.waiting_so_far ? `waiting ${w.waiting_so_far} years so far` : ""}${w.note ? `, ${w.note}` : ""}`).join(" · ")}</p> : null}
      {m.mines.length ? <MineTable rows={m.mines} showMetal={false} /> : (
        <p className="muted small">{m.stored ? `No ${m.metal_name.toLowerCase()} mines in the lists yet.` : "No mines stored yet: a refresh reads them (Settings > Sectors: Named mines by metal)."}</p>
      )}
      <p className="caption">Biggest {m.metal_name.toLowerCase()} mines on the map by output ({m.unit}). {sector} lead times: {lead?.source_name ?? m.headline?.source_name ?? ""}.</p>
    </div>
  );
}
