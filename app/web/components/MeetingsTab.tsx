"use client";

// Satellite > Meetings and fishing: ships meeting at sea and ships waiting about (Global Fishing
// Watch encounters and loitering) round New Zealand, your places and the busiest ship-to-ship
// transfer spots; and hours of fishing in a country's sea zone by the boats' flags.

import Link from "next/link";
import type * as maplibregl from "maplibre-gl";
import { useEffect, useMemo, useRef, useState } from "react";
import Grid, { Guarded } from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import type { MapMark } from "@/components/WorldMap";
import { useSettings } from "@/lib/settings";
import { type FishingAnswer, fishingIn, type GfwEvent, type GfwShip, meetingSpots, meetingsIn } from "@/lib/watches";
import { dayText } from "@/lib/format";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const ship = (v?: GfwShip) => (v ? `${v.name ?? "unnamed"}${v.flag ? ` (${v.flag})` : ""}${v.type ? `, ${v.type}` : ""}` : "");
const COLOUR: Record<string, string> = { tanker: "#c92a2a", carrier: "#0b7285", fishing: "#2b8a3e", bunker: "#e8590c" };
const colourOf = (r: GfwEvent) => COLOUR[(r.other?.type ?? "").toLowerCase()] ?? COLOUR[(r.vessel.type ?? "").toLowerCase()] ?? "#495057";

export default function MeetingsTab({ start }: { start?: { lon: number; lat: number } }) {
  const s = useSettings();
  const [spots, setSpots] = useState<{ name: string; box: number[] }[]>([]);
  const [info, setInfo] = useState<{ has_key: boolean; on: boolean; attribution: string } | null>(null);
  const [spot, setSpot] = useState<string | null>(start ? "here" : null);
  const [got, setGot] = useState<{ rows: GfwEvent[]; error?: string } | null>(null);
  const [waiting, setWaiting] = useState<{ rows: GfwEvent[]; error?: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const here = start ? [start.lon - 1.5, start.lat - 1, start.lon + 1.5, start.lat + 1] : null;
  const box = spot === "here" ? here : spots.find((x) => x.name === spot)?.box ?? null;

  useEffect(() => {
    meetingSpots().then((d) => {
      setSpots(d.spots);
      setInfo({ has_key: d.has_key, on: d.on, attribution: d.attribution });
      if (!start) setSpot((v) => v ?? d.spots[0]?.name ?? null);
    }).catch((e) => setErr(errText(e)));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!box) return;
    let live = true;
    setGot(null);
    setWaiting(null);
    meetingsIn(box, "encounter", 30).then((d) => { if (live) setGot(d); }).catch((e) => { if (live) setGot({ rows: [], error: errText(e) }); });
    meetingsIn(box, "loitering", 30).then((d) => { if (live) setWaiting(d); }).catch((e) => { if (live) setWaiting({ rows: [], error: errText(e) }); });
    return () => { live = false; };
  }, [spot, box?.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const m = map.current;
    if (!m || !box) return;
    const fit = () => m.fitBounds([[box[0], box[1]], [box[2], box[3]]], { padding: 20, duration: 0 });
    if (m.loaded()) fit(); else m.once("load", fit);
  }, [box?.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = useMemo(() => [...(got?.rows ?? [])].sort((a, b) => b.start.localeCompare(a.start)), [got]);
  const marks: MapMark[] = useMemo(() => [
    ...rows.map((r, i) => ({ key: r.id, lng: r.lon, lat: r.lat, color: colourOf(r), r: 7, text: String(i + 1),
      label: `<b>${ship(r.vessel).replace(/[<>&]/g, "")}</b><br/>met <b>${ship(r.other).replace(/[<>&]/g, "")}</b><br/>${dayText(r.start)}, ${r.hours ?? "?"} hours` })),
    ...(waiting?.rows ?? []).slice(0, 300).map((r) => ({ key: `w${r.id}`, lng: r.lon, lat: r.lat, color: "#868e96", hollow: true, r: 4,
      label: `${ship(r.vessel).replace(/[<>&]/g, "")}<br/>waiting about ${r.hours ?? "?"} hours, ${dayText(r.start)}` })),
  ], [rows, waiting]);
  // ships waiting near a port: the last 15 days against the 15 before, for a queue
  const queue = useMemo(() => {
    const w = (waiting?.rows ?? []).filter((r) => r.port_km != null && r.port_km < 40);
    const cut = new Date(Date.now() - 15 * 86_400_000).toISOString().slice(0, 19);
    return { now: w.filter((r) => r.start >= cut).length, before: w.filter((r) => r.start < cut).length };
  }, [waiting]);

  return (
    <Guarded>
      {info && !info.has_key && (
        <div className="card"><p className="small">Ships meeting at sea and fishing by sea zone need the free Global Fishing Watch key (GFW_API_TOKEN).
          <Link href="/data#keys"> Keys you can add</Link></p></div>)}
      {err && <p className="small error">{err}</p>}
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Ships meeting at sea</h3>
        <p className="small muted" style={{ marginTop: 0 }}>Two ships side by side, slowly, far from port, for hours (the last 30 days). A meeting can be catch, cargo, fuel or crew handed over:
          it hides nothing by itself, but it is how oil and catch change hands out of sight of ports. Grey rings are single ships waiting about.</p>
        <div className="chips-row small">
          {start && <button className={`chip${spot === "here" ? " on" : ""}`} onClick={() => setSpot("here")}>Round the place you opened</button>}
          {spots.map((x) => <button key={x.name} className={`chip${spot === x.name ? " on" : ""}`} onClick={() => setSpot(x.name)}>{x.name}</button>)}
        </div>
        <div className="sat-body">
          <div className="map-box sat-map">
            <WorldMap fill values={[]} unit="" decimals={0} diverging={false} marks={marks} onPick={() => {}} hideScale onMap={(m) => { map.current = m; }} />
          </div>
          <div className="sat-finds">
            {!got && box && <p className="small muted">Asking Global Fishing Watch…</p>}
            {got?.error && <p className="small warn-text">{got.error}</p>}
            {got && !got.error && (
              <p className="small"><b>{rows.length}</b> meeting{rows.length === 1 ? "" : "s"}{waiting && !waiting.error ? <>; <b>{waiting.rows.length}</b> ships waiting about
                {queue.now + queue.before > 0 && <> (near ports: {queue.now} in the last 15 days against {queue.before} in the 15 before{queue.now > queue.before * 1.5 && queue.now >= 5 ? ", a queue building" : ""})</>}</> : null}.</p>)}
            {rows.length > 0 && (
              <div className="scroll" style={{ maxHeight: 440 }}><table className="summary-table small">
                <thead><tr><th>#</th><th>When</th><th>Ship</th><th>Met</th><th>Hours</th><th>From shore</th></tr></thead>
                <tbody>{rows.slice(0, 200).map((r, i) => (
                  <tr key={r.id}><td><span className="sat-num" style={{ background: colourOf(r) }}>{i + 1}</span></td><td style={{ whiteSpace: "nowrap" }}>{dayText(r.start)}</td>
                    <td>{ship(r.vessel)}</td><td>{ship(r.other)}</td><td>{r.hours ?? ""}</td><td>{r.shore_km != null ? `${Math.round(r.shore_km)} km` : ""}</td></tr>))}
                </tbody></table></div>)}
          </div>
        </div>
        {info?.attribution && <p className="caption">{info.attribution}. Ships that send no position reports are missing here; see <Link href="/spotting?tab=darkships">Dark ships</Link> for those.
          {s.watch_meetings === false ? " The twice-a-day read is switched off (Settings > Satellite), so finds do not reach What changed?." : ""}</p>}
      </div>
      <FishingCard />
    </Guarded>
  );
}

function FishingCard() {
  const [country, setCountry] = useState("NZL");
  const [typed, setTyped] = useState("NZL");
  const [d, setD] = useState<FishingAnswer | null>(null);
  useEffect(() => {
    let live = true;
    setD(null);
    fishingIn(country, 12).then((x) => { if (live) setD(x); }).catch((e) => { if (live) setD({ country, zones: [], months: 12, error: errText(e) }); });
    return () => { live = false; };
  }, [country]);
  const most = Math.max(1, ...(d?.by_month ?? []).map((m) => m.hours));
  return (
    <div className="card">
      <h3 style={{ marginTop: 0 }}>Fishing in a country&apos;s sea zone, by the boats&apos; flags</h3>
      <form className="chips-row small" onSubmit={(e) => { e.preventDefault(); if (/^[A-Za-z]{3}$/.test(typed)) setCountry(typed.toUpperCase()); }}>
        <label>Country (3 letters) <input value={typed} onChange={(e) => setTyped(e.target.value)} maxLength={3} style={{ width: 60 }} aria-label="Country code" /></label>
        <button type="submit">Show</button>
        {d?.zones?.length ? <span className="muted">{d.zones.map((z) => z.name).join(", ")}</span> : null}
      </form>
      {!d && <p className="small muted">Asking Global Fishing Watch…</p>}
      {d?.error && <p className="small warn-text">{d.error}</p>}
      {d && !d.error && d.flags && (
        <Grid style={{ gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 12 }}>
          <div>
            <p className="small"><b>{(d.total_hours ?? 0).toLocaleString()}</b> hours of apparent fishing in the last 12 months
              {d.own_share != null && <>; <b>{d.own_share}%</b> by {d.country}&apos;s own boats</>}.</p>
            <table className="summary-table small"><thead><tr><th>Flag</th><th>Hours</th><th>Share</th></tr></thead>
              <tbody>{d.flags.slice(0, 15).map((f) => (
                <tr key={f.flag}><td>{f.flag === d.country ? <b>{f.flag}</b> : f.flag}</td><td>{f.hours.toLocaleString()}</td>
                  <td><span style={{ display: "inline-block", width: `${Math.max(1, (f.share ?? 0) * 1.2)}px`, height: 8, background: "var(--accent, #1c7ed6)", marginRight: 6 }} />{f.share}%</td></tr>))}
              </tbody></table>
          </div>
          <div>
            <p className="small">Month by month</p>
            <div style={{ display: "flex", alignItems: "flex-end", gap: 3, height: 120 }}>
              {(d.by_month ?? []).map((m) => (
                <div key={m.month} title={`${m.month}: ${m.hours.toLocaleString()} hours`} style={{ flex: 1, background: "#0b7285", height: `${(m.hours / most) * 100}%`, minHeight: 1 }} />))}
            </div>
            <div className="small muted" style={{ display: "flex", justifyContent: "space-between" }}>
              <span>{d.by_month?.[0]?.month}</span><span>{d.by_month?.[d.by_month.length - 1]?.month}</span></div>
          </div>
        </Grid>)}
      <p className="caption">Hours of apparent fishing worked out by Global Fishing Watch from ships&apos; position reports (boats that send none are missing).
        A rising share of foreign flags, or fishing that stops, can move catch, exports and prices. {d?.attribution ?? ""}</p>
    </div>
  );
}
