"use client";

// Ways of making it: the different routes by which a sector's product is made (smelting or
// leaching copper, blast furnace or scrap furnace steel, ...), what each one needs and what
// you give up with each. Two views of the same notes (contract sector_routes.yaml):
//   Map    lanes of steps, click a step to read about it, and a table comparing the routes
//   Cards  one card per route: share, bars for what it needs, good and not so good, steps
// Simple shows plain words; With numbers adds the rough figures.

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Grid from "@/components/Grid";
import Help from "@/components/Help";
import WorldMap from "@/components/WorldMapLazy";
import { openAsk } from "@/lib/ai";
import { useCss } from "@/lib/colors";
import { mix } from "@/lib/svgpic";
import type { RouteNeed, RouteStep, ProcessRoute, SectorRoutes as Routes } from "@/lib/api";

type View = "map" | "cards";
const VIEW_KEY = "sector_routes_view";
const NUM_KEY = "sector_routes_numbers";
const COLOURS = ["var(--series-1)", "var(--series-3)", "var(--series-2)", "var(--series-7)"];
const colourOf = (r: ProcessRoute) => COLOURS[((r.colour ?? 1) - 1) % COLOURS.length];
const STEP_PARTS: [keyof RouteStep, string][] = [["in", "Goes in"], ["energy", "Energy"], ["time", "Time"], ["out", "Comes out"], ["watch", "Watch out for"]];

function stored<T extends string>(key: string, fallback: T, allowed: readonly T[]): T {
  try {
    const v = window.localStorage.getItem(key) as T | null;
    return v && allowed.includes(v) ? v : fallback;
  } catch { return fallback; }
}
function keep(key: string, v: string) {
  try { window.localStorage.setItem(key, v); } catch { /* storage blocked */ }
}

function Pips({ rate }: { rate: number }) {
  return <span className="route-pips" aria-label={`${rate} of 5`}>{[1, 2, 3, 4, 5].map((i) => <b key={i} className={i <= rate ? "f" : ""} />)}</span>;
}

function needText(n: RouteNeed | undefined, numbers: boolean) {
  if (!n) return "–";
  return numbers && n.num && n.num !== n.say ? `${n.num} (${n.say})` : n.say;
}

// Where each step sits on the map: column (from 1) and how many columns it covers.
function placed(r: ProcessRoute) {
  let next = 1;
  return r.steps.map((s) => {
    const col = Math.max(s.col ?? next, next);
    const span = Math.max(1, s.span ?? 1);
    next = col + span;
    return { col, span };
  });
}

const CW = 150, BW = 132, BH = 50, LANE = 110, TOP = 28;

function RouteMap({ r, sel, pick }: { r: Routes; sel: [number, number]; pick: (ri: number, si: number) => void }) {
  const places = useMemo(() => r.list.map(placed), [r]);
  const cols = Math.max(...places.map((p) => (p.length ? p[p.length - 1].col + p[p.length - 1].span - 1 : 1)));
  const box = (ri: number, si: number) => {
    const p = places[ri][si];
    return { x: 10 + (p.col - 1) * CW, y: TOP + ri * LANE, w: BW + (p.span - 1) * CW };
  };
  const toResult = r.list.map((rt, i) => [rt, i] as const).filter(([rt]) => (rt.end ?? "result") === "result");
  const resY = toResult.length ? TOP + (toResult.reduce((a, [, i]) => a + i, 0) / toResult.length) * LANE : TOP;
  const resX = 10 + cols * CW + 30;
  const thenX = resX + CW;
  const width = (r.then ? thenX : resX) + BW + 10;
  const height = TOP + (r.list.length - 1) * LANE + BH + 12;
  const marker = (c: string, id: string) => (
    <marker key={id} id={id} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0 L10,5 L0,10z" fill={c} /></marker>
  );
  const end = (s: string) => { const [rid, n] = s.split("."); const ri = r.list.findIndex((x) => x.id === rid); return [ri, +n - 1] as const; };
  return (
    <div className="route-map">
      <svg viewBox={`0 0 ${width} ${height}`} style={{ minWidth: Math.min(width, 900), maxWidth: width }} role="img" aria-label={`${r.title}: route map`}>
        <defs>
          {r.list.map((rt, i) => marker(colourOf(rt), `ra${i}`))}
          {marker("var(--muted)", "ram")}
        </defs>
        {r.list.map((rt, ri) => {
          const c = colourOf(rt);
          const y = TOP + ri * LANE;
          const last = box(ri, rt.steps.length - 1);
          const toThen = rt.end === "then" && r.then;
          return (
            <g key={rt.id}>
              <text x={10} y={y - 9} className="route-lane" style={{ fill: c }}>{ri + 1}  {rt.name}{rt.aka ? ` (${rt.aka})` : ""}</text>
              {rt.steps.slice(1).map((_, si) => {
                const a = box(ri, si), b = box(ri, si + 1);
                return <path key={si} d={`M${a.x + a.w},${y + BH / 2} L${b.x - 2},${y + BH / 2}`} stroke={c} strokeWidth={2} fill="none" markerEnd={`url(#ra${ri})`} />;
              })}
              {toThen
                ? <path d={`M${last.x + last.w},${y + BH / 2} Q${thenX + BW / 2},${y + BH / 2} ${thenX + BW / 2},${y > resY ? resY + BH + 2 : resY - 2}`} stroke={c} strokeWidth={2} fill="none" markerEnd={`url(#ra${ri})`} />
                : <path d={`M${last.x + last.w},${y + BH / 2} C${resX - 20},${y + BH / 2} ${resX - 30},${resY + BH / 2} ${resX - 2},${resY + BH / 2}`} stroke={c} strokeWidth={2} fill="none" markerEnd={`url(#ra${ri})`} />}
              {rt.steps.map((s, si) => {
                const b = box(ri, si);
                const on = sel[0] === ri && sel[1] === si;
                return (
                  <g key={si} className="route-step" role="button" tabIndex={0} aria-pressed={on} aria-label={`${rt.name}, step ${si + 1}: ${s.name}`}
                    onClick={() => pick(ri, si)} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(ri, si); } }}>
                    <rect className={`route-box${on ? " on" : ""}`} x={b.x} y={y} width={b.w} height={BH} rx={8} />
                    <rect x={b.x} y={y + 8} width={4} height={BH - 16} rx={2} fill={c} />
                    <text x={b.x + 12} y={y + 21} className="route-name">{s.name}</text>
                    {s.note ? <text x={b.x + 12} y={y + 38} className="route-note">{s.note}</text> : null}
                  </g>
                );
              })}
            </g>
          );
        })}
        {(r.links ?? []).map((ln, i) => {
          const [fr, fs] = end(ln.from), [tr, ts] = end(ln.to);
          if (fr < 0 || tr < 0) return null;
          const a = box(fr, fs), b = box(tr, ts);
          const down = b.y > a.y;
          const x1 = a.x + a.w / 2, y1 = down ? a.y + BH : a.y, x2 = b.x + b.w / 2, y2 = down ? b.y - 2 : b.y + BH + 2;
          const cx = (x1 + x2) / 2 + (down ? -40 : 40), cy = (y1 + y2) / 2;
          // the label sits a third of the way along, near where the line starts
          const t = 0.33, u = 1 - t;
          const lx = u * u * x1 + 2 * u * t * cx + t * t * x2, ly = u * u * y1 + 2 * u * t * cy + t * t * y2;
          return (
            <g key={i}>
              <path d={`M${x1},${y1} Q${cx},${cy} ${x2},${y2}`} stroke="var(--muted)" strokeWidth={1.6} strokeDasharray="5 4" fill="none" markerEnd="url(#ram)" />
              <text x={lx + (x2 >= x1 ? 8 : -8)} y={ly + 4} textAnchor={x2 >= x1 ? "start" : "end"} className="route-note route-link">{ln.text}</text>
            </g>
          );
        })}
        {toResult.length ? (
          <g>
            <rect className="route-box end" x={resX} y={resY} width={BW} height={BH} rx={8} />
            <text x={resX + 12} y={resY + 21} className="route-name">{r.result.name}</text>
            {r.result.note ? <text x={resX + 12} y={resY + 38} className="route-note">{r.result.note}</text> : null}
            {r.then ? <path d={`M${resX + BW},${resY + BH / 2} L${thenX - 2},${resY + BH / 2}`} stroke="var(--muted)" strokeWidth={2} markerEnd="url(#ram)" /> : null}
          </g>
        ) : null}
        {r.then ? (
          <g>
            <rect className="route-box end" x={thenX} y={resY} width={BW} height={BH} rx={8} />
            <text x={thenX + 12} y={resY + 21} className="route-name">{r.then.name}</text>
            {r.then.note ? <text x={thenX + 12} y={resY + 38} className="route-note">{r.then.note}</text> : null}
          </g>
        ) : null}
      </svg>
    </div>
  );
}

function StepPanel({ rt, si }: { rt: ProcessRoute; si: number }) {
  const s = rt.steps[si];
  if (!s) return null;
  return (
    <div className="card route-panel">
      <div className="card-head">
        <h3><span className="route-sw" style={{ background: colourOf(rt) }} />{s.name}</h3>
        <span className="muted small">Step {si + 1} of {rt.steps.length} on the {rt.name.toLowerCase()} route</span>
      </div>
      {s.what ? <p className="route-plain small"><b>What happens:</b> {s.what}</p> : null}
      <dl className="sector-how small">
        {STEP_PARTS.map(([k, label]) => s[k] ? <div key={k}><dt>{label}</dt><dd>{String(s[k])}</dd></div> : null)}
      </dl>
      <p className="caption">Click another box in the map to change this panel.</p>
    </div>
  );
}

function Takes({ t, toGrades, short }: { t: NonNullable<ProcessRoute["takes"]>; toGrades?: (stage: string) => void; short?: boolean }) {
  const shown = short ? t.grades.slice(0, 4) : t.grades;
  return (
    <span className="route-takes" title={t.why}>
      <b>{t.grades.length} of {t.of}</b> named {t.noun} grades{shown.length ? `: ${shown.join(", ")}${t.grades.length > shown.length ? "…" : ""}` : ""}
      {toGrades ? <> <button className="link" onClick={() => toGrades(t.at)}>See the grades</button></> : null}
    </span>
  );
}

function Compare({ r, numbers, toGrades }: { r: Routes; numbers: boolean; toGrades?: (stage: string) => void }) {
  const facts = Object.entries(r.fact_names).filter(([k]) => r.list.some((rt) => rt.facts?.[k]));
  const takes = r.list.find((rt) => rt.takes)?.takes;
  return (
    <div className="card">
      <h3>What each route needs</h3>
      <div style={{ overflowX: "auto" }}>
        <table className="small route-compare">
          <thead><tr><th />{r.list.map((rt) => <th key={rt.id}><span className="route-sw" style={{ background: colourOf(rt) }} />{rt.name}</th>)}</tr></thead>
          <tbody>
            {r.list.some((rt) => rt.share) ? (
              <tr><td className="need">Share</td>{r.list.map((rt) => <td key={rt.id}>{rt.share ? <><b>{rt.share}</b> {rt.share_of}</> : "–"}</td>)}</tr>
            ) : null}
            {Object.entries(r.needs).map(([k, label]) => (
              <tr key={k}><td className="need">{label}</td>
                {r.list.map((rt) => { const n = rt.needs[k]; return <td key={rt.id}>{n ? <><Pips rate={n.rate} /> {needText(n, numbers)}</> : "–"}</td>; })}</tr>
            ))}
            {facts.map(([k, label]) => (
              <tr key={k}><td className="need">{label}</td>{r.list.map((rt) => <td key={rt.id}>{rt.facts?.[k] ?? "–"}</td>)}</tr>
            ))}
            {takes ? (
              <tr><td className="need">Named {takes.noun} grades it can run</td>
                {r.list.map((rt) => <td key={rt.id}>{rt.takes ? <Takes t={rt.takes} toGrades={toGrades} short /> : "–"}</td>)}</tr>
            ) : null}
          </tbody>
        </table>
      </div>
      <p className="caption">Needs are per {r.per}. Dots compare the routes with each other, not with other sectors.{numbers ? "" : " Switch to With numbers to see the rough figures behind them."}</p>
    </div>
  );
}

function RouteCard({ rt, i, r, numbers, toGrades }: { rt: ProcessRoute; i: number; r: Routes; numbers: boolean; toGrades?: (stage: string) => void }) {
  return (
    <div className="card route-card" style={{ ["--c" as string]: colourOf(rt) }}>
      <h3>{i + 1} · {rt.name} {rt.aka ? <span className="muted small">({rt.aka})</span> : null}</h3>
      <p className="small ink-2 route-line">{rt.line}</p>
      {rt.share ? <><div className="route-share">{rt.share}</div><div className="small muted">{rt.share_of}</div></> : null}
      {rt.takes ? <div className="route-takes-box small"><b>Which {rt.takes.noun} it can run</b><br />{rt.takes.why}<br /><Takes t={rt.takes} toGrades={toGrades} /></div> : null}
      <h4>Needs, per {r.per}</h4>
      {Object.entries(r.needs).map(([k, label]) => {
        const n = rt.needs[k];
        const bar = n?.tone === "good" ? "var(--good, #18794e)" : n?.tone === "bad" ? "var(--div-neg-3)" : "var(--c)";
        return (
          <div key={k} className="route-meter small">
            <span>{label}</span>
            <span className="track"><i style={{ width: `${(n?.rate ?? 0) * 20}%`, background: bar }} /></span>
            <span className="v">{n ? (numbers ? n.num : n.say) : "–"}</span>
          </div>
        );
      })}
      {(rt.good?.length || rt.bad?.length) ? (
        <div className="route-pc small">
          <div className="p"><b>Good</b><ul>{(rt.good ?? []).map((g) => <li key={g}>{g}</li>)}</ul></div>
          <div className="c"><b>Not so good</b><ul>{(rt.bad ?? []).map((g) => <li key={g}>{g}</li>)}</ul></div>
        </div>
      ) : null}
      <details>
        <summary className="small">The {rt.steps.length} steps</summary>
        <ol className="route-steps small">
          {rt.steps.map((s) => <li key={s.name}><b>{s.name}</b>{s.note ? ` (${s.note})` : ""}{s.what ? `: ${s.what}` : ""}</li>)}
        </ol>
      </details>
    </div>
  );
}

const HARD_TEXT = { low: "Easy", med: "Some wait", high: "Hard" } as const;
const NEED_TEXT = { must: "needed", opt: "optional", no: "not needed" } as const;

function Before({ b }: { b: NonNullable<Routes["before"]> }) {
  return (
    <>
      <h4>{b.title}</h4>
      <div className="route-tiles small">{b.tiles.map((t) => <div key={t.big}><b>{t.big}</b>{t.text}</div>)}</div>
    </>
  );
}

const READY: { id: "lab" | "pilot" | "demo" | "early"; name: string }[] = [
  { id: "lab", name: "Lab" }, { id: "pilot", name: "Pilot" }, { id: "demo", name: "Demo plant" }, { id: "early", name: "First plants" },
];

function Research({ list }: { list: NonNullable<Routes["research"]> }) {
  return (
    <>
      <h4>Still being researched</h4>
      <p className="small ink-2" style={{ margin: "0 0 6px" }}>Newer ways that are not yet used at scale, and how far each has got.</p>
      <div className="route-research small">
        {list.map((x) => {
          const at = READY.findIndex((s) => s.id === x.ready);
          return (
            <div key={x.name}>
              <b>{x.name}</b>{x.aka ? <span className="ink-3"> ({x.aka})</span> : null}
              <ol className="route-ready" aria-label={`How far along: ${READY[at]?.name}`}>
                {READY.map((s, i) => <li key={s.id} className={i < at ? "past" : i === at ? "on" : ""}>{s.name}</li>)}
              </ol>
              <p>{x.line}</p>
              {x.promise ? <p><span className="ok">Could fix:</span> {x.promise}</p> : null}
              {x.catch ? <p><span className="warn">Catch:</span> {x.catch}</p> : null}
              {x.who || x.when ? <p className="ink-3">{x.who ? "Who: " : ""}{x.who}{x.who && x.when ? ". " : ""}{x.when}</p> : null}
              {x.inventions?.length ? <p>Coming next on Inventions:{" "}{x.inventions.map((v, n) => <span key={v.id}>{n ? ", " : ""}
                <Link href={`/inventions?tab=next&id=${v.id}`}>{v.name} →</Link></span>)}</p> : null}
            </div>
          );
        })}
      </div>
    </>
  );
}

function Machines({ m }: { m: NonNullable<Routes["machines"]> }) {
  const sizes = m.sizes ?? [];
  const does = m.rows.some((x) => x.does);
  return (
    <>
      <h4>{m.title}</h4>
      <div style={{ overflowX: "auto" }}>
        <table className="small route-machines">
          <thead><tr><th>Machine</th>{does ? <th>What it does</th> : null}{sizes.map((z) => <th key={z}>{z}</th>)}<th>Who makes them</th><th>Rough price</th><th>Hard to get?</th></tr></thead>
          <tbody>
            {m.rows.map((x) => (
              <tr key={x.name}>
                <td className="need">{x.name}{x.sub ? <div className="muted">{x.sub}</div> : null}</td>
                {does ? <td>{x.does ?? ""}</td> : null}
                {sizes.map((z, i) => { const n = x.need?.[i]; return <td key={z} className={n ? `need-${n[0]}` : ""}>{n ? n[1] || NEED_TEXT[n[0]] : "–"}</td>; })}
                <td>{x.makers}</td>
                <td>{x.price ?? "–"}</td>
                <td>{x.hard ? <><span className={`route-pill ${x.hard[0]}`}>{HARD_TEXT[x.hard[0]]}</span> {x.hard[1]}</> : "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Lists({ l }: { l: NonNullable<Routes["lists"]> }) {
  return (
    <Grid className="two route-lists">
      {l.map((x) => (
        <div key={x.title}>
          <h4>{x.title}</h4>
          <ul className="small">{x.items.map((i) => <li key={i.lead + i.text}><b>{i.lead}:</b> {i.text}</li>)}</ul>
        </div>
      ))}
    </Grid>
  );
}

const PART_COLOURS = COLOURS;
// How strongly a country leans to its main way: the colour is lighter the more it mixes ways.
const LEAN = [{ min: 80, t: 1, say: "80% or more" }, { min: 60, t: 0.6, say: "60–80%" }, { min: 0, t: 0.3, say: "under 60%" }];
const SHORT_LIST = 15;
function Countries({ c, country }: { c: NonNullable<Routes["countries"]>; country: string }) {
  const [map, setMap] = useState(false);
  const [all, setAll] = useState(false);
  const css = useCss();
  const colVar = (i: number) => PART_COLOURS[((c.parts[i].colour ?? i + 1) - 1) % PART_COLOURS.length];
  const colHex = (i: number) => css(colVar(i).slice(4, -1)) || "#888";
  const rows = [...c.rows];
  const shown = all || map ? rows : rows.slice(0, SHORT_LIST);
  const unit = c.size?.unit ?? "";
  const say = (split: number[]) => split.map((v, i) => `${c.parts[i].name} ${v}%`).join(", ");
  const sayShort = (split: number[]) => split.map((v, i) => v > 0 ? `${c.parts[i].name} ${v}%` : "").filter(Boolean).join(", ");
  // Map: each country in the colour of its main way, shaded by how much of its output that way makes.
  // value = part * 3 + shade, so the map's step scale gives each (way, shade) its own colour.
  const main = (split: number[]) => split.reduce((b, v, i) => (v > split[b] ? i : b), 0);
  const shade = (v: number) => LEAN.findIndex((l) => v >= l.min);
  const surface = css("--surface") || "#ffffff";
  const colours = c.parts.flatMap((_, i) => LEAN.map((l) => mix(colHex(i), surface, l.t)));
  const scale = { breaks: colours.slice(1).map((_, k) => k + 1), colors: colours };
  const leads = new Set(rows.map((r) => main(r.split))); // ways that are some country's main one: the key shows only those
  const values = rows.map((r) => {
    const m = main(r.split);
    return { entity_id: r.c, value: m * LEAN.length + shade(r.split[m]), status: "E",
      text: `${sayShort(r.split)}${r.size != null ? ` (${r.size} ${unit})` : ""}` };
  });
  const bar = (key: string, name: string, split: number[], note?: string, cls?: string, size?: number) => (
    <div key={key} className={`route-split ${cls ?? ""}`}>
      <span className="nm">{name}</span>
      <span className="st" role="img" aria-label={`${name}: ${say(split)}`}>
        {split.map((v, i) => v > 0 ? <i key={i} style={{ width: `${v}%`, background: colVar(i) }} title={`${c.parts[i].name} ${v}%`}>{v >= 8 ? v : ""}</i> : null)}
      </span>
      <span className="muted">{[size != null ? `${size} ${unit}` : "", note ?? ""].filter(Boolean).join(" · ")}</span>
    </div>
  );
  return (
    <>
      <div className="card-head" style={{ marginTop: 12 }}>
        <h4 style={{ margin: 0 }}>{c.title}, {c.year}</h4>
        <span className="seg small" role="group" aria-label="Show as">
          <button className={!map ? "on" : ""} aria-pressed={!map} onClick={() => setMap(false)}>Bars</button>
          <button className={map ? "on" : ""} aria-pressed={map} onClick={() => setMap(true)}>Map</button>
        </span>
      </div>
      {map ? (
        <>
          <div className="route-lean small" aria-label="Map key">
            {c.parts.map((p, i) => !leads.has(i) ? null : (
              <div key={p.name}>
                <span className="nm">{p.name}</span>
                {LEAN.map((l, k) => <span key={l.say} className="sw"><i style={{ background: colours[i * LEAN.length + k] }} />{l.say}</span>)}
              </div>
            ))}
            <div className="muted">Colour: each country&apos;s main way; paler where it also uses others a lot. Hover a country for its split. Grey: no figures.</div>
          </div>
          <div className="map-box" style={{ height: 340 }}>
            <WorldMap fill values={values} unit="%" decimals={0} diverging={false} scale={scale} hideScale
              onPick={(iso3) => window.location.assign(`/entity/${iso3}`)} selected={[country]} />
          </div>
        </>
      ) : (
        <>
          <div className="route-legend small">{c.parts.map((p, i) => <span key={p.name}><i style={{ background: colVar(i) }} />{p.name}</span>)}</div>
          <div className="small">
            {c.world ? bar("_world", "World", c.world, undefined, "world") : null}
            {shown.map((r) => bar(r.c, r.name, r.split, r.note, r.c === country ? "mine" : undefined, r.size))}
            {!all && rows.length > SHORT_LIST ? (
              <>
                {rows.slice(SHORT_LIST).filter((r) => r.c === country).map((r) => bar(r.c, r.name, r.split, r.note, "mine", r.size))}
                <button className="link small" onClick={() => setAll(true)}>Show all {rows.length} countries</button>
              </>
            ) : null}
          </div>
        </>
      )}
      {c.source ? <p className="caption">{c.source}{c.from_data ? " Figures read from the latest edition saved." : ""}</p> : null}
    </>
  );
}

export default function SectorRoutes({ r, sector, country = "NZL", toGrades }: { r: Routes; sector: string; country?: string; toGrades?: (stage: string) => void }) {
  const [view, setView] = useState<View>("map");
  const [numbers, setNumbers] = useState(false);
  const [sel, setSel] = useState<[number, number]>(() => {
    const ri = Math.max(0, r.list.findIndex((rt) => rt.steps.some((s) => s.in || s.out)));
    return [ri, Math.max(0, r.list[ri]?.steps.findIndex((s) => s.in || s.out) ?? 0)];
  });
  useEffect(() => {
    setView(stored<View>(VIEW_KEY, "map", ["map", "cards"]));
    setNumbers(stored(NUM_KEY, "0", ["0", "1"]) === "1");
  }, []);
  const pickView = (v: View) => { setView(v); keep(VIEW_KEY, v); };
  const pickNumbers = (v: boolean) => { setNumbers(v); keep(NUM_KEY, v ? "1" : "0"); };
  const ask = () => openAsk({
    title: `${sector}: ${r.title.toLowerCase()}`,
    parts: [
      { key: "description", kind: "description", label: "In short", text: r.summary },
      { key: "notes", kind: "notes", label: "The routes", text: r.list.map((rt) => [
        `${rt.name}${rt.aka ? ` (${rt.aka})` : ""}: ${rt.line} ${rt.share ? `${rt.share} ${rt.share_of}.` : ""}`,
        ...Object.entries(r.needs).map(([k, l]) => rt.needs[k] ? `  ${l}: ${rt.needs[k].num} (${rt.needs[k].say}) per ${r.per}` : ""),
        ...Object.entries(rt.facts ?? {}).map(([k, v]) => `  ${r.fact_names[k] ?? k}: ${v}`),
        `  Good: ${(rt.good ?? []).join("; ")}`, `  Not so good: ${(rt.bad ?? []).join("; ")}`,
        `  Steps: ${rt.steps.map((s) => `${s.name}${s.what ? ` - ${s.what}` : ""}`).join(" | ")}`,
      ].filter(Boolean).join("\n")).join("\n\n") },
      ...(r.before ? [{ key: "before", kind: "notes" as const, label: r.before.title, text: r.before.tiles.map((t) => `${t.big}: ${t.text}`).join("\n") }] : []),
      ...(r.machines ? [{ key: "machines", kind: "notes" as const, label: r.machines.title, text: r.machines.rows.map((m) =>
        `${m.name}: ${m.does ?? ""} Makers: ${m.makers}. Price: ${m.price ?? "?"}.${m.need ? ` Needed: ${m.need.map((n, i) => `${r.machines!.sizes?.[i]} ${n[1]}`).join("; ")}.` : ""}${m.hard ? ` ${m.hard[1]}.` : ""}`).join("\n") }] : []),
      ...(r.research?.length ? [{ key: "research", kind: "notes" as const, label: "Still being researched", text: r.research.map((x) =>
        `${x.name}${x.aka ? ` (${x.aka})` : ""}, ${READY.find((s) => s.id === x.ready)?.name ?? x.ready}: ${x.line}${x.promise ? ` Could fix: ${x.promise}` : ""}${x.catch ? ` Catch: ${x.catch}` : ""}${x.who ? ` Who: ${x.who}.` : ""}${x.when ? ` ${x.when}` : ""}`).join("\n") }] : []),
      ...(r.countries ? [{ key: "data", kind: "data" as const, label: r.countries.title, text: r.countries.rows.map((c) =>
        `${c.name}: ${c.split.map((v, i) => `${r.countries!.parts[i].name} ${v}%`).join(", ")}${c.note ? ` (${c.note})` : ""}`).join("\n") }] : []),
    ],
  });
  const [ri, si] = sel;
  return (
    <div className="card sector-routes">
      <div className="card-head">
        <h3>{r.title} <Help note="sectors_routes" /></h3>
        <span className="chips-row small">
          <span className="seg" role="group" aria-label="View">
            <button className={view === "map" ? "on" : ""} aria-pressed={view === "map"} onClick={() => pickView("map")}>Map</button>
            <button className={view === "cards" ? "on" : ""} aria-pressed={view === "cards"} onClick={() => pickView("cards")}>Cards</button>
          </span>
          <span className="seg" role="group" aria-label="Detail">
            <button className={!numbers ? "on" : ""} aria-pressed={!numbers} onClick={() => pickNumbers(false)}>Simple</button>
            <button className={numbers ? "on" : ""} aria-pressed={numbers} onClick={() => pickNumbers(true)}>With numbers</button>
          </span>
          <CardAsk onAsk={ask} />
        </span>
      </div>
      <p className="route-plain small"><b>In short:</b> {r.summary}</p>
      {view === "map" ? (
        <>
          <RouteMap r={r} sel={sel} pick={(a, b) => setSel([a, b])} />
          <div className="route-legend small">
            {r.list.map((rt) => <span key={rt.id}><i style={{ background: colourOf(rt) }} />{rt.name}{rt.share ? `, ${rt.share} ${rt.share_of}` : ""}</span>)}
            {r.links?.length ? <span><i className="dash" />dashed: one route feeds another</span> : null}
          </div>
          <StepPanel rt={r.list[ri]} si={si} />
          <Compare r={r} numbers={numbers} toGrades={toGrades} />
        </>
      ) : (
        <div className="route-cards">
          {r.list.map((rt, i) => <RouteCard key={rt.id} rt={rt} i={i} r={r} numbers={numbers} toGrades={toGrades} />)}
        </div>
      )}
      {r.before ? <Before b={r.before} /> : null}
      {r.machines ? <Machines m={r.machines} /> : null}
      {r.lists?.length ? <Lists l={r.lists} /> : null}
      {r.countries ? <Countries c={r.countries} country={country} /> : null}
      {r.why?.length ? (
        <>
          <h4>Why the route matters</h4>
          <div className="route-why small">{r.why.map((w) => <div key={w.title}><b>{w.title}</b>{w.text}</div>)}</div>
        </>
      ) : null}
      {r.research?.length ? <Research list={r.research} /> : r.coming ? <><h4>Coming next</h4><p className="small ink-2" style={{ margin: 0 }}>{r.coming}</p></> : null}
      <p className="caption">Rough, rounded figures, checked by hand; they vary a lot from place to place and plant to plant.{r.sources ? ` Sources: ${r.sources}` : ""}</p>
    </div>
  );
}
