"use client";

// The main map's "Satellite pictures of this spot": right-click a place, and a card lists the public pictures
// satellites took of it in the last 7 days (Sentinel-2, Landsat, Sentinel-1 radar), each opening full screen,
// with how many satellites passed and a link to every pass on the Satellite page.

import * as maplibregl from "maplibre-gl";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { PictureViewer } from "@/components/WhoWatched";
import { tileUrl } from "@/lib/maplook";
import { useSettings } from "@/lib/settings";
import { ARCHIVE_NAME, pictureUrl, type Watched, type WatchedPicture, whoWatched } from "@/lib/watched";

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const clearish = (p: WatchedPicture) => p.cloud_here === "clear" || p.cloud_here === "radar sees through cloud";

export default function WatchedPopup({ map, lon, lat, onClose }: { map: maplibregl.Map | null; lon: number; lat: number; onClose: () => void }) {
  const s = useSettings();
  const [data, setData] = useState<Watched | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [big, setBig] = useState<WatchedPicture | null>(null);
  const place = useMemo(() => ({ lon, lat, name: `${lat.toFixed(3)}, ${lon.toFixed(3)}` }), [lon, lat]);

  useEffect(() => {
    let live = true;
    setData(null); setErr(null); setBig(null);
    whoWatched(lon, lat, "past").then((d) => { if (live) setData(d); })
      .catch((e) => { if (live) setErr(String((e as Error).message || e).replace(/^\d+: /, "")); });
    return () => { live = false; };
  }, [lon, lat]);

  // a ring on the map where you clicked, while the card is open
  useEffect(() => {
    if (!map) return;
    const dot = document.createElement("div");
    dot.style.cssText = "width:16px;height:16px;border-radius:50%;border:2.5px solid #fff;box-shadow:0 0 0 2px #e8590c";
    const mk = new maplibregl.Marker({ element: dot }).setLngLat([lon, lat]).addTo(map);
    return () => { mk.remove(); };
  }, [map, lon, lat]);

  const pics = useMemo(() => (data?.pictures ?? []).slice().sort((a, b) => b.at.localeCompare(a.at)), [data]);

  return (
    <>
      <div className="card watched-popup" role="dialog" aria-label="Satellite pictures of this spot"
        style={{ position: "absolute", top: 10, left: 10, zIndex: 5, width: 360, maxWidth: "calc(100% - 20px)", maxHeight: "calc(100% - 20px)", overflowY: "auto", margin: 0 }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 8 }}>
          <b>Satellite pictures of this spot, last 7 days</b>
          <button className="link small" style={{ marginLeft: "auto" }} onClick={onClose} aria-label="Close">✕</button>
        </div>
        {err && <p className="small warn-text">{err}</p>}
        {!data && !err && <p className="small muted">Finding every satellite that passed over {place.name} and the pictures they left (a few seconds; longer the first time)…</p>}
        {data && (
          <>
            <p className="small" style={{ margin: "4px 0 8px" }}>{data.satellites.toLocaleString()} satellites passed over.{" "}
              {pics.length ? `${pics.length} public picture${pics.length === 1 ? "" : "s"}, ${data.pictures_clear} clear here.` : "No public picture of it was found (archives can take a day or two)."}</p>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
              {pics.map((p) => (
                <button key={p.id} className="link" onClick={() => setBig(p)} style={{ padding: 0, textAlign: "left", fontSize: 12, color: "inherit", border: "1px solid var(--border)", borderRadius: 6, overflow: "hidden" }}
                  aria-label={`Open the ${ARCHIVE_NAME[p.archive]} picture of ${when(p.at)} full screen`}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={pictureUrl(p, lon, lat, 256)} alt="" loading="lazy" style={{ width: "100%", height: 110, objectFit: "cover", display: "block", background: "#20262c" }} />
                  <span style={{ display: "block", padding: "3px 5px" }}>
                    <b>{ARCHIVE_NAME[p.archive]}</b><br />{when(p.pass_at ?? p.at)} · {p.res}<br />
                    <span style={{ color: clearish(p) ? "var(--good, #2b8a3e)" : p.cloud_here ? "var(--bad, #c92a2a)" : undefined }}>{p.cloud_here ?? "cloud not known"}</span>
                  </span>
                </button>))}
            </div>
            <p className="small" style={{ margin: "8px 0 0" }}>
              {pics.length > 0 && "Click a picture to open it full screen. "}<Link href={`/spotting?tab=watched&lon=${lon.toFixed(4)}&lat=${lat.toFixed(4)}`}>Every pass and replays</Link></p>
          </>
        )}
      </div>
      {big && <PictureViewer pics={pics} pic={big} place={place} onPick={setBig} onClose={() => setBig(null)}
        base={tileUrl("satellite", { map_tiles: s.map_tiles, night_year: s.night_year, land_cover_year: s.land_cover_year })} />}
    </>
  );
}
