"""Weapons through time: which states had which military technologies (Seshat).

* seshat_military: the Seshat Global History Databank's warfare variables, read from its
  public API (https://seshat-db.com/api/, no account needed), one variable at a time: for
  about 375 states from the Neolithic to the 20th century, whether each had copper, bronze,
  iron, steel, composite bows, crossbows, mail, plate armour, horses, elephants, war engines,
  gunpowder artillery, hand guns, warships and gun-age forts. Only the variables that the
  weapons catalogue (worldmodel_contract weapons.yaml, `seshat`) uses are fetched, 100 rows a
  page with a pause between pages. States are named by their Seshat id, the same id
  Cliopatria's borders carry (polities.seshat_id), so each coded state can be found on the
  World map by year. Seshat's data: CC BY-NC-SA 4.0.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path

import duckdb
import httpx

from worldmodel_contract import catalogue
from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS

log = logging.getLogger(__name__)

API = "https://seshat-db.com/api/wf/"
PAGE = 100
# Seshat's "tag": TRS = recorded, IFR = inferred, SSP = suspected (its own words for how sure)
SURE = {"TRS": "recorded", "IFR": "inferred", "SSP": "suspected", "DSP": "disputed"}
BASE_FIELDS = {"comment", "id", "is_disputed", "is_uncertain", "name", "polity", "tag", "year_from", "year_to", "description"}


def seshat_variables() -> list[str]:
    """The Seshat variables (API path names) the weapons catalogue uses, in a steady order."""
    return sorted({w["seshat"] for w in catalogue.weapons()["weapons"] if w.get("seshat")})


def value_of(rec: dict) -> str | None:
    """The coded value of one Seshat record (present, absent, unknown...): the one field that
    is not common to every variable."""
    for k, v in rec.items():
        if k not in BASE_FIELDS and isinstance(v, str):
            return v.strip().lower()
    return None


def presence_rows(var: str, records: list[dict]) -> list[tuple]:
    """Rows for the weapon_presence table from one variable's records."""
    out = []
    for r in records:
        p = r.get("polity") or {}
        name, value = p.get("name"), value_of(r)
        if not name or not value:
            continue
        out.append((name, p.get("long_name"), p.get("start_year"), p.get("end_year"), var, value,
                    SURE.get(r.get("tag") or "", (r.get("tag") or "").lower() or None),
                    bool(r.get("is_uncertain") or r.get("is_disputed")), r.get("year_from"), r.get("year_to")))
    return out


class SeshatMilitary(Connector):
    source_id = "seshat_military"
    switch = "seshat_military_fetch"
    fetch_every_days = 182
    stage_version = 1
    fetch_version = 1
    gap = 1.0  # seconds between pages

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        got = 0
        for var in seshat_variables():
            url, records, pages = f"{API}{var}/?format=json&page_size={PAGE}", [], 0
            try:
                while url and pages < 50:
                    path = raw_dir / "_page.json"
                    self.get(url, path, cached=False)
                    data = json.loads(path.read_text(encoding="utf-8"))
                    path.unlink(missing_ok=True)
                    for r in data.get("results") or []:
                        r.pop("description", None)  # long text with references, not used here
                        records.append(r)
                    url, pages = data.get("next"), pages + 1
                    time.sleep(self.gap)
            except (ConnectorError, httpx.HTTPError, ValueError) as exc:
                log.warning("seshat_military: %s stopped after %s pages (%s)", var, pages, exc)
                if not records:
                    if got == 0 and var == seshat_variables()[0]:
                        raise ConnectorError(f"seshat_military: the Seshat API did not answer ({exc})") from exc
                    continue
            (raw_dir / f"wf_{var}.json").write_text(json.dumps({"variable": var, "results": records}), encoding="utf-8")
            got += 1
        if not got:
            raise ConnectorError("seshat_military: nothing read from the Seshat API")
        return API

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        rows = []
        for path in sorted(raw_dir.glob("wf_*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            rows += presence_rows(data.get("variable") or path.stem[3:], data.get("results") or [])
        if not rows:
            raise ConnectorError(f"seshat_military: no Seshat records in {raw_dir}")
        con.execute("CREATE TABLE wp (polity VARCHAR, polity_name VARCHAR, polity_from INTEGER, polity_to INTEGER, tech VARCHAR, "
                    "value VARCHAR, sure VARCHAR, uncertain BOOLEAN, year_from INTEGER, year_to INTEGER)")
        con.executemany("INSERT INTO wp VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        log.info("seshat_military: %s records for %s states and %s technologies", len(rows),
                 len({r[0] for r in rows}), len({r[4] for r in rows}))
        self.history_queries = {"weapon_presence": "SELECT * FROM wp"}
        return EMPTY_OBSERVATIONS
