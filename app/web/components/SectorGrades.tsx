"use client";

// Grades and who can use them: the named grades of a sector's raw material (crude oils by
// thickness and sulfur, iron ores by iron and impurities...) on a chart, the kinds of plant
// and the grades each can run, whether each country's grades match the plants it has, who buys
// one grade today, and for oil the real check from US refinery cargoes (contract sector_grades.yaml).

import { useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Help from "@/components/Help";
import WorldMap from "@/components/WorldMapLazy";
import { openAsk } from "@/lib/ai";
import { useCss } from "@/lib/colors";
import type { MaterialGrade as Grade, GradeAxis, GradePlant, SectorGrades as Grades } from "@/lib/api";

const COLOURS = ["var(--series-1)", "var(--series-3)", "var(--series-2)", "var(--series-7)"];
const PLANT_COLOURS = ["#c9a227", "#6f8fb8", "#3b4a6b"]; // as on the Refineries map layer
const IDLE = "var(--border-strong, #ccc)";
const FIT_WORD = { good: "fits", mid: "partly", bad: "mismatch" } as const;
const W = 640, H = 380, P = { l: 52, r: 14, t: 14, b: 44 };
const STRIP = 150;
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const plural = (g: { plant_noun?: string; plant_plural?: string }) => g.plant_plural ?? `${g.plant_noun ?? "plant"}s`;

function inBox(g: Grade, p: GradePlant) {
  return p.takes.includes(g.id);
}

function scale(a: GradeAxis, lo: number, hi: number) {
  return (v: number) => {
    const t = a.log ? (Math.log10(Math.max(v, a.min)) - Math.log10(a.min)) / (Math.log10(a.max) - Math.log10(a.min))
      : (v - a.min) / (a.max - a.min);
    return a.flip ? hi - t * (hi - lo) : lo + t * (hi - lo);
  };
}

function ticks(a: GradeAxis): number[] {
  if (a.log) {
    const out: number[] = [];
    for (let e = Math.floor(Math.log10(a.min)); e <= Math.ceil(Math.log10(a.max)); e++)
      for (const m of [1, 3]) { const v = m * 10 ** e; if (v >= a.min - 1e-9 && v <= a.max + 1e-9) out.push(+v.toPrecision(6)); }
    return out;
  }
  const span = a.max - a.min;
  const step = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500].find((s) => span / s <= 8) ?? span / 5;
  const out = [];
  for (let v = Math.ceil(a.min / step) * step; v <= a.max + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}

function Chart({ g, plant, sel, pick, colourOf }: { g: Grades; plant: GradePlant | null; sel: string; pick: (id: string) => void;
  colourOf: (cls: string) => string }) {
  const two = !!g.y;
  const x = scale(g.x, P.l, W - P.r);
  const maxSize = Math.max(1, ...g.grades.map((q) => q.size ?? 1));
  const r = (q: Grade) => 4 + Math.sqrt((q.size ?? maxSize / 4) / maxSize) * 14;
  // One-axis strip: put each dot in the first row where its label does not run into the one before.
  const lanes = useMemo(() => {
    const ends: number[] = [], lane: Record<string, number> = {}, left = new Set<string>();
    for (const q of [...g.grades].sort((a, b) => a.x - b.x)) {
      const text = 6 + q.name.split(" (")[0].length * 6.6;
      const toLeft = x(q.x) + r(q) + text > W - P.r;
      const x0 = x(q.x) - r(q) - (toLeft ? text : 0), x1 = x(q.x) + r(q) + (toLeft ? 0 : text);
      let i = ends.findIndex((e) => e < x0);
      if (i < 0) { i = ends.length; ends.push(0); }
      ends[i] = x1; lane[q.id] = i;
      if (toLeft) left.add(q.id);
    }
    return { lane, left, n: Math.max(1, ends.length) };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [g]);
  const LANE = 30;
  const h = two ? H : Math.max(STRIP, P.t + 18 + lanes.n * LANE + P.b);
  const y = two ? scale({ ...g.y!, flip: !g.y!.flip }, P.t, h - P.b) : () => (h - P.b + P.t) / 2;
  const labelled = useMemo(() => new Set([...g.grades].sort((a, b) => (b.size ?? 0) - (a.size ?? 0)).slice(0, two ? 9 : 99).map((q) => q.id)), [g, two]);
  const box = plant?.box;
  return (
    <svg viewBox={`0 0 ${W} ${h}`} className="grade-chart" role="img"
      aria-label={`${g.title}: ${g.grades.length} grades by ${g.x.name.toLowerCase()}${two ? ` and ${g.y!.name.toLowerCase()}` : ""}`}>
      {two ? ticks(g.y!).map((v) => <g key={`y${v}`}><line className="ax" x1={P.l} x2={W - P.r} y1={y(v)} y2={y(v)} />
        <text x={P.l - 6} y={y(v) + 4} textAnchor="end">{v}{g.y!.unit === "°" ? "°" : ""}</text></g>) : null}
      {ticks(g.x).map((v) => <text key={`x${v}`} x={x(v)} y={h - P.b + 16} textAnchor="middle">{v}</text>)}
      <text x={(W + P.l) / 2} y={h - 6} textAnchor="middle">{g.x.name}{g.x.unit ? `, ${g.x.unit}` : ""}{g.x.more ? ` → ${g.x.more}` : ""}</text>
      {two ? <text transform={`translate(13,${h / 2}) rotate(-90)`} textAnchor="middle">{g.y!.name}{g.y!.more ? `: ${g.y!.more} ↑` : ""}</text> : null}
      {box ? (() => {
        const x0 = x(Math.max(g.x.min, box.x[0])), x1 = x(Math.min(g.x.max, box.x[1]));
        const ys = two && box.y ? [y(Math.min(g.y!.max, box.y[1])), y(Math.max(g.y!.min, box.y[0]))] : [P.t, h - P.b];
        return <rect className="grade-zone" x={Math.min(x0, x1)} y={Math.min(ys[0], ys[1])} width={Math.abs(x1 - x0)} height={Math.abs(ys[1] - ys[0])} rx={6} />;
      })() : null}
      {(g.x.cuts ?? []).map((c) => <g key={`cx${c.at}`}><line className="cut" x1={x(c.at)} x2={x(c.at)} y1={P.t} y2={h - P.b} />
        <text x={x(c.at)} y={P.t + 12} textAnchor="middle" className="cut-label">{c.label}</text></g>)}
      {two ? (g.y!.cuts ?? []).map((c) => <g key={`cy${c.at}`}><line className="cut" x1={P.l} x2={W - P.r} y1={y(c.at)} y2={y(c.at)} />
        <text x={W - P.r - 4} y={y(c.at) + (c.side === "below" ? 14 : -5)} textAnchor="end" className="cut-label">{c.label}</text></g>) : null}
      {g.grades.map((q) => {
        const dim = plant ? !inBox(q, plant) : false;
        const right = two ? x(q.x) > W * 0.72 : lanes.left.has(q.id);
        const cy = two ? y(q.y ?? 0) : P.t + 18 + LANE / 2 + (lanes.n - 1 - lanes.lane[q.id]) * LANE;
        return (
          <g key={q.id} className={`grade-dot${dim ? " dim" : ""}${q.id === sel ? " on" : ""}`} onMouseEnter={() => pick(q.id)} onClick={() => pick(q.id)}
            tabIndex={0} onFocus={() => pick(q.id)} role="button" aria-label={`${q.name}: ${q.x} ${g.x.unit ?? ""}${two ? `, ${q.y} ${g.y!.unit ?? ""}` : ""}`}>
            <circle cx={x(q.x)} cy={cy} r={r(q)} fill={colourOf(q.cls)} />
            {labelled.has(q.id) || q.id === sel ? <text x={x(q.x) + (right ? -r(q) - 3 : r(q) + 3)} y={cy + 4} textAnchor={right ? "end" : "start"}>{q.name.split(" (")[0]}</text> : null}
          </g>
        );
      })}
    </svg>
  );
}

function Side({ g, q, plant }: { g: Grades; q: Grade; plant: GradePlant | null }) {
  const two = !!g.y;
  return (
    <div className="grade-side small">
      <div className="muted">Hover or click a dot</div>
      <h3>{q.name}</h3>
      {q.where_names.length ? <div className="muted">{q.where_names.join(", ")}</div> : null}
      <p><b>{q.x}{g.x.unit?.startsWith("%") ? "%" : ` ${g.x.unit ?? ""}`} {g.x.name.toLowerCase()}</b>
        {two ? <> · <b>{q.y}{g.y!.unit === "°" ? "°" : ` ${g.y!.unit ?? ""}`} {g.y!.name}</b></> : null}
        {q.size != null ? <> · about {q.size} {g.size_unit ?? ""}</> : null}{q.year ? <span className="muted"> ({q.year})</span> : null}</p>
      {q.note ? <p>{q.note}</p> : null}
      <div className="muted">{cap(g.plant_noun ?? "plant")} kinds that can use it</div>
      <div className="chips-row">{g.plants.map((p) => <span key={p.id} className={`fit ${inBox(q, p) ? "good" : "bad"}`}>{inBox(q, p) ? "✓" : "✗"} {p.name}</span>)}</div>
      {plant?.why ? <p className="muted">{plant.why}</p> : null}
    </div>
  );
}

function Split({ parts, colours, name }: { parts: number[]; colours: string[]; name: string }) {
  return (
    <span className="grade-split" role="img" aria-label={name}>
      {parts.map((v, i) => v > 0 ? <i key={i} style={{ width: `${v}%`, background: colours[i] }} title={`${v}%`} /> : null)}
    </span>
  );
}

function Countries({ g, colourOf, country }: { g: Grades; colourOf: (cls: string) => string; country: string }) {
  const c = g.countries!;
  const [map, setMap] = useState(false);
  const css = useCss();
  const gradeCols = c.grade_parts.map((_, i) => (i < g.classes.length ? colourOf(g.classes[i].id) : IDLE));
  const plantCols = c.plant_parts.map((_, i) => (i === c.plant_parts.length - 1 ? IDLE : PLANT_COLOURS[i % PLANT_COLOURS.length]));
  const say = (parts: number[], names: string[]) => parts.map((v, i) => (v ? `${names[i]} ${v}%` : "")).filter(Boolean).join(", ");
  const fitHex = { good: css("--good") || "#18794e", mid: css("--warn") || "#b7791f", bad: css("--div-neg-3") || "#c92a2a" };
  const values = c.rows.map((r) => ({ entity_id: r.c, value: { good: 0, mid: 1, bad: 2 }[r.fit], status: "E",
    text: `${r.label}. ${cap(g.noun ?? "grades")}: ${say(r.grades, c.grade_parts)}. ${cap(plural(g))}: ${say(r.plants, c.plant_parts)}` }));
  return (
    <>
      <div className="card-head" style={{ marginTop: 14 }}>
        <h4 style={{ margin: 0 }}>{c.title}</h4>
        <span className="seg small" role="group" aria-label="Show as">
          <button className={!map ? "on" : ""} aria-pressed={!map} onClick={() => setMap(false)}>Table</button>
          <button className={map ? "on" : ""} aria-pressed={map} onClick={() => setMap(true)}>Map</button>
        </span>
      </div>
      {map ? (
        <>
          <div className="route-legend small">{(["good", "mid", "bad"] as const).map((f) => <span key={f}><i style={{ background: fitHex[f] }} />{cap(FIT_WORD[f])}</span>)}
            <span className="muted">Hover a country for its split. Grey: not covered.</span></div>
          <div className="map-box" style={{ height: 320 }}>
            <WorldMap fill values={values} unit="" decimals={0} diverging={false} hideScale selected={[country]}
              scale={{ breaks: [1, 2], colors: [fitHex.good, fitHex.mid, fitHex.bad] }} onPick={(iso3) => window.location.assign(`/entity/${iso3}`)} />
          </div>
        </>
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table className="small grade-table">
            <thead><tr><th>Country</th><th>{cap(g.noun ?? "grades")} it produces</th><th>{cap(plural(g))} it has</th><th>Fit</th><th>What happens</th></tr></thead>
            <tbody>{c.rows.map((r) => (
              <tr key={r.c} className={r.c === country ? "selected" : ""}>
                <td><b>{r.name}</b></td>
                <td><Split parts={r.grades} colours={gradeCols} name={say(r.grades, c.grade_parts)} /></td>
                <td><Split parts={r.plants} colours={plantCols} name={say(r.plants, c.plant_parts)} /></td>
                <td><span className={`fit ${r.fit}`}>{r.label}</span></td>
                <td className="ink-2">{r.note}</td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      <div className="route-legend small">
        <b>{cap(g.noun ?? "grades")}:</b>{c.grade_parts.map((n, i) => <span key={n}><i style={{ background: gradeCols[i] }} />{n}</span>)}
        <b>{cap(plural(g))}:</b>{c.plant_parts.map((n, i) => <span key={n}><i style={{ background: plantCols[i] }} />{n}</span>)}
      </div>
    </>
  );
}

function WhoTakes({ g }: { g: Grades }) {
  const ids = Object.keys(g.buyers ?? {});
  const [id, setId] = useState(ids[0] ?? g.grades[0]?.id);
  const q = g.grades.find((x) => x.id === id) ?? g.grades[0];
  if (!q) return null;
  const buyers = g.buyers?.[q.id] ?? [];
  const whyNot = (p: GradePlant) => {
    const out = (["x", "y"] as const).flatMap((a) => {
      const ax = g[a], b = p.box[a], v = q[a];
      if (!ax || !b || v == null) return [];
      return v < b[0] ? [`${ax.name.toLowerCase()} too low`] : v > b[1] ? [`${ax.name.toLowerCase()} too high`] : [];
    });
    return out.length ? out.join(", ") : "outside what it is built for";
  };
  return (
    <>
      <div className="card-head" style={{ marginTop: 14 }}>
        <h4 style={{ margin: 0 }}>Who can take this {g.noun ?? "grade"}?</h4>
        <select value={q.id} onChange={(e) => setId(e.target.value)} aria-label={`Pick a ${g.noun ?? "grade"}`}>
          {g.grades.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
        </select>
      </div>
      <div className="grade-who small">
        <div>
          <b>Kinds of {g.plant_noun ?? "plant"}</b>
          {g.plants.map((p) => {
            const ok = inBox(q, p);
            const best = p.box.x[1] - p.box.x[0] > 0 && g.plants.every((o) => o === p || !inBox(q, o) || (o.box.x[1] - o.box.x[0]) >= (p.box.x[1] - p.box.x[0]));
            return (
              <div key={p.id} className="grade-krow">
                <span className="nm">{p.name}</span>
                <span className={`fit ${ok ? "good" : "bad"}`}>{ok ? "Can run it" : "Cannot"}</span>
                <span className="muted">{ok ? (!best && p.wasteful ? p.wasteful : "") : whyNot(p)}</span>
              </div>
            );
          })}
        </div>
        <div>
          <b>Who buys it now</b>
          {buyers.length ? buyers.map((b) => (
            <div key={b.name} className="grade-brow"><span>{b.name}</span><span className="bar"><i style={{ width: `${b.share}%` }} /></span><span className="muted">{b.share}%</span></div>
          )) : <p className="muted">No buyer split written for this one yet.</p>}
        </div>
      </div>
      {q.note ? <p className="small ink-2"><b>{q.name}:</b> {q.note}</p> : null}
    </>
  );
}

function Cargoes({ c }: { c: NonNullable<Grades["cargoes"]> }) {
  const [hover, setHover] = useState<number | null>(null);
  const hh = 300;
  const x = (v: number) => P.l + (Math.min(v, 4) / 4) * (W - P.l - P.r);
  const y = (v: number) => P.t + (1 - (Math.max(10, Math.min(v, 45)) - 10) / 35) * (hh - P.b - P.t);
  const max = Math.max(1, ...c.rows.map((r) => r.imports_kbd ?? 0));
  const col = (k: string) => PLANT_COLOURS[["simple", "cracking", "deep"].indexOf(k)] ?? IDLE;
  const h = hover != null ? c.rows[hover] : null;
  return (
    <>
      <div className="card-head" style={{ marginTop: 14 }}>
        <h4 style={{ margin: 0 }}>Real cargoes: what US refineries actually buy{c.year ? `, ${c.year}` : ""}</h4>
      </div>
      <p className="small ink-2" style={{ marginTop: 0 }}>Each dot is a US refinery, placed by the average thickness and sulfur of the crude it imported. Refineries with a coker
        {c.kinds.deep ? ` (average ${c.kinds.deep.api}°, ${c.kinds.deep.sulfur}% sulfur)` : ""} buy heavy, sour crude; those without
        {c.kinds.cracking ? ` (${c.kinds.cracking.api}°, ${c.kinds.cracking.sulfur}%)` : ""} buy lighter, sweeter crude.</p>
      <div className="grade-wrap">
        <svg viewBox={`0 0 ${W} ${hh}`} className="grade-chart" role="img" aria-label="US refineries by the crude they import">
          {[15, 20, 25, 30, 35, 40].map((v) => <g key={v}><line className="ax" x1={P.l} x2={W - P.r} y1={y(v)} y2={y(v)} /><text x={P.l - 6} y={y(v) + 4} textAnchor="end">{v}°</text></g>)}
          {[0, 1, 2, 3, 4].map((v) => <text key={v} x={x(v)} y={hh - P.b + 16} textAnchor="middle">{v}%</text>)}
          <text x={(W + P.l) / 2} y={hh - 6} textAnchor="middle">Average sulfur of the crude it imported</text>
          <text transform={`translate(13,${hh / 2}) rotate(-90)`} textAnchor="middle">Average API gravity ↑</text>
          {c.rows.map((r, i) => (
            <circle key={r.name} cx={x(r.sulfur ?? 0)} cy={y(r.api)} r={3 + Math.sqrt((r.imports_kbd ?? 0) / max) * 13} fill={col(r.kind)}
              className={`grade-cargo${hover === i ? " on" : ""}`} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <title>{r.name}</title></circle>
          ))}
        </svg>
        <div className="grade-side small">
          {h ? <>
            <h3>{h.name}</h3>
            <div className="muted">{h.state} · {cap(h.kind)} refinery{h.kbd ? `, ${h.kbd} thousand barrels a day` : ""}</div>
            <p>Imported about <b>{h.imports_kbd}</b> thousand barrels a day, averaging <b>{h.api}°</b> API and <b>{h.sulfur}%</b> sulfur.</p>
            {h.from.length ? <p>From {h.from.map(([n, s]) => `${n} ${s}%`).join(", ")}.</p> : null}
            {h.note ? <p className="muted">{h.note}</p> : null}
          </> : <p className="muted">Hover a dot for the refinery, its kind and where its crude came from.</p>}
        </div>
      </div>
      <div className="route-legend small">{["deep", "cracking", "simple"].map((k) => <span key={k}><i style={{ background: col(k) }} />{k === "deep" ? "Has a coker" : k === "cracking" ? "Cracker, no coker" : "Simple"}{c.kinds[k] ? ` (${c.kinds[k].count})` : ""}</span>)}
        <span className="muted">Dot size: crude imported. Only refineries that import; EIA hides some importers, and home-grown crude is not counted. Simple plants that buy heavy crude are mostly asphalt plants.</span></div>
      <p className="caption">Source: EIA Company Level Imports (every crude cargo, with its API gravity and sulfur) and the Refinery Capacity Report (each refinery&apos;s units).</p>
    </>
  );
}

export default function SectorGrades({ g, sector, country = "NZL" }: { g: Grades; sector: string; country?: string }) {
  const [plantId, setPlantId] = useState<string>("");
  const [sel, setSel] = useState(g.grades.find((q) => q.id === "brent")?.id ?? g.grades[0]?.id ?? "");
  const colourOf = (cls: string) => COLOURS[((g.classes.find((k) => k.id === cls)?.colour ?? 1) - 1) % COLOURS.length];
  const plant = g.plants.find((p) => p.id === plantId) ?? null;
  const q = g.grades.find((x) => x.id === sel) ?? g.grades[0];
  const ask = () => openAsk({
    title: `${sector}: ${g.title.toLowerCase()}`,
    parts: [
      { key: "description", kind: "description", label: "In short", text: g.summary },
      { key: "data", kind: "data", label: "Grades", text: g.grades.map((x) =>
        `${x.name} (${x.where_names.join(", ")}): ${g.x.name} ${x.x} ${g.x.unit ?? ""}${g.y ? `, ${g.y.name} ${x.y} ${g.y.unit ?? ""}` : ""}${x.size != null ? `, about ${x.size} ${g.size_unit ?? ""}` : ""}. ${x.note ?? ""}`).join("\n") },
      { key: "notes", kind: "notes", label: "Kinds of plant", text: g.plants.map((p) => `${p.name}: ${p.why ?? ""} Can run: ${p.takes.map((t) => g.grades.find((x) => x.id === t)?.name).join(", ")}`).join("\n") },
      ...(g.countries ? [{ key: "countries", kind: "data" as const, label: g.countries.title, text: g.countries.rows.map((r) =>
        `${r.name}: ${r.label}. ${r.note ?? ""}`).join("\n") }] : []),
    ],
  });
  if (!q) return null;
  return (
    <div className="card sector-grades" id="grades">
      <div className="card-head">
        <h3>{g.title} <Help note="sectors_grades" /></h3>
        <span className="chips-row small">
          <span className="seg" role="group" aria-label={`Show what a kind of ${g.plant_noun ?? "plant"} can take`}>
            <button className={!plant ? "on" : ""} aria-pressed={!plant} onClick={() => setPlantId("")}>All</button>
            {g.plants.map((p) => <button key={p.id} className={plantId === p.id ? "on" : ""} aria-pressed={plantId === p.id} onClick={() => setPlantId(p.id)}>{p.name}</button>)}
          </span>
          <CardAsk onAsk={ask} />
        </span>
      </div>
      <p className="route-plain small"><b>In short:</b> {g.summary}</p>
      <div className="grade-wrap">
        <Chart g={g} plant={plant} sel={q.id} pick={setSel} colourOf={colourOf} />
        <Side g={g} q={q} plant={plant} />
      </div>
      <div className="route-legend small">
        {g.classes.map((k) => <span key={k.id}><i style={{ background: colourOf(k.id) }} />{k.name}</span>)}
        <span className="muted">{g.grades.some((q) => q.size != null) ? "Dot size: rough output." : ""}{plant ? ` Shaded: what a ${plant.name.toLowerCase()} can run; faded dots it cannot.` : ` Pick a kind of ${g.plant_noun ?? "plant"} to shade what it can run.`}</span>
      </div>
      {g.countries ? <Countries g={g} colourOf={colourOf} country={country} /> : null}
      <WhoTakes g={g} />
      {g.cargoes ? <Cargoes c={g.cargoes} /> : g.evidence === "us_refineries" ? (
        <p className="caption">The real-cargo check (what each US refinery actually imports) shows after a refresh reads EIA&apos;s refinery files (Settings &gt; Transport and networks: Power plants, power lines and refineries).</p>
      ) : null}
      <p className="caption">Rough, rounded figures, checked by hand; grades drift as fields age and plants are upgraded.{g.sources ? ` Sources: ${g.sources}` : ""}</p>
    </div>
  );
}
