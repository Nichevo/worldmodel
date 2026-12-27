"use client";

// Who watched here: pick a place, and see every imaging, weather and radar satellite that passed over it in the
// last 7 days (or will in the next 3), which of them left a public picture, whether that picture is clear at the
// place, a replay of each pass on the map, and the weather satellites that watch the place all week.

import * as maplibregl from "maplibre-gl";
import type { GeoJSONSource, ImageSource } from "maplibre-gl";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { get } from "@/lib/api";
import { quietMapErrors } from "@/lib/basemap";
import { tileUrl } from "@/lib/maplook";
import { useSettings } from "@/lib/settings";
import { startMap } from "@/lib/startmap";
import { ARCHIVE_NAME, type Mark, passTrack, pictureBox, pictureUrl, sceneMaxZoom, sceneTiles, type Track, type Watched, type WatchedPass, type WatchedPicture,
  whoWatched } from "@/lib/watched";

type FoundPlace = { name: string; detail: string; lon: number; lat: number };
const PLACES: [string, number, number][] = [
  ["Tauranga port", 176.18, -37.65], ["Auckland", 174.76, -36.85], ["Wellington", 174.78, -41.29], ["Christchurch", 172.64, -43.53],
  ["Sydney", 151.21, -33.87], ["London", -0.13, 51.51], ["Dubai, Palm Jumeirah", 55.139, 25.112], ["Area 51", -115.81, 37.24],
];
const MARK_ORDER: Mark[] = ["picture", "on", "could", "passed"];
const MARK_COLOUR: Record<Mark, string> = { picture: "#e8590c", on: "#1c7ed6", could: "#868e96", passed: "#2b8a3e" };
const MARK_HINT: Record<Mark, string> = {
  picture: "A real picture of this place from this pass is in a public archive (or NASA's daily world picture is made from this camera).",
  on: "A camera that is always on covered the place, but no picture of it has been published (yet).",
  could: "A steerable or commercial camera, or a radar, was in range. Its owner does not say whether it looked.",
  passed: "Crossed the sky with no camera known to be recording: the space stations, or a camera in the dark.",
};
const KIND_NAME: Record<string, string> = { camera: "Cameras", radar: "Radar", weather: "Weather", steer: "Steerable cameras", steer_radar: "Steerable radar", crew: "Space stations" };

const when = (iso: string, opts: Intl.DateTimeFormatOptions = {}) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", ...opts });
const cloudText = (p: WatchedPicture) => p.cloud_here ?? (p.cloud_scene != null ? `${Math.round(p.cloud_scene)}% of the scene cloudy` : "cloud not known");
const clearish = (p: WatchedPicture) => p.cloud_here === "clear" || p.cloud_here === "radar sees through cloud";

export default function WhoWatched({ start }: { start?: { lon: number; lat: number } }) {
  const s = useSettings();
  const [place, setPlace] = useState<{ lon: number; lat: number; name: string }>(start ? { ...start, name: `${start.lat.toFixed(3)}, ${start.lon.toFixed(3)}` }
    : { lon: PLACES[0][1], lat: PLACES[0][2], name: PLACES[0][0] });
  const [mode, setMode] = useState<"past" | "next">("past");
  const [data, setData] = useState<Watched | null>(null);
  const [at, setAt] = useState(place);          // the place the shown answer is for (the old one stays up while a new one is worked out)
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [marks, setMarks] = useState<Mark[]>([...MARK_ORDER]);
  const [kind, setKind] = useState("all");
  const [all, setAll] = useState(false);
  const [q, setQ] = useState("");
  const [found, setFound] = useState<FoundPlace[] | null>(null);
  const [replay, setReplay] = useState<{ pass: WatchedPass; pic: WatchedPicture | null } | null>(null);
  const [big, setBig] = useState<WatchedPicture | null>(null);

  useEffect(() => { if (start) setPlace({ ...start, name: `${start.lat.toFixed(3)}, ${start.lon.toFixed(3)}` }); }, [start?.lon, start?.lat]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    let live = true;
    setErr(null); setReplay(null); setBig(null); setLoading(true);
    whoWatched(place.lon, place.lat, mode).then((d) => { if (live) { setData(d); setAt(place); setLoading(false); } })
      .catch((e) => { if (live) { setErr(String((e as Error).message || e).replace(/^\d+: /, "")); setLoading(false); } });
    return () => { live = false; };
  }, [place.lon, place.lat, mode]);

  const find = async () => {
    if (!q.trim()) return;
    try {
      const r = await get<{ places: FoundPlace[] }>("/thennow/find", { q, lon: place.lon.toFixed(2), lat: place.lat.toFixed(2) });
      if (r.places.length >= 1) { setPlace({ lon: r.places[0].lon, lat: r.places[0].lat, name: r.places[0].name }); setFound(null); setQ(""); }
      else setFound([]);
    } catch (e) { setErr(String((e as Error).message || e)); }
  };
  // places suggested while typing (the app's own cities first, then OpenStreetMap), after a short pause
  useEffect(() => {
    const t = q.trim();
    if (t.length < 3) { setFound(null); return; }
    let live = true;
    const timer = setTimeout(() => {
      get<{ places: FoundPlace[] }>("/thennow/find", { q: t, lon: place.lon.toFixed(2), lat: place.lat.toFixed(2) })
        .then((r) => { if (live) setFound(r.places.slice(0, 8)); }).catch(() => undefined);
    }, 450);
    return () => { live = false; clearTimeout(timer); };
  }, [q]); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (lon: number, lat: number) => {
    const wrapped = ((((lon + 180) % 360) + 360) % 360) - 180;
    setPlace({ lon: wrapped, lat: Math.max(-85, Math.min(85, lat)), name: `the spot you picked (${lat.toFixed(3)}, ${wrapped.toFixed(3)})` });
  };

  const kinds = useMemo(() => [...new Set((data?.passes ?? []).map((p) => p.kind))], [data]);
  const rows = useMemo(() => (data?.passes ?? []).filter((p) => marks.includes(p.mark) && (kind === "all" || p.kind === kind))
    .slice().sort((a, b) => (mode === "past" ? b.at.localeCompare(a.at) : a.at.localeCompare(b.at))), [data, marks, kind, mode]);
  const shown = all ? rows : rows.slice(0, 80);
  const pics = useMemo(() => (data?.pictures ?? []).slice().sort((a, b) => b.at.localeCompare(a.at)), [data]);
  const best = pics.find((p) => p.cloud_here === "clear" && p.archive !== "s1") ?? pics.find(clearish) ?? pics[0] ?? null;
  const passOf = (p: WatchedPicture) => data?.passes.find((x) => x.pictures.some((y) => y.id === p.id)) ?? null;
  const toggle = (m: Mark) => setMarks((ms) => (ms.includes(m) ? ms.filter((x) => x !== m) : [...ms, m]));

  return (
    <>
      <div className="card">
        <div className="chips-row small" style={{ alignItems: "center" }}>
          <form onSubmit={(e) => { e.preventDefault(); void find(); }} style={{ display: "flex", gap: 6 }}>
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a town, suburb or address" aria-label="Place" style={{ width: 260 }} />
            <button type="submit">Find</button>
          </form>
          <select value={mode} onChange={(e) => setMode(e.target.value as "past" | "next")} aria-label="When">
            <option value="past">Last 7 days</option><option value="next">Next 3 days</option>
          </select>
          <span className="muted">or click the map. Try</span>
          {PLACES.map(([n, lon, lat]) => <button key={n} className="link small" onClick={() => setPlace({ lon, lat, name: n })}>{n}</button>)}
        </div>
        {found && (found.length ? (
          <div className="chips-row small">{found.map((f) => <button key={`${f.lon},${f.lat}`} className="link small"
            onClick={() => { setPlace({ lon: f.lon, lat: f.lat, name: f.name }); setFound(null); setQ(""); }}>{f.name}{f.detail ? ` (${f.detail})` : ""}</button>)}</div>)
          : <p className="small muted">Nothing found by that name. You can also click the map below to pick a spot.</p>)}
        {err && <p className="small warn-text">{err}</p>}
        {loading && !err && <p className="small muted">{data ? `Looking at ${place.name}…` : `Working out every pass over ${place.name}`} {mode === "past" ? "in the last 7 days" : "in the next 3 days"} (a few seconds; longer the first time, while the orbit lists are read)…</p>}
        {data && (
          <>
            <h2 style={{ margin: "6px 0 2px" }}>
              {mode === "past"
                ? `In the last 7 days, ${data.satellites.toLocaleString()} satellites passed over ${at.name}. ${data.pictures.length ? `${data.pictures.length} public picture${data.pictures.length === 1 ? " was" : "s were"} made of it, ${data.pictures_clear} clear here.` : "No public picture of it was found."}`
                : `In the next 3 days, ${data.satellites.toLocaleString()} satellites will pass over ${at.name}.`}
            </h2>
            <p className="caption" style={{ marginTop: 0 }}>Times in your computer&apos;s time zone. {data.searched.toLocaleString()} satellites searched (imaging, weather, radar, Planet, the space stations).
              Click the map to look at another spot, or right-click any map in the app and pick &quot;Who watched here?&quot; to open this for that spot.</p>
            {data.note && <p className="small warn-text">{data.note}</p>}
            <div className="chips-row small">
              {MARK_ORDER.map((m) => (
                <button key={m} className={marks.includes(m) ? "on" : ""} onClick={() => toggle(m)} title={MARK_HINT[m]} style={{ borderColor: MARK_COLOUR[m] }}>
                  <b style={{ color: MARK_COLOUR[m] }}>{data.marks[m].symbol}</b> {data.counts[m].toLocaleString()} {data.marks[m].label.toLowerCase()}</button>))}
            </div>
          </>
        )}
      </div>

      {data && (
        <div className="card">
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.3fr) minmax(0, 1fr)", gap: 14 }} className="watched-split">
            <PassMap lon={place.lon} lat={place.lat} name={place.name} replay={replay} onPick={pick} satellite={tileUrl("satellite", { map_tiles: s.map_tiles, night_year: s.night_year, land_cover_year: s.land_cover_year })} />
            <div style={{ opacity: loading ? 0.45 : 1, transition: "opacity .2s" }}>
              <h3 style={{ marginTop: 0 }}>Pictures of this spot</h3>
              {mode === "next" && <p className="small muted">Pictures come after the passes: switch to the last 7 days.</p>}
              {mode === "past" && !pics.length && <p className="small muted">None found in Sentinel-2, Landsat or Sentinel-1 this week{data.errors.some((e) => e.startsWith("Picture")) ? " (an archive did not answer; see below)" : ""}. Archives publish hours to days after a picture is taken.</p>}
              <div style={{ display: "flex", gap: 10, overflowX: "auto", scrollSnapType: "x mandatory", paddingBottom: 4 }}>
                {pics.map((p) => {
                  const ps = passOf(p);
                  return (
                    <div key={p.id} style={{ flex: "0 0 150px", scrollSnapAlign: "start", border: "1px solid var(--border)", borderRadius: 6, overflow: "hidden", fontSize: 13 }}>
                      <button className="link" onClick={() => setBig(p)} style={{ display: "block", padding: 0, width: "100%" }} aria-label={`Open the ${ARCHIVE_NAME[p.archive]} picture of ${when(p.at)}`}>
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img src={pictureUrl(p, at.lon, at.lat, 256)} alt="" loading="lazy" style={{ width: "100%", height: 110, objectFit: "cover", display: "block", background: "#20262c" }} />
                      </button>
                      <div style={{ padding: "4px 6px" }}>
                        <b>{p.platform.replace(/^landsat-/i, "Landsat ")}</b>{p === best ? <span className="muted"> · closest look</span> : null}<br />
                        {when(p.pass_at ?? p.at)} · {p.res}<br />
                        <span style={{ color: clearish(p) ? "var(--good, #2b8a3e)" : p.cloud_here ? "var(--bad, #c92a2a)" : undefined }}>{cloudText(p)}</span><br />
                        {ps && <button className="link small" onClick={() => setReplay({ pass: ps, pic: p })}>▶ Replay the pass</button>}
                      </div>
                    </div>);
                })}
              </div>
              <p className="caption">Clear or cloudy is read at this spot from the picture&apos;s own cloud layer, not the whole scene. Click a picture to open the whole scene full screen and zoom in.</p>
              {data.geostationary.length > 0 && (
                <>
                  <h3>Watching all week</h3>
                  <p className="small muted" style={{ marginTop: 0 }}>Weather satellites hanging over the equator never pass: they see this side of the Earth every 10 to 30 minutes.</p>
                  {data.geostationary.map((g) => (
                    <div key={g.name} className="small" style={{ display: "flex", gap: 8, alignItems: "center", margin: "4px 0" }}>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      {g.tile ? <img src={g.tile} alt="" width={56} height={56} loading="lazy" style={{ borderRadius: 4, background: "#111" }}
                        onError={(e) => { (e.currentTarget as HTMLImageElement).style.visibility = "hidden"; }} /> : <span style={{ width: 56, flex: "none" }} />}
                      <span><b>{g.name}</b> over {Math.abs(g.lon)}°{g.lon < 0 ? "W" : "E"}, {g.elevation}° up in your sky: about {g.pictures.toLocaleString()} pictures a {data.days === 7 ? "week" : `${data.days} days`}
                        {g.tile ? " (newest infrared, cloud tops by temperature, from NASA)" : ""}. <a href={g.link} target="_blank" rel="noreferrer">Its pictures</a></span>
                    </div>))}
                </>
              )}
            </div>
          </div>
        </div>
      )}

      {big && data && <PictureViewer pics={pics} pic={big} place={at} onPick={setBig} onClose={() => setBig(null)}
        base={tileUrl("satellite", { map_tiles: s.map_tiles, night_year: s.night_year, land_cover_year: s.land_cover_year })} />}

      {data && (
        <div className="card">
          <div className="chips-row small">
            <h3 style={{ margin: 0 }}>Every pass</h3>
            <select value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Kind of satellite">
              <option value="all">All kinds</option>
              {kinds.map((k) => <option key={k} value={k}>{KIND_NAME[k] ?? k}</option>)}
            </select>
            <span className="muted">{rows.length.toLocaleString()} passes</span>
          </div>
          <div style={{ overflowX: "auto" }}>
            <table className="small" style={{ width: "100%" }}>
              <thead><tr><th /><th>When</th><th>Satellite</th><th>What it carries</th><th>Height, off to the side</th><th /></tr></thead>
              <tbody>
                {shown.map((p) => (
                  <tr key={`${p.id}-${p.at}`}>
                    <td title={MARK_HINT[p.mark]} style={{ color: MARK_COLOUR[p.mark], fontWeight: 700 }}>{data.marks[p.mark].symbol}</td>
                    <td>{when(p.at)}{p.sun <= 0 ? <span className="muted"> (dark)</span> : null}</td>
                    <td>{p.name}</td>
                    <td>{p.carries}{p.pictures.length ? <span className="muted"> · {p.pictures.map((x) => cloudText(x)).join(", ")}</span> : null}
                      {p.daily?.tile ? <> · <a href={p.daily.tile} target="_blank" rel="noreferrer">{p.daily.label}</a></> : null}</td>
                    <td>{p.height_km.toLocaleString()} km, {Math.round(p.off_nadir)}° ({p.side_km.toLocaleString()} km to the side)</td>
                    <td><button className="link small" onClick={() => setReplay({ pass: p, pic: p.pictures.find((x) => x.archive !== "s1") ?? p.pictures[0] ?? null })}>
                      {p.pictures.length ? "▶ Replay" : "Show track"}</button></td>
                  </tr>))}
              </tbody>
            </table>
          </div>
          {rows.length > shown.length && <button className="link small" onClick={() => setAll(true)}>Show all {rows.length.toLocaleString()}</button>}
          {data.errors.length > 0 && <p className="small warn-text">{data.errors.join(" · ")}</p>}
          <p className="caption">{data.attribution}. Public orbit data is good to about a kilometre and drifts, so times can be a few seconds out. Commercial
            and military cameras do not say where they pointed, so they stay &quot;could have pointed here&quot;; many military satellites are not in public lists at all.
            Pictures here are 10 m a pixel at best: no one can be made out in them.</p>
        </div>
      )}
    </>
  );
}

// The place on a satellite picture; a pass's strip and track, the satellite flying along it, and its picture filling in
// line by line in the direction of flight, the way the camera recorded it.
function PassMap({ lon, lat, name, replay, satellite, onPick }: { lon: number; lat: number; name: string; replay: { pass: WatchedPass; pic: WatchedPicture | null } | null; satellite: string;
  onPick: (lon: number, lat: number) => void }) {
  const pickRef = useRef(onPick);
  pickRef.current = onPick;
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const [ready, setReady] = useState(false);
  const [track, setTrack] = useState<Track | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [run, setRun] = useState(0);

  useEffect(() => {
    if (!el.current) return;
    const m = startMap({
      container: el.current,
      style: { version: 8, sources: { sat: { type: "raster", tiles: [satellite], tileSize: 256, maxzoom: 15, attribution: "Sentinel-2 cloudless by EOX" } },
        layers: [{ id: "bg", type: "background", paint: { "background-color": "#20262c" } }, { id: "sat", type: "raster", source: "sat" }] },
      center: [lon, lat], zoom: 6, maxZoom: 15, dragRotate: false, pitchWithRotate: false, attributionControl: { compact: true },
    });
    if (!m) return;
    quietMapErrors(m);
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.current = m;
    m.getCanvas().style.cursor = "crosshair";
    m.on("click", (e) => pickRef.current(e.lngLat.lng, e.lngLat.lat));
    m.on("load", () => {
      m.addSource("strip", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "strip", type: "fill", source: "strip", filter: ["==", ["get", "part"], "strip"], paint: { "fill-color": "#ff5c8a", "fill-opacity": 0.16 } });
      m.addLayer({ id: "track", type: "line", source: "strip", filter: ["==", ["get", "part"], "track"], paint: { "line-color": "#ff5c8a", "line-width": 2.5 } });
      m.addSource("pic", { type: "image", url: "data:image/gif;base64,R0lGODlhAQABAAAAACw=", coordinates: [[lon, lat], [lon, lat], [lon, lat], [lon, lat]] });
      m.addLayer({ id: "pic", type: "raster", source: "pic", paint: { "raster-opacity": 0, "raster-fade-duration": 0 } });
      m.addSource("dots", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      m.addLayer({ id: "place", type: "circle", source: "dots", filter: ["==", ["get", "part"], "place"],
        paint: { "circle-radius": 7, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#fff", "circle-stroke-width": 2.5 } });
      m.addLayer({ id: "sat", type: "circle", source: "dots", filter: ["==", ["get", "part"], "sat"],
        paint: { "circle-radius": 6, "circle-color": "#ff5c8a", "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
      setReady(true);
    });
    return () => { m.remove(); map.current = null; setReady(false); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const dots = (sat?: [number, number]): GeoJSON.FeatureCollection => ({ type: "FeatureCollection", features: [
    { type: "Feature", properties: { part: "place" }, geometry: { type: "Point", coordinates: [lon, lat] } },
    ...(sat ? [{ type: "Feature" as const, properties: { part: "sat" }, geometry: { type: "Point" as const, coordinates: sat } }] : [])] });

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    (m.getSource("dots") as GeoJSONSource).setData(dots());
    m.easeTo({ center: [lon, lat], zoom: Math.max(m.getZoom(), 6) });
    setTrack(null);
  }, [lon, lat, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!replay) { setTrack(null); return; }
    setNote(null);
    passTrack(replay.pass, lon, lat).then((t) => { setTrack(t); setRun((r) => r + 1); }).catch((e) => setNote(String((e as Error).message || e).replace(/^\d+: /, "")));
  }, [replay?.pass.id, replay?.pass.at]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    const strip = m.getSource("strip") as GeoJSONSource;
    m.setPaintProperty("pic", "raster-opacity", 0);
    if (!track) { strip.setData({ type: "FeatureCollection", features: [] }); return; }
    // longitudes moved next to the place's, so a pass across 180° draws the short way round
    const near = (x: number) => { let v = x; while (v - lon > 180) v -= 360; while (lon - v > 180) v += 360; return v; };
    const line = track.track.map(([x, y]) => [near(x), y]);
    strip.setData({ type: "FeatureCollection", features: [
      { type: "Feature", properties: { part: "strip" }, geometry: { type: "Polygon", coordinates: [[...track.strip.map(([x, y]) => [near(x), y]), [near(track.strip[0][0]), track.strip[0][1]]]] } },
      { type: "Feature", properties: { part: "track" }, geometry: { type: "LineString", coordinates: line } }] });
    const span = Math.max(track.half_km * 2.6, 300) / 111;
    m.fitBounds([[lon - span, lat - span * 0.7], [lon + span, lat + span * 0.7]], { duration: 0, padding: 10 });
    const reduce = typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const pic = replay?.pic;
    const size = 512;
    const box = pic ? pictureBox(lon, lat, pic.zoom, size) : null;
    const img = new Image();
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = size;
    let loaded = false;
    if (pic && box) {
      img.onload = () => { loaded = true; };
      img.src = pictureUrl(pic, lon, lat, size);
      (m.getSource("pic") as ImageSource).updateImage({ url: "data:image/gif;base64,R0lGODlhAQABAAAAACw=",
        coordinates: [[box[0], box[3]], [box[2], box[3]], [box[2], box[1]], [box[0], box[1]]] });
    }
    // the picture shown up to a line across the direction of flight, the line moving from behind to ahead
    let closer = false;
    const reveal = (share: number) => {
      if (!loaded || !box) return;
      if (!closer) { // the picture covers a few km: zoom in to it as it fills in
        closer = true;
        const pad = (box[2] - box[0]) * 0.6;
        m.fitBounds([[box[0] - pad, box[1] - pad * 0.8], [box[2] + pad, box[3] + pad * 0.8]], { duration: reduce ? 0 : 1600 });
      }
      const c = canvas.getContext("2d")!;
      c.clearRect(0, 0, size, size);
      c.save();
      c.translate(size / 2, size / 2);
      c.rotate((track.heading * Math.PI) / 180);
      c.beginPath();
      c.rect(-size, size * 0.75 - share * size * 1.5, size * 2, size * 2);
      c.restore();
      c.save();
      c.clip();
      c.drawImage(img, 0, 0, size, size);
      c.restore();
      (m.getSource("pic") as ImageSource).updateImage({ url: canvas.toDataURL("image/png"), coordinates: [[box[0], box[3]], [box[2], box[3]], [box[2], box[1]], [box[0], box[1]]] });
      m.setPaintProperty("pic", "raster-opacity", 1);
    };
    const src = m.getSource("dots") as GeoJSONSource;
    if (reduce) { src.setData(dots(line[Math.floor(line.length / 2)] as [number, number])); const t = setInterval(() => { if (loaded) { reveal(1); clearInterval(t); } }, 200); return () => clearInterval(t); }
    let i = 0;
    let shown = 0;
    const timer = setInterval(() => {
      if (i < line.length) {
        src.setData(dots(line[i] as [number, number]));
        // the camera passes the place in the middle of the track (time 0)
        if (track.track[i][2] >= -40 && shown < 1) { shown = Math.min(1, shown + 0.12); reveal(shown); }
        i += 1;
      } else if (shown < 1 && loaded) { shown = Math.min(1, shown + 0.12); reveal(shown); }
      else clearInterval(timer);
    }, 120);
    return () => clearInterval(timer);
  }, [track, run, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div>
      <div ref={el} style={{ height: 380, width: "100%", borderRadius: 6, overflow: "hidden" }} aria-label={`Map of ${name} and the passes over it`} />
      {replay && track && (
        <p className="small" style={{ margin: "4px 0" }}><b>{track.name}</b>, {when(track.at)}: flying {Math.round(track.heading)}° from north, seeing a strip
          {` ${(track.half_km * 2).toLocaleString()} km wide`}{track.kind === "steer" || track.kind === "steer_radar" ? " (as far as it can point)" : track.kind === "crew" ? " (where it is 10° or more up in the sky)" : ""}.
          {" "}<button className="link small" onClick={() => setRun((r) => r + 1)}>Replay again</button></p>)}
      {!replay && <p className="small muted" style={{ margin: "4px 0" }}>Pick ▶ Replay on a picture or a pass to see the satellite fly over and its picture fill in.</p>}
      {note && <p className="small warn-text">{note}</p>}
    </div>
  );
}

// One archive picture full screen: the whole scene as map tiles you can zoom and drag, over today's satellite map,
// with a fader between the two, the next and previous pictures, and the square around the place as a JPEG to save.
export function PictureViewer({ pics, pic, place, base, onPick, onClose }: { pics: WatchedPicture[]; pic: WatchedPicture; place: { lon: number; lat: number; name: string };
  base: string; onPick: (p: WatchedPicture) => void; onClose: () => void }) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const [ready, setReady] = useState(false);
  const [fade, setFade] = useState(1);
  const at = pics.findIndex((p) => p.id === pic.id);
  const go = (d: number) => { const n = pics[at + d]; if (n) onPick(n); };

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowRight") go(1);
      else if (e.key === "ArrowLeft") go(-1);
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }); // every render: go() must see the current picture

  useEffect(() => {
    if (!el.current) return;
    const m = startMap({
      container: el.current,
      style: { version: 8, sources: { base: { type: "raster", tiles: [base], tileSize: 256, maxzoom: 15, attribution: "Today's map: Sentinel-2 cloudless by EOX" } },
        layers: [{ id: "bg", type: "background", paint: { "background-color": "#111" } }, { id: "base", type: "raster", source: "base" }] },
      center: [place.lon, place.lat], zoom: Math.min(pic.zoom, sceneMaxZoom(pic)), maxZoom: 17, dragRotate: false, pitchWithRotate: false, attributionControl: { compact: true },
    });
    if (!m) return;
    quietMapErrors(m);
    m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    m.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-left");
    map.current = m;
    m.on("load", () => {
      m.addSource("dot", { type: "geojson", data: { type: "Point", coordinates: [place.lon, place.lat] } });
      setReady(true);
    });
    return () => { m.remove(); map.current = null; setReady(false); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const m = map.current;
    if (!m || !ready) return;
    if (m.getLayer("scene")) m.removeLayer("scene");
    if (m.getLayer("dot")) m.removeLayer("dot");
    if (m.getSource("scene")) m.removeSource("scene");
    m.addSource("scene", { type: "raster", tiles: [sceneTiles(pic)], tileSize: 256, maxzoom: sceneMaxZoom(pic),
      attribution: pic.archive === "landsat" ? "Landsat (USGS, Microsoft Planetary Computer)" : "Copernicus Sentinel data (Microsoft Planetary Computer)" });
    m.addLayer({ id: "scene", type: "raster", source: "scene", paint: { "raster-opacity": fade, "raster-fade-duration": 0 } });
    m.addLayer({ id: "dot", type: "circle", source: "dot", paint: { "circle-radius": 7, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#fff", "circle-stroke-width": 2 } });
  }, [pic.id, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { const m = map.current; if (m && ready && m.getLayer("scene")) m.setPaintProperty("scene", "raster-opacity", fade); }, [fade, ready]);

  return (
    <div role="dialog" aria-modal="true" aria-label="Picture, full screen" style={{ position: "fixed", inset: 0, zIndex: 1000, background: "#111", display: "flex", flexDirection: "column" }}>
      <div className="chips-row small" style={{ padding: "8px 12px", color: "#eee", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <b>{ARCHIVE_NAME[pic.archive]} · {pic.platform.replace(/^landsat-/i, "Landsat ")} · {when(pic.pass_at ?? pic.at, { year: "numeric" })}</b>
        <span>{pic.res} a pixel · {cloudText(pic)}</span>
        <button onClick={() => go(-1)} disabled={at <= 0} aria-label="Newer picture">◀ Newer</button>
        <span>{at + 1} of {pics.length}</span>
        <button onClick={() => go(1)} disabled={at >= pics.length - 1} aria-label="Older picture">Older ▶</button>
        <label style={{ display: "flex", alignItems: "center", gap: 6 }}>Today&apos;s map
          <input type="range" min={0} max={1} step={0.05} value={fade} onChange={(e) => setFade(Number(e.target.value))} aria-label="Fade between this picture and today's map" />
          This picture</label>
        <a href={pictureUrl(pic, place.lon, place.lat, 768)} target="_blank" rel="noreferrer" style={{ color: "#8cc8ff" }}>Save the square round the spot (JPEG)</a>
        {pic.archive === "s2" && <Link href={`/spotting?tab=thennow&lon=${place.lon.toFixed(5)}&lat=${place.lat.toFixed(5)}&z=14&pick=${encodeURIComponent(`s2:${pic.id}`)}`} style={{ color: "#8cc8ff" }}>Compare in Then and now</Link>}
        <button onClick={onClose} style={{ marginLeft: "auto" }} aria-label="Close (Esc)">Close ✕</button>
      </div>
      <div ref={el} style={{ flex: 1, minHeight: 0 }} />
      <p className="small" style={{ color: "#bbb", margin: 0, padding: "6px 12px" }}>
        {pic.archive === "s1" ? "Radar: brightness is how strongly the ground echoes (rough ground and buildings bright, calm water dark), not light. "
          : `${pic.res} a pixel: big buildings, roads, fields and ships show; people and cars do not. `}
        Drag and zoom to look round the whole scene; past zoom {sceneMaxZoom(pic)} the picture is only enlarged. Scene {pic.id}. Esc closes, arrow keys step through the pictures.</p>
    </div>);
}
