"""Add weapons through time (schema 1.18.0) to the app's sample warehouse.

    python scripts/sample/add_weapons.py [sample.duckdb] [cliopatria.geojson.zip]

polities gains seshat_id, filled from a Cliopatria download when one is given (matched by
name and first year, as polity_key is made); weapon_presence is filled from the data tests'
small Seshat fixture (seven states), so the Weapons tab and the "Weapons then" colouring have
something to show before a refresh."""

import json
import sys
import zipfile
from pathlib import Path

import duckdb

from worldmodel_contract.schema import SCHEMA_VERSION, TABLES
from worldmodel_data.connectors.weapons import presence_rows

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "app" / "sample" / "worldmodel-sample.duckdb"
FIXTURE = ROOT / "data" / "tests" / "fixtures" / "seshat_military"


def main(db: str = str(SAMPLE), clio: str | None = None) -> None:
    con = duckdb.connect(db)
    try:
        cols = [r[0] for r in con.execute("DESCRIBE polities").fetchall()]
        if "seshat_id" not in cols:
            con.execute("ALTER TABLE polities ADD COLUMN seshat_id VARCHAR")
        if clio:
            with zipfile.ZipFile(clio) as z:
                name = next(n for n in z.namelist() if n.endswith((".geojson", ".json")))
                feats = json.load(z.open(name))["features"]
            ids = [(f"{p['Name'].strip()}|{int(p['FromYear'])}", p["SeshatID"].strip()) for p in (f["properties"] for f in feats)
                   if p.get("SeshatID") and p.get("Name") and p.get("FromYear") is not None]
            con.executemany("UPDATE polities SET seshat_id = ? WHERE polity_key = ?", [(s, k) for k, s in ids])
        con.execute("DROP TABLE IF EXISTS weapon_presence")
        con.execute(f"CREATE TABLE weapon_presence ({', '.join(f'{c} {t}' for c, t in TABLES['weapon_presence'].columns.items())})")
        rows = []
        for path in sorted(FIXTURE.glob("wf_*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            rows += presence_rows(data["variable"], data["results"])
        con.executemany("INSERT INTO weapon_presence VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'seshat_military', '2026-11')", rows)
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", [SCHEMA_VERSION])
        con.execute("CHECKPOINT")
    finally:
        con.close()


if __name__ == "__main__":
    main(*sys.argv[1:])
