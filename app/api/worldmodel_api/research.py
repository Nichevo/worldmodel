"""Research notes: what studies say about a forecast input, a pressure, a condition or a page (contract
catalogues/research.yaml), and beside it the app's own result where it has one.

A note's `ours` names a key; RESOLVERS turns it into {text, value, lo, hi, n, unit, href}. A resolver is found by
the key itself first, then by its first part ("pressure", "condition"), so a new kind of result is one line here.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from worldmodel_contract import research as R

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]


def _pressures(q: Q, build: str, key: str) -> dict | None:
    from worldmodel_api import pressures as P
    return P.ours(P.panel(q, build), build, key)


RESOLVERS: dict[str, Callable[[Q, str, str], dict | None]] = {
    "pressure": _pressures,
    "condition": _pressures,
}


def register(key: str, fn: Callable[[Q, str, str], dict | None]) -> None:
    """Add a resolver for a key, or for every key starting with `key.`."""
    RESOLVERS[key] = fn


def ours(q: Q, build: str, key: str) -> dict | None:
    fn = RESOLVERS.get(key) or RESOLVERS.get(key.split(".", 1)[0])
    if not fn:
        return None
    try:
        return fn(q, build, key)
    except Exception as exc:  # noqa: BLE001 - a note without the app's own figure still shows the studies
        log.info("research ours %s: %s", key, exc)
        return None


def notes(q: Q, build: str, keys: list[str], with_ours: bool = True) -> dict[str, dict]:
    """{asked key: note} for the keys that have one; `ours` filled in where the app has a result."""
    out = {}
    for k in keys:
        n = R.note(k)
        if not n:
            continue
        ok = n.get("ours")
        out[k] = {**n, "ours_key": ok, "ours": ours(q, build, ok) if (ok and with_ours) else None}
    return out


# ----------------------------------------------------------------------------- the app's own results
_own_cache: dict[tuple[str, str], dict | None] = {}


_own_busy: dict[tuple[str, str], threading.Event] = {}
_own_lock = threading.Lock()
_own_work = threading.Lock()  # one back-test at a time: several at once only slow each other
OWN_WAIT = 3.0  # seconds a note waits for the app's own figure; after that it shows without it this time


def _cached(key: str, build: str, make: Callable[[], dict | None]) -> dict | None:
    """The app's own figure for a note, worked out once per build on a thread of its own: the back-tests behind
    them take minutes on the full data, and every page with a research note used to run them inside its request."""
    ck = (key, build)
    with _own_lock:
        if ck in _own_cache:
            return _own_cache[ck]
        ev = _own_busy.get(ck)
        if ev is None:
            ev = _own_busy[ck] = threading.Event()
            threading.Thread(target=_work_out, args=(ck, make, ev), daemon=True, name="research-ours").start()
    ev.wait(OWN_WAIT)
    with _own_lock:
        return _own_cache.get(ck)


def _work_out(ck: tuple[str, str], make: Callable[[], dict | None], ev: threading.Event) -> None:
    try:
        with _own_work:
            got = make()
    except Exception as exc:  # noqa: BLE001 - the note shows without it
        log.info("research ours %s: %s", ck[0], exc)
        got = None
    with _own_lock:
        if len(_own_cache) > 64:
            _own_cache.clear()
        _own_cache[ck] = got
        _own_busy.pop(ck, None)
    ev.set()


def _pct(v: float | None) -> str:
    return "?" if v is None else f"{100 * v:.0f}%"


def _recession(q: Q, build: str, key: str) -> dict | None:
    from worldmodel_api import forecast_scores as FS

    def make():
        t = FS.recession_backtest(q, build, {})
        row = next((r for r in (t or {}).get("pooled", []) if r.get("group") == "all" and r.get("n")), None)
        if not row or row.get("brier") is None:
            return None
        skill = row.get("skill")
        text = (f"Back-tested on {row['n']:,} country-months over the last {t.get('years')} years, refitting the model each time on what "
                f"was known then: a Brier score of {row['brier']:.3f} against {row['base_brier']:.3f} for the usual rate alone"
                f" ({'better' if (skill or 0) > 0 else 'no better'}, a skill of {_pct(skill)}). Before the {row.get('events', 0)} recessions "
                f"that came it gave on average {_pct(row.get('mean_p_events'))}; before months with none, {_pct(row.get('mean_p_none'))}.")
        return {"text": text, "value": skill, "n": row["n"], "unit": "skill", "href": "/predictions?tab=record&model=recession"}
    return _cached(key, build, make)


def _nowcast(q: Q, build: str, key: str) -> dict | None:
    from worldmodel_api import forecast_scores as FS

    def make():
        t = FS.nowcast_backtest(q, build, {})
        row = next((r for r in (t or {}).get("pooled", []) if r.get("group") == "all" and r.get("n")), None)
        if not row or row.get("mae") is None:
            return None
        prev = (row.get("base") or {}).get("prev") or {}
        text = (f"Over {row['n']} quarters it was off by {row['mae']:.2f} points on average"
                + (f", against {prev['mae']:.2f} for simply repeating last quarter's growth" if prev.get("mae") is not None else "")
                + (f"; the official figure fell inside its range {_pct(row.get('cover'))} of the time." if row.get("cover") is not None else "."))
        return {"text": text, "value": row["mae"], "n": row["n"], "unit": "points", "href": "/predictions?tab=record&model=nowcast"}
    return _cached(key, build, make)


def credit_before_crises(credit: dict[str, dict[int, float]], starts: dict[str, list[int]], span: int = 3) -> dict | None:
    """The rise in private credit (points of GDP) over the `span` years before each banking crisis started, against the
    same rise in years not followed by one within three years. Medians, so a few huge booms do not decide it."""
    def rise(c: dict[int, float], y: int) -> float | None:
        a, b = c.get(y - 1), c.get(y - 1 - span)
        return None if a is None or b is None else a - b
    before, other = [], []
    for e, c in credit.items():
        bad = set()
        for y in starts.get(e, []):
            bad.update(range(y - 2, y + 1))
            if (r := rise(c, y)) is not None:
                before.append(r)
        for y in c:
            if y not in bad and (r := rise(c, y)) is not None:
                other.append(r)
    if len(before) < 5 or len(other) < 20:
        return None

    def median(v: list[float]) -> float:
        v = sorted(v)
        return v[len(v) // 2] if len(v) % 2 else (v[len(v) // 2 - 1] + v[len(v) // 2]) / 2
    big = median(other) + 5
    return {"n": len(before), "before": median(before), "other": median(other),
            "share_big_before": sum(r >= big for r in before) / len(before), "share_big_other": sum(r >= big for r in other) / len(other)}


def _debt(q: Q, build: str, key: str) -> dict | None:
    def make():
        cr = q("""SELECT entity_id AS e, year(period_start) AS y, avg(value) AS v FROM series
                  WHERE indicator_id = 'private_credit_gdp' AND value IS NOT NULL GROUP BY 1, 2""", [])
        ev = q("""SELECT entity_id AS e, year(start_date) AS y FROM events
                  WHERE source_id = 'crisis_history' AND kind = 'crisis' AND subkind IN ('banking', 'systemic')""", [])
        credit: dict[str, dict[int, float]] = {}
        for r in cr:
            credit.setdefault(r["e"], {})[int(r["y"])] = float(r["v"])
        starts: dict[str, list[int]] = {}
        for r in ev:
            if r["y"] is not None:
                starts.setdefault(r["e"], []).append(int(r["y"]))
        got = credit_before_crises(credit, starts)
        if not got:
            return None
        text = (f"Before {got['n']} banking crises in your data, private credit had risen {got['before']:.1f} points of GDP (median) over "
                f"the three years before, against {got['other']:.1f} in other years; a rise over 5 points more than usual came before "
                f"{_pct(got['share_big_before'])} of crises and {_pct(got['share_big_other'])} of other years.")
        return {"text": text, "value": got["before"] - got["other"], "n": got["n"], "unit": "points of GDP", "href": "/crises"}
    return _cached(key, build, make)


def _which_first(q: Q, build: str, key: str) -> dict | None:
    from worldmodel_api import relationships as RL

    def make():
        d = RL._load(build)
        meta = d.get("meta")
        if not meta:
            return None
        fdr = float((meta.get("settings") or {}).get("relations_fdr") or 0.05)
        first = sum(1 for r in d["pairs"] if r.get("first"))
        tested = int(meta.get("pairs_tested") or 0)
        text = (f"The last scan tested {tested:,} pairs and marked {first:,} as \"one comes first\". It already raises the bar for "
                f"the number of tests (false discovery rate {fdr:g}), so about {fdr * first:,.0f} of those may still be luck; and a "
                "lead is not proof of cause.")
        return {"text": text, "value": first, "n": tested, "unit": "pairs", "href": "/relationships"}
    return _cached(key, build, make)


RESOLVERS.update({
    "forecast.recession.model": _recession,
    "forecast.nowcast.model": _nowcast,
    "page.long.debt_cycle": _debt,
    "page.relationships.which_first": _which_first,
})


# ----------------------------------------------------------------------------- the research library
# Where a place key stands in the app: the first matching prefix gives its words and link (the rest of the key fills {}).
PLACES: list[tuple[str, str, str | None, str]] = [
    # prefix, label, href, area
    ("forecast.recession.", "Forecasts > Recession odds", "/outlook?tab=recession", "Forecasting"),
    ("forecast.nowcast.", "Forecasts > Nowcasts", "/outlook?tab=nowcasts", "Forecasting"),
    ("forecast.fighting", "Forecasts > Trouble ahead (fighting)", "/outlook?tab=trouble", "War and unrest"),
    ("forecast.coup.", "Forecasts > Trouble ahead (coups)", "/outlook?tab=trouble", "War and unrest"),
    ("forecast.crisis.", "Forecasts > Trouble ahead (CrisisWatch)", "/outlook?tab=trouble", "War and unrest"),
    ("forecast.downturn.", "Forecasts > Trouble ahead (downturns)", "/outlook?tab=trouble", "Forecasting"),
    ("forecast.quake.", "Forecasts > Trouble ahead (quakes)", "/outlook?tab=trouble", "Nature and climate"),
    ("forecast.aftershock.", "Forecasts > Track record (aftershocks)", "/predictions?tab=record&model=aftershock", "Nature and climate"),
    ("forecast.disease.", "Disease > forecasts", "/disease", "Forecasting"),
    ("forecast.whatif.", "Forecasts > Population what-if", "/forecasts?tab=whatif", "People"),
    ("forecast.projections.", "Forecasts > Official forecasters", "/forecasts?tab=track", "Forecasting"),
    ("forecast.stat.", "Forecasts > Statistical forecast", "/forecasts?tab=stat", "Forecasting"),
    ("forecast.price.", "Forecasts > Track record (prices)", "/predictions?tab=record&model=price", "Forecasting"),
    ("forecast.crowd.", "Forecasts > Questions by topic", "/crowd?tab=topics", "Forecasting"),
    ("forecast.", "Forecasts > Track record", "/predictions?tab=record", "Forecasting"),
    ("pressure.", "Wars > What comes before fighting ({})", "/wars?tab=pressures", "War and unrest"),
    ("condition.", "Wars > What comes before fighting ({})", "/wars?tab=pressures", "War and unrest"),
    ("page.crowd.pundits", "Forecasts > Pundits", "/crowd?tab=pundits", "Forecasting"),
    ("page.crowd.", "Forecasts > Questions by topic", "/crowd?tab=topics", "Forecasting"),
    ("page.predictions.", "Forecasts > Track record", "/predictions?tab=record", "Forecasting"),
    ("page.forecasts.", "Forecasts > Population what-if", "/forecasts?tab=whatif", "Forecasting"),
    ("page.outlook.base_rates", "Forecasts > Base rates", "/predictions?tab=base", "Forecasting"),
    ("page.outlook.", "Forecasts > Trouble ahead", "/outlook?tab=trouble", "Forecasting"),
    ("page.long.", "Long history > Big cycles", "/long?tab=bigcycles", "Money and crises"),
    ("page.country.debt_cycles", "Country page > Debt cycles", None, "Money and crises"),
    ("page.crises.", "Shocks and crises > Financial crises", "/crises", "Money and crises"),
    ("page.debt.", "Debt", "/topic/debt", "Money and crises"),
    ("episode.", "Episodes > {}", "/episodes/{}", "Money and crises"),
    ("page.stress.", "Stress now", "/stress", "Scores we make"),
    ("page.city_stress.", "Cities > City stress", "/cities?view=stress", "Scores we make"),
    ("page.scorecard.", "Scorecard", "/scorecard", "Scores we make"),
    ("page.alike.", "Forecasts > Synthetic comparison", "/forecasts?tab=synth", "Methods"),
    ("page.relationships.", "Relationships", "/relationships", "Methods"),
    ("page.discover.", "Discover", "/discover", "Methods"),
    ("page.sureness.lights", "Satellite > Night lights", "/spotting?tab=lights", "How sure"),
    ("page.sureness.", "How sure marks", None, "How sure"),
    ("layer.", "Map layer: {}", "/", "Nature and climate"),
    ("story.", "Stories > {}", "/stories/{}", "Stories and topics"),
    ("topic.", "Topic: {}", "/topic/{}", "Stories and topics"),
    ("indicator.", "Indicator: {}", "/indicator/{}", "Stories and topics"),
    ("term.", "Glossary: {}", "/glossary#{}", "Stories and topics"),
    ("page.learn.", "Learn", "/learn", "Stories and topics"),
    ("page.inventions.", "Inventions", "/inventions", "Stories and topics"),
    ("page.space.", "Solar system > Earth orbit", "/space?view=orbit", "Nature and climate"),
    ("page.sectors.", "Sectors", "/sectors", "Stories and topics"),
    ("page.", "{}", None, "Other"),
]
AREAS = ("Forecasting", "War and unrest", "Money and crises", "Scores we make", "Methods", "How sure", "Nature and climate",
         "People", "Stories and topics", "Other")


_titles: dict[str, str] | None = None


def _title(prefix: str, rest: str) -> str | None:
    """Episode and story titles from their catalogues, so the library says "The 2008 crisis", not "gfc"."""
    global _titles
    if _titles is None:
        from worldmodel_contract import catalogue as C
        _titles = {}
        try:
            _titles |= {f"episode.{e['id']}": e.get("title") or e["id"] for e in C.episodes()["episodes"]}
            _titles |= {f"story.{s['id']}": s.get("name") or s["id"] for s in C.connections()["stories"]}
        except Exception as exc:  # noqa: BLE001 - plain ids still work
            log.info("research titles: %s", exc)
    return _titles.get(prefix + rest)


def place(key: str) -> dict:
    for prefix, label, href, area in PLACES:
        if key.startswith(prefix):
            rest = key[len(prefix):].split(".")[0] if prefix.endswith(".") else ""
            words = _title(prefix, rest) or rest.replace("_", " ").replace("-", " ")
            return {"key": key, "label": label.replace("{}", words or key), "href": href.replace("{}", rest) if href else None,
                    "area": area}
    return {"key": key, "label": key, "href": None, "area": "Other"}


def library(check: dict | None = None) -> dict:
    """Every study, what it found, and every claim and place in the app that uses it; with the monthly link check."""
    st, cl = R.studies(), R.claims()
    used: dict[str, list[dict]] = {k: [] for k in st}
    for main, c in cl.items():
        places = [place(k) for k in [main, *(c.get("also") or [])]]
        for ref in c.get("studies") or []:
            if ref.get("id") in used:
                used[ref["id"]].append({"key": main, "claim": c.get("claim", ""), "says": ref.get("says", "supports"),
                                        "places": [{k: p[k] for k in ("key", "label", "href")} for p in places]})
    works = (check or {}).get("works") or {}
    out = []
    for sid, s in st.items():
        areas = [place(u["key"])["area"] for u in used[sid]]
        area = max(AREAS, key=lambda a: (areas.count(a), -AREAS.index(a))) if areas else "Other"
        w = works.get(sid)
        out.append({**{k: s.get(k) for k in ("id", "who", "year", "title", "where", "kind", "url", "doi", "free", "finding", "numbers",
                                              "covers", "caveat", "updated")}, "area": area, "used": used[sid], "check": w})
    out.sort(key=lambda s: (-(s.get("year") or 0), s["id"]))
    return {"studies": out, "areas": [a for a in AREAS if any(s["area"] == a for s in out)], "claims": len(cl),
            "places": len(R.keys()), "checked": (check or {}).get("checked")}
