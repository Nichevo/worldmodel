"use client";
// A self-running tour of the main map: today's stories (the most-reported news with a place, the last two
// days) or the current wars (deadliest in the last 12 months first). Each stop flies there and shows a
// card for 12 seconds; pause, back and next; any drag or zoom of your own stops the tour.

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import type * as maplibregl from "maplibre-gl";
import { api } from "@/lib/api";
import { countryCentres } from "@/lib/geo";
import { geo, HEADING_COLOR, big } from "@/lib/geopol";
import { saveSettings } from "@/lib/settings";

type Stop = { key: string; title: string; text: string; when?: string; href?: string; hrefText?: string; color?: string;
  at?: [number, number]; box?: [[number, number], [number, number]] };
const STEP_MS = 12_000;
const day = (d: Date) => d.toISOString().slice(0, 10);

async function storyStops(): Promise<Stop[]> {
  const end = new Date();
  const start = new Date(end.getTime() - 2 * 86_400_000);
  const [ev, c] = await Promise.all([api.mapEvents(day(start), day(end)), countryCentres()]);
  return [...ev.watch].sort((a, b) => b.n_outlets - a.n_outlets).flatMap((h): Stop[] => {
    const at: [number, number] | undefined = h.place ? [h.place.lon, h.place.lat] : c[h.entity_id];
    return at ? [{ key: h.key, title: h.headline, at, when: h.date,
      text: `${h.place?.name ? `${h.place.name}. ` : ""}${h.n_outlets} outlet${h.n_outlets === 1 ? "" : "s"}${h.outlets.length ? `: ${h.outlets.slice(0, 3).join(", ")}` : ""}`,
      href: h.url ?? undefined, hrefText: "Read it" }] : [];
  }).slice(0, 12);
}

async function warStops(): Promise<Stop[]> {
  const [{ conflicts }, c] = await Promise.all([geo.wars(), countryCentres()]);
  const last12 = (w: (typeof conflicts)[number]) => Math.max(w.deaths.ucdp?.last12 ?? 0, w.deaths.acled?.last12 ?? 0);
  return [...conflicts].sort((a, b) => last12(b) - last12(a)).flatMap((w): Stop[] => {
    const pts = w.countries.map((i) => c[i]).filter(Boolean);
    const box: Stop["box"] = w.area ? [[w.area.west, w.area.south], [w.area.east, w.area.north]]
      : pts.length > 1 ? [[Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1]))], [Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))]] : undefined;
    if (!box && !pts.length) return [];
    const h = w.heading.word;
    return [{ key: w.id, title: w.name, at: pts[0], box, color: h ? HEADING_COLOR[h] : undefined,
      text: `${w.sides.map((s) => s.name).join(" against ")}. ${big(last12(w))} deaths recorded in the last 12 months${h ? `; ${h}` : ""}.`,
      when: `since ${w.began.slice(0, 4)}`, href: `/wars?c=${w.id}`, hrefText: "Open its page" }];
  });
}

export default function MapTour({ map }: { map: maplibregl.Map | null }) {
  const [kind, setKind] = useState<"stories" | "wars" | null>(null);
  const [stops, setStops] = useState<Stop[] | null>(null);
  const [i, setI] = useState(0);
  const [paused, setPaused] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const flying = useRef(false);

  const stop = useCallback(() => { setKind(null); setStops(null); setI(0); setPaused(false); setErr(null); }, []);
  useEffect(() => {
    if (!kind) return;
    let live = true;
    setStops(null); setErr(null); setI(0);
    (kind === "wars" ? warStops() : storyStops()).then((s) => { if (!live) return; if (!s.length) setErr(kind === "wars" ? "No current wars found." : "No news with a place in the last two days: the News layer's feeds fill it after a refresh."); setStops(s); })
      .catch((e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [kind]);
  // Fly to the stop.
  const here = stops?.[i];
  useEffect(() => {
    if (!map || !here) return;
    flying.current = true;
    if (here.box) map.fitBounds(here.box, { padding: 80, maxZoom: 5, duration: 2500 });
    else if (here.at) map.flyTo({ center: here.at, zoom: 4.5, duration: 2500 });
    const t = setTimeout(() => { flying.current = false; }, 2700);
    return () => clearTimeout(t);
  }, [map, here]);
  // Next stop after a while.
  useEffect(() => {
    if (!stops?.length || paused) return;
    const t = setTimeout(() => setI((n) => (n + 1) % stops.length), STEP_MS);
    return () => clearTimeout(t);
  }, [stops, i, paused]);
  // Your own drag or zoom stops it.
  useEffect(() => {
    if (!map || !kind) return;
    const mine = (e: { originalEvent?: Event }) => { if (e.originalEvent && !flying.current) stop(); };
    map.on("dragstart", mine);
    map.on("wheel", mine);
    return () => { map.off("dragstart", mine); map.off("wheel", mine); };
  }, [map, kind, stop]);

  if (!kind) {
    return (
      <div className="map-tour shut" onMouseDown={(e) => e.stopPropagation()}>
        <span className="small muted">Tour:</span>
        <button className="small" onClick={() => setKind("stories")} title="Fly round today's most-reported stories, 12 seconds each">Today&apos;s stories</button>
        <button className="small" onClick={() => setKind("wars")} title="Fly round the current wars, deadliest first, 12 seconds each">Wars</button>
        <button className="small" onClick={() => saveSettings({ map_tour: false }).catch(() => undefined)} aria-label="Hide the tour bar"
          title="Hide the Tour bar (no tours of today's stories or the wars). Bring it back in Layers > Map look or Settings > Maps.">✕</button>
      </div>
    );
  }
  const n = stops?.length ?? 0;
  return (
    <div className="map-tour" onMouseDown={(e) => e.stopPropagation()} onWheel={(e) => e.stopPropagation()}>
      <div className="map-tour-head small">
        <b>{kind === "wars" ? "Current wars" : "Today's stories"}</b>{n ? ` ${i + 1} of ${n}` : ""}
        <span style={{ display: "flex", gap: 4 }}>
          <button className="small" disabled={!n} onClick={() => setI((x) => (x - 1 + n) % n)} aria-label="Back">‹</button>
          <button className="small" disabled={!n} onClick={() => setPaused(!paused)}>{paused ? "Play" : "Pause"}</button>
          <button className="small" disabled={!n} onClick={() => setI((x) => (x + 1) % n)} aria-label="Next">›</button>
          <button className="small" onClick={stop} aria-label="Stop the tour">✕</button>
        </span>
      </div>
      {err && <p className="small muted" style={{ margin: 0 }}>{err}</p>}
      {!stops && !err && <p className="small muted" style={{ margin: 0 }}>Loading…</p>}
      {here && (
        <div>
          <div style={{ fontWeight: 600, borderLeft: here.color ? `4px solid ${here.color}` : undefined, paddingLeft: here.color ? 6 : 0 }}>{here.title}</div>
          <div className="small">{here.text}{here.when ? <span className="muted"> {here.when}</span> : null}</div>
          {here.href && (here.href.startsWith("/") ? <Link className="small" href={here.href}>{here.hrefText}</Link>
            : <a className="small" href={here.href} target="_blank" rel="noreferrer">{here.hrefText}</a>)}
          {!paused && <div key={`${here.key}:${i}`} className="map-tour-bar" style={{ animationDuration: `${STEP_MS}ms` }} />}
        </div>
      )}
    </div>
  );
}
