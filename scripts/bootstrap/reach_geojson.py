"""Make the "reaching" country shapes the world map colours with when map detail is on.

Natural Earth's outlines are coarse next to the map detail's coast (OpenStreetMap), so a
country's colour stops short of the shore in places and spills into the sea in others.
These shapes push each coast out to sea by REACH degrees (about 10 km) without crossing
any neighbour's land; the map detail's water, drawn over the colours, then cuts every
country at the real coast. Land borders stay exactly as in countries_fine.json.

Usage (needs shapely 2.1+):
  python scripts/bootstrap/reach_geojson.py app/web/public/geo/countries_fine.json app/web/public/geo/countries_reach.json
"""

import json
import re
import sys

import shapely
from shapely.geometry import mapping, shape
from shapely.strtree import STRtree

REACH = 0.1
TOLERANCE = 0.01


def main(src: str, dest: str) -> None:
    data = json.load(open(src, encoding="utf-8"))
    feats = [f for f in data["features"] if f.get("geometry")]
    geoms = [shapely.make_valid(shape(f["geometry"])) for f in feats]
    tree = STRtree(geoms)
    out = []
    for i, (f, g) in enumerate(zip(feats, geoms)):
        grown = g.buffer(REACH, quad_segs=2, join_style="round")
        # Simplify only the part out at sea; the land borders come back exactly from g below.
        grown = shapely.union(shapely.simplify(grown, TOLERANCE), g)
        near = [geoms[j] for j in tree.query(grown) if j != i]
        if near:
            grown = grown.difference(shapely.union_all(near))
        grown = shapely.make_valid(grown)
        polys = [p for p in getattr(grown, "geoms", [grown]) if p.geom_type in ("Polygon", "MultiPolygon")]
        grown = shapely.union_all(polys) if polys else g
        out.append({"type": "Feature", "properties": f["properties"], "geometry": mapping(grown)})
    text = json.dumps({"type": "FeatureCollection", "features": out}, separators=(",", ":"))
    text = re.sub(r"(-?\d+\.\d{3})\d+", r"\1", text)
    open(dest, "w", encoding="utf-8").write(text)
    print(f"{len(out)} features, {len(text) / 1e6:.1f} MB -> {dest}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
