"use client";

import { useEffect, useRef, useState } from "react";
import AskButton from "@/components/AskButton";
import { get } from "@/lib/api";
import ResearchNote from "@/components/ResearchNote";
import { timeText } from "@/lib/format";
import { textIn } from "@/lib/look";

// Space > Earth orbit: how close orbit is to a debris chain reaction (Kessler syndrome).
// Four plain signals, then objects by height, objects in orbit over time with the big breakups,
// the breakups themselves, this week's close approaches (CelesTrak SOCRATES), objects added vs
// fallen back, and ESA's yearly health index. Everything but the approaches comes from the
// satellite catalogue the refresh already reads (source celestrak_satcat).

type Breakup = { launch: string; what: string; year: number | null; cause: string | null; kind: string | null; pieces: number; still_up: number };
type Catalogue = {
  today: string; file_date: string;
  in_orbit: { satellites: number; working: number; dead: number; rocket_bodies: number; debris: number; total: number };
  higher: Record<string, number>; step_km: number;
  shelf: [number, number, number, number, number][];
  zone: { low: number; high: number; working: number; junk: number; ratio: number | null };
  history: [number, number, number, number][];
  breakups: Breakup[];
  ins_outs: [number, number, number][];
};
type Row = [string, string, string, string, string, number, number | null, number | null];
type Approaches = {
  on: boolean; job: { state: string; error?: string }; usual: number | null; days_saved: number;
  days: { day: string; total: number; within_1km: number }[];
  have: null | { fetched: string; total: number; within_1km: number; within_100m: number; with_debris: number; with_starlink: number; formation: number; first: string; last: string; by_prob: Row[]; by_range: Row[] };
};
type Signal = { id: string; label: string; value: string; level: "bad" | "warn" | "ok" | "none"; say: string };
type Esa = { year: number; value: number; about?: boolean; note?: string; url?: string };
type Orbit = { catalogue: Catalogue | null; approaches: Approaches; esa_index: Esa[]; signals: Signal[] };

const C = { working: "var(--series-3)", dead: "#9aa3ad", rb: "var(--series-4)", deb: "var(--bad)" };
const LEVEL: Record<Signal["level"], [string, string]> = { bad: ["var(--bad)", "Red"], warn: ["var(--series-4)", "Amber"], ok: ["var(--good)", "Green"], none: ["#9aa3ad", "Waiting"] };
const f = (n: number) => n.toLocaleString();
const when = (s: string) => timeText(`${s.replace(" ", "T")}Z`, { year: false, weekday: true });
const miss = (km: number) => km < 1 ? `${Math.round(km * 1000)} m` : `${km.toFixed(1)} km`;
const chance = (p: number | null) => p == null ? "" : p >= 0.5 ? "1 in 2 or more" : `1 in ${f(Math.round(1 / p))}`;
const chanceLevel = (p: number | null) => p == null ? "none" : p >= 1e-4 ? "bad" : p >= 1e-5 ? "warn" : "ok";
const Key = ({ items }: { items: [string, string][] }) => (
  <div className="chips-row small" style={{ gap: 14, flexWrap: "wrap", margin: "4px 0 8px" }}>
    {items.map(([c, t]) => <span key={t}><span className="swatch" style={{ background: c }} /> {t}</span>)}
  </div>
);
const Tag = ({ level, children }: { level: Signal["level"]; children: React.ReactNode }) => (
  <span className="small" style={{ padding: "1px 8px", borderRadius: 999, whiteSpace: "nowrap", fontWeight: 600, color: textIn(LEVEL[level][0]), background: `color-mix(in srgb, ${LEVEL[level][0]} 15%, transparent)` }}>{children}</span>
);

function Shelf({ cat }: { cat: Catalogue }) {
  const rows = cat.shelf.filter((r) => r[0] <= 1950);
  const sorted = rows.map((r) => r[1] + r[2] + r[3] + r[4]).sort((a, b) => b - a);
  const cap = Math.max(500, Math.ceil((sorted[1] ?? sorted[0] ?? 1) * 1.15 / 500) * 500); // the biggest row (Starlink) may run off
  return (
    <div style={{ display: "grid", gridTemplateColumns: "auto minmax(0,1fr) auto", gap: "2px 10px", alignItems: "center", fontSize: 13 }}>
      {rows.slice().reverse().map((r) => {
        const total = r[1] + r[2] + r[3] + r[4];
        const zone = r[2] + r[3] + r[4] > r[1];
        let left = cap;
        const parts = ([[r[1], C.working], [r[2], C.dead], [r[3], C.rb], [r[4], C.deb]] as [number, string][]).map(([v, c], i) => {
          const w = Math.min(v, left); left -= w;
          return <span key={i} style={{ width: `${(w / cap) * 100}%`, background: c, height: "100%" }} />;
        });
        return [
          <span key={`h${r[0]}`} className="muted" style={{ textAlign: "right", whiteSpace: "nowrap" }}>{f(r[0])}–{f(r[0] + cat.step_km)} km</span>,
          <span key={`b${r[0]}`} title={`${f(r[1])} working, ${f(r[2])} dead, ${f(r[3])} rocket stages, ${f(r[4])} debris`}
            style={{ display: "flex", height: 14, background: zone ? "color-mix(in srgb, var(--bad) 10%, transparent)" : undefined, position: "relative" }}>
            {parts}{total > cap && <span style={{ position: "absolute", right: 0, top: -2, bottom: -2, width: 8, background: "repeating-linear-gradient(135deg, var(--bg) 0 2px, transparent 2px 5px)" }} />}
          </span>,
          <span key={`n${r[0]}`} className="muted num" style={{ whiteSpace: "nowrap" }}>{f(total)}</span>,
        ];
      })}
      <span />
      <span className="caption" style={{ gridColumn: "2 / 4" }}>Scale stops at {f(cap)}; a row that runs off the end is cut. Shaded rows: junk outnumbers working satellites.</span>
    </div>
  );
}

function History({ cat }: { cat: Catalogue }) {
  const box = useRef<SVGSVGElement>(null);
  const [w, setW] = useState(800);
  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => setW(e.contentRect.width));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  const H = 300, m = { l: 52, r: w < 520 ? 12 : 150, t: 16, b: 26 };
  const h = cat.history;
  const y0 = h[0][0], y1 = h[h.length - 1][0];
  const max = Math.max(...h.map((r) => Math.max(r[1], r[2], r[3])));
  const top = Math.ceil(max / 5000) * 5000;
  const x = (y: number) => m.l + ((y - y0) / Math.max(1, y1 - y0)) * (w - m.l - m.r);
  const y = (v: number) => m.t + (1 - v / top) * (H - m.t - m.b);
  const ticks = Array.from({ length: top / 5000 + 1 }, (_, i) => i * 5000);
  const years = Array.from({ length: 20 }, (_, i) => 1960 + i * (w < 520 ? 20 : 10)).filter((t) => t >= y0 && t <= y1 - 3);
  const marks = cat.breakups.filter((b) => b.year && (b.kind === "weapon" || b.kind === "crash") && b.year >= y0)
    .filter((b, i, a) => a.findIndex((o) => o.year === b.year) === i);
  const at = (yr: number) => h.find((r) => r[0] === yr) ?? h[h.length - 1];
  const series: [number, string, string][] = [[1, C.working, "Satellites"], [2, C.rb, "Rocket stages"], [3, C.deb, "Debris"]];
  const last = h[h.length - 1];
  return (
    <svg ref={box} style={{ width: "100%", height: H, display: "block" }} role="img" aria-label="Objects in orbit by year">
      {ticks.map((v) => <g key={v}><line x1={m.l} x2={w - m.r} y1={y(v)} y2={y(v)} stroke="var(--border, #ddd)" />
        <text x={m.l - 8} y={y(v) + 4} textAnchor="end" fontSize={12} fill="currentColor" opacity={0.65}>{f(v)}</text></g>)}
      {years.map((t) => <text key={t} x={x(t)} y={H - 6} textAnchor="middle" fontSize={12} fill="currentColor" opacity={0.65}>{t}</text>)}
      {series.map(([i, c, n]) => <g key={n}>
        <path d={h.map((r, k) => `${k ? "L" : "M"}${x(r[0]).toFixed(1)},${y(r[i]).toFixed(1)}`).join("")} fill="none" stroke={c} strokeWidth={i === 2 ? 2 : 3} />
        {w >= 520 && <text x={x(y1) + 8} y={y(last[i]) + 4 + (i === 2 ? 8 : 0)} fontSize={12} fontWeight={600} fill={c}>{n} {f(last[i])}</text>}
      </g>)}
      {marks.map((b, k) => <g key={b.launch}>
        <circle cx={x(b.year!)} cy={y(at(b.year!)[3])} r={5} fill="var(--bg)" stroke={C.deb} strokeWidth={2}><title>{`${b.year}: ${b.what}, ${b.cause}`}</title></circle>
        {w >= 520 && <text x={x(b.year!)} y={y(at(b.year!)[3]) - 12 - (k % 3) * 15} textAnchor="middle" fontSize={12} fill="currentColor" opacity={0.75}>{b.cause?.replace(/ with .*/, "")}</text>}
      </g>)}
    </svg>
  );
}

export default function OrbitView() {
  const [d, setD] = useState<Orbit | null>(null);
  const [failed, setFailed] = useState(false);
  const [order, setOrder] = useState<"prob" | "range">("prob");
  const load = () => get<Orbit>("/space/orbit").then(setD).catch(() => setFailed(true));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (d?.approaches.job.state !== "running") return;
    const t = setTimeout(load, 5000);
    return () => clearTimeout(t);
  }, [d]);
  if (failed) return <section className="card"><p className="small">The Earth orbit numbers could not be read: the API did not answer.</p></section>;
  if (!d) return <section className="card"><p className="small muted">Working out the numbers from the satellite catalogue…</p></section>;
  const cat = d.catalogue, app = d.approaches, have = app.have;
  const rows = have ? (order === "prob" ? have.by_prob : have.by_range).slice(0, 15) : [];
  const esa = [...d.esa_index].sort((a, b) => a.year - b.year);
  const esaTop = Math.max(10, ...esa.map((e) => e.value)) * 1.2;
  const maxIo = cat ? Math.max(...cat.ins_outs.map((r) => Math.max(r[1], r[2])), 1) : 1;
  return (
    <div style={{ display: "grid", gap: 14, minWidth: 0, gridTemplateColumns: "minmax(0, 1fr)" }}>
      <section className="card">
        <div className="title-row"><h2 style={{ margin: 0 }}>Is a debris chain reaction building?</h2>
          <AskButton title="Earth orbit and Kessler syndrome" parts={() => [
            { key: "signals", kind: "data", label: "Signals", text: d.signals.map((s) => `${s.label}: ${s.value} (${s.say})`).join("\n") },
            ...(cat ? [{ key: "breakups", kind: "data" as const, label: "Biggest breakups", text: cat.breakups.slice(0, 12).map((b) => `${b.what} ${b.year ?? ""}: ${b.pieces} pieces, ${b.still_up} still up (${b.cause ?? "cause not listed"})`).join("\n") },
              { key: "shelf", kind: "data" as const, label: "Objects by height (km: working, dead, rocket stages, debris)", text: cat.shelf.map((r) => r.join(", ")).join("\n") }] : []),
          ]} /></div>
        <p className="small ink-2" style={{ maxWidth: 860, marginTop: 4 }}>
          Kessler syndrome is when orbit gets so crowded that one crash makes debris that causes more crashes, on and on. The four signals below are simple rules on the numbers further down, not a forecast.
        </p>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 220px), 1fr))", gap: 10 }}>
          {d.signals.map((s) => (
            <div key={s.id} style={{ borderLeft: `6px solid ${LEVEL[s.level][0]}`, padding: "8px 12px", background: "color-mix(in srgb, var(--ink, #000) 4%, transparent)", borderRadius: 8 }}>
              <div className="small" style={{ color: textIn(LEVEL[s.level][0]), fontWeight: 600 }}>{LEVEL[s.level][1]}: {s.label}</div>
              <div style={{ fontSize: 28, fontWeight: 600, lineHeight: 1.15, whiteSpace: "nowrap" }}>{s.value}</div>
              <div className="small ink-2">{s.say}</div>
            </div>))}
        </div>
      </section>

      {!cat ? <section className="card"><p className="small">No satellite catalogue yet. It comes with the next refresh (source CelesTrak satellite catalogue), or save <a href="https://celestrak.org/pub/satcat.csv">satcat.csv</a> into var\manual\celestrak_satcat.</p></section> : (<>
        <div className="chips-row" style={{ gap: 14, alignItems: "stretch", flexWrap: "wrap" }}>
          <section className="card" style={{ flex: "3 1 520px", minWidth: 0 }}>
            <h3 style={{ marginTop: 0 }}>Where the junk is: most debris sits above the working satellites</h3>
            <p className="small muted">Every tracked object still in orbit by its average height, in {cat.step_km} km steps, up to 2,000 km. Higher up: {f(cat.higher.middle ?? 0)} in middle orbits (navigation), {f(cat.higher.geo ?? 0)} around geostationary height, {f(cat.higher.beyond ?? 0)} beyond.</p>
            <Key items={[[C.working, "Working satellites"], [C.dead, "Dead or unknown satellites"], [C.rb, "Spent rocket stages"], [C.deb, "Debris pieces"]]} />
            <Shelf cat={cat} />
          </section>
          <section className="card" style={{ flex: "2 1 300px", minWidth: 0 }}>
            <h3 style={{ marginTop: 0 }}>Why height matters <ResearchNote at="page.space.orbit" /></h3>
            <ol className="small" style={{ paddingLeft: 18, display: "grid", gap: 8 }}>
              <li><b>One hit.</b> Objects meet at up to about 15 km a second. Even a 1 cm piece can wreck a satellite.</li>
              <li><b>Hundreds of pieces.</b> The 2009 crash of Iridium 33 and Cosmos 2251 made over 2,000 tracked pieces.</li>
              <li><b>Low junk falls, high junk stays.</b> Air drag pulls pieces below about 550 km down within a few years. From about 750 to 1,000 km they stay for decades to centuries.</li>
              <li><b>The chain.</b> Where pieces stay up and are packed tight, new crashes can happen faster than drag clears them. ESA says debris would keep growing even if nothing more were launched.</li>
            </ol>
            <p className="small" style={{ borderLeft: `3px solid ${C.deb}`, paddingLeft: 10 }}>
              The {f(cat.zone.low)} to {f(cat.zone.high)} km band is the one to watch: {f(cat.zone.junk)} pieces of junk to {f(cat.zone.working)} working satellites. Starlink, lower down, is crowded but cleans itself within years.
            </p>
            <p className="caption">In orbit now: {f(cat.in_orbit.working)} working satellites, {f(cat.in_orbit.dead)} dead ones, {f(cat.in_orbit.rocket_bodies)} rocket stages, {f(cat.in_orbit.debris)} debris pieces. ESA estimates over a million pieces bigger than 1 cm that are too small to track.</p>
          </section>
        </div>

        <section className="card">
          <h3 style={{ marginTop: 0 }}>Tracked objects in orbit at each year&apos;s end</h3>
          <p className="small muted">Circles mark the biggest weapon tests and crashes. Debris pieces count from the year the broken object was launched, as the catalogue records them, so old launches pick up pieces later. Falls in debris mostly follow the Sun&apos;s busy years, when the upper air swells and drags low pieces down.</p>
          <Key items={[[C.working, "Satellites (working or not)"], [C.rb, "Spent rocket stages"], [C.deb, "Debris pieces"]]} />
          <History cat={cat} />
        </section>

        <div className="chips-row" style={{ gap: 14, alignItems: "stretch", flexWrap: "wrap" }}>
          <section className="card" style={{ flex: "1 1 440px", minWidth: 0 }}>
            <h3 style={{ marginTop: 0 }}>Biggest breakups</h3>
            <div style={{ overflowX: "auto" }}><table className="table small">
              <thead><tr><th>Year</th><th>What broke</th><th>Cause</th><th className="num">Pieces</th><th className="num">Still up</th></tr></thead>
              <tbody>{cat.breakups.slice(0, 12).map((b) => (
                <tr key={b.launch}><td>{b.year ?? ""}</td><td>{b.what}</td>
                  <td>{b.cause ? <Tag level={b.kind === "weapon" || b.kind === "crash" ? "bad" : "warn"}>{b.cause}</Tag> : <span className="muted">not listed (launch {b.launch})</span>}</td>
                  <td className="num">{f(b.pieces)}</td><td className="num">{f(b.still_up)}</td></tr>))}</tbody>
            </table></div>
            <p className="caption">Pieces are tracked debris grouped by the launch they came from. Years and causes come from a short typed-in list (contract space_orbit.yaml).</p>
          </section>
          <section className="card" style={{ flex: "1 1 440px", minWidth: 0 }}>
            <h3 style={{ marginTop: 0 }}>Close approaches in the next 7 days{have ? `: ${f(have.total)} within 5 km` : ""}</h3>
            {!app.on ? <p className="small">Switched off in Settings &gt; Maps (Close approaches in orbit).</p>
              : !have ? <p className="small">{app.job.state === "running" ? "Reading CelesTrak's close approach list (about 20 MB)…" : app.job.error ?? "Not read yet."}</p>
              : <>
                <p className="small muted">From CelesTrak SOCRATES: each working satellite checked against everything else, read {when(have.fetched.slice(0, 19).replace("T", " "))}. {f(have.within_1km)} pass within 1 km and {f(have.within_100m)} within 100 m; {f(have.with_debris)} involve debris or a rocket stage. {f(have.formation)} pairs flying together (docked or in formation) are left out.</p>
                <div className="seg" role="group" aria-label="Order">
                  <button className={order === "prob" ? "on" : ""} aria-pressed={order === "prob"} onClick={() => setOrder("prob")}>Riskiest</button>
                  <button className={order === "range" ? "on" : ""} aria-pressed={order === "range"} onClick={() => setOrder("range")}>Closest</button>
                </div>
                <div style={{ overflowX: "auto" }}><table className="table small">
                  <thead><tr><th>Closest at</th><th>Satellite</th><th>Other object</th><th className="num">Miss by</th><th className="num">Worst-case chance</th></tr></thead>
                  <tbody>{rows.map((r, i) => (
                    <tr key={i}><td style={{ whiteSpace: "nowrap" }}>{when(r[0])}</td><td>{r[2]}</td><td>{r[4]}</td><td className="num">{miss(r[5])}</td>
                      <td className="num"><Tag level={chanceLevel(r[7])}>{chance(r[7])}</Tag></td></tr>))}</tbody>
                </table></div>
                <p className="caption">&quot;Worst-case chance&quot; is SOCRATES&apos; maximum probability: the chance if the positions are as uncertain as makes a hit most likely, so real chances are usually lower. Operators often move a satellite at about 1 in 10,000. Times are in your computer&apos;s time zone. {app.usual ? `A usual week has about ${f(app.usual)} approaches within 5 km.` : `A usual level shows after two weeks of saving (${app.days_saved} so far).`}</p>
              </>}
          </section>
        </div>

        <div className="chips-row" style={{ gap: 14, alignItems: "stretch", flexWrap: "wrap" }}>
          <section className="card" style={{ flex: "1 1 440px", minWidth: 0 }}>
            <h3 style={{ marginTop: 0 }}>Objects added vs objects that fell back</h3>
            <Key items={[[C.working, "Added (launched that year)"], ["#9aa3ad", "Fell back and burned up"]]} />
            <div style={{ display: "grid", gridTemplateColumns: "auto minmax(0,1fr) auto", gap: "4px 10px", alignItems: "center", fontSize: 13 }}>
              {cat.ins_outs.map(([yr, a, b]) => [
                <span key={`y${yr}`} className="muted">{yr}</span>,
                <span key={`b${yr}`}><span style={{ display: "block", height: 9, width: `${(a / maxIo) * 100}%`, background: C.working, borderRadius: 2 }} />
                  <span style={{ display: "block", height: 9, marginTop: 2, width: `${(b / maxIo) * 100}%`, background: "#9aa3ad", borderRadius: 2 }} /></span>,
                <span key={`n${yr}`} className="muted num" style={{ whiteSpace: "nowrap" }}>+{f(a)} / −{f(b)}</span>])}
            </div>
            <p className="caption">{cat.today.slice(0, 4)} runs to {cat.file_date}, the date of the catalogue file.</p>
          </section>
          <section className="card" style={{ flex: "1 1 440px", minWidth: 0 }}>
            <h3 style={{ marginTop: 0 }}>ESA&apos;s health index</h3>
            <p className="small muted">ESA&apos;s yearly score for how much strain orbit is under. 1 is the level it counts as sustainable; above 1 is that many times more strain, and debris keeps growing even with no more launches.</p>
            {esa.map((e) => (
              <div key={e.year} style={{ display: "grid", gridTemplateColumns: "auto minmax(0,1fr) auto", gap: 10, alignItems: "center", margin: "6px 0" }}>
                <span className="small muted">{e.url ? <a href={e.url}>{e.year} report</a> : `${e.year} report`}</span>
                <span style={{ position: "relative", height: 14, background: "color-mix(in srgb, var(--ink, #000) 8%, transparent)", borderRadius: 7 }}>
                  <span style={{ position: "absolute", inset: 0, width: `${(e.value / esaTop) * 100}%`, background: e.value > 1 ? C.deb : "var(--good)", borderRadius: 7 }} />
                  <span style={{ position: "absolute", left: `${(1 / esaTop) * 100}%`, top: -3, bottom: -3, width: 2, background: "var(--good)" }} title="1 = sustainable" />
                </span>
                <b className="num">{e.about ? "about " : ""}{e.value}</b>
              </div>))}
            <p className="caption">Green line: 1, sustainable. {esa[esa.length - 1]?.note ?? ""} Typed in by hand from each year&apos;s report (contract space_orbit.yaml).</p>
          </section>
        </div>
        <p className="caption">Satellite catalogue: CelesTrak SATCAT (from the US Space Force catalogue), file of {cat.file_date}. Close approaches: CelesTrak SOCRATES Plus. Health index: ESA Space Environment Report. Debris from the biggest breakups can be shown on the map&apos;s Satellites now layer (Settings &gt; Map).</p>
      </>)}
    </div>
  );
}
