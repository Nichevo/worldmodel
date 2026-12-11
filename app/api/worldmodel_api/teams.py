"""Team calls: one best guess per question from the voices that answer it, weighted by their own records.

FutureEval (Metaculus, summer 2026) found that a team of the ten best bots tied the Pro forecasters, while
every bot together did far worse (-12.08 against -0.26): a small team of proven voices beats a big crowd.
So where several voices answer the same question, the team takes only those with a good record so far,
weights them by it, and leaves the rest out (shown, with why).

Questions with more than one voice
    yearly figures   the app's yearly forecast, and the IMF's, OECD's and World Bank's published
                     forecasts, of the same figure for the same country and year
    fighting         the app's deaths-in-fighting model and ViEWS's forecast for the same country and month
    recession        the app's recession odds and the New York Fed's yield-curve model (United States)

The team for one question
    1. Each voice's record is worked out only from its forecasts that came due before the team's call
       was made, so a past team call is never weighted with hindsight.
    2. A voice joins when it has at least TEAM_MIN checked forecasts and beat its simple guess (skill
       above 0). The best TEAM_SIZE join; each weighs in proportion to its skill.
    3. If no voice has such a record yet, the team is the plain average of them all, and says so.
    4. Numbers: the weighted average. Chances: the weighted average of their log-odds (the usual way to
       pool chances: two voices at 10% and 90% give 50%, two at 90% and 99% give about 97%), kept
       within 2-98%. The 80% range is the members' own ranges, weighted the same way, around the team's
       figure (none when no member gives a range).

Where forecasts disagree
    For each open question: how far apart the voices are, as the gap between the highest and lowest over
    the question's own scale (half the app's 80% range, or 10 points for a chance). 1 or more means the
    voices sit further apart than the app's own range.
"""

from __future__ import annotations

import hashlib
import math
from bisect import bisect_left
from collections import defaultdict

TEAM_MIN = 8     # checked forecasts a voice needs before it can join a team on its record
TEAM_SIZE = 4    # at most this many voices in a team
CHANCE_CAP = (0.02, 0.98)
VOICE_NAMES = {"views": "ViEWS (Uppsala and PRIO)", "nyfed": "New York Fed yield-curve model"}


def _cid(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def _logit(p: float) -> float:
    p = min(1 - 1e-4, max(1e-4, p))
    return math.log(p / (1 - p))


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def question_key(c: dict) -> tuple | None:
    """The question a call answers, when other voices can answer the same one."""
    if c["src"] == "model" and c["family"] == "stat" or c["src"] == "expert":
        return ("yearly", c.get("measure"), c.get("entity"), str(c.get("target")))
    if c["src"] == "model" and c["family"] in ("fighting", "recession"):
        return (c["family"], c.get("measure"), c.get("entity"), str(c.get("target")))
    if c["src"] == "log" and c.get("who_kind") == "ai" and c.get("about"):
        return about_key(c["about"])
    return None


def about_key(a: dict) -> tuple | None:
    """The question key of the app's call that an AI forecast answers (from its saved 'about')."""
    fam = a.get("family")
    if fam in ("stat", "expert", "team") and a.get("measure"):
        return ("yearly", a.get("measure"), a.get("entity"), str(a.get("target")))
    if fam in ("fighting", "recession"):
        return (fam, a.get("measure"), a.get("entity"), str(a.get("target")))
    return None


def voices(calls: list[dict]) -> dict[tuple, list[dict]]:
    """Every voice on each question: the calls themselves, and the second opinions models carry (ViEWS, NY Fed)."""
    by: dict[tuple, list[dict]] = defaultdict(list)
    for c in calls:
        k = question_key(c)
        if k is None:
            continue
        by[k].append(c)
        for name, v in (c.get("others") or {}).items():
            if _num(v):
                by[k].append(dict(c, id=f"{c['id']}~{name}", src="voice", group=f"voice:{name}", who=VOICE_NAMES.get(name, name),
                                  who_kind="expert", value=float(v), lo=None, hi=None, others=None,
                                  why=[f"{VOICE_NAMES.get(name, name)}'s own forecast"]))
    return by


class Record:
    """A voice's checked forecasts in time order, to read its skill as it stood on any day."""

    def __init__(self, cs: list[dict]) -> None:
        rows = []
        for c in cs:
            if c.get("actual") is None or c.get("usual") is None or not _num(c.get("value")):
                continue
            if c["kind"] == "chance":
                y = 1.0 if c["actual"] else 0.0
                rows.append((c.get("due") or "", (c["value"] - y) ** 2, (c["usual"] - y) ** 2))
            elif _num(c.get("actual")):
                rows.append((c.get("due") or "", abs(c["actual"] - c["value"]), abs(c["actual"] - c["usual"])))
        rows.sort()
        self.due = [r[0] for r in rows]
        self.miss, self.base = [0.0], [0.0]
        for _d, m, b in rows:
            self.miss.append(self.miss[-1] + m)
            self.base.append(self.base[-1] + b)

    def before(self, day: str | None) -> tuple[int, float | None]:
        """(checked forecasts, skill against the simple guess) counting only those due before `day` (all if None)."""
        i = len(self.due) if not day else bisect_left(self.due, day)
        if i == 0 or self.base[i] <= 0:
            return i, None
        return i, 1 - self.miss[i] / self.base[i]


def _latest(cs: list[dict]) -> list[dict]:
    """Each voice's latest call on the question (a model saves one per set of figures; experts one per release)."""
    best: dict[str, dict] = {}
    for c in cs:
        g = c["group"]
        if g not in best or (c.get("made") or "", c.get("origin") or "") > (best[g].get("made") or "", best[g].get("origin") or ""):
            best[g] = c
    return list(best.values())


def _scale(app: dict | None, members: list[dict], chance: bool) -> float:
    if chance:
        return 0.1
    if app and _num(app.get("lo")) and _num(app.get("hi")) and app["hi"] > app["lo"]:
        return (app["hi"] - app["lo"]) / 2
    vals = [abs(m["value"]) for m in members if _num(m.get("value"))]
    return max(max(vals, default=1.0) * 0.1, 1e-9)


def team_calls(calls: list[dict], grade_text: dict[str, str] | None = None) -> list[dict]:
    """A team call for every question with two or more voices (open and settled), each with its members, their
    weights and why any were left out, and how far apart the voices are."""
    by = voices(calls)
    records: dict[str, Record] = {}
    groups: dict[str, list[dict]] = defaultdict(list)
    for cs in by.values():
        for c in cs:
            groups[c["group"]].append(c)
    for g, cs in groups.items():
        records[g] = Record({c["id"]: c for c in cs}.values())
    out = []
    for k, cs in by.items():
        members = [m for m in _latest(cs) if _num(m.get("value"))]
        if len(members) < 2:
            continue
        chance = members[0]["kind"] == "chance"
        made = max(m.get("made") or "" for m in members)
        app = next((m for m in members if m["src"] == "model"), None)
        lead = app or members[0]
        rated = []
        for m in members:
            n, sk = records[m["group"]].before(made)
            rated.append({"m": m, "n": n, "skill": sk})
        good = sorted((r for r in rated if r["n"] >= TEAM_MIN and r["skill"] is not None and r["skill"] > 0),
                      key=lambda r: -r["skill"])[:TEAM_SIZE]
        plain = not good
        chosen = rated if plain else good
        total = sum(1.0 if plain else r["skill"] for r in chosen)
        ids = {id(r) for r in chosen}
        for r in rated:
            r["w"] = ((1.0 if plain else r["skill"]) / total) if id(r) in ids else 0.0
            if id(r) in ids:
                r["out"] = None
            elif r["n"] < TEAM_MIN:
                r["out"] = f"only {r['n']} checked forecasts so far (needs {TEAM_MIN})"
            elif r["skill"] is None or r["skill"] <= 0:
                r["out"] = "its record is no better than the simple guess"
            else:
                r["out"] = f"not among the best {TEAM_SIZE}"
        if chance:
            x = sum(r["w"] * _logit(r["m"]["value"]) for r in chosen)
            value = min(CHANCE_CAP[1], max(CHANCE_CAP[0], 1 / (1 + math.exp(-x))))
            lo = hi = None
        else:
            value = sum(r["w"] * r["m"]["value"] for r in chosen)
            ranged = [r for r in chosen if _num(r["m"].get("lo")) and _num(r["m"].get("hi"))]
            wr = sum(r["w"] for r in ranged)
            lo = value - sum(r["w"] * (r["m"]["value"] - r["m"]["lo"]) for r in ranged) / wr if wr > 0 else None
            hi = value + sum(r["w"] * (r["m"]["hi"] - r["m"]["value"]) for r in ranged) / wr if wr > 0 else None
        vals = [m["value"] for m in members]
        spread = (max(vals) - min(vals)) / _scale(app, members, chance)
        actual = next((m.get("actual") for m in members if m.get("actual") is not None), None)
        kind_name = {"yearly": f"team:yearly:{k[1]}", "fighting": "team:fighting", "recession": "team:recession"}[k[0]]
        pct = (lambda v: f"{100 * v:.0f}%") if chance else (lambda v: f"{v:.3g}")
        why = [("Plain average: no voice has a proven record yet" if plain else
                f"Team of {len(chosen)}, weighted by each one's record so far")]
        why += [f"{r['m']['who']}: {pct(r['m']['value'])}" + (f" (weight {round(100 * r['w'])}%)" if r["w"] else f" (left out: {r['out']})")
                for r in sorted(rated, key=lambda r: -r["w"])]
        c = {"id": "t" + _cid(*k), "src": "team", "family": "team", "measure": k[1], "group": kind_name,
             "model": kind_name, "entity": lead.get("entity"), "who_kind": "team", "who": "Team call",
             "question": lead["question"], "topic": lead.get("topic"), "kind": lead["kind"], "value": value, "lo": lo, "hi": hi,
             "unit": lead.get("unit"), "decimals": lead.get("decimals"), "usual": lead.get("usual"),
             "usual_label": lead.get("usual_label"), "bases": lead.get("bases") or {}, "made": made,
             "origin": lead.get("origin"), "target": lead.get("target"), "horizon": lead.get("horizon"), "due": lead.get("due"),
             "why": why, "href": lead.get("href"), "actual": actual, "plain_average": plain,
             "disagree": round(spread, 3),
             "members": [{"who": r["m"]["who"], "who_kind": r["m"]["who_kind"], "group": r["m"]["group"],
                          "value": r["m"]["value"], "lo": r["m"].get("lo"), "hi": r["m"].get("hi"), "made": r["m"].get("made"),
                          "weight": round(r["w"], 3), "checked": r["n"],
                          "skill": None if r["skill"] is None else round(r["skill"], 3), "left_out": r["out"],
                          "call_id": r["m"]["id"] if r["m"]["src"] != "voice" else None}
                         for r in sorted(rated, key=lambda r: (-r["w"], r["m"]["who"]))]}
        out.append(c)
    return out


def disagreements(calls: list[dict], n: int = 20) -> list[dict]:
    """Open team questions whose voices sit furthest apart."""
    open_ = [c for c in calls if c["src"] == "team" and c.get("state") == "open" and (c.get("disagree") or 0) > 0]
    return sorted(open_, key=lambda c: -c["disagree"])[:n]
