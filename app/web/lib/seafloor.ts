// The sea floor on the map: GEBCO's world depth grid as pictures from GEBCO's own map service (WMS,
// drawn for each tile's box), read straight from the internet by the browser, with no key.
// The depth lines are worked out here instead (lib/depthLines).

export const GEBCO_ATTRIBUTION = "Sea floor: <a href=\"https://www.gebco.net/\">GEBCO Compilation Group, GEBCO grid</a>";

// colour: GEBCO's colours by depth, shaded; grey: shading only, which shows the shapes most plainly.
export const SEA_FLOOR_STYLES: [("colour" | "grey"), string][] = [["colour", "Colours"], ["grey", "Grey shading"]];

export function seaFloorTiles(style: "colour" | "grey"): string {
  const layer = style === "grey" ? "GEBCO_LATEST" : "GEBCO_LATEST_2";
  return `https://wms.gebco.net/mapserv?service=WMS&request=GetMap&version=1.3.0&layers=${layer}&styles=&crs=EPSG:3857`
    + "&bbox={bbox-epsg-3857}&width=256&height=256&format=image/png";
}

// The key for the sea floor's colours (GEBCO's own colours, shallow to deep).
export const SEA_FLOOR_LEGEND: [string, string][] = [
  ["Sea floor: shallow shelf (to about 200 m)", "#9ee4f0"],
  ["slopes and rises (about 1,000-3,000 m)", "#4aa3d8"],
  ["deep ocean (about 4,000-6,000 m)", "#1f5f9e"],
  ["trenches (deeper than 6,000 m)", "#0c2f66"],
];
