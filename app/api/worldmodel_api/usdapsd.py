"""USDA's production forecasts (Foreign Agricultural Service, Production, Supply and Distribution), for the
farming regions: this marketing year's forecast of production, area and yield by country and crop, against
last year and the five years before.

PSD Online publishes each commodity group as a zipped CSV (keyless), updated with every monthly WASDE
report. The files are read about once a week and only the rows the regions need are kept, in
<home>/live/regions/usda-psd.json. If the site can't be reached, the same zips saved by hand in
<home>/manual/usda_psd are read instead.

CSV columns: Commodity_Code, Commodity_Description, Country_Code, Country_Name, Market_Year,
Calendar_Year, Month, Attribute_ID, Attribute_Description, Unit_ID, Unit_Description, Value.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from worldmodel_contract import catalogue, local

log = logging.getLogger(__name__)

UA = {"User-Agent": "worldmodel (personal research tool)"}
BASE = "https://apps.fas.usda.gov/psdonline/downloads/"
FILES = ("psd_grains_pulses_csv.zip", "psd_oilseeds_csv.zip", "psd_cotton_csv.zip", "psd_sugar_csv.zip",
         "psd_coffee_csv.zip", "psd_dairy_csv.zip", "psd_livestock_csv.zip")
REFRESH_SECONDS = 7 * 86400
YEARS_KEPT = 8
ATTRS = {"Production": "production", "Area Harvested": "area", "Yield": "yield"}
# crop or sector of the farming regions -> PSD commodity names (where a crop has several, the country's biggest wins,
# unless the region names its own in REGION_COMMODITY)
CROPS: dict[str, tuple[str, ...]] = {
    "wheat": ("Wheat",), "maize": ("Corn",), "rice": ("Rice, Milled",), "soybeans": ("Oilseed, Soybean",),
    "cotton": ("Cotton",), "sugar": ("Sugar, Centrifugal",), "coffee": ("Coffee, Green",), "palm_oil": ("Oil, Palm",),
    "veg_oils": ("Oilseed, Rapeseed", "Oilseed, Sunflowerseed", "Oilseed, Peanut", "Oil, Olive"),
    "barley_feed": ("Barley",), "dairy": ("Dairy, Milk, Fluid",), "beef": ("Meat, Beef and Veal",),
    "pork": ("Meat, Swine",),
}
COMMODITIES = {c for v in CROPS.values() for c in v}
# Regions whose oil crop is not their country's biggest one.
REGION_COMMODITY: dict[str, dict[str, str]] = {
    "andalusia": {"veg_oils": "Oil, Olive"}, "tunisia_north": {"veg_oils": "Oil, Olive"},
    "cordoba_ar": {"veg_oils": "Oilseed, Peanut"}, "georgia_coastal": {"veg_oils": "Oilseed, Peanut"},
    "senegal_groundnut": {"veg_oils": "Oilseed, Peanut"}, "gujarat": {"veg_oils": "Oilseed, Peanut"},
    "malawi_central": {"veg_oils": "Oilseed, Peanut"},
}
# The world line for oil crops adds up these oilseeds (all in tonnes of seed; olive oil is oil, so it is left out).
WORLD_OILSEEDS = ("Oilseed, Rapeseed", "Oilseed, Sunflowerseed", "Oilseed, Peanut")
# PSD reports the EU as one; these countries' regions are set against the EU figure.
EU = {"AUT", "BEL", "BGR", "HRV", "CYP", "CZE", "DNK", "EST", "FIN", "FRA", "DEU", "GRC", "HUN", "IRL", "ITA", "LVA",
      "LTU", "LUX", "MLT", "NLD", "POL", "PRT", "ROU", "SVK", "SVN", "ESP", "SWE"}
NAMES = {  # PSD country names that differ from the app's
    "European Union": "EU", "Burma": "MMR", "Korea, South": "KOR", "Korea, North": "PRK", "Russia": "RUS",
    "Turkey": "TUR", "Turkiye": "TUR", "Vietnam": "VNM", "Iran": "IRN", "Cote d'Ivoire": "CIV", "Bolivia": "BOL",
    "Tanzania": "TZA", "Taiwan": "TWN", "Laos": "LAO", "Syria": "SYR", "Venezuela": "VEN", "Moldova": "MDA",
    "Congo (Kinshasa)": "COD", "Congo (Brazzaville)": "COG", "United States": "USA", "United Kingdom": "GBR",
}


def _file() -> Path:
    d = local.home() / "live" / "regions"
    d.mkdir(parents=True, exist_ok=True)
    return d / "usda-psd.json"


def _read() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    f = _file()
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(f)


def _iso3_by_name() -> dict[str, str]:
    out = {}
    try:
        for eid, e in catalogue.entities().items():
            if len(eid) == 3 and eid.isupper():
                for n in (e.name, e.short_name):
                    if n:
                        out[n.lower()] = eid
    except Exception:  # noqa: BLE001
        pass
    return out


def read_zip(raw: bytes, keep: dict | None = None, by_name: dict | None = None) -> dict:
    """Rows of one PSD zip -> {commodity: {iso3 or "EU" or "WLD": {year: {production, area, yield, unit_*}}}},
    plus the release month. Only the commodities and attributes the regions need are kept."""
    keep = keep if keep is not None else {}
    by_name = by_name if by_name is not None else _iso3_by_name()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for name in z.namelist():
            if not name.lower().endswith(".csv"):
                continue
            with z.open(name) as fh:
                for r in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig", errors="replace")):
                    com = (r.get("Commodity_Description") or "").strip()
                    attr = ATTRS.get((r.get("Attribute_Description") or "").strip())
                    if com not in COMMODITIES or not attr:
                        continue
                    cname = (r.get("Country_Name") or "").strip()
                    iso = NAMES.get(cname) or by_name.get(cname.lower())
                    if not iso:
                        continue
                    try:
                        yr, v = int(r["Market_Year"]), float(r["Value"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    cell = keep.setdefault("data", {}).setdefault(com, {}).setdefault(iso, {}).setdefault(str(yr), {})
                    cell[attr] = v
                    cell[f"unit_{attr}"] = (r.get("Unit_Description") or "").strip()
                    try:
                        rel = f"{int(r['Calendar_Year'])}-{int(r['Month']):02d}"
                        if attr == "production" and rel > keep.get("release", ""):
                            keep["release"] = rel
                    except (KeyError, TypeError, ValueError):
                        pass
    return keep


def _trim(keep: dict) -> dict:
    """Only the last YEARS_KEPT marketing years, and a world total per commodity and year."""
    data = keep.get("data") or {}
    for com, by in data.items():
        newest = max((int(y) for c in by.values() for y in c), default=0)
        years = set(range(newest - YEARS_KEPT + 1, newest + 1))
        for iso in list(by):
            by[iso] = {y: v for y, v in by[iso].items() if int(y) in years}
            if not by[iso]:  # only old years (e.g. EU members before the EU figure): dropped, so the EU figure is used
                del by[iso]
        world: dict[str, dict] = {}
        for iso, ys in by.items():
            if iso == "WLD":
                continue
            for y, v in ys.items():
                w = world.setdefault(y, {"production": 0.0})
                if v.get("production") is not None:
                    w["production"] += v["production"]
                    w["unit_production"] = v.get("unit_production", "")
        by["WLD"] = world
    return keep


def refresh(get=None, force: bool = False) -> dict:
    """Reads the PSD zips about once a week (or the saved ones in manual/usda_psd)."""
    data = _read()
    if not force and data.get("tried") and time.time() - datetime.fromisoformat(data["tried"]).timestamp() < REFRESH_SECONDS:
        return data
    keep: dict = {}
    by_name = _iso3_by_name()
    errors = []
    folder = local.home() / "manual" / "usda_psd"
    saved = {p.name: p for p in folder.glob("psd_*csv*.zip")} if folder.is_dir() else {}
    if get is None:
        import httpx

        client = httpx.Client(timeout=180, headers=UA, follow_redirects=True)
        get = client.get
    for fn in FILES:
        raw = None
        try:
            r = get(BASE + fn)
            if getattr(r, "status_code", 0) == 200 and r.content[:2] == b"PK":
                raw = r.content
            else:
                errors.append(f"{fn}: USDA answered {getattr(r, 'status_code', '?')}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{fn}: {str(exc)[:80]}")
        if raw is None and fn in saved:
            raw = saved[fn].read_bytes()
        if raw:
            try:
                read_zip(raw, keep, by_name)
            except zipfile.BadZipFile:
                errors.append(f"{fn}: not a zip")
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if keep.get("data"):
        data = {**_trim(keep), "fetched": now, "tried": now, "error": "; ".join(errors) or None}
    else:
        data = {**data, "tried": now, "error": ("; ".join(errors) or "nothing read")
                + ". Save the PSD Online CSV zips into var\\manual\\usda_psd to use them instead."}
    _write(data)
    return data


def _pct(a, b):
    return round((b / a - 1) * 100, 1) if a and b is not None else None


def _one(com: str, iso3: str, data: dict, crop: str) -> dict | None:
    by = (data.get("data") or {}).get(com) or {}
    where = "EU" if iso3 in EU and "EU" in by and not by.get(iso3) else iso3
    ys = by.get(where)
    if not ys:
        return None
    years = sorted(int(y) for y, v in ys.items() if v.get("production") is not None)
    if not years:
        return None
    y = years[-1]
    now = ys[str(y)]
    last = ys.get(str(y - 1), {}).get("production")
    five = [ys[str(k)]["production"] for k in range(y - 5, y) if str(k) in ys and ys[str(k)].get("production") is not None]
    avg5 = sum(five) / len(five) if len(five) >= 3 else None
    return {"crop": crop, "commodity": com, "where": where, "year": y, "production": now.get("production"),
            "unit": now.get("unit_production", ""), "area": now.get("area"), "area_unit": now.get("unit_area", ""),
            "yield": now.get("yield"), "yield_unit": now.get("unit_yield", ""),
            "vs_last_pct": _pct(last, now.get("production")), "vs_5yr_pct": _pct(avg5, now.get("production")),
            "yield_vs_last_pct": _pct(ys.get(str(y - 1), {}).get("yield"), now.get("yield")),
            "history": [{"year": k, "production": ys[str(k)].get("production")} for k in years[-YEARS_KEPT:]],
            "release": data.get("release")}


def forecast(crop: str, iso3: str, data: dict | None = None, region: str | None = None) -> dict | None:
    """This marketing year's USDA production forecast for a crop in a country (the EU for EU members):
    production, area, yield, and production against last year and the five years before. Where a crop has
    several PSD commodities (oil crops), the region's own one if it names one, else the country's biggest."""
    data = data if data is not None else _read()
    own = REGION_COMMODITY.get(region or "", {}).get(crop)
    if own:
        got = _one(own, iso3, data, crop)
        if got:
            return got
    found = [f for com in CROPS.get(crop, ()) if (f := _one(com, iso3, data, crop))]
    if not found:
        return None
    return max(found, key=lambda f: f["production"] or 0) if len(found) > 1 and len({f["unit"] for f in found}) == 1 else found[0]


def for_region(iso3: str, crops: list[str], data: dict | None = None, region: str | None = None) -> list[dict]:
    data = data if data is not None else _read()
    return [f for c in crops if (f := forecast(c, iso3, data, region))]


def world(crop: str, data: dict | None = None) -> dict | None:
    """The world figure for a crop; for oil crops, rapeseed, sunflower seed and peanuts added together."""
    data = data if data is not None else _read()
    if crop != "veg_oils":
        return forecast(crop, "WLD", data)
    parts = [f for com in WORLD_OILSEEDS if (f := _one(com, "WLD", data, crop))]
    if not parts:
        return None
    y = max(p["year"] for p in parts)
    parts = [p for p in parts if p["year"] == y]
    hist: dict[int, float] = {}
    for p in parts:
        for h in p["history"]:
            if h["production"] is not None:
                hist[h["year"]] = hist.get(h["year"], 0.0) + h["production"]
    now = hist.get(y)
    five = [hist[k] for k in range(y - 5, y) if k in hist]
    return {"crop": crop, "commodity": "Oilseeds (rapeseed, sunflower seed, peanuts)", "where": "WLD", "year": y,
            "production": now, "unit": parts[0]["unit"], "area": None, "area_unit": "", "yield": None, "yield_unit": "",
            "vs_last_pct": _pct(hist.get(y - 1), now), "vs_5yr_pct": _pct(sum(five) / len(five) if len(five) >= 3 else None, now),
            "yield_vs_last_pct": None, "history": [{"year": k, "production": v} for k, v in sorted(hist.items())],
            "release": data.get("release")}


def state() -> dict:
    d = _read()
    return {k: d.get(k) for k in ("fetched", "tried", "error", "release")}
