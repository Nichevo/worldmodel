"use client";

// Satellite > Dark ships: radar spots with no AIS (Global Fishing Watch, checked against the ships
// this app saved) and ships that went silent at sea, for the area in view, each with how sure
// to be and why, and your marks (looks right / wrong) kept as hit rates.

import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import { Guarded } from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark } from "@/components/WorldMap";
import { useSettings } from "@/lib/settings";
import {
  CONF_LABEL, type Confidence, confClass, type Mark, radarSpots, type RadarSpot, setWatchMark, type Silence, watchMarks, type WatchRate, wentDark,
} from "@/lib/watches";

type Spots = Awaited<ReturnType<typeof radarSpots>>;
type Gaps = Awaited<ReturnType<typeof wentDark>>;
const AREAS: [string, number[]][] = [
  ["Hauraki Gulf", [174.3, -37.2, 176.2, -35.9]], ["Cook Strait", [173.6, -41.8, 175.4, -40.6]], ["Chatham Rise", [176, -45, 184, -42]],
  ["Gulf of Oman", [55.5, 23.5, 60.5, 26.8]], ["Red Sea south", [41.5, 11.5, 44.5, 15.5]], ["South China Sea north", [111, 15, 118, 21]],
  ["Argentine shelf edge", [-62, -48, -56, -42]],
];
const when = (s: string | null | undefined) => (s ? `${s.slice(0, 16).replace("T", " ")} UTC` : "");
const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");

function Conf({ c }: { c: Confidence | null }) {
  return c ? <span className={`chip-conf ${confClass(c)}`}>{CONF_LABEL[c]}</span> : <span className="muted">had AIS</span>;
}

function MarkButtons({ kind, id, about, marks, onMark }: { kind: "radar" | "dark"; id: string; about: Record<string, unknown>; marks: Record<string, Mark>;
  onMark: () => void }) {
  const m = marks[`${kind}|${id}`]?.mark;
  const put = (v: "yes" | "no") => setWatchMark(kind, id, m === v ? null : v, about).then(onMark).catch(() => undefined);
  return (
    <span className="chips-row small" style={{ margin: 0 }}>
      <button className={m === "yes" ? "on" : ""} onClick={() => put("yes")} title={kind === "radar" ? "You checked: it looks like a ship with no AIS" : "You checked: it really did go dark"}>✓ Looks right</button>
      <button className={m === "no" ? "on" : ""} onClick={() => put("no")} title="You checked: it was something else (a gap in reception, a rock, a wave, a known ship)">✗ Wrong</button>
    </span>
  );
}

export default function DarkShipsTab({ start }: { start?: { lon: number; lat: number } }) {
  const s = useSettings();
  const map = useRef<maplibregl.Map | null>(null);
  const [bbox, setBbox] = useState<number[]>(() => start ? [start.lon - 1, start.lat - 0.8, start.lon + 1, start.lat + 0.8] : AREAS[0][1]);
  const [spots, setSpots] = useState<Spots | null>(null);
  const [gaps, setGaps] = useState<Gaps | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [days, setDays] = useState(14);
  const [show, setShow] = useState<"possible" | "all">("possible");
  const [minConf, setMinConf] = useState<Confidence>("low");
  const [marks, setMarks] = useState<Record<string, Mark>>({});
  const [rates, setRates] = useState<WatchRate[]>([]);
  const loadMarks = () => watchMarks().then((d) => { setMarks(d.marks); setRates(d.hit_rates); }).catch(() => undefined);
  const look = (b: number[]) => {
    setBbox(b);
    setBusy(true);
    setErr(null);
    Promise.allSettled([radarSpots(b, days), wentDark(b, 7)]).then(([a, g]) => {
      if (a.status === "fulfilled") setSpots(a.value); else setErr(errText(a.reason));
      if (g.status === "fulfilled") setGaps(g.value);
      setBusy(false);
    });
  };
  useEffect(() => { look(bbox); loadMarks(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const m = map.current;
    if (m) m.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 20, duration: 600 });
  }, [bbox]);
  const viewBox = (): number[] | null => {
    const m = map.current;
    if (!m) return null;
    const b = m.getBounds();
    return [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map((v) => Math.round(v * 100) / 100);
  };
  const rank: Record<Confidence, number> = { low: 0, medium: 1, high: 2 };
  const rows = useMemo(() => (spots?.features ?? []).map((f) => ({ ...f.properties, lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1] }))
    .filter((p) => (show === "all" ? true : !p.matched && rank[p.confidence ?? "low"] >= rank[minConf]))
    .sort((a, b) => (a.matched === b.matched ? (rank[b.confidence ?? "low"] - rank[a.confidence ?? "low"]) || b.when.localeCompare(a.when) : a.matched ? 1 : -1)),
  [spots, show, minConf]); // eslint-disable-line react-hooks/exhaustive-deps
  const silences = useMemo(() => (gaps?.features ?? []).map((f) => ({ ...f.properties, lon: f.geometry.coordinates[0], lat: f.geometry.coordinates[1] }))
    .filter((p) => rank[p.confidence] >= rank[minConf]).sort((a, b) => rank[b.confidence] - rank[a.confidence] || b.last_heard.localeCompare(a.last_heard)),
  [gaps, minConf]); // eslint-disable-line react-hooks/exhaustive-deps
  const marksOn: MapMark[] = useMemo(() => [
    ...(spots?.features ?? []).map((f, i) => {
      const p = f.properties;
      return { key: `r:${i}`, lng: f.geometry.coordinates[0], lat: f.geometry.coordinates[1], color: p.colour, r: p.matched ? 3 : 6, opacity: p.matched ? 0.5 : 0.95,
        label: p.matched ? `<b>Radar spot with AIS</b>${p.name ? `<br/>${p.name}` : ""}` : `<b>Possible dark ship</b> (${p.confidence})<br/>${when(p.when)}` };
    }),
    ...silences.map((p, i) => ({ key: `g:${i}`, lng: p.lon, lat: p.lat, color: p.colour, hollow: true, r: 8,
      label: `<b>${p.name || `Ship ${p.mmsi}`} went silent</b> (${p.confidence})<br/>${when(p.last_heard)}, ${p.silent_hours} hours` })),
  ], [spots, silences]);
  const noKey = spots?.error?.includes("GFW_API_TOKEN");
  const radarRate = (c: string) => rates.find((r) => r.kind === "radar" && r.confidence === c);
  return (
    <Guarded>
      <div className="card">
        <div className="chips-row small">
          <span className="muted">Look at</span>
          {AREAS.map(([n, b]) => <button key={n} className="link small" style={{ marginRight: 8 }} onClick={() => look(b)}>{n}</button>)}
        </div>
        <div className="chips-row small">
          <button onClick={() => { const b = viewBox(); if (b) look(b); }} disabled={busy}>{busy ? "Looking…" : "Look at the area in view"}</button>
          <label>Radar spots from the last <select value={days} onChange={(e) => setDays(+e.target.value)}>{[7, 14, 30, 60].map((d) => <option key={d} value={d}>{d} days</option>)}</select></label>
          <span className="seg" role="group" aria-label="Show">
            <button className={show === "possible" ? "on" : ""} onClick={() => setShow("possible")}>Possible dark ships only</button>
            <button className={show === "all" ? "on" : ""} onClick={() => setShow("all")}>Every radar spot</button>
          </span>
          <label>At least <select value={minConf} onChange={(e) => setMinConf(e.target.value as Confidence)}>
            <option value="low">low</option><option value="medium">medium</option><option value="high">high</option></select> confidence</label>
        </div>
        {s.watch_dark_ships === false && <p className="small warn-text">Dark ship watches are switched off in <Link href="/settings#spotting">Settings &gt; Satellite</Link>.</p>}
        {noKey && <p className="small warn-text">Radar spots need a free Global Fishing Watch key (non-commercial use): make an account at globalfishingwatch.org, request an API token,
          and add it as GFW_API_TOKEN under <Link href="/data">Data status</Link> &gt; Keys you can add. Ships gone silent below work without it.</p>}
        {err && <p className="small error">{err}</p>}
        {spots?.error && !noKey && <p className="small error">{spots.error}</p>}
        {spots?.note && <p className="small muted">{spots.note}</p>}
        <div className="map-box"><WorldMap fill values={[]} unit="" decimals={0} diverging={false} marks={marksOn} onPick={() => {}}
          onMap={(m) => { map.current = m; if (!m) return; m.once("load", () => m.fitBounds([[bbox[0], bbox[1]], [bbox[2], bbox[3]]], { padding: 20, duration: 0 })); }} /></div>
        <p className="caption">Orange dots: radar spots no AIS matched (deeper orange, surer). Grey: spots that matched a ship. Rings: where a ship this app saved went silent
          (red: other ships still heard nearby; grey: most likely out of receiver range). Radar pictures are {`${3}`}+ days old and cover mostly coastal waters.
          {spots?.attribution ? ` ${spots.attribution}.` : ""}</p>
      </div>

      <div className="card">
        <h3>{show === "all" ? "Every radar spot" : "Possible dark ships"} ({rows.length.toLocaleString()})</h3>
        {!rows.length ? <p className="small muted">{busy ? "Looking…" : spots?.features.length ? "None at this confidence." : "No radar spots here yet."}</p> : (
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>Picture</th><th>Where</th><th className="num">Length</th><th>How sure</th><th>Why</th><th>Your check</th></tr></thead>
            <tbody>{rows.slice(0, 200).map((p) => (
              <tr key={p.id}>
                <td>{when(p.when)}<br /><span className="muted">{p.kind === "optical" ? "Sentinel-2 optical" : "Sentinel-1 radar"}</span></td>
                <td><button className="link" onClick={() => map.current?.flyTo({ center: [p.lon, p.lat], zoom: 10 })}>{p.lat.toFixed(3)}, {p.lon.toFixed(3)}</button><br />
                  <Link className="small" href={`/spotting?tab=events&lon=${p.lon.toFixed(4)}&lat=${p.lat.toFixed(4)}&day=${p.when.slice(0, 10)}`}>Pictures</Link></td>
                <td className="num">{p.length_m != null ? `${Math.round(p.length_m)} m` : "–"}</td>
                <td><Conf c={p.confidence} /></td>
                <td style={{ maxWidth: 420 }}>{p.reasons.split(" · ").map((r, i) => <div key={i}>{r}</div>)}</td>
                <td>{!p.matched && <MarkButtons kind="radar" id={p.id} marks={marks} onMark={loadMarks}
                  about={{ confidence: p.confidence, lon: p.lon, lat: p.lat, label: `Radar spot ${p.when.slice(0, 10)}` }} />}</td>
              </tr>))}</tbody>
          </table></div>)}
        {rows.length > 200 && <p className="small muted">Showing the first 200; pick a higher confidence or a smaller area.</p>}
      </div>

      <div className="card">
        <h3>Ships gone silent at sea ({silences.length.toLocaleString()})</h3>
        <p className="small muted" style={{ marginTop: 0 }}>{gaps?.note ?? ""} Moving, more than {s.watch_dark_port_km ?? 20} km from a port, then nothing for {s.watch_dark_hours ?? 12} hours or more
          (Settings &gt; Satellite).</p>
        {!!silences.length && (
          <div className="scroll"><table className="summary-table small">
            <thead><tr><th>Ship</th><th>Last heard</th><th className="num">Silent</th><th>Heard again</th><th>How sure</th><th>Why</th><th>Your check</th></tr></thead>
            <tbody>{silences.slice(0, 200).map((p) => (
              <tr key={p.id}>
                <td><Link href={`/live?tab=ships&id=${p.mmsi}`}>{p.name || `Ship ${p.mmsi}`}</Link></td>
                <td><button className="link" onClick={() => map.current?.flyTo({ center: [p.lon, p.lat], zoom: 9 })}>{when(p.last_heard)}</button></td>
                <td className="num">{p.silent_hours} h</td>
                <td>{p.heard_again ? <>{when(p.heard_again)}<br /><span className="muted">{p.jump_km} km on</span></> : <span className="muted">not yet</span>}</td>
                <td><Conf c={p.confidence} /></td>
                <td style={{ maxWidth: 380 }}>{p.reasons.split(" · ").map((r, i) => <div key={i}>{r}</div>)}</td>
                <td><MarkButtons kind="dark" id={p.id} marks={marks} onMark={loadMarks}
                  about={{ confidence: p.confidence, lon: p.lon, lat: p.lat, label: `${p.name || p.mmsi} silent ${p.last_heard.slice(0, 10)}` }} /></td>
              </tr>))}</tbody>
          </table></div>)}
      </div>

      <div className="card">
        <h3>How to read this</h3>
        <ul className="small">
          <li>Every row is a <b>possible</b> find. AIS isn&apos;t required for every boat (most fishing boats under 15 m, warships, some government ships), receivers miss ships,
            and the picture models make mistakes, so a spot with no AIS is a reason to look, never proof.</li>
          <li>Confidence goes up for big spots (40 m and over, which most must carry AIS) and when this app heard other ships nearby at the same hour (so AIS was being received);
            it goes down for small spots and when the model wasn&apos;t sure it was a vessel.</li>
          <li>No ship is named from a radar spot alone: where a saved ship was within 5 km and 30 minutes, the spot is counted as that ship instead.</li>
          <li>Global Fishing Watch leaves out the first kilometre from shore, sea ice, and spots it thinks are rigs or wind turbines.</li>
        </ul>
        {!!rates.length && <>
          <h4>How often your checks agreed</h4>
          <table className="summary-table small"><thead><tr><th>Watch</th><th>Confidence</th><th className="num">Looks right</th><th className="num">Wrong</th><th className="num">Right share</th></tr></thead>
            <tbody>{rates.filter((r) => r.kind === "radar" || r.kind === "dark").map((r) => (
              <tr key={`${r.kind}${r.confidence}`}><td>{r.kind === "radar" ? "Radar spots" : "Gone silent"}</td><td>{r.confidence ?? "–"}</td><td className="num">{r.yes}</td>
                <td className="num">{r.no}</td><td className="num">{r.right_pct == null ? "–" : `${r.right_pct}%`}</td></tr>))}</tbody></table>
          {radarRate("high") && <p className="caption">Check a few dozen before trusting a confidence level.</p>}
        </>}
      </div>
    </Guarded>
  );
}
