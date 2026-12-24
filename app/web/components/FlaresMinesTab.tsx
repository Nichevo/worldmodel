"use client";

// Satellite > Flares and mines: gas flared by country and at the biggest flares (World Bank
// tracker, with whether each is burning now from FIRMS hot spots), and mine activity (bare ground
// year by year inside each watched mine's outline, from Esri's 10 m land cover).

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Guarded } from "@/components/Grid";
import { type FlaresBoard, type MineRow, type MinesBoard, flaresBoard, minesBoard } from "@/lib/watches";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const pct = (v: number | null | undefined) => (v == null ? "" : `${v > 0 ? "+" : ""}${Math.round(v * 100)}%`);
const mcm = (bcm: number | null | undefined) => (bcm == null ? "" : `${Math.round(bcm * 1000).toLocaleString()}`);
const NOW_WORDS: Record<string, [string, string]> = {
  running: ["Burning", ""], quiet: ["Gone quiet", "check-differs"], new: ["Newly hot", "check-agrees"],
  cold: ["No heat seen", "muted"], unknown: ["Too few days yet", "muted"], "not watched": ["Too small to watch", "muted"],
};
const STATE_WORDS: Record<MineRow["state"], [string, string]> = {
  growing: ["Growing", "check-agrees"], shrinking: ["Shrinking", "check-differs"], steady: ["Steady", ""], unknown: ["Not read yet", "muted"],
};
const near = (a: { lon: number; lat: number }, b: { lon: number; lat: number }) => Math.abs(a.lon - b.lon) < 0.05 && Math.abs(a.lat - b.lat) < 0.05;

function Bars({ values, colour, title }: { values: [number | string, number][]; colour: string; title?: string }) {
  const most = Math.max(1e-9, ...values.map(([, v]) => v));
  return (
    <div style={{ display: "flex", alignItems: "flex-end", gap: 2, height: 26 }} title={title}>
      {values.map(([k, v]) => <div key={k} title={`${k}: ${v.toLocaleString(undefined, { maximumFractionDigits: 2 })}`}
        style={{ width: 6, height: `${(v / most) * 100}%`, minHeight: 1, background: colour }} />)}
    </div>);
}

export default function FlaresMinesTab({ start }: { start?: { lon: number; lat: number } }) {
  const [country, setCountry] = useState<string>("");
  const [f, setF] = useState<FlaresBoard | null>(null);
  const [m, setM] = useState<MinesBoard | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [allMines, setAllMines] = useState(false);
  useEffect(() => { flaresBoard(country || undefined).then(setF).catch((e) => setErr(errText(e))); }, [country]);
  useEffect(() => { minesBoard().then(setM).catch((e) => setErr(errText(e))); }, []);
  const mineRows = useMemo(() => {
    const rows = m?.rows ?? [];
    const read = rows.filter((r) => r.read);
    return allMines ? rows : read.slice(0, 30);
  }, [m, allMines]);
  if (err) return <p className="small error">{err}</p>;
  if (!f || !m) return <p className="small muted">Reading what was kept…</p>;
  const cs = f.countries;
  const named = cs.rows.find((r) => r.entity_id === country);
  return (
    <Guarded>
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Gas burnt off, by country{cs.year ? ` (${cs.year})` : ""}</h3>
        {cs.rows.length ? (
          <>
            <p className="small">The world flared about <b>{cs.world?.toLocaleString(undefined, { maximumFractionDigits: 0 })} billion m³</b> of gas in {cs.year}: gas that came up with oil and was burnt because it could not be used or sold. Click a country for its flares.</p>
            <table className="summary-table small"><thead><tr><th>Country</th><th>Billion m³</th><th>Year before</th><th>Change</th><th>m³ per barrel of oil</th><th>Since {cs.rows[0]?.first_year ?? 2012}</th></tr></thead>
              <tbody>{cs.rows.map((r) => (
                <tr key={r.entity_id} className={r.entity_id === country ? "on" : ""}>
                  <td><button className="link" onClick={() => setCountry(r.entity_id === country ? "" : r.entity_id)}>{r.name}</button></td>
                  <td>{r.bcm?.toFixed(2) ?? ""}</td><td>{r.bcm_before?.toFixed(2) ?? ""}</td>
                  <td className={r.change != null && Math.abs(r.change) >= 0.15 ? (r.change > 0 ? "check-differs" : "check-agrees") : ""}>{pct(r.change)}</td>
                  <td>{r.intensity != null ? r.intensity.toFixed(1) : ""}</td>
                  <td><Bars values={r.line} colour="#e8590c" /></td></tr>))}
              </tbody></table>
          </>) : <p className="small muted">No flaring figures yet: a refresh reads the World Bank&apos;s tracker (Settings &gt; Satellite: Gas flares). If it cannot be downloaded, save its two Excel files into var\manual\wb_gas_flaring and run load.bat wb_gas_flaring.</p>}
        <p className="caption">Red: more flaring than the year before (gas wasted, often a field growing faster than its pipes); green: less. Intensity is gas flared for each barrel of oil produced.</p>
      </div>
      <div className="card">
        <h3 style={{ marginTop: 0 }}>The biggest flares{named ? ` in ${named.name}` : ""}: are they burning now?</h3>
        {f.flares.length ? (
          <table className="summary-table small"><thead><tr><th>Flare</th><th>Kind</th><th>Million m³ ({f.flares[0]?.year ?? ""})</th><th>Year before</th><th>Change</th><th>Now (FIRMS)</th><th /></tr></thead>
            <tbody>{f.flares.map((r) => {
              const [w, cls] = NOW_WORDS[r.now] ?? [r.now, ""];
              return (
                <tr key={r.id} className={start && near(start, r) ? "on" : ""}>
                  <td>{r.name}{r.first_year ? <span className="muted"> · since {r.first_year}</span> : null}</td><td>{r.kind ?? ""}</td>
                  <td>{mcm(r.bcm)}</td><td>{mcm(r.bcm_before)}</td>
                  <td className={r.change != null && Math.abs(r.change) >= 0.3 ? (r.change > 0 ? "check-differs" : "check-agrees") : ""}>{pct(r.change)}</td>
                  <td className={cls}>{w}{r.last_hot && r.now !== "running" ? <span className="muted"> (last {r.last_hot})</span> : null}</td>
                  <td><Link href={`/?at=${r.lon},${r.lat},13&show=gas_flares`}>Map</Link> · <Link href={`/spotting?tab=thennow&lon=${r.lon.toFixed(5)}&lat=${r.lat.toFixed(5)}&z=15`}>Pictures</Link></td></tr>);
            })}</tbody></table>) : <p className="small muted">No flares on the map yet (map layer Ø fills after a refresh).</p>}
        <p className="caption">
          Now: heat seen by NASA FIRMS at the flare in the last 10 days against its usual, read once a day while the app runs ({f.days_kept} day{f.days_kept === 1 ? "" : "s"} kept{f.last_read ? `, last ${f.last_read}` : ""}).
          A big flare gone quiet is a strong sign the oil field or plant behind it stopped, or that its gas is now piped away; cloud can hide a few days.
          {!f.on && <> The plants-running watch is switched off (<Link href="/settings#spotting">Settings &gt; Satellite</Link>).</>} {f.attribution}
        </p>
      </div>
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Mine activity: is the bare ground growing?</h3>
        {!m.on && <p className="small">Mine activity is switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        {m.watched === 0 ? <p className="small muted">No mines on the map yet: a refresh reads the mining polygons (Settings &gt; Satellite: Mines). If the download fails, save global_mining_polygons_v2.gpkg into var\manual\mining_polygons and run load.bat mining_polygons.</p> : (
          <>
            <p className="small">{m.read} of {m.watched} mines read so far (the biggest in the world, New Zealand&apos;s and those in your places){m.read < m.watched ? `; about ${m.left_days} day${m.left_days === 1 ? "" : "s"} to go, two every half hour while the app runs` : ""}.</p>
            <table className="summary-table small"><thead><tr><th>Mine</th><th>Outlined</th><th>Bare ground</th><th>Change</th><th>Each year</th><th>Why watched</th><th /></tr></thead>
              <tbody>{mineRows.map((r) => {
                const [w, cls] = STATE_WORDS[r.state];
                const ys = Object.entries(r.years).sort(([a], [b]) => a.localeCompare(b)).map(([y, v]) => [y, v] as [string, number]);
                return (
                  <tr key={r.id} className={start && near(start, r) ? "on" : ""}>
                    <td>{r.name}</td><td>{Math.round(r.km2 * 100).toLocaleString()} ha</td>
                    <td>{r.last != null ? `${Math.round(r.last).toLocaleString()} ha` : r.error ? <span className="muted">{r.error}</span> : ""}</td>
                    <td className={cls}>{w}{r.change != null && r.state !== "steady" ? ` ${r.change > 0 ? "+" : ""}${Math.round(r.change).toLocaleString()} ha` : ""}{r.share != null && r.state !== "steady" ? ` (${pct(r.share)})` : ""}</td>
                    <td>{ys.length ? <Bars values={ys} colour="#8d6e63" title={`Bare ground ${ys[0][0]}-${ys[ys.length - 1][0]}`} /> : ""}</td>
                    <td className="muted">{r.why}</td>
                    <td><Link href={`/?at=${r.lon},${r.lat},12&show=mines`}>Map</Link> · <Link href={`/spotting?tab=thennow&lon=${r.lon.toFixed(5)}&lat=${r.lat.toFixed(5)}&z=14`}>Pictures</Link></td></tr>);
              })}</tbody></table>
            <p className="small"><button className="link" onClick={() => setAllMines((v) => !v)}>{allMines ? "Show only the mines read" : `Show all ${m.watched} watched mines`}</button></p>
          </>)}
        <p className="caption">Bare ground in and around each mine&apos;s outline (widened a quarter on each side) in Esri&apos;s yearly 10 m land cover, 2017 on. Growing or shrinking means the last two years together are at least 15% and 10 ha up or down on the first two. It says nothing of what is mined, and a mine digging deeper in the same pit shows no change. Growing and shrinking mines reach What changed?. {m.attribution}</p>
      </div>
    </Guarded>
  );
}
