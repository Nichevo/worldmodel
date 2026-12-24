"use client";

// What New Zealand's laser surveys (LINZ LiDAR) show for a zone or a ready-made place: every survey on a time line,
// a picture per survey (tree height, shaded ground, steepness, low ground, buildings), the figures over time, and
// between surveys the trees cut and grown, ground that fell or rose (possible slips, digging, fill) and new buildings.

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  BANDS, CHANGE_KEY, type LidarKind, type LidarPair, type LidarResult, type LidarView, lidarFile, lidarResult, lidarWork, m3, num, PATCH_COLOUR, pct,
  type SurveyFigures, VIEW_KEY, VIEWS,
} from "@/lib/lidar";
import { timeText, utc } from "@/lib/format";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");

function Key({ rows }: { rows: [string, string][] }) {
  return (
    <div className="chips-row small" style={{ flexWrap: "wrap", gap: "4px 12px", margin: "6px 0" }}>
      {rows.map(([l, c]) => <span key={l}><i style={{ display: "inline-block", width: 12, height: 12, borderRadius: 3, background: c, marginRight: 4, verticalAlign: -1, border: "1px solid #0002" }} />{l}</span>)}
    </div>
  );
}

function Pic({ src, alt }: { src: string; alt: string }) {
  return (
    <a href={src} target="_blank" rel="noreferrer" title="Open full size">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt={alt} loading="lazy" style={{ width: "100%", maxWidth: 640, display: "block", borderRadius: 6, border: "1px solid var(--border, #ddd)", background: "#fff" }} />
    </a>
  );
}

function Tile({ value, label, strong }: { value: string; label: string; strong?: boolean }) {
  return (
    <div className="card" style={{ padding: "8px 10px", minWidth: 0 }}>
      <div style={{ fontSize: 22, fontWeight: 700, color: strong ? "var(--neg, #c92a2a)" : undefined }}>{value}</div>
      <div className="small muted">{label}</div>
    </div>
  );
}

// One bar per survey: the share of the land in each height band.
function BandsOverTime({ rows }: { rows: { years: string; f: SurveyFigures }[] }) {
  const withBands = rows.filter((r) => r.f.bands);
  if (!withBands.length) return null;
  return (
    <div style={{ margin: "8px 0" }}>
      {withBands.map((r) => (
        <div key={r.years} style={{ display: "grid", gridTemplateColumns: "6.5em minmax(0,1fr)", gap: 8, alignItems: "center", margin: "3px 0" }}>
          <span className="small">{r.years}</span>
          <div style={{ display: "flex", height: 16, borderRadius: 3, overflow: "hidden", border: "1px solid #0001" }}>
            {BANDS.map(([k, label, c]) => {
              const v = r.f.bands?.[k] ?? 0;
              return v > 0 ? <div key={k} title={`${label}: ${pct(v, 1)}`} style={{ width: `${v * 100}%`, background: c }} /> : null;
            })}
          </div>
        </div>))}
      <Key rows={BANDS.map(([, l, c]) => [l, c] as [string, string])} />
    </div>
  );
}

function OverTime({ rows }: { rows: { years: string; f: SurveyFigures }[] }) {
  if (rows.length < 1) return null;
  const line = (label: string, get: (f: SurveyFigures) => string, show = true) => !show ? null : (
    <tr key={label}><td>{label}</td>{rows.map((r) => <td key={r.years} className="num">{get(r.f)}</td>)}</tr>);
  const any = (k: (f: SurveyFigures) => unknown) => rows.some((r) => k(r.f) != null);
  return (
    <div className="scroll">
      <table className="summary-table small">
        <thead><tr><th>Survey</th>{rows.map((r) => <th key={r.years} className="num">{r.years}</th>)}</tr></thead>
        <tbody>
          {line("Trees over 5 m (share of land)", (f) => pct(f.trees_share, 1), any((f) => f.trees_share))}
          {line("Anything over 2 m (canopy)", (f) => pct(f.canopy_share, 1), any((f) => f.canopy_share))}
          {line("Trees: average height", (f) => (f.tree_height_m == null ? "–" : `${f.tree_height_m} m`), any((f) => f.tree_height_m))}
          {line("Tallest trees (top 5%)", (f) => (f.tree_top_m == null ? "–" : `${f.tree_top_m} m`), any((f) => f.tree_top_m))}
          {line("Hedges and shelterbelts", (f) => (f.hedges ? `${num(f.hedges.km, 1)} km (${f.hedges.count})` : "–"), any((f) => f.hedges))}
          {line("Likely buildings", (f) => (f.buildings ? num(f.buildings.count) : "–"), any((f) => f.buildings))}
          {line("Buildings 10 m or taller", (f) => (f.buildings ? num(f.buildings.over_10m) : "–"), any((f) => f.buildings))}
          {line("Building volume", (f) => (f.buildings ? m3(f.buildings.volume_m3) : "–"), any((f) => f.buildings))}
          {line("Sloped roofs facing north", (f) => (f.roofs ? pct(f.roofs.north) : "–"), any((f) => f.roofs))}
          {line("Ground: middle height", (f) => (f.ground ? `${f.ground.middle_m} m` : "–"), any((f) => f.ground))}
          {line("Steep ground (over 25°)", (f) => (f.slope ? pct((f.slope["steep (25-35°)"] ?? 0) + (f.slope["very steep (over 35°)"] ?? 0)) : "–"), any((f) => f.slope))}
          {line("Within 2 m of the sea", (f) => pct(f.low?.["2"], 1), any((f) => f.low))}
          {line("Share of the place covered", (f) => pct(f.cover), true)}
        </tbody>
      </table>
    </div>
  );
}

function PairView({ kind, id, pair }: { kind: LidarKind; id: string; pair: LidarPair }) {
  const f = pair.figures;
  const [show, setShow] = useState<"trees_change" | "ground_change">(pair.files.trees_change ? "trees_change" : "ground_change");
  useEffect(() => { setShow(pair.files.trees_change ? "trees_change" : "ground_change"); }, [pair.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const [allPatches, setAllPatches] = useState(false);
  const rows = allPatches ? pair.patches : pair.patches.slice(0, 15);
  return (
    <>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8, margin: "8px 0" }}>
        {f.trees_lost_ha != null && <Tile value={`${num(f.trees_lost_ha)} ha`} label="tall trees cut or fallen" strong />}
        {f.trees_new_ha != null && <Tile value={`${num(f.trees_new_ha)} ha`} label="new trees now over 5 m" />}
        {f.growth_m != null && <Tile value={`${f.growth_m > 0 ? "+" : ""}${f.growth_m} m`} label={`middle growth where trees stood both times${f.growth_m_year != null ? ` (${f.growth_m_year} m a year)` : ""}`} />}
        {f.fell_ha != null && <Tile value={`${num(f.fell_ha)} ha`} label={`ground fell 0.5 m or more (${m3(f.fell_m3)})`} strong />}
        {f.rose_ha != null && <Tile value={`${num(f.rose_ha)} ha`} label={`ground rose 0.5 m or more (${m3(f.rose_m3)})`} />}
        {f.buildings_new != null && <Tile value={`${num(f.buildings_new)} / ${num(f.buildings_gone)}`} label="possible buildings new / gone" />}
      </div>
      {f.moved && <p className="small warn-text">{f.moved}</p>}
      <div className="chips-row small" role="tablist">
        {pair.files.trees_change && <button className={show === "trees_change" ? "on" : ""} onClick={() => setShow("trees_change")}>Trees cut and grown</button>}
        <button className={show === "ground_change" ? "on" : ""} onClick={() => setShow("ground_change")}>Ground that moved</button>
      </div>
      <Key rows={CHANGE_KEY[show]} />
      {pair.files[show] && <Pic src={lidarFile(kind, id, pair.files[show])} alt={show === "trees_change" ? "Trees cut and grown between the surveys" : "Ground that fell and rose between the surveys"} />}
      {!!pair.patches.length && (
        <>
          <h4>Changed patches ({pair.patches.length})</h4>
          <div className="scroll">
            <table className="summary-table small">
              <thead><tr><th></th><th>What it most likely is</th><th className="num">Size</th><th className="num">Earth moved</th><th className="num">Slope</th><th></th></tr></thead>
              <tbody>{rows.map((p) => (
                <tr key={p.letter}>
                  <td><b style={{ color: PATCH_COLOUR[p.kind] ?? "#333" }}>{p.letter}</b></td>
                  <td>{p.label}</td>
                  <td className="num">{num(p.ha, 2)} ha</td>
                  <td className="num">{p.m3 != null ? `${m3(p.m3)}${p.depth_m ? ` (${p.depth_m} m)` : ""}` : "–"}</td>
                  <td className="num">{p.slope_deg != null ? `${p.slope_deg}°` : "–"}</td>
                  <td><Link href={`/spotting?tab=thennow&lon=${p.lon.toFixed(5)}&lat=${p.lat.toFixed(5)}&z=16`}>look closer</Link></td>
                </tr>))}</tbody>
            </table>
          </div>
          {pair.patches.length > 15 && <button className="link small" onClick={() => setAllPatches(!allPatches)}>{allPatches ? "Show fewer" : `Show all ${pair.patches.length}`}</button>}
        </>)}
      {!!pair.buildings.length && (
        <details className="small"><summary>Possible new and gone buildings ({pair.buildings.length})</summary>
          <ul>{pair.buildings.slice(0, 60).map((p) => (
            <li key={p.letter}>{p.label}, {num(p.ha * 10000)} m² · <Link href={`/spotting?tab=thennow&lon=${p.lon.toFixed(5)}&lat=${p.lat.toFixed(5)}&z=18`}>look closer</Link></li>))}</ul>
        </details>)}
      <p className="caption">Heights are good to about 0.2 m, so changes under 0.5 m are not counted. Every patch is a possibility to check in the aerial photos: under thick trees the ground model can shift between surveys, and a cut forest&apos;s tracks and landings show as ground that moved.</p>
    </>
  );
}

export default function LidarCard({ kind, id, name }: { kind: LidarKind; id: string; name?: string }) {
  const [r, setR] = useState<LidarResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [pick, setPick] = useState<number>(-1);
  const [view, setView] = useState<LidarView>("trees");
  const [pairId, setPairId] = useState<string | null>(null);
  const load = () => lidarResult(kind, id).then((x) => { setR(x); setErr(null); }).catch((e) => setErr(errText(e)));
  useEffect(() => { setR(null); setPick(-1); setPairId(null); load(); }, [kind, id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (r?.state !== "running" && r?.state !== "waiting") return;
    const t = setTimeout(load, 5000);
    return () => clearTimeout(t);
  }, [r]); // eslint-disable-line react-hooks/exhaustive-deps
  const work = () => lidarWork(kind, id).then(load).catch((e) => setErr(errText(e)));

  if (!r) return err ? <div className="card"><p className="small warn-text">Laser surveys: {err}</p></div> : null;
  if (!r.in_nz) return null;
  const surveys = r.surveys ?? [];
  const pairs = r.pairs ?? [];
  const i = pick < 0 || pick >= surveys.length ? surveys.length - 1 : pick;
  const sv = surveys[i];
  const views = VIEWS.filter(([v]) => sv?.files[v]);
  const v = sv?.files[view] ? view : views[0]?.[0] ?? "relief";
  const pair = pairs.find((p) => p.id === pairId) ?? pairs.find((p) => !p.whole_span && p.b === sv?.key) ?? pairs[pairs.length - 1];
  const busy = r.state === "running" || r.state === "waiting";
  const avail = r.available ?? [];

  return (
    <div className="card" style={{ marginTop: 12 }}>
      <h3 style={{ marginTop: 0 }}>From the laser surveys {name ? <span className="muted small">{name}</span> : null}</h3>
      {err && <p className="small warn-text">{err}</p>}
      {busy && <p className="small">Working it out: {r.job?.step ?? "waiting for its turn"}{r.job?.total ? ` (${(r.job.done ?? 0) + 1} of ${r.job.total})` : ""}. A big zone takes a few minutes; the page updates itself.</p>}
      {r.state === "error" && <p className="small warn-text">Could not work it out: {r.job?.error}. <button className="link small" onClick={work}>Try again</button></p>}
      {!surveys.length && !busy && (
        <p className="small">
          {avail.length ? <>{avail.length} laser survey{avail.length > 1 ? "s" : ""} cover{avail.length > 1 ? "" : "s"} this place ({avail.map((a) => a.years).join(", ")}).{" "}
            <button onClick={work}>Work it out</button> <span className="muted">Reads LINZ&apos;s height files (no key), a few minutes; kept on this PC.</span></>
            : r.notes?.[0] ?? "No laser survey covers this place yet. LINZ adds new ones every few months; the zone's checks look for them."}
        </p>)}
      {sv && (
        <>
          <div className="chips-row small" role="tablist" aria-label="Surveys" style={{ flexWrap: "wrap" }}>
            {surveys.map((s, k) => (
              <button key={s.key} className={k === i ? "on" : ""} onClick={() => setPick(k)} title={`${s.title}${s.who.length ? `, paid for by ${s.who.join(", ")}` : ""}${s.trees ? "" : " (bare ground only, no trees)"}`}>
                {s.years}{s.trees ? "" : " (ground only)"}</button>))}
          </div>
          {surveys.length > 1 && <input type="range" min={0} max={surveys.length - 1} value={i} onChange={(e) => setPick(+e.target.value)} aria-label="Survey" style={{ width: "100%", maxWidth: 640 }} />}
          <p className="small muted" style={{ margin: "4px 0" }}>{sv.title}, flown {sv.start === sv.end ? sv.start : `${sv.start} to ${sv.end}`}{sv.who.length ? `, paid for by ${sv.who.join(", ")}` : ""}{sv.made_by.length ? `, flown by ${sv.made_by.join(", ")}` : ""}. Covers {pct(sv.figures.cover)} of the place. {sv.failed ? <span className="warn-text">{sv.failed} files could not be read; work it out again later.</span> : null}</p>
          <div className="chips-row small" role="tablist" aria-label="Picture">
            {views.map(([k, label, hint]) => <button key={k} className={v === k ? "on" : ""} title={hint} onClick={() => setView(k)}>{label}</button>)}
          </div>
          <p className="small muted" style={{ margin: "4px 0" }}>{VIEWS.find(([k]) => k === v)?.[2]}</p>
          <Key rows={VIEW_KEY[v]} />
          {sv.files[v] && <Pic src={lidarFile(kind, id, sv.files[v])} alt={`${VIEWS.find(([k]) => k === v)?.[1]}, ${sv.years}`} />}
          <h4>Over time</h4>
          <BandsOverTime rows={surveys.map((s) => ({ years: s.years, f: s.figures }))} />
          <OverTime rows={surveys.map((s) => ({ years: s.years, f: s.figures }))} />
          {pairs.length > 0 && pair && (
            <>
              <h4>What changed between surveys</h4>
              <div className="chips-row small" role="tablist" aria-label="Between">
                {pairs.map((p) => <button key={p.id} className={p.id === pair.id ? "on" : ""} onClick={() => setPairId(p.id)}>{p.a_years} to {p.b_years}{p.whole_span ? " (whole span)" : ""}</button>)}
              </div>
              <PairView kind={kind} id={id} pair={pair} />
            </>)}
          {surveys.length === 1 && <p className="small muted">One survey so far, so no changes yet. When LINZ adds another over this place it is worked out and compared.</p>}
          {!!r.new_surveys?.length && <p className="small">LINZ has added {r.new_surveys.length} survey{r.new_surveys.length > 1 ? "s" : ""} here since: <button onClick={work} disabled={busy}>Work it out again</button></p>}
          {r.notes?.map((n) => <p key={n} className="small muted">{n}</p>)}
          <p className="caption">
            {r.attribution} Read at {r.cell_m} m, {r.worked_out ? `worked out ${timeText(utc(r.worked_out))}` : ""}.{" "}
            <button className="link small" onClick={work} disabled={busy}>Work it out again</button> · <Link href="/spotting?tab=lidar">All laser surveys</Link> ·
            Map layers Ā Ă ă show the same on the main map, zoomed in.
          </p>
        </>)}
    </div>
  );
}
