"""Are cargo ships on schedule? For cargo and container ships (AIS types 70-79):

- the ETA and destination each ship sends, kept every time they change (the ETA over time);
- the port calls we see (a ship stopped within 15 km of a port, then moving again), from which a
  ship's usual route (its loop of ports) is learned;
- the bookings in the ports' own arrival lists (Auckland, Tauranga, Port Chalmers (Port Otago), Port Botany,
  Sydney, Newcastle, Port Kembla, Melbourne and Hong Kong, read hourly; Singapore with a free MPA key), every
  change kept;
- the lines' published schedules (Maersk, Hapag-Lloyd, CMA CGM: the DCSA Commercial Schedules
  standard), when a free key is set.

How late a ship is: against the line's schedule where there is one, else the port's booking, else
the ship's own first ETA for the voyage. Within a day either way is on time (the shipping
industry's measure); more than a day behind is late; an ETA or booking pushed back 12 hours or
more is slipping. Everything is kept in <home>/live/ships/schedules.json.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from worldmodel_contract import local
from worldmodel_contract.geo import km

from worldmodel_api.portwords import harbour, place

log = logging.getLogger(__name__)

NZ = ZoneInfo("Pacific/Auckland")
SYDNEY = ZoneInfo("Australia/Sydney")
MELBOURNE = ZoneInfo("Australia/Melbourne")
SINGAPORE = ZoneInfo("Asia/Singapore")
HONG_KONG = ZoneInfo("Asia/Hong_Kong")
DAY = 86400.0
ON_TIME_H = 24.0      # within a day either way is on time
SLIP_H = 12.0         # an ETA or booking pushed back this much is slipping
CALL_GAP = 6 * 3600   # a stop at the same port within this of the last is the same call
SAME_CALL = 10 * DAY  # a port booking moved by up to this is still the same call (see _another_call for a ship back again)
PASSED = 12 * 3600.0  # a booked time this long gone has passed
TELLS = {"tauranga", "melbourne", "hongkong", "singapore"}  # the lists that say when a ship has come in, not only when it is due
FETCH_EVERY = 3600.0  # port lists and carrier schedules, at most this often
CARRIER_EVERY = 12 * 3600.0  # each ship's line schedule asked again after this
CARRIER_PER_ROUND = 30
SEA_DETOUR = 1.15     # a straight line under-counts the way round land
UA = {"User-Agent": "worldmodel (personal research tool)"}

NSW_URL = "https://www.portauthoritynsw.com.au/port-operations/{0}/{0}-daily-vessel-movements"
PORT_LISTS = {
    "auckland": {"name": "Auckland", "country": "New Zealand", "locode": "NZAKL", "lat": -36.843, "lon": 174.781,
                 "url": "https://www.poal.co.nz/operations/schedules/arrivals"},
    "tauranga": {"name": "Tauranga", "country": "New Zealand", "locode": "NZTRG", "lat": -37.646, "lon": 176.181,
                 "url": "https://www.port-tauranga.co.nz/operations/shipping-schedules/"},
    # Port Authority of NSW: one page per port, the same layout (names, no IMO numbers)
    "botany": {"name": "Port Botany", "country": "Australia", "locode": "AUBTB", "lat": -33.972, "lon": 151.221,
               "url": NSW_URL.format("port-botany")},
    "sydney": {"name": "Sydney Harbour", "country": "Australia", "locode": "AUSYD", "lat": -33.855, "lon": 151.195,
               "url": NSW_URL.format("sydney-harbour")},
    "newcastle": {"name": "Newcastle", "country": "Australia", "locode": "AUNTL", "lat": -32.917, "lon": 151.783,
                  "url": NSW_URL.format("newcastle-harbour")},
    "kembla": {"name": "Port Kembla", "country": "Australia", "locode": "AUPKL", "lat": -34.468, "lon": 150.906,
               "url": NSW_URL.format("port-kembla")},
    # Ports Victoria: Port Phillip (Melbourne and Geelong) on one page
    "melbourne": {"name": "Melbourne", "country": "Australia", "locode": "AUMEL", "lat": -37.840, "lon": 144.925,
                  "url": "https://ports.vic.gov.au/marine-operations/ship-movements/"},
    # Port Otago (Port Chalmers and Dunedin): the all-vessels schedule page links a CSV whose name changes;
    # the page is read for the link, then the CSV (IMO numbers, from and to ports, about 3 months ahead)
    "otago": {"name": "Port Chalmers", "country": "New Zealand", "locode": "NZPOE", "lat": -45.815, "lon": 170.623,
              "url": None, "page": "https://www.portotago.co.nz/marine-and-shipping/shipping-schedule/all-vessels"},
    # Hong Kong Marine Department open data (data.gov.hk): ships due to arrive, arrived and departed, XML
    # every 20 minutes; names, call signs and ship types (no IMO numbers in the due list)
    "hongkong": {"name": "Hong Kong", "country": "Hong Kong", "locode": "HKHKG", "lat": 22.300, "lon": 114.150,
                 "url": None, "page": "https://data.gov.hk/en-data/dataset/hk-md-mardep-vessel-arrivals-and-departures"},
    # Singapore: MPA's OCEANS-X APIs, with a free key (SG_OCEANSX_API_KEY); asked, not read as a page
    "singapore": {"name": "Singapore", "country": "Singapore", "locode": "SGSIN", "lat": 1.264, "lon": 103.840,
                  "env": "SG_OCEANSX_API_KEY", "url": None},
}

# MPA's vessel movement APIs. Each address can be changed in .env (SG_DUE_TO_ARRIVE_URL,
# SG_ARRIVALS_URL, SG_DUE_TO_DEPART_URL, SG_DEPARTURES_URL) to the one shown on the API's page in
# OCEANS-X; {date} is filled with yyyy-MM-dd. Six asks an hour against a quota of 10 a minute.
# Departures (actual, yesterday and today) give the time each ship left, for "Left on time" and
# "Time in port"; without them a Singapore call never ends.
SG_BASE = "https://oceans-x.mpa.gov.sg/api/v1/vessel"
SG_ASKS = [("SG_DUE_TO_ARRIVE_URL", SG_BASE + "/duetoarrive/1.0.0/date/{date}", "expected", (0, 1)),
           ("SG_ARRIVALS_URL", SG_BASE + "/arrivals/1.0.0/date/{date}", "in_port", (0,)),
           ("SG_DUE_TO_DEPART_URL", SG_BASE + "/duetodepart/1.0.0/date/{date}", "leaving", (0,)),
           ("SG_DEPARTURES_URL", SG_BASE + "/departures/1.0.0/date/{date}", "departed", (-1, 0))]
GONE_AFTER = 3 * DAY  # a call the port's lists stopped showing this long ago, with no departure seen, has ended

# Which line runs a ship, by its name, for asking that line's schedule and for the reliability table.
LINES = [("MAERSK", "Maersk", "maersk"), ("SEALAND", "Maersk", "maersk"), ("CMA CGM", "CMA CGM", "cmacgm"),
         ("ANL ", "CMA CGM (ANL)", "cmacgm"), ("APL ", "CMA CGM (APL)", "cmacgm"), ("HAPAG", "Hapag-Lloyd", "hlag"),
         ("MSC ", "MSC", None), ("EVER ", "Evergreen", None), ("COSCO", "COSCO", None), ("OOCL", "OOCL", None),
         ("ONE ", "ONE", None), ("HMM ", "HMM", None), ("YM ", "Yang Ming", None), ("KOTA ", "PIL", None),
         ("SWIRE", "Swire", None), ("PACIFIC ", "Pacific Forum Line", None)]

# The lines' DCSA Commercial Schedules APIs. The address can be changed with <NAME>_SCHEDULES_URL
# in .env if a line moves it (the address shown in your developer account wins).
CARRIERS = {
    "maersk": {"name": "Maersk", "env": ["MAERSK_CONSUMER_KEY"], "url": "https://api.maersk.com/dcsa/cs/v1",
               "headers": lambda e: {"Consumer-Key": e["MAERSK_CONSUMER_KEY"]}},
    "hlag": {"name": "Hapag-Lloyd", "env": ["HLAG_CLIENT_ID", "HLAG_CLIENT_SECRET"], "url": "https://api.hlag.com/hlag/external/v1/dcsa/cs/v1",
             "headers": lambda e: {"X-IBM-Client-Id": e["HLAG_CLIENT_ID"], "X-IBM-Client-Secret": e["HLAG_CLIENT_SECRET"]}},
    "cmacgm": {"name": "CMA CGM", "env": ["CMACGM_API_KEY"], "url": "https://apis.cma-cgm.net/operation/commercialschedules/dcsa/v1",
               "headers": lambda e: {"KeyId": e["CMACGM_API_KEY"]}},
}


def is_cargo(kind) -> bool:
    return isinstance(kind, int) and 70 <= kind <= 79


def line_of(name: str | None) -> tuple[str, str | None] | None:
    """(line, carrier id or None) from a ship's name, or None when the name doesn't say."""
    n = f"{(name or '').upper().strip()} "
    for prefix, line, carrier in LINES:
        if n.startswith(prefix):
            return line, carrier
    return None


def _key(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


def eta_ts(text: str | None, now: float) -> float | None:
    """The ETA a ship sends ('27/11 22:00 UTC', no year) as seconds, in the year that puts it
    nearest to now."""
    m = re.match(r"\s*(\d{1,2})/(\d{1,2}) (\d{1,2}):(\d{2})", str(text or ""))
    if not m:
        return None
    day, month, hour, minute = (int(x) for x in m.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and minute < 60):
        return None  # 24:60 and day 0 mean 'not given'
    year = datetime.fromtimestamp(now, timezone.utc).year
    best = None
    for y in (year - 1, year, year + 1):
        try:
            t = datetime(y, month, day, hour, minute, tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        if best is None or abs(t - now) < abs(best - now):
            best = t
    return best


def sea_nm(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Rough distance by sea in nautical miles: the straight line plus 15%."""
    return km(lat1, lon1, lat2, lon2) * SEA_DETOUR / 1.852


# ----------------------------------------------------------------------------- port lists
def _text(cell: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", cell))).strip()


def parse_poal(html: str) -> list[dict]:
    """Port of Auckland's expected arrivals: cells are named by their headers attribute and times
    are <time datetime="...">."""
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = {}
        for name, body in re.findall(r'<td[^>]*headers="view-field-([a-z0-9-]+)-table-column"[^>]*>(.*?)</td>', row, re.S):
            t = re.search(r'datetime="([^"]+)"', body)
            cells[name] = datetime.fromisoformat(t.group(1)).timestamp() if t else _text(body)
        if not cells.get("vessel"):
            continue
        out.append({"name": cells["vessel"], "imo": _imo(cells.get("lloyds-no")),
                    "voyage": cells.get("voyage-ib") or cells.get("voyage-ob") or None,
                    "arrival": _num(cells.get("arrival")), "departs": _num(cells.get("departure")),
                    "prev": cells.get("prev-port") or None, "next": cells.get("next-port") or None, "state": "expected"})
    return out


TAURANGA_TABLES = {"11": "in_port", "2": "expected", "3": "departed"}


def parse_tauranga(html: str) -> list[dict]:
    """Port of Tauranga's shipping schedules: tables 'In Port' (11), 'Expected Arrivals' (2) and
    'Departed Vessels' (3), times in New Zealand time as 27/11/2026 15:30."""
    out = []
    for tid, body in re.findall(r'<table[^>]*id=["\']pot-data-table-(\d+)["\'][^>]*>(.*?)</table>', html, re.S):
        state = TAURANGA_TABLES.get(tid)
        if not state:
            continue
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
            c = [_text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            if len(c) < 9 or not c[0]:
                continue
            out.append({"name": c[0], "imo": _imo(c[1]), "voyage": None, "arrival": _nz_time(c[2]), "departs": _nz_time(c[3]),
                        "cargo": None if c[6] in ("", "-") else c[6], "prev": c[7] or None, "next": c[8] or None, "state": state})
    return out


def _near_year(day: int, month: int, hour: int, minute: int, tz, now: float) -> float | None:
    """A local date and time given without a year, in the year that puts it nearest to now."""
    year, best = datetime.fromtimestamp(now, tz).year, None
    for y in (year - 1, year, year + 1):
        try:
            t = datetime(y, month, day, hour, minute, tzinfo=tz).timestamp()
        except ValueError:
            continue
        if best is None or abs(t - now) < abs(best - now):
            best = t
    return best


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_nsw(html: str, now: float | None = None) -> list[dict]:
    """A Port Authority of NSW 'daily vessel movements' page: one row per arrival, departure or
    shift, times in Sydney time as 'Fri 27 Nov<br>08:00' with no year. Rows of one ship are joined
    into one booking: arriving (expected), or in port with its departure time."""
    now = now or time.time()
    ships: dict[str, dict] = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        cells = {name: body for name, body in re.findall(r'<td[^>]*headers="view-([a-z-]+)-table-column"[^>]*>(.*?)</td>', row, re.S)}
        name = _text(cells.get("vessel-name", ""))
        m = re.search(r"(\d{1,2})\s+([A-Za-z]{3})\D+?(\d{1,2}):(\d{2})", _text(cells.get("time", "").replace("<br>", " ")))
        if not name or not m or m.group(2).lower() not in MONTHS:
            continue
        t = _near_year(int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3)), int(m.group(4)), SYDNEY, now)
        kind, in_port = _text(cells.get("movement-type", "")).lower(), _text(cells.get("in-port", "")).lower() == "yes"
        s = ships.setdefault(_key(name), {"name": name, "cargo": None, "moves": []})
        s["cargo"] = s["cargo"] or _text(cells.get("vessel-type", "")) or None
        if kind.startswith("arr"):
            s["moves"].append({"kind": "arr", "at": t, "place": _text(cells.get("origin", ""))})
        elif kind.startswith("dep"):
            s["moves"].append({"kind": "dep", "at": t, "place": _text(cells.get("destination", "")), "in_port": in_port})
    # ships already in port with no arrival row left are skipped: no time to keep
    return [{**c, "cargo": s["cargo"]} for s in ships.values() for c in _calls_of(s["name"], s["moves"])]


def _calls_of(name: str, moves: list[dict]) -> list[dict]:
    """One ship's arrivals and departures in a port's list as its calls there: a ship that comes back while the list
    still has its last visit gets a call for each. A move is {kind arr or dep, at, place}, with done where it has
    happened, and in_port on a departure where the list says the ship is in."""
    calls: list[dict] = []
    for m in sorted((m for m in moves if m["at"]), key=lambda m: (m["at"], m["kind"] == "dep")):
        last = calls[-1] if calls else None
        if m["kind"] == "arr" and last and m["at"] - last["arrival"] < CALL_GAP:  # listed twice: as in port, and under arrivals
            last["prev"] = last["prev"] or m["place"] or None
            if m.get("done"):
                last["arrival"], last["state"] = m["at"], "in_port"
        elif m["kind"] == "arr":
            calls.append({"name": name, "imo": None, "voyage": None, "arrival": m["at"], "departs": None, "cargo": None,
                          "prev": m["place"] or None, "next": None, "state": "in_port" if m.get("done") else "expected"})
        elif last and (last["state"] != "departed" or m.get("done")):
            last["departs"], last["next"] = m["at"], m["place"] or last["next"]
            if m.get("done"):
                last["state"] = "departed"
            elif m.get("in_port"):
                last["state"] = "in_port"
    return calls


def _vic_time(text: str) -> float | None:
    for fmt in ("%b %d %Y %I:%M%p", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(text.strip(), fmt).replace(tzinfo=MELBOURNE).timestamp()
        except ValueError:
            continue
    return None


VIC_TABLES = {"Expected Arrivals": "expected", "Actual Arrivals": "arrived", "Expected Departures": "leaving",
              "Actual Departures": "departed", "In Port": "in_port"}


def parse_vic(html: str) -> list[dict]:
    """Ports Victoria's ship movements: tables of expected and actual arrivals and departures, and
    ships in port, each under its own heading, in Melbourne time. Names carry a pilot code such as
    '(BM)', which is dropped."""
    ships: dict[str, dict] = {}
    for part in re.split(r'(?=<!-- In Port -->|<h3>)', html):
        head = re.match(r"(?:<h3>([^<]+)</h3>|<!-- (In Port) -->)", part)
        table = VIC_TABLES.get((head.group(1) or head.group(2)).strip()) if head else None
        if not table:
            continue
        body = re.search(r"<tbody>(.*?)</tbody>", part, re.S)
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", body.group(1) if body else "", re.S):
            c = [_text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            if len(c) < 5 or not c[0]:
                continue
            name = re.sub(r"\s*\([A-Z]{1,3}\)$", "", c[0])
            moves = ships.setdefault(_key(name), {"name": name, "moves": []})["moves"]
            if table == "in_port":
                moves += [{"kind": "arr", "at": _vic_time(c[2]), "place": "", "done": True}, {"kind": "dep", "at": _vic_time(c[3]), "place": c[4], "in_port": True}]
            elif table in ("expected", "arrived"):
                moves.append({"kind": "arr", "at": _vic_time(c[1]), "place": c[2], "done": table == "arrived"})
            else:
                moves.append({"kind": "dep", "at": _vic_time(c[1]), "place": c[3], "done": table == "departed"})
    return [c for s in ships.values() for c in _calls_of(s["name"], s["moves"])]


def _sg_time(v) -> float | None:
    """A Singapore time: ISO text with or without a zone (none means Singapore time), or epoch ms."""
    if isinstance(v, (int, float)):
        return v / 1000 if v > 1e11 else float(v)
    if not isinstance(v, str) or not v.strip():
        return None
    try:
        t = datetime.fromisoformat(v.strip().replace("Z", "+00:00").replace(" ", "T", 1))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=SINGAPORE)).timestamp()


def _find(d: dict, *words: str):
    """The first value whose key holds all of the words, ignoring case (the APIs' field names vary:
    duetoArriveTime, dueToArriveTime, arrivedTime ...)."""
    for k, v in d.items():
        low = k.lower()
        if all(w in low for w in words) and v not in (None, ""):
            return v
    return None


def parse_sg(body, state: str) -> list[dict]:
    """One answer of MPA's due to arrive, arrivals or due to depart API: a list of records each with
    vesselParticulars (vesselName, imoNumber, callSign, flag), a time and where from or to."""
    recs = body
    if isinstance(body, dict):
        recs = next((v for v in body.values() if isinstance(v, list)), [])
    out = []
    for r in recs if isinstance(recs, list) else []:
        if not isinstance(r, dict):
            continue
        vp = r.get("vesselParticulars") or r.get("vessel") or {}
        if isinstance(vp, list):
            vp = vp[0] if vp else {}
        name = (vp.get("vesselName") or r.get("vesselName") or "").strip()
        if not name:
            continue
        t = _sg_time(_find(r, "time"))
        row = {"name": name, "imo": _imo(vp.get("imoNumber") or r.get("imoNumber")), "voyage": None, "arrival": None,
               "departs": None, "cargo": None, "prev": None, "next": None, "state": state}
        # locationTo on arrivals is a berth or anchorage in Singapore, not the next port: not kept
        place = _find(r, "last", "port") or _find(r, "location", "from")
        if state in ("leaving", "departed"):
            dest = _find(r, "next", "port") or _find(r, "location", "to")
            row.update(departs=t, next=dest or None, state="in_port" if state == "leaving" else "departed")
        else:
            row.update(arrival=t, prev=place or None)
        out.append(row)
    return out


def merge_sg(parts: list[list[dict]]) -> list[dict]:
    """Due to arrive, arrived, due to depart and departed joined into one booking per ship. A
    departure (due or done) with no arrival in today's lists is kept with no arrival: record_bookings
    then fills it into the call the ship arrived for on an earlier day."""
    ships: dict[str, dict] = {}
    for rows in parts:
        for r in rows:
            k = str(r["imo"] or _key(r["name"]))
            if k not in ships:
                ships[k] = dict(r)
                continue
            s = ships[k]
            for k in ("arrival", "departs", "prev", "next"):
                if r[k] and not (k == "arrival" and s["state"] in ("in_port", "departed") and s["arrival"]):
                    s[k] = r[k]
            if r["state"] == "departed" or (r["state"] == "in_port" and s["state"] != "departed"):
                s["state"] = r["state"]
    return [s for s in ships.values() if s["arrival"] or (s["departs"] and s["state"] in ("in_port", "departed"))]


OTAGO_SKIP = {"FISH", "CRUISE"}  # fishing boats and cruise ships: not cargo
OTAGO_TRADE = {"LOGS": "Logs", "OIL": "Fuel", "GEN": "General cargo", "NONFI": None, "TTZ": None}


def _otago_time(day: str, hm: str) -> float | None:
    for fmt in ("%d %b %y %H:%M", "%d %b %Y %H:%M"):
        try:
            return datetime.strptime(f"{day.strip()} {hm.strip()}", fmt).replace(tzinfo=NZ).timestamp()
        except ValueError:
            continue
    return None


def otago_csv_link(html: str) -> str | None:
    """The CSV link on Port Otago's schedule page (its file name changes with each update)."""
    m = re.search(r'href="([^"]+\.csv)"', html, re.I)
    if not m:
        return None
    link = unescape(m.group(1))
    return link if link.startswith("http") else "https://www.portotago.co.nz" + ("" if link.startswith("/") else "/") + link


def parse_otago(text: str) -> list[dict]:
    """Port Otago's all-vessels CSV: one row per arrival, departure or shift, in New Zealand time
    ('28 Nov 26', '21:00'), joined into one booking per ship and voyage. Fishing boats and cruise
    ships are left out; 'Sea' as a from or to port means none."""
    import csv
    import io

    ships: dict[str, dict] = {}
    for r in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        r = {(k or "").strip().lstrip("\ufeff"): (v or "").strip() for k, v in r.items()}
        name, trade = r.get("Vessel"), r.get("Trade", "").upper()
        if not name or trade in OTAGO_SKIP:
            continue
        t = _otago_time(r.get("Date", ""), r.get("Time", ""))
        move = r.get("Move", "").lower()
        if t is None or move.startswith("shift"):
            continue
        imo = _imo(r.get("IMO_No"))
        key = f"{imo or _key(name)}|{r.get('Voyage') or ''}"
        s = ships.get(key)
        if s and move.startswith("arr") and s["arrival"] and abs(t - s["arrival"]) > SAME_CALL:
            key += f"|{int(t)}"  # the same ship and voyage back again later: its own call
            s = None
        if s is None:
            berth = r.get("Berth", "")
            cargo = OTAGO_TRADE.get(trade, "Containers" if berth.upper() in ("C/T", "M/P") or trade.startswith(("MSK", "NORST", "SOULO")) else None)
            s = ships[key] = {"name": name, "imo": imo, "voyage": r.get("Voyage") or None, "arrival": None, "departs": None,
                              "cargo": cargo, "prev": None, "next": None, "state": "expected"}
        frm, to = r.get("From", ""), r.get("ToPort", "")
        s["prev"] = s["prev"] or (frm if frm and frm.lower() != "sea" else None)
        s["next"] = s["next"] or (to if to and to.lower() != "sea" else None)
        if move.startswith("arr"):
            s["arrival"] = t
        elif move.startswith("dep"):
            s["departs"] = t
    return [s for s in ships.values() if s["arrival"]]


HK_URL = "https://www.mardep.gov.hk/e_files/en/opendata/{}.XML"
HK_FILES = [("RP04005i", "expected"), ("RP05005i", "in_port"), ("RP05505i", "departed")]
HK_NOT_CARGO = ("TUG", "PILOT", "FISHING", "PASSENGER", "PLEASURE", "YACHT", "OTHER", "GOVERNMENT", "DREDGER", "BARGE")


def _hk_time(text: str | None) -> float | None:
    for fmt in ("%Y/%m/%d %H:%M", "%d-%b-%Y %H:%M"):
        try:
            return datetime.strptime(str(text or "").strip().title(), fmt).replace(tzinfo=HONG_KONG).timestamp()
        except ValueError:
            continue
    return None


def parse_hk(xml: str, state: str) -> list[dict]:
    """One of the Marine Department's XML lists (due to arrive, arrived in the last 36 hours,
    departed in the last 36 hours), cargo ships only; times in Hong Kong time."""
    out = []
    for rec in re.findall(r"<G_SQL1>(.*?)</G_SQL1>", xml, re.S):
        f = {k: unescape(v).strip() for k, v in re.findall(r"<([A-Z_]+)>([^<]*)</\1>", rec)}
        name, kind = f.get("VESSEL_NAME"), f.get("SHIP_TYPE", "")
        if not name or any(w in kind.upper() for w in HK_NOT_CARGO):
            continue
        row = {"name": name, "imo": _imo(f.get("IMO_NO")), "voyage": None, "arrival": None, "departs": None,
               "cargo": kind.title() or None, "prev": f.get("LAST_PORT") or None, "next": None, "state": state,
               "callsign": f.get("CALL_SIGN") or None}
        if state == "expected":
            row["arrival"] = _hk_time(f.get("ETA"))
        elif state == "in_port":
            row["arrival"] = _hk_time(f.get("ARRIVAL_TIME"))
            if (f.get("REMARK") or "").lower().startswith("depart"):
                row["state"] = "departed"
        else:
            row["departs"] = _hk_time(f.get("ATD_TIME"))
        out.append(row)
    return out


def merge_hk(parts: list[list[dict]]) -> list[dict]:
    """The three lists joined into one booking per ship (by call sign, else name): a departure
    fills in the time a ship that arrived left."""
    ships: dict[str, dict] = {}
    for rows in parts:
        for r in rows:
            k = r.get("callsign") or _key(r["name"])
            s = ships.get(k)
            if s is None:
                ships[k] = dict(r)
            elif r["state"] == "departed" and r.get("departs"):
                if s["state"] != "expected":
                    s.update(departs=r["departs"], state="departed")
            elif r["state"] in ("in_port", "departed") and s["state"] == "expected":
                ships[k] = {**s, **{x: v for x, v in r.items() if v}}
    out = []
    for s in ships.values():
        s.pop("callsign", None)
        # a departure whose arrival fell out of the 36-hour list: record_bookings ends the earlier call
        if s["arrival"] or (s["state"] == "departed" and s.get("departs")):
            out.append(s)
    return out


PARSERS = {"auckland": parse_poal, "tauranga": parse_tauranga, "botany": parse_nsw, "sydney": parse_nsw,
           "newcastle": parse_nsw, "kembla": parse_nsw, "melbourne": parse_vic}


def _imo(v) -> int | None:
    s = re.sub(r"\D", "", str(v or ""))
    return int(s) if len(s) == 7 else None


def _num(v) -> float | None:
    return v if isinstance(v, (int, float)) else None


def _nz_time(text: str) -> float | None:
    try:
        return datetime.strptime(text.strip(), "%d/%m/%Y %H:%M").replace(tzinfo=NZ).timestamp()
    except ValueError:
        return None


# ----------------------------------------------------------------------------- carrier schedules
def parse_dcsa(body) -> dict:
    """The port calls in a DCSA Commercial Schedules vessel-schedules answer: each call's port
    (UN/LOCODE and name) with planned, estimated and actual arrival and departure."""
    service, calls = None, []

    def walk(x, svc):
        nonlocal service
        if isinstance(x, list):
            for v in x:
                walk(v, svc)
        elif isinstance(x, dict):
            svc = x.get("carrierServiceName") or x.get("carrierServiceCode") or svc
            if "transportCalls" in x:
                service = service or svc
                for tc in x.get("transportCalls") or []:
                    loc = tc.get("location") or {}
                    call = {"locode": loc.get("UNLocationCode") or tc.get("UNLocationCode"),
                            "port": loc.get("locationName") or loc.get("UNLocationCode"),
                            "voyage": tc.get("carrierExportVoyageNumber") or tc.get("carrierImportVoyageNumber")}
                    for ts in tc.get("timestamps") or []:
                        kind = {"ARRI": "arr", "DEPA": "dep"}.get(ts.get("eventTypeCode"))
                        cls = {"PLN": "planned", "EST": "estimated", "ACT": "actual"}.get(ts.get("eventClassifierCode"))
                        if kind and cls and ts.get("eventDateTime"):
                            try:
                                call[f"{kind}_{cls}"] = datetime.fromisoformat(ts["eventDateTime"].replace("Z", "+00:00")).timestamp()
                            except ValueError:
                                pass
                    calls.append(call)
            else:
                for v in x.values():
                    walk(v, svc)

    walk(body, None)
    return {"service": service, "calls": calls}


# ----------------------------------------------------------------------------- the store
def _booked(call: dict) -> float:
    return call.get("arrival") or call["first"][1]


def _another_call(c: dict, r: dict, now: float, tells: bool) -> bool:
    """Whether a listing is about a later call than this one: the ship has been in and is listed again, or its booked time
    passed and the list either never says who has come in, or has not shown it since. A ship that is only late stays the
    same call. tells: the list says when a ship has come in (TELLS)."""
    been = c.get("departed_at") or c.get("arrived_at")
    if been:
        return r["arrival"] > been + PASSED
    if r["state"] != "expected":
        return False
    return now > _booked(c) + PASSED and r["arrival"] > _booked(c) + DAY and (not tells or now - c.get("seen", now) > DAY)


def _own(c: dict) -> dict:
    """A saved call with only its own bookings. Older versions joined a ship's next call to its last when they were
    within 10 days of each other, so a ship that comes often read as hundreds of hours late, and went back and forth
    between two dates while both were listed. Kept: the latest booking and the moves that led to it."""
    vers = c.get("versions") or []
    if not vers:
        return c
    keep, beside = [vers[-1]], []
    for i in range(len(vers) - 2, -1, -1):
        v, cur = vers[i], keep[-1]
        if abs(v[1] - cur[1]) > DAY:
            if cur[0] > v[1]:
                break  # listed only once the earlier time had passed: that was the call before
            if any(abs(u[1] - cur[1]) <= DAY for u in vers[:i]) or any(abs(u[1] - v[1]) <= DAY for u in beside):
                beside.append(v)  # the times took turns: two calls, listed side by side
                continue
        keep.append(v)
    if len(keep) == len(vers):
        return c
    out = {**c, "versions": keep[::-1], "first": list(keep[-1][:2])}
    for k in ("arrived_at", "departed_at"):
        if out.get(k) and out[k] < keep[0][1] - 1.5 * DAY:
            out.pop(k)  # the call before's
    return out


def _one_per_call(calls: list[dict]) -> list[dict]:
    """A port's bookings for one ship as saved, each with its own changes only (_own), and copies of the same call joined
    (older versions could add a call again each hour when the ship was listed for several calls): the copy with the
    longest history is kept."""
    out: list[dict] = []
    for c in sorted(map(_own, calls), key=lambda c: -len(c.get("versions") or [])):
        if not any(abs(_booked(c) - _booked(o)) <= PASSED for o in out):
            out.append(c)
    return sorted(out, key=_booked)


class Schedules:
    def __init__(self, folder: Path) -> None:
        self.file = folder / "schedules.json"
        self.lock = threading.Lock()
        self.etas: dict[int, list] = {}        # mmsi -> [[seen, destination, eta], ...] (changes only)
        self.calls: dict[int, list] = {}       # mmsi -> [{port, arrived, left}, ...]
        self.bookings: dict[str, list] = {}    # "<locode>|<imo or name>" -> calls booked at that port
        self.carrier: dict[str, dict] = {}     # imo -> {at, carrier, service, calls, error}
        self.notes: dict[str, str] = {}        # source -> last result, shown in the status
        self.dirty = False
        self.thread: threading.Thread | None = None
        self._load()

    def _load(self) -> None:
        try:
            got = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.etas = {int(k): v for k, v in (got.get("etas") or {}).items()}
        self.calls = {int(k): v for k, v in (got.get("calls") or {}).items()}
        self.bookings = {k: _one_per_call(v) for k, v in (got.get("bookings") or {}).items()}
        self.carrier = got.get("carrier") or {}
        self.notes = got.get("notes") or {}

    def save(self, keep_days: int = 90, now: float | None = None) -> None:
        if not self.dirty:
            return
        now = now or time.time()
        cut = now - keep_days * DAY
        with self.lock:
            self.etas = {k: [e for e in v if e[0] >= cut] for k, v in self.etas.items()}
            self.etas = {k: v for k, v in self.etas.items() if v}
            self.calls = {k: [c for c in v if (c.get("left") or c["arrived"]) >= cut] for k, v in self.calls.items()}
            self.calls = {k: v for k, v in self.calls.items() if v}
            self.bookings = {k: [b for b in v if (b.get("arrival") or b["first"][0]) >= cut] for k, v in self.bookings.items()}
            self.bookings = {k: v for k, v in self.bookings.items() if v}
            data = json.dumps({"etas": {str(k): v for k, v in self.etas.items()}, "calls": {str(k): v for k, v in self.calls.items()},
                               "bookings": self.bookings, "carrier": self.carrier, "notes": self.notes}, separators=(",", ":"))
            self.dirty = False
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = local.spare(self.file)
        tmp.write_text(data, encoding="utf-8")
        local.swap(tmp, self.file)

    # ------------------------------------------------------------------ what ships say and do
    def note_eta(self, mmsi: int, destination: str | None, eta_text: str | None, now: float | None = None) -> None:
        """Keep a ship's destination and ETA when either changes."""
        now = now or time.time()
        eta = eta_ts(eta_text, now)
        dest = (destination or "").strip() or None
        if eta is None and dest is None:
            return
        with self.lock:
            hist = self.etas.setdefault(mmsi, [])
            if hist and hist[-1][1] == dest and hist[-1][2] == eta:
                return
            hist.append([int(now), dest, int(eta) if eta else None])
            del hist[:-200]
            self.dirty = True

    def note_stop(self, mmsi: int, port: dict, now: float | None = None) -> None:
        """A ship stopped near a port: a new call, or the one it is on."""
        now = int(now or time.time())
        key = _key(port.get("locode") or port.get("name"))
        with self.lock:
            calls = self.calls.setdefault(mmsi, [])
            last = calls[-1] if calls else None
            if last and _key(last["port"].get("locode") or last["port"].get("name")) == key and \
                    (last.get("left") is None or now - last["left"] < CALL_GAP):
                last["left"], last["last"] = None, now
            else:
                calls.append({"port": {k: port.get(k) for k in ("name", "country", "locode")}, "arrived": now, "left": None, "last": now})
                del calls[:-60]
            self.dirty = True

    def note_move(self, mmsi: int, now: float | None = None) -> None:
        """A ship moving again: its open call ends (when it was last seen stopped)."""
        calls = self.calls.get(mmsi)
        if calls and calls[-1].get("left") is None:
            with self.lock:
                calls[-1]["left"] = int(now or time.time())
                self.dirty = True

    # ------------------------------------------------------------------ port lists
    def record_bookings(self, where: str, rows: list[dict], now: float | None = None) -> int:
        """Keep each booking in a port's list, and every change to its times."""
        now = int(now or time.time())
        port, tells = PORT_LISTS[where], where in TELLS
        n = 0
        taken: set[int] = set()  # calls a listing in this read is already about: a ship listed twice has two calls
        with self.lock:
            for r in sorted(rows, key=lambda r: r.get("arrival") or 0):
                if not r.get("arrival"):
                    n += self._departure_only(port, r, now)
                    continue
                key = f"{port['locode']}|{r.get('imo') or _key(r['name'])}"
                calls = self.bookings.setdefault(key, [])
                fits = [c for c in calls if id(c) not in taken and abs(r["arrival"] - _booked(c)) <= SAME_CALL and not _another_call(c, r, now, tells)]
                same = [c for c in fits if r.get("voyage") and c.get("voyage") == r["voyage"]]
                last = min(same or fits, key=lambda c: abs(r["arrival"] - _booked(c)), default=None)
                if not last:
                    for c in calls:
                        if (c.get("arrived_at") or _booked(c)) < min(now, r["arrival"] - PASSED):
                            c["over"] = True  # back for another call, so that one has ended, seen or not
                    last = {"port": port["name"], "locode": port["locode"], "name": r["name"], "imo": r.get("imo"),
                            "first": [now, int(r["arrival"])], "versions": [], "arrival": None, "departs": None}
                    calls.append(last)
                    calls.sort(key=_booked)
                    del calls[:-20]
                taken.add(id(last))
                for k in ("voyage", "prev", "next", "cargo"):
                    if r.get(k):
                        last[k] = r[k]
                arr, dep = int(r["arrival"]), int(r["departs"]) if r.get("departs") else None
                if r["state"] in ("in_port", "departed"):  # the port's own times are actual
                    last["arrived_at"] = arr
                    if r["state"] == "departed" and dep:
                        last["departed_at"] = dep
                if r["state"] == "in_port" and dep and dep != last["departs"] and last["versions"]:
                    # a booked departure given once the ship is in (Singapore's due to depart): kept as
                    # a change, so the first one booked is what departures are measured against
                    last["versions"].append([now, last["arrival"] or arr, dep])
                    del last["versions"][:-50]
                    last["departs"] = dep
                if last["arrival"] != arr or last["departs"] != dep:
                    if r["state"] == "expected" or not last["versions"]:
                        last["versions"].append([now, arr, dep])
                        del last["versions"][:-50]
                    if r["state"] == "expected":
                        last["arrival"], last["departs"] = arr, dep
                    elif last["arrival"] is None:
                        last["arrival"], last["departs"] = arr, dep
                last["state"], last["seen"] = r["state"], now
                n += 1
            self.dirty = True
        return n

    def _departure_only(self, port: dict, r: dict, now: int) -> int:
        """A departure (booked, or done) for a ship whose arrival is no longer in the port's lists:
        filled into its latest call there that began before it, within 30 days, and has not ended.
        Called with the lock held."""
        dep = int(r["departs"]) if r.get("departs") else None
        if not dep:
            return 0
        calls = self.bookings.get(f"{port['locode']}|{r.get('imo') or _key(r['name'])}") or []
        open_calls = [c for c in calls if not c.get("departed_at") and (c.get("arrived_at") or _booked(c)) <= dep
                      and dep - (c.get("arrived_at") or _booked(c)) < 30 * DAY]
        if not open_calls:
            return 0
        c = max(open_calls, key=lambda c: c.get("arrived_at") or _booked(c))
        if r["state"] == "departed":
            c["departed_at"] = dep
            c["state"] = "departed"
        elif dep != c.get("departs"):
            c.setdefault("versions", []).append([now, c.get("arrival") or _booked(c), dep])
            del c["versions"][:-50]
            c["departs"] = dep
        if r.get("next"):
            c["next"] = r["next"]
        c["seen"] = now
        return 1

    def fetch_ports(self, client: httpx.Client) -> None:
        for where, port in PORT_LISTS.items():
            if port.get("env") and not os.environ.get(port["env"]):
                self.notes[where] = f"{port['name']}: needs a free key ({port['env']}, under Data status > Keys you can add)."
                continue
            try:
                missing: list[str] = []
                if where == "singapore":
                    rows = self.ask_singapore(client, missing=missing)
                elif where == "otago":
                    rows = self.ask_otago(client)
                elif where == "hongkong":
                    rows = self.ask_hongkong(client)
                else:
                    r = client.get(port["url"])
                    r.raise_for_status()
                    rows = PARSERS[where](r.text)
                n = self.record_bookings(where, rows)
                self.notes[where] = f"{port['name']}: {n} ships in the list at {time.strftime('%H:%M')}." + \
                    (f" Not found: {', '.join(missing)} (set the address from OCEANS-X in .env)." if missing else "")
                if not rows:
                    self.notes[where] = f"{port['name']}: the list came back empty at {time.strftime('%H:%M')} (has the page changed?)."
            except (httpx.HTTPError, ValueError) as exc:
                why = str(exc) if type(exc) is ValueError and str(exc).startswith("the key") else exc.__class__.__name__
                self.notes[where] = f"{port['name']}: could not read the list at {time.strftime('%H:%M')} ({why})."
                log.warning("port list %s: %s", where, exc)

    @staticmethod
    def ask_otago(client: httpx.Client) -> list[dict]:
        page = client.get(PORT_LISTS["otago"]["page"])
        page.raise_for_status()
        link = otago_csv_link(page.text)
        if not link:
            raise ValueError("the schedule page has no CSV link (has the page changed?)")
        r = client.get(link)
        r.raise_for_status()
        return parse_otago(r.text)

    @staticmethod
    def ask_hongkong(client: httpx.Client) -> list[dict]:
        parts = []
        for name, state in HK_FILES:
            r = client.get(HK_URL.format(name))
            r.raise_for_status()
            parts.append(parse_hk(r.content.decode("utf-8", errors="replace"), state))
        return merge_hk(parts)

    @staticmethod
    def ask_singapore(client: httpx.Client, now: float | None = None, missing: list[str] | None = None) -> list[dict]:
        """MPA's due to arrive (today and tomorrow), arrivals and due to depart (today) and departures
        (yesterday and today), in Singapore dates. Addresses that answer 404 every time go in missing."""
        now = now or time.time()
        head = {"apikey": os.environ["SG_OCEANSX_API_KEY"], "Accept": "application/json"}
        parts = []
        for env, default, state, days in SG_ASKS:
            found = False
            for d in days:
                date = datetime.fromtimestamp(now + d * DAY, SINGAPORE).strftime("%Y-%m-%d")
                r = client.get((os.environ.get(env) or default).replace("{date}", date), headers=head)
                if r.status_code in (401, 403):
                    raise ValueError(f"the key was refused (HTTP {r.status_code}); check SG_OCEANSX_API_KEY and that the app is subscribed")
                if r.status_code == 404:
                    continue  # nothing for that day, or the address moved (see SG_*_URL)
                r.raise_for_status()
                found = True
                parts.append(parse_sg(r.json(), state))
                time.sleep(1)
            if not found and missing is not None:
                missing.append(env)
        return merge_sg(parts)

    # ------------------------------------------------------------------ carriers
    @staticmethod
    def carrier_ready(cid: str) -> bool:
        return all(os.environ.get(e) for e in CARRIERS[cid]["env"])

    def ask_carrier(self, client: httpx.Client, cid: str, imo: int) -> dict:
        c = CARRIERS[cid]
        base = (os.environ.get(f"{cid.upper()}_SCHEDULES_URL") or c["url"]).rstrip("/")
        env = {e: os.environ.get(e, "") for e in c["env"]}
        try:
            r = client.get(f"{base}/vessel-schedules", params={"vesselIMONumber": str(imo)}, headers={**UA, **c["headers"](env)})
            if r.status_code in (401, 403):
                got = {"error": f"{c['name']} refused the key (HTTP {r.status_code}); check it in Settings > Keys."}
            elif r.status_code == 404:
                got = {"error": f"{c['name']} has no schedule for this ship (or the address has moved: {cid.upper()}_SCHEDULES_URL)."}
            else:
                r.raise_for_status()
                got = parse_dcsa(r.json())
        except (httpx.HTTPError, ValueError) as exc:
            got = {"error": f"{c['name']} did not answer ({exc.__class__.__name__})."}
        got.update(at=int(time.time()), carrier=cid)
        with self.lock:
            self.carrier[str(imo)] = got
            self.dirty = True
        return got

    def fetch_carriers(self, client: httpx.Client, ships: list[dict]) -> None:
        """Ask each line's schedule for its ships seen lately (a few dozen an hour at most)."""
        asked = 0
        for s in ships:
            if asked >= CARRIER_PER_ROUND:
                break
            ln = line_of(s.get("name"))
            if not ln or not ln[1] or not s.get("imo") or not self.carrier_ready(ln[1]):
                continue
            had = self.carrier.get(str(s["imo"]))
            if had and time.time() - had.get("at", 0) < CARRIER_EVERY:
                continue
            self.ask_carrier(client, ln[1], s["imo"])
            asked += 1
        if asked:
            self.notes["carriers"] = f"Asked the lines' schedules for {asked} ships at {time.strftime('%H:%M')}."

    # ------------------------------------------------------------------ background
    def start(self, settings_fn, ships_fn) -> None:
        """Every hour: the port lists, then the lines' schedules (Settings > Transport)."""
        if self.thread and self.thread.is_alive():
            return

        def run():
            time.sleep(90)
            while True:
                s = settings_fn() or {}
                try:
                    if s.get("ship_schedules", True):
                        with httpx.Client(timeout=30, follow_redirects=True, headers=UA) as client:
                            if s.get("port_lists_fetch", True):
                                self.fetch_ports(client)
                            if s.get("carrier_schedules", True):
                                self.fetch_carriers(client, ships_fn())
                        self.save(int(s.get("schedules_keep_days") or 90))
                except Exception as exc:  # noqa: BLE001 - tried again next hour
                    log.warning("ship schedules: %s", exc)
                time.sleep(FETCH_EVERY)

        self.thread = threading.Thread(target=run, daemon=True, name="ship-schedules")
        self.thread.start()

    # ------------------------------------------------------------------ reading
    def voyages(self, mmsi: int) -> list[dict]:
        """The ETA history cut into voyages (a new one when the destination changes), newest last."""
        out: list[dict] = []
        for seen, dest, eta in self.etas.get(mmsi, []):
            if not out or _key(dest) != _key(out[-1]["destination"]):
                out.append({"destination": dest, "started": seen, "history": []})
            if eta:
                out[-1]["history"].append([seen, eta])
        for v in out:
            h = v["history"]
            v["first_eta"] = h[0][1] if h else None
            v["eta"] = h[-1][1] if h else None
            v["moved_h"] = round((h[-1][1] - h[0][1]) / 3600, 1) if h else None
        return out

    def _call_over(self, b: dict, mmsi: int | None, now: float) -> bool:
        """A booked call is over: the port says the ship left or has listed it coming back, we saw it leave
        that port, or it is two days past its booked departure."""
        if b.get("over") or (b.get("departed_at") and b["departed_at"] < now):
            return True
        booked = b.get("arrival") or b["first"][1]
        for c in self.calls.get(mmsi, []) if mmsi else []:
            if c.get("left") and _key(c["port"].get("locode") or c["port"].get("name")) in (_key(b["locode"]), _key(b["port"])) \
                    and abs(c["arrived"] - booked) < 3 * DAY and c["left"] < now:
                return True
        return bool(b.get("departs") and b["departs"] + 2 * DAY < now)

    def _by_ident(self) -> dict[str, list[str]]:
        """Booking keys by the ship part of the key (IMO or name), worked out again only when the
        bookings change: booking_for went through every port's list for each ship, and the ships
        table asks it for thousands of cargo ships at a time."""
        stamp = (id(self.bookings), len(self.bookings))
        got = getattr(self, "_ident_ix", None)
        if got is None or got[0] != stamp:
            ix: dict[str, list[str]] = {}
            for k in list(self.bookings):
                ix.setdefault(k.split("|", 1)[1], []).append(k)
            got = (stamp, ix)
            self._ident_ix = got
        return got[1]

    def booking_for(self, imo: int | None, name: str | None, now: float, mmsi: int | None = None) -> dict | None:
        """The ship's nearest booking in a port list: the next one, else the latest within 3 days."""
        best = None
        ix = self._by_ident()
        keys = set(ix.get(str(imo or ""), ())) | set(ix.get(_key(name), ()))
        for key in keys:
            for b in self.bookings.get(key, ()):
                arr = b.get("arrived_at") or b.get("arrival") or 0
                if self._call_over(b, mmsi, now):  # the ship is on its next voyage
                    continue
                if arr < now - 3 * DAY:
                    continue
                if best is None or arr < (best.get("arrived_at") or best.get("arrival") or 0):
                    best = b
        return best

    def route(self, mmsi: int) -> dict:
        """The ports a ship called at, in order, and its loop once seen twice."""
        calls = self.calls.get(mmsi, [])
        seq = [c["port"].get("name") or c["port"].get("locode") for c in calls]
        seq = [p for i, p in enumerate(seq) if i == 0 or p != seq[i - 1]]
        out = {"ports": seq[-12:], "loop": None, "times": 0, "round_days": None}
        if len(seq) < 3:
            return out
        last = seq[-1]
        prev = [i for i in range(len(seq) - 1) if seq[i] == last]
        if not prev:
            return out
        loop = seq[prev[-1]:len(seq) - 1]
        times = sum(1 for i in range(len(seq) - len(loop) + 1) if seq[i:i + len(loop)] == loop)
        visits = [c["arrived"] for c in calls if (c["port"].get("name") or c["port"].get("locode")) == last]
        gaps = [b - a for a, b in zip(visits, visits[1:]) if b - a > 2 * DAY]
        out.update(loop=loop + [last] if times >= 2 else None, times=times,
                   round_days=round(sum(gaps) / len(gaps) / DAY, 1) if gaps and times >= 2 else None)
        return out

    def status(self, mmsi: int, detail: dict, live: dict | None, dest_port: dict | None, now: float | None = None) -> dict:
        """How late a ship is, three ways, and our own estimate of its arrival."""
        now = now or time.time()
        voy = self.voyages(mmsi)
        v = voy[-1] if voy else None
        live = live or {}
        lat, lon, sog = live.get("lat", detail.get("lat")), live.get("lon", detail.get("lon")), live.get("speed_kn", detail.get("speed_kn"))
        book = self.booking_for(detail.get("imo"), detail.get("name"), now, mmsi)
        if not dest_port and book:  # going to a port whose list it is booked in
            dest_port = next((p for p in PORT_LISTS.values() if p["locode"] == book["locode"]), None)
        estimate = None
        if dest_port and lat is not None and dest_port.get("lat") is not None and isinstance(sog, (int, float)) and sog >= 3:
            from worldmodel_api.seapath import sea_path_soon
            sea = sea_path_soon(lon, lat, dest_port["lon"], dest_port["lat"])
            nm = sea["nm"] if sea and sea["nm"] else sea_nm(lon, lat, dest_port["lon"], dest_port["lat"])
            estimate = {"at": int(now + nm / sog * 3600), "nm": round(nm), "speed_kn": sog, "port": dest_port.get("name")}
        carrier = self.carrier.get(str(detail.get("imo"))) if detail.get("imo") else None
        out = {"voyage": v, "estimate": estimate, "booking": book, "carrier": carrier, "measured_by": None, "late_h": None,
               "moved_h": None, "state": "none"}
        actual_at = None
        # 1. the line's schedule: the next call with a planned arrival
        ccall = None
        if carrier and carrier.get("calls"):
            for c in carrier["calls"]:
                if c.get("arr_planned") and (c.get("arr_actual") or c.get("arr_estimated") or c["arr_planned"]) >= now - 2 * DAY:
                    ccall = c
                    break
        if ccall:
            got = ccall.get("arr_actual") or ccall.get("arr_estimated") or (estimate["at"] if estimate else None)
            if got:
                out.update(measured_by="line", late_h=round((got - ccall["arr_planned"]) / 3600, 1), line_call=ccall)
        # 2. the port's booking
        if out["late_h"] is None and book:
            first = book["versions"][0][1] if book.get("versions") else book["first"][1]
            actual_at = book.get("arrived_at") or self._arrived(mmsi, book["locode"], first)
            got = actual_at or book.get("arrival")
            if got:
                out.update(measured_by="port", late_h=round((got - first) / 3600, 1),
                           moved_h=round(((book.get("arrival") or first) - first) / 3600, 1))
        # 3. the ship's own first ETA this voyage, unless that voyage is over: we saw it arrive at the
        # port it named and leave again, and the crew has not sent a new destination since
        out["voyage_done"] = self._voyage_done(mmsi, v, now)
        if out["late_h"] is None and v and v.get("first_eta") and not out["voyage_done"]:
            port = dest_port or {}
            actual_at = self._arrived(mmsi, port.get("locode") or port.get("name"), v["first_eta"]) if port else None
            got = actual_at or v["eta"]
            out.update(measured_by="ship", late_h=round((got - v["first_eta"]) / 3600, 1))
        if v and v.get("moved_h") is not None:
            out["moved_h"] = max(out["moved_h"] or 0, v["moved_h"])
        out["arrived_at"] = actual_at
        late = out["late_h"]
        if late is None:
            out["state"] = "none"
        elif late > ON_TIME_H:
            out["state"] = "late"
        elif late < -ON_TIME_H:
            out["state"] = "early"
        elif (out["moved_h"] or 0) >= SLIP_H:
            out["state"] = "slipping"
        else:
            out["state"] = "on_time"
        return out

    # ------------------------------------------------------------------ past calls, arriving and leaving
    def _ais_call(self, mmsi: int | None, keys: tuple, near: float) -> dict | None:
        """The call we saw at a port (stopped within 15 km), nearest a booked time and within 3 days of it."""
        best = None
        for c in self.calls.get(mmsi, []) if mmsi else []:
            if set(keys) & {_key(c["port"].get("locode")), _key(c["port"].get("name"))} - {""} and abs(c["arrived"] - near) < 3 * DAY:
                if best is None or abs(c["arrived"] - near) < abs(best["arrived"] - near):
                    best = c
        return best

    def punctuality(self, mmsi: int | None, imo: int | None, name: str | None, now: float | None = None) -> dict:
        """A ship's calls, each with how late it arrived and left against what was first booked.

        Booked times come from the ports' lists (first booked, and the latest change); actual times
        from the port's own list when it gives them (in port, departed), else from the calls we saw
        over AIS (the ship stopped within 15 km of the port, then moved again). Calls we saw at ports
        without a list are measured on arrival only, against the ship's own first ETA there (there is
        no booked departure to compare). Late or early means more than a day either way, as for arrivals."""
        now = now or time.time()
        rows = self._call_rows(mmsi, imo, name, now)
        return {"calls": rows[-20:], "summary": _punctuality_summary(rows), "now": _now_line(rows, now)}

    def _call_rows(self, mmsi: int | None, imo: int | None, name: str | None, now: float,
                   by_ship: dict[str, list[str]] | None = None) -> list[dict]:
        """Every call of one ship, oldest first, with its arrival and departure against the booking
        (see punctuality). by_ship (ship id -> booking keys) skips the search through every port's list."""
        rows: list[dict] = []
        used: set[int] = set()
        idents = ({str(imo)} if imo else set()) | ({_key(name)} if name else set())
        if by_ship is None:
            keys = [k for k in self.bookings if k.split("|", 1)[1] in idents]
        else:
            keys = sorted({k for i in idents for k in by_ship.get(i, ())})
        for key in keys:
            for b in self.bookings.get(key, []):
                vers = b.get("versions") or []
                arr_first = vers[0][1] if vers else b["first"][1]
                dep_first = next((v[2] for v in vers if len(v) > 2 and v[2]), None) or b.get("departs")
                c = self._ais_call(mmsi, (_key(b["locode"]), _key(b["port"])), arr_first)
                if c:
                    used.add(c["arrived"])
                arr_at = b.get("arrived_at") or (c["arrived"] if c else None)
                dep_at = b.get("departed_at") or (c.get("left") if c and c.get("left") and c["left"] < now else None)
                if arr_at and arr_at > now:
                    arr_at = None
                arr_now, dep_now = b.get("arrival") or arr_first, b.get("departs") or dep_first
                if dep_at:
                    stage = "left"
                elif arr_at and b.get("over"):
                    stage = "gone"  # the list has it coming back, so it has left, time unknown
                elif (arr_at or b.get("state") == "in_port") and b.get("seen", now) < now - GONE_AFTER and not (c and not c.get("left") and (c.get("last") or 0) > now - GONE_AFTER):
                    stage = "gone"  # the port's lists stopped showing it and no departure was seen: it has left, time unknown
                elif arr_at or b.get("state") == "in_port":
                    stage = "in_port"
                elif arr_now < now - 2 * DAY:
                    stage = "missed"  # never seen there: the port dropped it, or we didn't hear the ship
                else:
                    stage = "coming"
                rows.append({
                    "port": b["port"], "locode": b["locode"], "by": "port", "voyage": b.get("voyage"), "prev": place(b.get("prev")), "next": place(b.get("next")),
                    "arr_booked": arr_first, "arr_now": arr_now, "arr_at": arr_at,
                    "arr_late_h": _h((arr_at or arr_now) - arr_first),
                    "dep_booked": dep_first, "dep_now": dep_now, "dep_at": dep_at,
                    "dep_late_h": _h((dep_at or dep_now) - dep_first) if dep_first and (dep_at or dep_now) else None,
                    "stay_h": _h(dep_at - arr_at) if dep_at and arr_at else None,
                    "stay_booked_h": _h(dep_first - arr_first) if dep_first else None,
                    "stage": stage, "changes": max(len(vers) - 1, 0),
                    "seen_by": "port" if b.get("arrived_at") else ("ais" if c else None),
                })
        # calls seen at ports with no list: arrival against the ship's own first ETA for that voyage
        for c in self.calls.get(mmsi, []) if mmsi else []:
            if c["arrived"] in used:
                continue
            pk = {_key(c["port"].get("locode")), _key(c["port"].get("name"))} - {""}
            eta = None
            for v in self.voyages(mmsi):
                dk = _key(v["destination"])
                if v.get("first_eta") and dk and any(dk in k or k in dk for k in pk) and abs(v["first_eta"] - c["arrived"]) < 4 * DAY:
                    eta = v["first_eta"]
            left = c.get("left") if c.get("left") and c["left"] < now else None
            rows.append({
                "port": c["port"].get("name") or c["port"].get("locode"), "locode": c["port"].get("locode"), "by": "ship" if eta else None,
                "arr_booked": eta, "arr_now": eta, "arr_at": c["arrived"], "arr_late_h": _h(c["arrived"] - eta) if eta else None,
                "dep_booked": None, "dep_now": None, "dep_at": left, "dep_late_h": None,
                "stay_h": _h(left - c["arrived"]) if left else None, "stay_booked_h": None,
                "stage": "left" if left else "gone" if (c.get("last") or c["arrived"]) < now - GONE_AFTER else "in_port", "changes": 0, "seen_by": "ais",
            })
        rows.sort(key=lambda r: r["arr_at"] or r["arr_now"] or 0)
        for r in rows:
            r["arr_state"] = _late_state(r["arr_late_h"]) if r["arr_at"] else ("expected_" + _late_state(r["arr_late_h"]) if r["arr_late_h"] is not None else None)
            r["dep_state"] = _late_state(r["dep_late_h"]) if r["dep_at"] else ("expected_" + _late_state(r["dep_late_h"]) if r["dep_late_h"] is not None else None)
            # time made up (negative) or lost (positive) in port: how much later it left than it arrived, against the booking
            r["in_port_h"] = _h((r["dep_late_h"] - r["arr_late_h"]) * 3600) if r["dep_late_h"] is not None and r["arr_late_h"] is not None and r["arr_at"] else None
        return rows

    # ------------------------------------------------------------------ one port's history
    def ports_seen(self, days: float = 400, now: float | None = None) -> list[dict]:
        """Every port where we saw a cargo ship stop or a port list booked one, busiest first."""
        now = now or time.time()
        cut = now - days * DAY
        out: dict[str, dict] = {}
        with self.lock:
            seen = [(m, c) for m, calls in self.calls.items() for c in calls]
            booked = [b for calls in self.bookings.values() for b in calls]
        for m, c in seen:
            if c["arrived"] < cut:
                continue
            pid = port_id(c["port"])
            if not pid:
                continue
            p = out.setdefault(pid, {"id": pid, "name": harbour(c["port"].get("name"), c["port"].get("country")), "country": c["port"].get("country"),
                                     "locode": c["port"].get("locode"), "calls": 0, "ships": set(), "last": 0, "list": False})
            p["calls"] += 1
            p["ships"].add(m)
            p["last"] = max(p["last"], c["arrived"])
        lists = {_key(x["locode"]): x for x in PORT_LISTS.values()}
        listed: dict[str, int] = {}
        for b in booked:
            pid = _key(b["locode"])
            x = lists.get(pid, {})
            p = out.setdefault(pid, {"id": pid, "name": b["port"], "country": x.get("country"), "locode": b["locode"],
                                     "calls": 0, "ships": set(), "last": 0, "list": True})
            p["list"], p["name"] = True, b["port"]  # the port's own name over the World Port Index's
            got = b.get("arrived_at")
            if got and cut <= got <= now:
                listed[pid] = listed.get(pid, 0) + 1
                p["last"] = max(p["last"], got)
        # a port with a list: its own count of arrivals when that is more than we saw over AIS
        rows = [{**p, "ships": len(p["ships"]), "calls": max(p["calls"], listed.get(p["id"], 0))} for p in out.values()]
        return sorted(rows, key=lambda p: (-p["calls"], p["name"] or ""))

    def port_history(self, pid: str, days: float = 90, ships: dict[int, dict] | None = None, now: float | None = None) -> dict:
        """One port's calls by the cargo ships we followed there, each arrival and departure against
        what was first booked (the port's own list where it has one, else the ship's first ETA, which
        measures arrivals only), with how long each stayed, and what that adds up to: late against on
        time, time in port, week by week, by line and by where the ships came from."""
        now = now or time.time()
        ships = ships or {}
        pid = _key(pid)
        cut = now - days * DAY
        by_imo = {d.get("imo"): m for m, d in ships.items() if d.get("imo")}
        with self.lock:
            calls = {m: list(v) for m, v in self.calls.items()}
            bookings = {k: list(v) for k, v in self.bookings.items()}
        by_ship: dict[str, list[str]] = {}
        for k in bookings:
            by_ship.setdefault(k.split("|", 1)[1], []).append(k)
        # the ships to look at: seen stopping here, or booked in this port's list
        who: dict[str, tuple[int | None, int | None, str | None]] = {}
        port = None
        for m, cs in calls.items():
            here = [c for c in cs if port_id(c["port"]) == pid]
            if here:
                port = port or here[-1]["port"]
                d = ships.get(m, {})
                who[f"m{m}"] = (m, d.get("imo"), d.get("name"))
        for k, bs in bookings.items():
            if _key(k.split("|", 1)[0]) != pid or not bs:
                continue
            b = bs[-1]
            port = {"name": b["port"], "locode": b["locode"], "country": next((x["country"] for x in PORT_LISTS.values() if x["locode"] == b["locode"]), None)}
            m = by_imo.get(b.get("imo"))
            ident = f"m{m}" if m else f"i{b.get('imo') or _key(b['name'])}"
            if ident not in who:
                who[ident] = (m, b.get("imo"), (ships.get(m) or {}).get("name") if m else b["name"])
        if port is None:
            return {"port": None, "days": days, "calls": [], "coming": [], "summary": _port_summary([]), "weeks": [], "lines": [], "came_from": []}
        rows, coming, done = [], [], set()
        for m, imo, name in who.values():
            for r in self._call_rows(m, imo, name, now, by_ship):
                if port_id({"locode": r.get("locode"), "name": r["port"]}) != pid:
                    continue
                at = r["arr_at"] or r["arr_now"] or 0
                tag = (m or imo or name, round(at / 3600))
                if tag in done:
                    continue
                done.add(tag)
                d = ships.get(m, {}) if m else {}
                ln = line_of(name or d.get("name"))
                r = {**r, "ship": name or d.get("name") or (str(m) if m else None), "id": m, "imo": imo or d.get("imo"),
                     "line": ln[0] if ln else None, "came_from": r.get("prev") or self._came_from(calls.get(m, []), r["arr_at"], pid),
                     "went_to": r.get("next") if r.get("dep_at") else None}
                if r["stage"] == "coming":
                    if at <= now + 14 * DAY:
                        coming.append(r)
                elif at >= cut:
                    rows.append(r)
        rows.sort(key=lambda r: -(r["arr_at"] or r["arr_now"] or 0))
        coming.sort(key=lambda r: r["arr_now"] or 0)
        return {"port": {"id": pid, "name": harbour(port.get("name"), port.get("country")), "country": port.get("country"), "locode": port.get("locode"),
                         "list": any(_key(x["locode"]) == pid for x in PORT_LISTS.values())},
                "days": days, "since": min((r["arr_at"] or r["arr_now"] for r in rows), default=None),
                "summary": _port_summary(rows), "weeks": _port_weeks(rows), "by_day": _port_days(rows, cut, now), "lines": _port_groups(rows, "line", "Other or not told"),
                "came_from": _port_groups(rows, "came_from", "Not seen"), "calls": rows[:400], "coming": coming[:60]}

    @staticmethod
    def _came_from(cs: list[dict], arrived: float | None, pid: str) -> str | None:
        """The port a ship called at before a call here, from the calls we saw."""
        if not arrived:
            return None
        before = [c for c in cs if c["arrived"] < arrived - 3600 and port_id(c["port"]) != pid]
        return (harbour(before[-1]["port"].get("name"), before[-1]["port"].get("country")) or before[-1]["port"].get("locode")) if before else None

    def _voyage_done(self, mmsi: int, v: dict | None, now: float) -> dict | None:
        """The call that ended this voyage: the ship stopped at the port its destination names (the
        part after the last '>') after the voyage began, and has left."""
        if not v or not v.get("destination"):
            return None
        dk = _key(str(v["destination"]).split(">")[-1])
        if not dk:
            return None
        for c in reversed(self.calls.get(mmsi, [])):
            if not c.get("left") or c["left"] > now or c["left"] < v["started"]:
                continue
            names = {_key(c["port"].get("locode")), _key(c["port"].get("name"))} - {""}
            if any(dk == k or (len(k) >= 4 and k in dk) for k in names):
                return {"port": c["port"].get("name") or c["port"].get("locode"), "arrived": c["arrived"], "left": c["left"]}
        return None

    def _arrived(self, mmsi: int, port_key: str | None, near: float) -> int | None:
        """When we saw the ship stop at a port, within 3 days of a booked time."""
        if not port_key:
            return None
        k = _key(port_key)
        for c in reversed(self.calls.get(mmsi, [])):
            if k in (_key(c["port"].get("locode")), _key(c["port"].get("name"))) and abs(c["arrived"] - near) < 3 * DAY:
                return c["arrived"]
        return None


def _h(seconds: float) -> float:
    return round(seconds / 3600, 1)


def _late_state(h: float | None) -> str | None:
    if h is None:
        return None
    return "late" if h > ON_TIME_H else "early" if h < -ON_TIME_H else "on_time"


def _punctuality_summary(rows: list[dict]) -> dict:
    """Over the calls that are over or under way: how many arrived and left late, by how much on
    average, and whether a late arrival tends to mean a late departure."""
    arr = [r["arr_late_h"] for r in rows if r["arr_at"] and r["arr_late_h"] is not None]
    dep = [r["dep_late_h"] for r in rows if r["dep_at"] and r["dep_late_h"] is not None]
    both = [r for r in rows if r["arr_at"] and r["dep_at"] and r["arr_late_h"] is not None and r["dep_late_h"] is not None]
    late_in = [r for r in both if r["arr_late_h"] > ON_TIME_H]
    stays = [r["in_port_h"] for r in both if r.get("in_port_h") is not None]
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    return {
        "arrivals": len(arr), "arr_late": sum(1 for h in arr if h > ON_TIME_H), "arr_early": sum(1 for h in arr if h < -ON_TIME_H), "arr_avg_h": avg(arr),
        "departures": len(dep), "dep_late": sum(1 for h in dep if h > ON_TIME_H), "dep_early": sum(1 for h in dep if h < -ON_TIME_H), "dep_avg_h": avg(dep),
        "late_in": len(late_in), "late_in_late_out": sum(1 for r in late_in if r["dep_late_h"] > ON_TIME_H),
        "in_port_avg_h": avg(stays),
    }


def port_id(port: dict) -> str:
    """A port's id: its UN/LOCODE without spaces, else its name in capitals (letters and digits)."""
    return _key(port.get("locode")) or (f"N{_key(port.get('name'))}" if _key(port.get("name")) else "")


def _median(xs: list[float]) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    n = len(xs)
    return round(xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2, 1)


def _pct(xs: list[float], q: float) -> float | None:
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 1)


def _port_summary(rows: list[dict]) -> dict:
    """A port's calls added up: arrivals and departures late, on time or early, and time in port."""
    arr = [r for r in rows if r["arr_at"] and r["arr_late_h"] is not None]
    dep = [r for r in rows if r["dep_at"] and r["dep_late_h"] is not None]
    both = [r for r in arr if r["dep_at"] and r["dep_late_h"] is not None]
    late_in = [r for r in both if r["arr_late_h"] > ON_TIME_H]
    stays = [r["stay_h"] for r in rows if r.get("stay_h") is not None and r["stay_h"] >= 0]
    booked = [r["stay_booked_h"] for r in rows if r.get("stay_booked_h") is not None and r["stay_booked_h"] > 0]
    made = [r["in_port_h"] for r in rows if r.get("in_port_h") is not None]
    avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None  # noqa: E731
    count = lambda rs, k, f: sum(1 for r in rs if f(r[k]))  # noqa: E731
    return {
        "calls": len(rows), "ships": len({r["id"] or r["imo"] or r["ship"] for r in rows}),
        "in_port_now": sum(1 for r in rows if r["stage"] == "in_port"), "missed": sum(1 for r in rows if r["stage"] == "missed"),
        "gone": sum(1 for r in rows if r["stage"] == "gone"),
        "arrivals": len(arr), "arr_late": count(arr, "arr_late_h", lambda h: h > ON_TIME_H), "arr_early": count(arr, "arr_late_h", lambda h: h < -ON_TIME_H),
        "arr_avg_h": avg([r["arr_late_h"] for r in arr]), "arr_median_h": _median([r["arr_late_h"] for r in arr]),
        "arr_by_port": sum(1 for r in arr if r["by"] == "port"), "arr_by_ship": sum(1 for r in arr if r["by"] == "ship"),
        "departures": len(dep), "dep_late": count(dep, "dep_late_h", lambda h: h > ON_TIME_H), "dep_early": count(dep, "dep_late_h", lambda h: h < -ON_TIME_H),
        "dep_avg_h": avg([r["dep_late_h"] for r in dep]), "dep_median_h": _median([r["dep_late_h"] for r in dep]),
        "stays": len(stays), "stay_avg_h": avg(stays), "stay_median_h": _median(stays), "stay_p90_h": _pct(stays, 0.9),
        "stay_max_h": max(stays) if stays else None, "stay_booked_avg_h": avg(booked), "in_port_avg_h": avg(made),
        "late_in": len(late_in), "late_in_late_out": sum(1 for r in late_in if r["dep_late_h"] > ON_TIME_H),
    }


def _port_weeks(rows: list[dict]) -> list[dict]:
    """Calls by week (weeks start Monday, UTC): how many arrived late, on time or early, how many
    could not be measured, and the median time in port."""
    weeks: dict[int, dict] = {}
    for r in rows:
        at = r["arr_at"] or r["arr_now"]
        if not at:
            continue
        d = datetime.fromtimestamp(at, timezone.utc)
        start = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() - d.weekday() * DAY)
        w = weeks.setdefault(start, {"week": start, "calls": 0, "late": 0, "on_time": 0, "early": 0, "unmeasured": 0, "stays": []})
        w["calls"] += 1
        st = _late_state(r["arr_late_h"]) if r["arr_at"] else None
        w[st or "unmeasured"] += 1
        if r.get("stay_h") is not None and r["stay_h"] >= 0:
            w["stays"].append(r["stay_h"])
    out = []
    for k in sorted(weeks):
        w = weeks[k]
        out.append({**{x: w[x] for x in w if x != "stays"}, "stay_median_h": _median(w["stays"])})
    return out


def _port_days(rows: list[dict], cut: float, now: float) -> list[dict]:
    """Calls by day (UTC), late, on time, early or not measured, and the median time in port, with
    every day from the first call kept (or the period's start, if later) to today, so a day with no
    calls shows as none rather than being skipped."""
    days: dict[int, dict] = {}
    for r in rows:
        at = r["arr_at"] or r["arr_now"]
        if not at:
            continue
        d = int(at // DAY * DAY)
        w = days.setdefault(d, {"day": d, "calls": 0, "late": 0, "on_time": 0, "early": 0, "unmeasured": 0, "stays": []})
        w["calls"] += 1
        w[(_late_state(r["arr_late_h"]) if r["arr_at"] else None) or "unmeasured"] += 1
        if r.get("stay_h") is not None and r["stay_h"] >= 0:
            w["stays"].append(r["stay_h"])
    if not days:
        return []
    out = []
    d, last = max(min(days), int(cut // DAY * DAY)), int(now // DAY * DAY)
    while d <= last:
        w = days.get(d) or {"day": d, "calls": 0, "late": 0, "on_time": 0, "early": 0, "unmeasured": 0, "stays": []}
        out.append({**{x: w[x] for x in w if x != "stays"}, "stay_median_h": _median(w["stays"])})
        d += DAY
    return out


def _port_groups(rows: list[dict], field: str, other: str) -> list[dict]:
    """Calls grouped by line or by the port before: how many, on time on arrival, average late, median stay."""
    g: dict[str, list[dict]] = {}
    for r in rows:
        g.setdefault(r.get(field) or other, []).append(r)
    out = []
    for name, rs in g.items():
        arr = [r["arr_late_h"] for r in rs if r["arr_at"] and r["arr_late_h"] is not None]
        stays = [r["stay_h"] for r in rs if r.get("stay_h") is not None and r["stay_h"] >= 0]
        out.append({"name": name, "calls": len(rs), "measured": len(arr), "on_time": sum(1 for h in arr if abs(h) <= ON_TIME_H),
                    "late": sum(1 for h in arr if h > ON_TIME_H), "avg_late_h": round(sum(arr) / len(arr), 1) if arr else None,
                    "stay_median_h": _median(stays)})
    return sorted(out, key=lambda x: (-x["calls"], x["name"]))[:30]


def _now_line(rows: list[dict], now: float) -> dict | None:
    """The call that matters now: the one it is in port for, else the next one booked, else the last."""
    cur = next((r for r in reversed(rows) if r["stage"] == "in_port"), None) \
        or next((r for r in rows if r["stage"] == "coming"), None) \
        or next((r for r in reversed(rows) if r["stage"] == "left"), None)
    return cur

