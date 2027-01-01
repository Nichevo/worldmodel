"""What every area of the API shares: the router the calls hang on, the warehouse, a cursor
that also sees your ratios as indicators, and small helpers used across areas."""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from datetime import date

import duckdb
from dotenv import dotenv_values, load_dotenv
from fastapi import APIRouter

from worldmodel_api import procs, speed, userdata
from worldmodel_api import warehouse as _wh
from worldmodel_api.jsonroute import JSONRoute
from worldmodel_api.warehouse import Warehouse

_log = logging.getLogger("worldmodel.core")

load_dotenv()
API_VERSION = "1"
HEADLINE = ["pop_total", "pop_growth_rate", "tfr", "median_age", "life_expectancy", "pop_share_65_plus",
            "net_migration", "gdp_growth", "gdp_usd", "gdp_per_capita_usd", "inflation"]
# Every area module in routes/ adds its calls here. JSONRoute: answers made into JSON on the call's own
# worker thread, so a big one never holds up the server's main thread (see jsonroute.py).
api = APIRouter(prefix="/api/v1", route_class=JSONRoute)
warehouse = Warehouse()  # tests swap it: read it as core.warehouse, never import the name
AFTER_WRITE: list = []  # callables run after every POST, PUT or DELETE (see changed() and main._AfterWrite)


class _Changes:
    """Tells every process of the app that something was saved. A save marks a small file in the user folder; each
    process looks at it (one stat, at most twice a second) before answering, and forgets the lists it kept
    (AFTER_WRITE) when another process has marked it since."""

    LOOK_S = 0.5

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.seen: tuple | None = None
        self.looked = 0.0

    def _file(self):
        from worldmodel_contract import local
        return local.user_dir() / "changed.stamp"

    def _stamp(self) -> tuple:
        p = self._file()
        try:
            return str(p), p.read_text(encoding="utf-8")
        except OSError:
            return str(p), ""

    def saved(self) -> None:
        """After a save made through this process."""
        for forget in AFTER_WRITE:
            forget()
        try:
            p = self._file()
            if p.parent.is_dir():
                with self.lock:
                    p.write_text(f"{os.getpid()} {time.time_ns()}", encoding="utf-8")
                    self.seen = self._stamp()
        except OSError:
            pass  # the other processes' lists run out by themselves within seconds

    def look(self) -> None:
        """Before an answer: forget what was kept if another process has saved something."""
        now = time.monotonic()
        if now - self.looked < self.LOOK_S:
            return
        self.looked = now
        with self.lock:
            stamp, before = self._stamp(), self.seen
            self.seen = stamp
        if before is not None and stamp != before:
            for forget in AFTER_WRITE:
                forget()


CHANGES = _Changes()


def _follow_keys() -> None:
    """In a reader: a key saved or removed in Settings (the keeper does it, in .env and its own surroundings) counts here too."""
    global _keys
    new = _saved_keys()
    for k in _keys.keys() - new.keys():
        os.environ.pop(k, None)
    os.environ.update({k: v for k, v in new.items() if _keys.get(k) != v})
    _keys = new


def _saved_keys() -> dict[str, str]:
    from worldmodel_contract import upkeep
    return {k: v for k, v in dotenv_values(upkeep.env_file()).items() if v}


if procs.is_reader():
    _keys = _saved_keys()
    AFTER_WRITE.append(_follow_keys)


def cursor():
    """A cursor on the warehouse that also sees your ratios as indicators (see _ratio_views) and,
    unless the setting show_estimates is off, our estimates (see _estimate_view)."""
    cur = warehouse.cursor()
    unit, per = money_shown()
    converting = unit != "usd" or per
    _estimate_view(cur, "series_plain" if converting else "series")
    found = userdata.ratios()
    if found:
        _ratio_views(cur, found, "_plain" if converting else "")
    if converting:
        _money_view(cur, unit, per)
    return cur


_money: dict[str, object] = {"mtime": None, "unit": "usd", "per": False}
MONEY_UNITS = {"usd": "US$", "nzd": "NZ$", "ppp": "PPP $"}


def money_shown() -> tuple[str, bool]:
    """The settings money_unit (usd, nzd or ppp) and money_per_person, read again when the settings file changes."""
    from worldmodel_contract import local
    path = local.user_dir() / "settings.json"
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        mtime = 0
    if (str(path), mtime) != _money["mtime"]:
        got = local.load_settings()
        unit = got.get("money_unit", "usd")
        _money.update(mtime=(str(path), mtime), unit=unit if unit in MONEY_UNITS else "usd", per=bool(got.get("money_per_person", False)))
    return str(_money["unit"]), bool(_money["per"])


def money_indicators(cur, table: str = "indicators") -> list[tuple[str, str]]:
    """Indicators in US dollars (current prices): (id, unit). Rates per US dollar and PPP figures are left out."""
    return cur.execute(f"""SELECT indicator_id, unit FROM {table}
        WHERE (unit ILIKE '%US$%' OR unit ILIKE '%US dollar%') AND unit NOT ILIKE '%per US$%'
          AND unit NOT ILIKE '%international%' AND indicator_id NOT ILIKE '%ppp%'
          AND lower(name) NOT LIKE '%purchasing power%'""").fetchall()


def _money_view(cur, unit: str, per: bool) -> None:
    """Money figures in the currency you picked (Settings > Money): series and indicators as temporary views over
    series_plain / indicators_plain, for this cursor only. NZ$ multiplies every country's US$ figure by that year's
    NZ$ per US$ (exchange_rate_usd for New Zealand); PPP $ divides by the country's price level ratio (PPP factor
    over market rate); per person divides by population. Years with no rate (or no population) are left out; the
    latest rate carries on into projected years."""
    db = cur.execute("SELECT current_database()").fetchone()[0].replace('"', '""')
    have = {r[0] for r in cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' AND table_catalog = 'temp'").fetchall()}
    if "series_plain" not in have:
        cur.execute(f'CREATE OR REPLACE TEMP VIEW series_plain AS SELECT * FROM "{db}".main.series')
    if "indicators_plain" not in have:
        cur.execute(f'CREATE OR REPLACE TEMP VIEW indicators_plain AS SELECT * FROM "{db}".main.indicators')
    if "indicator_sources_plain" in have:
        cur.execute("CREATE OR REPLACE TEMP VIEW indicator_sources AS SELECT * FROM indicator_sources_plain")
    money = money_indicators(cur, "indicators_plain")
    if not money:
        cur.execute("CREATE OR REPLACE TEMP VIEW series AS SELECT * FROM series_plain")
        cur.execute("CREATE OR REPLACE TEMP VIEW indicators AS SELECT * FROM indicators_plain")
        return
    ids = ", ".join("'" + i.replace("'", "''") + "'" for i, _ in money)
    per_ids = ", ".join("'" + i.replace("'", "''") + "'" for i, u in money if per and " per " not in f" {u.lower()} " and "per_capita" not in i)
    best = lambda ind: f"""(SELECT s.entity_id, year(s.period_start) AS y, s.value FROM series_plain s
        JOIN "{db}".main.indicator_sources r ON r.indicator_id = s.indicator_id AND r.source_id = s.source_id
        WHERE s.indicator_id = '{ind}' AND s.breakdown = '' AND s.freq = 'A' AND s.value > 0
        QUALIFY row_number() OVER (PARTITION BY s.entity_id, year(s.period_start) ORDER BY r.rank, s.status = 'P') = 1)"""  # noqa: E731
    # One factor per entity and year (entity '*' = every entity), carried on 30 years past the last one known.
    if unit == "nzd":
        fx = f"SELECT '*' AS entity_id, y, value AS k FROM {best('exchange_rate_usd')} WHERE entity_id = 'NZL'"
    elif unit == "ppp":
        fx = f"SELECT entity_id, y, 1.0 / value AS k FROM {best('price_level_ratio')}"
    else:
        fx = "SELECT '*' AS entity_id, y, 1.0 AS k FROM range(1500, 2201) t(y)"
    cur.execute(f"""CREATE OR REPLACE TEMP TABLE money_factor AS
        WITH f AS ({fx}), last AS (SELECT entity_id, max(y) AS y FROM f GROUP BY 1)
        SELECT entity_id, y, k FROM f
        UNION ALL
        SELECT f.entity_id, f.y + t.n AS y, f.k FROM f JOIN last USING (entity_id, y), range(1, 31) t(n)""")
    if per_ids:
        cur.execute(f"CREATE OR REPLACE TEMP TABLE money_people AS SELECT entity_id, y, value AS people FROM {best('pop_total')}")
    nzd_wide = unit != "ppp"
    join_k = ("JOIN money_factor f ON f.y = year(s.period_start)" + (" AND f.entity_id = '*'" if nzd_wide else " AND f.entity_id = s.entity_id"))
    people = (f" LEFT JOIN money_people p ON p.entity_id = s.entity_id AND p.y = year(s.period_start)" if per_ids else "")
    factor = "f.k" + (f" / CASE WHEN s.indicator_id IN ({per_ids}) THEN p.people ELSE 1 END" if per_ids else "")
    keep = f" AND (s.indicator_id NOT IN ({per_ids}) OR p.people > 0)" if per_ids else ""
    cur.execute(f"""CREATE OR REPLACE TEMP VIEW series AS
        SELECT * FROM series_plain WHERE indicator_id NOT IN ({ids})
        UNION ALL BY NAME
        SELECT s.* REPLACE (s.value * {factor} AS value) FROM series_plain s {join_k}{people}
        WHERE s.indicator_id IN ({ids}){keep}""")
    label = MONEY_UNITS[unit]
    word = {"nzd": "NZ dollars", "ppp": "PPP dollars", "usd": "US dollars"}[unit]
    relabel = f"regexp_replace(regexp_replace(unit, 'US[$]', '{label}'), 'US dollars?', '{word}')"
    if per_ids:
        relabel = f"CASE WHEN indicator_id IN ({per_ids}) THEN {relabel} || ' per person' ELSE {relabel} END"
    cur.execute(f"""CREATE OR REPLACE TEMP VIEW indicators AS
        SELECT * REPLACE (CASE WHEN indicator_id IN ({ids}) THEN {relabel} ELSE unit END AS unit,
                          CASE WHEN indicator_id IN ({ids}) THEN regexp_replace(regexp_replace(name, 'US[$]', '{label}'), 'US dollars?', '{word}')
                               ELSE name END AS name,
                          CASE WHEN indicator_id IN ({per_ids or "''"}) THEN 'none' ELSE agg_method END AS agg_method)
        FROM indicators_plain""")


_shown: dict[str, object] = {"mtime": None, "on": True}


def estimates_shown() -> bool:
    """The setting show_estimates (Settings > Look of charts), read again when the settings file changes."""
    from worldmodel_contract import local
    path = local.user_dir() / "settings.json"
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0
    if (str(path), mtime) != _shown["mtime"]:
        _shown.update(mtime=(str(path), mtime), on=bool(local.load_settings().get("show_estimates", True)))
    return bool(_shown["on"])


def _series_from(cur) -> str:
    """series as the app reads it, as something to select from: the warehouse's own series
    (sourced values only) when estimates are hidden or the build has none (before 1.24.0), else
    series plus our estimates (status 'I', with how each was made) and group figures with members
    filled in place of their sourced-only rows. Built on the warehouse's series rather than copied
    from series_filled, so anything layered on series keeps working."""
    db = cur.execute("SELECT current_database()").fetchone()[0].replace('"', '""')
    if not estimates_shown() or not warehouse.has_filled():
        return f'"{db}".main.series'
    key = "entity_id, indicator_id, period_start, freq, breakdown, variant, source_id"
    # The anti join is only over group rows (every row it can drop is one: aggregates are the group
    # rows of series). Over all of series it stopped DuckDB narrowing scans by indicator and made
    # wide reads (the Scorecard) about 20 times slower on a full warehouse.
    return f"""(SELECT * FROM "{db}".main.series WHERE NOT coalesce(is_aggregate, false)
        UNION ALL BY NAME
        SELECT s.* FROM "{db}".main.series s
        ANTI JOIN (SELECT {key} FROM "{db}".main.aggregates WHERE members_estimated > 0) f USING ({key})
        WHERE coalesce(s.is_aggregate, false)
        UNION ALL BY NAME
        SELECT * FROM "{db}".main.series_filled WHERE status = 'I' AND NOT is_aggregate
        UNION ALL BY NAME
        SELECT * FROM "{db}".main.series_filled WHERE is_aggregate AND members_estimated > 0)"""


def _estimate_view(cur, name: str = "series") -> None:
    """Show our estimates as part of series, unless the setting show_estimates is off."""
    src = _series_from(cur)
    if src.startswith("("):
        cur.execute(f"CREATE OR REPLACE TEMP VIEW {name} AS SELECT * FROM {src} AS s")


def _ratio_views(cur, found: list[dict], suffix: str = "") -> None:
    """Your ratios as indicators: temporary views, for this cursor only, that put each
    ratio beside the warehouse's own rows in series, indicators and indicator_sources
    (the warehouse itself is never written). A ratio's value is numerator / denominator
    x multiplier for each country, year and variant where both have a value from their
    first-ranked source; a projection on either side makes it a projection."""
    db = cur.execute("SELECT current_database()").fetchone()[0].replace('"', '""')
    main = lambda t: f'"{db}".main.{t}'  # noqa: E731
    known = {r[0] for r in cur.execute(f"SELECT indicator_id FROM {main('indicators')}").fetchall()}
    found = [r for r in found if r["numerator"] in known and r["denominator"] in known
             and re.fullmatch(r"my_[a-z0-9_]{1,60}", str(r.get("id", "")))]
    if not found:
        return
    best = lambda i: (f"(SELECT * FROM {main('series')} WHERE indicator_id = '{i}' AND breakdown = '' AND source_id = "  # noqa: E731
                      f"(SELECT source_id FROM {main('indicator_sources')} WHERE indicator_id = '{i}' ORDER BY rank LIMIT 1))")
    parts = [f"""
        SELECT a.entity_id, '{r["id"]}' AS indicator_id, a.period_start, a.freq, '' AS breakdown, a.variant,
            'user' AS source_id, 'ratio' AS vintage, a.value / b.value * {float(r["multiplier"])!r} AS value,
            CASE WHEN a.status = 'P' OR b.status = 'P' THEN 'P' ELSE 'E' END AS status,
            a.is_aggregate OR b.is_aggregate AS is_aggregate, least(a.coverage, b.coverage) AS coverage
        FROM {best(r["numerator"])} a
        JOIN {best(r["denominator"])} b
            ON b.entity_id = a.entity_id AND b.period_start = a.period_start AND b.freq = a.freq AND b.variant = a.variant
        WHERE b.value <> 0""" for r in found]
    cur.execute(f"CREATE OR REPLACE TEMP VIEW series{suffix} AS SELECT * FROM {_series_from(cur)} AS s UNION ALL BY NAME "
                + " UNION ALL ".join(parts))
    cur.execute(f"CREATE OR REPLACE TEMP TABLE ratio_indicators AS SELECT * FROM {main('indicators')} LIMIT 0")
    names = dict(cur.execute(f"SELECT indicator_id, name FROM {main('indicators')}").fetchall())
    for r in found:
        mult = r["multiplier"]
        times = "" if mult == 1 else f" × {mult:g}"
        cur.execute("INSERT INTO ratio_indicators BY NAME SELECT ? AS indicator_id, ? AS name, ? AS description, '' AS synonyms, "
                    "'Your ratios' AS domain, ? AS unit, ? AS decimals, 'A' AS frequency, '' AS breakdowns, 'none' AS agg_method, "
                    "-1e300 AS bound_min, 1e300 AS bound_max, true AS default_on",
                    [r["id"], r["name"], r.get("description") or f"Your ratio: {names[r['numerator']]} ÷ {names[r['denominator']]}{times}.",
                     r.get("unit") or "", int(r.get("decimals", 2))])
    cur.execute(f"CREATE OR REPLACE TEMP VIEW indicators{suffix} AS SELECT * FROM {main('indicators')} UNION ALL BY NAME "
                "SELECT * FROM ratio_indicators")
    values = ", ".join(f"('{r['id']}', 'user', '{r['id']}', 1.0, 1, 'Worked out from your ratio')" for r in found)
    cur.execute(f"CREATE OR REPLACE TEMP VIEW indicator_sources{suffix} AS SELECT * FROM {main('indicator_sources')} UNION ALL BY NAME "
                f"SELECT * FROM (VALUES {values}) v(indicator_id, source_id, series, scale, rank, notes)")


_reuse = threading.local()


def _ratios_stamp():
    from worldmodel_contract import local
    try:
        st = (local.user_dir() / "ratios.json").stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _call_cursor():
    """cursor(), kept for the next query on the same request thread while nothing it shows has
    changed (the live build, the show_estimates setting, your ratios). Making one costs about 5 ms
    (it lays our estimates and your ratios over series), and a page's calls ask for dozens.
    Only the server's request threads keep one: they end after a few idle seconds, so a cursor
    never holds an old build open for long (background threads take a fresh cursor every time)."""
    if not threading.current_thread().name.startswith("AnyIO worker"):
        return cursor()
    key = (id(warehouse), id(warehouse.current().con), estimates_shown(), money_shown(), _ratios_stamp())
    got = getattr(_reuse, "kept", None)
    if got is not None and got[0] == key:
        return got[1]
    cur = cursor()
    _reuse.kept = (key, cur)
    return cur


def _fetch(cur, sql: str, params: list | None) -> list[dict]:
    rel = cur.execute(sql, params or [])
    cols = [d[0] for d in rel.description]
    return [dict(zip(cols, r)) for r in rel.fetchall()]


def rows(sql: str, params: list | None = None) -> list[dict]:
    """The rows of a query, as dicts. Fetched in full at once, so the cursor can serve the next query.
    Counted and timed for the Speed page while a call is being timed (speed.py)."""
    timing = speed.current()
    t = time.perf_counter() if timing is not None else 0.0
    cur = _call_cursor()
    try:
        out = _fetch(cur, sql, params)
    except duckdb.OutOfMemoryException:
        # While another program has the GPU paused, DuckDB is held to slim.PAUSED_DB; a big scan (the years each
        # indicator has, after a new build) can need more. It runs once more with the usual room rather than fail.
        if not _wh.MEMORY_LIMIT:
            raise
        _log.info("A query needed more than the %s DuckDB keeps to while the GPU is paused; running it again "
                  "with the usual room.", _wh.MEMORY_LIMIT)
        with _wh.more_room(warehouse.current()):
            out = _fetch(cur, sql, params)
    if timing is not None:
        timing.note(sql, (time.perf_counter() - t) * 1000)
    return out


def indicator_known(indicator_id: str) -> bool:
    """A stored indicator, or sector figures worked out when asked for (sector_measures.py)."""
    from worldmodel_contract import sector_measures
    if sector_measures.is_measure(indicator_id):
        return sector_measures.parse(indicator_id) is not None
    return bool(rows("SELECT 1 FROM indicators WHERE indicator_id = ?", [indicator_id]))


def split(s: str | None) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()] if s else []


_lh_cache: dict[tuple, object] = {}


def _build_id() -> str:
    return warehouse.current().path.stem


def _has_cities() -> bool:
    return bool(rows("SELECT 1 FROM information_schema.tables WHERE table_name = 'cities' AND table_schema = 'main'"))


def _has_table(name: str) -> bool:
    return bool(rows("SELECT 1 FROM information_schema.tables WHERE table_name = ? AND table_schema = 'main'", [name]))


_locks: dict[object, threading.Lock] = {}
_locks_lock = threading.Lock()


def lock_for(key) -> threading.Lock:
    """One lock per key: slow answers asked for by several calls at once are worked out by the
    first, while the others wait and then share what it kept."""
    with _locks_lock:
        if len(_locks) > 512:
            for k in [k for k, v in _locks.items() if not v.locked()]:
                del _locks[k]
        return _locks.setdefault(key, threading.Lock())


def _lh(key: tuple, make):
    """Answers that take a while (who ruled where, the factors), kept until the build changes and
    worked out by one call at a time (the Long history page asks for several at once)."""
    k = (_build_id(), *key)
    if k in _lh_cache:
        return _lh_cache[k]
    with lock_for(("lh", k)):
        if k not in _lh_cache:
            if len(_lh_cache) > 64:
                _lh_cache.clear()
            if key and key[0] in LH_NOT_KEPT:
                _lh_cache[k] = make()
            else:  # also kept on disk for this build, so a restart reads it back (prebuilt.py)
                from worldmodel_api import prebuilt

                _lh_cache[k] = prebuilt.kept(f"lh:{key!r}:{date.today().year}", k[0], make)
        return _lh_cache[k]


LH_NOT_KEPT = {"here"}  # any box on the map: too many to keep on disk
