"""Add peoples and cultures (historical-basemaps) and Roman roads (Itiner-e) to the app's sample warehouse.

    python scripts/sample/add_old_maps.py [folder of world_*.geojson] [roads.geojson] [sample.duckdb]

Without files it uses the data tests' fixtures: a few peoples and five roads, enough for the layers to draw."""

import json
import sys
from pathlib import Path

import duckdb

from worldmodel_contract import catalogue
from worldmodel_data.connectors.old_maps import map_file, people_rows, road_rows
from worldmodel_data.connectors.transport import stage_geo

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "app" / "sample" / "worldmodel-sample.duckdb"
FIXTURES = ROOT / "data" / "tests" / "fixtures"


def main(maps: str = str(FIXTURES / "historical_basemaps"), roads: str = str(FIXTURES / "itinere_roads" / "itinere_roads.geojson"),
         db: str = str(SAMPLE)) -> None:
    by_year = {y: json.loads((Path(maps) / map_file(y)).read_text(encoding="utf-8"))["features"]
               for y in catalogue.peoples()["years"] if (Path(maps) / map_file(y)).exists()}
    mem = duckdb.connect()
    sets = {"historical_basemaps": people_rows(by_year), "itinere_roads": road_rows(json.loads(Path(roads).read_text(encoding="utf-8"))["features"])}
    con = duckdb.connect(db)
    try:
        con.execute("DELETE FROM geo_features WHERE layer_id IN ('past_peoples', 'roman_roads')")
        cols = [r[0] for r in con.execute("DESCRIBE geo_features").fetchall()]
        for i, (source, rows) in enumerate(sets.items()):
            got = mem.execute(stage_geo(mem, rows, f"geo{i}"))
            names = [d[0] for d in got.description]
            out = [tuple({**dict(zip(names, r)), "source_id": source, "vintage": "2027-01"}.get(c) for c in cols) for r in got.fetchall()]
            con.executemany(f"INSERT INTO geo_features VALUES ({', '.join('?' * len(cols))})", out)
            print(f"{source}: {len(out)} rows")
        con.execute("CHECKPOINT")
    finally:
        con.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
