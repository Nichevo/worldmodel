"""What every area of the API shares: the router the calls hang on, the warehouse, a cursor
that also sees your ratios as indicators, and small helpers used across areas."""

from __future__ import annotations

import re
import threading
import time

from dotenv import load_dotenv
from fastapi import APIRouter

from worldmodel_api import speed, userdata
from worldmodel_api.jsonroute import JSONRoute
from worldmodel_api.warehouse import Warehouse

load_dotenv()
API_VERSION = "1"
HEADLINE = ["pop_total", "pop_growth_rate", "tfr", "median_age", "life_expectancy", "pop_share_65_plus",
            "net_migration", "gdp_growth", "gdp_usd", "gdp_per_capita_usd", "inflation"]
# Every area module in routes/ adds its calls here. JSONRoute: answers made into JSON on the call's own
# worker thread, so a big one never holds up the server's main thread (see jsonroute.py).
api = APIRouter(prefix="/api/v1", route_class=JSONRoute)
warehouse = Warehouse()  # tests swap it: read it as core.warehouse, never import the name
AFTER_WRITE: list = []  # callables run after every POST, PUT or DELETE (see main._AfterWrite)


def cursor():
    """A cursor on the warehouse that also sees your ratios as indicators (see _ratio_views) and,
    unless the setting show_estimates is off, our estimates (see _estimate_view)."""
    cur = warehouse.cursor()
    _estimate_view(cur)
    found = userdata.ratios()
    if found:
        _ratio_views(cur, found)
    return cur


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


def _estimate_view(cur) -> None:
    """Show our estimates as part of series, unless the setting show_estimates is off."""
    src = _series_from(cur)
    if src.startswith("("):
        cur.execute(f"CREATE OR REPLACE TEMP VIEW series AS SELECT * FROM {src} AS s")


def _ratio_views(cur, found: list[dict]) -> None:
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
    cur.execute(f"CREATE OR REPLACE TEMP VIEW series AS SELECT * FROM {_series_from(cur)} AS s UNION ALL BY NAME "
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
    cur.execute(f"CREATE OR REPLACE TEMP VIEW indicators AS SELECT * FROM {main('indicators')} UNION ALL BY NAME "
                "SELECT * FROM ratio_indicators")
    values = ", ".join(f"('{r['id']}', 'user', '{r['id']}', 1.0, 1, 'Worked out from your ratio')" for r in found)
    cur.execute(f"CREATE OR REPLACE TEMP VIEW indicator_sources AS SELECT * FROM {main('indicator_sources')} UNION ALL BY NAME "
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
    key = (id(warehouse), id(warehouse.current().con), estimates_shown(), _ratios_stamp())
    got = getattr(_reuse, "kept", None)
    if got is not None and got[0] == key:
        return got[1]
    cur = cursor()
    _reuse.kept = (key, cur)
    return cur


def rows(sql: str, params: list | None = None) -> list[dict]:
    """The rows of a query, as dicts. Fetched in full at once, so the cursor can serve the next query.
    Counted and timed for the Speed page while a call is being timed (speed.py)."""
    timing = speed.current()
    t = time.perf_counter() if timing is not None else 0.0
    cur = _call_cursor()
    rel = cur.execute(sql, params or [])
    cols = [d[0] for d in rel.description]
    out = [dict(zip(cols, r)) for r in rel.fetchall()]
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
            _lh_cache[k] = make()
        return _lh_cache[k]
