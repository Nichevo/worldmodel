"""Long-term price forecasts beside the farming regions, and what the season says about them.

Two free forecasts:

* World Bank Commodity Markets Outlook (twice a year): yearly averages for this year and next, typed
  into contract catalogues/price_outlook.yaml, or a newer table dropped as a CSV (price_id,year,value)
  in <home>/manual/price_outlook.
* OECD-FAO Agricultural Outlook (once a year, July): world prices ten years ahead, nominal and after
  inflation, read from the OECD's data API (SDMX, keyless) about once a month and kept in
  <home>/live/regions/oecd-fao-outlook.json. If the API can't be read, a CSV saved from OECD Data
  Explorer ("Agricultural Outlook", with labels) in <home>/manual/oecd_fao_outlook is read instead.

Forecasts like these assume normal harvests. `relate` sets each crop's forecast against how its
growing regions look from space now: several regions browner than usual point to a price above the
forecast, several greener to one below; it never says by how much.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import re
from datetime import UTC, date, datetime
from pathlib import Path

from worldmodel_contract import catalogue, local

log = logging.getLogger(__name__)

UA = {"User-Agent": "worldmodel (personal research tool)"}
REFRESH_DAYS = 30
OECD_FROM = 2010      # history kept from the OECD table, for drawing its own lines
CSV_ACCEPT = "application/vnd.sdmx.data+csv; labels=both"


def _cfg() -> dict:
    return catalogue._yaml("price_outlook.yaml")


def _live() -> Path:
    d = local.home() / "live" / "regions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _file() -> Path:
    return _live() / "oecd-fao-outlook.json"


def _manual(name: str) -> Path:
    return local.home() / "manual" / name


def _read(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ----------------------------------------------------------------------------- World Bank (typed in)
def world_bank() -> dict[str, dict]:
    """price id -> {edition, url, actual_to, points [[year, value, is_forecast]]}."""
    cfg = _cfg()["world_bank"]
    eds = cfg["editions"]
    out: dict[str, dict] = {}
    for pid, row in (cfg.get("prices") or {}).items():
        ed = eds.get(row["edition"], {})
        to = int(ed.get("actual_to", 0))
        out[f"price_{pid}"] = {"edition": ed.get("name", row["edition"]), "published": str(ed.get("published", "")), "url": ed.get("url"),
                               "actual_to": to, "points": [[int(y), float(v), int(y) > to] for y, v in sorted(row["years"].items())]}
    # a newer table dropped by hand wins, row by row
    folder = _manual("price_outlook")
    for f in sorted(folder.glob("*.csv"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []:
        try:
            rows = list(csv.DictReader(io.StringIO(f.read_text(encoding="utf-8-sig"))))
        except (OSError, UnicodeError) as exc:
            log.warning("priceoutlook: %s: %s", f.name, exc)
            continue
        got: dict[str, dict[int, float]] = {}
        for r in rows:
            try:
                pid = (r.get("price_id") or "").strip()
                pid = pid if pid.startswith("price_") else f"price_{pid}"
                got.setdefault(pid, {})[int(r["year"])] = float(r["value"])
            except (KeyError, TypeError, ValueError):
                continue
        made = datetime.fromtimestamp(f.stat().st_mtime, UTC).date()
        for pid, years in got.items():
            to = made.year - 1
            out[pid] = {"edition": f.stem, "published": made.isoformat(), "url": None, "actual_to": to,
                        "points": [[y, v, y > to] for y, v in sorted(years.items())]}
    return out


# ----------------------------------------------------------------------------- OECD-FAO (data API)
def _get(url: str, headers: dict | None = None, timeout: float = 120):
    import httpx

    with httpx.Client(timeout=timeout, headers={**UA, **(headers or {})}, follow_redirects=True) as c:
        return c.get(url)


def newest_flow(listing: str, today: date | None = None) -> str | None:
    """The newest DSD_AGR@DF_OUTLOOK_<from>_<to> named in a dataflow listing (XML or JSON text)."""
    today = today or date.today()  # noqa: DTZ011 - the local day
    found = {(int(a), int(b)) for a, b in re.findall(r"DF_OUTLOOK_(\d{4})_(\d{4})", listing or "") if int(a) <= today.year}
    return f"DF_OUTLOOK_{max(found)[0]}_{max(found)[1]}" if found else None


def _cells(row: dict, *names: str) -> list[str]:
    """Every value under any of these column names, in a CSV that may carry codes, labels, both
    ("REF_AREA" and "Reference area") or "CODE: label" in one column."""
    want = {n.lower() for n in names}
    out = []
    for k, v in row.items():
        if k and (k.strip().lower() in want or k.split(":")[0].strip().lower() in want) and v:
            out.append(v.strip())
    return out


def _parts(vals: list[str]) -> list[str]:
    """'WLD: World' -> ['WLD', 'World']."""
    out = []
    for v in vals:
        out += [x.strip() for x in v.split(":", 1)] if ":" in v else [v]
    return out


WORLD = {"wld", "w", "world", "w0", "w1"}


def read_oecd_csv(text: str) -> dict:
    """World prices from an OECD-FAO Outlook CSV (SDMX CSV with labels, or Data Explorer's download):
    {id: {name, unit, factor, points [[year, nominal]], real [[year, real]]}}, in the price's own unit."""
    rules = [(re.compile(c["match"], re.IGNORECASE), c) for c in _cfg()["oecd_fao"]["commodities"]]
    rd = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    out: dict[str, dict] = {}
    for row in rd:
        if not any(x.lower() in WORLD for x in _parts(_cells(row, "REF_AREA", "Reference area", "Country", "LOCATION"))):
            continue
        measure = _parts(_cells(row, "MEASURE", "Measure", "Variable"))
        words = " ".join(measure).lower()
        codes = {x.upper() for x in measure}
        if "price" not in words and not codes & {"XP", "XPR"}:
            continue
        real = "real" in words or "XPR" in codes
        names = [x for x in _parts(_cells(row, "COMMODITY", "Commodity")) if not re.match(r"^CPC_", x)]
        commodity = names[-1] if names else ""
        rule = next((c for rx, c in rules if rx.search(commodity)), None)
        if rule is None:
            continue
        try:
            year = int((_cells(row, "TIME_PERIOD", "Time period", "TIME", "Year") or [""])[0][:4])
            value = float((_cells(row, "OBS_VALUE", "Observation value", "Value") or [""])[0])
        except ValueError:
            continue
        if year < OECD_FROM or math.isnan(value):
            continue
        s = out.setdefault(rule["id"], {"name": rule.get("name"), "unit": rule.get("unit"), "commodity": commodity, "points": {}, "real": {}})
        (s["real"] if real else s["points"])[year] = round(value * float(rule.get("factor", 1)), 4)
    for s in out.values():
        s["points"] = [[y, v] for y, v in sorted(s["points"].items())]
        s["real"] = [[y, v] for y, v in sorted(s["real"].items())]
    return {k: v for k, v in out.items() if v["points"]}


def refresh(get=None, today: date | None = None, force: bool = False) -> dict:
    """Read the OECD-FAO world prices about once a month (the Outlook comes out each July)."""
    get = get or _get
    today = today or date.today()  # noqa: DTZ011 - the local day
    f = _file()
    data = _read(f, {})
    manual = sorted(_manual("oecd_fao_outlook").glob("*.csv"), key=lambda p: p.stat().st_mtime) if _manual("oecd_fao_outlook").is_dir() else []
    if manual and manual[-1].stat().st_mtime > float(data.get("manual_mtime") or 0):
        series = read_oecd_csv(manual[-1].read_text(encoding="utf-8-sig", errors="replace"))
        if series:
            m = re.search(r"(20\d\d)\D{0,3}(20\d\d)", manual[-1].stem)
            data = {"edition": f"OECD-FAO Agricultural Outlook {m.group(1)}-{m.group(2)}" if m else manual[-1].stem,
                    "from_year": int(m.group(1)) if m else None, "series": series, "fetched": datetime.now(UTC).isoformat(timespec="seconds"),
                    "how": f"saved file {manual[-1].name}", "manual_mtime": manual[-1].stat().st_mtime}
            _write(f, data)
            return data
    last = data.get("tried") or data.get("fetched")
    if not force and last and (today - date.fromisoformat(last[:10])).days < REFRESH_DAYS:
        return data
    cfg = _cfg()["oecd_fao"]
    data["tried"] = today.isoformat()
    try:
        r = get(f"{cfg['api']}/dataflow/{cfg['agency']}")
        flow = newest_flow(getattr(r, "text", "") if getattr(r, "status_code", 0) == 200 else "", today)
        tries = [flow] if flow else [f"DF_OUTLOOK_{y}_{y + 9}" for y in (today.year, today.year - 1, today.year - 2)]
        got, used, last_err = None, None, ""
        for fl in tries:
            for key in ("WLD.A...", "WLD.A..", "WLD...."):
                url = f"{cfg['api']}/data/{cfg['agency']},DSD_AGR@{fl},/{key}?startPeriod={OECD_FROM}&dimensionAtObservation=AllDimensions"
                r = get(url, headers={"Accept": CSV_ACCEPT})
                code = getattr(r, "status_code", 0)
                if code == 200:
                    series = read_oecd_csv(r.text)
                    if series:
                        got, used = series, fl
                        break
                    last_err = "the table came back without world prices"
                else:
                    last_err = f"the OECD answered {code}"
            if got:
                break
        if not got:
            raise RuntimeError(last_err or "no Outlook table found")
        a, b = used.split("_")[-2:]
        data = {"edition": f"OECD-FAO Agricultural Outlook {a}-{b}", "from_year": int(a), "series": got,
                "fetched": datetime.now(UTC).isoformat(timespec="seconds"), "tried": data["tried"], "how": "OECD data API", "manual_mtime": data.get("manual_mtime")}
    except Exception as exc:  # noqa: BLE001 - keep what we had, say why
        log.warning("priceoutlook: OECD-FAO: %s", exc)
        data["error"] = (f"{exc}. Save the Outlook's world prices from OECD Data Explorer as CSV into "
                         "var\\manual\\oecd_fao_outlook to use them instead.")[:400]
    _write(f, data)
    return data


def _write(p: Path, data) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(p)


# ----------------------------------------------------------------------------- together
def _pct(a: float | None, b: float | None) -> float | None:
    return round((b / a - 1) * 100, 1) if a and b is not None else None


def outlook() -> dict:
    """Every forecast by price id, with the change each one expects, and the crop -> prices map."""
    wb = world_bank()
    oe = _read(_file(), {})
    first = oe.get("from_year")
    series: dict[str, dict] = {}
    for pid, w in wb.items():
        acts = [p for p in w["points"] if not p[2]]
        fc = [p for p in w["points"] if p[2]]
        base = acts[-1] if acts else None
        w["change_pct"] = _pct(base[1], fc[-1][1]) if base and fc else None
        w["from_year"], w["to_year"] = (base[0] if base else None), (fc[-1][0] if fc else None)
        series.setdefault(pid, {})["wb"] = w
    for pid, s in (oe.get("series") or {}).items():
        base_year = (first - 1) if first else None
        nom = {y: v for y, v in s["points"]}
        real = {y: v for y, v in s.get("real") or []}
        last = max(nom) if nom else None
        o = {"edition": oe.get("edition"), "points": s["points"], "real": s.get("real") or [], "from_year": first, "base_year": base_year,
             "to_year": last, "change_pct": _pct(nom.get(base_year), nom.get(last)) if base_year and last else None,
             "real_per_year": None}
        if base_year and last and real.get(base_year) and real.get(last) and last > base_year:
            o["real_per_year"] = round(((real[last] / real[base_year]) ** (1 / (last - base_year)) - 1) * 100, 1)
        series.setdefault(pid, {})["oecd"] = o
        if s.get("name"):
            series[pid].update({"name": s["name"], "unit": s.get("unit")})
    cfg = _cfg()
    return {"series": series, "crops": cfg["crops"],
            "oecd": {k: oe.get(k) for k in ("edition", "fetched", "tried", "error", "how")},
            "sources": [{"name": "World Bank Commodity Markets Outlook", "url": cfg["world_bank"]["url"]},
                        {"name": "OECD-FAO Agricultural Outlook", "url": cfg["oecd_fao"]["url"]}]}


def _say_change(pct: float | None) -> str:
    if pct is None:
        return ""
    if abs(pct) < 1:
        return "about flat"
    return f"{'up' if pct > 0 else 'down'} {abs(pct):.0f}%"


def forecast_words(o: dict, pid: str) -> str:
    """'World Bank (CMO October 2026): up 45% from 2025 to 2027. OECD-FAO (2026-2035): down 0.8% a year after inflation.'"""
    s = o["series"].get(pid) or {}
    parts = []
    w = s.get("wb")
    if w and w.get("change_pct") is not None:
        parts.append(f"World Bank ({w['edition']}): {_say_change(w['change_pct'])} from {w['from_year']} to {w['to_year']}")
    e = s.get("oecd")
    if e and (e.get("real_per_year") is not None or e.get("change_pct") is not None):
        bit = f"{e['edition'].replace('Agricultural Outlook ', '')}: "
        if e.get("real_per_year") is not None:
            r = e["real_per_year"]
            bit += "about flat after inflation" if abs(r) < 0.3 else f"{'up' if r > 0 else 'down'} {abs(r):.1f}% a year after inflation"
            bit += f" to {e['to_year']}"
            if e.get("change_pct") is not None:
                bit += f" ({_say_change(e['change_pct'])} before inflation)"
        else:
            bit += f"{_say_change(e['change_pct'])} by {e['to_year']}"
        parts.append(bit)
    return ". ".join(parts) + ("." if parts else "")


def lean(browner: int, greener: int, judged: int) -> str:
    """Which way the season leans against a forecast that assumes normal harvests."""
    if judged < 2:
        return "unknown"
    need = max(2, math.ceil(judged / 3))
    if browner >= need and browner > greener:
        return "above"
    if greener >= need and greener > browner:
        return "below"
    return "none"


def relate(crop: dict, o: dict) -> dict:
    """One crop row of the world summary set against its price forecasts."""
    pids = [p for p in (o["crops"].get(crop["crop"]) or []) if p in o["series"]]
    judged = crop.get("browner", 0) + crop.get("greener", 0) + crop.get("usual", 0)
    way = lean(crop.get("browner", 0), crop.get("greener", 0), judged)
    name = crop.get("name", crop["crop"]).lower()
    fc = forecast_words(o, pids[0]) if pids else ""
    if way == "above":
        note = (f"{crop['browner']} of {judged} {name} regions look browner than usual. Forecasts assume normal harvests, so if this lasts to "
                "harvest the price is more likely to come in above the forecast than below it.")
    elif way == "below":
        note = (f"{crop['greener']} of {judged} {name} regions look greener than usual. If this lasts to harvest, supply may beat what the "
                "forecasts assume, which points to a price at or below the forecast.")
    elif way == "none":
        note = f"Most {name} regions look usual for the date, so the season gives no reason yet to doubt the forecast."
    else:
        note = f"Too few {name} regions have clear pictures yet to set against the forecast."
    return {"prices": pids, "lean": way, "forecast": fc, "note": note}
