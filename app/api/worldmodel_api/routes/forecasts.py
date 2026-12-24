"""Your predictions, crowd forecasts and the Outlook page."""

from __future__ import annotations

import csv
import io
import logging
import re
from typing import Literal

from fastapi import Body, HTTPException, Path, Query
from fastapi.responses import Response
import httpx

from worldmodel_contract import crowd as crowd_terms
from worldmodel_contract.schema import EVENT_KINDS
from worldmodel_api import ai, attention, core, crowd, outlook, predictions, releases, userdata
from worldmodel_api.core import _build_id, api, rows, split
from worldmodel_api.routes.basics import _wiki_facts, wiki_target


# ----------------------------------------------------------------------------- Predictions (your log, scorecard, base rates, watchlist)
def _pred_check() -> None:
    """Settle what the app can see, at most once per build (cheap, but every page asks)."""
    b = _build_id()
    if _pred_state.get("build") != b:
        _pred_state["build"] = b
        try:
            predictions.check(rows)
        except Exception:  # noqa: BLE001 - a bad entry never breaks the page
            pass


_pred_state: dict = {}


@api.get("/predictions")
def predictions_list(who: str | None = None, category: str | None = None, entity: str | None = None,
                     indicator: str | None = None, state: str | None = None):
    """Your log: every prediction with its state (open, due, settled) and score. Outcomes the app can
    see (an indicator's figure for the year, a crowd question's resolution) are filled in first."""
    _pred_check()
    items = predictions.listing({"who": who, "category": category, "entity": entity, "indicator": indicator, "state": state})
    everyone = predictions.items()
    return {"items": items, "who": sorted({p["who"] for p in everyone}), "categories": sorted({p["category"] for p in everyone if p.get("category")})}


@api.post("/predictions")
def predictions_add(p: dict = Body(..., examples=[{"question": "NZ inflation in 2026", "kind": "number", "value": 2.4, "low": 2,
                                                   "high": 3, "due": "2027-04-30", "indicator": "inflation", "entity": "NZL", "year": 2026}])):
    """Add a prediction: {question, kind (binary, number or date), who_kind (you, expert, app, crowd), who, link, made, due,
    chance | value, low, high, unit | date_call, window_days, category, tags, why, indicator, entity, year, crowd_key}."""
    try:
        return predictions.save(p)
    except ValueError as e:
        raise HTTPException(422, str(e))


@api.put("/predictions/{pred_id}")
def predictions_edit(pred_id: str, p: dict = Body(...)):
    try:
        return predictions.save(p, pred_id)
    except KeyError:
        raise HTTPException(404, f"no prediction {pred_id}")
    except ValueError as e:
        raise HTTPException(422, str(e))


@api.delete("/predictions/{pred_id}")
def predictions_delete(pred_id: str):
    if not predictions.delete(pred_id):
        raise HTTPException(404, f"no prediction {pred_id}")
    return {"deleted": pred_id}


@api.post("/predictions/{pred_id}/outcome")
def predictions_outcome(pred_id: str, body: dict = Body(..., examples=[{"actual": True}])):
    """How it turned out: {actual: true/false, a number or a date; null clears it}."""
    try:
        p = predictions.set_outcome(pred_id, body.get("actual"))
        return {**p, "score": predictions.score(p)}
    except KeyError:
        raise HTTPException(404, f"no prediction {pred_id}")
    except ValueError as e:
        raise HTTPException(422, str(e))


@api.get("/predictions/export.csv")
def predictions_csv():
    buf = io.StringIO()
    cols = ["id", "question", "kind", "who_kind", "who", "made", "due", "chance", "value", "low", "high", "unit", "date_call",
            "category", "indicator", "entity", "year", "crowd_key", "link", "why", "state", "outcome", "hit", "brier", "miss"]
    w = csv.writer(buf)
    w.writerow(cols)
    for p in predictions.listing():
        sc = p.get("score") or {}
        w.writerow([p.get(c) if c not in ("outcome", "hit", "brier", "miss") else
                    ((p.get("outcome") or {}).get("actual") if c == "outcome" else sc.get(c)) for c in cols])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=predictions.csv"})


@api.get("/predictions/scorecard")
def predictions_scorecard(category: str | None = None, entity: str | None = None, since: str | None = None):
    """One row per forecaster (you, experts, the app, each crowd site, your Metaculus accounts): hit rate,
    Brier score, typical miss, and calibration in tenths."""
    _pred_check()
    days = int(userdata.settings().get("crowd_score_days", 7))
    return {"score_days": days, "rows": predictions.scorecard(rows, category=category, entity=entity, since=since, score_days=days)}


@api.get("/predictions/due")
def predictions_due(days: int = Query(30, ge=1, le=365)):
    _pred_check()
    return predictions.due_soon(days)


@api.post("/predictions/draft")
def predictions_draft(body: dict = Body(..., examples=[{"url": "https://example.org/article"}])):
    """Draft an expert's prediction from a web page (or pasted text) with your local AI, for you to check."""
    s = userdata.settings()
    if not s.get("ai_enabled", True):
        raise HTTPException(422, "Local AI is off (Settings: Local AI)")
    text, url = (body.get("text") or "").strip(), (body.get("url") or "").strip()
    if url and not text:
        if not re.match(r"https?://", url):
            raise HTTPException(422, "Paste a link starting with http:// or https://")
        try:
            with httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "worldmodel (personal research)"}) as c:
                r = c.get(url)
                r.raise_for_status()
                text = predictions.page_text(r.text)
        except httpx.HTTPError as e:
            raise HTTPException(422, f"Could not read that page ({e.__class__.__name__}); paste its text instead")
    if len(text) < 80:
        raise HTTPException(422, "Not enough text to find a prediction in")
    model = ai.default_model(s, ai.models(s))
    if not model:
        raise HTTPException(422, "No local AI model is installed (Settings: Local AI)")
    try:
        with httpx.Client(timeout=300) as c:
            r = c.post(f"{ai.ollama_url(s)}/api/chat", json={"model": model, "stream": False, "format": "json",
                       "messages": [{"role": "user", "content": predictions.DRAFT_PROMPT.format(url=url or "pasted text", text=text[:12000])}],
                       "options": {"temperature": 0, "num_ctx": s["ai_context_tokens"]}})
            r.raise_for_status()
            answer = (r.json().get("message") or {}).get("content") or ""
    except httpx.HTTPError as e:
        raise HTTPException(502, f"The local AI did not answer ({e.__class__.__name__})")
    try:
        d = predictions.parse_draft(answer)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if url:
        d["link"] = url
    d["model"] = model
    return d


@api.get("/predictions/base-rates")
def base_rates_presets():
    return {"presets": predictions.PRESETS,
            "event_kinds": [{"kind": k, "label": v} for k, v in EVENT_KINDS.items() if k not in ("holiday", "user", "crisiswatch")]}


@api.get("/predictions/base-rate")
def base_rate(preset: str | None = None, event: str | None = None, indicator: str | None = None, if_op: str | None = None,
              if_value: float | None = None, then_op: str | None = None, then_value: float | None = None,
              within: int | None = Query(None, ge=1, le=50), entity: str | None = None, group: str | None = None,
              start: int = Query(1960, ge=1800, le=2030)):
    """How often something has happened before: a preset, or your own: an event kind per country-year
    (event=coup), or an indicator rule (indicator, if_op/if_value, then_op/then_value, within years)."""
    kind = "event" if event else "rule" if indicator else None
    if not (preset or kind):
        raise HTTPException(400, "give a preset, an event or an indicator")
    try:
        return predictions.base_rate(rows, preset, kind=kind, event=event, indicator=indicator, if_op=if_op, if_value=if_value,
                                     then_op=then_op, then_value=then_value, within=within, entity=entity, group=group, start=start)
    except KeyError:
        raise HTTPException(404, f"no preset {preset}")
    except (ValueError, TypeError) as e:
        raise HTTPException(422, f"Not enough to work out a base rate: {e}")


@api.get("/watchlist")
def watchlist_get():
    s = userdata.settings()
    return {"on": bool(s.get("watchlist_on", True)), "items": predictions.check_watch(rows, s.get("crowd_move_points", 10))}


@api.post("/watchlist")
def watchlist_add(w: dict = Body(..., examples=[{"kind": "indicator", "indicator": "inflation", "entity": "NZL", "op": "above", "threshold": 3}])):
    """Watch an indicator crossing a line, a crowd question moving, or an IMF forecast being revised."""
    try:
        return predictions.add_watch(w)
    except ValueError as e:
        raise HTTPException(422, str(e))


@api.delete("/watchlist/{watch_id}")
def watchlist_delete(watch_id: str):
    if not predictions.delete_watch(watch_id):
        raise HTTPException(404, f"no watch {watch_id}")
    return {"deleted": watch_id}


# ----------------------------------------------------------------------------- Crowd forecasts
@api.get("/crowd")
def crowd_list(site: str | None = None, category: str | None = None, country: str | None = None,
               status: str | None = "open", q: str | None = None, indicator: str | None = None, followed: bool = False,
               hidden: bool = False, sort: Literal["busy", "closing", "newest", "moved", "resolved"] = "busy",
               days: int = Query(7, ge=1, le=90), limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
               with_chance: bool = False, near_sure: bool = False):
    """Crowd questions matched to countries, indicators and categories, each with its chance now and how far
    it moved over `days` days. status: open, closed (waiting for the outcome), resolved (or empty for all). with_chance
    leaves out questions the site gave no chance for; no_chance counts those per site. Open questions under 3% or over 97%
    that did not move 5 points this week are left out and counted in hidden_sure, unless near_sure."""
    f = crowd_terms.load_follow()
    out = crowd.questions(rows, site=site, category=category, country=country, status=status or None, q=q, indicator=indicator,
                          follow=f["follow"], hide=f["hide"], only_followed=followed, show_hidden=hidden, sort=sort, days=days,
                          limit=limit, offset=offset, with_chance=with_chance, near_sure=near_sure)
    out["categories"] = crowd_terms.CATEGORIES
    out["sites"] = crowd_terms.SITES
    out["loaded"] = crowd.has_data(rows)
    return out


@api.get("/crowd/question")
def crowd_question(key: str):
    """One question: its record, chance over time (the site's own history and the app's saves), your
    Metaculus forecasts, comments, the same question on other sites, and events in its countries."""
    rec = crowd.question(rows, key)
    if rec is None:
        raise HTTPException(404, f"no question {key}")
    f = crowd_terms.load_follow()
    rec["followed"], rec["hidden"] = key in f["follow"], key in f["hide"]
    rec["predictions"] = [p for p in predictions.listing() if p.get("crowd_key") == key]
    return rec


@api.post("/crowd/follow")
def crowd_follow(body: dict = Body(..., examples=[{"key": "metaculus:123", "follow": True}])):
    """Follow or hide a question: {key, follow: bool} or {key, hide: bool}. Followed questions get their full
    history and comments read at the next refresh."""
    key = str(body.get("key") or "")
    if not re.fullmatch(r"(polymarket|metaculus|manifold):[\w-]{1,80}", key):
        raise HTTPException(422, "key is <site>:<id>")
    f = crowd_terms.load_follow()
    for name in ("follow", "hide"):
        if name in body:
            lst = [k for k in f[name] if k != key]
            if body[name]:
                lst.append(key)
            f[name] = lst
    crowd_terms.save_follow(f)
    return f


@api.get("/crowd/moves")
def crowd_moves(days: int = Query(7, ge=1, le=90), points: float | None = Query(None, ge=1, le=100), country: str | None = None):
    s = userdata.settings()
    f = crowd_terms.load_follow()
    return crowd.moves(rows, days=days, min_points=points or s.get("crowd_move_points", 10), countries=split(country) or None,
                       hide=f["hide"], limit=60)


@api.get("/crowd/events")
def crowd_events():
    """Events against predictions: did the crowd see resolved questions coming, and how early."""
    return crowd.events_vs(rows, int(userdata.settings().get("crowd_score_days", 7)))


@api.get("/crowd/country/{entity_id}")
def crowd_country(entity_id: str):
    """A country page's "What the crowd expects" card: its busiest open questions and ViEWS conflict forecasts."""
    out = crowd.country(rows, entity_id, hide=crowd_terms.load_follow()["hide"])
    out["pundits"] = crowd.pundit_country(rows, entity_id)
    return out


@api.get("/crowd/pundits")
def crowd_pundits(country: str | None = None, q: str | None = None, min_graded: int = Query(10, ge=0, le=10000),
                  sort: Literal["accuracy", "graded", "rank", "name", "pending"] = "accuracy", limit: int = Query(200, ge=1, le=2000)):
    """Pundits: named forecasters on Prediction Archive (pages saved by hand) with their hit rates, their open
    calls on your key countries (Settings > Discover) or on `country`, and calls graded lately."""
    s = userdata.settings()
    keys = [k for k in (s.get("discover_key_countries") or "").split(",") if k] or ["NZL", "AUS", "GBR", "USA"]
    return crowd.pundits(rows, countries=keys, country=country, q=q, min_graded=min_graded, sort=sort, limit=limit)


@api.get("/crowd/pundits/{predictor_id}")
def crowd_pundit(predictor_id: str):
    """One forecaster on Prediction Archive and every call of theirs held."""
    got = crowd.pundit(rows, predictor_id)
    if got is None:
        raise HTTPException(404, f"no forecaster {predictor_id}")
    return got


@api.get("/crowd/conflict")
def crowd_conflict():
    """ViEWS conflict forecasts by country for the next 12 months."""
    return crowd.conflict_map(rows)


# ----------------------------------------------------------------------------- Outlook
def _wh_version() -> str:
    o = core.warehouse.current()
    return f"{o.path}:{o.mtime}"


def _set(name: str, default=True) -> bool:
    return bool(userdata.settings().get(name, default))


@api.get("/outlook/recession")
def outlook_recession(entities: str | None = None):
    """The chance a recession starts within a year, for each country asked (default: the key countries),
    with its history, its recessions and what drives the latest reading."""
    ents = split(entities) or list(outlook.KEY)
    got = outlook.recession_odds(rows, ents, _wh_version())
    names = {r["entity_id"]: r["name"] for r in rows("SELECT entity_id, coalesce(short_name, name) AS name FROM entities")}
    for c in got["countries"]:
        c["name"] = names.get(c["entity"], c["entity"])
    return got


@api.get("/outlook/recession/all")
def outlook_recession_all():
    """Every country with a reading now, highest odds first (no histories)."""
    ents = [r["e"] for r in rows("SELECT DISTINCT entity_id AS e FROM series WHERE indicator_id = 'gdp_growth_q'")]
    got = outlook.recession_odds(rows, ents, _wh_version(), history_from=9999)
    names = {r["entity_id"]: r["name"] for r in rows("SELECT entity_id, coalesce(short_name, name) AS name FROM entities")}
    out = [{"entity": c["entity"], "name": names.get(c["entity"], c["entity"]), "odds": c["odds"], "month": c["month"],
            "model": c["model"], "in_recession": c["in_recession"]} for c in got["countries"] if c["odds"] is not None]
    return {"countries": sorted(out, key=lambda c: -c["odds"]), "models": got["models"]}


@api.get("/outlook/nowcast/{entity_id}")
def outlook_nowcast(entity_id: str):
    """This quarter's growth estimated before the official figure, with the method's track record."""
    return outlook.nowcast(rows, entity_id, _wh_version())


@api.get("/outlook/calendar")
def outlook_calendar(countries: str | None = None, days_back: int = 7, days_ahead: int = 42):
    """Data releases and rate decisions coming up (and the last week's), with the app's nowcast where it has one."""
    got = releases.calendar(_set("calendar_live"), split(countries) or list(outlook.KEY), days_back, days_ahead,
                            nowcasts=outlook.remembered())
    from worldmodel_api import econ_links
    try:
        econ_links.calendar_values(rows, got["items"])
    except Exception as exc:  # noqa: BLE001 - the calendar still shows without the figures
        got["notes"].append(f"Figures could not be added ({exc}).")
    return got


def _article(entity_id: str) -> str | None:
    t = wiki_target(entity_id)
    if not t or t.get("type") not in ("country", "historical_country"):
        return None
    return t.get("article") or t["name"]


@api.get("/attention/top")
def attention_top():
    """Countries among Wikipedia's most-read articles yesterday, and the key countries' own views."""
    on = _set("attention_on")
    countries = rows("SELECT entity_id, name, coalesce(short_name, name) AS short FROM entities WHERE type = 'country' AND valid_to IS NULL")
    facts = _wiki_facts([c["entity_id"] for c in countries])
    titles = {(facts.get(c["entity_id"], {}).get("article") or c["name"]): c["entity_id"] for c in countries}
    got = attention.top(titles, on)
    names = {c["entity_id"]: c["short"] for c in countries}
    for c in got["countries"]:
        c["name"] = names.get(c["entity"], c["entity"])
    key = []
    for e in outlook.KEY:
        a = _article(e)
        if a:
            r = attention.country(e, a, on)
            key.append({"entity": e, "name": names.get(e, e), **{k: r.get(k) for k in ("latest", "usual", "week_avg", "ratio", "spikes", "note")},
                        "points": r.get("points", [])[-30:]})
    return {**got, "key": key}


@api.get("/attention/jumps")
def attention_jumps(by: str = "day", min_views: int = attention.JUMP_MIN, falls: bool = False):
    """Countries whose Wikipedia article views moved most against their usual level (the last day,
    or the last seven days' average), above a floor of views so small countries do not swamp it."""
    countries = rows("SELECT entity_id, name, coalesce(short_name, name) AS short FROM entities WHERE type = 'country' AND valid_to IS NULL")
    facts = _wiki_facts([c["entity_id"] for c in countries])
    targets = {c["entity_id"]: (facts.get(c["entity_id"], {}).get("article") or c["name"]) for c in countries}
    got = attention.jumps(targets, _set("attention_on"), _set("attention_all_on"), "week" if by == "week" else "day",
                          max(0, min_views), falls)
    names = {c["entity_id"]: c["short"] for c in countries}
    for c in got["countries"]:
        c["name"] = names.get(c["entity"], c["entity"])
    return got


@api.get("/attention/{entity_id}")
def attention_country(entity_id: str):
    """How many people read the country's Wikipedia article each day over the last 90 days, and its spikes."""
    a = _article(entity_id)
    if not a:
        return {"entity": entity_id, "points": [], "note": "No Wikipedia article for this kind of place."}
    return attention.country(entity_id, a, _set("attention_on"))


# ----------------------------------------------------------------------------- forecast scores (back-tests and the running record)
def _scores():
    from worldmodel_api import forecast_scores as fs

    if fs.SCORES.q is None:
        fs.SCORES.configure(rows, _build_id, _wh_version, userdata.settings)
    return fs


@api.get("/forecast-scores")
def forecast_scores_part(part: str = Query("disease", description="disease, stat:<indicator>, nowcast, recession, fighting, coup, "
                                                                 "aftershock, fires, price or live")):
    """How good the app's forecasts have been: each made again from the past with only the figures there were
    then (a rolling-origin back-test) and scored against what came and against simple baselines; or, for
    `live`, the forecasts saved after each refresh scored as their figures come in. Worked out in the
    background after each new build: {status: working} until ready, then {status: ready, result}."""
    fs = _scores()
    if part.startswith("stat:"):
        ind = part[5:]
        if not re.fullmatch(r"[a-z0-9_]{1,80}", ind) or not rows("SELECT 1 FROM indicators WHERE indicator_id = ?", [ind]):
            raise HTTPException(404, f"no indicator {ind}")
    elif part not in ("disease", "nowcast", "recession", *fs.EM.FAMILIES, "live"):
        raise HTTPException(422, "part must be disease, stat:<indicator>, nowcast, recession, fighting, coup, aftershock, fires, price or live")
    return fs.SCORES.ask(part)


@api.get("/forecast-scores/signals")
def forecast_signals():
    """Early warning signs saved per country and day (GPS jamming, military planes, internet outages, news):
    days kept per signal and the countries most above their own usual this week."""
    from worldmodel_api import signals

    return signals.summary()


@api.get("/forecast-scores/league")
def forecast_scores_league():
    """Every kind of forecast on one line, best first: checks, skill against the better plain guess, how often what came
    fell inside the 80% range, and how many of its measures beat that guess."""
    return {"rows": _scores().SCORES.league()}


@api.get("/forecast-scores/state")
def forecast_scores_state():
    """Which parts of the scores are ready for this build, which is being worked out and which wait."""
    fs = _scores()
    return {**fs.SCORES.state(), "defaults": list(fs.PARTS_DEFAULT), "stat_default": list(fs.STAT_DEFAULT),
            "horizons": fs.HORIZONS, "horizon_unit": fs.HORIZON_UNIT, "baselines": fs.BASE_NAMES}


# ----------------------------------------------------------------------------- every prediction in one list (Coming up, Look back)
def calls_list(keys: list[str], follow: list[str], done: dict, teams_on: bool, progress=None) -> dict:
    """Every call with its state, grade and note (calls.everything) and the names: the list behind Predictions."""
    from worldmodel_api import busy
    from worldmodel_api import calls as C

    if progress:
        busy.telling(lambda step: progress(0, 1, step))
    try:
        names = {r["e"]: r["n"] for r in rows("SELECT entity_id AS e, coalesce(short_name, name) AS n FROM entities")}
        return {**C.everything(rows, _wh_version(), names, keys, follow, done, teams_on=teams_on), "names": names}
    finally:
        busy.telling(None)


def _calls() -> tuple[dict, list[str], dict]:
    """All calls (the app's saved forecasts, your log, crowd questions on key countries), worked out once per
    build, file change and day."""
    from datetime import date as _date

    from worldmodel_api import calls as C

    _pred_check()
    s = userdata.settings()
    keys = [k for k in (s.get("discover_key_countries") or "").split(",") if k]
    follow = crowd_terms.load_follow()["follow"]
    fs = _scores()
    done = dict(fs.SCORES.done)
    try:  # Newsdesk's storyline chances kept beside the app's (the list is worked out again when they change)
        from worldmodel_api import newsdesk as ND

        ND.sync_forecasts(s)
    except Exception:  # noqa: BLE001 - never stops the list
        logging.getLogger(__name__).warning("Newsdesk forecasts not synced", exc_info=True)
    key = (_build_id(), C.stamp(), _date.today().isoformat(), tuple(keys), len(follow), tuple(sorted(done)),
           bool(s.get("calls_teams", True)))

    def work() -> dict:
        from worldmodel_api import busy, offload

        # In the helper program beside the API (offload.py): minutes of Python work that, run here, slowed every page.
        return offload.run(calls_list, keys, follow, done, bool(s.get("calls_teams", True)),
                           progress=lambda _d, _o, step="": busy.step(step))
    got = C.cached(key, work, keep=(key[0], key[1][1:3], key[2], key[3], key[4], key[6]))
    C.apply_notes(got)
    return got, keys, s


def _place(place: str) -> str:
    if place not in ("key", "all") and not re.fullmatch(r"[A-Z0-9_-]{2,20}", place):
        raise HTTPException(422, "place is key, all or a country id")
    return place


@api.get("/calls/coming")
def calls_coming(place: str = Query("key", description="key (your key countries), all, or a country id"),
                 topic: str | None = None, who: Literal["app", "crowd", "expert", "you", "team", "ai", "news"] | None = None,
                 hide_weak: bool | None = Query(None, description="default: Settings > Forecasts"),
                 per_lane: int = Query(12, ge=1, le=200)):
    """Forecasts > Coming up: every open call in four lanes (next 48 hours, this week, this month, further ahead),
    the latest call on each question only, furthest from the usual first, each with its grade."""
    from worldmodel_api import calls as C

    got, keys, s = _calls()
    hw = s.get("calls_hide_weak", True) if hide_weak is None else hide_weak
    out = C.coming(got["calls"], place=_place(place), keys=keys, topic=topic, who=who, hide_weak=hw, per_lane=per_lane)
    return {**out, "keys": keys, "topics": C.TOPICS, "names": got["names"], "hide_weak": hw, "updating": C.updating()}


@api.get("/calls/back")
def calls_back(place: str = Query("key"), topic: str | None = None, who: Literal["app", "crowd", "expert", "you", "team", "ai", "news"] | None = None,
               outcome: Literal["right", "wrong", "waiting", "settled"] | None = None, days: int | None = Query(90, ge=1, le=36500),
               sort: Literal["surprise", "newest", "noted"] = "surprise", limit: int = Query(200, ge=1, le=2000),
               cause: str | None = Query(None, description="only misses tagged with this cause: units, stale, surprise, bug, data, other")):
    """Forecasts > Look back: calls that came due, with what was thought, what happened, right or wrong, the
    reasons kept at the time and your lesson note. Biggest surprise first (confident and wrong)."""
    from datetime import date as _date

    from worldmodel_api import calls as C

    got, keys, _s = _calls()
    out = C.look_back(got["calls"], place=_place(place), keys=keys, topic=topic, who=who, outcome=outcome, days=days,
                      sort=sort, today=_date.today(), limit=limit, cause=cause)
    groups = {c["group"] for c in got["calls"] if _place_ok_any(c, place, keys)}
    pats = [p for p in got["patterns"] if p["group"] in groups]
    return {**out, "patterns": pats[:12], "topics": C.TOPICS, "names": got["names"], "keys": keys,
            "held": _held(days, place, keys, got["names"]), "cause_names": _causes()}


def _causes() -> dict:
    from worldmodel_api import forecast_checks as FC
    return FC.CAUSES


def _held(days: int | None, place: str, keys: list[str], names: dict) -> list[dict]:
    """Forecasts the guard checks held back (not kept), newest first."""
    from datetime import date as _date
    from datetime import timedelta as _td

    from worldmodel_api import calls as C
    since = (_date.today() - _td(days=days)).isoformat() if days else ""
    out = []
    for r in _scores().held(since=since):
        if place == "key" and keys and r["entity"] not in keys and r["entity"] not in ("world",):
            continue
        if place not in ("key", "all") and r["entity"] != place:
            continue
        out.append({**r, "who": C.FAMILY_WHO.get(r["family"], "App"), "name": names.get(r["entity"], r["entity"])})
    return out[:100]


def _place_ok_any(c: dict, place: str, keys: list[str]) -> bool:
    from worldmodel_api import calls as C
    return C._place_ok(c, place, keys)


@api.get("/calls/briefing")
def calls_briefing():
    """The Briefing's prediction block: the app's five calls this month furthest from usual, and what came due in
    the last seven days (right, wrong, waiting)."""
    from datetime import date as _date

    from worldmodel_api import calls as C

    got, keys, s = _calls()
    if not s.get("calls_briefing", True):
        return {"off": True}
    return {**C.briefing(got["calls"], keys, s.get("calls_hide_weak", True), _date.today()), "names": got["names"]}


@api.get("/calls/entity/{entity_id}")
def calls_entity(entity_id: str, limit: int = Query(8, ge=1, le=50)):
    """A country page's Coming up strip: its open calls across every topic, furthest from usual first, and its
    record (calls that came due, right and wrong)."""
    from datetime import date as _date

    from worldmodel_api import calls as C

    got, keys, s = _calls()
    c = C.coming(got["calls"], place=_place(entity_id), keys=keys, topic=None, who=None,
                 hide_weak=s.get("calls_hide_weak", True), per_lane=limit)
    opened = sorted((x for ln in c["lanes"] for x in ln["calls"]), key=lambda x: (x.get("due") or ""))
    opened.sort(key=lambda x: -(x.get("news") or 0))
    back = C.look_back(got["calls"], place=entity_id, keys=keys, topic=None, who=None, outcome=None, days=None,
                       sort="newest", today=_date.today(), limit=5)
    return {"entity_id": entity_id, "calls": opened[:limit], "hidden_weak": c["hidden_weak"],
            "record": {k: back[k] for k in ("total", "right", "wrong", "waiting")}, "recent": back["calls"]}


@api.get("/calls/series")
def calls_series(indicator: str = Query(..., pattern=r"^[a-z0-9_]{1,80}$"), entity: str = Query(..., pattern=r"^[A-Z0-9_-]{2,20}$")):
    """The app's saved yearly forecasts of one figure for one country (chart rings: past calls against what came),
    the latest call on each year from each year it was made, and the forecast's grade."""
    got, _keys, _s = _calls()
    cs = [c for c in got["calls"] if c["src"] == "model" and c["family"] == "stat" and c["measure"] == indicator
          and c["entity"] == entity]
    g = got["grades"].get(f"stat:{indicator}")
    return {"calls": [{k: c.get(k) for k in ("id", "origin", "target", "horizon", "value", "lo", "hi", "actual", "result", "made")}
                      for c in cs], "grade": g}


def _call(call_id: str) -> dict:
    got, _keys, _s = _calls()
    c = next((c for c in got["calls"] if c["id"] == call_id), None)
    if c is None:
        raise HTTPException(404, f"no call {call_id}")
    return c


TROUBLE = ("downturn", "recession", "currency_crash", "crisis", "coup", "protest_wave", "fighting", "fighting_start", "quake")


def trouble_about() -> dict:
    """What each Trouble ahead column predicts, from what, and where its research note is."""
    return {
        "downturn": {"what": "The chance the economy shrinks next year (yearly GDP growth below zero).",
                     "from": "Last year's growth, the world's growth, inflation and the country's own record (World Bank, IMF).",
                     "research": "forecast.downturn.g"},
        "recession": {"what": "The chance a recession (two quarters of falling GDP) starts within 12 months, for countries with quarterly figures.",
                      "from": "Pooled logit on the yield curve, interest rate changes, leading indicators and share prices, beside the New York Fed's probit for the US.",
                      "research": "forecast.recession.model"},
        "currency_crash": {"what": "The chance the currency loses a quarter of its value against the US dollar at some point in the next 12 months.",
                           "from": "Its fall over the last year, consumer prices, the inflation and currency, export price, recession and fuel pressures, and a crash in the 5 years before (monthly exchange rates). Shown only while its back-test beats the base rate.",
                           "research": "pressure.inflation_fx"},
        "crisis": {"what": "The chance Crisis Group's CrisisWatch rates the country Deteriorated next month.",
                   "from": "Its CrisisWatch record and deaths in fighting (Crisis Group, UCDP, ACLED).", "research": "forecast.crisis.det"},
        "coup": {"what": "The chance of a coup attempt (successful or not) within 12 months.",
                 "from": "Attempts in the last 5 years and since 1950, income per person and last year's growth (Powell and Thyne).",
                 "research": "forecast.coup.recent"},
        "protest_wave": {"what": "The chance of a protest wave within 3 months: a month with twice the country's usual protests and riots, and 10 more.",
                         "from": "Protests now and over 3 months against usual (ACLED), inflation and currency, food and fuel prices, recession, elections and coups. Shown only while its back-test beats the base rate.",
                         "research": "pressure.protests"},
        "fighting": {"what": "Deaths in fighting next month.",
                     "from": "Last month, the month before and the year's average (UCDP, ACLED), plus any pressures that make its back-test better.",
                     "research": "forecast.fighting.last"},
        "fighting_start": {"what": "The chance fighting starts (25 or more deaths within 6 months) where there were fewer than 10 deaths in the year before.",
                           "from": "Pressures high now, fighting next door, staple food prices, drought, income, farm jobs, groups shut out of power and fighting in the last 10 years.",
                           "research": "forecast.fighting_start.past"},
        "quake": {"what": "The chance of a magnitude 6+ quake in or near the country next month.", "from": "Its own record of big quakes (USGS).",
                  "research": None},
    }


@api.get("/outlook/trouble")
def outlook_trouble(since: int = Query(30, ge=0, le=800)):
    """Trouble ahead in every country: the app's latest open calls of each kind of trouble, one row per country:
    the chance its economy shrinks next year (every country with yearly growth), a recession starting within 12
    months (countries with quarterly figures), CrisisWatch rating it Deteriorated next month, a coup attempt
    within 12 months, deaths in fighting next month and a big quake nearby. Each with its model's grade, and
    (since > 0) how far it moved since that many days ago, with the biggest moves and their main reason."""
    from worldmodel_api import forecast_scores as FS
    from worldmodel_api import trouble as T

    got, keys, s = _calls()
    best: dict[tuple[str, str], dict] = {}
    for c in got["calls"]:
        if c["src"] != "model" or c["family"] not in TROUBLE or c["state"] != "open" or not c.get("entity"):
            continue
        k = (c["entity"], c["family"])
        if k not in best or (c.get("origin") or "", c.get("made") or "") > (best[k].get("origin") or "", best[k].get("made") or ""):
            best[k] = c
    cells, moves, newest, why = {}, [], {}, {}
    try:
        kept = FS.trouble_calls()
        newest = T.latest(kept)
        why = T.reasons(newest)
        if since:
            cells, moves = T.changes(kept, since, float(s.get("trouble_min_change", 3) or 3))
    except Exception as exc:  # noqa: BLE001 - the table still shows without the changes
        logging.getLogger(__name__).warning("trouble changes: %s", exc)
    by: dict[str, dict] = {}
    for (e, fam), c in best.items():
        row = by.setdefault(e, {"entity": e, "name": got["names"].get(e, e), "key": e in keys})
        n = newest.get((e, fam))
        if n is not None and n["origin"] == c.get("origin"):  # the same month's call, moved since by revised figures
            c = dict(c, value=n["value"], lo=n.get("lo"), hi=n.get("hi"))
        row[fam] = {"value": c["value"], "lo": c.get("lo"), "hi": c.get("hi"), "usual": c.get("usual"), "target": c.get("target"),
                    "id": c["id"], "kind": c.get("kind"), "unit": c.get("unit"), "grade": c["grade"]["key"], "grade_label": c["grade"]["label"],
                    "grade_text": c["grade"]["text"], "reasons": why.get((e, fam), []),
                    **({"was": cells[(e, fam)]} if (e, fam) in cells else {})}
    rows_ = sorted(by.values(), key=lambda r: (not r["key"], -((r.get("downturn") or {}).get("value") or 0)))
    for m in moves:
        m["name"] = got["names"].get(m["entity"], m["entity"])
    try:
        from worldmodel_api import stress
        sn = {r["entity_id"]: r["score"] for r in stress.STRESS.get(rows, _build_id())["countries"]}
        for r in rows_:
            r["stress"] = sn.get(r["entity"])
    except Exception as exc:  # noqa: BLE001 - the table still shows without the stress column
        logging.getLogger(__name__).info("trouble stress column: %s", exc)
    return {"rows": rows_, "kinds": list(TROUBLE), "about": trouble_about(), "since": since, "min_change": float(s.get("trouble_min_change", 3) or 3), "moves": [m for m in moves if m["entity"] in by][:8]}


@api.get("/outlook/trouble/past")
def outlook_trouble_past():
    """Each country's own record of each kind of trouble, from the figures the models learn from: how often, the last
    time, the worst, and a strip (yearly, or monthly over the last ten years) to draw."""
    from worldmodel_api import trouble as T

    got, keys, _s = _calls()
    ents = [r["e"] for r in rows("SELECT entity_id AS e FROM entities WHERE type = 'country'")]
    pst = T.past(rows, _wh_version(), ents)
    out = [{"entity": e, "name": got["names"].get(e, e), "key": e in keys, **p} for e, p in pst.items() if p]
    out.sort(key=lambda r: (not r["key"], r["name"]))
    return {"rows": out, "kinds": list(TROUBLE)}


@api.get("/outlook/trouble/story/{entity_id}")
def outlook_trouble_story(entity_id: str = Path(..., pattern=r"^[A-Z0-9_-]{2,20}$")):
    """One country's trouble, then and now: for each kind, its past, the forecast's line over time (real calls, and a
    back-cast from today's model before them, unless switched off) and each change with why it moved and what else
    happened in the country between the two calls."""
    from worldmodel_api import forecast_scores as FS
    from worldmodel_api import trouble as T

    s = userdata.settings()
    got, _keys, _s = _calls()
    return {"entity": entity_id, "name": got["names"].get(entity_id, entity_id),
            "kinds": T.story(rows, _wh_version(), entity_id, FS.trouble_calls(entity=entity_id),
                             backcast_on=bool(s.get("trouble_backcast", True)), news=bool(s.get("trouble_news", True))),
            "backcast_on": bool(s.get("trouble_backcast", True))}


@api.get("/outlook/nz-nowcasts")
def outlook_nz_nowcasts(months: int = Query(36, ge=12, le=120)):
    """New Zealand nowcasts: overseas visitor arrivals from international flights landing, and goods exports and
    imports by sea from tonnes through NZ ports, for the months Stats NZ has not published yet; each with its
    back-test against the simple guess (same month last year, grown as the last three months grew)."""
    from worldmodel_api import nz_nowcasts as NZ

    return NZ.overview(rows, months)


@api.get("/calls/calibration")
def calls_calibration():
    """When each forecaster said X%, how often it happened: its chance calls that came due in ten bins, per model, crowd
    site, team and person (10 or more checked), and each chance model's back-test with the correction learned from it."""
    got, _keys, _s = _calls()
    fs = _scores()
    back = []
    for part, res in fs.SCORES.done.items():
        cal = ((res or {}).get("result") or {}).get("calibration") if isinstance(res, dict) else None
        if cal:
            back.append({"family": part, "label": (res.get("result") or {}).get("label") or part, **cal})
    return {"record": got["calibration"], "backtest": sorted(back, key=lambda r: r["family"])}


@api.get("/calls/disagree")
def calls_disagree(place: str = Query("all"), limit: int = Query(20, ge=1, le=200)):
    """Where forecasts disagree: open questions answered by several voices (the app, the IMF, OECD and World Bank,
    ViEWS, the New York Fed) whose answers sit furthest apart, with the team call and each voice."""
    from worldmodel_api import calls as C
    from worldmodel_api import teams as T

    got, keys, _s = _calls()
    pool = [c for c in got["calls"] if C._place_ok(c, _place(place), keys)]
    return {"calls": T.disagreements(pool, limit), "names": got["names"]}


@api.get("/calls/health")
def calls_health():
    """Forecast health: for each kind of forecast, when it last made a call, how many are open, waiting and checked,
    whether its back-test is ready (or failed), where its grade comes from, how many calls the guard checks held,
    and whether it looks stale (no new call for longer than it should go)."""
    from worldmodel_api import calls as C

    got, _keys, s = _calls()
    fs = _scores()
    return C.health(got["calls"], got["grades"], fs.kept(), fs.held(), fs.SCORES.state(), s)


# Before /calls/{call_id}, which would otherwise catch /calls/you-vs.
@api.get("/calls/you-vs")
def calls_you_vs():
    """Your own calls (made with Make a call on a chart, or typed in the log) against the app's, the experts' and the
    AI's on the same question: who came closer, once the figure is out."""
    from worldmodel_api import calls as C

    got, _keys, _s = _calls()
    return C.you_vs(got["calls"])


@api.get("/calls/{call_id}")
def calls_one(call_id: str = Path(..., pattern=r"^[mpcet][0-9a-f]{6,20}$")):
    """One call with its grade, reasons, outcome and note."""
    return _call(call_id)


@api.get("/calls/{call_id}/then")
def calls_then(call_id: str = Path(..., pattern=r"^[mpcet][0-9a-f]{6,20}$")):
    """Then and now: the figures around a call (up to when it was made, and since) with the call and its range."""
    from worldmodel_api import calls as C

    c = _call(call_id)
    return {"call": c, **C.then_and_now(rows, _wh_version(), c)}


@api.put("/calls/{call_id}/note")
def calls_note(call_id: str = Path(..., pattern=r"^[mpcet][0-9a-f]{6,20}$"), body: dict = Body(..., examples=[{"note": "Missed the port strike"}])):
    """Your lesson note on a call (an empty note removes it). Kept in call_notes.json in your user folder."""
    from worldmodel_api import calls as C

    _call(call_id)
    return C.set_note(call_id, body.get("note", ""), body.get("cause"))


# ----------------------------------------------------------------------------- AI forecaster (local model)
def _ai_model(model: str | None, s: dict) -> str:
    if not s.get("ai_enabled", True):
        raise HTTPException(409, "Local AI is switched off (Settings: Local AI).")
    if model:
        return model
    try:
        got = ai.default_model(s, ai.models(s))
    except httpx.HTTPError as exc:
        raise HTTPException(502, ai._ollama_problem(exc, s))
    if not got:
        raise HTTPException(409, "No model installed in Ollama. Install one, for example: ollama pull qwen3:32b")
    return got


@api.get("/ai-forecast/state")
def ai_forecast_state():
    """The AI forecaster: the job running now (if any), web searches left today and the settings it uses."""
    from worldmodel_api import ai_forecast as AF

    s = userdata.settings()
    return {"running": AF.JOBS.running(), "search": AF.search_left(s),
            "settings": {k: s.get(k) for k in ("ai_forecast_runs", "ai_forecast_rounds", "ai_forecast_web",
                                               "ai_forecast_brave_daily", "ai_forecast_sees_others", "ai_model")}}


@api.post("/ai-forecast")
def ai_forecast_start(call_id: str | None = Body(None, pattern=r"^[mpcet][0-9a-f]{6,20}$"), crowd_key: str | None = Body(None, max_length=120),
                      model: str | None = Body(None, max_length=120), runs: int | None = Body(None, ge=1, le=7),
                      web: bool | None = Body(None)):
    """Ask the local model to forecast one of the app's questions (a call on Coming up, or a crowd question). Runs in
    the background: poll /ai-forecast/jobs/{id}. When done, the forecast is in your predictions log as "AI (local)"."""
    from worldmodel_api import ai_forecast as AF

    s = userdata.settings()
    if call_id:
        got, _keys, _s = _calls()
        c = next((c for c in got["calls"] if c["id"] == call_id), None)
        if c is None:
            raise HTTPException(404, f"no call {call_id}")
        if c["src"] == "log":
            raise HTTPException(409, "That is already a call in your log; pick the app's, an expert's or the crowd's.")
        sub = AF.subject_from_call(c, got["names"])
    elif crowd_key:
        qs = rows("""SELECT question_key, title, closes, countries, category, kind FROM crowd_questions WHERE question_key = ?""",
                  [crowd_key]) if _has_crowd() else []
        if not qs or qs[0]["kind"] != "binary":
            raise HTTPException(404, "no such yes/no crowd question")
        r = qs[0]
        ents = [e for e in (r["countries"] or "").split(",") if e]
        sub = {"question": r["title"], "kind": "chance", "due": str(r["closes"])[:10] if r["closes"] else None,
               "entity": ents[0] if ents else None, "entity_name": ents[0] if ents else None, "measure": None,
               "crowd_key": crowd_key, "usual": None, "topic": r["category"], "others": []}
    else:
        raise HTTPException(422, "Give call_id or crowd_key")
    if not sub.get("due") and not sub.get("year"):
        raise HTTPException(409, "That question has no due date to score it on.")
    m = _ai_model(model, s)

    def job(say, _stop):
        got = AF.forecast(rows, sub, model=m, s=s, runs=runs, web=web, say=say)
        p = AF.save(sub, got)
        say("Saved to your predictions log as AI (local)")
        return {"prediction": p, "final": got["final"], "tries": got["tries"], "used": got["used"], "model": m}
    try:
        return AF.JOBS.start("forecast", sub["question"], job)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


def _has_crowd() -> bool:
    try:
        rows("SELECT 1 FROM crowd_questions LIMIT 1")
        return True
    except Exception:  # noqa: BLE001
        return False


@api.get("/ai-forecast/jobs/{job_id}")
def ai_forecast_job(job_id: str = Path(..., pattern=r"^[0-9a-f]{10}$")):
    from worldmodel_api import ai_forecast as AF

    try:
        return AF.JOBS.view(job_id)
    except KeyError:
        raise HTTPException(404, "no such job (the API may have restarted)")


@api.post("/ai-forecast/jobs/{job_id}/stop")
def ai_forecast_stop(job_id: str = Path(..., pattern=r"^[0-9a-f]{10}$")):
    """Stop a past-question test after the question it is on (a single forecast finishes its tries)."""
    from worldmodel_api import ai_forecast as AF

    try:
        return AF.JOBS.stop(job_id)
    except KeyError:
        raise HTTPException(404, "no such job")


@api.get("/ai-forecast/list")
def ai_forecast_list(limit: int = Query(100, ge=1, le=2000)):
    """The AI forecaster's calls, newest first, each with its tries (forecaster and critic rounds) and evidence,
    and how it turned out where it has."""
    from worldmodel_api import ai_forecast as AF

    by_id = {p["id"]: p for p in predictions.items()}
    out = []
    for t in AF.transcripts(limit):
        p = by_id.get(t["id"])
        out.append({**t, "outcome": (p or {}).get("outcome"), "due": (p or {}).get("due"), "deleted": p is None})
    return {"items": out}


@api.post("/ai-forecast/pastcast")
def ai_forecast_pastcast(cutoff: str = Body(..., pattern=r"^\d{4}-\d{2}(-\d{2})?$"), n: int = Body(20, ge=1, le=200),
                         model: str | None = Body(None, max_length=120), runs: int = Body(1, ge=1, le=5)):
    """Test the AI on past questions: yes/no crowd questions created after the model's training cut-off that have
    closed. Asked two weeks before each closed, with no web or news, and scored against the crowd then."""
    from datetime import date as _date

    from worldmodel_api import ai_forecast as AF

    s = userdata.settings()
    m = _ai_model(model, s)
    cut = _date.fromisoformat(cutoff if len(cutoff) == 10 else cutoff + "-01")
    if not AF.past_questions(rows, cut, 1):
        raise HTTPException(409, f"No closed yes/no crowd questions created after {cut.isoformat()} yet. Load crowd forecasts "
                                 "(refresh.bat) or give an earlier cut-off.")
    try:
        return AF.JOBS.start("pastcast", f"{m} on past questions after {cut.isoformat()}",
                             lambda say, stop: AF.pastcast(rows, model=m, cutoff=cut, n=n, s=s, runs=runs, say=say, stop=stop))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@api.get("/ai-forecast/pastcasts")
def ai_forecast_pastcasts():
    from worldmodel_api import ai_forecast as AF

    return {"runs": AF.pastcasts()}
