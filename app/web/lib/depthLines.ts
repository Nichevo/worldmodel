// Depth lines under the sea, worked out in the browser from the same height tiles as the relief
// background (AWS Terrain Tiles: ETOPO1 and GEBCO sea depths, through this app's tile route so
// saved copies are used first), with maplibre-contour. The lines come as vector tiles from a
// "protocol" MapLibre asks, so they are sharp at every zoom and labelled by the map itself.
import * as maplibregl from "maplibre-gl";
import mlcontour from "maplibre-contour";
import { LABEL_FONT } from "@/lib/basemap";

const DEM_MAXZOOM = 9; // sea depths in the height tiles are about 1.8 km apart: no gain from closer tiles
export const DEPTH_LINE_MAXZOOM = 12;
let dem: InstanceType<typeof mlcontour.DemSource> | null = null;
let demTiles = "";

// The tile address for depth lines from these height tiles (the source is set up once per address).
export function depthLineTiles(heights: string): string {
  if (typeof window === "undefined") return ""; // drawn in the browser only (it starts a worker)
  if (!dem || demTiles !== heights) {
    dem = new mlcontour.DemSource({ url: heights, encoding: "terrarium", maxzoom: DEM_MAXZOOM, worker: true, cacheSize: 100, timeoutMs: 20_000 });
    dem.setupMaplibre(maplibregl as unknown as Parameters<typeof dem.setupMaplibre>[0]);
    demTiles = heights;
  }
  // [every line, labelled line] in metres from each zoom: oceans zoomed out, shelves and slopes closer in.
  return dem.contourProtocolUrl({
    thresholds: { 0: [2000, 4000], 3: [1000, 2000], 5: [500, 1000], 7: [200, 1000], 9: [100, 500] },
    elevationKey: "ele", levelKey: "level", contourLayer: "contours", buffer: 1,
  });
}

// The MapLibre layers that draw them: lines (only below sea level; labelled ones a little stronger) and their depths.
export function depthLineLayers(id: string, source: string, opacity: number): maplibregl.LayerSpecification[] {
  const sea: maplibregl.FilterSpecification = ["<", ["get", "ele"], 0];
  return [
    { id, type: "line", source, "source-layer": "contours", filter: sea,
      layout: { "line-join": "round" },
      paint: { "line-color": ["match", ["get", "level"], 1, "#1d3f63", "#56789c"], "line-opacity": opacity,
        "line-width": ["match", ["get", "level"], 1, 1.1, 0.5] } },
    { id: `${id}-label`, type: "symbol", source, "source-layer": "contours", filter: ["all", sea, ["==", ["get", "level"], 1]],
      layout: { "symbol-placement": "line", "text-field": ["concat", ["to-string", ["abs", ["get", "ele"]]], " m"],
        "text-font": LABEL_FONT, "text-size": 10, "symbol-spacing": 350 },
      paint: { "text-color": "#1d3f63", "text-halo-color": "#ffffff", "text-halo-width": 1.2, "text-opacity": opacity } },
  ];
}
