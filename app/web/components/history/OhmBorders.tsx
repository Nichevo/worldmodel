"use client";

import * as maplibregl from "maplibre-gl";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { OHM_ATTRIBUTION, OHM_LAYERS, OHM_SOURCE, OHM_STATE, OHM_TILES, ohmCardHtml, ohmLayers, ohmState, onOhmClick, type OhmInner } from "@/lib/ohm";

// OpenHistoricalMap's border lines on a map, for a date: country and empire lines, the provinces
// inside countries as you zoom in, and the countries' names, straight from OpenHistoricalMap's own
// vector tiles. A click on a name opens a card with its exact dates and links. When the tiles can't
// be reached a short note says so once, over the map; the rest of the map is untouched.
// fadeOther: Cliopatria's own outlines (the areas' lines) fainter, so the two sets of lines don't blur.
export default function OhmBorders({ map, on, date, inner, dark, fadeOther }: {
  map: maplibregl.Map | null; on: boolean; date: number; inner: OhmInner; dark: boolean; fadeOther: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const popup = useRef<maplibregl.Popup | null>(null);
  const dateRef = useRef(date);
  dateRef.current = date;

  // The source and layers, put back when the map's style changes under them.
  useEffect(() => {
    if (!map || !on) return;
    const m = map;
    const add = () => {
      // Only once the map's own country layers are in ("hover" is the last of them), so the lines go over the fills.
      if (!m.getStyle() || !m.getLayer("hover")) return;
      if (!m.getSource(OHM_SOURCE)) m.addSource(OHM_SOURCE, { type: "vector", tiles: [OHM_TILES], maxzoom: 14, attribution: OHM_ATTRIBUTION });
      m.setGlobalStateProperty(OHM_STATE, dateRef.current);
      for (const l of ohmLayers(inner, dark)) if (!m.getLayer(l.id)) m.addLayer(l, "hover");
    };
    const drop = () => {
      try {
        for (const id of OHM_LAYERS) if (m.getLayer(id)) m.removeLayer(id);
        if (m.getSource(OHM_SOURCE)) m.removeSource(OHM_SOURCE);
      } catch { /* the map was closed */ }
    };
    const onErr = (e: maplibregl.ErrorEvent & { sourceId?: string }) => { if (e.sourceId === OHM_SOURCE) setFailed(true); };
    const onData = (e: maplibregl.MapSourceDataEvent) => { if (e.sourceId === OHM_SOURCE && e.isSourceLoaded && e.tile) setFailed(false); };
    const enter = () => { m.getCanvas().style.cursor = "pointer"; };
    const leave = () => { m.getCanvas().style.cursor = ""; };
    if (m.isStyleLoaded()) add(); else m.once("load", add);
    m.on("styledata", add);
    m.on("error", onErr);
    m.on("sourcedata", onData);
    m.on("mouseenter", "ohm-names", enter);
    m.on("mouseleave", "ohm-names", leave);
    onOhmClick(m, (f, at) => {
      const p = f.properties as Record<string, unknown>;
      const layer = f.layer.id;
      popup.current?.remove();
      const pop = new maplibregl.Popup({ closeButton: true, maxWidth: "300px", offset: 6 }).setLngLat(at)
        .setHTML(ohmCardHtml(p, null, layer)).addTo(m);
      popup.current = pop;
      const rel = Number(p.osm_id);
      if (layer === "ohm-names" && rel < 0) {
        ohmState(-rel).then((s) => { if (pop.isOpen()) pop.setHTML(ohmCardHtml(p, s, layer)); }).catch(() => {});
      }
    });
    return () => {
      m.off("load", add);
      m.off("styledata", add);
      m.off("error", onErr);
      m.off("sourcedata", onData);
      m.off("mouseenter", "ohm-names", enter);
      m.off("mouseleave", "ohm-names", leave);
      onOhmClick(m, null);
      popup.current?.remove();
      drop();
      setFailed(false);
    };
  }, [map, on, inner, dark]);

  // The date: one global state the layers' filters read, so moving the year redraws without new tiles.
  useEffect(() => {
    if (map && on && map.getStyle()) map.setGlobalStateProperty(OHM_STATE, date);
  }, [map, on, date]);

  // Cliopatria's outlines fainter while OpenHistoricalMap draws the lines.
  useEffect(() => {
    if (!map || !on || !fadeOther) return;
    const m = map;
    const fade = () => { if (m.getLayer("ov-areas-line")) m.setPaintProperty("ov-areas-line", "line-opacity", 0.12); };
    fade();
    m.on("styledata", fade);
    return () => {
      m.off("styledata", fade);
      try { if (m.getLayer("ov-areas-line")) m.setPaintProperty("ov-areas-line", "line-opacity", ["coalesce", ["get", "lo"], 0.55]); } catch { /* closed */ }
    };
  }, [map, on, fadeOther]);

  if (!map || !on || !failed) return null;
  return createPortal(
    <div className="ohm-note small" role="status">OpenHistoricalMap&apos;s borders didn&apos;t load (no internet, or their server is busy), so only Cliopatria&apos;s are shown.</div>,
    map.getContainer());
}
