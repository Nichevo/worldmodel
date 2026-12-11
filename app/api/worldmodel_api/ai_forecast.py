"""The AI forecaster: a local model (Ollama) makes its own forecast on a question, the way the stronger bots in
forecasting contests do.

For each question it gathers evidence (the figures behind it, the base rate, similar questions that already
closed and how they came out, recent news on the country, and one capped web search), then runs several separate
tries. In each try a forecaster writes a forecast from the base rate up, and a critic that has not seen the
forecaster's thinking before checks it for misread questions, wrong dates, ignored base rates and overconfidence;
the forecaster revises until the critic agrees or the rounds run out. The middle answer of the tries is kept and
saved to the predictions log as "AI (local)", where it is scored like any other forecaster.

The past-question test asks it questions that were created after the model's training cut-off and have since
closed (no web or news, only what was known then), and scores it against the crowd's chance at the same time.

Runs only when asked (a click), in a background job whose steps the page shows as they happen."""

from __future__ import annotations

import json
import logging
import re
import secrets
import statistics
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Callable

import httpx

from worldmodel_contract import crowd

from worldmodel_api import ai, predictions, userdata

log = logging.getLogger(__name__)
Q = Callable[..., list[dict]]
WHO = "AI (local)"
TRANSCRIPTS = "ai_forecasts.json"
PASTCASTS = "ai_pastcast.json"
MAX_TRANSCRIPTS = 2000
MAX_JOBS = 30

FORECASTER = (
    "You are a careful forecaster. You answer one question about the future with a forecast that will be scored "
    "against what happens. Work like the best human forecasters:\n"
    "1. Read the question and its due date exactly. What has to happen, by when, for it to count?\n"
    "2. Start from the outside view: the base rate (how often things like this happen; how the figure usually moves).\n"
    "3. Adjust for the specifics in the evidence, step by step, and say how much each moves you.\n"
    "4. Mind the time left: with little time, the status quo usually holds.\n"
    "5. Avoid extreme answers without overwhelming evidence; chances under 3% or over 97% are rarely right.\n"
    "Use only the evidence given and well-known general knowledge; never invent figures, dates or news.\n"
)
CRITIC = (
    "You are a sharp reviewer of forecasts. You did not write the forecast below. Check it for mistakes that "
    "would cost points: misreading what counts or the due date; ignoring or misusing the base rate; claims not in "
    "the evidence; double-counting the same point; overconfidence (too close to 0% or 100%, or a range too narrow) "
    "or underconfidence; arithmetic slips; units. If it is sound, agree. If not, say what is wrong and give the "
    "forecast you would make."
)
CHANCE_SCHEMA = {"type": "object", "properties": {
    "reasoning": {"type": "string"}, "base_rate": {"type": "string"}, "chance": {"type": "number"}},
    "required": ["reasoning", "chance"]}
NUMBER_SCHEMA = {"type": "object", "properties": {
    "reasoning": {"type": "string"}, "base_rate": {"type": "string"}, "value": {"type": "number"},
    "low": {"type": "number"}, "high": {"type": "number"}}, "required": ["reasoning", "value", "low", "high"]}
CRITIC_SCHEMA = {"type": "object", "properties": {
    "verdict": {"type": "string", "enum": ["agree", "revise"]}, "problems": {"type": "array", "items": {"type": "string"}},
    "suggested": {"type": "number"}}, "required": ["verdict", "problems"]}
STOP = {"the", "a", "an", "of", "in", "on", "by", "to", "for", "will", "be", "is", "at", "or", "and", "than", "before",
        "after", "with", "its", "it", "this", "that", "what", "which", "who", "how", "does", "do", "any", "more", "less",
        "from", "as", "end", "2024", "2025", "2026", "2027", "2028"}


# ----------------------------------------------------------------------------- the question
def subject_from_call(c: dict, names: dict[str, str] | None = None) -> dict:
    """The question one of the app's calls answers (model, expert, team or crowd), for the AI to answer too."""
    names = names or {}
    kind = "chance" if c["kind"] == "chance" else "number"
    family = c.get("family")
    if family == "team":  # answer the question the team answers: its yearly figure, fighting or recession
        family = {"team:fighting": "fighting", "team:recession": "recession"}.get(c.get("group") or "", "stat")
    year = None
    t = str(c.get("target") or "")
    if family in ("stat", "expert") and len(t) == 4 and t.isdigit():
        year = int(t)
    return {"question": c["question"], "kind": kind, "due": c.get("due"), "entity": c.get("entity"),
            "entity_name": names.get(c.get("entity") or "", c.get("entity")), "measure": c.get("measure"),
            "unit": c.get("unit"), "target": c.get("target"), "family": family, "year": year,
            "crowd_key": c.get("crowd_key") if c.get("src") == "crowd" else None,
            "usual": c.get("usual"), "usual_label": c.get("usual_label"), "call_id": c.get("id"),
            "topic": c.get("topic"), "others": _others(c)}


def _others(c: dict) -> list[str]:
    """Other forecasters' answers on the same question (shown to the AI only when Settings say so)."""
    def fmt(v):
        return f"{100 * v:.0f}%" if c["kind"] == "chance" else f"{v:.4g}"
    out = []
    if isinstance(c.get("value"), (int, float)):
        out.append(f"{c.get('who') or 'The app'}: {fmt(c['value'])}")
    for m in c.get("members") or []:
        if isinstance(m.get("value"), (int, float)) and m.get("who") != c.get("who"):
            out.append(f"{m['who']}: {fmt(m['value'])}")
    return out


# ----------------------------------------------------------------------------- evidence
def _words(title: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9'-]{2,}", (title or "").lower()) if w not in STOP}


def similar_closed(q: Q, question: str, before: date, n: int = 10) -> list[dict]:
    """Crowd questions like this one that closed before `before`, with how they came out (the base rate)."""
    ws = sorted(_words(question), key=len, reverse=True)[:4]
    if not ws:
        return []
    cond = " OR ".join(["lower(title) LIKE ?"] * len(ws))
    try:
        got = q(f"""SELECT title, site, resolution, closes FROM crowd_questions
                    WHERE resolution IN ('yes', 'no') AND kind = 'binary' AND closes < ? AND ({cond})
                    ORDER BY closes DESC LIMIT 3000""", [before.isoformat(), *[f"%{w}%" for w in ws]])
    except Exception:  # noqa: BLE001 - warehouses without crowd tables
        return []
    mine = _words(question)
    scored = []
    for r in got:
        theirs = _words(r["title"])
        j = len(mine & theirs) / max(1, len(mine | theirs))
        if j >= 0.25 and r["title"].strip().lower() != question.strip().lower():
            scored.append((j, r))
    scored.sort(key=lambda x: -x[0])
    return [{**r, "closes": str(r["closes"])[:10], "alike": round(j, 2)} for j, r in scored[:n]]


def figures(q: Q, measure: str | None, entity: str | None, as_of: date, n: int = 16) -> list[dict]:
    if not measure or not entity:
        return []
    try:
        return q("""SELECT strftime(period_start, '%Y-%m-%d') AS period, freq, value, source_id AS source FROM series
                    WHERE indicator_id = ? AND entity_id = ? AND breakdown = '' AND variant = 'central' AND status = 'E'
                      AND period_start <= ? AND value IS NOT NULL
                    QUALIFY row_number() OVER (PARTITION BY period_start ORDER BY source_id) = 1
                    ORDER BY period_start DESC LIMIT ?""", [measure, entity, as_of.isoformat(), n])
    except Exception:  # noqa: BLE001
        return []


def _news(entity: str | None, as_of: date) -> list[dict]:
    if not entity:
        return []
    try:
        from worldmodel_api import news
        return news.about(entity, (as_of - timedelta(days=30)).isoformat(), as_of.isoformat(), limit=15)
    except Exception:  # noqa: BLE001
        return []


def _brave_left(s: dict) -> int:
    cap = int(s.get("ai_forecast_brave_daily") or 0)
    used = int(((userdata._read_json("ai_search_usage.json", {}) or {}).get("forecast") or {})
               .get(datetime.now(timezone.utc).strftime("%Y-%m-%d"), 0))
    return max(0, cap - used)


def _count_forecast_search() -> None:
    with ai._lock:
        data = userdata._read_json("ai_search_usage.json", {}) or {}
        days = data.setdefault("forecast", {})
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        days[today] = int(days.get(today, 0)) + 1
        userdata._write_json("ai_search_usage.json", data)


def search_left(s: dict | None = None) -> dict:
    s = s or userdata.settings()
    ok, why = ai.search_ready(s)
    left = _brave_left(s) if s["ai_search_engine"] == "brave" else None
    return {"ready": ok and (left is None or left > 0), "why": why or ("" if left is None or left > 0 else
            f"The AI forecaster's {s['ai_forecast_brave_daily']} Brave searches for today are used (Settings: Local AI)."),
            "left_today": left, "daily": s.get("ai_forecast_brave_daily")}


def evidence(q: Q, sub: dict, s: dict, *, as_of: date | None = None, web: bool = False, news_on: bool = True,
             model: str = "", say: Callable[[str], None] = lambda _m: None) -> tuple[list[dict], dict]:
    """The evidence parts [{label, text}] the forecaster reads, and what was used (for the record)."""
    as_of = as_of or date.today()
    parts, used = [], {"as_of": as_of.isoformat()}
    if sub.get("usual") is not None:
        if sub["kind"] == "chance":
            parts.append({"label": "Base rate", "text": f"How often this kind of thing happens (the app's simple guess): "
                          f"{100 * sub['usual']:.1f}%."})
        else:
            parts.append({"label": "Simple guess", "text": f"The simple guess ({sub.get('usual_label') or 'usual'}): "
                          f"{sub['usual']:.4g} {sub.get('unit') or ''}".strip()})
    fig = figures(q, sub.get("measure"), sub.get("entity"), as_of)
    if fig:
        used["figures"] = len(fig)
        parts.append({"label": f"Figures for {sub.get('entity_name') or sub.get('entity')} ({sub.get('measure')}, unit {sub.get('unit') or 'as stored'})",
                      "text": "\n".join(f"{r['period']}: {r['value']:.4g} ({r['source']})" for r in reversed(fig))})
    if sub["kind"] == "chance":
        sim = similar_closed(q, sub["question"], as_of)
        if sim:
            yes = sum(1 for r in sim if r["resolution"] == "yes")
            used["similar"] = len(sim)
            parts.append({"label": "Similar questions that already closed",
                          "text": f"{yes} of {len(sim)} came out yes.\n" +
                          "\n".join(f"- {r['title']} ({r['site']}, closed {r['closes']}): {r['resolution']}" for r in sim)})
    if news_on:
        items = _news(sub.get("entity"), as_of)
        if items:
            used["news"] = len(items)
            parts.append({"label": f"Recent news on {sub.get('entity_name') or sub.get('entity')}",
                          "text": "\n".join(f"- {(i.get('date') or '')[:10]} {i['headline']} ({i.get('outlet') or i['source']})" for i in items)})
    if sub.get("others") and s.get("ai_forecast_sees_others"):
        parts.append({"label": "Other forecasters on this question", "text": "\n".join(sub["others"])})
    if web:
        left = search_left(s)
        if left["ready"]:
            try:
                query = ai.write_query(sub["question"], model, s)
                say(f"Searching the web: {query}")
                res = ai.web_search(query, s)
                if s["ai_search_engine"] == "brave":
                    _count_forecast_search()
                used["web"] = {"query": query, "results": res}
                if res:
                    parts.append({"label": "Web search results", "text": "\n".join(
                        f"[{i + 1}] {r['title']}: {r['snippet']} ({r['url']})" for i, r in enumerate(res))})
            except (ai.SearchLimit, httpx.HTTPError) as exc:
                say(f"Web search skipped: {exc}")
        else:
            say(f"Web search skipped: {left['why']}")
    return parts, used


# ----------------------------------------------------------------------------- talking to the model
def _chat(model: str, s: dict, system: str, user: str, schema: dict, timeout: float = 600) -> dict:
    with ai._client(timeout) as c:
        r = c.post(f"{ai.ollama_url(s)}/api/chat", json={
            "model": model, "stream": False, "format": schema,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": ai._options(s, temperature=max(0.5, float(s.get("ai_temperature") or 0.3)))})
        if r.status_code >= 400:
            raise RuntimeError(ai._ollama_error_text(r))
        text = ai.strip_thinking((r.json().get("message") or {}).get("content") or "")
    return parse_json(text)


def parse_json(text: str) -> dict:
    """The JSON object in a model's reply (also when wrapped in a code block or with words around it)."""
    text = (text or "").strip()
    for cand in (text, *re.findall(r"\{.*\}", text, flags=re.S)):
        try:
            got = json.loads(cand)
            if isinstance(got, dict):
                return got
        except ValueError:
            continue
    m = re.search(r"(\d+(?:\.\d+)?)\s*%", text)
    return {"reasoning": text[:4000], **({"chance": float(m.group(1))} if m else {})}


def _chance(v) -> float | None:
    if not isinstance(v, (int, float)):
        return None
    v = float(v) / 100 if v > 1 else float(v)
    return min(0.99, max(0.01, v)) if 0 <= v <= 1 else None


def _brief(sub: dict) -> str:
    want = ("Give the chance (0 to 100) that the answer is yes." if sub["kind"] == "chance" else
            f"Give your best guess of the figure{' in ' + sub['unit'] if sub.get('unit') else ''} and an 80% range "
            "(low and high, so that 8 times in 10 the real figure lands inside).")
    return (f"Today is {sub.get('as_of') or date.today().isoformat()}.\nQuestion: {sub['question']}\n"
            f"Due (when it is settled): {sub.get('due') or 'not given'}\n{want}")


def _ev_text(parts: list[dict]) -> str:
    return "\n\n".join(f"## {p['label']}\n{p['text']}" for p in parts) or "(no evidence found; use the base rate in general)"


def _answer(sub: dict, got: dict) -> dict | None:
    if sub["kind"] == "chance":
        p = _chance(got.get("chance"))
        return None if p is None else {"chance": p}
    v, lo, hi = got.get("value"), got.get("low"), got.get("high")
    if not all(isinstance(x, (int, float)) for x in (v, lo, hi)):
        return None
    lo, hi = min(lo, hi), max(lo, hi)
    return {"value": float(v), "low": float(min(lo, v)), "high": float(max(hi, v))}


def _fmt(sub: dict, a: dict) -> str:
    if sub["kind"] == "chance":
        return f"{100 * a['chance']:.0f}%"
    return f"{a['value']:.4g} (80% range {a['low']:.4g} to {a['high']:.4g})"


def one_try(sub: dict, parts: list[dict], model: str, s: dict, rounds: int, say: Callable[[str], None]) -> dict:
    """One try: the forecaster's forecast, then critic and revision rounds until the critic agrees."""
    schema = CHANCE_SCHEMA if sub["kind"] == "chance" else NUMBER_SCHEMA
    brief, ev = _brief(sub), _ev_text(parts)
    got = _chat(model, s, FORECASTER, f"{brief}\n\nEvidence:\n{ev}\n\nReply in JSON.", schema)
    ans = _answer(sub, got)
    steps = [{"who": "forecaster", "said": ans, "reasoning": str(got.get("reasoning") or "")[:4000],
              "base_rate": str(got.get("base_rate") or "")[:600]}]
    if ans is None:
        raise ValueError("The model gave no usable forecast")
    say(f"Forecaster: {_fmt(sub, ans)}")
    for _ in range(max(0, rounds - 1)):
        crit = _chat(model, s, CRITIC, f"{brief}\n\nEvidence:\n{ev}\n\nThe forecast: {_fmt(sub, ans)}\n"
                     f"Its reasoning: {steps[-1]['reasoning']}\n\nReply in JSON.", CRITIC_SCHEMA)
        probs = [str(p)[:400] for p in (crit.get("problems") or []) if str(p).strip()][:6]
        agree = str(crit.get("verdict") or "").lower().startswith("agree") or not probs
        steps.append({"who": "critic", "agree": agree, "problems": probs, "suggested": crit.get("suggested")})
        if agree:
            say("Critic: agrees")
            break
        say(f"Critic: {probs[0] if probs else 'revise'}")
        got = _chat(model, s, FORECASTER, f"{brief}\n\nEvidence:\n{ev}\n\nYour forecast was {_fmt(sub, ans)}. A reviewer "
                    "raised these problems:\n" + "\n".join(f"- {p}" for p in probs) +
                    "\n\nWeigh each fairly (the reviewer can be wrong), then give your revised forecast. Reply in JSON.", schema)
        new = _answer(sub, got)
        if new is None:
            break
        ans = new
        steps.append({"who": "forecaster", "said": ans, "reasoning": str(got.get("reasoning") or "")[:4000]})
        say(f"Forecaster revised: {_fmt(sub, ans)}")
    return {"answer": ans, "steps": steps}


def combine(sub: dict, answers: list[dict]) -> dict:
    """The middle of the tries (median), with how far apart they were."""
    if sub["kind"] == "chance":
        ps = [a["chance"] for a in answers]
        return {"chance": statistics.median(ps), "spread": round(max(ps) - min(ps), 3)}
    vs = [a["value"] for a in answers]
    return {"value": statistics.median(vs), "low": statistics.median(a["low"] for a in answers),
            "high": statistics.median(a["high"] for a in answers), "spread": round(max(vs) - min(vs), 6)}


def forecast(q: Q, sub: dict, *, model: str, s: dict, runs: int | None = None, rounds: int | None = None,
             web: bool | None = None, as_of: date | None = None, news_on: bool = True,
             say: Callable[[str], None] = lambda _m: None) -> dict:
    runs = int(runs or s.get("ai_forecast_runs") or 3)
    rounds = int(rounds or s.get("ai_forecast_rounds") or 4)
    web = bool(s.get("ai_forecast_web", True)) if web is None else web
    sub = {**sub, "as_of": (as_of or date.today()).isoformat()}
    say("Gathering evidence")
    parts, used = evidence(q, sub, s, as_of=as_of, web=web, news_on=news_on, model=model, say=say)
    tries, errors = [], []
    for i in range(runs):
        say(f"Try {i + 1} of {runs}")
        try:
            tries.append(one_try(sub, parts, model, s, rounds, say))
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            errors.append(str(exc)[:300])
            say(f"Try {i + 1} failed: {exc}")
            if isinstance(exc, httpx.ConnectError):
                break
    if not tries:
        raise RuntimeError(errors[0] if errors else "No tries worked")
    final = combine(sub, [t["answer"] for t in tries])
    say(f"Middle of {len(tries)} tries: {_fmt(sub, final)}")
    return {"final": final, "tries": tries, "errors": errors, "evidence": parts, "used": used, "model": model,
            "runs": runs, "rounds": rounds}


def _why(sub: dict, got: dict) -> str:
    first = next((st for t in got["tries"] for st in t["steps"] if st["who"] == "forecaster"), {})
    revised = sum(1 for t in got["tries"] for st in t["steps"][1:] if st["who"] == "forecaster")
    agreed = sum(1 for t in got["tries"] if any(st.get("agree") for st in t["steps"]))
    head = (f"{got['model']}: middle of {len(got['tries'])} tries ({_spread(sub, got['final'])}); critic agreed in {agreed}, "
            f"{revised} revision{'s' if revised != 1 else ''}. ")
    return (head + (first.get("reasoning") or ""))[:2000]


def _spread(sub: dict, f: dict) -> str:
    if sub["kind"] == "chance":
        return f"tries {100 * f['spread']:.0f} points apart"
    return f"tries up to {f['spread']:.3g} apart"


def save(sub: dict, got: dict) -> dict:
    """Keep the AI's call in the predictions log (scored like any other forecaster) and its transcript."""
    f = got["final"]
    due = sub.get("due") or (f"{sub['year']}-12-31" if sub.get("year") else None)
    if not due:
        raise ValueError("The question has no due date")
    data = {"question": sub["question"], "kind": "binary" if sub["kind"] == "chance" else "number", "who_kind": "ai",
            "who": WHO, "ai_model": got["model"], "made": date.today().isoformat(), "due": str(due)[:10],
            "category": sub.get("topic"), "why": _why(sub, got), "unit": sub.get("unit"),
            "indicator": sub.get("measure") if sub.get("year") else None, "entity": sub.get("entity"),
            "year": sub.get("year"), "crowd_key": sub.get("crowd_key"),
            "about": {"family": sub.get("family"), "measure": sub.get("measure"), "entity": sub.get("entity"),
                      "target": sub.get("target"), "call_id": sub.get("call_id")} if sub.get("family") and not sub.get("crowd_key") else None,
            "link": f"/predictions?tab=ai"}
    if sub["kind"] == "chance":
        data["chance"] = f["chance"]
    else:
        data.update(value=f["value"], low=f["low"], high=f["high"])
    p = predictions.save(data)
    keep = userdata._read_json(TRANSCRIPTS, [])
    keep = [k for k in (keep if isinstance(keep, list) else []) if k.get("id") != p["id"]]
    keep.append({"id": p["id"], "at": userdata.now(), "question": sub["question"], "kind": sub["kind"], **got})
    userdata._write_json(TRANSCRIPTS, keep[-MAX_TRANSCRIPTS:])
    return p


def transcripts(limit: int = 200) -> list[dict]:
    got = userdata._read_json(TRANSCRIPTS, [])
    return list(reversed(got if isinstance(got, list) else []))[:limit]


# ----------------------------------------------------------------------------- the past-question test
def past_questions(q: Q, cutoff: date, n: int, today: date | None = None, ahead_days: int = 14) -> list[dict]:
    """Yes/no crowd questions created after the model's cut-off that have closed, with the crowd's chance
    `ahead_days` before closing (the moment the AI is asked about)."""
    today = today or date.today()
    try:
        got = q(f"""SELECT q.question_key, q.title, q.site, q.countries, q.category, q.created, q.closes, q.resolution,
                (SELECT p.chance FROM crowd_points p WHERE p.question_key = q.question_key
                   AND p.at_time <= q.closes - INTERVAL {int(ahead_days)} DAY ORDER BY p.at_time DESC LIMIT 1) AS crowd
            FROM crowd_questions q
            WHERE q.kind = 'binary' AND q.resolution IN ('yes', 'no') AND q.created >= ? AND q.closes < ?
              AND q.closes - INTERVAL {int(ahead_days)} DAY > q.created
            ORDER BY q.volume DESC NULLS LAST LIMIT ?""", [cutoff.isoformat(), today.isoformat(), int(n) * 3])
    except Exception:  # noqa: BLE001
        return []
    with_crowd = [r for r in got if r["crowd"] is not None]
    return (with_crowd + [r for r in got if r["crowd"] is None])[:n]


def pastcast(q: Q, *, model: str, cutoff: date, n: int, s: dict, runs: int = 1, rounds: int | None = None,
             say: Callable[[str], None] = lambda _m: None, stop: Callable[[], bool] = lambda: False) -> dict:
    qs = past_questions(q, cutoff, n)
    if not qs:
        raise ValueError(f"No closed yes/no crowd questions created after {cutoff.isoformat()} (load crowd forecasts first, "
                         "or pick an earlier cut-off)")
    rows = []
    for i, r in enumerate(qs):
        if stop():
            say("Stopped")
            break
        closes = date.fromisoformat(str(r["closes"])[:10])
        as_of = closes - timedelta(days=14)
        ents = [e for e in (r.get("countries") or "").split(",") if e]
        sub = {"question": r["title"], "kind": "chance", "due": closes.isoformat(), "entity": ents[0] if ents else None,
               "entity_name": ents[0] if ents else None, "measure": None, "usual": None, "others": []}
        say(f"Question {i + 1} of {len(qs)}: {r['title'][:120]}")
        try:
            got = forecast(q, sub, model=model, s=s, runs=runs, rounds=rounds, web=False, as_of=as_of, news_on=False)
        except RuntimeError as exc:
            say(f"Skipped: {exc}")
            continue
        yes = r["resolution"] == "yes"
        p = got["final"]["chance"]
        rows.append({"key": r["question_key"], "title": r["title"], "site": r["site"], "closes": closes.isoformat(),
                     "asked": as_of.isoformat(), "ai": round(p, 4), "crowd": r["crowd"], "yes": yes,
                     "brier_ai": round(crowd.brier(p, yes), 4),
                     "brier_crowd": round(crowd.brier(r["crowd"], yes), 4) if r["crowd"] is not None else None})
    out = {"id": secrets.token_hex(5), "at": userdata.now(), "model": model, "cutoff": cutoff.isoformat(), "runs": runs,
           "rows": rows, **summary(rows)}
    keep = userdata._read_json(PASTCASTS, [])
    keep = (keep if isinstance(keep, list) else []) + [out]
    userdata._write_json(PASTCASTS, keep[-50:])
    return out


def summary(rows: list[dict]) -> dict:
    """Brier scores of the AI, the crowd (same questions) and always saying 50%, with plain words."""
    if not rows:
        return {"n": 0, "words": "No questions were answered."}
    ai_b = sum(r["brier_ai"] for r in rows) / len(rows)
    both = [r for r in rows if r["brier_crowd"] is not None]
    out = {"n": len(rows), "brier_ai": round(ai_b, 4), "brier_coin": 0.25, "n_crowd": len(both)}
    if both:
        out["brier_ai_same"] = round(sum(r["brier_ai"] for r in both) / len(both), 4)
        out["brier_crowd"] = round(sum(r["brier_crowd"] for r in both) / len(both), 4)
    words = [f"On {len(rows)} past questions the AI's Brier score was {ai_b:.3f} (lower is better; always saying 50% scores 0.250)."]
    if both:
        better = "better than" if out["brier_ai_same"] < out["brier_crowd"] else "worse than"
        words.append(f"On the {len(both)} with a crowd chance two weeks before closing, the AI scored "
                     f"{out['brier_ai_same']:.3f} against the crowd's {out['brier_crowd']:.3f}: {better} the crowd.")
    if len(rows) < 30:
        words.append("Under 30 questions: read this as a first look, not a verdict.")
    out["words"] = " ".join(words)
    return out


def pastcasts() -> list[dict]:
    got = userdata._read_json(PASTCASTS, [])
    return list(reversed(got if isinstance(got, list) else []))


# ----------------------------------------------------------------------------- background jobs
class Jobs:
    """AI forecasts run in the background; the page polls a job for its steps and result."""

    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self.lock = threading.Lock()

    def start(self, kind: str, title: str, fn: Callable[[Callable[[str], None], Callable[[], bool]], dict]) -> dict:
        with self.lock:
            if any(j["state"] == "running" for j in self.jobs.values()):
                raise RuntimeError("The AI forecaster is already busy with another question; wait for it to finish.")
            job = {"id": secrets.token_hex(5), "kind": kind, "title": title, "state": "running", "steps": [],
                   "started": userdata.now(), "result": None, "error": None, "stop": False}
            self.jobs[job["id"]] = job
            for old in sorted(self.jobs, key=lambda k: self.jobs[k]["started"])[:-MAX_JOBS]:
                self.jobs.pop(old, None)

        def say(m: str) -> None:
            job["steps"].append({"at": time.strftime("%H:%M:%S"), "text": m})

        def run() -> None:
            try:
                job["result"] = fn(say, lambda: job["stop"])
                job["state"] = "done"
            except Exception as exc:  # noqa: BLE001 - shown on the page
                log.warning("AI forecast job failed: %s", exc)
                job["error"] = ai._ollama_problem(exc, userdata.settings()) if isinstance(exc, httpx.HTTPError) else str(exc)
                job["state"] = "failed"
        threading.Thread(target=run, daemon=True, name=f"ai-forecast-{job['id']}").start()
        return self.view(job["id"])

    def view(self, job_id: str) -> dict:
        j = self.jobs.get(job_id)
        if j is None:
            raise KeyError(job_id)
        return {k: v for k, v in j.items() if k != "stop"}

    def stop(self, job_id: str) -> dict:
        j = self.jobs.get(job_id)
        if j is None:
            raise KeyError(job_id)
        j["stop"] = True
        return self.view(job_id)

    def running(self) -> dict | None:
        return next((self.view(k) for k, j in self.jobs.items() if j["state"] == "running"), None)


JOBS = Jobs()
