"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type FirstPeoples } from "@/lib/api";
import { compact } from "@/lib/format";
import { entityVar } from "@/lib/look";
import { yl } from "@/lib/long";

// First peoples of North America: the shares of four countries' people who are Indigenous, the
// population over time (a range of estimates, then census counts), the US land handed over by
// decade and the typed-in nations' lifetimes. Used by the country card (USA, Canada, and the
// shares on NZ and Australia) and by the First peoples story, one part at a time.

let cache: Promise<FirstPeoples> | null = null;
function useFirstPeoples(): FirstPeoples | null | undefined {
  const [d, setD] = useState<FirstPeoples | null | undefined>(undefined);
  useEffect(() => {
    let live = true;
    cache ??= api.firstPeoples();
    cache.then((x) => live && setD(x)).catch(() => { cache = null; if (live) setD(null); });
    return () => { live = false; };
  }, []);
  return d;
}

const LAND = "#b5651d";
const MAP_LINK = "/?at=-98,39,3.4&show=land_cessions";

export type FirstPeoplesPart = "shares" | "population" | "land" | "nations";

export function FirstPeoplesView({ part, highlight = "NZL" }: { part: FirstPeoplesPart; highlight?: string }) {
  const d = useFirstPeoples();
  if (d === undefined) return <p className="small muted">Loading…</p>;
  if (d === null) return <p className="small">The First peoples figures could not be read: is the API running the newest code (update.bat)?</p>;
  if (part === "shares") return <Shares d={d} highlight={highlight} />;
  if (part === "population") return <Population d={d} />;
  if (part === "land") return <Land d={d} />;
  return <Nations d={d} />;
}

function Shares({ d, highlight }: { d: FirstPeoples; highlight: string }) {
  const rows = [...d.shares].sort((a, b) => b.share - a.share);
  const max = Math.max(1, ...rows.map((r) => r.share_any ?? r.share));
  return (
    <div className="fp-shares">
      {rows.map((r, i) => (
        <div key={r.entity} className={`fp-row${r.entity === highlight ? " on" : ""}`}>
          <div className="fp-name"><Link href={`/entity/${r.entity}`}>{r.entity === "NZL" ? "New Zealand" : r.entity === "AUS" ? "Australia" : r.entity === "CAN" ? "Canada" : "United States"}</Link>
            <div className="small muted">{r.people}, {r.year}</div></div>
          <div className="fp-bar">
            {r.share_any !== undefined && <i className="any" style={{ width: `${(r.share_any / max) * 100}%`, background: entityVar(r.entity, i) }}
              title={`${r.share_any}% counting those who also gave another group`} />}
            <i style={{ width: `${(r.share / max) * 100}%`, background: entityVar(r.entity, i) }} />
          </div>
          <div className="fp-val"><b>{r.share.toFixed(1)}%</b>{r.share_any !== undefined ? <span className="small muted"> ({r.share_any.toFixed(1)}% with another group)</span> : null}
            <div className="small muted">{compact(r.count)} people · <a href={r.url} target="_blank" rel="noreferrer">census</a></div></div>
        </div>
      ))}
      <p className="caption">Each country&apos;s own latest census. Countries ask differently: New Zealand counts everyone who gives Māori as one of their ethnic groups, the United States shows people who gave American Indian or Alaska Native alone (the faded bar adds those who also gave another race).</p>
    </div>
  );
}

function Population({ d }: { d: FirstPeoples }) {
  const ests = d.population.estimates, cens = d.population.census;
  const x0 = 1450, x1 = 2030, W = 560, H = 200, L = 46, B = 22, T = 8;
  const top = Math.max(...ests.map((e) => e.high), ...cens.map((c) => c.any ?? c.alone));
  // A square-root scale, so 18 million and a quarter of a million both show.
  const yv = (v: number) => T + (H - T - B) * (1 - Math.sqrt(v / top));
  const xv = (y: number) => L + ((W - L - 6) * (y - x0)) / (x1 - x0);
  const line = (k: "alone" | "any") => cens.filter((c) => c[k] !== undefined).map((c, i) => `${i ? "L" : "M"}${xv(c.year).toFixed(1)},${yv(c[k]!).toFixed(1)}`).join(" ");
  const ticks = [250e3, 1e6, 4e6, 10e6, 18e6].filter((t) => t <= top);
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="fp-chart" role="img" aria-label="Native population of North America over time">
        {ticks.map((t) => (
          <g key={t}><line x1={L} x2={W - 6} y1={yv(t)} y2={yv(t)} className="fp-grid" /><text x={L - 4} y={yv(t) + 3} textAnchor="end" className="fp-axis">{compact(t)}</text></g>
        ))}
        {[1500, 1600, 1700, 1800, 1900, 2000].map((y) => <text key={y} x={xv(y)} y={H - 6} textAnchor="middle" className="fp-axis">{y}</text>)}
        {ests.map((e) => (
          <g key={e.year}>
            <rect x={xv(e.year) - 7} y={yv(e.high)} width={14} height={Math.max(2, yv(e.low) - yv(e.high))} fill={LAND} opacity={0.35}>
              <title>{`${e.year}: ${compact(e.low)} to ${compact(e.high)}. ${e.note}`}</title>
            </rect>
            <text x={xv(e.year) + 10} y={yv(e.high) + 10} className="fp-axis">{e.year}: {compact(e.low)}-{compact(e.high)}</text>
          </g>
        ))}
        <path d={line("any")} fill="none" stroke={LAND} strokeWidth={1.5} strokeDasharray="4 3" />
        <path d={line("alone")} fill="none" stroke={LAND} strokeWidth={2.2} />
        {cens.map((c) => <circle key={c.year} cx={xv(c.year)} cy={yv(c.alone)} r={2.5} fill={LAND}><title>{`${c.year}: ${c.alone.toLocaleString("en")} counted${c.any ? `; ${c.any.toLocaleString("en")} with another race too` : ""}`}</title></circle>)}
      </svg>
      <p className="caption">Shaded bars: the range scholars give before any count (north of Mexico in 1492; today&apos;s United States in 1800). Line: US census counts of American Indians and Alaska Natives, alone (solid) and with another race too (dashed, from 2000). Square-root scale. {d.population.source}</p>
    </div>
  );
}

function Land({ d }: { d: FirstPeoples }) {
  if (!d.loaded.land_cessions) return <p className="small">The land cessions are not loaded yet: a refresh fetches them from the US Forest Service (<Link href="/settings#long-history">Settings &gt; Long history</Link>).</p>;
  const ds = d.decades;
  const max = Math.max(1, ...ds.map((x) => x.km2));
  const W = 560, H = 160, bw = (W - 10) / Math.max(1, ds.length);
  let run = 0;
  const big = [...ds].sort((a, b) => b.km2 - a.km2)[0];
  return (
    <div>
      <p className="small"><b>{d.cessions.toLocaleString("en")}</b> pieces of land, <b>{compact(d.cession_km2)} km²</b> in all, handed to the United States by treaty or law{ds.length ? ` from the ${ds[0].decade}s to the ${ds[ds.length - 1].decade}s` : ""}{big ? `; the most in the ${big.decade}s (${compact(big.km2)} km²)` : ""}.</p>
      <svg viewBox={`0 0 ${W} ${H}`} className="fp-chart" role="img" aria-label="Land handed over by decade">
        {ds.map((x, i) => {
          run += x.km2;
          const h = (x.km2 / max) * (H - 30);
          return (
            <g key={x.decade}>
              <rect x={5 + i * bw + 1} y={H - 18 - h} width={Math.max(1, bw - 2)} height={h} fill={LAND}>
                <title>{`${x.decade}s: ${x.n} cessions, ${x.km2.toLocaleString("en")} km²; ${compact(run)} km² by the end of the decade`}</title>
              </rect>
              {i % 2 === 0 && <text x={5 + i * bw + bw / 2} y={H - 5} textAnchor="middle" className="fp-axis">{x.decade}</text>}
            </g>
          );
        })}
      </svg>
      <p className="caption">Royce&apos;s map of land ceded to the United States (1899), from the US Forest Service. <Link href={MAP_LINK}>See them on the map</Link> (switch to Then and move the year to watch them go).</p>
    </div>
  );
}

function Nations({ d }: { d: FirstPeoples }) {
  const x0 = 1000, x1 = 2030, W = 560, row = 15, L = 112;
  const xv = (y: number) => L + ((W - L - 6) * (Math.max(x0, y) - x0)) / (x1 - x0);
  const ns = d.nations;
  const H = ns.length * row + 22;
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="fp-chart" role="img" aria-label="When each nation was at its height">
        {[1000, 1200, 1400, 1600, 1800, 2000].map((y) => (
          <g key={y}><line x1={xv(y)} x2={xv(y)} y1={0} y2={H - 16} className="fp-grid" /><text x={xv(y)} y={H - 4} textAnchor="middle" className="fp-axis">{y}</text></g>
        ))}
        {ns.map((n, i) => (
          <g key={n.id}>
            <text x={L - 4} y={i * row + 11} textAnchor="end" className="fp-axis">{n.name}</text>
            <rect x={xv(n.from)} y={i * row + 3} width={Math.max(3, xv(n.to) - xv(n.from))} height={row - 5} rx={2}
              fill={d.families[n.family]?.color ?? "#999"}>
              <title>{`${n.name}: ${yl(n.from)} to ${n.to >= 2000 ? "today" : yl(n.to)} (${d.families[n.family]?.name ?? n.family}, ${n.food})${n.note ? `. ${n.note}` : ""}`}</title>
            </rect>
          </g>
        ))}
      </svg>
      <p className="caption">Twenty nations typed into the app, coloured by language family; the years are when each was a power in its own right on its own land, not when the people began or ended (all of them are still here). They also show, paler, on World in year maps.</p>
    </div>
  );
}

// The country card: shares for all four; population, land and nations for the United States and Canada.
export default function FirstPeoplesCard({ entity, name }: { entity: string; name: string }) {
  const d = useFirstPeoples();
  if (!d || !d.shares.some((s) => s.entity === entity)) return null;
  const na = entity === "USA" || entity === "CAN";
  return (
    <div className="card" id="first-peoples">
      <div className="card-head">
        <h3>First peoples</h3>
        <Link href="/stories/first-peoples" className="small">The story of North America&apos;s first peoples</Link>
      </div>
      <h4>Share of the people today</h4>
      <Shares d={d} highlight={entity} />
      {na && (
        <>
          <h4>Native population over time</h4>
          <Population d={d} />
          {entity === "USA" && <><h4>Land handed over</h4><Land d={d} /></>}
          <h4>Nations through time</h4>
          <Nations d={d} />
        </>
      )}
      <p className="caption">More on the map: Native land handed over, Native Land territories and languages (free key), Peoples and how they lived (D-PLACE), and Reservations and reserves, in the Borders group of map layers. {name}&apos;s figures are as its census gives them.</p>
    </div>
  );
}
