"""The raw vintage store.

Every fetch keeps the source files unchanged under
    raw/<source>/<vintage>/<fetched-at>/
and writes the normalised long table for that vintage to
    vintages/<source>/<vintage>/observations.parquet
with a manifest.json beside it. Nothing here is ever overwritten in place:
a re-fetch of the same release with different content becomes a new vintage
(`<release>+<date>`), so revisions stay visible.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from worldmodel_contract import local
from worldmodel_data.config import Paths

log = logging.getLogger(__name__)

STAGED_COLUMNS = {
    "source_id": "VARCHAR",
    "vintage": "VARCHAR",
    "scheme": "VARCHAR",
    "source_code": "VARCHAR",
    "indicator_id": "VARCHAR",
    "period_start": "DATE",
    "freq": "VARCHAR",
    "breakdown": "VARCHAR",
    "variant": "VARCHAR",
    "value": "DOUBLE",
    "status": "VARCHAR",
}

# texts.parquet beside a vintage, for sources with text as well as numbers (Factbook
# fields, Wikidata facts). edition is the year of the edition the text is from, if any;
# field_key a name that stays the same across editions; position orders the fields.
TEXT_COLUMNS = {
    "source_id": "VARCHAR",
    "vintage": "VARCHAR",
    "scheme": "VARCHAR",
    "source_code": "VARCHAR",
    "edition": "INTEGER",
    "section": "VARCHAR",
    "field": "VARCHAR",
    "field_key": "VARCHAR",
    "content": "VARCHAR",
    "position": "BIGINT",
}

# events.parquet beside a vintage, for sources of dated events (elections, coups,
# conflicts, disasters...). event_key is the source's own id for the event, unique
# within the source; dates are DATEs, with precision saying how exact they are.
EVENT_COLUMNS = {
    "source_id": "VARCHAR",
    "vintage": "VARCHAR",
    "scheme": "VARCHAR",
    "source_code": "VARCHAR",
    "event_key": "VARCHAR",
    "kind": "VARCHAR",
    "subkind": "VARCHAR",
    "title": "VARCHAR",
    "start_date": "DATE",
    "end_date": "DATE",
    "precision": "VARCHAR",
    "size": "DOUBLE",
    "size_unit": "VARCHAR",
    "deaths": "DOUBLE",
    "affected": "DOUBLE",
    "damage_usd": "DOUBLE",
    "place": "VARCHAR",
    "url": "VARCHAR",
    "detail": "VARCHAR",
    "color": "VARCHAR",
}


# layers.parquet beside a vintage, for sources of map overlays (plate boundaries, faults,
# volcanoes, earthquakes): one row per layer, its features as one GeoJSON FeatureCollection.
LAYER_COLUMNS = {
    "source_id": "VARCHAR",
    "vintage": "VARCHAR",
    "layer_id": "VARCHAR",
    "name": "VARCHAR",
    "description": "VARCHAR",
    "kind": "VARCHAR",
    "feature_count": "INTEGER",
    "geojson": "VARCHAR",
}


# cities.parquet beside a vintage, for a source of places (GeoNames): one row per city.
# city_key is the source's own id; synonyms are other names (lower case, "|" between).
CITY_COLUMNS = {
    "source_id": "VARCHAR",
    "vintage": "VARCHAR",
    "city_key": "VARCHAR",
    "name": "VARCHAR",
    "ascii_name": "VARCHAR",
    "synonyms": "VARCHAR",
    "country_id": "VARCHAR",
    "admin1": "VARCHAR",
    "lat": "DOUBLE",
    "lon": "DOUBLE",
    "population": "DOUBLE",
    "feature_code": "VARCHAR",
    "timezone": "VARCHAR",
    "elevation": "DOUBLE",
}

# places.parquet beside a vintage: things with a location in a country (metro and rail
# systems, universities, companies' head offices). facts is a JSON object of the kind's
# figures (length_km, stations, students, revenue with currency and year...); the build
# matches each place to its nearest city and works out revenue in US dollars.
PLACE_COLUMNS = {
    "source_id": "VARCHAR",
    "vintage": "VARCHAR",
    "place_key": "VARCHAR",
    "kind": "VARCHAR",
    "subkind": "VARCHAR",
    "name": "VARCHAR",
    "country_id": "VARCHAR",
    "lat": "DOUBLE",
    "lon": "DOUBLE",
    "city_name": "VARCHAR",
    "founded": "DATE",
    "url": "VARCHAR",
    "facts": "VARCHAR",
}

# The long view (Long history page): tables whose years can be before AD 1, so years are
# whole numbers (negative for BC), not dates. One parquet file per table beside a vintage.
#   long_series:    figures over centuries (population since 10,000 BC, Maddison GDP per
#                   person...), by the source's own country code (ISO3, or a name for regions);
#   polities:       states and empires with their borders over time (Seshat's Cliopatria),
#                   one row per stretch of years with unchanged borders; geojson is the
#                   simplified geometry; composite rows (names in brackets) join their parts;
#   history_events: wars, battles, epidemics, famines, treaties (Wikidata) and earthquakes,
#                   eruptions and tsunamis (NOAA), with a place where known.
HISTORY_COLUMNS = {
    "long_series": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "source_code": "VARCHAR", "scheme": "VARCHAR",
        "series_id": "VARCHAR", "year": "INTEGER", "value": "DOUBLE",
    },
    "polities": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "polity_key": "VARCHAR", "name": "VARCHAR",
        "from_year": "INTEGER", "to_year": "INTEGER", "area_km2": "DOUBLE", "composite": "BOOLEAN",
        "components": "VARCHAR", "member_of": "VARCHAR", "wikipedia": "VARCHAR", "wikidata": "VARCHAR",
        "lat": "DOUBLE", "lon": "DOUBLE", "west": "DOUBLE", "south": "DOUBLE", "east": "DOUBLE", "north": "DOUBLE",
        "geojson": "VARCHAR", "seshat_id": "VARCHAR",
    },
    "history_events": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "event_key": "VARCHAR", "kind": "VARCHAR", "title": "VARCHAR",
        "year": "INTEGER", "end_year": "INTEGER", "month": "INTEGER", "day": "INTEGER", "lat": "DOUBLE", "lon": "DOUBLE",
        "place": "VARCHAR", "country_code": "VARCHAR", "deaths": "DOUBLE", "size": "DOUBLE", "size_unit": "VARCHAR",
        "links": "INTEGER", "url": "VARCHAR",
    },
    # Rulers (Wikidata): who held a monarch's post over which state (over_qid, the state's
    # Wikidata id, matched to the borders' own ids by the API), and when.
    "history_rulers": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "ruler_key": "VARCHAR", "person": "VARCHAR", "name": "VARCHAR",
        "post": "VARCHAR", "over_qid": "VARCHAR", "over_name": "VARCHAR", "from_year": "INTEGER", "to_year": "INTEGER",
        "links": "INTEGER", "url": "VARCHAR",
    },
    # Pollution and nature (connectors/nature.py)
    "zone_grids": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "period": "VARCHAR", "scenario": "VARCHAR", "width": "INTEGER",
        "height": "INTEGER", "grid": "BLOB",
    },
    # Crops and farm animals on a grid (connectors/land.py farm_grid), made into farm_grids by nature_tables.py
    "farm_grids": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "item": "VARCHAR", "kind": "VARCHAR", "unit": "VARCHAR",
        "band": "INTEGER", "width": "INTEGER", "height": "INTEGER", "band_rows": "INTEGER", "scale": "DOUBLE",
        "total": "DOUBLE", "grid": "BLOB",
    },
    # Weather by month on half-degree squares (connectors/weather_grid.py era5_monthly, and the SPEI-3 drought
    # index from connectors/pressures.py era5_drought), made into weather_grids by nature_tables.py
    "weather_grids": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "measure": "VARCHAR", "year": "INTEGER", "month": "INTEGER",
        "band": "INTEGER", "width": "INTEGER", "height": "INTEGER", "band_rows": "INTEGER", "scale": "DOUBLE",
        "grid": "BLOB",
    },
    # Land cover drawn onto squares (connectors/land.py nz_lcdb), made into land_grids by nature_tables.py
    "land_grids": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "grid": "VARCHAR", "year": "INTEGER", "band": "INTEGER",
        "width": "INTEGER", "height": "INTEGER", "band_rows": "INTEGER", "x0": "DOUBLE", "y1": "DOUBLE", "cell": "DOUBLE",
        "crs": "VARCHAR", "data": "BLOB",
    },
    "protected_areas": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "wdpa_id": "VARCHAR", "name": "VARCHAR", "designation": "VARCHAR",
        "iucn_cat": "VARCHAR", "country_code": "VARCHAR", "marine": "VARCHAR", "area_km2": "DOUBLE", "year": "INTEGER",
        "lat": "DOUBLE", "lon": "DOUBLE", "west": "DOUBLE", "south": "DOUBLE", "east": "DOUBLE", "north": "DOUBLE",
        "geojson": "VARCHAR",
    },
    "species_status": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "country_code": "VARCHAR", "scientific_name": "VARCHAR",
        "category": "VARCHAR", "year": "INTEGER", "url": "VARCHAR",
    },
    "pest_presence": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "pest_code": "VARCHAR", "pest_name": "VARCHAR",
        "country_code": "VARCHAR", "state": "VARCHAR", "status": "VARCHAR", "present": "BOOLEAN",
    },
    # Transport and networks (connectors/transport.py, networks.py)
    "geo_features": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "layer_id": "VARCHAR", "feature_id": "VARCHAR", "name": "VARCHAR",
        "rank": "INTEGER", "props": "VARCHAR", "countries": "VARCHAR", "west": "DOUBLE", "south": "DOUBLE",
        "east": "DOUBLE", "north": "DOUBLE", "geojson": "VARCHAR",
    },
    "port_traffic": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "port_id": "VARCHAR", "country_code": "VARCHAR", "year": "INTEGER",
        "month": "INTEGER", "calls": "DOUBLE", "import_t": "DOUBLE", "export_t": "DOUBLE",
    },
    "chokepoint_traffic": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "chokepoint_id": "VARCHAR", "name": "VARCHAR", "day": "DATE",
        "transits": "DOUBLE", "tankers": "DOUBLE", "container": "DOUBLE", "dry_bulk": "DOUBLE", "cargo": "DOUBLE",
        "capacity": "DOUBLE",
    },
    "port_daily": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "port_id": "VARCHAR", "country_code": "VARCHAR", "day": "DATE",
        "calls": "DOUBLE", "container": "DOUBLE", "dry_bulk": "DOUBLE", "general_cargo": "DOUBLE", "roro": "DOUBLE",
        "tanker": "DOUBLE", "import_t": "DOUBLE", "export_t": "DOUBLE",
    },
    "port_links": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "from_port": "VARCHAR", "to_port": "VARCHAR",
        "transit_days": "DOUBLE", "capacity_at_risk": "DOUBLE", "share_at_risk": "DOUBLE",
    },
    "port_disruptions": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "event_id": "VARCHAR", "port_id": "VARCHAR", "name": "VARCHAR",
        "hazard": "VARCHAR", "alert": "VARCHAR", "country_code": "VARCHAR", "start_date": "DATE", "end_date": "DATE",
        "lat": "DOUBLE", "lon": "DOUBLE", "severity": "VARCHAR", "distance_km": "DOUBLE",
    },
    "port_goods": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "country_code": "VARCHAR", "port_code": "VARCHAR", "port": "VARCHAR",
        "period": "DATE", "freq": "VARCHAR", "direction": "VARCHAR", "goods": "VARCHAR", "goods_name": "VARCHAR",
        "partner": "VARCHAR", "tonnes": "DOUBLE", "value": "DOUBLE", "currency": "VARCHAR",
    },
    "airport_traffic": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "airport": "VARCHAR", "name": "VARCHAR", "country_code": "VARCHAR",
        "year": "INTEGER", "passengers": "DOUBLE", "freight_t": "DOUBLE", "intl_passengers": "DOUBLE", "flights": "DOUBLE",
    },
}

HISTORY_COLUMNS.update({
    # Weather at ports a day (connectors/port_weather.py, Open-Meteo): highest gust (km/h), rain (mm),
    # highest wave height (m); port_id is the IMF PortWatch port.
    "port_weather": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "port_id": "VARCHAR", "day": "DATE", "gust_kmh": "DOUBLE",
        "rain_mm": "DOUBLE", "wave_m": "DOUBLE",
    },
})

HISTORY_COLUMNS.update({
    # Military technologies by state (connectors/weapons.py, Seshat): polity is Seshat's own id,
    # as in polities.seshat_id; value is present, absent, unknown...; sure is recorded,
    # inferred or suspected; year_from/year_to narrow it to part of the state's life.
    "weapon_presence": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "polity": "VARCHAR", "polity_name": "VARCHAR",
        "polity_from": "INTEGER", "polity_to": "INTEGER", "tech": "VARCHAR", "value": "VARCHAR", "sure": "VARCHAR",
        "uncertain": "BOOLEAN", "year_from": "INTEGER", "year_to": "INTEGER",
    },
    # OpenHistoricalMap's countries and empires (connectors/ohm.py): osm_id is the boundary relation's
    # id; from_dec/to_dec decimal years like the vector tiles' start_decdate/end_decdate.
    "ohm_states": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "osm_id": "BIGINT", "name": "VARCHAR", "name_en": "VARCHAR",
        "admin_level": "INTEGER", "border_type": "VARCHAR", "start_date": "VARCHAR", "end_date": "VARCHAR",
        "from_dec": "DOUBLE", "to_dec": "DOUBLE", "wikidata": "VARCHAR", "wikipedia": "VARCHAR",
        "start_event": "VARCHAR", "end_event": "VARCHAR", "end_note": "VARCHAR",
    },
})

HISTORY_COLUMNS.update({
    # Crowd forecasts (connectors/crowd.py): each vintage carries the whole saved history, so the
    # latest vintage alone has every chance saved since the first refresh.
    "crowd_questions": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "question_key": "VARCHAR", "site": "VARCHAR", "site_id": "VARCHAR",
        "title": "VARCHAR", "url": "VARCHAR", "kind": "VARCHAR", "tags": "VARCHAR", "created": "TIMESTAMP",
        "closes": "TIMESTAMP", "resolved_at": "TIMESTAMP", "status": "VARCHAR", "resolution": "VARCHAR", "chance": "DOUBLE",
        "volume": "DOUBLE", "forecasters": "INTEGER", "comments": "INTEGER", "description": "VARCHAR", "options": "VARCHAR",
    },
    "crowd_points": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "question_key": "VARCHAR", "at_time": "TIMESTAMP", "chance": "DOUBLE",
        "lower": "DOUBLE", "upper": "DOUBLE", "origin": "VARCHAR",
    },
    "crowd_comments": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "question_key": "VARCHAR", "comment_id": "VARCHAR",
        "parent_id": "VARCHAR", "author": "VARCHAR", "created": "TIMESTAMP", "votes": "INTEGER", "forecast": "DOUBLE",
        "text": "VARCHAR",
    },
    "crowd_mine": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "question_key": "VARCHAR", "forecaster": "VARCHAR",
        "at_time": "TIMESTAMP", "chance": "DOUBLE", "community": "DOUBLE",
    },
    "conflict_forecasts": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "country_code": "VARCHAR", "month": "DATE", "deaths": "DOUBLE",
        "chance_25": "DOUBLE", "kind": "VARCHAR", "run": "VARCHAR",
    },
})

HISTORY_COLUMNS.update({
    # Detail from the OSINT communities (connectors/conflict_events.py, wars.py, sanctions_now.py,
    # military.py); made into the warehouse tables by osint_tables.py. Countries are ISO alpha-3
    # codes (country_code) or, for war sides and sanction authorities, entity ids.
    "conflict_events": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "event_id": "VARCHAR", "country_code": "VARCHAR", "day": "DATE",
        "end_day": "DATE", "kind": "VARCHAR", "subkind": "VARCHAR", "deaths": "DOUBLE", "deaths_low": "DOUBLE",
        "deaths_high": "DOUBLE", "civilians": "DOUBLE", "lat": "DOUBLE", "lon": "DOUBLE", "place": "VARCHAR",
        "admin1": "VARCHAR", "actors": "VARCHAR", "note": "VARCHAR", "geo_precision": "INTEGER",
    },
    "war_losses": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "war_id": "VARCHAR", "side": "VARCHAR", "day": "DATE",
        "category": "VARCHAR", "status": "VARCHAR", "count": "DOUBLE", "basis": "VARCHAR",
    },
    "war_areas": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "war_id": "VARCHAR", "day": "DATE", "holder": "VARCHAR",
        "land_of": "VARCHAR", "area_km2": "DOUBLE",
    },
    "sanction_counts": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "target": "VARCHAR", "authority": "VARCHAR", "schema": "VARCHAR",
        "listed": "INTEGER", "added_365": "INTEGER",
    },
    "sanction_listings": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "os_id": "VARCHAR", "name": "VARCHAR", "schema": "VARCHAR",
        "targets": "VARCHAR", "authorities": "VARCHAR", "first_seen": "DATE", "last_change": "DATE", "identifiers": "VARCHAR",
    },
    "military_strength": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "country_code": "VARCHAR", "edition": "INTEGER", "measure": "VARCHAR",
        "value": "DOUBLE",
    },
    "arms_deals": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "supplier": "VARCHAR", "recipient": "VARCHAR", "ordered": "INTEGER",
        "delivered_from": "INTEGER", "delivered_to": "INTEGER", "weapon": "VARCHAR", "description": "VARCHAR",
        "number": "DOUBLE", "tiv": "DOUBLE", "status": "VARCHAR",
    },
})

HISTORY_COLUMNS.update({
    # Pundits (connectors/pundits.py): Prediction Archive pages saved by hand; made into the
    # warehouse tables pundits and pundit_calls by crowd_tables.py.
    "pundit_scores": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "predictor_id": "VARCHAR", "name": "VARCHAR", "about": "VARCHAR",
        "rank": "INTEGER", "accuracy": "DOUBLE", "correct": "DOUBLE", "incorrect": "DOUBLE", "indeterminate": "DOUBLE",
        "evaluated": "DOUBLE", "total": "DOUBLE", "pending": "DOUBLE", "seen": "DATE", "page": "VARCHAR",
    },
    "pundit_calls": {
        "source_id": "VARCHAR", "vintage": "VARCHAR", "call_key": "VARCHAR", "prediction_id": "VARCHAR",
        "predictor_id": "VARCHAR", "predictor": "VARCHAR", "title": "VARCHAR", "made": "DATE", "outcome": "VARCHAR",
        "next_check": "DATE", "evaluated": "DATE", "verbatim": "VARCHAR", "reasoning": "VARCHAR",
        "checked_against": "INTEGER", "source_url": "VARCHAR", "source_title": "VARCHAR", "web_content_id": "VARCHAR",
        "horizon": "VARCHAR", "first_seen": "DATE", "seen": "DATE", "page": "VARCHAR",
    },
})

# city_values.parquet beside a vintage: figures about cities as the source names them
# (with its country's entity id and, where known, location). The build matches each to a city.
CITY_VALUE_COLUMNS = {
    "source_id": "VARCHAR",
    "vintage": "VARCHAR",
    "city_name": "VARCHAR",
    "country_id": "VARCHAR",
    "lat": "DOUBLE",
    "lon": "DOUBLE",
    "indicator_id": "VARCHAR",
    "period_start": "DATE",
    "status": "VARCHAR",
    "value": "DOUBLE",
}


@dataclass
class Manifest:
    source_id: str
    vintage: str
    release: str
    retrieved_at: str
    origin: str  # URL list or "file:<path>"
    sha256: str  # over all raw files, sorted by name
    raw_dir: str
    row_count: int = 0
    files: list[dict] = field(default_factory=list)
    stage_version: int = 1  # the connector's stage_version when the staged files were written
    fetch_version: int = 1  # the connector's fetch_version when the raw files were downloaded
    text_count: int = 0     # rows in texts.parquet, if any
    event_count: int = 0    # rows in events.parquet, if any
    layer_count: int = 0    # map layers in layers.parquet, if any
    city_count: int = 0     # rows in cities.parquet, if any
    city_value_count: int = 0  # rows in city_values.parquet, if any
    place_count: int = 0    # rows in places.parquet, if any
    history_count: int = 0  # rows in the long-view tables (HISTORY_COLUMNS), if any
    held: dict | None = None  # held back by layout.review ({at, why}): the build leaves it out until let through

    def write(self, path: Path) -> None:
        # Through a temporary file, so a window closed mid-write cannot leave half a manifest.
        tmp = local.spare(path)
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        local.swap(tmp, path)

    @classmethod
    def read(cls, path: Path) -> "Manifest":
        data = json.loads(path.read_text(encoding="utf-8"))
        known = cls.__dataclass_fields__
        return cls(**{k: v for k, v in data.items() if k in known})


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def sha256_files(files: list[Path]) -> tuple[str, list[dict]]:
    total = hashlib.sha256()
    info = []
    for f in sorted(files, key=lambda p: p.name):
        h = hashlib.sha256()
        with f.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
                total.update(chunk)
        info.append({"name": f.name, "bytes": f.stat().st_size, "sha256": h.hexdigest()})
    return total.hexdigest(), info


class VintageStore:
    def __init__(self, paths: Paths):
        self.paths = paths

    def manifests(self, source_id: str | None = None, held: bool = False) -> list[Manifest]:
        """The stored vintages, oldest first; those held back (layout.py) only with held=True."""
        root = self.paths.vintages
        pattern = f"{source_id}/*/manifest.json" if source_id else "*/*/manifest.json"
        out = []
        for p in root.glob(pattern):
            try:
                out.append(Manifest.read(p))
            except (ValueError, TypeError, OSError) as exc:  # one damaged file must not stop every command
                log.warning("skipped a damaged manifest %s (%s); delete that vintage folder or fetch the source again", p, exc)
        return sorted((m for m in out if held or not m.held), key=lambda m: (m.source_id, m.retrieved_at))

    def latest(self, source_id: str, held: bool = False) -> Manifest | None:
        ms = self.manifests(source_id, held)
        return ms[-1] if ms else None

    def find_by_hash(self, source_id: str, sha: str) -> Manifest | None:
        return next((m for m in self.manifests(source_id, held=True) if m.sha256 == sha), None)

    def new_raw_dir(self, source_id: str, release: str, fetched_at: datetime) -> Path:
        d = self.paths.raw / source_id / release / fetched_at.strftime("%Y%m%dT%H%M%SZ")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def vintage_name(self, source_id: str, release: str, fetched_at: datetime) -> str:
        """`release`, or `release+YYYYMMDD` if that release is already stored with other content."""
        taken = {m.vintage for m in self.manifests(source_id, held=True)}
        if release not in taken:
            return release
        name = f"{release}+{fetched_at:%Y%m%d}"
        n = 2
        while name in taken:
            name = f"{release}+{fetched_at:%Y%m%d}.{n}"
            n += 1
        return name

    def vintage_dir(self, source_id: str, vintage: str) -> Path:
        return self.paths.vintages / source_id / vintage.replace("/", "_")

    def prune(self, source_id: str, keep: int) -> int:
        """Delete all but the `keep` newest vintages of a source (raw files and staged files), and the ones
        held back except the newest."""
        good = self.manifests(source_id)
        held = [m for m in self.manifests(source_id, held=True) if m.held]
        old = good[:-keep] + held[:-1] if keep > 0 else []
        for m in old:
            shutil.rmtree(self.paths.home / m.raw_dir, ignore_errors=True)
            shutil.rmtree(self.vintage_dir(source_id, m.vintage), ignore_errors=True)
        return len(old)
