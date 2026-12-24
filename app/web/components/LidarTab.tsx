"use client";

// Satellite > Laser surveys: every LINZ LiDAR survey of New Zealand on a map and by region (what is available),
// what covers a place you click, ready-made city places already worked out, and making a zone to work one out.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { Guarded } from "@/components/Grid";
import WorldMap from "@/components/WorldMapLazy";
import LidarCard from "@/components/LidarCard";
import {
  LIDAR_ATTRIBUTION, LIDAR_MINZOOM, type LidarHere, lidarHere, type LidarLook, type LidarPlace, lidarPlaces, type LidarRegion, lidarRegions, type LidarStatus,
  lidarStatus, lidarTiles, pct,
} from "@/lib/lidar";
import { addZone } from "@/lib/zones";
import { get } from "@/lib/api";
import { dayText } from "@/lib/format";

const errText = (e: unknown) => String((e as Error).message || e).replace(/^\d+: /, "");
const YEAR_COLOURS: [number, string][] = [[2026, "#5f3dc4"], [2022, "#1971c2"], [2018, "#0ca678"], [2014, "#f59f00"], [0, "#e8590c"]];
const colourOf = (y: number) => YEAR_COLOURS.find(([from]) => y >= from)?.[1] ?? "#868e96";
const LOOKS: [LidarLook | "", string][] = [["", "Outlines only"], ["trees", "Tree height"], ["relief", "Shaded ground"], ["trees_change", "Trees cut and grown"], ["ground_change", "Ground that moved"]];

export default function LidarTab({ start }: { start?: { lon: number; lat: number } }) {
  const router = useRouter();
  const [status, setStatus] = useState<LidarStatus | null>(null);
  const [regions, setRegions] = useState<LidarRegion[]>([]);
  const [places, setPlaces] = useState<LidarPlace[]>([]);
  const [cov, setCov] = useState<GeoJSON.FeatureCollection | null>(null);
  const [here, setHere] = useState<LidarHere | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [look, setLook] = useState<LidarLook | "">("");
  const [filter, setFilter] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [making, setMaking] = useState(false);
  const placed = useRef(false);

  useEffect(() => {
    lidarStatus().then(setStatus).catch((e) => setErr(errText(e)));
    lidarRegions().then((d) => setRegions(d.regions)).catch(() => undefined);
    lidarPlaces().then((d) => setPlaces(d.places)).catch(() => undefined);
    get<GeoJSON.FeatureCollection>("/lidar/coverage").then(setCov).catch(() => undefined);
  }, []);
  useEffect(() => { if (start) lidarHere(start.lon, start.lat).then(setHere).catch((e) => setErr(errText(e))); }, [start?.lon, start?.lat]); // eslint-disable-line react-hooks/exhaustive-deps

  const areas = useMemo(() => cov && {
    key: `lidar-${cov.features.length}`,
    data: { type: "FeatureCollection" as const, features: cov.features.map((f) => {
      const p = f.properties as { key: string; title: string; years: string; year: number; trees: boolean; who: string };
      return { ...f, properties: { key: p.key, color: colourOf(p.year), opacity: 0.14, sort: p.year,
        label: `<b>${p.title}</b><br/>${p.years}${p.trees ? ", trees and ground" : ", bare ground only"}${p.who ? `<br/>Paid for by ${p.who}` : ""}` } };
    }) },
  }, [cov]);
  const raster = look ? { tiles: lidarTiles(look, "newest"), attribution: LIDAR_ATTRIBUTION, maxzoom: 18, minzoom: LIDAR_MINZOOM, over: true, opacity: 0.9 } : null;

  const lookHere = (lon: number, lat: number) => lidarHere(lon, lat).then(setHere).catch((e) => setErr(errText(e)));
  const makeZone = () => {
    if (!here) return;
    setMaking(true);
    const dx = 2.5 / (111.32 * Math.cos((here.lat * Math.PI) / 180)), dy = 2.5 / 110.57;
    addZone({ name: `Laser ${here.lat.toFixed(3)}, ${here.lon.toFixed(3)}`, bbox: [here.lon - dx, here.lat - dy, here.lon + dx, here.lat + dy], kind: "box", group: "My zones" })
      .then((z) => router.push(`/spotting?tab=zones&zone=${encodeURIComponent(z.id)}`))
      .catch((e) => { setErr(errText(e)); setMaking(false); });
  };
  const shown = regions.map((r) => ({ ...r, surveys: r.surveys.filter((s) => !filter || `${r.region} ${s.title} ${s.years} ${s.who.join(" ")}`.toLowerCase().includes(filter.toLowerCase())) }))
    .filter((r) => r.surveys.length);

  return (
    <Guarded>
      {err && <p className="small warn-text">{err}</p>}
      {status && !status.on && <p className="warn-text small">Laser surveys are switched off in <Link href="/settings#lidar_on">Settings &gt; Satellite</Link>.</p>}
      {status && status.on && (
        <p className="small">
          {status.surveys ? <><b>{status.surveys}</b> laser surveys of New Zealand, <b>{status.with_trees}</b> of them with trees and buildings as well as the bare ground. LINZ&apos;s list read {dayText(status.checked)}.</>
            : status.state === "running" ? "Reading LINZ's list of surveys (about a minute the first time)…" : status.error ?? "LINZ's list of surveys has not been read yet."}
          {!!status.jobs.length && <> Working out now: {status.jobs.map((j) => `${j.key.split(":")[1]} (${j.step ?? j.state})`).join(", ")}.</>}
        </p>)}

      <div className="card">
        <h3 style={{ marginTop: 0 }}>What is available</h3>
        <p className="small muted" style={{ marginTop: 0 }}>Each outline is a survey, coloured by the year it was flown: orange before 2014, amber 2014-17, green 2018-21, blue 2022-25, purple 2026 on. Darker where a place was flown more than once. Click anywhere to see the surveys there.</p>
        <div className="chips-row small">
          <span>Over the outlines:</span>
          {LOOKS.map(([k, label]) => <button key={k || "none"} className={look === k ? "on" : ""} onClick={() => setLook(k)}>{label}</button>)}
          {look && <span className="muted">shows from zoom {LIDAR_MINZOOM} (a few streets across)</span>}
        </div>
        <div className="map-box" style={{ height: 460 }}>
          <WorldMap fill values={[]} unit="" decimals={0} diverging={false} onPick={() => {}} areas={areas} raster={raster} zoomTo={18}
            onPoint={([lon, lat]) => void lookHere(lon, lat)} ownView onMap={(m) => { if (!m || placed.current) return; placed.current = true; m.jumpTo(start ? { center: [start.lon, start.lat], zoom: 11 } : { center: [174.5, -41], zoom: 4.6 }); }} />
        </div>
        {here && (
          <div className="card" style={{ marginTop: 8 }}>
            <h4 style={{ marginTop: 0 }}>At {here.lat.toFixed(4)}, {here.lon.toFixed(4)}</h4>
            {!here.in_nz && <p className="small">Outside New Zealand: LINZ&apos;s surveys only cover New Zealand.</p>}
            {here.in_nz && !here.surveys.length && <p className="small">No laser survey covers this spot yet.</p>}
            {!!here.surveys.length && (
              <ul className="small">{here.surveys.map((s) => <li key={s.key}><b>{s.years}</b> {s.title}{s.trees ? "" : " (bare ground only)"}{s.who ? <span className="muted"> · paid for by {s.who}</span> : null}</li>)}</ul>)}
            {!!here.ready.length && <p className="small">Already worked out here: {here.ready.map((p, k) => <span key={p.id}>{k ? ", " : ""}{p.kind === "zone"
              ? <Link href={`/spotting?tab=zones&zone=${encodeURIComponent(p.id)}`}>{p.name} (your zone)</Link>
              : <button className="link small" onClick={() => setOpen(p.id)}>{p.name}</button>}</span>)}</p>}
            {!!here.surveys.length && (
              <p className="small"><button onClick={makeZone} disabled={making}>Watch a 5 × 5 km zone here</button>{" "}
                <span className="muted">It becomes one of your zones (checked from satellite pictures too, Settings in My zones) and its laser card is worked out at once: trees, ground, buildings and what changed between the {here.surveys.length} survey{here.surveys.length > 1 ? "s" : ""}.</span></p>)}
          </div>)}
      </div>

      <div className="card" style={{ marginTop: 12 }}>
        <h3 style={{ marginTop: 0 }}>Ready-made places</h3>
        <p className="small muted" style={{ marginTop: 0 }}>The middle of each main city, worked out without being asked while the app is quiet (Settings &gt; Satellite &gt; Laser surveys), and again when LINZ adds a survey.</p>
        <div className="scroll">
          <table className="summary-table small">
            <thead><tr><th>Place</th><th>Surveys</th><th className="num">Trees over 5 m</th><th className="num">Canopy over 2 m</th><th className="num">Likely buildings</th><th></th></tr></thead>
            <tbody>{places.map((p) => (
              <tr key={p.id}>
                <td>{p.name}</td>
                <td>{p.years.length ? p.years.join(", ") : p.available ? `${p.available} available` : "–"}</td>
                <td className="num">{pct(p.newest?.trees_share, 1)}</td><td className="num">{pct(p.newest?.canopy_share, 1)}</td>
                <td className="num">{p.newest?.buildings != null ? p.newest.buildings.toLocaleString() : "–"}</td>
                <td>{p.state === "done" ? <button className="link small" onClick={() => setOpen(p.id)}>Open</button> : p.state === "none" ? (
                  <button className="link small" onClick={() => setOpen(p.id)}>Work it out</button>) : <span className="muted">{p.state}…</span>}</td>
              </tr>))}</tbody>
          </table>
        </div>
      </div>
      {open && <LidarCard kind="place" id={open} name={places.find((p) => p.id === open)?.name} />}

      <div className="card" style={{ marginTop: 12 }}>
        <h3 style={{ marginTop: 0 }}>Every survey by region</h3>
        <input className="small" placeholder="Filter: a place, year or council" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ width: 260, marginBottom: 6 }} />
        {shown.map((r) => (
          <details key={r.region} className="small" open={!!filter}>
            <summary><b style={{ textTransform: "capitalize" }}>{r.region.replace(/-/g, " ")}</b> · {r.count} survey{r.count > 1 ? "s" : ""}, {r.first === r.last ? r.first : `${r.first}-${r.last}`}</summary>
            <ul>{r.surveys.map((s) => (
              <li key={s.key}><b>{s.years}</b> {s.title}{s.trees ? "" : " (bare ground only)"}{s.who.length ? <span className="muted"> · {s.who.join(", ")}</span> : null}
                {" "}<button className="link small" onClick={() => void lookHere((s.bbox[0] + s.bbox[2]) / 2, (s.bbox[1] + s.bbox[3]) / 2)}>what covers its middle</button></li>))}</ul>
          </details>))}
      </div>
      <p className="caption">{LIDAR_ATTRIBUTION}. Each survey is two 1 m height grids: the bare ground and the top of everything (trees, roofs). Read from LINZ&apos;s public store on AWS, no key. Map layers Ā (tree height), ā (shaded ground), Ă (trees cut and grown), ă (ground that moved) and Ą (what is available) show the same on the main map.</p>
    </Guarded>
  );
}
