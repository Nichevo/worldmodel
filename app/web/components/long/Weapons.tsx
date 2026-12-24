"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import CardAsk from "@/components/CardAsk";
import Grid from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark } from "@/components/WorldMap";
import { openAsk } from "@/lib/ai";
import { CameraBus } from "@/lib/camera";
import { yl } from "@/lib/long";
import { setMapYear, useMapYear } from "@/lib/longYear";
import { saveSettings } from "@/lib/settings";
import { LEVEL_COLORS, SESHAT_WORDS, timeX, useWeapons, weaponsApi, type Weapon, type WeaponBattle, type WeaponForts,
  type WeaponsOverview } from "@/lib/weapons";

const wiki = (t: string) => `https://en.wikipedia.org/wiki/${encodeURIComponent(t)}`;
const TICKS = [-3000, -2000, -1000, 1, 500, 1000, 1500, 1600, 1700, 1800, 1900, 2000];

// Long history > Weapons: when each weapon first appeared and spread, the battles a new weapon
// decided, how forts changed when cannons came, and Aotearoa's Musket Wars. The World map by
// year can colour each state by the weapons it had ("Weapons then").
export default function Weapons() {
  const { w, error } = useWeapons();
  const [pick, setPick] = useState<string | null>("cannon");
  const router = useRouter();
  const toMap = (y: number) => {
    setMapYear(y);
    saveSettings({ history_map_weapons: true }).catch(() => {});
    router.push("/long?tab=map", { scroll: false });
  };
  if (error) return <p className="error">{error}</p>;
  if (!w) return <p className="muted">Loading…</p>;
  const picked = w.weapons.find((x) => x.id === pick) ?? null;
  return (
    <Grid>
      <Timeline w={w} pick={pick} onPick={setPick} toMap={toMap} />
      {picked && <WeaponCard w={w} x={picked} toMap={toMap} />}
      <TurningPoints w={w} pick={setPick} toMap={toMap} />
      <Grid className="two">
        <Levels w={w} toMap={toMap} />
        <Forts />
      </Grid>
      <Aotearoa w={w} />
    </Grid>
  );
}

function Timeline({ w, pick, onPick, toMap }: { w: WeaponsOverview; pick: string | null; onPick: (id: string) => void; toMap: (y: number) => void }) {
  const year = useMapYear();
  const [rings, setRings] = useState(true);
  const left = 150, width = 840, laneH = 34, top = 30;
  const H = top + w.lanes.length * laneH + 30;
  const lane = new Map(w.lanes.map((l, i) => [l.id, i]));
  const byId = new Map(w.weapons.map((x) => [x.id, x]));
  const x = (y: number) => timeX(y, left, width);
  const labelled = new Map<string, number>();
  const edge = new Map<string, number>();
  return (
    <div className="card">
      <div className="card-head">
        <h3>When each weapon first appeared, and when it was common</h3>
        <CardAsk onAsk={() => openAsk({ title: "Weapons through time", parts: [
          { key: "description", kind: "description", label: "What the chart shows", text: "First known use and common use of weapons, typed in from Wikipedia and military histories." },
          { key: "data", kind: "data", label: "Weapons", text: w.weapons.map((v) => `${v.name}: first ${yl(v.year)}${v.approx ? " (about)" : ""} in ${v.place}${v.common ? `, common by ${yl(v.common)}` : ""}`).join("; ") },
        ] })} />
      </div>
      <div className="long-tools">
        <label className="small"><input type="checkbox" checked={rings} onChange={(e) => setRings(e.target.checked)} /> Turning-point battles</label>
        <span className="small muted">Click a weapon for its card. The dashed line is the year on the World map ({yl(year)}).</span>
      </div>
      <div style={{ overflowX: "auto" }}>
        <svg viewBox={`0 0 ${left + width + 16} ${H}`} style={{ display: "block", width: "100%", minWidth: 760 }} role="img" aria-label="Weapons timeline">
          {w.lanes.map((l, i) => (
            <g key={l.id}>
              {i % 2 === 0 && <rect x={left} y={top + i * laneH} width={width} height={laneH} fill="var(--grid)" opacity={0.35} />}
              <text x={left - 8} y={top + i * laneH + laneH / 2 + 4} textAnchor="end" fontSize={12} fill="var(--ink-2)">{l.name}</text>
            </g>
          ))}
          {TICKS.map((t) => (
            <g key={t}>
              <line x1={x(t)} x2={x(t)} y1={top - 4} y2={H - 26} stroke="var(--border)" />
              <text x={x(t)} y={H - 10} textAnchor="middle" fontSize={11} fill="var(--muted)">{yl(t)}</text>
            </g>
          ))}
          <line x1={x(year)} x2={x(year)} y1={top - 12} y2={H - 26} stroke="var(--accent)" strokeWidth={2} strokeDasharray="4 3" />
          <text x={x(year) + 4} y={top - 14} fontSize={11} fill="var(--accent)" style={{ cursor: "pointer" }} onClick={() => toMap(year)}>World in {yl(year)}</text>
          {w.weapons.map((v) => {
            const i = lane.get(v.lane) ?? 0;
            const cy = top + i * laneH + laneH / 2;
            const n = (labelled.get(v.lane) ?? 0) + 1;
            labelled.set(v.lane, n);
            const on = v.id === pick;
            // Labels alternate above and below the lane; one that would run into the last
            // label on its side is left off (hover or click the dot for its name).
            const side = `${v.lane}:${n % 2}`;
            const wide = v.name.length * 5.4;
            const atEnd = x(v.year) + 7 + wide > left + width + 20;
            const from = atEnd ? x(v.year) - 7 - wide : x(v.year) + 7;
            const show = on || from > (edge.get(side) ?? -1e9) + 4;
            if (show) edge.set(side, from + wide);
            return (
              <g key={v.id} role="button" tabIndex={0} style={{ cursor: "pointer" }} onClick={() => onPick(v.id)}
                onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onPick(v.id)} aria-label={`${v.name}, ${yl(v.year)}`}>
                <title>{`${v.name}: first known ${v.approx ? "about " : ""}${yl(v.year)}, ${v.place}${v.common ? `; common by ${yl(v.common)}` : ""}`}</title>
                {v.common !== null && v.common > v.year && (
                  <rect x={x(v.year)} y={cy - 3} width={Math.max(2, x(v.common) - x(v.year))} height={6} rx={3} fill={LEVEL_COLORS[v.level]} opacity={0.4} />
                )}
                <circle cx={x(v.year)} cy={cy} r={on ? 6.5 : 4.5} fill={LEVEL_COLORS[v.level]} stroke={on ? "var(--ink)" : "none"} strokeWidth={1.5} />
                {show && <text x={atEnd ? x(v.year) - 7 : x(v.year) + 7} textAnchor={atEnd ? "end" : "start"} y={cy + (n % 2 ? -7 : 14)} fontSize={10} fill={on ? "var(--ink)" : "var(--muted)"} fontWeight={on ? 600 : 400}>{v.name}</text>}
              </g>
            );
          })}
          {rings && w.battles.map((b) => {
            const first = byId.get(b.weapons[0]);
            if (!first) return null;
            const cy = top + (lane.get(first.lane) ?? 0) * laneH + laneH / 2;
            return (
              <circle key={b.id} cx={x(b.year)} cy={cy} r={9} fill="none" stroke="var(--accent)" strokeWidth={1.4} style={{ cursor: "pointer" }}
                onClick={() => onPick(first.id)}><title>{`${b.name}, ${yl(b.year)}: ${b.what}`}</title></circle>
            );
          })}
        </svg>
      </div>
      <p className="caption">Dots: first known use (the place and year Wikipedia and the usual histories give; many early dates are rough). Bars:
        until it was in common use where it began. Rings: battles a weapon decided. The time scale is stretched after 1500 so the last five
        centuries have room. Colours are the weapon&apos;s level, the same as &quot;Weapons then&quot; on the World map by year.</p>
    </div>
  );
}

function WeaponCard({ w, x, toMap }: { w: WeaponsOverview; x: Weapon; toMap: (y: number) => void }) {
  const level = w.levels.find((l) => l.id === x.level);
  const battles = w.battles.filter((b) => b.weapons.includes(x.id));
  const hasSpread = Object.keys(x.spread).length > 0 || Object.keys(x.seshat_first).length > 0;
  return (
    <div className="card">
      <div className="card-head">
        <h3><i className="dot" style={{ background: LEVEL_COLORS[x.level] }} /> {x.name}</h3>
        <CardAsk onAsk={() => openAsk({ title: x.name, parts: [
          { key: "description", kind: "description", label: "What it is", text: x.what },
          { key: "data", kind: "data", label: "What is known", text: [`first known use ${x.approx ? "about " : ""}${yl(x.year)} in ${x.place}`,
            x.common ? `common by ${yl(x.common)}` : "", ...Object.entries(x.spread).map(([r, y]) => `${w.regions.find((g) => g.id === r)?.name ?? r}: ${yl(y)}`),
            x.seshat_coded ? `Seshat: ${x.seshat_have} of ${x.seshat_coded} coded states had it` : "",
            ...battles.map((b) => `${b.name} ${yl(b.year)}: ${b.what}`)].filter(Boolean).join(". ") },
        ] })} />
      </div>
      <p className="small" style={{ margin: "0 0 6px" }}>{x.what}</p>
      <dl className="historic-facts small">
        <dt>First known</dt><dd>{x.approx ? "about " : ""}{yl(x.year)}, {x.place}</dd>
        {x.common !== null && <><dt>Common by</dt><dd>{yl(x.common)} <span className="muted">(where it began)</span></dd></>}
        <dt>Level</dt><dd>{level?.name}</dd>
        {x.seshat_coded ? <><dt>Seshat</dt><dd>{x.seshat_have} of the {x.seshat_coded} states Seshat has coded for {SESHAT_WORDS[x.seshat!] ?? x.seshat} had it</dd></> : null}
      </dl>
      {hasSpread && <Spread w={w} x={x} />}
      {battles.length > 0 && (
        <ul className="small" style={{ margin: "6px 0", paddingLeft: 18 }}>
          {battles.map((b) => <li key={b.id}><b>{b.name}</b>, {yl(b.year)}: {b.what}{" "}
            <button className="link small" onClick={() => toMap(b.year)}>See the world then</button></li>)}
        </ul>
      )}
      <p className="small historic-links">
        <a href={wiki(x.wiki)} target="_blank" rel="noreferrer">Wikipedia</a> ·{" "}
        <button className="link small" onClick={() => toMap(x.common ?? x.year)}>Show who had it in {yl(x.common ?? x.year)}</button>
      </p>
    </div>
  );
}

// C. Roughly when each region first used it in war (typed in), and the first state there Seshat has coded with it.
function Spread({ w, x }: { w: WeaponsOverview; x: Weapon }) {
  const rows = w.regions.filter((r) => x.spread[r.id] !== undefined || x.seshat_first[r.id] !== undefined);
  const ys = rows.flatMap((r) => [x.spread[r.id], x.seshat_first[r.id]]).filter((y): y is number => y !== undefined);
  const lo = Math.min(x.year, ...ys), hi = Math.max(x.year + 1, ...ys);
  const pad = Math.max(20, (hi - lo) * 0.06);
  const a = lo - pad, b = hi + pad;
  const left = 170, width = 420, rowH = 22;
  const sx = (y: number) => left + ((y - a) / (b - a)) * width;
  const ticks = niceTicks(a, b);
  return (
    <div style={{ overflowX: "auto" }}>
      <svg viewBox={`0 0 ${left + width + 70} ${rows.length * rowH + 34}`} style={{ width: "100%", maxWidth: 680, display: "block" }} role="img" aria-label={`How ${x.name} spread`}>
        {ticks.map((t) => (
          <g key={t}><line x1={sx(t)} x2={sx(t)} y1={4} y2={rows.length * rowH + 8} stroke="var(--grid)" />
            <text x={sx(t)} y={rows.length * rowH + 24} textAnchor="middle" fontSize={10} fill="var(--muted)">{yl(t)}</text></g>
        ))}
        {rows.map((r, i) => {
          const cy = 14 + i * rowH;
          const typed = x.spread[r.id], first = x.seshat_first[r.id];
          return (
            <g key={r.id}>
              <text x={left - 8} y={cy + 4} textAnchor="end" fontSize={11} fill="var(--ink-2)">{r.name}</text>
              {typed !== undefined && <>
                <line x1={sx(x.year)} x2={sx(typed)} y1={cy} y2={cy} stroke={LEVEL_COLORS[x.level]} strokeOpacity={0.35} strokeWidth={4} />
                <circle cx={sx(typed)} cy={cy} r={5} fill={LEVEL_COLORS[x.level]}><title>{`${r.name}: about ${yl(typed)}`}</title></circle>
                <text x={sx(typed) + 8} y={cy + 4} fontSize={10} fill="var(--muted)">{yl(typed)}</text>
              </>}
              {first !== undefined && (
                <rect x={sx(first) - 4} y={cy - 4} width={8} height={8} transform={`rotate(45 ${sx(first)} ${cy})`} fill="none" stroke="var(--ink)" strokeWidth={1.3}>
                  <title>{`${r.name}: the first state Seshat has coded with it dates from ${yl(first)}`}</title></rect>
              )}
            </g>
          );
        })}
      </svg>
      <p className="caption">Dots: roughly when it was first used in war in each region (typed in; estimates). Diamonds: the first state there that
        Seshat has coded with it (the state&apos;s start year), where Seshat has data.</p>
    </div>
  );
}

function niceTicks(a: number, b: number): number[] {
  const span = b - a;
  const step = [50, 100, 200, 250, 500, 1000, 2000].find((s) => span / s <= 7) ?? 2000;
  const out = [];
  for (let t = Math.ceil(a / step) * step; t <= b; t += step) out.push(t === 0 ? 1 : t);
  return out;
}

// D. Battles a new weapon decided.
function TurningPoints({ w, pick, toMap }: { w: WeaponsOverview; pick: (id: string) => void; toMap: (y: number) => void }) {
  const byId = new Map(w.weapons.map((x) => [x.id, x]));
  const [all, setAll] = useState(false);
  const shown = all ? w.battles : w.battles.slice(0, 12);
  return (
    <div className="card">
      <div className="card-head"><h3>Battles a new weapon decided</h3>
        <CardAsk onAsk={() => openAsk({ title: "Battles a new weapon decided", parts: [{ key: "data", kind: "data", label: "Battles",
          text: w.battles.map((b) => `${b.name} (${yl(b.year)}): ${b.what}`).join("; ") }] })} /></div>
      <div style={{ overflowX: "auto" }}>
        <table className="small">
          <thead><tr><th style={{ textAlign: "right" }}>Year</th><th>Battle</th><th>Weapons</th><th>What changed</th><th /></tr></thead>
          <tbody>
            {shown.map((b: WeaponBattle) => (
              <tr key={b.id}>
                <td style={{ textAlign: "right", whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" }}>{yl(b.year)}</td>
                <td><a href={wiki(b.wiki)} target="_blank" rel="noreferrer">{b.name}</a></td>
                <td>{b.weapons.map((id, i) => <span key={id}>{i ? ", " : ""}<button className="link small" onClick={() => pick(id)}>{byId.get(id)?.name ?? id}</button></span>)}</td>
                <td>{b.what}</td>
                <td><button className="link small" onClick={() => toMap(b.year)}>Map</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {w.battles.length > 12 && <button className="link small" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${w.battles.length}`}</button>}
    </div>
  );
}

// The levels used to colour the World map by year, and where each state's comes from.
function Levels({ w, toMap }: { w: WeaponsOverview; toMap: (y: number) => void }) {
  return (
    <div className="card">
      <div className="card-head"><h3>Weapons then: the levels on the map</h3></div>
      <ul className="small" style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: 4 }}>
        {w.levels.map((l) => (
          <li key={l.id}><i className="dot" style={{ background: LEVEL_COLORS[l.id] }} /> <b>{l.name}</b> <span className="muted">{l.note}</span></li>
        ))}
      </ul>
      <p className="small" style={{ marginTop: 8 }}>
        {w.seshat.states ? `${w.seshat.states.toLocaleString("en")} states are coded by Seshat` : "Seshat's records are not loaded yet (they come with refresh.bat)"};
        the others are estimated from their region&apos;s dates and drawn paler. Nuclear powers ({w.nuclear.map((n) => n.name).join(", ")}) from the year of their first test.
      </p>
      <p className="small">{[-1500, 500, 1450, 1600, 1900, 1950].map((y, i) => <span key={y}>{i ? " · " : "Open the map in "}
        <button className="link small" onClick={() => toMap(y)}>{yl(y)}</button></span>)}</p>
    </div>
  );
}

// F. Castles and forts built, by century (from the castles layer).
function Forts() {
  const [f, setF] = useState<WeaponForts | null>(null);
  useEffect(() => {
    let live = true;
    weaponsApi.forts().then((x) => live && setF(x)).catch(() => live && setF(null));
    return () => { live = false; };
  }, []);
  const rows = (f?.centuries ?? []).filter((c) => c.century >= 1000);
  const max = Math.max(1, ...rows.map((c) => Math.max(c.castle, c.fort + c.star)));
  const H = 170, bw = 16, gap = 46;
  const y = (v: number) => H - (v / max) * (H - 20);
  return (
    <div className="card">
      <div className="card-head"><h3>Castles gave way to gun forts</h3></div>
      {!rows.length ? <p className="small muted">Comes with the castles layer (refresh.bat) for the places with a year built.</p> : (
        <>
          <svg viewBox={`0 0 ${rows.length * gap + 20} ${H + 24}`} style={{ width: "100%", display: "block" }} role="img" aria-label="Castles and forts built by century">
            {rows.map((c, i) => {
              const x0 = 10 + i * gap;
              return (
                <g key={c.century}>
                  <rect x={x0} y={y(c.castle)} width={bw} height={H - y(c.castle)} fill={LEVEL_COLORS[3]}><title>{`${c.century}s: ${c.castle} castles`}</title></rect>
                  <rect x={x0 + bw + 2} y={y(c.fort + c.star)} width={bw} height={H - y(c.fort)} fill={LEVEL_COLORS[5]} opacity={0.55}>
                    <title>{`${c.century}s: ${c.fort} other forts`}</title></rect>
                  <rect x={x0 + bw + 2} y={y(c.star)} width={bw} height={H - y(c.star)} fill={LEVEL_COLORS[5]}><title>{`${c.century}s: ${c.star} star forts`}</title></rect>
                  <text x={x0 + bw} y={H + 16} textAnchor="middle" fontSize={11} fill="var(--muted)">{c.century}s</text>
                </g>
              );
            })}
          </svg>
          <p className="small"><i className="dot" style={{ background: LEVEL_COLORS[3] }} /> Castles · <i className="dot" style={{ background: LEVEL_COLORS[5] }} /> Star forts
            {" "}· <i className="dot" style={{ background: LEVEL_COLORS[5], opacity: 0.55 }} /> Other forts and pā</p>
          <p className="caption">Places in the castles layer (Wikidata) by the century they were built; {f!.undated.toLocaleString("en")} of {f!.total.toLocaleString("en")} have
            no year and are left out. Cannon could break tall walls, so from the 1500s builders made low, thick, angled forts instead.</p>
        </>
      )}
    </div>
  );
}

// E. Aotearoa: the Musket Wars and the gunfighter pā, on a map of New Zealand.
function Aotearoa({ w }: { w: WeaponsOverview }) {
  const bus = useMemo(() => {
    const b = new CameraBus();
    b.own.set("aotearoa", { center: [174.2, -40.6], zoom: 4.4 });
    return b;
  }, []);
  const [picked, setPicked] = useState<string | null>(null);
  const ev = w.aotearoa.events;
  const marks: MapMark[] = ev.map((e, i) => ({
    key: String(i), lng: e.lon, lat: e.lat, color: e.year >= 1845 ? LEVEL_COLORS[6] : LEVEL_COLORS[5], r: 6,
    label: `<b>${e.title}</b>, ${e.year}<br/>${e.what}`, text: `${e.title} ${e.year}`,
  }));
  const one = picked !== null ? ev[+picked] : null;
  return (
    <div className="card">
      <div className="card-head"><h3>Aotearoa: from taiaha to the musket and the gunfighter pā</h3>
        <CardAsk onAsk={() => openAsk({ title: "The Musket Wars and the New Zealand Wars", parts: [
          { key: "description", kind: "description", label: "Summary", text: w.aotearoa.intro },
          { key: "data", kind: "data", label: "Events", text: ev.map((e) => `${e.year} ${e.title}: ${e.what}`).join("; ") }] })} /></div>
      <p className="small">{w.aotearoa.intro}</p>
      <Grid className="two">
        <WorldMap values={[]} unit="" decimals={0} diverging={false} hideScale onPick={() => {}} marks={marks} onMark={setPicked}
          camera={{ bus, id: "aotearoa", group: "aotearoa", linked: false }}
          legend={[{ label: "Musket Wars, 1807 to the 1830s", color: LEVEL_COLORS[5], shape: "dot" }, { label: "New Zealand Wars, from 1845", color: LEVEL_COLORS[6], shape: "dot" }]} />
        <div>
          {one && <p className="small" style={{ marginTop: 0 }}><b>{one.title}, {one.year}.</b> {one.what} <a href={wiki(one.wiki)} target="_blank" rel="noreferrer">Wikipedia</a></p>}
          <ul className="small" style={{ margin: 0, paddingLeft: 18 }}>
            {ev.map((e, i) => <li key={i}><button className="link small" onClick={() => setPicked(String(i))}>{e.year} {e.title}</button></li>)}
          </ul>
          <p className="small historic-links">{w.aotearoa.links.map((l, i) => <span key={l.href}>{i ? " · " : ""}<a href={l.href} target="_blank" rel="noreferrer">{l.label}</a></span>)}</p>
          <p className="small">The pā themselves are in the castles layer: <Link href="/long?tab=map">World map by year</Link>, or the main Map&apos;s Castles, forts and palaces layer.</p>
        </div>
      </Grid>
      <p className="caption">Places and years typed in from NZ History and Wikipedia; the text is a short summary, so follow the links for the full history.</p>
    </div>
  );
}
