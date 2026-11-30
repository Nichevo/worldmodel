"""Data centres from OpenStreetMap (ODbL): every place tagged telecom=data_center or
building=data_center, as a dot with its operator where mapped. Read once a year through Overpass
in six big boxes, ten seconds apart, stopping at the first refusal (the power plant grounds'
servers and waits). Incomplete by nature: many data centres are not mapped, or not tagged so."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path

import duckdb

from worldmodel_data.connectors.base import Connector, ConnectorError
from worldmodel_data.connectors.events_common import EMPTY_OBSERVATIONS
from worldmodel_data.connectors.layers import collection, feature
from worldmodel_data.connectors.power import OVERPASS_URLS

log = logging.getLogger(__name__)

# (west, south, east, north): the world in six boxes, each small enough to answer in time
BOXES = [(-180, -90, -60, 0), (-60, -90, 60, 0), (60, -90, 180, 0), (-180, 0, -60, 90), (-60, 0, 60, 90), (60, 0, 180, 90)]


def query(w: float, s: float, e: float, n: float) -> str:
    box = f"({s},{w},{n},{e})"
    return f'[out:json][timeout:300];(nwr["telecom"="data_center"]{box};nwr["building"="data_center"]{box};);out center tags;'


def datacentre_features(bodies: list[dict]) -> list[dict]:
    """Dots from Overpass answers: name, operator, kind of building, size where tagged; each once."""
    out, seen = [], set()
    for body in bodies:
        for el in body.get("elements") or []:
            key = f"{el.get('type')}/{el.get('id')}"
            if key in seen:
                continue
            seen.add(key)
            lat = el.get("lat", (el.get("center") or {}).get("lat"))
            lon = el.get("lon", (el.get("center") or {}).get("lon"))
            if lat is None or lon is None:
                continue
            t = el.get("tags") or {}
            name = t.get("name") or t.get("name:en") or t.get("operator")
            out.append(feature({"type": "Point", "coordinates": [lon, lat]}, {
                "name": name or "Data centre", "operator": (t.get("operator") or "").strip()[:80] or None,
                "osm": key, "website": t.get("website") or t.get("contact:website"),
                "levels": t.get("building:levels"), "country": t.get("addr:country"),
            }))
    return out


class OSMDataCentres(Connector):
    source_id = "osm_datacentres"
    switch = "datacentres_fetch"
    fetch_every_days = 365
    gap = 10.0

    def default_release(self, fetched_at: datetime) -> str:
        return fetched_at.strftime("%Y-%m-%d")

    def release_from_files(self, files: list[Path]) -> str | None:
        return None

    def download(self, raw_dir: Path, release: str) -> str:
        got = 0
        for i, (w, s, e, n) in enumerate(BOXES):
            if i:
                time.sleep(self.gap)
            r = None
            for url in OVERPASS_URLS:
                try:
                    r = self.client.post(url, data={"data": query(w, s, e, n)}, timeout=360)
                except Exception as exc:  # noqa: BLE001 - the next server
                    log.warning("%s: %s did not answer (%s)", self.source_id, url.split("/")[2], exc)
                    r = None
                    continue
                if r.status_code == 200 and r.content.lstrip().startswith(b"{"):
                    break
                log.info("%s: %s answered %s; trying the next server", self.source_id, url.split("/")[2], r.status_code)
                r = None
            if r is None:
                log.warning("%s: no Overpass server would answer; the rest waits for the next refresh", self.source_id)
                break
            (raw_dir / f"datacentres_{i}.json").write_bytes(r.content)
            got += 1
        if not got:
            raise ConnectorError(f"{self.source_id}: no Overpass server would answer")
        return OVERPASS_URLS[0]

    def stage(self, con: duckdb.DuckDBPyConnection, raw_dir: Path, release: str, vintage: str) -> str:
        bodies = []
        for f in sorted(raw_dir.glob("datacentres_*.json")):
            try:
                bodies.append(json.loads(f.read_text(encoding="utf-8")))
            except ValueError:
                log.warning("%s: %s is not a whole answer; skipped", self.source_id, f.name)
        feats = datacentre_features(bodies)
        if not feats:
            raise ConnectorError(f"{self.source_id}: no data centres read in {raw_dir}")
        self.layers = [{"layer_id": "datacentres", "name": "Data centres", "kind": "point", "feature_count": len(feats),
                        "description": "Data centres mapped in OpenStreetMap (telecom or building = data_center), with the operator where mapped.",
                        "geojson": collection(feats)}]
        return EMPTY_OBSERVATIONS
