"""Protest wave and currency crash forecasts (unrest_models.py): rows, outcomes, the base-rate gate, and
the 'main reasons' that Trouble ahead shows beside each chance (trouble.reasons)."""

import math
import random

from worldmodel_api import trouble, unrest_models as UM


def panel(n_countries: int = 30, months: int = 120) -> dict:
    """Countries whose protests jump a few months after inflation pressure is high, and otherwise sit near 20."""
    rnd = random.Random(3)
    unrest, score = {}, {"inflation_fx": {}}
    k0 = 2015 * 12
    for i in range(n_countries):
        e = f"C{i:02d}"
        s, inf = {}, {}
        for k in range(k0, k0 + months):
            inf[k] = 3.0 if rnd.random() < 0.08 else 0.0
            base = 20 + rnd.randint(-4, 4)
            if any(inf.get(j) for j in (k - 1, k - 2)):
                base *= 3
            s[k] = float(base)
        unrest[e], score["inflation_fx"][e] = s, inf
    return {"unrest": unrest, "score": score, "last": k0 + months - 1}


def test_wave_rows_and_outcome():
    pn = panel()
    rows = UM.wave_rows(pn, 0, pn["last"])
    assert rows and all(len(x) == len(UM.WAVE_ABOUT) for _e, _k, x, _y in rows)
    # months after high inflation pressure lead to waves far more often
    hi = [y for _e, _k, x, y in rows if x[3] > 0]
    lo = [y for _e, _k, x, y in rows if x[3] == 0]
    assert sum(hi) / len(hi) > 2 * sum(lo) / len(lo)
    # the newest months have no outcome yet, and are only kept when asked for
    assert all(k + 3 <= pn["last"] for _e, k, _x, _y in rows)
    assert any(y is None for _e, _k, _x, y in UM.wave_rows(pn, pn["last"], pn["last"], with_outcome=False))


def test_gate_and_calls(monkeypatch):
    pn = panel()
    monkeypatch.setattr(UM, "_pn", lambda q: pn)
    UM._gate.clear()
    g = UM.gate(None, "protest_wave")
    assert g["better"] and g["brier"] < g["brier_base"] and g["n"] >= 100
    got = [c for c in UM.now_rows(None) if c["family"] == "protest_wave"]
    assert got and all(0 <= c["f"] <= 1 and c["inputs"]["link"] == "logit" for c in got)
    assert {p["k"] for p in got[0]["inputs"]["parts"]} == {k for k, _l in UM.WAVE_ABOUT}
    # a model that cannot beat the base rate saves no calls
    flat = {"unrest": {e: {k: 20.0 for k in s} for e, s in pn["unrest"].items()}, "score": {}, "last": pn["last"]}
    monkeypatch.setattr(UM, "_pn", lambda q: flat)
    UM._gate.clear()
    assert not [c for c in UM.now_rows(None) if c["family"] == "protest_wave"]


def test_crash_rows():
    k0 = 2000 * 12
    fx = {"AAA": {k: 1.0 * (1.5 if k >= k0 + 60 else 1.0) for k in range(k0, k0 + 120)}}
    rows = UM.crash_rows({"score": {}}, fx, {}, 0, 10 ** 6)
    by = {k: y for _e, k, _x, y in rows}
    assert by[k0 + 55] == 1 and by[k0 + 30] == 0 and by[k0 + 70] == 0
    # 'a crash in the 5 years before' only counts crashes whose 12 months are already over
    assert next(x for _e, k, x, _y in rows if k == k0 + 50)[6] == 0
    assert next(x for _e, k, x, _y in rows if k == k0 + 75)[6] == 1


def test_reasons():
    def call(e, z, v):
        return {"value": v, "inputs": {"link": "logit", "b": -2, "parts": [{"k": "a", "label": "A", "show": str(z), "z": z, "s": 1.0},
                                                                          {"k": "b", "label": "B", "show": "x", "z": 0, "s": 1.0}]}}
    newest = {("X", "coup"): call("X", 2.0, 1 / (1 + math.exp(0))), ("Y", "coup"): call("Y", 0.0, 1 / (1 + math.exp(2)))}
    got = trouble.reasons(newest)
    assert got[("X", "coup")][0]["k"] == "a" and got[("X", "coup")][0]["push"] > 0
    assert got[("Y", "coup")][0]["push"] < 0
    assert all(r["k"] != "b" for r in got[("X", "coup")])  # the same for every country: no push
